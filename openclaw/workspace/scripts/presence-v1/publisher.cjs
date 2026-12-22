'use strict';

const {evaluatePresence} = require('./evaluator.cjs');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const mode = process.argv[2];
const cabinTracked = JSON.parse(process.argv[3]);
const crosstownTracked = JSON.parse(process.argv[4]);
const args = process.argv.slice(5);
const allTracked = [...new Set([...cabinTracked, ...crosstownTracked])];
const stateDir = process.env.PRESENCE_STATE_DIR;
const outboxDir = process.env.PRESENCE_OUTBOX_DIR;
const outboxEnabled = process.env.PRESENCE_OUTBOX_ENABLED === '1';
const stateFile = path.join(stateDir, 'state.json');
const prevFile = path.join(stateDir, 'prev-evaluated.json');
const eventsFile = path.join(stateDir, 'events.json');
const producerStateFile = path.join(outboxDir, 'producer-state.json');
const missingStateHash = sha256('presence-state-missing-v1');

function sha256(value) {
  return crypto.createHash('sha256').update(value).digest('hex');
}

function stableStringify(value) {
  if (value === null || typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return '[' + value.map(stableStringify).join(',') + ']';
  const keys = Object.keys(value).sort();
  return '{' + keys.map(key => JSON.stringify(key) + ':' + stableStringify(value[key])).join(',') + '}';
}

function stateHash(value) {
  return sha256(stableStringify(value));
}

function fsyncDirectory(directory) {
  const fd = fs.openSync(directory, fs.constants.O_RDONLY);
  try {
    fs.fsyncSync(fd);
  } finally {
    fs.closeSync(fd);
  }
}

function ensureDirectory(directory, fileMode, exactMode) {
  try {
    fs.mkdirSync(directory, { recursive: true, mode: fileMode });
  } catch (error) {
    if (error.code !== 'EEXIST') throw error;
  }
  const metadata = fs.lstatSync(directory);
  if (!metadata.isDirectory() || metadata.isSymbolicLink()) throw new Error('unsafe_directory');
  if (typeof process.getuid === 'function' && metadata.uid !== process.getuid()) {
    throw new Error('wrong_directory_owner');
  }
  if (exactMode && (metadata.mode & 0o777) !== fileMode) throw new Error('unsafe_directory_mode');
}

function ensureOutbox() {
  ensureDirectory(outboxDir, 0o700, true);
}

function atomicWrite(target, contents, fileMode = 0o600) {
  const directory = path.dirname(target);
  ensureDirectory(directory, 0o700, false);
  const temporary = target + '.tmp.' + process.pid + '.' + crypto.randomBytes(8).toString('hex');
  let fd;
  try {
    fd = fs.openSync(
      temporary,
      fs.constants.O_WRONLY | fs.constants.O_CREAT | fs.constants.O_EXCL | fs.constants.O_NOFOLLOW,
      fileMode
    );
    fs.writeFileSync(fd, contents, 'utf8');
    fs.fchmodSync(fd, fileMode);
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = undefined;
    fs.renameSync(temporary, target);
    fsyncDirectory(directory);
  } catch (error) {
    if (fd !== undefined) {
      try { fs.closeSync(fd); } catch {}
    }
    try { fs.unlinkSync(temporary); } catch {}
    throw error;
  }
}

function atomicWriteJson(target, value) {
  atomicWrite(target, JSON.stringify(value, null, 2) + '\n');
}

function readOptionalJson(target, protectedFile = false) {
  try {
    if (protectedFile) validateProtectedFile(target);
    return JSON.parse(fs.readFileSync(target, 'utf8'));
  } catch (error) {
    if (error.code === 'ENOENT') return null;
    throw error;
  }
}

function currentCanonical() {
  let value;
  try {
    value = JSON.parse(fs.readFileSync(stateFile, 'utf8'));
  } catch (error) {
    if (error.code === 'ENOENT') return { value: null, hash: missingStateHash };
    throw error;
  }
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('invalid_state');
  return { value, hash: stateHash(value) };
}

function validateProtectedFile(target) {
  const metadata = fs.lstatSync(target);
  if (!metadata.isFile() || metadata.isSymbolicLink()) throw new Error('unsafe_outbox_file');
  if (typeof process.getuid === 'function' && metadata.uid !== process.getuid()) {
    throw new Error('wrong_outbox_owner');
  }
  if ((metadata.mode & 0o077) !== 0) throw new Error('unsafe_outbox_mode');
  if (metadata.size <= 0 || metadata.size > 8 * 1024 * 1024) throw new Error('unsafe_outbox_size');
}

function exactKeys(value, expected) {
  const actual = Object.keys(value).sort();
  const wanted = [...expected].sort();
  return actual.length === wanted.length && actual.every((key, index) => key === wanted[index]);
}

function validateProducerState(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value) ||
      !exactKeys(value, ['schema_version', 'sequence', 'observation_id', 'state_hash', 'evaluated_at']) ||
      value.schema_version !== 1 ||
      !Number.isSafeInteger(value.sequence) || value.sequence < 1 ||
      typeof value.observation_id !== 'string' || !/^[0-9a-f]{64}$/.test(value.observation_id) ||
      typeof value.state_hash !== 'string' || !/^[0-9a-f]{64}$/.test(value.state_hash) ||
      typeof value.evaluated_at !== 'string' || !Number.isFinite(Date.parse(value.evaluated_at))) {
    throw new Error('invalid_producer_state');
  }
  return value;
}

