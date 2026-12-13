#!/usr/bin/env python3
"""Task lifecycle, canonical presence, persistence, and HTTP mutation checks."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen


SPEC = importlib.util.spec_from_file_location(
    "tasks_dashboard", Path(__file__).resolve().parents[1] / "bin" / "tasks-dashboard.py")
D = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(D)
NOW = datetime(2026, 12, 5, 17, tzinfo=timezone.utc)


def presence(at=NOW, julia="cabin", dylan="cabin", vacancy_at=None):
    result = {"verified": True, "status": "current", "location": julia,
              "timestamp": at.isoformat(), "sites": {}, "vacancies": []}
    for site in D.SITES:
        vacant = julia != site and dylan != site
        result["sites"][site] = {"fresh": True, "occupancy": "confirmed_vacant" if vacant else "occupied"}
        if vacant and vacancy_at:
            result["vacancies"].append({"site": site, "at": vacancy_at.isoformat()})
    return result


def write_presence(root, now=NOW, *, people=None, events=None, changed=None):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    people = people or {"Julia": "cabin", "Dylan": "cabin"}
    state = {"timestamp": now.isoformat(), "people": {}, "transitions": []}
    for person, site in people.items():
        state["people"][person] = {"location": site, "cabin": site == "cabin", "crosstown": site == "crosstown"}
    for site in D.SITES:
        state[site] = {"occupancy": "occupied" if site in people.values() else "confirmed_vacant",
                       "fresh": True, "scanAge": "0min", "stateChangedAt": (changed or now).isoformat()}
    digest = hashlib.sha256(json.dumps(state, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()).hexdigest()
    producer = {"state_hash": digest, "evaluated_at": state["timestamp"], "sequence": 1}
    for relative, value in [("state.json", state), ("events.json", events or []),
                            ("home-events-outbox/producer-state.json", producer)]:
        path = root / relative
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        path.chmod(0o600)
    return state


class TasksTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = D.TaskStore(self.root / "tasks" / "tasks.sqlite")
        self.store.reconcile(presence())

    def task(self, kind="closeout", site="cabin"):
        return next(t for t in self.store.snapshot(presence())["tasks"] if t["kind"] == kind and t["site"] == site)

    def action(self, task, action, **kwargs):
        snapshot = self.store.snapshot(presence())
        payload = {"action": action, "site": task["site"], "cycle": snapshot["sites"][task["site"]]["cycle"],
                   "id": task["id"], "revision": task["revision"], **kwargs}
        self.store.mutate(payload, NOW)
        return payload

    def test_person_relocation_with_another_person_home_does_not_reset(self):
        self.action(self.task(), "complete")
        self.store.reconcile(presence(NOW + timedelta(minutes=5), julia="crosstown"))
        self.assertTrue(self.task()["done"])
        self.assertEqual(self.store.snapshot(presence())["last_location"], "crosstown")

    def test_vacancy_resets_only_closeout_once_and_survives_restart(self):
        self.action(self.task(), "complete")
        self.action(self.task("project"), "complete")
        self.action(self.task("recurring"), "complete")
        at = NOW + timedelta(minutes=5)
        value = presence(at, julia="crosstown", dylan="crosstown", vacancy_at=at)
        self.store.reconcile(value)
        self.assertFalse(self.task()["done"])
        self.assertTrue(self.task("project")["done"])
        self.assertTrue(self.task("recurring")["done"])
        self.store.reconcile(value)
        restarted = D.TaskStore(self.store.path)
        restarted.reconcile(value)
        self.assertEqual(restarted.snapshot(value)["sites"]["cabin"]["cycle"], 2)

    def test_initial_existing_vacancy_is_baseline_not_a_departure(self):
        other = D.TaskStore(self.root / "other" / "tasks.sqlite")
        value = presence(vacancy_at=NOW - timedelta(days=1))
        other.reconcile(value)
        self.assertEqual(other.snapshot(value)["sites"]["crosstown"]["cycle"], 1)

    def test_stale_unknown_and_out_of_order_never_reset(self):
        self.action(self.task(), "complete")
        for status in ("stale", "unavailable", "updating"):
            value = presence(NOW + timedelta(hours=1), julia="crosstown", dylan="crosstown", vacancy_at=NOW + timedelta(minutes=5))
            value["verified"] = False
            value["status"] = status
            self.store.reconcile(value)
        self.store.reconcile(presence(NOW - timedelta(minutes=1), julia="crosstown", dylan="crosstown", vacancy_at=NOW - timedelta(seconds=30)))
        self.assertTrue(self.task()["done"])

    def test_history_catches_vacancy_missed_between_service_ticks(self):
        self.action(self.task(), "complete")
        later = presence(NOW + timedelta(days=3))
        later["vacancies"] = [{"site": "cabin", "at": (NOW + timedelta(days=1)).isoformat()}]
        self.store.reconcile(later)
        self.assertFalse(self.task()["done"])
        self.store.reconcile(later)
        self.assertEqual(self.store.snapshot(later)["sites"]["cabin"]["cycle"], 2)

    def test_stale_browser_cannot_restore_a_pre_departure_checkmark(self):
        task = self.task()
        at = NOW + timedelta(minutes=5)
        self.store.reconcile(presence(at, julia="crosstown", dylan="crosstown", vacancy_at=at))
        with self.assertRaises(D.Conflict):
            self.store.mutate({"action": "complete", "site": "cabin", "cycle": 1,
                               "id": task["id"], "revision": task["revision"]}, NOW)

    def test_concurrent_device_update_is_a_conflict_not_lost_data(self):
        task = self.task()
        self.action(task, "edit", title="Run the dishwasher", months=0)
        with self.assertRaises(D.Conflict):
            self.action(task, "complete")
        self.assertEqual(self.task()["title"], "Run the dishwasher")

    def test_three_calendar_month_recurrence_and_undo(self):
        task = self.task("recurring")
        self.action(task, "complete")
        completed = self.task("recurring")
        self.assertEqual(completed["due_date"], "2027-03-05")
        self.assertTrue(completed["scheduled"])
        before = self.store.snapshot(presence(), datetime(2027, 3, 4, 17, tzinfo=timezone.utc))
        after = self.store.snapshot(presence(), datetime(2027, 3, 5, 17, tzinfo=timezone.utc))
        self.assertTrue(next(t for t in before["tasks"] if t["id"] == task["id"])["done"])
        self.assertFalse(next(t for t in after["tasks"] if t["id"] == task["id"])["done"])
        self.action(completed, "reopen")
        self.assertFalse(self.task("recurring")["done"])

    def test_calendar_month_end_clamps_and_local_date_is_respected(self):
        self.assertEqual(D.plus_months(D.date(2026, 11, 30), 3).isoformat(), "2027-02-28")
        self.assertEqual(D.plus_months(D.date(2027, 1, 31), 1).isoformat(), "2027-02-28")
        self.assertEqual(D.plus_months(D.date(2027, 11, 30), 3).isoformat(), "2028-02-29")
        self.assertEqual(D.local_today(datetime(2026, 12, 6, 2, tzinfo=timezone.utc)).isoformat(), "2026-12-05")

    def test_add_edit_archive_and_restart_preserve_shared_state(self):
        self.store.mutate({"action": "add", "site": "crosstown", "cycle": 1,
                           "title": "Clean the fridge", "kind": "recurring", "months": 3}, NOW)
        task = self.task("recurring", "crosstown")
        self.action(task, "complete")
        restarted = D.TaskStore(self.store.path)
        item = next(t for t in restarted.snapshot(presence())["tasks"] if t["id"] == task["id"])
        self.assertTrue(item["done"])
        self.action(item, "archive")
        self.assertNotIn(task["id"], [t["id"] for t in self.store.snapshot(presence())["tasks"]])
        with sqlite3.connect(self.store.path) as db:
            self.assertEqual(db.execute("SELECT archived FROM tasks WHERE id=?", (task["id"],)).fetchone()[0], 1)

    def test_invalid_mutations_do_not_change_tasks(self):
        before = self.store.snapshot(presence())["tasks"]
        for kind, months, title in [("recurring", 0, "Bad"), ("project", 3, "Bad"),
                                    ("recurring", True, "Bad"), ("recurring", 121, "Bad"),
                                    ("project", 0, " "), ("project", 0, "Bad\nTitle")]:
            with self.subTest(kind=kind, months=months), self.assertRaises(ValueError):
                self.store.mutate({"action": "add", "site": "cabin", "cycle": 1,
                                   "title": title, "kind": kind, "months": months}, NOW)
        self.assertEqual(before, self.store.snapshot(presence())["tasks"])

    def test_editor_moves_changes_type_and_schedules_with_notes(self):
        task = self.task()
        self.action(task, "complete")
        task = self.task()
        self.action(task, "edit", title="Fridge care", kind="recurring", months=5,
                    notes="Shelves first\nCheck supplies", due_date="2027-05-10",
                    target_site="crosstown", target_cycle=1)
        item = self.task("recurring", "crosstown")
        self.assertEqual(item["due_date"], "2027-05-10")
        self.assertIsNone(item["completed_at"])
        self.assertEqual(item["notes"], "Shelves first\nCheck supplies")
        self.assertTrue(item["scheduled"])
        self.action(item, "edit", title=item["title"], kind="project", months=0)
        project = self.task("project", "crosstown")
        self.assertFalse(project["done"])
        self.assertIsNone(project["due_date"])
        self.assertEqual(project["notes"], item["notes"])

    def test_editor_move_checks_destination_cycle_and_clears_closeout_check(self):
        self.action(self.task(), "complete")
        task = self.task()
        with self.assertRaises(D.Conflict):
            self.action(task, "edit", title=task["title"], months=0,
                        target_site="crosstown", target_cycle=0)
        self.action(task, "edit", title=task["title"], months=0,
                    target_site="crosstown", target_cycle=1)
        moved = next(t for t in self.store.snapshot(presence())["tasks"] if t["id"] == task["id"])
        self.assertEqual(moved["site"], "crosstown")
        self.assertFalse(moved["done"])

    def test_editor_invalid_fields_are_atomic(self):
        task = self.task("recurring")
        before = self.store.snapshot(presence())["tasks"]
        for fields in ({"due_date": "2027-02-30"}, {"notes": "x" * 2001},
                       {"target_site": "other"}, {"due_date": 42}, {"notes": "bad\x00"}):
            with self.subTest(fields=list(fields)), self.assertRaises(ValueError):
                self.action(task, "edit", title="Updated", months=3, **fields)
        self.assertEqual(before, self.store.snapshot(presence())["tasks"])

    def test_existing_database_migration_preserves_checkmarks_and_revisions(self):
        self.action(self.task(), "complete")
        before = self.store.snapshot(presence())["tasks"]
        with self.store.connection() as db:
            db.execute("ALTER TABLE tasks RENAME TO previous_tasks")
            db.execute("CREATE TABLE tasks AS SELECT id,site,title,kind,months,due_date,"
                       "completed_at,source_id,revision,archived FROM previous_tasks")
            db.execute("DROP TABLE previous_tasks")
        migrated = D.TaskStore(self.store.path)
        self.assertEqual(before, migrated.snapshot(presence())["tasks"])

    def ids(self, kind, site="cabin"):
        return [t["id"] for t in self.store.snapshot(presence())["tasks"] if t["kind"] == kind and t["site"] == site]

    def reorder(self, ids, site="cabin", cycle=1):
        self.store.mutate({"action": "reorder", "site": site, "cycle": cycle, "ids": ids}, NOW)

    def test_reorder_persists_and_leaves_other_tasks_and_revisions_alone(self):
        closeout = self.ids("closeout")
        projects = self.ids("project")
        before = {t["id"]: t["revision"] for t in self.store.snapshot(presence())["tasks"]}
        self.reorder(list(reversed(closeout)))
        self.assertEqual(self.ids("closeout"), list(reversed(closeout)))
        self.assertEqual(self.ids("project"), projects)
        self.assertEqual(self.ids("closeout", "crosstown"), ["crosstown-1", "crosstown-2", "crosstown-3"])
        self.assertEqual(before, {t["id"]: t["revision"] for t in self.store.snapshot(presence())["tasks"]})
        self.assertEqual(self.ids("closeout"), D.TaskStore(self.store.path).snapshot(presence())["tasks"] and
                         [t["id"] for t in D.TaskStore(self.store.path).snapshot(presence())["tasks"]
                          if t["kind"] == "closeout" and t["site"] == "cabin"])

    def test_reorder_of_a_subset_keeps_the_other_rows_in_place(self):
        closeout = self.ids("closeout")
        self.reorder([closeout[2], closeout[0]])
        self.assertEqual(self.ids("closeout"), [closeout[2], closeout[1], closeout[0]])

    def test_reorder_rejects_bad_lists_and_stale_visits_without_changes(self):
        closeout, recurring = self.ids("closeout"), self.ids("recurring")
        before = self.ids("closeout")
        for ids, error in [([], ValueError), ([closeout[0], closeout[0]], ValueError),
                           ([closeout[0], 7], ValueError), ("x", ValueError),
                           ([closeout[0], recurring[0]], D.Conflict),
                           ([closeout[0], "crosstown-1"], D.Conflict),
                           ([closeout[0], "missing"], D.Conflict)]:
            with self.subTest(ids=ids), self.assertRaises(error):
                self.reorder(ids)
        with self.assertRaises(D.Conflict):
            self.reorder(closeout, cycle=0)
        self.assertEqual(before, self.ids("closeout"))

    def test_reorder_ignores_archived_and_new_tasks_land_last(self):
        closeout = self.ids("closeout")
        self.action(self.task(), "archive")
        with self.assertRaises(D.Conflict):
            self.reorder(closeout)
        self.store.mutate({"action": "add", "site": "cabin", "cycle": 1, "title": "Last one",
                           "kind": "closeout", "months": 0, "room": " Kitchen "}, NOW)
        tasks = [t for t in self.store.snapshot(presence())["tasks"] if t["kind"] == "closeout" and t["site"] == "cabin"]
        self.assertEqual(tasks[-1]["title"], "Last one")
        self.assertEqual(tasks[-1]["room"], "Kitchen")

    def test_rooms_can_be_set_changed_cleared_and_validated(self):
        task = self.task()
        self.assertEqual(task["room"], "")
        self.action(task, "edit", title=task["title"], months=0, room="Living room")
        task = self.task()
        self.assertEqual(task["room"], "Living room")
        self.action(task, "edit", title="Renamed", months=0)
        task = self.task()
        self.assertEqual(task["room"], "Living room")
        for bad in ("x" * 41, "bad\x00", 5):
            with self.subTest(room=bad), self.assertRaises(ValueError):
                self.action(task, "edit", title=task["title"], months=0, room=bad)
        self.action(self.task(), "edit", title="Renamed", months=0, room="")
        self.assertEqual(self.task()["room"], "")

    def test_magazine_seeds_have_provenance_and_avoid_completed_cabinet_project(self):
        tasks = self.store.snapshot(presence())["tasks"]
        projects = [t for t in tasks if t["kind"] == "project"]
        self.assertTrue(all(t["source_id"] for t in projects))
        self.assertNotIn("tighten-kitchen-cabinetware", [t["source_id"] for t in tasks])
        self.assertEqual(os.stat(self.store.path).st_mode & 0o777, 0o600)


class PresenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "presence"

    def test_canonical_projection_and_minimal_response(self):
        write_presence(self.root)
        value = D.read_presence(self.root, NOW)
        self.assertTrue(value["verified"])
        self.assertEqual(value["location"], "cabin")
        self.assertNotIn("people", value)

    def test_split_household_follows_both_occupied_homes(self):
        write_presence(self.root, people={"Julia": "crosstown", "Dylan": "cabin"})
        value = D.read_presence(self.root, NOW)
        self.assertEqual(value["status"], "current")
        self.assertIsNone(value["location"])
        self.assertTrue(all(site["occupancy"] == "occupied" for site in value["sites"].values()))

    def test_bad_hash_missing_producer_and_stale_fail_closed(self):
        write_presence(self.root)
        self.assertFalse(D.read_presence(self.root, NOW + timedelta(minutes=31))["verified"])
        path = self.root / "state.json"
        raw = json.loads(path.read_text())
        raw["people"]["Julia"]["location"] = "crosstown"
        path.write_text(json.dumps(raw))
        self.assertEqual(D.read_presence(self.root, NOW)["status"], "updating")
        (self.root / "home-events-outbox/producer-state.json").unlink()
        self.assertFalse(D.read_presence(self.root, NOW)["verified"])

    def test_source_freshness_ages_even_if_evaluator_stops(self):
        write_presence(self.root, NOW - timedelta(minutes=29))
        self.assertEqual(D.read_presence(self.root, NOW)["location"], "cabin")
        self.assertFalse(D.read_presence(self.root, NOW + timedelta(minutes=2))["verified"])

    def test_unsafe_file_modes_and_symlinks_fail_closed(self):
        write_presence(self.root)
        path = self.root / "state.json"
        path.chmod(0o644)
        self.assertFalse(D.read_presence(self.root, NOW)["verified"])
        saved = self.root / "saved.json"
        path.rename(saved)
        path.symlink_to(saved)
        self.assertFalse(D.read_presence(self.root, NOW)["verified"])

    def test_historical_events_are_whitelisted_and_future_events_ignored(self):
        events = [{"location": "cabin", "from": "occupied", "to": "confirmed_vacant", "timestamp": (NOW - timedelta(hours=1)).isoformat()},
                  {"person": "Julia", "event": "relocated", "to": "crosstown", "timestamp": NOW.isoformat()},
                  {"location": "cabin", "from": "occupied", "to": "confirmed_vacant", "timestamp": (NOW + timedelta(days=1)).isoformat()}]
        write_presence(self.root, events=events)
        value = D.read_presence(self.root, NOW)
        self.assertEqual(len([v for v in value["vacancies"] if v["site"] == "cabin"]), 1)


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.service = D.TaskService(D.TaskStore(root / "tasks" / "state.sqlite"), root / "absent-presence")
        self.server = D.ThreadingHTTPServer(("127.0.0.1", 0), D.Handler)
        self.server.service = self.service
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def request(self, path="/api/state", payload=None, token=D.TOKEN, origin=None, host=None):
        headers = {}
        if payload is not None:
            headers = {"Content-Type": "application/json", "Authorization": "Bearer " + token}
        if origin is not None:
            headers["Origin"] = origin
        if host is not None:
            headers["Host"] = host
        request = Request(self.base + path, data=json.dumps(payload).encode() if payload is not None else None, headers=headers)
        try:
            with urlopen(request, timeout=3) as response:
                return response.status, response.read(), response.headers
        except HTTPError as exc:
            with exc:
                return exc.code, exc.read(), exc.headers

    def test_mutations_are_shared_and_require_same_origin_and_token(self):
        payload = {"action": "add", "site": "cabin", "cycle": 1,
                   "title": "Test shared task", "kind": "project", "months": 0}
        self.assertEqual(self.request("/api/tasks", payload, token="wrong")[0], 401)
        self.assertEqual(self.request("/api/tasks", payload, origin="https://unrelated.invalid")[0], 403)
        self.assertEqual(self.request("/api/tasks", payload, origin=self.base)[0], 200)
        status, body, headers = self.request()
        self.assertEqual(status, 200)
        self.assertIn("Test shared task", body.decode())
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_dns_rebinding_host_denied_and_ui_escapes_task_text(self):
        self.assertEqual(self.request(host="unrelated.invalid")[0], 403)
        code, body, headers = self.request("/")
        self.assertEqual(code, 200)
        self.assertIn(b"textContent", body)
        self.assertNotIn(b"innerHTML", body)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])


if __name__ == "__main__":
    unittest.main()
