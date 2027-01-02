#!/usr/bin/env python3

import copy
import importlib.util
import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO_ROOT / "openclaw" / "bin" / "nest-dashboard.py"
SPEC = importlib.util.spec_from_file_location("nest_dashboard", MODULE_PATH)
nest_dashboard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(nest_dashboard)


class StoveHistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "stove.sqlite3"
        replacement = patch.object(nest_dashboard, "STOVE_DB", self.path)
        replacement.start()
        self.addCleanup(replacement.stop)

    def populate(self, rows):
        self.path.touch(mode=0o600)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE observations (observed,code,extra TEXT DEFAULT 'private')")
            db.executemany("INSERT INTO observations(observed,code) VALUES (?,?)", rows)

    def test_only_valid_checks_in_selected_time_range(self):
        now = 1000000000
        self.populate([(now, "dark"), (now-86400, "warm"), (now-90000, "aim"),
                       (now+1, "bright"), (now-28, "invalid"), (now-140, "unclear"),
                       (now-1.5, "warm"), (now-8760*3600-1, "dark")])
        self.assertEqual(nest_dashboard.stove_observations(24, now),
                         [[now-86400, "warm"], [now-140, "unclear"], [now, "dark"]])
        self.assertEqual(len(nest_dashboard.stove_observations(100000, now)), 4)
        self.assertEqual(len(nest_dashboard.stove_observations(-4, now)), 2)

    def test_missing_or_unusable_storage_is_distinct_from_no_checks(self):
        self.assertIsNone(nest_dashboard.stove_observations(24))
        self.assertFalse(self.path.exists())
        self.populate([])
        self.assertEqual(nest_dashboard.stove_observations(24), [])
        self.path.chmod(0o644)
        self.assertIsNone(nest_dashboard.stove_observations(24))
        self.path.chmod(0o600)
        self.path.write_bytes(b"not a database")
        self.assertIsNone(nest_dashboard.stove_observations(24))
        target = self.path.rename(self.path.with_suffix(".other"))
        self.path.symlink_to(target)
        self.assertIsNone(nest_dashboard.stove_observations(24))

    def test_stove_is_a_separate_dashboard_read_with_no_wildcard_cors(self):
        now = int(datetime.now(timezone.utc).timestamp())
        self.populate([(now-300, "bright")])
        with nest_dashboard.ThreadedHTTPServer(("127.0.0.1", 0), nest_dashboard.DashboardHandler) as server:
            worker = Thread(target=server.serve_forever, args=(.02,), daemon=True)
            worker.start()
            try:
                def fetch(headers):
                    with closing(HTTPConnection(*server.server_address, timeout=3)) as conn:
                        conn.request("GET", "/api/stove?hours=24", headers=headers)
                        reply = conn.getresponse()
                        self.assertIsNone(reply.getheader("Access-Control-Allow-Origin"))
                        self.assertIn("no-store", reply.getheader("Cache-Control"))
                        return reply.status, json.loads(reply.read())
                self.assertEqual(fetch({})[0], 403)
                self.assertEqual(fetch({"Sec-Fetch-Site":"cross-site", "X-Climate-View":"duty"})[0], 403)
                self.assertEqual(fetch({"X-Climate-View":"duty"}),
                                 (200, {"observations":[[now-300, "bright"]]}))
            finally:
                server.shutdown()
                worker.join(2)