function validateNormalizedEvent(event, legacy = false) {
  const fields = [
    'schema_version', 'source_event_id', 'event_type', 'site', 'entity_kind',
    'entity_alias', 'occurred_at', 'observed_at', 'time_precision', 'attributes'
  ];
  if (!event || typeof event !== 'object' || Array.isArray(event) || !exactKeys(event, fields) ||
      event.schema_version !== 1 ||
      typeof event.source_event_id !== 'string' || !/^presence_[0-9a-f]{64}$/.test(event.source_event_id) ||
      !['presence.occupancy_changed', 'presence.person_relocated'].includes(event.event_type) ||
      !['cabin', 'crosstown'].includes(event.site) ||
      !['site', 'person'].includes(event.entity_kind) ||
      typeof event.entity_alias !== 'string' || !/^[a-z][a-z0-9_]{0,63}$/.test(event.entity_alias) ||
      typeof event.occurred_at !== 'string' || !Number.isFinite(Date.parse(event.occurred_at)) ||
      typeof event.observed_at !== 'string' || !Number.isFinite(Date.parse(event.observed_at)) ||
      event.time_precision !== 'evaluation' ||
      !event.attributes || typeof event.attributes !== 'object' || Array.isArray(event.attributes)) {
    throw new Error('invalid_normalized_event');
  }
  if (event.event_type === 'presence.occupancy_changed') {
    if (event.entity_kind !== 'site' || event.entity_alias !== event.site ||
        !exactKeys(event.attributes, ['previous', 'current', 'confidence', 'evidence_at', 'state_hash']) ||
        !['occupied', 'confirmed_vacant', 'possibly_vacant', 'unknown'].includes(event.attributes.previous) ||
        !['occupied', 'confirmed_vacant', 'possibly_vacant', 'unknown'].includes(event.attributes.current) ||
        event.attributes.confidence !== 'canonical') {
      throw new Error('invalid_occupancy_event');
    }
  } else if (event.entity_kind !== 'person' ||
      !exactKeys(event.attributes, ['person_alias', 'from_site', 'to_site', 'confidence', 'evidence_at', 'state_hash']) ||
      event.attributes.person_alias !== event.entity_alias ||
      event.attributes.to_site !== event.site ||
      event.attributes.confidence !== 'positive_detection') {
    throw new Error('invalid_relocation_event');
  }
  if (!(legacy && event.attributes.from_site === 'unknown') &&
      !['cabin', 'crosstown'].includes(event.attributes.from_site) &&
      event.event_type === 'presence.person_relocated') throw new Error('invalid_relocation_from');
  if (!['cabin', 'crosstown'].includes(event.attributes.to_site) &&
      event.event_type === 'presence.person_relocated') throw new Error('invalid_relocation_to');
  if (typeof event.attributes.evidence_at !== 'string' ||
      !Number.isFinite(Date.parse(event.attributes.evidence_at)) ||
      typeof event.attributes.state_hash !== 'string' ||
      !/^[0-9a-f]{64}$/.test(event.attributes.state_hash)) {
    throw new Error('invalid_event_evidence');
  }
  return event;
}

