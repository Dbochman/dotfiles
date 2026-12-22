"""Offline tests of the agent CLI and shared vacancy reader."""

from datetime import datetime, timedelta, timezone
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

CLI = Path(__file__).resolve().parents[1] / "bin/presence"
loader = importlib.machinery.SourceFileLoader("presence_cli", str(CLI))
cli = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(cli)


class PresenceReaderTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.state = {
            "timestamp": self.now.isoformat(),
            "people": {"Julia": {"location": "crosstown"}, "Potato": {"private": "never_emit"}},
            "cabin": {"fresh": True, "occupancy": "confirmed_vacant"},
            "crosstown": {"fresh": True, "occupancy": "occupied"},
        }
        self.write("state.json", self.state)
        self.scan("cabin", self.now)
        self.scan("crosstown", self.now, True)

    def write(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value))
        path.chmod(0o600)

    def scan(self, site, at, seen=False):
        data = {"location": site, "timestamp": at.isoformat(), "private": "never_emit",
                "presence": {"Julia": {"present": seen}, "Dylan": {"present": False}}}
        self.write(site + "-scan.json", data)
        return data

    def snapshot(self):
        return cli.Presence(self.root / "state.json", self.now)

    def test_stale_newer_or_conflicting_input_blocks_vacancy(self):
        self.assertEqual(self.snapshot().modes["cabin"], "vacant")
        for minutes, seen, code in ((-31, False, "presence_stale"), (1, False, "presence_updating"),
                                    (10, False, "presence_future"), (0, True, "presence_conflict")):
            self.scan("cabin", self.now + timedelta(minutes=minutes), seen)
            snapshot = self.snapshot()
            self.assertEqual(snapshot.modes["cabin"], "uncertain")
            self.assertEqual(snapshot.freshness["sites"]["cabin"]["error_code"], code)
        self.state["cabin"]["observedAt"] = self.now.isoformat()
        self.write("state.json", self.state)
        self.scan("cabin", self.now - timedelta(minutes=1))
        self.assertFalse(self.snapshot().current)

    def test_bad_state_never_claims_vacancy(self):
        for invalid in ([], None, {"timestamp": self.now.isoformat(), "cabin": []}):
            self.write("state.json", invalid)
            self.assertEqual(self.snapshot().modes["cabin"], "uncertain")

    def test_status_separates_sticky_from_direct_and_limits_history(self):
        self.state["cabin"]["occupancy"] = "occupied"
        self.write("state.json", self.state)
        self.scan("cabin", self.now, True)
        result = cli.status(self.snapshot())
        self.assertTrue(result["people"]["Julia"]["ambiguous"])
        self.assertEqual(result["people"]["Julia"]["last_assigned"], "crosstown")
        self.assertNotIn("never_emit", json.dumps(result))
        self.write("events.json", [
            {"timestamp": self.now.isoformat(), "person": "Julia", "from": "cabin",
             "to": "crosstown", "event": "relocated", "secret": "never_emit"},
            {"timestamp": self.now.isoformat(), "person": "Potato", "event": "relocated"},
        ])
        with patch.object(cli, "ROOT", self.root):
            history = cli.history("24h", self.now)
        self.assertEqual(len(history["events"]), 1)
        self.assertNotIn("never_emit", json.dumps(history))

    def test_observe_requires_exact_contract_and_filters_output(self):
        scanner = self.root / cli.SCANNER
        scanner.parent.mkdir(parents=True)
        scanner.write_text(cli.CONTRACT + "-legacy\n")
        with patch.object(cli.Path, "home", return_value=self.root), patch.object(cli.subprocess, "run") as run:
            with self.assertRaises(ValueError):
                cli.observe("cabin")
            run.assert_not_called()
            scanner.write_text(cli.CONTRACT + "\n")
            run.return_value = Mock(stdout=json.dumps(self.scan("cabin", self.now)))
            self.assertNotIn("never_emit", json.dumps(cli.observe("cabin")))
            self.assertEqual(run.call_args.args[0][-2:], ["observe", "cabin"])
            run.return_value = Mock(stdout=json.dumps(self.scan("crosstown", self.now)))
            cli.observe("crosstown")
            remote = run.call_args.args[0][-1]
            self.assertIn(cli.CONTRACT, remote)
            self.assertIn("&&", remote)
            self.assertTrue(remote.endswith("observe crosstown"))
