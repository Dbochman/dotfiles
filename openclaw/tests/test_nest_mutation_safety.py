#!/usr/bin/env python3
"""Fake-only transport and mutation verification tests for the Nest wrapper."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
NEST = REPO_ROOT / "openclaw" / "bin" / "nest"


FAKE_CURL = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
url = next((arg for arg in args if arg.startswith("https://")), "")
if "--config" in args and args[args.index("--config") + 1] == "-":
    for line in sys.stdin.read().splitlines():
        if line.startswith('url = "') and line.endswith('"'):
            url = line[len('url = "'):-1]
            break
elif "--data-binary" in args and args[args.index("--data-binary") + 1] == "@-":
    # Consume the private OAuth form so the producer has a real pipe reader.
    sys.stdin.read()
method = args[args.index("-X") + 1] if "-X" in args else "GET"
body = args[args.index("-d") + 1] if "-d" in args else None
record = {"url": url, "method": method, "body": body, "args": args}
with open(os.environ["FAKE_CURL_LOG"], "a", encoding="utf-8") as handle:
    handle.write(json.dumps(record) + "\n")

mode = os.environ.get("FAKE_CURL_MODE", "ok")
if "oauth2/v4/token" in url:
    if mode == "oauth_error":
        print('{"error":"private oauth detail"}')
    else:
        print('{"access_token":"fake-access-token"}')
elif "api.open-meteo.com" in url:
    print(json.dumps({
        "current": {
            "temperature_2m": 50,
            "apparent_temperature": 48,
            "relative_humidity_2m": 40,
            "wind_speed_10m": 3,
            "wind_gusts_10m": 5,
            "weather_code": 0,
        }
    }))
elif url.endswith("/structures"):
    if os.environ.get("FAKE_STRUCTURES_FILE"):
        print(Path(os.environ["FAKE_STRUCTURES_FILE"]).read_text())
        sys.exit(0)
    print(json.dumps({
        "structures": [{
            "name": "enterprises/fake-project/structures/s1",
            "traits": {"sdm.structures.traits.Info": {"customName": "Home"}},
        }]
    }))
elif url.endswith("/devices"):
    if os.environ.get("FAKE_DEVICES_FILE"):
        print(Path(os.environ["FAKE_DEVICES_FILE"]).read_text())
        sys.exit(0)
    print(json.dumps({
        "devices": [{
            "name": "enterprises/fake-project/devices/dev1",
            "type": "sdm.devices.types.THERMOSTAT",
            "parentRelations": [{
                "displayName": "Bedroom",
                "parent": "enterprises/fake-project/structures/s1/rooms/r1",
            }],
            "traits": {},
        }]
    }))
elif url.endswith(":executeCommand"):
    if os.environ.get("FAKE_DEVICE_STATES_FILE"):
        device_id = url.rsplit("/", 1)[1].split(":", 1)[0]
        if device_id == os.environ.get("FAKE_SITE_FAIL_ID"):
            print('{"error":{"message":"private failure"}}')
            sys.exit(22)
        if device_id != os.environ.get("FAKE_SITE_IGNORE_ID"):
            state_path = Path(os.environ["FAKE_DEVICE_STATES_FILE"])
            states = json.loads(state_path.read_text())
            states[device_id]["traits"]["sdm.devices.traits.ThermostatEco"]["mode"] = json.loads(body)["params"]["mode"]
            state_path.write_text(json.dumps(states))
        print("{}")
        sys.exit(0)
    if mode == "post_invalid":
        print("not-json")
    elif mode == "post_error":
        print('{"error":{"message":"private API detail"}}')
    elif mode in ("post_fail", "post_fail_then_match"):
        print('{"error":{"message":"private transport detail"}}')
        sys.exit(22)
    else:
        print("{}")
elif "/devices/" in url and os.environ.get("FAKE_DEVICE_STATES_FILE"):
    device_id = url.rsplit("/", 1)[1]
    if device_id == os.environ.get("FAKE_SITE_GET_FAIL_ID"):
        print('{"error":{"message":"private failure"}}')
    else:
        states = json.loads(Path(os.environ["FAKE_DEVICE_STATES_FILE"]).read_text())
        print(json.dumps(states[device_id]))
elif url.endswith("/devices/dev1"):
    if mode == "post_fail_then_match":
        records = [json.loads(line) for line in Path(os.environ["FAKE_CURL_LOG"]).read_text().splitlines()]
        post_seen = any(record["url"].endswith(":executeCommand") for record in records)
        if not post_seen:
            print(json.dumps({
                "traits": {"sdm.devices.traits.ThermostatEco": {"mode": "OFF"}}
            }))
        else:
            sys.stdout.write(Path(os.environ["FAKE_DEVICE_RESPONSE_FILE"]).read_text())
    else:
        sys.stdout.write(Path(os.environ["FAKE_DEVICE_RESPONSE_FILE"]).read_text())
else:
    sys.exit(93)
'''


class NestMutationSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name)
        self.home = self.root / "home"
        self.fake_bin = self.root / "bin"
        self.cache = self.home / ".openclaw" / ".secrets-cache"
        self.location_file = self.home / ".openclaw" / "nest-location.conf"
        self.token_dir = self.root / "nest-cache"
        self.access_token = self.token_dir / "access_token"
        self.log = self.root / "curl.jsonl"
        self.device_response = self.root / "device.json"
        self.home.mkdir()
        self.fake_bin.mkdir()
        self.token_dir.mkdir(mode=0o700)
        self._write_executable(self.fake_bin / "curl", FAKE_CURL)
        self._write_assignments(
            self.cache,
            {
                "NEST_CLIENT_ID": "fake-client",
                "NEST_CLIENT_SECRET": "fake-secret",
                "NEST_REFRESH_TOKEN": "fake-refresh",
                "NEST_PROJECT_ID": "fake-project",
                "CROSSTOWN_LAT": "40.1234",
                "CROSSTOWN_LON": "-70.5678",
            },
        )
        self.access_token.write_text("fake-cached-access", encoding="utf-8")
        self.access_token.chmod(0o600)
        self.write_device_response({"traits": {}})

    @staticmethod
    def _write_executable(path: Path, content: str) -> None:
        path.write_text(content, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    @staticmethod
    def _write_assignments(path: Path, values: dict[str, str]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "".join(f"{key}={shlex.quote(value)}\n" for key, value in values.items()),
            encoding="utf-8",
        )
        path.chmod(0o600)

    def write_device_response(self, payload: object) -> None:
        self.device_response.write_text(json.dumps(payload), encoding="utf-8")

    def environment(self, **overrides: str) -> dict[str, str]:
        env = os.environ.copy()
        for key in (
            "NEST_CLIENT_ID",
            "NEST_CLIENT_SECRET",
            "NEST_REFRESH_TOKEN",
            "NEST_PROJECT_ID",
            "CROSSTOWN_LAT",
            "CROSSTOWN_LON",
        ):
            env.pop(key, None)
        env.update(
            {
                "HOME": str(self.home),
                "PATH": f"{self.fake_bin}:{env['PATH']}",
                "OPENCLAW_SECRETS_CACHE": str(self.cache),
                "NEST_CACHE_DIR": str(self.token_dir),
                "NEST_VERIFY_ATTEMPTS": "2",
                "NEST_VERIFY_DELAY_SECONDS": "0",
                "FAKE_CURL_LOG": str(self.log),
                "FAKE_DEVICE_RESPONSE_FILE": str(self.device_response),
            }
        )
        env.update(overrides)
        return env

    def run_nest(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(NEST), *args],
            check=False,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            env=self.environment(**env),
        )

    def records(self) -> list[dict]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def site_fixture(self) -> dict[str, str]:
        self.structures_file = self.root / "structures.json"
        self.devices_file = self.root / "devices.json"
        self.states_file = self.root / "states.json"
        structures = [
            {"name": f"enterprises/fake-project/structures/{identifier}",
             "traits": {"sdm.structures.traits.Info": {"customName": name}}}
            for identifier, name in [("s1", "Philly"), ("s10", "19Crosstown")]
        ]
        devices = []
        states = {}
        for identifier, structure, room in [
            ("solar", "s1", "Solarium"),
            ("living", "s1", "Living Room"),
            ("bedroom", "s1", "Bedroom"),
            ("town", "s10", "Living Room"),
        ]:
            traits = {
                "sdm.devices.traits.ThermostatEco": {"mode": "OFF"},
                "sdm.devices.traits.ThermostatMode": {"mode": "HEAT"},
            }
            devices.append({
                "name": f"enterprises/fake-project/devices/{identifier}",
                "type": "sdm.devices.types.THERMOSTAT",
                "parentRelations": [{
                    "displayName": room,
                    "parent": f"enterprises/fake-project/structures/{structure}/rooms/room",
                }],
                "traits": traits,
            })
            states[identifier] = {"traits": traits}
        devices.append({
            "name": "enterprises/fake-project/devices/camera",
            "type": "sdm.devices.types.CAMERA",
            "parentRelations": [{
                "displayName": "Living Room",
                "parent": "enterprises/fake-project/structures/s1/rooms/room",
            }],
            "traits": {},
        })
        self.structures_file.write_text(json.dumps({"structures": structures}))
        self.devices_file.write_text(json.dumps({"devices": devices}))
        self.states_file.write_text(json.dumps(states))
        return {
            "FAKE_STRUCTURES_FILE": str(self.structures_file),
            "FAKE_DEVICES_FILE": str(self.devices_file),
            "FAKE_DEVICE_STATES_FILE": str(self.states_file),
        }

    def test_room_resolution_rejects_missing_ambiguous_and_empty_queries(self) -> None:
        environment = self.site_fixture()
        for command in ["eco", "mode", "set"]:
            for query in ["cabin", "living", "Philly", "", "   "]:
                with self.subTest(command=command, query=query):
                    self.log.unlink(missing_ok=True)
                    argument = {"eco": "on", "mode": "OFF", "set": "65"}[command]
                    result = self.run_nest(command, query, argument, **environment)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(any(record["method"] == "POST" for record in self.records()))
                    self.assertFalse(any("/devices/" in record["url"] for record in self.records()))

    def test_room_resolution_ignores_same_named_camera_and_uses_exact_structure(self) -> None:
        environment = self.site_fixture()
        result = self.run_nest("eco", "Philly Living Room", "on", **environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        posts = [record for record in self.records() if record["method"] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertTrue(posts[0]["url"].endswith("/devices/living:executeCommand"))

    def test_site_preflights_every_target_and_verifies_each_mutation(self) -> None:
        environment = self.site_fixture()
        result = self.run_nest("eco-site", "cabin", "on", **environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        records = self.records()
        posts = [record for record in records if record["method"] == "POST"]
        self.assertEqual([record["url"].rsplit("/", 1)[1] for record in posts],
                         ["solar:executeCommand", "living:executeCommand", "bedroom:executeCommand"])
        before_first_post = records[:records.index(posts[0])]
        for identifier in ["solar", "living", "bedroom"]:
            self.assertTrue(any(record["url"].endswith("/devices/" + identifier) for record in before_first_post))
            self.assertTrue(any(record["method"] == "GET" and record["url"].endswith("/devices/" + identifier)
                                for record in records[records.index(next(post for post in posts if post["url"].endswith(identifier + ":executeCommand"))) + 1:]))
        self.assertNotIn("fake-project", result.stdout + result.stderr)

    def test_site_dry_run_is_read_only_and_names_all_targets(self) -> None:
        environment = self.site_fixture()
        result = self.run_nest("eco-site", "cabin", "on", "--dry-run", **environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("Would set Philly"), 3)
        self.assertFalse(any(record["method"] == "POST" for record in self.records()))

    def test_crosstown_group_does_not_match_structure_id_prefix(self) -> None:
        environment = self.site_fixture()
        result = self.run_nest("eco-site", "crosstown", "on", **environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        posts = [record for record in self.records() if record["method"] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertTrue(posts[0]["url"].endswith("/devices/town:executeCommand"))

    def test_site_inventory_failures_send_no_mutations(self) -> None:
        for problem in ["missing", "duplicate", "extra", "camera", "duplicate_id", "duplicate_structure"]:
            with self.subTest(problem=problem):
                environment = self.site_fixture()
                self.log.unlink(missing_ok=True)
                devices = json.loads(self.devices_file.read_text())
                if problem == "missing":
                    devices["devices"].pop(0)
                elif problem == "duplicate":
                    devices["devices"].append(devices["devices"][0])
                elif problem == "extra":
                    extra = json.loads(json.dumps(devices["devices"][0]))
                    extra["name"] += "-extra"
                    extra["parentRelations"][0]["displayName"] = "Garage"
                    devices["devices"].append(extra)
                elif problem == "camera":
                    devices["devices"][0]["type"] = "sdm.devices.types.CAMERA"
                elif problem == "duplicate_id":
                    devices["devices"][1]["name"] = devices["devices"][0]["name"]
                elif problem == "duplicate_structure":
                    structures = json.loads(self.structures_file.read_text())
                    duplicate = json.loads(json.dumps(structures["structures"][0]))
                    duplicate["name"] += "-duplicate"
                    structures["structures"].append(duplicate)
                    self.structures_file.write_text(json.dumps(structures))
                self.devices_file.write_text(json.dumps(devices))
                result = self.run_nest("eco-site", "cabin", "on", **environment)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(any(record["method"] == "POST" for record in self.records()))

    def test_failed_or_invalid_preflight_blocks_all_site_writes(self) -> None:
        for problem in ["read_error", "missing_trait"]:
            with self.subTest(problem=problem):
                environment = self.site_fixture()
                self.log.unlink(missing_ok=True)
                if problem == "read_error":
                    environment["FAKE_SITE_GET_FAIL_ID"] = "bedroom"
                else:
                    states = json.loads(self.states_file.read_text())
                    states["bedroom"]["traits"] = {}
                    self.states_file.write_text(json.dumps(states))
                result = self.run_nest("eco-site", "cabin", "on", **environment)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(any(record["method"] == "POST" for record in self.records()))

    def test_site_partial_failure_is_nonzero_and_recovery_skips_satisfied_rooms(self) -> None:
        environment = self.site_fixture()
        result = self.run_nest("eco-site", "cabin", "on", FAKE_SITE_FAIL_ID="living", **environment)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Eco verification failed for Philly Living Room", result.stderr)
        self.assertEqual(len([record for record in self.records() if record["method"] == "POST"]), 3)
        self.log.unlink()
        result = self.run_nest("eco-site", "cabin", "on", **environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        posts = [record for record in self.records() if record["method"] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertTrue(posts[0]["url"].endswith("/devices/living:executeCommand"))

    def test_site_mismatched_readback_does_not_report_group_success(self) -> None:
        environment = self.site_fixture()
        result = self.run_nest("eco-site", "cabin", "on", FAKE_SITE_IGNORE_ID="living", **environment)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Set Philly Living Room", result.stdout)
        self.assertIn("Eco verification failed for Philly Living Room", result.stderr)

    def test_site_off_and_invalid_arguments(self) -> None:
        environment = self.site_fixture()
        result = self.run_nest("eco-site", "cabin", "off", **environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(record["method"] == "POST" for record in self.records()))
        for arguments in [("cabin",), ("unknown", "on"), ("cabin", "bad"), ("cabin", "on", "--force")]:
            with self.subTest(arguments=arguments):
                self.log.unlink(missing_ok=True)
                result = self.run_nest("eco-site", *arguments, **environment)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.records(), [])

    def test_set_prints_success_only_after_matching_readback(self) -> None:
        self.write_device_response(
            {
                "traits": {
                    "sdm.devices.traits.ThermostatTemperatureSetpoint": {
                        "heatCelsius": 22.2222
                    }
                }
            }
        )

        result = self.run_nest("set", "Bedroom", "72")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Set Bedroom to 72°F", result.stdout)
        post = next(record for record in self.records() if record["method"] == "POST")
        payload = json.loads(post["body"])
        self.assertEqual(
            payload["command"],
            "sdm.devices.commands.ThermostatTemperatureSetpoint.SetHeat",
        )
        self.assertAlmostEqual(payload["params"]["heatCelsius"], 22.222222, places=5)
        readbacks = [
            record for record in self.records() if record["url"].endswith("/devices/dev1")
        ]
        self.assertEqual(len(readbacks), 1)

    def test_all_mutation_types_verify_their_own_postcondition(self) -> None:
        cases = (
            (
                ("mode", "Bedroom", "OFF"),
                {"sdm.devices.traits.ThermostatMode": {"mode": "OFF"}},
                "Set Bedroom mode to OFF",
            ),
            (
                ("eco", "Bedroom", "off"),
                {"sdm.devices.traits.ThermostatEco": {"mode": "OFF"}},
                "Bedroom eco is already OFF",
            ),
        )
        for arguments, traits, success_text in cases:
            with self.subTest(arguments=arguments):
                self.log.unlink(missing_ok=True)
                self.write_device_response({"traits": traits})
                result = self.run_nest(*arguments)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(success_text, result.stdout)
                self.assertEqual(
                    len(
                        [
                            record
                            for record in self.records()
                            if record["url"].endswith("/devices/dev1")
                        ]
                    ),
                    1,
                )

    def test_eco_skips_post_when_requested_state_is_already_satisfied(self) -> None:
        self.write_device_response(
            {
                "traits": {
                    "sdm.devices.traits.ThermostatEco": {"mode": "MANUAL_ECO"}
                }
            }
        )

        result = self.run_nest("eco", "Bedroom", "on")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("eco is already MANUAL_ECO", result.stdout)
        self.assertFalse(
            any(record["method"] == "POST" for record in self.records())
        )

    def test_eco_recovers_failed_post_only_after_matching_readback(self) -> None:
        self.write_device_response(
            {
                "traits": {
                    "sdm.devices.traits.ThermostatEco": {"mode": "MANUAL_ECO"}
                }
            }
        )

        result = self.run_nest(
            "eco",
            "Bedroom",
            "on",
            FAKE_CURL_MODE="post_fail_then_match",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("confirmed after API error", result.stdout)
        self.assertEqual(
            len([record for record in self.records() if record["method"] == "POST"]),
            1,
        )
        self.assertEqual(
            len(
                [
                    record
                    for record in self.records()
                    if record["url"].endswith("/devices/dev1")
                ]
            ),
            2,
        )

    def test_mismatched_readback_is_bounded_and_never_prints_success(self) -> None:
        self.write_device_response(
            {
                "traits": {
                    "sdm.devices.traits.ThermostatTemperatureSetpoint": {
                        "heatCelsius": 10
                    }
                }
            }
        )

        result = self.run_nest("set", "Bedroom", "72")

        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Set Bedroom", result.stdout)
        self.assertIn("could not be verified", result.stderr)
        readbacks = [
            record for record in self.records() if record["url"].endswith("/devices/dev1")
        ]
        self.assertEqual(len(readbacks), 2)

    def test_invalid_error_and_failed_post_responses_never_print_success(self) -> None:
        for mode in ("post_invalid", "post_error", "post_fail"):
            with self.subTest(mode=mode):
                self.log.unlink(missing_ok=True)
                result = self.run_nest(
                    "mode",
                    "Bedroom",
                    "OFF",
                    FAKE_CURL_MODE=mode,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("Set Bedroom", result.stdout)
                self.assertNotIn("private", result.stdout + result.stderr)
                self.assertEqual(
                    [
                        record
                        for record in self.records()
                        if record["url"].endswith("/devices/dev1")
                    ],
                    [],
                )

    def test_malformed_private_cache_fails_explicitly_before_curl(self) -> None:
        self.cache.write_text("NEST_PROJECT_ID='unterminated\n", encoding="utf-8")
        self.cache.chmod(0o600)

        result = self.run_nest("raw")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("secrets cache is malformed", result.stderr)
        self.assertEqual(self.records(), [])

    def test_weather_has_no_literal_location_and_uses_protected_cache(self) -> None:
        source = NEST.read_text(encoding="utf-8")
        coordinate_literals = re.findall(
            r"(?<![A-Za-z0-9_.])-?\d{1,3}\.\d{4,}(?![A-Za-z0-9_.])",
            source,
        )
        self.assertEqual(coordinate_literals, [])
        self.assertNotIn("DEFAULT_LAT", source)
        self.assertNotIn("DEFAULT_LON", source)

        result = self.run_nest("weather")

        self.assertEqual(result.returncode, 0, result.stderr)
        request = next(
            record
            for record in self.records()
            if "api.open-meteo.com" in record["url"]
        )
        self.assertIn("latitude=40.1234", request["url"])
        self.assertIn("longitude=-70.5678", request["url"])

    def test_readings_use_active_eco_limits_without_fabricating_targets(self):
        for command in ("cielo", "mysa", "midea-ac", "airthings"):
            self._write_executable(self.fake_bin / command, "#!/bin/sh\nexit 1\n")

        def thermostat(room, mode="HEAT", *, eco=None, standard=None):
            traits = {
                "sdm.devices.traits.ThermostatMode": {"mode": mode},
                "sdm.devices.traits.Temperature": {"ambientTemperatureCelsius": 18},
                "sdm.devices.traits.ThermostatHvac": {"status": "OFF"},
            }
            if eco is not None:
                traits["sdm.devices.traits.ThermostatEco"] = {"mode": "MANUAL_ECO", **eco}
            if standard is not None:
                traits["sdm.devices.traits.ThermostatTemperatureSetpoint"] = standard
            return {"parentRelations": [{"displayName": room}], "traits": traits}

        devices = [
            thermostat("Active", eco={"heatCelsius": 13.9, "coolCelsius": 27}),
            thermostat("Standard", eco={"mode": "OFF", "heatCelsius": 12},
                       standard={"heatCelsius": 20}),
            thermostat("Missing", eco={"coolCelsius": 26}, standard={"heatCelsius": 22}),
            thermostat("Absent"),
            thermostat("Cooling", "COOL", eco={"heatCelsius": 10, "coolCelsius": 25}),
            thermostat("Inactive", "OFF", standard={"heatCelsius": 21}),
            thermostat("Dual", "HEATCOOL", standard={"heatCelsius": 16, "coolCelsius": 25}),
            thermostat("Invalid", eco={"heatCelsius": True}),
        ]
        self.write_device_response({"devices": devices})
        env = {"FAKE_DEVICES_FILE": str(self.device_response)}
        status = self.run_nest("status", **env)
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertRegex(status.stdout, r"Active +64.4°F +set:57.0°F +HEAT +ECO")
        self.assertIn("set:—", status.stdout)
        self.assertNotIn("set:32", status.stdout)
        result = self.run_nest("snapshot", **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        history, = (self.home / ".openclaw/nest-history").glob("*.jsonl")
        snapshot = json.loads(history.read_text())
        rows = {room["room"]: room for room in snapshot["rooms"]}
        self.assertEqual(rows["Active"]["eco"], "MANUAL_ECO")
        self.assertEqual(rows["Active"]["setpoint_f"], 57)
        self.assertEqual(rows["Standard"]["setpoint_f"], 68)
        self.assertEqual(rows["Cooling"]["setpoint_f"], 77)
        self.assertEqual(rows["Dual"]["setpoint_c"], 16)
        for name in ("Missing", "Absent", "Inactive", "Invalid"):
            self.assertIsNone(rows[name]["setpoint_f"])
            self.assertIsNone(rows[name]["setpoint_c"])
        legacy = dict(rows["Active"], setpoint_c=0, setpoint_f=32)
        with history.open("a") as stream:
            stream.write(json.dumps(dict(snapshot, rooms=[legacy])) + "\n")
        report = self.run_nest("history")
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertNotIn("32.0°F", report.stdout)
        self.assertIn("57.0°F", report.stdout)
        self.assertFalse(any("executeCommand" in row["url"] for row in self.records()))

    def test_failed_nest_still_appends_independent_climate_observations(self):
        for command in ("cielo", "midea-ac", "airthings"):
            self._write_executable(self.fake_bin / command, "#!/bin/sh\nexit 1\n")
        self._write_executable(self.fake_bin / "mysa",
            """#!/bin/sh