class PresenceNormalizationTests(unittest.TestCase):
    def test_only_vacancy_people_reach_the_dashboard(self):
        state = {
            "timestamp": "2026-06-28T01:35:09.580Z",
            "people": {
                "Dylan": {
                    "cabin": False,
                    "crosstown": True,
                    "location": "crosstown",
                },
                "Julia": {
                    "cabin": False,
                    "crosstown": True,
                    "location": "crosstown",
                },
                "Potato": {
                    "cabin": True,
                    "crosstown": False,
                    "location": "cabin",
                    "source": "fi-collar",
                },
                "Guest": {
                    "cabin": True,
                    "crosstown": False,
                    "location": "cabin",
                },
            },
            "cabin": {
                "occupancy": "confirmed_vacant",
                "stateChangedAt": "2026-06-28T00:26:48.231Z",
                "scanAge": "1min",
                "fresh": True,
            },
            "crosstown": {
                "occupancy": "occupied",
                "stateChangedAt": "2026-06-28T00:26:30.734Z",
                "scanAge": "0min",
                "fresh": True,
            },
        }

        original = copy.deepcopy(state)
        normalized = nest_dashboard.normalize_presence_state(state)

        self.assertEqual(state, original)
        self.assertIsNot(normalized, state)
        self.assertIsNot(normalized["people"], state["people"])
        self.assertEqual(set(normalized["people"]), {"Dylan", "Julia"})
        self.assertEqual(normalized["people"]["Dylan"], state["people"]["Dylan"])
        self.assertEqual(normalized["people"]["Julia"], state["people"]["Julia"])
        self.assertEqual(
            normalized["cabin"]["occupancy"],
            state["cabin"]["occupancy"],
        )
        self.assertEqual(
            normalized["crosstown"]["occupancy"],
            state["crosstown"]["occupancy"],
        )

    def test_malformed_people_are_ignored_without_losing_location_state(self):
        state = {
            "people": {"Dylan": "crosstown", "Julia": None, "Potato": {}},
            "cabin": {"occupancy": "possibly_vacant"},
            "crosstown": {"occupancy": "unknown"},
        }

        normalized = nest_dashboard.normalize_presence_state(state)

        self.assertEqual(normalized["people"], {})
        self.assertEqual(normalized["cabin"], state["cabin"])
        self.assertEqual(normalized["crosstown"], state["crosstown"])

    def test_non_object_state_is_rejected(self):
        for state in (None, [], "occupied"):
            with self.subTest(state=state):
                self.assertIsNone(nest_dashboard.normalize_presence_state(state))


class PresenceHistoryTests(unittest.TestCase):
    def test_malformed_json_values_and_timestamps_are_skipped(self):
        now = datetime.now(timezone.utc)
        valid = {
            "timestamp": now.isoformat().replace("+00:00", "Z"),
            "cabin": {"occupancy": "confirmed_vacant", "people": []},
            "crosstown": {
                "occupancy": "occupied",
                "people": ["Dylan", "Julia"],
            },
        }
        records = [
            None,
            7,
            "occupied",
            [],
            {},
            {"timestamp": None},
            {"timestamp": 1234},
            {"timestamp": "not-a-timestamp"},
            {"timestamp": now.replace(tzinfo=None).isoformat()},
            valid,
        ]

        original_dir = nest_dashboard.PRESENCE_HISTORY_DIR
        try:
            with tempfile.TemporaryDirectory() as tempdir:
                nest_dashboard.PRESENCE_HISTORY_DIR = tempdir
                history_path = Path(tempdir) / f"{now:%Y-%m-%d}.jsonl"
                history_path.write_text(
                    "\n".join(json.dumps(record) for record in records) + "\n",
                    encoding="utf-8",
                )

                loaded = nest_dashboard.load_presence_history(24)
        finally:
            nest_dashboard.PRESENCE_HISTORY_DIR = original_dir

        self.assertEqual(loaded, [valid])


