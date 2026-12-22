#!/usr/bin/env bash
# Evaluate frozen inputs without the scanner, publication worker or a state directory.
set -euo pipefail
scripts=$(cd "$(dirname "$0")/../workspace/scripts" && pwd)
version=$(sed -n 's/^PRESENCE_RUNTIME_DIR="\(presence-v[0-9]*\)"$/\1/p' "$scripts/presence-detect.sh")
node - "$scripts/$version/evaluator.cjs" <<'JS'
'use strict';
const assert = require('node:assert/strict');
const {evaluatePresence} = require(process.argv[2]);
const now = '2026-08-10T12:30:00Z';
function freeze(item) {
  if (item && typeof item === 'object') {
    for (const value of Object.values(item)) freeze(value);
    Object.freeze(item);
  }
  return item;
}
const scan = present => ({timestamp: now, presence: {A: {present}, B: {present}}});
const input = freeze({prev: {}, cabin: scan(true), crosstown: scan(false), now,
                      cabinTracked: ['A', 'B'], crosstownTracked: ['A', 'B']});
const initial = evaluatePresence(input);
assert.deepEqual(initial, evaluatePresence(input));
assert.equal(initial.people.A.location, 'cabin');
assert.equal(initial.crosstown.occupancy, 'confirmed_vacant');
assert.deepEqual(initial.transitions, []);
// Legacy location files or previous state cannot reintroduce a pet as a resident.
const legacy = {location: 'cabin', latitude: 1, at_location: true};
assert.deepEqual(evaluatePresence({...input, potato: legacy}), initial);
const oldState = {...initial, people: {...initial.people, Potato: legacy}};
assert.deepEqual(evaluatePresence({...input, prev: oldState}), evaluatePresence({...input, prev: initial}));
const ambiguous = evaluatePresence(freeze({...input, prev: initial, crosstown: scan(true)}));
assert.equal(ambiguous.people.A.location, 'cabin');
assert.equal(ambiguous.crosstown.occupancy, 'occupied');
const moved = evaluatePresence(freeze({...input, prev: initial, cabin: scan(false), crosstown: scan(true)}));
assert.equal(moved.transitions.filter(t => t.event === 'relocated').length, 2);
assert.equal(moved.cabin.occupancy, 'confirmed_vacant');
const stale = evaluatePresence(freeze({...input, prev: initial, now: '2026-08-10T13:00:00Z'}));
assert.equal(stale.cabin.fresh, false);
assert.equal(stale.crosstown.occupancy, 'possibly_vacant');
assert.equal(stale.people.A.location, 'cabin');
JS