echo '{"devices":[{"name":"Office","temp_f":69,"setpoint_f":67,"duty_pct":5}]}'
""")
        invalid = self.root / "devices.json"
        invalid.write_text('{"error":"unavailable"}')
        result = self.run_nest("snapshot", FAKE_DEVICES_FILE=str(invalid))
        self.assertNotEqual(result.returncode, 0)
        files = list((self.home / ".openclaw/nest-history").glob("*.jsonl"))
        self.assertEqual(len(files), 1, result.stderr)
        record = json.loads(files[0].read_text())
        self.assertIn("nest", record["missing_sources"])
        self.assertEqual(record["rooms"][0]["source"], "mysa")
        self.assertTrue(record["weather"])

    def test_snapshot_keeps_cielo_mysa_midea_and_airthings_sources(self) -> None:
        self._write_executable(
            self.fake_bin / "cielo",
            """#!/bin/sh
printf '%s\n' '[{"deviceName":"Bedroom","deviceStatus":1,"latEnv":{"temp":76,"humidity":55},"latestAction":{"temp":"72","mode":"cool","power":"on"}}]'
""",
        )
        self._write_executable(
            self.fake_bin / "mysa",
            """#!/bin/sh
printf '%s\n' '{"devices":[{"name":"Cat Room","temp_f":71.5,"humidity":42,"setpoint_f":68,"duty_pct":15}]}'
""",
        )
        self._write_executable(
            self.fake_bin / "midea-ac",
            """#!/bin/sh
