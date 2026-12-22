#!/usr/bin/env python3
"""Shared household tasks; consumes canonical presence without running scanners."""

from __future__ import annotations

import argparse
import calendar
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import stat
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from presence_state import Presence  # noqa: E402


PORT = 8556
SITES = ("cabin", "crosstown")
KINDS = ("closeout", "recurring", "project")
LOCAL_TZ = ZoneInfo("America/New_York")
TOKEN = secrets.token_urlsafe(32)
HOME = Path.home() / ".openclaw"
MAX_BYTES = 256 * 1024
MAX_ROOM = 40
OCCUPANCIES = {"occupied", "confirmed_vacant", "possibly_vacant", "unknown"}
SEEDS = {
    "crosstown": [
        ("Turn down the fireplace", "closeout", 0, None),
        ("Lock the back door", "closeout", 0, None),
        ("Take out the compost", "closeout", 0, None),
    ],
    "cabin": [
        ("Take the bread out of the microwave", "closeout", 0, None),
        ("Start the dishwasher", "closeout", 0, None),
        ("Cycle the laundry", "closeout", 0, None),
        ("Clean the fridge", "recurring", 3, None),
        ("Furnish and set up the solarium", "project", 0, "solarium-setup"),
        ("Clean up the wood pile behind the shed", "project", 0,
         "clean-up-wood-pile-behind-shed"),
        ("Plan the birch grove", "project", 0, "plan-birch-grove"),
        ("Julia’s Fair Isle sweater", "project", 0, "knit-julia-fair-isle-sweater"),
    ],
}


def utcnow():
    return datetime.now(timezone.utc)