class CurrentSnapshotMergeTests(unittest.TestCase):
    def test_newer_airthings_sample_augments_latest_full_hvac_snapshot(self):
        full = {
            "timestamp": "2026-08-10T13:45:00Z",
            "weather": {"Philly": {"temp_f": 80}},
            "rooms": [
                {"room": "Bedroom", "source": "nest", "temp_f": 72},
                {
                    "room": "19Crosstown Living Room",
                    "source": "cielo",
                    "temp_f": 74,
                },
                {"room": "Living Room", "source": "airthings", "co2_ppm": 700},
            ],
        }
        sampler = {
            "timestamp": "2026-08-10T13:50:00Z",
            "history_origin": "airthings_ble_sampler_v1",
            "rooms": [
                {
                    "structure": "Philly",
                    "room": "Living Room",
                    "source": "airthings",
                    "co2_ppm": 750,
                }
            ],
        }

        current = nest_dashboard.merge_current_snapshot([full, sampler])

        self.assertEqual(current["timestamp"], sampler["timestamp"])
        self.assertEqual(len(current["rooms"]), 3)
        self.assertEqual(current["weather"], full["weather"])
        self.assertEqual(
            next(room for room in current["rooms"] if room["source"] == "airthings")[
                "co2_ppm"
            ],
            750,
        )
        self.assertEqual(full["rooms"][2]["co2_ppm"], 700)
        self.assertNotIn("history_origin", current)

    def test_airthings_overlay_does_not_replace_same_room_nest_card(self):
        full = {
            "timestamp": "2026-08-10T13:45:00Z",
            "rooms": [
                {"room": "Living Room", "source": "nest", "temp_f": 71},
                {"room": "Living Room", "source": "airthings", "temp_f": 70},
            ],
        }
        sampler = {
            "timestamp": "2026-08-10T13:50:00Z",
            "history_origin": "airthings_ble_sampler_v1",
            "rooms": [
                {
                    "structure": "Philly",
                    "room": "Living Room",
                    "source": "airthings",
                    "temp_f": 72,
                }
            ],
        }

        current = nest_dashboard.merge_current_snapshot([full, sampler])

        by_source = {room["source"]: room for room in current["rooms"]}
        self.assertEqual(by_source["nest"]["temp_f"], 71)
        self.assertEqual(by_source["airthings"]["temp_f"], 72)

    def test_sampler_older_than_latest_full_snapshot_is_not_overlaid(self):
        sampler = {
            "timestamp": "2026-08-10T13:40:00Z",
            "history_origin": "airthings_ble_sampler_v1",
            "rooms": [
                {"room": "Living Room", "source": "airthings", "co2_ppm": 750}
            ],
        }
        full = {
            "timestamp": "2026-08-10T13:45:00Z",
            "rooms": [
                {"room": "Bedroom", "source": "nest", "temp_f": 72},
                {"room": "Living Room", "source": "airthings", "co2_ppm": 700},
            ],
        }

        current = nest_dashboard.merge_current_snapshot([sampler, full])

        self.assertEqual(current["timestamp"], full["timestamp"])
        self.assertEqual(
            next(room for room in current["rooms"] if room["source"] == "airthings")[
                "co2_ppm"
            ],
            700,
        )

    def test_sensor_only_history_still_returns_a_current_card(self):
        sampler = {
            "timestamp": "2026-08-10T13:50:00Z",
            "history_origin": "airthings_ble_sampler_v1",
            "rooms": [
                {"room": "Living Room", "source": "airthings", "co2_ppm": 750}
            ],
        }

        current = nest_dashboard.merge_current_snapshot([sampler])

        self.assertEqual(current["timestamp"], sampler["timestamp"])
        self.assertIsNone(current["hvac_timestamp"])
        self.assertEqual(current["rooms"], [dict(sampler["rooms"][0], observed_at=sampler["timestamp"])])

    def test_missing_provider_keeps_own_time_without_filling_history(self):
        full = {"timestamp": "2026-08-10T12:00:00Z",
                "rooms": [{"room": "Office", "source": "nest", "temp_f": 70}]}
        partial = {"timestamp": "2026-08-10T12:30:00Z", "missing_sources": ["nest"],
                   "rooms": [{"room": "Room", "source": "mysa", "temp_f": 72}]}
        sensor = {"timestamp": "2026-08-10T13:45:00Z", "history_origin": "airthings_ble_sampler_v1",
                  "rooms": [{"room": "Living Room", "source": "airthings", "co2_ppm": 750}]}
        current = nest_dashboard.merge_current_snapshot([full, partial, sensor])
        self.assertEqual(current["hvac_timestamp"], partial["timestamp"])
        rooms = {room["source"]: room for room in current["rooms"]}
        self.assertTrue(rooms["nest"]["last_known"])
        self.assertEqual(rooms["nest"]["observed_at"], full["timestamp"])
        self.assertEqual(rooms["airthings"]["observed_at"], sensor["timestamp"])
        self.assertEqual(len(partial["rooms"]), 1)
        self.assertNotIn("last_known", full["rooms"][0])


