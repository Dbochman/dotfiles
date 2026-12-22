'use strict';

// Deterministic, side-effect-free household model. The caller owns the
// clock, snapshot, previous state, and commits. No scanner or filesystem I/O.
function evaluatePresence({prev, cabin, crosstown, potato, now, cabinTracked, crosstownTracked}) {
  const allTracked = [...new Set([...cabinTracked, ...crosstownTracked])];
  if (!Number.isFinite(Date.parse(now))) throw new Error('invalid_evaluation_time');
  const nowMs = Date.parse(now);
  const cabinPresence = cabin.presence || {};
  const crosstownPresence = crosstown.presence || {};

  // Scans older than 30 minutes cannot support cross-location correlation.
  const cabinAge = cabin.timestamp ? (nowMs - new Date(cabin.timestamp).getTime()) / 60000 : 999;
  const crosstownAge = crosstown.timestamp ? (nowMs - new Date(crosstown.timestamp).getTime()) / 60000 : 999;
  const cabinFresh = typeof cabin.timestamp === 'string' && cabinAge >= -5 && cabinAge < 30;
  const crosstownFresh = typeof crosstown.timestamp === 'string' && crosstownAge >= -5 && crosstownAge < 30;

  const people = {};
  for (const person of allTracked) {
    const seenAtCabin = cabinFresh && cabinPresence[person]?.present === true;
    const seenAtCrosstown = crosstownFresh && crosstownPresence[person]?.present === true;
    const prevLoc = prev.people?.[person]?.location || 'unknown';
    let location;
    if (seenAtCabin && seenAtCrosstown) location = prevLoc;
    else if (seenAtCabin) location = 'cabin';
    else if (seenAtCrosstown) location = 'crosstown';
    else location = prevLoc;
    people[person] = {
      cabin: location === 'cabin',
      crosstown: location === 'crosstown',
      location
    };
  }

  // Potato remains informational and never participates in vacancy decisions.
  if (potato && !potato.error && potato.latitude != null) {
    const location = potato.at_location && (potato.location === 'cabin' || potato.location === 'crosstown')
      ? potato.location : 'traveling';
    people.Potato = {
      cabin: location === 'cabin',
      crosstown: location === 'crosstown',
      location,
      activity: potato.activity || null,
      distance_m: potato.distance_m ?? null,
      source: 'fi-collar'
    };
  }

  function occupancy(location) {
    const tracked = location === 'cabin' ? cabinTracked : crosstownTracked;
    const hereFresh = location === 'cabin' ? cabinFresh : crosstownFresh;
    const otherFresh = location === 'cabin' ? crosstownFresh : cabinFresh;
    const herePresence = location === 'cabin' ? cabinPresence : crosstownPresence;
    const here = location;
    const there = location === 'cabin' ? 'crosstown' : 'cabin';
    const anyFreshDirectHere = hereFresh && tracked.some(person => herePresence[person]?.present === true);
    const anyHere = tracked.some(person => people[person]?.[here]);
    const noneHere = tracked.every(person => !people[person]?.[here]);
    const allThere = tracked.every(person => people[person]?.[there]);
    if (anyHere || anyFreshDirectHere) return 'occupied';
    if (noneHere && allThere && otherFresh) return 'confirmed_vacant';
    if (noneHere) return 'possibly_vacant';
    return 'unknown';
  }

  const cabinOccupancy = occupancy('cabin');
  const crosstownOccupancy = occupancy('crosstown');
  const transitions = [];
  const prevCabin = prev.cabin?.occupancy;
  const prevCrosstown = prev.crosstown?.occupancy;
  if (prevCabin && prevCabin !== cabinOccupancy) {
    transitions.push({ location: 'cabin', from: prevCabin, to: cabinOccupancy, timestamp: now });
  }
  if (prevCrosstown && prevCrosstown !== crosstownOccupancy) {
    transitions.push({ location: 'crosstown', from: prevCrosstown, to: crosstownOccupancy, timestamp: now });
  }
  for (const person of allTracked) {
    const prevLoc = prev.people?.[person]?.location;
    const currLoc = people[person].location;
    const actuallyDetected =
      (cabinFresh && cabinPresence[person]?.present === true) ||
      (crosstownFresh && crosstownPresence[person]?.present === true);
    // First assignment is a baseline, never a move from an invented site.
    if (['cabin', 'crosstown'].includes(prevLoc) && prevLoc !== currLoc && currLoc !== 'unknown' && actuallyDetected) {
      transitions.push({ person, event: 'relocated', from: prevLoc, to: currLoc, timestamp: now });
    }
  }

  return {
    timestamp: now,
    people,
    cabin: {
      occupancy: cabinOccupancy,
      stateChangedAt: (prevCabin && prevCabin !== cabinOccupancy) ? now : (prev.cabin?.stateChangedAt || now),
      scanAge: Math.round(cabinAge) + 'min',
      observedAt: cabin.timestamp || null,
      fresh: cabinFresh
    },
    crosstown: {
      occupancy: crosstownOccupancy,
      stateChangedAt: (prevCrosstown && prevCrosstown !== crosstownOccupancy)
        ? now : (prev.crosstown?.stateChangedAt || now),
      scanAge: Math.round(crosstownAge) + 'min',
      observedAt: crosstown.timestamp || null,
      fresh: crosstownFresh
    },
    transitions
  };
}

module.exports = {evaluatePresence};
