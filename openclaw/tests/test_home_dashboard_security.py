#!/usr/bin/env python3
"""Fake-only security contract tests for the home control dashboard."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import importlib.util
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
DASHBOARD_PATH = REPO_ROOT / "openclaw" / "bin" / "home-dashboard.py"


def load_dashboard(temp_home: Path):
    spec = importlib.util.spec_from_file_location(
        "home_dashboard_security_test", DASHBOARD_PATH
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {DASHBOARD_PATH}")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {"HOME": str(temp_home)}):
        spec.loader.exec_module(module)
    return module


class HandlerHarness:
    def __init__(self, module, *, path="/", headers=None, body=b"") -> None:
        self.status = None
        self.response_headers: list[tuple[str, str]] = []
        self.handler = object.__new__(module.DashboardHandler)
        self.handler.path = path
        self.handler.headers = headers or {}
        self.handler.rfile = BytesIO(body)
        self.handler.wfile = BytesIO()
        self.handler.send_response = self._send_response
        self.handler.send_header = self._send_header
        self.handler.end_headers = lambda: None

    def _send_response(self, status, *_args, **_kwargs) -> None:
        self.status = status

    def _send_header(self, name, value) -> None:
        self.response_headers.append((name, value))

    @property
    def body(self) -> bytes:
        return self.handler.wfile.getvalue()

    @property
    def header_names(self) -> set[str]:
        return {name.casefold() for name, _value in self.response_headers}


class HomeDashboardSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.dashboard = load_dashboard(Path(self.tempdir.name))

    def command_request(self, *, token=None, origin="http://dashboard.test:8558"):
        body = json.dumps(
            {
                "device": "petlibro",
                "action": "feed",
                "args": {"portions": 2},
            }
        ).encode()
        headers = {
            "Content-Length": str(len(body)),
            "Content-Type": "application/json",
            "Host": "dashboard.test:8558",
        }
        if origin is not None:
            headers["Origin"] = origin
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        return HandlerHarness(
            self.dashboard,
            path="/api/command",
            headers=headers,
            body=body,
        )

    def test_lan_read_binding_is_preserved(self) -> None:
        self.assertEqual(self.dashboard.BIND_HOST, "0.0.0.0")

    def test_html_embeds_ephemeral_token_and_disables_caching(self) -> None:
        harness = HandlerHarness(self.dashboard)

        harness.handler._serve_html()

        text = harness.body.decode()
        self.assertEqual(harness.status, 200)
        self.assertIn(
            f"const MUTATION_TOKEN = {json.dumps(self.dashboard.MUTATION_TOKEN)};",
            text,
        )
        self.assertNotIn(self.dashboard.MUTATION_TOKEN_PLACEHOLDER, text)
        self.assertIn("'Authorization': `Bearer ${MUTATION_TOKEN}`", text)
        self.assertIn(("Cache-Control", "no-store"), harness.response_headers)
        self.assertIn(("X-Frame-Options", "DENY"), harness.response_headers)
        self.assertNotIn("access-control-allow-origin", harness.header_names)

    def test_mutation_requires_bearer_before_command_execution(self) -> None:
        harness = self.command_request()
        with patch.object(self.dashboard, "execute_command") as execute:
            harness.handler.do_POST()

        self.assertEqual(harness.status, 401)
        execute.assert_not_called()
        self.assertIn(("WWW-Authenticate", "Bearer"), harness.response_headers)
        self.assertNotIn("access-control-allow-origin", harness.header_names)

    def test_same_origin_bearer_allows_ui_and_header_only_clients(self) -> None:
        for origin in ("http://dashboard.test:8558", None):
            with self.subTest(origin=origin):
                harness = self.command_request(
                    token=self.dashboard.MUTATION_TOKEN,
                    origin=origin,
                )
                with patch.object(
                    self.dashboard,
                    "execute_command",
                    return_value=(200, {"success": True}),
                ) as execute:
                    harness.handler.do_POST()

                self.assertEqual(harness.status, 200)
                execute.assert_called_once()
                self.assertNotIn("access-control-allow-origin", harness.header_names)

    def test_cross_origin_mutation_is_denied_even_with_token(self) -> None:
        harness = self.command_request(
            token=self.dashboard.MUTATION_TOKEN,
            origin="https://attacker.invalid",
        )
        with patch.object(self.dashboard, "execute_command") as execute:
            harness.handler.do_POST()

        self.assertEqual(harness.status, 403)
        execute.assert_not_called()

    def test_preflight_and_json_responses_do_not_enable_wildcard_cors(self) -> None:
        options = HandlerHarness(self.dashboard)
        options.handler.do_OPTIONS()
        self.assertEqual(options.status, 204)
        self.assertNotIn("access-control-allow-origin", options.header_names)
        self.assertNotIn("access-control-allow-headers", options.header_names)

        response = HandlerHarness(self.dashboard)
        response.handler._respond(200, {"ok": True})
        self.assertNotIn("access-control-allow-origin", response.header_names)

    def test_device_builders_are_exact_and_bounded(self) -> None:
        commands = self.dashboard.COMMANDS
        self.assertEqual(
            commands["hue_crosstown"]["automation_disable"](
                {"name": "Potato Nightlight"}
            ),
            [
                "hue",
                "--crosstown",
                "automation",
                "disable",
                "Potato Nightlight",
            ],
        )
        self.assertEqual(
            commands["nest"]["set"]({"room": "Bedroom", "temp": "72"}),
            ["nest", "set", "Bedroom", "72"],
        )
        self.assertEqual(
            commands["nest"]["mode"]({"room": "Living Room", "mode": "OFF"}),
            ["nest", "mode", "Living Room", "OFF"],
        )
        self.assertEqual(
            commands["nest"]["eco"]({"room": "Solarium"}),
            ["nest", "eco", "Solarium", "on"],
        )
        self.assertEqual(
            commands["nest_camera"]["snap"]({"room": "laundry"}),
            [
                "nest",
                "camera",
                "snap",
                "laundry",
                str(Path(self.dashboard.CAMERA_SNAP_DIR) / "laundry.jpg"),
            ],
        )
        self.assertEqual(
            commands["midea"]["on"]({"alias": "cabin-air-conditioner"}),
            ["midea-ac", "on", "cabin-air-conditioner"],
        )
        self.assertEqual(
            commands["midea"]["temperature"](
                {"alias": "cabin-lil-air-conditioner", "temp": "72"}
            ),
            ["midea-ac", "temperature", "cabin-lil-air-conditioner", "72"],
        )
        self.assertEqual(
            commands["midea"]["mode"](
                {"alias": "cabin-air-conditioner", "mode": "cool"}
            ),
            ["midea-ac", "mode", "cabin-air-conditioner", "cool"],
        )
        self.assertEqual(
            commands["midea"]["fan"](
                {"alias": "cabin-air-conditioner", "fan": "silent"}
            ),
            ["midea-ac", "fan", "cabin-air-conditioner", "silent"],
        )
        self.assertEqual(
            commands["midea"]["eco"](
                {"alias": "cabin-air-conditioner", "state": "off"}
            ),
            ["midea-ac", "eco", "cabin-air-conditioner", "off"],
        )
        for portions in (1, "2", 3):
            with self.subTest(portions=portions):
                self.assertEqual(
                    commands["petlibro"]["feed"]({"portions": portions})[-1],
                    str(portions),
                )
        self.assertEqual(
            commands["eightsleep"]["on"](
                {"location": "cabin", "side": "julia"}
            ),
            ["8sleep", "--location", "cabin", "on", "julia"],
        )
        self.assertEqual(
            commands["eightsleep"]["temp"](
                {"location": "crosstown", "side": "dylan", "level": "-30"}
            ),
            ["8sleep", "--location", "crosstown", "temp", "dylan", "-30"],
        )

    def test_malicious_or_near_match_arguments_never_spawn(self) -> None:
        cases = (
            {"device": "petlibro", "action": "feed", "args": {"portions": 4}},
            {"device": "petlibro", "action": "feed", "args": {"portions": "2; id"}},
            {"device": "petlibro", "action": "feed ", "args": {"portions": 2}},
            {"device": "nest", "action": "set", "args": {"room": "Bed", "temp": 72}},
            {"device": "nest", "action": "set", "args": {"room": "Bedroom", "temp": "nan"}},
            {"device": "nest", "action": "mode", "args": {"room": "Bedroom", "mode": "heat"}},
            {"device": "nest", "action": "eco", "args": {"room": "Bedroom", "mode": "OFF"}},
            {"device": "nest_camera", "action": "snap", "args": {"room": "../../tmp"}},
            {"device": "midea", "action": "on", "args": {"alias": "air-conditioner"}},
            {"device": "midea", "action": "on", "args": {"alias": "cabin-air-conditioner; id"}},
            {"device": "midea", "action": "temperature", "args": {"alias": "cabin-air-conditioner", "temp": "nan"}},
            {"device": "midea", "action": "temperature", "args": {"alias": "cabin-air-conditioner", "temp": 59}},
            {"device": "midea", "action": "mode", "args": {"alias": "cabin-air-conditioner", "mode": "Cool"}},
            {"device": "midea", "action": "fan", "args": {"alias": "cabin-air-conditioner", "fan": "turbo"}},
            {"device": "midea", "action": "eco", "args": {"alias": "cabin-air-conditioner", "state": True}},
            {"device": "hue_crosstown", "action": "automation_disable", "args": {"name": "Potato"}},
            {"device": "hue_cabin", "action": "automation_enable", "args": {"name": "Potato Nightlight"}},
            {"device": "eightsleep", "action": "on", "args": {"location": "elsewhere", "side": "dylan"}},
            {"device": "eightsleep", "action": "off", "args": {"location": "cabin", "side": "left"}},
            {"device": "eightsleep", "action": "temp", "args": {"location": "cabin", "side": "julia", "level": 101}},
            {"device": "eightsleep", "action": "temp", "args": {"location": "cabin", "side": "julia", "level": "0; id"}},
        )
        with patch.object(self.dashboard.subprocess, "run") as run:
            for payload in cases:
                with self.subTest(payload=payload):
                    status, response = self.dashboard.execute_command(payload)
                    self.assertEqual(status, 400)
                    self.assertFalse(response["success"])
        run.assert_not_called()

    def write_nest(self, stamp, *rooms):
        directory = Path(self.dashboard.NEST_HISTORY_DIR)
        directory.mkdir(parents=True, exist_ok=True)
        record = {"timestamp": stamp.isoformat().replace("+00:00", "Z"), "rooms": rooms}
        with (directory / f"{stamp.date()}.jsonl").open("a") as handle:
            handle.write(json.dumps(record) + "\n")

    def test_nest_uses_latest_thermostat_across_utc_rollover_and_sensor_backfills(self):
        now = datetime(2026, 12, 14, 0, 5, tzinfo=timezone.utc)
        room = {"source": "nest", "room": "Philly Solarium", "eco": "MANUAL_ECO"}
        self.write_nest(now, {"source": "airthings", "room": "Sensor"})
        with patch.object(self.dashboard, "datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            self.assertIn("error", self.dashboard.collect_nest())
            clock.now.assert_called_with(timezone.utc)
            self.write_nest(now - timedelta(minutes=10), room)
            self.assertEqual(self.dashboard.collect_nest()["rooms"], [room])
            updated = dict(room, eco="OFF")
            self.write_nest(now, updated)
            self.write_nest(now - timedelta(minutes=1), room)
            self.write_nest(now + timedelta(minutes=1), {"source": "airvalent", "room": "Sensor"})
            with (Path(self.dashboard.NEST_HISTORY_DIR) / f"{now.date()}.jsonl").open("a") as handle:
                handle.write('{"timestamp":')
            self.assertEqual(self.dashboard.collect_nest()["rooms"], [updated])

    def test_nest_temperature_failure_guides_user_without_changing_eco_or_retrying(self):
        now = datetime.now(timezone.utc)
        self.write_nest(now, {"room": "Philly Solarium", "source": "nest", "eco": "MANUAL_ECO"})
        payload = {"device": "nest", "action": "set", "args": {"room": "Solarium", "temp": 65}}
        failed = SimpleNamespace(returncode=1, stdout="",
                                 stderr="Nest API request failed\nNest temperature command failed")
        with patch.object(self.dashboard.subprocess, "run", return_value=failed) as run:
            status, response = self.dashboard.execute_command(payload)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["nest", "set", "Solarium", "65"])
        self.assertEqual(status, 502)
        self.assertFalse(response["success"])
        self.assertIn("Solarium to 65°F", response["error"])
        self.assertIn("Eco Off, then Set Temp", response["error"])
        self.assertEqual(self.dashboard.NEST_CONFIRMED, {})

    def test_nest_error_distinguishes_off_unknown_and_unconfirmed(self):
        payload = {"device": "nest", "action": "set", "args": {"room": "Solarium", "temp": 65}}
        failed = SimpleNamespace(returncode=1, stdout="", stderr="Nest temperature command failed")
        with patch.object(self.dashboard.subprocess, "run", return_value=failed):
            self.write_nest(datetime.now(timezone.utc), {"room": "Philly Bedroom", "eco": "MANUAL_ECO"})
            self.assertIn("Check that Eco is off", self.dashboard.execute_command(payload)[1]["error"])
            self.write_nest(datetime.now(timezone.utc), {"room": "Solarium", "mode": "OFF"})
            self.assertIn("Select Heat", self.dashboard.execute_command(payload)[1]["error"])
            failed.stderr = "The requested Nest state could not be verified"
            self.assertIn("before retrying", self.dashboard.execute_command(payload)[1]["error"])

    def test_nest_confirmed_changes_last_until_newer_snapshot_and_only_affect_selected_room(self):
        now = datetime.now(timezone.utc)
        room = {"room": "Philly Solarium", "source": "nest", "eco": "MANUAL_ECO"}
        bedroom = dict(room, room="Philly Bedroom")
        self.write_nest(now - timedelta(minutes=5), room, bedroom)
        success = SimpleNamespace(returncode=0, stdout="", stderr="")
        with patch.object(self.dashboard.subprocess, "run", return_value=success) as run:
            for action, args in (("eco", {"mode": "off"}), ("set", {"temp": 65})):
                code, _ = self.dashboard.execute_command({
                    "device": "nest", "action": action, "args": {"room": "Solarium", **args}})
                self.assertEqual(code, 200)
            solarium, other = self.dashboard.collect_nest()["rooms"]
            self.assertEqual(run.call_count, 2)
        self.assertEqual(solarium["confirmed"], {"eco": "OFF", "setpoint_f": 65})
        self.assertEqual(other, bedroom)
        self.write_nest(now + timedelta(minutes=10), room)
        self.assertEqual(self.dashboard.collect_nest()["rooms"], [room])

    def test_midea_collector_uses_safe_json_status_contract(self) -> None:
        expected = {"ok": True, "devices": []}
        with patch.object(
            self.dashboard,
            "_run_cli",
            return_value=expected,
        ) as run:
            result = self.dashboard.collect_midea()

        self.assertEqual(result, expected)
        run.assert_called_once_with(
            ["midea-ac", "status", "--json"],
            parse_json=True,
        )

    def test_eightsleep_collector_and_ui_use_two_pod_contract(self) -> None:
        expected = {"ok": True, "locations": {"crosstown": {}, "cabin": {}}}
        with patch.object(
            self.dashboard,
            "_run_cli",
            return_value=expected,
        ) as run:
            result = self.dashboard.collect_8sleep()

        self.assertEqual(result, expected)
        run.assert_called_once_with(["8sleep", "overview"], parse_json=True)

        html = self.dashboard.DASHBOARD_HTML
        self.assertIn('id="eightSleepCrosstownContent"', html)
        self.assertIn('id="eightSleepCabinContent"', html)
        self.assertIn('value="crosstown"', html)
        self.assertIn('value="cabin"', html)
        self.assertIn("routingState", html)
        self.assertIn("renderEightSleep(data['8sleep'], 'cabin')", html)
        self.assertIn("syncEightSleepControls(data['8sleep'], 'cabin')", html)
        self.assertIn("option.disabled = routing !== 'home'", html)

    def test_hue_collector_combines_rooms_and_safe_automation_inventory(self) -> None:
        with patch.object(
            self.dashboard,
            "_run_cli",
            side_effect=[
                {"raw": "Bedroom  OFF  0%  1 lights  400 mired"},
                {
                    "ok": True,
                    "site": "crosstown",
                    "automations": [
                        {
                            "name": "Potato Nightlight",
                            "enabled": True,
                            "status": "running",
                            "schedule": {"recurrence": "daily", "when": "22:00"},
                        }
                    ],
                },
                {
                    "ok": True,
                    "automation_suspensions": {
                        "active_sites": ["crosstown"],
                        "latest": {"outcome": "suspended"},
                    },
                },
            ],
        ):
            result = self.dashboard.collect_hue_crosstown()

        self.assertEqual(result["automations"][0]["name"], "Potato Nightlight")
        self.assertNotIn("id", result["automations"][0])
        self.assertTrue(result["vacancy_automation"]["active"])

    def test_hue_ui_renders_guarded_automation_controls(self) -> None:
        html = self.dashboard.DASHBOARD_HTML

        self.assertIn("function renderHue(result, device)", html)
        self.assertIn("automation_disable", html)
        self.assertIn("automation_enable", html)
        self.assertIn("Vacancy management is active", html)
        self.assertIn('class="automation-disclosure"', html)
        self.assertIn("automationOpen: Object.create(null)", html)
        self.assertIn("state.automationOpen[device] === true ? ' open' : ''", html)
        self.assertIn("function syncAutomationDisclosures()", html)
        self.assertIn("Vacancy managed", html)

    def test_mobile_layout_uses_single_column_touch_friendly_controls(self) -> None:
        html = self.dashboard.DASHBOARD_HTML

        self.assertIn("@media (max-width: 600px)", html)
        self.assertIn("grid-template-columns: minmax(0, 1fr)", html)
        self.assertIn("min-height: 44px", html)
        self.assertIn("@media (max-width: 360px)", html)

    def test_midea_ui_is_source_specific_and_exact_alias_only(self) -> None:
        html = self.dashboard.DASHBOARD_HTML

        self.assertIn('id="mideaContent"', html)
        self.assertIn('data-device="midea"', html)
        self.assertIn('value="cabin-air-conditioner"', html)
        self.assertIn('value="cabin-lil-air-conditioner"', html)
        self.assertIn(
            "filter((room) => !room.source || room.source === 'nest')",
            html,
        )
        self.assertIn("else if (device === 'midea')", html)
        self.assertIn("data.result && data.result.status", html)

    def test_midea_command_reuses_verified_readback_without_second_poll(self) -> None:
        self.dashboard.STATUS_CACHE["midea"] = {
            "data": {
                "ok": True,
                "devices": [
                    {"alias": "cabin-air-conditioner", "online": True, "mode": "cool"},
                    {"alias": "cabin-lil-air-conditioner", "online": True, "mode": "cool"},
                ],
            },
            "timestamp": 1,
        }
        verified = {
            "ok": True,
            "alias": "cabin-air-conditioner",
            "command": "mode",
            "changed": True,
            "verified": True,
            "status": {
                "alias": "cabin-air-conditioner",
                "online": True,
                "mode": "fan",
            },
        }
        completed = SimpleNamespace(
            returncode=0,
            stdout=json.dumps(verified),
            stderr="",
        )

        with patch.object(
            self.dashboard.subprocess,
            "run",
            return_value=completed,
        ) as run:
            status, response = self.dashboard.execute_command(
                {
                    "device": "midea",
                    "action": "mode",
                    "args": {"alias": "cabin-air-conditioner", "mode": "fan"},
                }
            )

        self.assertEqual(status, 200)
        self.assertTrue(response["success"])
        self.assertEqual(response["result"], verified)
        run.assert_called_once_with(
            ["midea-ac", "mode", "cabin-air-conditioner", "fan"],
            capture_output=True,
            timeout=self.dashboard.COMMAND_TIMEOUT_SECONDS,
            text=True,
        )
        cached = self.dashboard.STATUS_CACHE["midea"]["data"]["devices"]
        self.assertEqual(
            {item["alias"]: item["mode"] for item in cached},
            {
                "cabin-air-conditioner": "fan",
                "cabin-lil-air-conditioner": "cool",
            },
        )


if __name__ == "__main__":
    unittest.main()
