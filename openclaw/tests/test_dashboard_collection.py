"""Offline regression tests for dashboard observation times and provider ownership."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import plistlib
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest import mock
from urllib.error import HTTPError

BIN = Path(__file__).resolve().parents[1] / "bin"


def load(name):
    spec = importlib.util.spec_from_file_location(name, BIN / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DashboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        home = mock.patch.dict(os.environ, HOME=temp.name)
        home.start()
        self.addCleanup(home.stop)

    def test_home_never_calls_speakers_implicitly_or_confuses_serving_with_observation(self):
        home = load("home-dashboard")
        speaker = mock.Mock()
        stamp = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
        home.COLLECTORS = {"speakers": speaker, "nest": lambda: {"timestamp": stamp}}
        self.assertEqual(home.collect_status_cached_fast()["meta"]["pending"], ["nest"])
        result = home.collect_status_bundle(refresh=True)
        self.assertEqual(result["cache"]["nest"]["status"], "stale")
        self.assertEqual(result["cache"]["nest"]["observed_at"], stamp)
        home.STATUS_CACHE["nest"]["timestamp"] -= 90
        home.STATUS_CACHE["speakers"] = {"timestamp": time.time() - 700000, "data": {}}
        result = home.collect_status_cached_fast()
        self.assertEqual(result["meta"]["pending"], ["nest"])
        self.assertEqual(result["cache"]["speakers"]["status"], "stale")
        speaker.assert_not_called()

    def test_home_reuses_live_local_status_but_explicit_read_bypasses_projection(self):
        home = load("home-dashboard")
        shared = {"location": "crosstown", "fetchedAt": home._iso_timestamp(),
                  "robots": {"j5": {"private": "hidden"}, "10max": {"battery": 70}}}
        live = mock.Mock(return_value={"raw": "fresh"})
        with mock.patch.object(home, "urlopen", return_value=io.BytesIO(json.dumps(shared).encode())) as request:
            result = home._collect_with_cache("roombas_crosstown", live)[0]
            self.assertEqual(result["devices"][0]["battery"], 70)
            self.assertNotIn("hidden", json.dumps(result))
            self.assertEqual(home._collect_with_cache("roombas_crosstown", live, True)[0]["raw"], "fresh")
            live.assert_called_once()
            request.assert_called_once()

    def test_home_pre_command_read_cannot_repopulate_cache(self):
        home = load("home-dashboard")
        def read():
            home.CACHE_VERSIONS["lock"] += 1
            return {"raw": "old"}
        self.assertIn("error", home._collect_with_cache("lock", read)[0])
        self.assertNotIn("lock", home.STATUS_CACHE)

    def test_cat_cold_reads_coalesce_and_controls_invalidate_inflight_results(self):
        cat = load("cat-dashboard")
        started, finished = threading.Event(), threading.Event()
        def read(_):
            started.set()
            self.assertTrue(finished.wait(3))
            return {"meta": {"timestamp": "test"}, "whisker": {}, "petlibro": {}}
        with mock.patch.object(cat, "_collect_bundle", side_effect=read) as collect, ThreadPoolExecutor(2) as pool:
            first = pool.submit(cat.collect_status)
            self.assertTrue(started.wait(3))
            second = pool.submit(cat.collect_status)
            finished.set()
            self.assertEqual(first.result(), second.result())
            self.assertEqual(collect.call_count, 1)
            started.clear()
            finished.clear()
            pending = pool.submit(cat.collect_status, refresh=True)
            self.assertTrue(started.wait(3))
            with mock.patch.object(cat, "_run_json", return_value={"ok": True}):
                self.assertEqual(cat.execute_command({"device": "whisker", "action": "clean",
                                                     "selector": "cabin-litter-robot"})[0], 200)
            finished.set()
            pending.result()
            self.assertNotIn("bundle", cat.STATUS_CACHE)

    def test_cat_history_is_separate_from_live_schedule_and_private(self):
        cat = load("cat-dashboard")
        selector = "cabin-feeder"
        previous = {"devices": [{"selector": selector, "feedingHistoryReadback": "verified",
                                 "recentScheduledFeedings": [{"occurredAt": "private", "portions": 1}]}]}
        with mock.patch.object(cat, "_run_json", side_effect=[
            [{"selector": selector, "name": "feeder"}],
            {"selector": selector, "success": True, "observedAt": "today",
             "scheduleEnabled": False, "enabledMealCount": 0}
        ]) as provider:
            fresh = cat.collect_petlibro(previous)
            self.assertEqual(provider.call_count, 2)
            self.assertEqual(provider.call_args.args[0][2], "schedule-state")
        self.assertFalse(fresh["devices"][0]["scheduleEnabled"])
        self.assertEqual(fresh["devices"][0]["feedingHistoryReadback"], "verified")
        cat.STATUS_CACHE.update(cached_at=time.monotonic(), bundle={
            "meta": {"timestamp": "test"}, "whisker": {}, "petlibro": fresh})
        self.assertNotIn("private", json.dumps(cat.cached_devices()))
        cat.STATUS_CACHE["cached_at"] -= 90
        self.assertEqual(cat.cached_devices(), {})

    def test_whisker_reuses_only_matching_history_and_current_robot_state(self):
        cat = load("cat-dashboard")
        previous = {"robots": [{"alias": "a", "site": "x", "is_online": True, "recent_activity": [1]}]}
        live = {"robots": [{"alias": "a", "site": "x", "is_online": False}, {"alias": "b", "site": "y"}]}
        with mock.patch.object(cat, "_run_json", return_value=live) as read:
            rows = cat.collect_whisker(previous)["robots"]
            self.assertEqual(read.call_args.args[0][-1], "status")
            self.assertFalse(rows[0]["is_online"])
            self.assertEqual(rows[0]["recent_activity"], [1])
            self.assertNotIn("recent_activity", rows[1])

    def test_roomba_cold_reads_share_a_single_provider_call(self):
        r = load("roomba-dashboard")
        def read():
            time.sleep(0.05)
            return {"robots": {}}
        for source in ("", "cabin_"):
            with mock.patch.object(r, "_read_" + source + "roombas", side_effect=read) as collect:
                with ThreadPoolExecutor(3) as pool:
                    results = list(pool.map(lambda _: getattr(r, "fetch_" + source + "roomba_status")(), range(3)))
                self.assertEqual(collect.call_count, 1)
                self.assertTrue(all(row == results[0] for row in results))

    def test_daily_archive_only_accepts_validated_same_day_metrics(self):
        sleep = load("8sleep-snapshot")
        daily = load("home-state-snapshot")
        now = datetime(2026, 12, 22, 9, tzinfo=daily.LOCAL)
        daily.SLEEP_DIR.mkdir(parents=True, mode=0o700)
        for owner in sleep.OWNERS:
            metrics = {}
            payload = {"side": owner, "days": [{"day": "2026-12-22", "sleepDuration": 24000,
                                              "score": 80, "remPercent": .2, "private": "secret"}]}
            result = sleep.summarize(payload, owner, "2026-12-22", metrics)
            sleep.write_snapshot(daily.SLEEP_DIR, owner, result, now, metrics)
        rows, status = daily.collect_sleep_data(now)
        self.assertEqual(status, "ok")
        self.assertEqual(rows["julia"]["date"], "2026-12-22")
        self.assertEqual(rows["julia"]["rem_pct"], 20)
        self.assertNotIn("secret", json.dumps(rows))
        self.assertEqual(daily.collect_sleep_data(now + timedelta(days=1)), ({}, "unavailable"))
        (daily.SLEEP_DIR / "julia.json").chmod(0o644)
        rows, status = daily.collect_sleep_data(now)
        self.assertEqual(status, "unavailable")
        self.assertNotIn("julia", rows)

    def test_daily_partial_or_empty_result_keeps_current_and_redacts_logs(self):
        d = load("home-state-snapshot")
        d.HISTORY_DIR.mkdir(parents=True)
        d.CURRENT_FILE.write_text("previous")
        output = io.StringIO()
        now = datetime.now(timezone.utc)
        with mock.patch.object(d, "collect_doorbell_battery", return_value=None), \
                mock.patch.object(d, "collect_cat_weights", side_effect=[None, [{"name": "private"}]]), \
                contextlib.redirect_stdout(output):
            for status in ("error", "partial"):
                self.assertEqual(d.snapshot_once(now), 1)
                self.assertEqual(d.CURRENT_FILE.read_text(), "previous")
                receipt = json.loads((d.HISTORY_DIR / "status.json").read_text())
                self.assertEqual(receipt["status"], status)
                self.assertNotIn("private", json.dumps(receipt))
        self.assertNotIn("private", output.getvalue())
        history = next(d.HISTORY_DIR.glob("*.jsonl"))
        self.assertEqual(len(history.read_text().splitlines()), 1)
        self.assertEqual(history.stat().st_mode & 0o777, 0o600)

    def test_finance_failures_are_separate_from_ledger_health_and_bounded(self):
        usage = load("usage-dashboard")
        plaid = load("financial-dashboard-plaid-sync")
        self.assertEqual(plaid.failure_reason(b"private NO_ACCOUNTS detail"), "NO_ACCOUNTS")
        self.assertEqual(plaid.failure_reason(b"unknown private text"), "sync_command_failed")
        for name in ("finance-refresh", "forecast-dashboard"):
            (self.root / name).mkdir()
        now = datetime(2026, 12, 22, 9, tzinfo=usage.triage.TIME_ZONE)
        path = self.root / "finance-refresh/status.json"
        path.write_text(json.dumps({"finished_at": "2026-12-22T11:16:00Z", "components": {
            "plaid": {"status": "error", "reason": "NO_ACCOUNTS", "extra": "private"},
            "crypto": {"status": "ok"}}}))
        ledger = self.root / "forecast-dashboard/forecast-ledger-capture-status.json"
        ledger.write_text(json.dumps({"status": "ok", "observation_date": "2026-12-22",
                                     "finished_at": "2026-12-22T12:35:00Z"}))
        self.assertEqual(usage.finance_health(self.root, now), {
            "plaid": "error (NO_ACCOUNTS)", "crypto": "ok", "ledger": "ok"})
        self.assertEqual(set(usage.finance_health(self.root, now + timedelta(days=1)).values()), {"overdue"})
        path.write_text("invalid")
        self.assertEqual(usage.finance_health(self.root, now)["plaid"], "unavailable")

    def test_plaid_wrapper_only_emits_allowlisted_failure_metadata(self):
        plaid = load("financial-dashboard-plaid-sync")
        plaid.STATE_DIR = self.root / "state"
        plaid.PYTHON = self.root / "test-python"
        plaid.PYTHON.touch()
        plaid.LOCK_PATH = plaid.STATE_DIR / ".lock"
        plaid.STATUS_PATH = plaid.STATE_DIR / "status.json"
        private = b"private-fixture"
        completed = mock.Mock(returncode=1, stdout=private + b" NO_ACCOUNTS")
        log = io.StringIO()
        with mock.patch.object(plaid.subprocess, "run", return_value=completed) as run, \
                contextlib.redirect_stdout(log):
            self.assertEqual(plaid.main(), 1)
        self.assertEqual(run.call_args.kwargs["stdout"], plaid.subprocess.PIPE)
        self.assertEqual(run.call_args.kwargs["stderr"], plaid.subprocess.STDOUT)
        self.assertEqual(json.loads(plaid.STATUS_PATH.read_text())["reason"], "NO_ACCOUNTS")
        self.assertNotIn(private, log.getvalue().encode() + plaid.STATUS_PATH.read_bytes())

    def test_service_cache_invalidates_changed_plists_without_subprocess(self):
        usage = load("usage-dashboard")
        usage.LAUNCHAGENT_DIR = str(self.root)
        path = self.root / "test.plist"
        path.write_bytes(plistlib.dumps({"RunAtLoad": True, "EnvironmentVariables": {"X": "private"}}))
        with mock.patch.object(usage.subprocess, "run") as run:
            self.assertEqual(usage._plist_info("test"), {"RunAtLoad": True})
            self.assertEqual(usage._plist_info("test"), {"RunAtLoad": True})
            path.write_bytes(plistlib.dumps({"StartInterval": 10}, fmt=plistlib.FMT_BINARY))
            self.assertEqual(usage._plist_info("test"), {"StartInterval": 10})
            run.assert_not_called()
        with mock.patch.object(usage, "get_launchagent_status", return_value=[]) as get:
            usage.cached_services()
            usage.cached_services()
            get.assert_called_once()

    def test_utilization_distinguishes_failure_and_valid_empty_windows(self):
        source = (BIN / "usage-snapshot.sh").read_text().split("<<'PYTHON_SCRIPT'\n", 1)[1]
        env = {}
        with mock.patch("sys.path", [str(BIN), *os.sys.path]):
            exec(source.split("# ── Build and write snapshot", 1)[0], env)
        fetch = env["fetch_utilization"]
        self.assertEqual(fetch(), (None, "cache_missing"))
        env["OAUTH_CACHE"].write_text('{"accessToken":"fixture"}')
        env["urlopen"] = mock.Mock(side_effect=HTTPError("test", 401, "private", {}, None))
        self.assertEqual(fetch(), (None, "unauthorized"))
        env["urlopen"] = mock.Mock(return_value=io.BytesIO(b'{"five_hour":null,"seven_day":null}'))
        result, status = fetch()
        self.assertEqual(status, "ok")
        self.assertIsNone(result["five_hour"])
        env["urlopen"] = mock.Mock(return_value=io.BytesIO(b'{"error":"private"}'))
        self.assertEqual(fetch(), (None, "invalid_response"))
        env["LOG_DIR"] = self.root
        line = b'{"0":"agent started"}\n'
        (self.root / ("openclaw-" + env["today"] + ".log")).write_bytes(line)
        result = env["parse_runtime_log"](10000)
        self.assertEqual(result["agent_runs"], 1)
        self.assertEqual(result["new_offset"], len(line))