class MultiSensorMergeTests(unittest.TestCase):
    def test_full_snapshot_keeps_independent_older_sensor_room(self):
        records = [
            {"timestamp": "2026-11-08T13:00:00Z", "history_origin": "airvalent_ble_sampler_v1",
             "rooms": [{"room": "19Crosstown Living Room", "source": "airvalent", "co2_ppm": 660}]},
            {"timestamp": "2026-11-08T13:01:00Z", "rooms": [
                {"room": "19Crosstown Living Room", "source": "cielo", "temp_f": 72}]},
            {"timestamp": "2026-11-08T13:02:00Z", "history_origin": "airthings_ble_sampler_v1",
             "rooms": [{"room": "Living Room", "source": "airthings", "co2_ppm": 700}]},
        ]
        current = nest_dashboard.merge_current_snapshot(records)
        self.assertEqual({r["source"] for r in current["rooms"]}, {"airvalent", "cielo", "airthings"})
        self.assertEqual(current["timestamp"], records[-1]["timestamp"])

    def test_hourly_downsample_retains_each_stream(self):
        records = [{"timestamp": f"2026-11-08T13:{minute:02d}:00Z", "rooms": [], **origin}
                   for minute, origin in [(0, {}), (1, {"history_origin": "airvalent_ble_sampler_v1"}),
                                         (2, {"history_origin": "airthings_ble_sampler_v1"}),
                                         (5, {"history_origin": "airvalent_ble_sampler_v1"})]]
        self.assertEqual(nest_dashboard._downsample_hourly(records), records[:3])


class PresenceHtmlContractTests(unittest.TestCase):
    def test_presence_refresh_is_faster_than_climate_refresh(self):
        html = nest_dashboard.DASHBOARD_HTML
        self.assertIn("setInterval(refreshPresence, 60 * 1000)", html)
        self.assertIn("setInterval(refresh, 5 * 60 * 1000)", html)

    def test_uses_canonical_vacancy_states_without_partial_state(self):
        html = nest_dashboard.DASHBOARD_HTML

        self.assertNotIn("isPartial", html)
        self.assertNotIn("presence-badge.partial", html)
        self.assertNotIn("> Partial<", html)
        for occupancy in ("occupied", "confirmed_vacant", "possibly_vacant"):
            with self.subTest(occupancy=occupancy):
                self.assertIn(occupancy, html)

    def test_presence_rendering_fails_closed_on_untrusted_values(self):
        html = nest_dashboard.DASHBOARD_HTML

        self.assertIn("switch (occupancy)", html)
        self.assertIn("default: return UNKNOWN_VACANCY_STATE_VIEW;", html)
        self.assertNotIn("VACANCY_STATE_VIEW[occupancy]", html)
        self.assertIn(
            "presenceState.people?.[name]?.[struct.loc] === true",
            html,
        )

        overlay = html.split("const presenceOverlayPlugin", 1)[1].split(
            "const chartDefaults", 1
        )[0]
        self.assertIn("p && typeof p === 'object'", overlay)
        self.assertIn("typeof p.timestamp === 'string'", overlay)
        self.assertIn("Number.isFinite(Date.parse(p.timestamp))", overlay)
        self.assertIn("p[loc] && typeof p[loc] === 'object'", overlay)
        self.assertLess(overlay.index(".filter(p =>"), overlay.index(".sort("))