printf '%s\n' '{"ok":true,"devices":[{"alias":"cabin-air-conditioner","site":"cabin","online":true,"power":true,"mode":"cool","target_temperature_f":74.3,"indoor_temperature_f":73.4,"humidity_percent":null,"fan":50,"eco":true,"error_code":0,"energy":{"realtime_power_w":53.4}},{"alias":"cabin-lil-air-conditioner","site":"cabin","online":false,"error":"not_discovered"}]}'
""",
        )
        self._write_executable(
            self.fake_bin / "airthings",
            """#!/bin/sh
printf '%s\n' '{"ok":true,"devices":[{"alias":"cabin-living-room-airthings","site":"cabin","room":"Living Room","model":"Wave Enhance","online":true,"cached":false,"temperature_c":21.27,"temperature_f":70.3,"humidity_percent":33.8,"co2_ppm":732,"voc_ppb":277,"pressure_hpa":975.0,"noise_dba":39,"light_lux":1,"battery_percent":81,"air_quality":{"overall":"fair","co2":"good","voc":"fair","humidity":"good"}}]}'
""",
        )

        result = self.run_nest("snapshot")

        self.assertEqual(result.returncode, 0, result.stderr)
        history_files = list((self.home / ".openclaw" / "nest-history").glob("*.jsonl"))
        self.assertEqual(len(history_files), 1)
        snapshot = json.loads(history_files[0].read_text(encoding="utf-8"))
        rooms = {room["room"]: room for room in snapshot["rooms"]}
        self.assertEqual(rooms["19Crosstown Bedroom"]["source"], "cielo")
        self.assertEqual(rooms["19Crosstown Bedroom"]["temp_f"], 76.0)
        self.assertEqual(rooms["19Crosstown Cat Room"]["source"], "mysa")
        self.assertEqual(rooms["19Crosstown Cat Room"]["duty_pct"], 15.0)
        self.assertEqual(rooms["Air Conditioner"]["source"], "midea")
        self.assertEqual(rooms["Air Conditioner"]["temp_f"], 73.4)
        self.assertEqual(rooms["Air Conditioner"]["setpoint_f"], 74.3)
        self.assertEqual(rooms["Air Conditioner"]["hvac"], "COOLING")
        self.assertEqual(rooms["Air Conditioner"]["eco"], "ON")
        self.assertEqual(rooms["Air Conditioner"]["fan"], 50)
        self.assertEqual(rooms["Air Conditioner"]["power_w"], 53.4)
        self.assertIsNone(rooms["Air Conditioner"]["humidity"])
        self.assertEqual(rooms["Lil Air Conditioner"]["source"], "midea")
        self.assertEqual(rooms["Lil Air Conditioner"]["connectivity"], "OFFLINE")
        self.assertIsNone(rooms["Lil Air Conditioner"]["temp_f"])
        airthings_room = next(
            room
            for room in snapshot["rooms"]
            if room["room"] == "Living Room" and room["source"] == "airthings"
        )
        self.assertEqual(airthings_room["temp_f"], 70.3)
        self.assertEqual(airthings_room["co2_ppm"], 732)
        self.assertEqual(airthings_room["voc_ppb"], 277)
        self.assertEqual(airthings_room["battery_percent"], 81)
        self.assertEqual(airthings_room["air_quality"]["overall"], "fair")
        self.assertIsNone(airthings_room["setpoint_f"])
        self.assertIsNone(airthings_room["hvac"])

    def test_secure_location_file_overrides_protected_cache(self) -> None:
        self._write_assignments(
            self.location_file,
            {"NEST_LAT": "41.4321", "NEST_LON": "-71.8765"},
        )

        result = self.run_nest("weather")

        self.assertEqual(result.returncode, 0, result.stderr)
        request = next(
            record
            for record in self.records()
            if "api.open-meteo.com" in record["url"]
        )
        self.assertIn("latitude=41.4321", request["url"])
        self.assertIn("longitude=-71.8765", request["url"])

    def test_insecure_location_file_is_rejected_before_curl(self) -> None:
        self._write_assignments(
            self.location_file,
            {"NEST_LAT": "41.4321", "NEST_LON": "-71.8765"},
        )
        self.location_file.chmod(0o644)

        result = self.run_nest("weather")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("owner-only with mode 0600", result.stderr)
        self.assertEqual(self.records(), [])

    def test_invalid_location_coordinates_are_rejected_before_curl(self) -> None:
        for values in (
            {"NEST_LAT": "north", "NEST_LON": "-71.8765"},
            {"NEST_LAT": "", "NEST_LON": "-71.8765"},
        ):
            with self.subTest(values=values):
                self._write_assignments(self.location_file, values)
                self.log.unlink(missing_ok=True)

                result = self.run_nest("weather")

                self.assertNotEqual(result.returncode, 0)
                self.assertIn("invalid fallback coordinates", result.stderr)
                self.assertEqual(self.records(), [])

    def test_oauth_error_body_is_rejected_without_disclosure_or_cache_write(self) -> None:
        self.access_token.unlink()

        result = self.run_nest("raw", FAKE_CURL_MODE="oauth_error")

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.access_token.exists())
        self.assertNotIn("private oauth detail", result.stdout + result.stderr)
        self.assertIn("Error refreshing Nest access token", result.stderr)

    def test_camera_room_is_data_not_python_source(self) -> None:
        marker = self.root / "interpolation-ran"
        room = (
            "x';__import__('pathlib').Path("
            + repr(str(marker))
            + ").write_text('owned');#"
        )

        result = self.run_nest("camera", "snap", room)

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(marker.exists())
        source = NEST.read_text(encoding="utf-8")
        self.assertNotIn("query = '$room'", source)
        self.assertNotIn("hours = int('$hours')", source)
        self.assertNotRegex(source, r"python3 -c \"print\(round\(\$1")


if __name__ == "__main__":
    unittest.main()
