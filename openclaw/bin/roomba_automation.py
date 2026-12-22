"""Serialize automatic Roomba commands across walk and vacancy triggers."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from presence_state import Presence  # noqa: E402

MAX_FILE_BYTES = 256 * 1024
MIN_START_BATTERY = 30
START_COOLDOWN = timedelta(hours=2)
ROBOTS = {"crosstown": ("roomba", "scoomba"), "cabin": ("floomba", "philly")}
IDLE_PHASES = frozenset({"charge", "stop"})
ACTIVE_PHASES = frozenset({"run"})


class AutomationError(Exception):
    """A bounded, safe automation failure."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def isoformat(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def parse_time(value: object) -> datetime:
    if not isinstance(value, str) or not value:
        raise AutomationError("timestamp_invalid")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AutomationError("timestamp_invalid") from exc
    if parsed.tzinfo is None:
        raise AutomationError("timestamp_invalid")
    return parsed.astimezone(timezone.utc)


def canonical_json(value: object) -> bytes:
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise AutomationError("json_invalid") from exc


def default_command_runner(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(command),
        check=False,
        capture_output=True,
        text=True,
        timeout=90 if command[1] == "dock" else 45,
    )


class RoombaController:
    def __init__(
        self,
        *,
        site: str,
        home: Path | None = None,
        clock: Callable[[], datetime] = utc_now,
        command_runner: Callable[[Sequence[str]], subprocess.CompletedProcess[str]] = (
            default_command_runner
        ),
    ) -> None:
        if site not in ROBOTS:
            raise AutomationError("invalid_site")
        self.site = site
        self.home = home or Path.home()
        self.clock = clock
        self.command_runner = command_runner
        self.presence_dir = self.home / ".openclaw/presence"
        self.state_file = self.presence_dir / "state.json"
        self.snooze_file = self.home / ".openclaw/dog-walk/snooze.json"
        self.root = self.home / ".openclaw/vacant-roomba" / site
        self.runs_dir = self.root / "runs"
        self.lock_file = self.root / "automation.lock"

    @staticmethod
    def _validate_regular_file(
        path: Path,
        *,
        exact_mode: int | None = None,
        allow_missing: bool = False,
    ) -> os.stat_result | None:
        try:
            metadata = path.lstat()
        except FileNotFoundError:
            if allow_missing:
                return None
            raise AutomationError("protected_file_unavailable")
        except OSError as exc:
            raise AutomationError("protected_file_unavailable") from exc
        mode = stat.S_IMODE(metadata.st_mode)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or stat.S_ISLNK(metadata.st_mode)
            or metadata.st_uid != os.getuid()
            or metadata.st_size <= 0
            or metadata.st_size > MAX_FILE_BYTES
            or (exact_mode is not None and mode != exact_mode)
            or (exact_mode is None and mode & 0o022)
        ):
            raise AutomationError("protected_file_unsafe")
        return metadata

    def _read_json(
        self,
        path: Path,
        *,
        exact_mode: int | None = None,
        allow_missing: bool = False,
    ) -> Any:
        metadata = self._validate_regular_file(
            path, exact_mode=exact_mode, allow_missing=allow_missing
        )
        if metadata is None:
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if value is None:
                raise AutomationError("protected_json_invalid")
            return value
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AutomationError("protected_json_invalid") from exc

    @staticmethod
    def _ensure_directory(path: Path) -> None:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        metadata = path.lstat()
        if (
            not stat.S_ISDIR(metadata.st_mode)
            or stat.S_ISLNK(metadata.st_mode)
            or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o700
        ):
            raise AutomationError("automation_directory_unsafe")

    def _ensure_layout(self) -> None:
        for directory in (self.root.parent, self.root, self.runs_dir):
            self._ensure_directory(directory)
        if not self.lock_file.exists():
            try:
                descriptor = os.open(
                    self.lock_file,
                    os.O_WRONLY
                    | os.O_CREAT
                    | os.O_EXCL
                    | getattr(os, "O_NOFOLLOW", 0),
                    0o600,
                )
            except FileExistsError:
                pass
            else:
                os.close(descriptor)
        metadata = self.lock_file.lstat()
        if (
            not stat.S_ISREG(metadata.st_mode)
            or stat.S_ISLNK(metadata.st_mode)
            or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600
        ):
            raise AutomationError("automation_lock_unsafe")

    def _atomic_write(self, path: Path, value: Mapping[str, Any]) -> None:
        encoded = canonical_json(value) + b"\n"
        if len(encoded) > MAX_FILE_BYTES:
            raise AutomationError("automation_record_oversize")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.", dir=path.parent
        )
        temporary = Path(temporary_name)
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb", closefd=True) as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            directory_descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_descriptor)
            finally:
                os.close(directory_descriptor)
        except Exception:
            try:
                os.close(descriptor)
            except OSError:
                pass
            try:
                temporary.unlink()
            except OSError:
                pass
            raise

    @contextmanager
    def locked(self, *, wait: bool = True) -> Iterator[None]:
        self._ensure_layout()
        fd = os.open(self.lock_file, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise AutomationError("busy") from exc
            yield
        finally:
            os.close(fd)

    def _snoozed(self, now: datetime) -> bool:
        try:
            policy = self._read_json(self.snooze_file, allow_missing=True)
            if policy is None:
                return False
            if not isinstance(policy, dict):
                raise AutomationError("snooze_policy_invalid")
            value = policy.get(self.site)
            return value is not None and parse_time(value) > now.astimezone(timezone.utc)
        except AutomationError as exc:
            raise AutomationError("snooze_policy_invalid") from exc

    def _command_json(self, command: Sequence[str], failure_code: str) -> dict[str, Any]:
        completed = self._command(command, failure_code)
        try:
            value = json.loads(completed.stdout)
        except (TypeError, json.JSONDecodeError) as exc:
            raise AutomationError(failure_code) from exc
        if not isinstance(value, dict):
            raise AutomationError(failure_code)
        return value

    def _robot_state(self, alias: str) -> dict[str, Any]:
        value = self._command_json(
            ["crosstown-roomba", "state", alias], "robot_status_unavailable"
        )
        if value.get("connected") is False:
            raise AutomationError("robot_disconnected")
        mission = value.get("cleanMissionStatus")
        bin_state = value.get("bin")
        battery = value.get("batPct")
        if (
            value.get("connected") is not True
            or not isinstance(mission, dict)
            or not isinstance(mission.get("phase"), str)
            or not mission["phase"]
            or not isinstance(mission.get("error"), int)
            or isinstance(mission.get("error"), bool)
            or not isinstance(battery, int)
            or isinstance(battery, bool)
            or battery < 0
            or battery > 100
            or not isinstance(bin_state, dict)
            or bin_state.get("present") is not True
            or not isinstance(bin_state.get("full"), bool)
        ):
            raise AutomationError("robot_status_invalid")
        return {
            "phase": mission["phase"],
            "error": mission["error"],
            "battery": battery,
            "bin_full": bin_state["full"],
        }

    def _start_crosstown(self, alias: str) -> None:
        value = self._command_json(
            ["crosstown-roomba", "start", alias], "robot_start_failed"
        )
        results = value.get("results")
        if (
            value.get("ok") is not True
            or value.get("action") != "start"
            or value.get("target") != alias
            or not isinstance(results, list)
            or len(results) != 1
            or not isinstance(results[0], dict)
            or results[0].get("ok") is not True
            or results[0].get("verification") != "passed"
            or results[0].get("phase") != "run"
        ):
            raise AutomationError("robot_start_unverified")

    def _command(
        self, args: Sequence[str], code: str
    ) -> subprocess.CompletedProcess[str]:
        try:
            result = self.command_runner(args)
        except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
            raise AutomationError(code) from exc
        if result.returncode:
            raise AutomationError(code)
        return result

    def _cooling_down(self, alias: str, now: datetime) -> bool:
        receipt = self._read_json(self.root / f"last-{alias}.json",
                                  exact_mode=0o600, allow_missing=True)
        if receipt is None:
            return False
        if not isinstance(receipt, dict):
            raise AutomationError("protected_json_invalid")
        return now - parse_time(receipt.get("at")) < START_COOLDOWN

    def _start_locked(
        self,
        targets: Sequence[str],
        started: list[str],
        *,
        guard: Callable[[], None] | None = None,
        checks: dict[str, Any] | None = None,
    ) -> str:
        """Caller holds the site lock. Record intent before each uncertain command."""
        now = self.clock()
        if self._snoozed(now):
            return "snoozed"
        eligible = [alias for alias in targets if not self._cooling_down(alias, now)]
        if not eligible:
            return "cooldown"
        if self.site == "crosstown":
            states = {alias: self._robot_state(alias) for alias in targets}
            if checks is not None:
                checks["robots"] = states
            if any(
                state["phase"] not in IDLE_PHASES | ACTIVE_PHASES
                or state["error"] != 0
                or state["battery"] < MIN_START_BATTERY
                or state["bin_full"]
                for state in states.values()
            ):
                return "robot_not_ready"
            eligible = [alias for alias in eligible if states[alias]["phase"] in IDLE_PHASES]
            if not eligible:
                return "already_cleaning"

        cabin_failure = None
        for alias in eligible:
            if guard is not None:
                guard()
            now = self.clock()
            if self._snoozed(now):
                return "snoozed"
            self._atomic_write(self.root / f"last-{alias}.json", {"at": isoformat(now)})
            if self.site == "crosstown":
                self._start_crosstown(alias)
            else:
                # Cabin has independent targets. A failure on one does not
                # prevent a walk from asking the other to clean.
                try:
                    self._command(["roomba", "start", alias], "robot_start_failed")
                except AutomationError as exc:
                    cabin_failure = exc
                    continue
            started.append(alias)
        if cabin_failure is not None:
            raise cabin_failure
        return "started"

    def _dock_locked(self) -> list[dict[str, Any]]:
        # Dock every target even if the first Cabin command fails.
        commands = ([["crosstown-roomba", "dock", "all"]] if self.site == "crosstown"
                    else [["roomba", "dock", alias] for alias in ROBOTS[self.site]])
        results = []
        for command in commands:
            failed = None
            try:
                self._command(command, "robot_dock_failed")
            except AutomationError as exc:
                failed = exc.code
            results.append({"name": command[0] if command[2] == "all" else command[2],
                            "command": "dock", "returncode": int(bool(failed)), "error": failed})
        return results

    def walk(self, action: str) -> dict[str, Any]:
        """A walk departure has already passed the direct network observation gate."""
        if action not in ("start", "dock"):
            return {"success": False, "results": [], "skipped": "no_command"}
        started: list[str] = []
        try:
            # A walk start must never queue behind another run with an aging scan.
            with self.locked(wait=action == "dock"):
                if action == "dock":
                    results = self._dock_locked()
                    return {"success": all(r["returncode"] == 0 for r in results),
                            "results": results}
                outcome = self._start_locked(ROBOTS[self.site], started)
        except (AutomationError, OSError) as exc:
            outcome = exc.code if isinstance(exc, AutomationError) else "runtime_io_error"
        result = {
            "success": outcome == "started",
            "results": [
                {"name": alias, "command": "start", "returncode": 0} for alias in started
            ],
        }
        if outcome != "started":
            skipped = outcome in {
                "snoozed", "cooldown", "busy", "already_cleaning",
                "snooze_policy_invalid", "robot_not_ready",
            }
            result["skipped" if skipped and not started else "error"] = outcome
        return result

    def cabin_vacancy(self, alias: str, changed_at: str) -> str:
        if self.site != "cabin" or alias not in ROBOTS["cabin"]:
            raise AutomationError("invalid_target")

        def guard() -> None:
            snapshot = Presence(self.state_file, self.clock())
            if (snapshot.modes["cabin"] != "vacant" or not changed_at
                    or snapshot.state["cabin"].get("stateChangedAt") != changed_at):
                raise AutomationError("presence_state_mismatch")

        with self.locked():
            return self._start_locked([alias], [], guard=guard)


def main() -> int:
    parser = argparse.ArgumentParser(description="Start one robot for a Cabin vacancy.")
    parser.add_argument("--cabin-vacancy", choices=ROBOTS["cabin"], required=True)
    parser.add_argument("--changed-at", required=True)
    args = parser.parse_args()
    controller = RoombaController(site="cabin")
    if os.environ.get("ROOMBA_SNOOZE_FILE"):
        controller.snooze_file = Path(os.environ["ROOMBA_SNOOZE_FILE"])
    try:
        print(controller.cabin_vacancy(args.cabin_vacancy, args.changed_at))
    except (AutomationError, OSError) as exc:
        print(exc.code if isinstance(exc, AutomationError) else "runtime_io_error")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