function validateBatch(batch, legacy = false) {
  const fields = [
    'schema_version', 'source', 'batch_id', 'observation_id', 'prior_state_hash',
    'target_state_hash', 'target_state', 'events', 'events_projection',
    'history_relative_path', 'history_projection', 'producer_state'
  ];
  if (!batch || typeof batch !== 'object' || Array.isArray(batch) || !exactKeys(batch, fields)) {
    throw new Error('invalid_batch');
  }
  if (batch.schema_version !== 1 || batch.source !== 'presence') throw new Error('invalid_batch_schema');
  for (const key of ['batch_id', 'observation_id', 'prior_state_hash', 'target_state_hash']) {
    if (typeof batch[key] !== 'string' || !/^[0-9a-f]{64}$/.test(batch[key])) {
      throw new Error('invalid_batch_identity');
    }
  }
  if (!batch.target_state || typeof batch.target_state !== 'object' || Array.isArray(batch.target_state)) {
    throw new Error('invalid_batch_target');
  }
  if (stateHash(batch.target_state) !== batch.target_state_hash) throw new Error('batch_hash_mismatch');
  if (!Array.isArray(batch.events) || batch.events.length > 32) throw new Error('invalid_batch_events');
  for (const event of batch.events) validateNormalizedEvent(event, legacy);
  // Older evaluators could commit a first assignment as a relocation.
  // Preserve every real event and its original ID during recovery.
  if (legacy) batch.events = batch.events.filter(event =>
    event.event_type !== 'presence.person_relocated' || event.attributes.from_site !== 'unknown');
  if (batch.events_projection !== null && typeof batch.events_projection !== 'string') {
    throw new Error('invalid_events_projection');
  }
  if (typeof batch.history_relative_path !== 'string' ||
      !/^history\/[0-9]{4}-[0-9]{2}-[0-9]{2}\.jsonl$/.test(batch.history_relative_path)) {
    throw new Error('invalid_history_path');
  }
  if (typeof batch.history_projection !== 'string') throw new Error('invalid_history_projection');
  validateProducerState(batch.producer_state);
  return batch;
}

function readBatch(target) {
  validateProtectedFile(target);
  return validateBatch(JSON.parse(fs.readFileSync(target, 'utf8')), true);
}

function crashAfter(point) {
  if (process.env.PRESENCE_TEST_CRASH_AFTER === point) process.exit(86);
}

function finishCompatibilityProjections(batch) {
  atomicWriteJson(prevFile, batch.target_state);
  if (batch.events_projection !== null) atomicWrite(eventsFile, batch.events_projection);
  atomicWrite(path.join(stateDir, batch.history_relative_path), batch.history_projection);
  atomicWriteJson(producerStateFile, batch.producer_state);
}

function recoverOutbox() {
  ensureOutbox();
  const entries = fs.readdirSync(outboxDir).sort();
  const pending = entries.filter(name => /^[0-9a-f]{64}\.pending\.json$/.test(name));
  if (pending.length > 1) throw new Error('multiple_pending_batches');
  if (pending.length === 1) {
    const pendingPath = path.join(outboxDir, pending[0]);
    const batch = readBatch(pendingPath);
    const canonical = currentCanonical();
    if (canonical.hash === batch.target_state_hash) {
      finishCompatibilityProjections(batch);
      const readyPath = path.join(outboxDir, batch.batch_id + '.ready.json');
      if (fs.existsSync(readyPath)) throw new Error('ready_batch_collision');
      fs.renameSync(pendingPath, readyPath);
      fsyncDirectory(outboxDir);
    } else if (canonical.hash === batch.prior_state_hash) {
      fs.unlinkSync(pendingPath);
      fsyncDirectory(outboxDir);
    } else {
      throw new Error('pending_state_mismatch');
    }
  }
  for (const name of fs.readdirSync(outboxDir).sort()) {
    if (/^[0-9a-f]{64}\.ready\.json$/.test(name)) readBatch(path.join(outboxDir, name));
  }
  process.stdout.write('{"ok":true}\n');
}

function readyEvents(target) {
  if (path.dirname(target) !== outboxDir || !/^[0-9a-f]{64}\.ready\.json$/.test(path.basename(target))) {
    throw new Error('invalid_ready_path');
  }
  const batch = readBatch(target);
  for (const event of batch.events) process.stdout.write(JSON.stringify(event) + '\n');
}

function acknowledgeReady(target) {
  if (path.dirname(target) !== outboxDir || !/^[0-9a-f]{64}\.ready\.json$/.test(path.basename(target))) {
    throw new Error('invalid_ready_path');
  }
  readBatch(target);
  fs.unlinkSync(target);
  fsyncDirectory(outboxDir);
  process.stdout.write('{"ok":true}\n');
}