@unittest.skipUnless(shutil.which("node"), "Node is required for UI behavior tests")
class StoredAirConditionerTests(unittest.TestCase):
    def test_presence_refresh_only_updates_cards_and_rejects_late_responses(self):
        self.run_ui(r"""
(async () => {
  currentSnapshot = {rooms: []};
  const renders = [];
  renderLocationGroups = (snapshot, state) => renders.push({snapshot, state});
  const pending = [];
  globalThis.fetch = (url, options) => {
    assert.equal(url, '/api/presence');
    assert.equal(options.cache, 'no-store');
    return new Promise(resolve => pending.push(resolve));
  };
  const first = refreshPresence();
  const second = refreshPresence();
  const latest = {crosstown: {occupancy: 'occupied'}};
  pending[1]({ok: true, json: async () => latest});
  await second;
  pending[0]({ok: true, json: async () => ({crosstown: {occupancy: 'confirmed_vacant'}})});
  await first;
  assert.equal(renders.length, 1);
  assert.equal(renders[0].snapshot, currentSnapshot);
  assert.equal(currentPresenceState, latest);
  globalThis.fetch = async () => {throw Error('offline');};
  await refreshPresence();
  assert.equal(renders.length, 1);
  assert.equal(currentPresenceState, latest);
  globalThis.fetch = async () => ({ok: false});
  await refreshPresence();
  assert.equal(renders.length, 1);
})().catch(error => {console.error(error); process.exitCode = 1;});
""")

    def run_ui(self, assertions, saved=None, storage_blocked=False):
        script = nest_dashboard.DASHBOARD_HTML.split("<script>", 1)[1].split("</script>", 1)[0]
        script = script.split("// Initial load + auto-refresh", 1)[0]
        bootstrap = r"""
const assert = require('node:assert/strict');
const nodes = {};
const document = {
  documentElement: {},
  getElementById(id) {
    return nodes[id] ||= {innerHTML: '', textContent: '', attrs: {}, handlers: {},
      classList: {toggle() {}, add() {}, remove() {}},
      setAttribute(key, value) {this.attrs[key] = value;},
      addEventListener(key, fn) {this.handlers[key] = fn;}};
  },
  querySelectorAll() {return [];}
};
const getComputedStyle = () => ({getPropertyValue: () => ''});
const localStorage = {
  getItem() {if (storageBlocked) throw Error('blocked'); return saved;},
  setItem(key, value) {if (storageBlocked) throw Error('blocked'); saved = value;}
};
"""
        result = subprocess.run(
            [shutil.which("node"), "-"],
            input=(f"let saved = {json.dumps(saved)}; const storageBlocked = {json.dumps(storage_blocked)};\n"
                   + bootstrap + script + assertions),
            text=True, capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_stove_duty_counts_only_clear_checks_in_their_hour(self):
        self.run_ui(r"""
const hour = Date.parse('2026-12-31T18:00:00Z') / 1000;
const now = (hour + 3*3600) * 1000;
const snap = {timestamp:'2026-12-31T18:30:00Z',rooms:[
  {room:'Living Room',source:'nest',hvac:'OFF'}
]};
const observations = [[hour,'warm'], [hour+50,'unclear'], [hour+60,'bright'],
  [hour+70,'aim'], [hour+3599,'dark'], [hour+3600,'warm'], [hour+7200,'unclear'],
  [hour+10800,'dark'], [hour+10801,'warm'], [hour-86400,'warm'],
  [hour+200,'bogus'], [hour+300.5,'warm'], null, ['bad','dark']];
const duty = computeHvacDuty([snap],observations,now);
assert.deepEqual(duty['Living Room'], [{x:'2026-12-31T18:00:00Z',y:0}]);
assert.deepEqual(duty['Pellet stove'], [
  {x:'2026-12-31T18:00:00Z',y:50,flames:1,checks:2,uncertain:3},
  {x:'2026-12-31T19:00:00Z',y:100,flames:1,checks:1,uncertain:0},
  {x:'2026-12-31T21:00:00Z',y:0,flames:0,checks:1,uncertain:0},
]);
assert.deepEqual(computeHvacDuty([],[[hour,'aim'],[hour+1,'unclear']],now)[STOVE_NAME],[]);
assert.equal(computeHvacDuty([],null,now)[STOVE_NAME],undefined);
const tooltip = raw => chartDefaults.plugins.tooltip.callbacks.label({
  dataset:{label:STOVE_NAME},raw,formattedValue:String(raw.y)});
assert.deepEqual(tooltip(duty[STOVE_NAME][0]), [
  'Pellet stove (Cabin) · 50%', 'Flame seen in 1 of 2 clear checks · 3 inconclusive']);
currentStructure = 'Philly';
assert.deepEqual(tooltip(duty[STOVE_NAME][1]), [
  'Pellet stove (Cabin) · 100%', 'Flame seen in 1 of 1 clear check']);
assert.equal(computeHvacDuty([],[[hour,'warm'],[hour+1,'dark'],[hour+2,'warm']],now)[STOVE_NAME][0].y,67);
currentStructure = '19Crosstown';
assert.deepEqual(computeHvacDuty([snap],observations,now),{});
""")

    def test_stove_uses_the_same_grouped_bar_chart_as_the_thermostats(self):
        self.run_ui(r"""
(async () => {
  const stamp = Math.floor(Date.now()/1000)-60;
  const snapshot = {timestamp:new Date(stamp*1000).toISOString(), rooms:[
    {room:'Solarium',source:'nest',hvac:'HEATING'},
    {room:'19Crosstown Basement',source:'cielo',hvac:'OFF'},
  ]};
  fetchData = async () => ({snapshots:[snapshot]});
  fetchStove = async () => [[stamp,'warm']];
  renderLocationGroups = refreshPresence = renderGroupedLegend = () => {};
  globalThis.Chart = class {
    constructor(ctx, config) {this.config = config;}
    destroy() {}
  };
  for (const place of ['all','Philly','19Crosstown']) {
    currentStructure = place;
    await refresh();
    assert.equal(hvacChart.config.type,'bar');
    const datasets = hvacChart.config.data.datasets;
    assert.ok(datasets.every(d => !d.type || d.type === 'bar'));
    const stove = datasets.find(d => d.label === 'Pellet stove');
    if (place === '19Crosstown') {assert.equal(stove,undefined);continue;}
    assert.equal(stove._group,'Cabin');
    assert.equal(stove.borderColor,'#16a34a');
    assert.equal(stove.backgroundColor,'#16a34a99');
    const nest = datasets.find(d => d.label === 'Solarium');
    assert.equal(stove.data[0].x,nest.data[0].x);
    assert.equal(stove.data[0].y,100);
    assert.equal(stove.borderWidth,nest.borderWidth);
  }
})().catch(error => {console.error(error);process.exitCode=1;});
""")

    def test_stove_feed_is_scoped_and_missing_checks_never_mean_off(self):
        self.run_ui(r"""
(async () => {
  let calls=0;
  const rows = [[Math.floor(Date.now()/1000)-90,'dark']];
  globalThis.fetch=async (path,opts)=>{
    calls++;
    assert.equal(path,'/api/stove?hours=168');
    assert.equal(opts.mode,'same-origin');assert.equal(opts.cache,'no-store');
    assert.equal(opts.headers['X-Climate-View'],'duty');
    return {ok:true,json:async()=>({observations:rows})};
  };
  assert.equal(await fetchStove(168,'19Crosstown'),null);assert.equal(calls,0);
  for (const place of ['Philly','all']) assert.deepEqual(await fetchStove(168,place),rows);
  assert.equal(calls,2);
  globalThis.fetch=async()=>{throw new Error('offline')};
  assert.equal(await fetchStove(168,'all'),null);
})().catch(error=>{console.error(error);process.exitCode=1;});
""")

    def test_airvalent_cards_charts_and_staleness(self):
        self.run_ui(r"""
const timestamp = new Date().toISOString();
const air = {room: '19Crosstown Living Room', source: 'airvalent', co2_ppm: 660,
  connectivity: 'ONLINE', read_at: timestamp, last_known_co2_ppm: 660};
const snapshot = {timestamp, rooms: [air,
  {room: '19Crosstown Living Room', source: 'cielo', temp_f: 72, hvac: 'OFF'}]};
computeDisplayCollisions([snapshot]);
renderLocationGroups(snapshot, null);
assert.ok(nodes.locationGroups.innerHTML.includes('Living Room (Airvalent)'));
assert.ok(nodes.locationGroups.innerHTML.includes('660 ppm'));
assert.ok(nodes.locationGroups.innerHTML.includes('72.0°F'));
const series = buildTimeSeries([snapshot]);
assert.equal(series['Living Room (Airvalent)'].co2[0].y, 660);
assert.ok(!Object.keys(computeHvacDuty([snapshot])).some(n => n.includes('Airvalent')));
air.read_at = new Date(Date.now() - 16 * 60 * 1000).toISOString();
renderLocationGroups(snapshot, null);
assert.ok(nodes.locationGroups.innerHTML.includes('Stale'));
assert.ok(nodes.locationGroups.innerHTML.includes('Last known 660 ppm'));
assert.ok(nodes.locationGroups.innerHTML.includes('Unavailable'));
air.error = 'reauth_required';
renderLocationGroups(snapshot, null);
assert.ok(nodes.locationGroups.innerHTML.includes('Needs pairing'));
""")

    def test_only_stored_cabin_units_are_hidden_from_cards_and_charts(self):
        self.run_ui(r"""
const rooms = [
  {room: 'Air Conditioner', source: 'midea'},
  {room: 'Philly Lil Air Conditioner', source: 'midea'},
  {room: 'Solarium', source: 'nest'},
  {room: '19Crosstown Living Room', source: 'cielo'},
  {room: '19Crosstown Cat Room', source: 'mysa'},
  {room: 'Living Room', source: 'airthings'},
  {room: 'New unit', source: 'midea'},
];
const snapshot = {timestamp: '2026-10-18T12:00:00Z', rooms};
const original = JSON.stringify(snapshot);
assert.equal(showStoredACs, false);
assert.equal(filterRooms(rooms).length, 5);
computeDisplayCollisions([snapshot]);
renderLocationGroups(snapshot, null);
assert.ok(!nodes.locationGroups.innerHTML.includes('Air Conditioner'));
assert.ok(nodes.locationGroups.innerHTML.includes('Solarium'));
assert.ok(!Object.keys(buildTimeSeries([snapshot])).some(n => n.includes('Air Conditioner')));
assert.ok(!Object.keys(computeHvacDuty([snapshot])).some(n => n.includes('Air Conditioner')));
currentStructure = '19Crosstown';
assert.equal(filterRooms(rooms).length, 2);
currentStructure = 'Philly';
assert.equal(filterRooms(rooms).length, 3);
let refreshCount = 0;
refresh = () => {refreshCount++;};
nodes.storedAcToggle.handlers.click();
assert.equal(saved, 'true');
assert.equal(nodes.storedAcToggle.attrs['aria-pressed'], 'true');
assert.equal(filterRooms(rooms).length, 5);
renderLocationGroups(snapshot, null);
assert.ok(nodes.locationGroups.innerHTML.includes('Air Conditioner'));
assert.ok(Object.keys(buildTimeSeries([snapshot])).some(n => n.includes('Air Conditioner')));
assert.ok(Object.keys(computeHvacDuty([snapshot])).some(n => n.includes('Air Conditioner')));
nodes.storedAcToggle.handlers.click();
assert.equal(saved, 'false');
assert.equal(nodes.storedAcToggle.attrs['aria-pressed'], 'false');
assert.equal(refreshCount, 2);
assert.equal(JSON.stringify(snapshot), original);
""")

    def test_saved_preference_and_unavailable_storage(self):
        self.run_ui("assert.equal(showStoredACs, true);", saved="true")
        self.run_ui(r"""
assert.equal(showStoredACs, false);
refresh = () => {};
nodes.storedAcToggle.handlers.click();
assert.equal(showStoredACs, true);
assert.equal(nodes.storedAcToggle.attrs['aria-pressed'], 'true');
""", storage_blocked=True)


class ClimateSourceHtmlContractTests(unittest.TestCase):
    def test_airthings_card_and_air_quality_charts_are_present(self):
        html = nest_dashboard.DASHBOARD_HTML

        self.assertIn("r.source === 'airthings'", html)
        for field in (
            "co2_ppm",
            "voc_ppb",
            "noise_dba",
            "light_lux",
            "pressure_hpa",
            "battery_percent",
        ):
            with self.subTest(field=field):
                self.assertIn(field, html)
        self.assertIn('canvas id="co2Chart"', html)
        self.assertIn('canvas id="vocChart"', html)
        self.assertIn("const current = data.current ||", html)
        self.assertIn("renderLocationGroups(current, currentPresenceState)", html)
        self.assertIn("renderLocationGroups(currentSnapshot, state)", html)

    def test_midea_cards_include_power_and_preserve_unknown_values(self):
        html = nest_dashboard.DASHBOARD_HTML

        self.assertIn("r.source === 'midea'", html)
        self.assertIn("Number.isFinite(r.power_w)", html)
        self.assertIn("`${r.power_w.toFixed(0)} W`", html)
        self.assertIn("r.connectivity === 'OFFLINE'", html)
        self.assertIn("'Unavailable'", html)

    def test_midea_hvac_duty_uses_fan_active_percentage(self):
        html = nest_dashboard.DASHBOARD_HTML
        duty = html.split("const MIDEA_FAN_ACTIVE_PERCENT", 1)[1].split(
            "// ── Presence rendering", 1
        )[0]

        for name, percent in (
            ("silent", 20),
            ("low", 40),
            ("medium", 60),
            ("high", 80),
            ("full", 100),
        ):
            with self.subTest(name=name):
                self.assertIn(f"{name}: {percent}", duty)
        self.assertIn("if (room.hvac === 'OFF') return 0;", duty)
        self.assertIn("Math.min(100, Math.max(0, room.fan))", duty)
        self.assertIn("return 100;", duty)
        self.assertIn("if (r.source === 'midea')", duty)
        self.assertIn(
            "buckets[name][hourKey].dutySum += "
            "mideaFanActivePercent(r);",
            duty,
        )
        self.assertLess(
            duty.index("if (r.source === 'midea')"),
            duty.index("else if (r.duty_pct != null)"),
        )

    def test_unknown_measurements_are_not_plotted_as_zero(self):
        html = nest_dashboard.DASHBOARD_HTML

        self.assertIn(
            "if (Number.isFinite(r.temp_f)) series[name].temps.push",
            html,
        )
        self.assertIn(
            "if (Number.isFinite(r.humidity)) series[name].humids.push",
            html,
        )
        self.assertIn(
            "if (Number.isFinite(r.setpoint_f)) series[name].setpoints.push",
            html,
        )
        self.assertIn(
            "if (Number.isFinite(r.co2_ppm)) series[name].co2.push",
            html,
        )
        self.assertIn(
            "if (Number.isFinite(r.voc_ppb)) series[name].vocs.push",
            html,
        )

    def test_same_room_from_multiple_sources_gets_distinct_series(self):
        html = nest_dashboard.DASHBOARD_HTML

        self.assertIn("function roomSourceCollisionKey(room)", html)
        self.assertIn("sources.size > 1", html)
        self.assertIn("function roomSeriesName(room)", html)
        self.assertIn("roomSeriesName(r)", html)
        self.assertIn("sourceLabel(r.source)", html)


if __name__ == "__main__":
    unittest.main()