def timestamp(value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("invalid timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp needs timezone")
    return parsed.astimezone(timezone.utc)


def local_today(now):
    return now.astimezone(LOCAL_TZ).date()


def plus_months(day, months):
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def private_json(path):
    """Bounded, owner-only input; never follow symlinks or expose raw records."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                or not 0 < info.st_size <= MAX_BYTES):
            raise ValueError("unsafe presence input")
        data = handle.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("presence input too large")
        return json.loads(data)


def read_presence(directory, now=None):
    now = now or utcnow()
    unavailable = {"verified": False, "status": "unavailable", "location": None,
                   "timestamp": None, "sites": {}, "vacancies": []}
    try:
        state = private_json(directory / "state.json")
        producer_path = directory / "home-events-outbox" / "producer-state.json"
        producer = private_json(producer_path)
        digest = hashlib.sha256(json.dumps(
            state, ensure_ascii=False, separators=(",", ":"),
            sort_keys=True, allow_nan=False).encode()).hexdigest()
        if (producer.get("state_hash") != digest
                or producer.get("evaluated_at") != state.get("timestamp")):
            return {**unavailable, "status": "updating"}
        evaluated = timestamp(state["timestamp"])
        age = (now - evaluated).total_seconds()
        if not -60 <= age <= 1800:
            return {**unavailable, "status": "stale", "timestamp": state["timestamp"]}
        snapshot = Presence(directory / "state.json", now)
        if snapshot.state != state:
            return {**unavailable, "status": "updating"}
        if not snapshot.current:
            return {**unavailable, "status": "stale", "timestamp": state["timestamp"]}
        sites = {}
        for site in SITES:
            raw = state[site]
            if raw.get("occupancy") not in OCCUPANCIES:
                raise ValueError("unknown occupancy")
            sites[site] = {"occupancy": raw["occupancy"], "fresh": True}
        people = state["people"]
        for person in ("Julia", "Dylan"):
            row = people[person]
            location = row.get("location")
            if (location not in (*SITES, "unknown")
                    or any(type(row.get(s)) is not bool for s in SITES)
                    or any(row[s] != (location == s) for s in SITES)):
                raise ValueError("invalid resident location")
        occupied = [site for site in SITES
                    if sites[site]["fresh"] and sites[site]["occupancy"] == "occupied"]
        location = occupied[0] if len(occupied) == 1 else None
        # Only the source home's current vacancy or canonical recorded vacancy
        # transitions can reset tasks. Missing scans and person moves cannot.
        candidates = []
        for site in SITES:
            other = next(s for s in SITES if s != site)
            if (snapshot.modes[site] == "vacant"
                    and sites[other]["fresh"]
                    and all(people[p][other] for p in ("Julia", "Dylan"))):
                candidates.append({"site": site, "at": state[site]["stateChangedAt"]})
        # Recover departures missed while the task service was stopped. The
        # evaluator's rolling projection is read-only and bounded to 100 events.
        try:
            events = private_json(directory / "events.json")
            if not isinstance(events, list) or len(events) > 100:
                raise ValueError("invalid events projection")
            for event in events:
                if (isinstance(event, dict) and event.get("location") in SITES
                        and event.get("from") in OCCUPANCIES
                        and event.get("from") != "confirmed_vacant"
                        and event.get("to") == "confirmed_vacant"
                        and any(s["fresh"] for s in sites.values())):
                    candidates.append({"site": event["location"], "at": event.get("timestamp")})
        except (OSError, ValueError, TypeError):
            pass  # Current canonical vacancy is still usable without history.
        vacancies = []
        for event in candidates:
            try:
                event_time = timestamp(event["at"])
                if event_time <= evaluated:
                    vacancies.append({"site": event["site"], "at": event_time.isoformat()})
            except (ValueError, TypeError):
                continue
        if private_json(producer_path) != producer:
            return {**unavailable, "status": "updating"}
        return {"verified": True, "status": "current" if occupied else "uncertain",
                "location": location, "timestamp": state["timestamp"],
                "sites": sites, "vacancies": vacancies}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return unavailable


class Conflict(Exception):
    pass


class TaskStore:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.parent.is_symlink() or path.is_symlink():
            raise ValueError("unsafe task storage")
        os.chmod(path.parent, 0o700)
        self.lock = threading.RLock()
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sites (
                    site TEXT PRIMARY KEY, cycle INTEGER NOT NULL DEFAULT 1,
                    reset_at TEXT, vacancy_at TEXT);
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, site TEXT NOT NULL, title TEXT NOT NULL,
                    kind TEXT NOT NULL, months INTEGER NOT NULL DEFAULT 0,
                    due_date TEXT, completed_at TEXT, source_id TEXT,
                    revision INTEGER NOT NULL DEFAULT 1, archived INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS resets (
                    site TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY(site, at));
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(tasks)")}
            if "notes" not in columns:
                db.execute("ALTER TABLE tasks ADD COLUMN notes TEXT NOT NULL DEFAULT ''")
            if db.execute("SELECT 1 FROM meta WHERE key='seeded'").fetchone() is None:
                for site, tasks in SEEDS.items():
                    db.execute("INSERT INTO sites(site) VALUES (?)", (site,))
                    for index, (title, kind, months, source) in enumerate(tasks):
                        db.execute("INSERT INTO tasks(id,site,title,kind,months,due_date,source_id) "
                                   "VALUES (?,?,?,?,?,?,?)", (
                                       f"{site}-{index + 1}", site, title, kind, months,
                                       local_today(utcnow()).isoformat() if months else None, source))
                db.execute("INSERT INTO meta VALUES ('seeded','1')")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(tasks)")}
            if "room" not in columns:
                db.execute("ALTER TABLE tasks ADD COLUMN room TEXT NOT NULL DEFAULT ''")
            if "position" not in columns:
                db.execute("ALTER TABLE tasks ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
            # Existing and freshly seeded rows keep their current order until someone reorders.
            db.execute("UPDATE tasks SET position=rowid WHERE position=0")
        os.chmod(path, 0o600)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def meta(db, key):
        row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def reconcile(self, presence):
        if not presence["verified"]:
            return
        with self.lock, self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            evaluated = timestamp(presence["timestamp"])
            baseline = self.meta(db, "baseline")
            last = self.meta(db, "last_evaluated")
            if last and evaluated < timestamp(last):
                return
            if baseline is None:
                baseline = evaluated.isoformat()
                db.execute("INSERT INTO meta VALUES ('baseline',?)", (baseline,))
            for event in sorted(presence["vacancies"], key=lambda item: item["at"]):
                if timestamp(event["at"]) <= timestamp(baseline):
                    continue
                prior = db.execute("SELECT vacancy_at FROM sites WHERE site=?",
                                   (event["site"],)).fetchone()[0]
                if prior and timestamp(event["at"]) <= timestamp(prior):
                    continue
                inserted = db.execute("INSERT OR IGNORE INTO resets VALUES (?,?)",
                                      (event["site"], event["at"])).rowcount
                if inserted:
                    db.execute("UPDATE tasks SET completed_at=NULL,revision=revision+1 "
                               "WHERE site=? AND kind='closeout' AND archived=0", (event["site"],))
                    db.execute("UPDATE sites SET cycle=cycle+1,reset_at=?,vacancy_at=? WHERE site=?",
                               (event["at"], event["at"], event["site"]))
            # Late vacancy history can arrive even when the evaluation is unchanged.
            if last != evaluated.isoformat():
                db.execute("INSERT OR REPLACE INTO meta VALUES ('last_evaluated',?)",
                           (evaluated.isoformat(),))
            if presence["location"] and self.meta(db, "last_location") != presence["location"]:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('last_location',?)",
                           (presence["location"],))

    def snapshot(self, presence, now=None):
        today = local_today(now or utcnow()).isoformat()
        with self.lock, self.connection() as db:
            sites = {row["site"]: dict(row) for row in db.execute("SELECT * FROM sites")}
            tasks = []
            for row in db.execute("SELECT * FROM tasks WHERE archived=0 ORDER BY position, rowid"):
                task = dict(row)
                scheduled = task["kind"] == "recurring" and task["due_date"] > today
                task["scheduled"] = scheduled
                task["done"] = bool(task["completed_at"]) if task["kind"] != "recurring" else scheduled
                tasks.append(task)
            last_location = self.meta(db, "last_location")
        safe_presence = {k: v for k, v in presence.items() if k != "vacancies"}
        return {"presence": safe_presence, "last_location": last_location,
                "sites": sites, "tasks": tasks, "today": today}

    def reorder(self, payload):
        """Reorder the given tasks among the slots they already occupy.

        Only the listed tasks change places, so a view filtered by room or home can be
        reordered without disturbing hidden tasks. Order is cosmetic: it does not bump
        task revisions, so it never makes another person's open checklist conflict.
        """
        ids = payload.get("ids")
        if (set(payload) != {"action", "ids"} or not isinstance(ids, list)
                or not 2 <= len(ids) <= 300 or len(set(ids)) != len(ids)
                or not all(isinstance(i, str) for i in ids)):
            raise ValueError("Invalid order")
        with self.lock, self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            marks = ",".join("?" * len(ids))
            rows = db.execute(f"SELECT id,kind,position FROM tasks WHERE archived=0 AND id IN ({marks})",
                              ids).fetchall()
            if len(rows) != len(ids):
                raise Conflict("The list changed on another device. Review the refreshed list.")
            if len({row["kind"] for row in rows}) != 1:
                raise ValueError("Reorder one section at a time")
            slots = sorted(row["position"] for row in rows)
            for task_id, position in zip(ids, slots):
                db.execute("UPDATE tasks SET position=? WHERE id=?", (position, task_id))

    def mutate(self, payload, now=None):
        now = now or utcnow()
        if not isinstance(payload, dict):
            raise ValueError("Expected a task action")
        action = payload.get("action")
        expected = {"action", "site", "cycle"}
        if action == "add":
            expected |= {"title", "kind", "months"}
        elif action in {"complete", "reopen", "archive"}:
            expected |= {"id", "revision"}
        elif action == "edit":
            expected |= {"id", "revision", "title", "months"}
        elif action == "reorder":
            self.reorder(payload)
            return
        else:
            raise ValueError("Unknown task action")
        optional = {"notes", "room", "due_date", "kind", "target_site", "target_cycle"} if action in {"add", "edit"} else set()
        if not expected <= set(payload) or set(payload) - expected - optional or payload.get("site") not in SITES:
            raise ValueError("Invalid task action")
        if type(payload["cycle"]) is not int:
            raise ValueError("Invalid visit")
        if action in {"add", "edit"}:
            title = payload["title"]
            months = payload["months"]
            if (not isinstance(title, str) or not 1 <= len(title.strip()) <= 180
                    or any(ord(c) < 32 for c in title)
                    or type(months) is not int or not 0 <= months <= 120):
                raise ValueError("Use a title of 1–180 characters and a valid interval")
            notes = payload.get("notes", "")
            if (not isinstance(notes, str) or len(notes) > 2000
                    or any(ord(c) < 32 and c not in "\n\t" for c in notes)):
                raise ValueError("Notes must be at most 2,000 characters")
            room = payload.get("room")
            if room is not None and (not isinstance(room, str) or len(room.strip()) > MAX_ROOM
                                     or any(ord(c) < 32 for c in room)):
                raise ValueError(f"Rooms can be at most {MAX_ROOM} characters")
            if payload.get("due_date") is not None:
                due_input = payload["due_date"]
                if (not isinstance(due_input, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due_input)):
                    raise ValueError("Choose a valid due date")
                date.fromisoformat(due_input)
        with self.lock, self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            cycle = db.execute("SELECT cycle FROM sites WHERE site=?", (payload["site"],)).fetchone()[0]
            if cycle != payload["cycle"]:
                raise Conflict("This home started a new visit. Review the refreshed checklist.")
            if action in {"add", "edit"}:
                target = payload.get("target_site", payload["site"])
                if target not in SITES:
                    raise ValueError("Choose a home")
                if target != payload["site"]:
                    target_cycle = db.execute("SELECT cycle FROM sites WHERE site=?", (target,)).fetchone()[0]
                    if type(payload.get("target_cycle")) is not int or payload["target_cycle"] != target_cycle:
                        raise Conflict("The destination home started a new visit. Review the refreshed list.")
            if action == "add":
                kind = payload["kind"]
                if kind not in KINDS or (kind == "recurring") != (months > 0):
                    raise ValueError("Recurring tasks need a month interval")
                count = db.execute("SELECT COUNT(*) FROM tasks WHERE archived=0").fetchone()[0]
                if count >= 300:
                    raise ValueError("Task limit reached")
                position = db.execute("SELECT COALESCE(MAX(position),0)+1 FROM tasks").fetchone()[0]
                db.execute("INSERT INTO tasks(id,site,title,kind,months,due_date,notes,room,position) "
                           "VALUES (?,?,?,?,?,?,?,?,?)",
                           (uuid.uuid4().hex, target, title.strip(), kind, months,
                            (payload.get("due_date") or local_today(now).isoformat()) if months else None,
                            notes, (room or "").strip(), position))
                return
            if not isinstance(payload["id"], str) or type(payload["revision"]) is not int:
                raise ValueError("Invalid task identifier")
            task = db.execute("SELECT * FROM tasks WHERE id=? AND site=? AND archived=0",
                              (payload["id"], payload["site"])).fetchone()
            if task is None or task["revision"] != payload["revision"]:
                raise Conflict("This task changed on another device. Review the refreshed list.")
            if action == "complete":
                if task["kind"] == "recurring" and task["due_date"] > local_today(now).isoformat():
                    raise Conflict("This recurring task is already scheduled for later.")
                due = plus_months(local_today(now), task["months"]).isoformat() if task["months"] else None
                db.execute("UPDATE tasks SET completed_at=?,due_date=?,revision=revision+1 WHERE id=?",
                           (now.isoformat(), due, task["id"]))
            elif action == "reopen":
                db.execute("UPDATE tasks SET completed_at=NULL,due_date=?,revision=revision+1 WHERE id=?",
                           (local_today(now).isoformat() if task["months"] else None, task["id"]))
            elif action == "archive":
                db.execute("UPDATE tasks SET archived=1,revision=revision+1 WHERE id=?", (task["id"],))
            elif action == "edit":
                kind = payload.get("kind", task["kind"])
                if kind not in KINDS or (kind == "recurring") != (months > 0):
                    raise ValueError("Recurring tasks need a month interval")
                changed_type = kind != task["kind"]
                moved = target != task["site"]
                completed = None if changed_type or (moved and kind == "closeout") else task["completed_at"]
                due = None
                if kind == "recurring":
                    due = payload.get("due_date") or (task["due_date"] if not changed_type else None)
                    if not due:
                        due = local_today(now).isoformat()
                    if "due_date" not in payload and completed:
                        due = plus_months(local_today(timestamp(completed)), months).isoformat()
                db.execute("UPDATE tasks SET site=?,title=?,kind=?,months=?,due_date=?,"
                           "completed_at=?,notes=?,room=?,revision=revision+1 WHERE id=?",
                           (target, title.strip(), kind, months, due, completed,
                            payload.get("notes", task["notes"]),
                            task["room"] if room is None else room.strip(), task["id"]))


class TaskService:
    def __init__(self, store, presence_dir):
        self.store, self.presence_dir = store, presence_dir
        self.presence = read_presence(presence_dir)
        self.lock = threading.RLock()

    def refresh(self):
        with self.lock:
            value = read_presence(self.presence_dir)
            if (value["verified"] and self.presence.get("timestamp")
                    and timestamp(value["timestamp"]) < timestamp(self.presence["timestamp"])):
                value = {**value, "verified": False, "status": "updating", "location": None}
            self.store.reconcile(value)
            self.presence = value

    def snapshot(self):
        with self.lock:
            return self.store.snapshot(self.presence)

    def mutate(self, payload):
        with self.lock:
            self.refresh()
            self.store.mutate(payload)
            return self.snapshot()


def allowed_host(netloc):
    try:
        host = urlsplit("http://" + netloc).hostname
        if not host:
            return False
        if host in {"localhost", "dylans-mac-mini", "mac-mini",
                    "dylans-mac-mini.tail3e55f9.ts.net", "mac-mini.tail3e55f9.ts.net"}:
            return True
        address = ipaddress.ip_address(host)
        return address.is_private or address in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass  # Household task text and presence never enter access logs.

    def reply(self, status, data, html=False, content_type=None):
        body = data.encode() if html or content_type else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type or ("text/html; charset=utf-8" if html else "application/json"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; "
                         "style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not allowed_host(self.headers.get("Host", "")):
            self.reply(403, {"error": "Host not allowed"})
            return
        path = urlsplit(self.path).path
        if path == "/":
            self.reply(200, HTML.replace("__TOKEN__", TOKEN), html=True)
        elif path == "/favicon.svg":
            self.reply(200, FAVICON, content_type="image/svg+xml")
        elif path == "/api/state":
            self.reply(200, self.server.service.snapshot())
        elif path == "/api/health":
            state = self.server.service.snapshot()
            self.reply(200, {"ok": True, "presence": state["presence"]["status"]})
        else:
            self.reply(404, {"error": "Not found"})

    def do_POST(self):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        if not allowed_host(host) or (origin is not None and origin not in {f"http://{host}", f"https://{host}"}):
            self.reply(403, {"error": "Cross-origin write denied"})
            return
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer " + TOKEN).encode()):
            self.reply(401, {"error": "Reload this page before making changes"})
            return
        if self.path != "/api/tasks":
            self.reply(404, {"error": "Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384 or self.headers.get("Content-Type") != "application/json":
                raise ValueError("Invalid task request")
            payload = json.loads(self.rfile.read(length))
            self.reply(200, self.server.service.mutate(payload))
        except Conflict as exc:
            self.reply(409, {"error": str(exc)})
        except (ValueError, TypeError, KeyError, UnicodeError):
            self.reply(400, {"error": "Check the task title, type, and interval"})
        except (OSError, sqlite3.Error):
            self.reply(503, {"error": "Could not save. Your checklist has not been discarded."})


FAVICON = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">' \
    '<rect width="32" height="32" rx="8" fill="#152b32"/>' \
    '<path d="M6 14 16 5l10 9M9 12v14h14V12M13 26v-9h6v9" ' \
    'fill="none" stroke="#d5eee4" stroke-width="2" stroke-linecap="round" ' \
    'stroke-linejoin="round"/></svg>'


HTML = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<meta name="theme-color" content="#152b32"><title>At home · Household tasks</title>
<style>
:root{color-scheme:light;--ink:#192e35;--muted:#576b72;--line:#dce4e5;--paper:#f4f7f8;--white:#fff;--mint:#d5eee4;--green:#245f4a;--orange:#b94826;--round:20px;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-size:16px}
*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0;background:var(--paper);color:var(--ink)}button,input,select,textarea{font:inherit}button,a,input,select{touch-action:manipulation}button{cursor:pointer}button:disabled{cursor:wait;opacity:.55}button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #d06b32;outline-offset:4px}a{color:var(--green)}
.top{background:#152b32;color:#fff}.top-inner{max-width:1120px;margin:auto;padding:22px 30px;display:flex;align-items:center;justify-content:space-between;gap:20px}.brand{display:flex;align-items:center;gap:12px;font-size:1.1rem;font-weight:650;letter-spacing:-.02em}.mark{display:grid;place-items:center;width:36px;height:36px;border:1px solid #73928d;border-radius:12px;color:#c0e6d3}.mark svg{width:22px}.top small{font-size:.875rem;color:#bdcecf}.wrap{max-width:1120px;margin:auto;padding:38px 30px 60px}.intro{display:flex;justify-content:space-between;align-items:flex-start;gap:25px;margin-bottom:28px}.eyebrow{font-size:.875rem;font-weight:650;text-transform:uppercase;letter-spacing:.09em;color:var(--green);margin:0 0 10px}h1{font-size:clamp(2rem,5vw,3.1rem);font-weight:650;letter-spacing:-.055em;line-height:1.1;margin:0 0 12px}p{line-height:1.55}.intro p{margin:0;color:var(--muted);max-width:570px}.date{font-size:.875rem;color:var(--muted);padding-top:4px;text-align:right;white-space:nowrap}.placebar{display:flex;justify-content:space-between;gap:16px;align-items:center;margin-bottom:20px;flex-wrap:wrap}.tabs{display:flex;padding:5px;gap:4px;background:#e6edee;border-radius:14px}.tabs button{background:transparent;border:0;color:#3e565e;padding:10px 17px;border-radius:10px;font-size:.9375rem;font-weight:600;min-height:44px}.tabs button[aria-pressed=true]{background:white;color:var(--ink);box-shadow:0 1px 5px #173c4010}.presence-note{font-size:.875rem;color:var(--muted)}.notice{background:#fff0df;border:1px solid #e6b87c;padding:14px 18px;border-radius:12px;margin:0 0 20px;font-size:.9375rem}.notice[hidden]{display:none}
.layout{display:grid;grid-template-columns:minmax(0,1fr) 280px;gap:24px;align-items:start}.card{background:white;border:1px solid var(--line);border-radius:var(--round);overflow:hidden}.hero{background:var(--mint);padding:25px 26px 21px;border-bottom:1px solid #bedbcc}.hero-head{display:flex;justify-content:space-between;align-items:center;gap:18px}.hero h2{font-size:1.65rem;letter-spacing:-.035em;margin:0 0 7px}.hero p{margin:0;color:#3b6454;font-size:.9375rem}.progress-count{background:#ffffff80;border-radius:14px;padding:12px 17px;text-align:center;white-space:nowrap}.progress-count strong{font-size:1.5rem}.progress-count span{display:block;font-size:.875rem;color:#426351;margin-top:3px}.progress{height:5px;background:#9dc5b350;border-radius:4px;margin-top:22px;overflow:hidden}.progress div{height:100%;background:var(--green);transition:width .25s}.section{padding:22px 26px;border-bottom:1px solid var(--line)}.section:last-child{border-bottom:0}.section-heading{display:flex;justify-content:space-between;gap:12px;align-items:center;margin-bottom:11px}.section-heading h3{margin:0;font-size:1.0625rem;letter-spacing:-.02em}.hint{font-size:.875rem;color:var(--muted);line-height:1.5;margin:0 0 14px}.pill{padding:4px 9px;border-radius:6px;background:#edf2f3;color:#526970;font-size:.875rem;white-space:nowrap}.task{display:flex;align-items:flex-start;gap:13px;padding:13px 0;border-top:1px solid #eef1f1}.task:first-child{border-top:0}.task input{appearance:none;flex-shrink:0;width:24px;height:24px;margin:0;border:1.5px solid #a0b4b8;border-radius:7px;background:white;cursor:pointer}.task input:checked{background:var(--green);border-color:var(--green)}.task input:checked:after{content:'✓';display:block;color:#fff;text-align:center;font-size:18px;line-height:21px}.task label{font-size:1rem;line-height:1.45;cursor:pointer}.task-body{flex:1;min-width:0}.task.done label{color:#74858a;text-decoration:line-through}.task-meta{font-size:.875rem;color:var(--muted);margin:5px 0 0;display:flex;gap:10px;flex-wrap:wrap}.task-meta a{font-size:.875rem}.edit{border:0;background:transparent;color:#6b7e85;border-radius:6px;padding:4px 6px;min-height:30px;font-size:.875rem}.edit:hover{background:#eef4f4}.empty{color:var(--muted);font-size:.9375rem;margin:10px 0}.button{padding:11px 16px;min-height:44px;border:1px solid #bfd0d3;border-radius:10px;background:white;color:var(--ink);font-weight:600;font-size:.9375rem}.button.primary{background:var(--green);border-color:var(--green);color:white}.button.subtle{border-color:transparent;background:#eef3f4}.button.danger{color:#9b3924;border-color:#e1c8c0}.add{width:100%;border:1px dashed #b6c9c9;border-radius:12px;background:#f7fafa;color:var(--green);padding:14px;font-weight:600}.side{display:grid;gap:18px}.side .card{padding:23px}.side h3{font-size:1rem;margin:0 0 13px}.side p{font-size:.9375rem;color:var(--muted);margin:8px 0}.home-status{border-top:1px solid var(--line);padding:15px 0 2px}.home-status:first-of-type{border-top:0}.home-status strong{font-size:.9375rem}.home-status span{display:block;font-size:.875rem;color:var(--muted);margin:5px 0 10px}.rule{display:flex;align-items:start;gap:10px;margin:14px 0}.rule b{font-size:.9375rem;font-weight:600;display:block}.rule span{font-size:.875rem;color:var(--muted);line-height:1.5;display:block;margin-top:3px}.rule-icon{display:grid;place-items:center;width:27px;height:27px;flex-shrink:0;border-radius:8px;background:#edf5f0;color:var(--green);font-size:1rem}.footnote{text-align:center;color:var(--muted);font-size:.875rem;margin:24px 0 0}.later{margin-top:20px}.later summary{cursor:pointer;min-height:44px;padding:15px 23px;font-size:.9375rem;color:var(--muted)}.later-content{padding:0 24px 15px}.later-row{padding:12px 0;border-top:1px solid var(--line);display:flex;gap:15px;justify-content:space-between;align-items:center;font-size:.9375rem}.later-row small{display:block;font-size:.875rem;color:var(--muted);margin-top:5px}.later-row button{font-size:.875rem}.connection{min-height:22px;font-size:.875rem;color:#a13b25;margin-top:15px}.toast{position:fixed;bottom:24px;left:50%;transform:translateX(-50%);padding:13px 20px;background:#152b32;color:#fff;border-radius:12px;box-shadow:0 8px 35px #0003;font-size:.9375rem;z-index:5;max-width:90vw}.toast[hidden]{display:none}dialog{border:1px solid var(--line);border-radius:22px;padding:28px;width:min(490px,calc(100% - 32px));color:var(--ink);box-shadow:0 25px 90px #0e232933}dialog{max-height:90dvh;overflow-y:auto}.task-notes{white-space:pre-wrap;overflow-wrap:anywhere;margin:7px 0}.field textarea{resize:vertical}dialog::backdrop{background:#0b222a77}dialog h2{font-size:1.5rem;margin:0 0 20px;letter-spacing:-.03em}.field{display:block;margin:17px 0}.field span{display:block;font-size:.9375rem;font-weight:600;margin-bottom:8px}.field input,.field select,.field textarea{width:100%;padding:12px;border:1px solid #b5c8ce;border-radius:9px;background:#fff;color:var(--ink);font-size:1rem}.field select{appearance:none;background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='14' height='10'%3E%3Cpath d='m2 2 5 5 5-5' fill='none' stroke='%23576b72' stroke-width='2'/%3E%3C/svg%3E");background-repeat:no-repeat;background-position:right 14px center;padding-right:40px}.actions{display:flex;justify-content:flex-end;gap:10px;flex-wrap:wrap;margin-top:24px}.form-error{color:#a13b25;font-size:.9375rem}.grip{flex-shrink:0;width:28px;margin:-9px 0 -9px -8px;padding:9px 0;border:0;background:transparent;color:#6b7e85;font-size:1.1rem;letter-spacing:-.15em;line-height:1.4;cursor:grab;touch-action:none;border-radius:8px;user-select:none;-webkit-user-select:none}.grip:hover{background:#eef4f4;color:var(--ink)}.task.dragging{background:#f1f7f5;box-shadow:0 6px 24px #173c4026;border-radius:12px;position:relative;z-index:2;cursor:grabbing}body.is-dragging{user-select:none;-webkit-user-select:none;cursor:grabbing}.room-pill{background:#edf5f0;color:var(--green);border-radius:6px;padding:1px 8px;font-weight:600}.roombar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 20px}.roombar>span{font-size:.875rem;color:var(--muted);margin-right:4px}.chip{min-height:36px;padding:6px 14px;border:1px solid #bfd0d3;border-radius:999px;background:white;color:var(--ink);font-weight:600;font-size:.9rem}.chip[aria-pressed=true]{background:var(--green);border-color:var(--green);color:#fff}.chip small{opacity:.7;font-size:.8rem;margin-left:4px}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}
@media(max-width:820px){.layout{grid-template-columns:1fr}.side{grid-template-columns:1fr 1fr}.wrap{padding:27px 20px 45px}.top-inner{padding:18px 20px}.date{display:none}.intro{margin-bottom:24px}}@media(max-width:520px){.wrap{padding:25px 14px 35px}.top-inner{padding:16px}.top small{font-size:.8125rem}.intro h1{font-size:2.15rem}.side{grid-template-columns:1fr}.hero{padding:22px 20px}.section{padding:21px 20px}.tabs{width:100%}.tabs button{flex:1;padding:10px 7px}.progress-count{padding:11px}.presence-note{padding-left:2px}.task{gap:11px}.edit{min-width:40px}.section-heading{align-items:flex-start}.footnote{line-height:1.6}}
</style></head><body>
<header class="top"><div class="top-inner"><div class="brand"><span class="mark" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M3 11 12 3l9 8M5 10v11h14V10M9 21v-7h6v7"/></svg></span>At home</div><small>Julia &amp; Dylan’s shared list</small></div></header>
<main class="wrap"><div class="intro"><div><p class="eyebrow">Room for the things that matter</p><h1>A little less to remember.</h1><p>The last things before you leave. The little jobs when you’re home.<br>One shared list, in the right place.</p></div><div class="date" id="date"></div></div>
<nav class="placebar" aria-label="View a home"><div class="tabs"><button data-view="auto" aria-pressed="true">Follow occupancy</button><button data-view="cabin" aria-pressed="false">Cabin</button><button data-view="crosstown" aria-pressed="false">Crosstown</button></div><span class="presence-note" id="presenceNote">Checking presence…</span></nav>
<p class="notice" id="notice" hidden></p>
<div class="roombar" id="roombar" role="group" aria-label="Rooms to show" hidden></div>
<div class="layout"><div><section class="card" aria-labelledby="siteTitle"><div class="hero"><div class="hero-head"><div><h2 id="siteTitle">Your home checklist</h2><p id="siteSubtitle">Loading the shared list…</p></div><div class="progress-count"><strong id="count">—</strong><span>close-out done</span></div></div><div class="progress" role="progressbar" aria-label="Close-out progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><div id="progress" style="width:0%"></div></div></div>
<section class="section"><div class="section-heading"><h3>Before you leave</h3><span class="pill">Every visit</span></div><p class="hint">A fresh checklist after the last person leaves.</p><div id="closeout"></div></section>
<section class="section"><div class="section-heading"><h3>Around the house</h3><span class="pill" id="dueCount">Recurring care</span></div><p class="hint">Do it once. It comes back only when it’s due.</p><div id="recurring"></div></section>
<section class="section"><div class="section-heading"><h3>Projects &amp; possibilities</h3><span class="pill">At your pace</span></div><p class="hint">A few ideas worth making room for. Progress stays between visits.</p><div id="project"></div></section>
<section class="section"><button class="add" id="addTask">+ Add a task</button></section></section>
<details class="card later" id="later"><summary id="laterLabel">Scheduled for later &amp; finished projects</summary><div class="later-content" id="laterList"></div></details><p class="connection" id="error" role="alert"></p></div>
<aside class="side"><section class="card"><h3>At a glance</h3><div id="homes"></div><p id="updated"></p></section><section class="card"><h3>Made for coming and going</h3><div class="rule"><div class="rule-icon" aria-hidden="true">✓</div><div><b>Shared, wherever you open it</b><span>Check a task here and it’s checked for both of you.</span></div></div><div class="rule"><div class="rule-icon" aria-hidden="true">↻</div><div><b>Ready for your next visit</b><span>Only close-out tasks reset when the home is confirmed vacant.</span></div></div><div class="rule"><div class="rule-icon" aria-hidden="true">◷</div><div><b>Nothing comes back early</b><span>Recurring chores wait until their next due date. Projects stay done.</span></div></div></section></aside></div>
<p class="footnote">Follows home occupancy · Resets after everyone leaves · Switching views never resets a list · Drag ⋮⋮ to reorder</p></main>
<dialog id="taskDialog" aria-labelledby="dialogTitle"><form id="taskForm"><h2 id="dialogTitle">Add a task</h2><label class="field"><span>What needs doing?</span><input id="taskTitle" maxlength="180" required autocomplete="off"></label><label class="field"><span>Home</span><select id="taskSite"><option value="cabin">Cabin</option><option value="crosstown">Crosstown</option></select></label><label class="field"><span>Room (optional)</span><input id="taskRoom" maxlength="40" list="roomList" autocomplete="off" placeholder="Kitchen, Solarium, Outside…"><datalist id="roomList"></datalist></label><label class="field"><span>Notes / instructions</span><textarea id="taskNotes" rows="3" maxlength="2000" placeholder="Details, supplies, or steps to remember"></textarea></label><label class="field"><span>Task type</span><select id="taskKind"><option value="closeout">Before leaving · resets each visit</option><option value="recurring">Recurring chore · returns when due</option><option value="project">Project · keeps its progress</option></select></label><label class="field" id="monthsField" hidden><span>Repeat after completion, every (months)</span><input id="taskMonths" type="number" min="1" max="120" step="1" value="3"></label><label class="field" id="dueField" hidden><span>Next due date</span><input id="taskDue" type="date"></label><p class="hint" id="dialogHint"></p><p class="form-error" id="formError" role="alert"></p><div class="actions"><button type="button" class="button danger" id="archiveTask" hidden>Remove task</button><button type="button" class="button subtle" id="cancelTask">Cancel</button><button type="submit" class="button primary" id="saveTask">Save task</button></div></form></dialog>
<div class="toast" id="toast" role="status" hidden></div>
<script>
'use strict';
const TOKEN='__TOKEN__', $=id=>document.getElementById(id), names={cabin:'Cabin',crosstown:'Crosstown'};
let state=null, rooms=[], dragging=false, kbTimer, view='auto', editing=null, formSite=null, formCycle=null, busy=false, toastTimer, formCycles={};
try{const r=JSON.parse(localStorage.getItem('tasks-rooms')||'[]');if(Array.isArray(r))rooms=r.filter(x=>typeof x==='string');}catch{}
const NOROOM='\u0000none', DEFAULT_ROOMS=['Kitchen','Living room','Bedroom','Bathroom','Laundry','Entry','Solarium','Basement','Garage','Outside','Whole house'];
try{const saved=localStorage.getItem('tasks-view');if(['auto','cabin','crosstown'].includes(saved))view=saved;}catch{}
const selectedSites=()=>{if(view!=='auto')return [view];const p=state?.presence;const occupied=Object.keys(names).filter(s=>p?.verified&&p.sites[s]?.fresh&&p.sites[s].occupancy==='occupied');return occupied.length?occupied:Object.keys(names);};
const site=()=>selectedSites()[0];
function selectedSitesFromPresence(){return Object.keys(names).filter(s=>state.presence.sites[s]?.fresh&&state.presence.sites[s].occupancy==='occupied');}
function node(tag,text,cls){const x=document.createElement(tag);if(text!==undefined)x.textContent=text;if(cls)x.className=cls;return x;}
function prettyDate(value){if(!value)return 'Not yet';const d=new Date(value.length===10?value+'T12:00:00':value);return new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',year:'numeric'}).format(d);}
function toast(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,4500);}
function showError(text){$('error').textContent=text;}
async function refresh(){try{const r=await fetch('/api/state',{cache:'no-store'});if(!r.ok)throw Error('The shared list is unavailable. Your saved progress is kept.');state=await r.json();render();if(!busy)showError('');}catch(e){showError('Connection lost. Showing the last loaded list; changes need a connection.');}}
function render(){
 if(dragging)return;
 const fe=document.activeElement,fid=fe?.closest?.('.task')?.dataset.id,fsel=fe?.classList?.contains('grip')?'.grip':fe?.classList?.contains('edit')?'.edit':'input';
 const selected=selectedSites(), s=site(), p=state.presence, tasks=state.tasks.filter(t=>selected.includes(t.site)), close=tasks.filter(t=>t.kind==='closeout'), done=close.filter(t=>t.done).length;
 document.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.view===view)));
 $('date').textContent=new Intl.DateTimeFormat('en-US',{weekday:'long',month:'long',day:'numeric'}).format(new Date());
 $('siteTitle').textContent=selected.map(s=>names[s]).join(' & ');$('siteSubtitle').textContent=view==='auto'?(p.status==='current'?'Lists for the occupied homes.':'Both homes · occupancy is unconfirmed.'):'Browsing this home · shared with Julia & Dylan';
 $('presenceNote').textContent=p.status==='current'?'Occupied: '+selectedSitesFromPresence().map(s=>names[s]).join(' & '):'Current occupancy is unconfirmed';
 const message=p.status==='current'?'':'Presence is '+p.status+'. Showing both homes in occupancy view; saved progress is kept. Resets require verified vacancy.';
 $('notice').hidden=!message;$('notice').textContent=message;
 $('count').textContent=`${done} / ${close.length}`;const percent=close.length?Math.round(done/close.length*100):0;$('progress').style.width=percent+'%';document.querySelector('[role=progressbar]').setAttribute('aria-valuenow',percent);
 const known=[...new Set(tasks.map(t=>t.room).filter(Boolean))].sort((a,b)=>a.localeCompare(b)),keys=known.concat(tasks.some(t=>!t.room)&&known.length?[NOROOM]:[]),active=rooms.filter(r=>keys.includes(r)),filtered=active.length?tasks.filter(t=>active.includes(t.room||NOROOM)):tasks;
 renderRooms(keys,active,tasks);
 for(const kind of ['closeout','recurring','project']){
  const box=$(kind);box.replaceChildren();const visible=filtered.filter(t=>t.kind===kind&&(kind==='closeout'||!t.done));
  if(!visible.length)box.append(node('p',active.length?'Nothing here for the chosen rooms.':kind==='recurring'?'Nothing due right now. A little breathing room.':kind==='project'?'No open projects. Add an idea whenever it comes.':'No close-out tasks yet.','empty'));
  for(const t of visible)box.append(taskRow(t));
 }
 if(fid)document.querySelector('[data-id="'+CSS.escape(fid)+'"] '+fsel)?.focus();
 $('dueCount').textContent=`${tasks.filter(t=>t.kind==='recurring'&&!t.scheduled).length} due`;
 const later=tasks.filter(t=>t.scheduled||(t.kind==='project'&&t.done));$('laterLabel').textContent=`Scheduled for later & finished projects (${later.length})`;$('laterList').replaceChildren();
 if(!later.length)$('laterList').append(node('p','Nothing waiting here yet.','empty'));
 for(const t of later){const row=node('div',undefined,'later-row'),text=node('div',names[t.site]+' · '+t.title);text.append(node('small',t.scheduled?`Next due ${prettyDate(t.due_date)} · every ${t.months} month${t.months===1?'':'s'}`:`Finished ${prettyDate(t.completed_at)}`));const b=node('button',t.scheduled?'Make due now':'Reopen','button subtle');b.onclick=()=>mutateTask(t,'reopen');const edit=node('button','Edit','button subtle');edit.onclick=()=>openForm(t);row.append(text,edit,b);$('laterList').append(row);}
 $('homes').replaceChildren();for(const loc of ['cabin','crosstown']){const info=p.sites[loc],row=node('div',undefined,'home-status');row.append(node('strong',names[loc]));let label=info?({occupied:'Someone’s home',confirmed_vacant:'Confirmed vacant',possibly_vacant:'Vacancy unconfirmed',unknown:'Presence unknown'}[info.occupancy]):'Presence unavailable';if(info&&!info.fresh)label+=' · local scan stale';row.append(node('span',label));$('homes').append(row);}
 $('updated').textContent=selected.map(s=>names[s]+' last reset: '+prettyDate(state.sites[s].reset_at)).join(' · ');
}
function renderRooms(keys,active,tasks){const bar=$('roombar');bar.replaceChildren();bar.hidden=!keys.length;if(!keys.length)return;bar.append(node('span','Rooms'));const mk=(label,pressed,fn,count)=>{const b=node('button',label,'chip');b.type='button';b.setAttribute('aria-pressed',String(pressed));if(count!==undefined)b.append(node('small',String(count)));b.onclick=fn;bar.append(b);};mk('All',!active.length,()=>setRooms([]));for(const k of keys)mk(k===NOROOM?'No room':k,active.includes(k),()=>setRooms(active.includes(k)?active.filter(x=>x!==k):[...active,k]),tasks.filter(t=>(t.room||NOROOM)===k&&!t.scheduled&&!(t.kind==='project'&&t.done)).length);}
function setRooms(next){rooms=next;try{localStorage.setItem('tasks-rooms',JSON.stringify(rooms));}catch{}render();}
function roomOptions(){const used=state.tasks.map(t=>t.room).filter(Boolean);const seen=new Set(),out=[];for(const r of used.concat(DEFAULT_ROOMS)){if(!seen.has(r.toLowerCase())){seen.add(r.toLowerCase());out.push(r);}}return out;}
function canonicalRoom(value){const v=value.trim();return roomOptions().find(r=>r.toLowerCase()===v.toLowerCase())||v;}
function taskIds(box){return [...box.querySelectorAll('.task')].map(x=>x.dataset.id);}
async function saveOrder(ids,focusId){dragging=false;document.body.classList.remove('is-dragging');if(busy||ids.length<2){render();return;}busy=true;try{await send({action:'reorder',ids});showError('');}catch(e){showError(e.message);}finally{busy=false;render();if(focusId)document.querySelector('[data-id="'+CSS.escape(focusId)+'"] .grip')?.focus();}}
function startDrag(box,row,e){const grip=row.querySelector('.grip'),start=taskIds(box).join();dragging=true;document.body.classList.add('is-dragging');row.classList.add('dragging');try{grip.setPointerCapture(e.pointerId);}catch{}
 const move=ev=>{if(ev.pointerId!==e.pointerId)return;const before=[...box.querySelectorAll('.task')].find(o=>{if(o===row)return false;const r=o.getBoundingClientRect();return ev.clientY<r.top+r.height/2;})||null;if(before!==row.nextElementSibling&&before!==row)box.insertBefore(row,before);if(ev.clientY<90)scrollBy(0,-14);else if(ev.clientY>innerHeight-90)scrollBy(0,14);};
 const end=ev=>{if(ev.pointerId!==e.pointerId)return;removeEventListener('pointermove',move);removeEventListener('pointerup',end);removeEventListener('pointercancel',end);row.classList.remove('dragging');const ids=taskIds(box);saveOrder(ids.join()===start?[]:ids,row.dataset.id);};
 addEventListener('pointermove',move);addEventListener('pointerup',end);addEventListener('pointercancel',end);}
for(const kind of ['closeout','recurring','project']){const box=$(kind);box.addEventListener('pointerdown',e=>{const g=e.target.closest('.grip');if(!g||busy||e.button>0)return;e.preventDefault();startDrag(box,g.closest('.task'),e);});box.addEventListener('keydown',e=>{const g=e.target.closest('.grip');if(!g||(e.key!=='ArrowUp'&&e.key!=='ArrowDown'))return;e.preventDefault();if(busy)return;const row=g.closest('.task'),up=e.key==='ArrowUp',sib=up?row.previousElementSibling:row.nextElementSibling;if(!sib||!sib.classList.contains('task'))return;dragging=true;box.insertBefore(up?row:sib,up?sib:row);g.focus();clearTimeout(kbTimer);kbTimer=setTimeout(()=>saveOrder(taskIds(box),row.dataset.id),500);});}
function taskRow(t){const row=node('div',undefined,'task'+(t.done?' done':'')),grip=node('button','⋮⋮','grip'),check=node('input');row.dataset.id=t.id;grip.type='button';grip.setAttribute('aria-label','Reorder '+t.title+'. Drag, or use the up and down arrow keys.');check.type='checkbox';check.id='task-'+t.id;check.checked=t.done;check.disabled=busy;check.onchange=()=>mutateTask(t,check.checked?'complete':'reopen');const body=node('div',undefined,'task-body'),label=node('label',t.title);label.htmlFor=check.id;body.append(label);if(t.notes)body.append(node('p',t.notes,'hint task-notes'));const meta=node('div',undefined,'task-meta');meta.append(node('span',names[t.site]));if(t.room)meta.append(node('span',t.room,'room-pill'));if(t.kind==='recurring')meta.append(node('span',`Every ${t.months} month${t.months===1?'':'s'} · due ${prettyDate(t.due_date)}`));if(t.source_id){const a=node('a','From Cabin Magazine');a.href='http://dylans-mac-mini:8555/record/project.html?id='+encodeURIComponent(t.source_id);a.target='_blank';a.rel='noopener noreferrer';meta.append(a);}if(meta.childNodes.length)body.append(meta);const edit=node('button','Edit','edit');edit.setAttribute('aria-label','Edit '+t.title);edit.onclick=()=>openForm(t);row.append(grip,check,body,edit);return row;}
async function send(payload){const r=await fetch('/api/tasks',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+TOKEN},body:JSON.stringify(payload)});const data=await r.json();if(!r.ok){if(r.status===409)await refresh();throw Error(data.error||'Could not save this change.');}state=data;render();}
async function mutateTask(t,action){if(busy)return;busy=true;const cycle=state.sites[t.site].cycle;try{await send({action,site:t.site,cycle,id:t.id,revision:t.revision});if(t.kind==='recurring'&&action==='complete'){const updated=state.tasks.find(x=>x.id===t.id);toast('Done. Next due '+prettyDate(updated.due_date)+'.');}else if(action==='complete')toast('Checked off. Saved for both of you.');showError('');}catch(e){showError(e.message);render();}finally{busy=false;render();}}
function openForm(task=null){editing=task;formSite=task?.site||site();formCycle=state.sites[formSite].cycle;formCycles=Object.fromEntries(Object.entries(state.sites).map(([s,v])=>[s,v.cycle]));$('dialogTitle').textContent=task?'Edit task':'Add a task';$('taskTitle').value=task?.title||'';$('taskSite').value=formSite;$('taskNotes').value=task?.notes||'';$('taskRoom').value=task?.room||'';$('roomList').replaceChildren(...roomOptions().map(r=>{const o=document.createElement('option');o.value=r;return o;}));$('taskKind').value=task?.kind||'closeout';$('taskMonths').value=String(task?.months||3);$('taskDue').value=task?.due_date||state.today;$('archiveTask').hidden=!task;$('formError').textContent='';kindChanged();$('taskDialog').showModal();$('taskTitle').focus();}
function kindChanged(){const kind=$('taskKind').value;$('monthsField').hidden=kind!=='recurring';$('dueField').hidden=kind!=='recurring';$('taskMonths').required=kind==='recurring';$('taskDue').required=kind==='recurring';$('dialogHint').textContent=kind==='recurring'?'Choose the next due date. Future completions schedule the next date in calendar months.':kind==='closeout'?'Resets only after this home is confirmed vacant.':'Keeps its progress across visits. Magazine records are not changed.';if(editing)$('dialogHint').textContent+=' Changing task type starts it unchecked. Moving a close-out task starts it unchecked at the new home.';}

document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>{view=b.dataset.view;try{localStorage.setItem('tasks-view',view);}catch{}if(state)render();});
$('addTask').onclick=()=>{if(state)openForm();};$('taskKind').onchange=kindChanged;$('cancelTask').onclick=()=>$('taskDialog').close();
$('taskForm').onsubmit=async e=>{e.preventDefault();if(busy)return;busy=true;$('saveTask').disabled=true;const months=$('taskKind').value==='recurring'?Number($('taskMonths').value):0;const payload={action:editing?'edit':'add',site:formSite,cycle:formCycle,title:$('taskTitle').value.trim(),kind:$('taskKind').value,months,notes:$('taskNotes').value,room:canonicalRoom($('taskRoom').value),target_site:$('taskSite').value,target_cycle:formCycles[$('taskSite').value],due_date:$('taskKind').value==='recurring'?$('taskDue').value:null};if(editing)Object.assign(payload,{id:editing.id,revision:editing.revision});try{await send(payload);$('taskDialog').close();toast('Task saved.');}catch(e){$('formError').textContent=e.message;}finally{busy=false;$('saveTask').disabled=false;render();}};
$('archiveTask').onclick=async()=>{if(!editing||busy)return;if(!confirm('Remove this task from the shared list?'))return;busy=true;try{await send({action:'archive',site:formSite,cycle:formCycle,id:editing.id,revision:editing.revision});$('taskDialog').close();toast('Task removed.');}catch(e){$('formError').textContent=e.message;}finally{busy=false;render();}};
refresh();setInterval(()=>{if(!document.hidden&&!busy)refresh();},10000);document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!busy)refresh();});
</script></body></html>'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--state-dir", type=Path, default=HOME / "tasks-dashboard")
    parser.add_argument("--presence-dir", type=Path, default=HOME / "presence")
    args = parser.parse_args()
    os.umask(0o077)
    service = TaskService(TaskStore(args.state_dir / "tasks.sqlite"), args.presence_dir)
    service.refresh()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.service = service
    stop = threading.Event()

    def refresh_loop():
        while not stop.wait(10):
            try:
                service.refresh()
            except (OSError, sqlite3.Error):
                # Retain tasks; each following tick retries without touching scanners.
                with service.lock:
                    service.presence = {**service.presence, "verified": False,
                                        "status": "unavailable", "location": None}

    threading.Thread(target=refresh_loop, daemon=True).start()
    print(f"Household Tasks listening on {args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