function listReady() {
  ensureOutbox();
  const ready = fs.readdirSync(outboxDir)
    .filter(name => /^[0-9a-f]{64}\.ready\.json$/.test(name))
    .map(name => ({ name, batch: readBatch(path.join(outboxDir, name)) }))
    .sort((left, right) => {
      const sequenceDifference = left.batch.producer_state.sequence - right.batch.producer_state.sequence;
      return sequenceDifference || left.name.localeCompare(right.name);
    });
  for (let index = 1; index < ready.length; index += 1) {
    if (ready[index - 1].batch.producer_state.sequence === ready[index].batch.producer_state.sequence) {
      throw new Error('duplicate_ready_sequence');
    }
  }
  for (const item of ready) process.stdout.write(path.join(outboxDir, item.name) + '\n');
}

function readLegacyJson(target, fallback) {
  try {
    return JSON.parse(fs.readFileSync(target, 'utf8'));
  } catch {
    return fallback;
  }
}

function readEvaluationInput(filename) {
  const target = path.join(stateDir, filename);
  try {
    const value = JSON.parse(fs.readFileSync(target, 'utf8'));
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new Error('invalid_evaluation_input');
    }
    return value;
  } catch (error) {
    if (error.code === 'ENOENT') return {};
    throw error;
  }
}

function snapshotEvaluationInputs() {
  const inputs = {
    cabin: readEvaluationInput('cabin-scan.json'),
    crosstown: readEvaluationInput('crosstown-scan.json'),
    potato: readLegacyJson(path.join(stateDir, 'potato-scan.json'), null)
  };
  const marker = process.env.SCAN_READ_MARKER;
  const release = process.env.SCAN_READ_RELEASE_FILE;
  if (marker && release) {
    fs.writeFileSync(marker, '', { mode: 0o600 });
    const sleeper = new Int32Array(new SharedArrayBuffer(4));
    let released = false;
    for (let attempt = 0; attempt < 1000; attempt += 1) {
      if (fs.existsSync(release)) {
        released = true;
        break;
      }
      Atomics.wait(sleeper, 0, 0, 10);
    }
    if (!released) throw new Error('test_scan_release_timeout');
  }
  return inputs;
}

function historyProjection(relativePath, record) {
  const target = path.join(stateDir, relativePath);
  let existing = '';
  try { existing = fs.readFileSync(target, 'utf8'); } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  if (existing && !existing.endsWith('\n')) existing += '\n';
  return existing + JSON.stringify(record) + '\n';
}

function safeAlias(value) {
  const alias = String(value).trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  if (!/^[a-z][a-z0-9_]{0,63}$/.test(alias)) throw new Error('invalid_person_alias');
  return alias;
}

function publishEvaluation(inputs) {
  const now = process.env.PRESENCE_TEST_NOW || new Date().toISOString();
  const {cabin, crosstown} = inputs;
  const result = evaluatePresence({
    ...inputs, prev: readLegacyJson(prevFile, {}), now, cabinTracked, crosstownTracked
  });
  const {people, transitions} = result;
  const cabinOccupancy = result.cabin.occupancy;
  const crosstownOccupancy = result.crosstown.occupancy;
  function evidenceTimestamp(site) {
    return result[site].fresh ? new Date(result[site].observedAt).toISOString() : now;
  }

  let eventsProjection = null;
  if (transitions.length > 0) {
    let legacyEvents = readLegacyJson(eventsFile, []);
    if (!Array.isArray(legacyEvents)) legacyEvents = [];
    eventsProjection = JSON.stringify([...legacyEvents, ...transitions].slice(-100), null, 2) + '\n';
  }
  const historyRelativePath = 'history/' + now.slice(0, 10) + '.jsonl';
  const historyRecord = {
    timestamp: now,
    cabin: { occupancy: cabinOccupancy, people: allTracked.filter(person => people[person]?.cabin) },
    crosstown: { occupancy: crosstownOccupancy, people: allTracked.filter(person => people[person]?.crosstown) }
  };

  if (!outboxEnabled) {
    atomicWriteJson(prevFile, result);
    if (eventsProjection !== null) atomicWrite(eventsFile, eventsProjection);
    atomicWriteJson(stateFile, result);
    atomicWrite(path.join(stateDir, historyRelativePath), historyProjection(historyRelativePath, historyRecord));
    process.stdout.write(JSON.stringify(result, null, 2) + '\n');
    return;
  }

  ensureOutbox();
  const canonical = currentCanonical();
  const transitionIdentity = transitions.map(transition => {
    if (transition.event === 'relocated') {
      return { event: 'relocated', person: safeAlias(transition.person), from: transition.from, to: transition.to };
    }
    return { event: 'occupancy_changed', location: transition.location, from: transition.from, to: transition.to };
  });
  const observationMaterial = {
    schema_version: 1,
    evidence: {
      cabin: typeof cabin.timestamp === 'string' ? cabin.timestamp : null,
      crosstown: typeof crosstown.timestamp === 'string' ? crosstown.timestamp : null
    },
    state: {
      cabin: cabinOccupancy,
      crosstown: crosstownOccupancy,
      people: Object.fromEntries(allTracked.map(person => [safeAlias(person), people[person].location]))
    },
    transitions: transitionIdentity
  };
  const observationId = sha256(stableStringify(observationMaterial));
  const targetStateHash = stateHash(result);
  const batchId = sha256('presence-batch-v1\0' + observationId + '\0' + targetStateHash);
  const rawProducerState = readOptionalJson(producerStateFile, true);
  const priorProducerState = rawProducerState === null ? null : validateProducerState(rawProducerState);
  const baseline = priorProducerState === null;
  const busEvents = baseline ? [] : transitions.map((transition, index) => {
    const sourceEventId = 'presence_' + sha256(
      'presence-event-v1\0' + observationId + '\0' + index + '\0' + stableStringify(transitionIdentity[index])
    );
    if (transition.event === 'relocated') {
      const personAlias = safeAlias(transition.person);
      return {
        schema_version: 1,
        source_event_id: sourceEventId,
        event_type: 'presence.person_relocated',
        site: transition.to,
        entity_kind: 'person',
        entity_alias: personAlias,
        occurred_at: transition.timestamp,
        observed_at: now,
        time_precision: 'evaluation',
        attributes: {
          person_alias: personAlias,
          from_site: transition.from,
          to_site: transition.to,
          confidence: 'positive_detection',
          evidence_at: evidenceTimestamp(transition.to),
          state_hash: targetStateHash
        }
      };
    }
    return {
      schema_version: 1,
      source_event_id: sourceEventId,
      event_type: 'presence.occupancy_changed',
      site: transition.location,
      entity_kind: 'site',
      entity_alias: transition.location,
      occurred_at: transition.timestamp,
      observed_at: now,
      time_precision: 'evaluation',
      attributes: {
        previous: transition.from,
        current: transition.to,
        confidence: 'canonical',
        evidence_at: evidenceTimestamp(transition.location),
        state_hash: targetStateHash
      }
    };
  });

  historyRecord.observationId = observationId;
  const batch = {
    schema_version: 1,
    source: 'presence',
    batch_id: batchId,
    observation_id: observationId,
    prior_state_hash: canonical.hash,
    target_state_hash: targetStateHash,
    target_state: result,
    events: busEvents,
    events_projection: eventsProjection,
    history_relative_path: historyRelativePath,
    history_projection: historyProjection(historyRelativePath, historyRecord),
    producer_state: {
      schema_version: 1,
      sequence: priorProducerState === null ? 1 : priorProducerState.sequence + 1,
      observation_id: observationId,
      state_hash: targetStateHash,
      evaluated_at: now
    }
  };
  const pendingPath = path.join(outboxDir, batchId + '.pending.json');
  const readyPath = path.join(outboxDir, batchId + '.ready.json');
  if (fs.existsSync(pendingPath) || fs.existsSync(readyPath)) throw new Error('batch_collision');
  validateBatch(batch);
  atomicWriteJson(pendingPath, batch);
  crashAfter('after_pending');
  atomicWriteJson(stateFile, result);
  crashAfter('after_state_commit');
  finishCompatibilityProjections(batch);
  crashAfter('after_projections');
  fs.renameSync(pendingPath, readyPath);
  fsyncDirectory(outboxDir);
  crashAfter('after_ready');
  process.stdout.write(JSON.stringify(result, null, 2) + '\n');
}

if (mode === 'recover') {
  recoverOutbox();
} else if (mode === 'ready-events') {
  readyEvents(args[0]);
} else if (mode === 'ack-ready') {
  acknowledgeReady(args[0]);
} else if (mode === 'list-ready') {
  listReady();
} else if (mode === 'evaluate') {
  publishEvaluation(snapshotEvaluationInputs());
} else {
  throw new Error('unknown_worker_mode');
}
