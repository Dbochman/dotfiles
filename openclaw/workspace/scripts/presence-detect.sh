#!/bin/bash
# presence-detect.sh — Multi-location presence detection for OpenClaw
#
# Detects who is home at each location by querying local network devices.
#
# Usage:
#   presence-detect.sh cabin       # Scan cabin WiFi + Potato GPS (run on Mac Mini)
#   presence-detect.sh crosstown   # Scan Crosstown LAN (run on MacBook Pro)
#   presence-detect.sh potato      # Scan Potato GPS only (run on Mac Mini)
#   presence-detect.sh evaluate    # Correlate all signals (run on Mac Mini)
#   presence-detect.sh observe cabin|crosstown  # Read-only network observation
#
# Cabin (Philly):   Starlink gRPC API via grpcurl (Mac Mini, local)
# Crosstown (Boston): ARP scan (MacBook Pro, local)
#
# Vacancy rules:
#   A location is only "confirmed_vacant" when ALL tracked people are
#   absent there AND confirmed present at the other location.
#   Otherwise it's "possibly_vacant" (phones may be sleeping).
#
# Crosstown pushes a named state file to the Mac Mini via `tailscale file cp`
# after each scan. The macOS Tailscale app deposits it in Downloads, where the
# Mini's WatchPaths receiver promotes it before `evaluate` reads both scans.

set -euo pipefail
umask 077

# dotfiles-pull reads this exact marker before treating this source as a strict
# binding-aware scanner. Keep it coupled to the validate-config command and its
# fail-closed protected-file validation below.
PRESENCE_SCANNER_DEPLOYMENT_CONTRACT="strict-site-bindings-v1"
# Independent of the deployment protocol above: this marker states that the
# scanner can parse and observe Cabin controller+mesh source schema v2.
PRESENCE_SCANNER_CONFIG_CONTRACT="cabin-sources-v2"

# The Mini installs this immutable pair only after scanner approval.
PRESENCE_RUNTIME_DIR="presence-v1"
PRESENCE_EVALUATOR_SHA256="7d5ca5e45df5950a3dd052ec1ffb8c7f5c761d38d9851f0e041c90c97160d27b"
PRESENCE_PUBLISHER_SHA256="21f1622d5fb0809710f96037ae46f3b29c9cc6781194d12ab362ccfeb8673959"

REQUESTED_MODE="${1:-}"
READ_ONLY_OBSERVATION=0
case "$REQUESTED_MODE" in
  observe|validate-config) READ_ONLY_OBSERVATION=1 ;;
esac

LOG_FILE="$HOME/.openclaw/logs/presence-detect.log"
if [ -x "/opt/homebrew/opt/node@22/bin/node" ]; then
  NODE="/opt/homebrew/opt/node@22/bin/node"
elif [ -x "/opt/homebrew/bin/node" ]; then
  NODE="/opt/homebrew/bin/node"
else
  NODE="$(command -v node || echo /opt/homebrew/bin/node)"
fi
GRPCURL="${PRESENCE_GRPCURL_BIN:-/opt/homebrew/bin/grpcurl}"
PING="${PRESENCE_PING_BIN:-/sbin/ping}"
ARP="${PRESENCE_ARP_BIN:-/usr/sbin/arp}"
if [ -n "${PRESENCE_TAILSCALE_BIN:-}" ]; then
  TAILSCALE="$PRESENCE_TAILSCALE_BIN"
else
  TAILSCALE="/usr/local/bin/tailscale"
  [ -x "$TAILSCALE" ] || TAILSCALE="/Applications/Tailscale.app/Contents/MacOS/Tailscale"
fi
STATE_DIR="${HOME}/.openclaw/presence"
EVALUATE_LOCK_FILE="${STATE_DIR}/evaluate.lock"
EVALUATE_LOCK_TIMEOUT_SECONDS=10
HOME_EVENTS_PRESENCE_ENABLED="${HOME_EVENTS_PRESENCE_ENABLED:-0}"
HOME_EVENTCTL="${HOME_EVENTCTL:-$HOME/.openclaw/bin/home-eventctl}"
PRESENCE_EVENT_OUTBOX_DIR="${PRESENCE_EVENT_OUTBOX_DIR:-$STATE_DIR/home-events-outbox}"

rotate_log_if_needed() {
  local max_bytes=${PRESENCE_LOG_MAX_BYTES:-$((100 * 1024 * 1024))}
  local keep=3
  local size lock i previous

  [ -f "$LOG_FILE" ] || return 0
  size=$(stat -f%z "$LOG_FILE" 2>/dev/null || echo 0)
  [ "$size" -gt "$max_bytes" ] || return 0

  lock="${LOG_FILE}.rotate.lock"
  mkdir "$lock" 2>/dev/null || return 0

  size=$(stat -f%z "$LOG_FILE" 2>/dev/null || echo 0)
  if [ "$size" -gt "$max_bytes" ]; then
    i=$keep
    while [ "$i" -gt 1 ]; do
      previous=$((i - 1))
      [ -f "$LOG_FILE.$previous" ] && mv -f "$LOG_FILE.$previous" "$LOG_FILE.$i"
      i=$previous
    done
    mv -f "$LOG_FILE" "$LOG_FILE.1"
    : > "$LOG_FILE"
  fi

  rmdir "$lock" 2>/dev/null || true
}

if [ "$READ_ONLY_OBSERVATION" -eq 0 ]; then
  mkdir -p "$STATE_DIR" "$(dirname "$LOG_FILE")"
  /bin/chmod 700 "$STATE_DIR"
  rotate_log_if_needed
fi

log() {
  if [ "$READ_ONLY_OBSERVATION" -eq 1 ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" >&2
  else
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" >> "$LOG_FILE"
  fi
}

write_private_state_file() {
  local target="$1"

  "$NODE" -e '
"use strict";
const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const target = process.argv[1];
const directory = path.dirname(target);
const owner = typeof process.getuid === "function" ? process.getuid() : null;
const directoryMetadata = fs.lstatSync(directory);
if (!directoryMetadata.isDirectory() || directoryMetadata.isSymbolicLink() ||
    (owner !== null && directoryMetadata.uid !== owner) ||
    (directoryMetadata.mode & 0o077) !== 0) process.exit(2);
try {
  const existing = fs.lstatSync(target);
  if (!existing.isFile() || existing.isSymbolicLink() ||
      (owner !== null && existing.uid !== owner)) process.exit(2);
} catch (error) {
  if (!error || error.code !== "ENOENT") process.exit(2);
}
const temporary = target + ".tmp." + process.pid + "." + crypto.randomBytes(8).toString("hex");
let descriptor;
try {
  descriptor = fs.openSync(
    temporary,
    fs.constants.O_WRONLY | fs.constants.O_CREAT | fs.constants.O_EXCL | fs.constants.O_NOFOLLOW,
    0o600
  );
  const input = fs.readFileSync(0);
  fs.writeFileSync(descriptor, input);
  fs.fchmodSync(descriptor, 0o600);
  fs.fsyncSync(descriptor);
  fs.closeSync(descriptor);
  descriptor = undefined;
  fs.renameSync(temporary, target);
  const directoryDescriptor = fs.openSync(directory, fs.constants.O_RDONLY);
  try { fs.fsyncSync(directoryDescriptor); } finally { fs.closeSync(directoryDescriptor); }
} catch (error) {
  if (descriptor !== undefined) {
    try { fs.closeSync(descriptor); } catch {}
  }
  try { fs.unlinkSync(temporary); } catch {}
  process.exit(2);
}
' "$target"
}

# ── Known devices ────────────────────────────────────────────────────────────

CABIN_TRACKED='["Dylan","Julia"]'
CROSSTOWN_TRACKED='["Dylan","Julia"]'

# Device identities are site-local private configuration. Each host stores only
# the bindings required for its own network; the raw values never enter logs or
# persisted scan output. Missing or malformed bindings fail the scan closed.
PRESENCE_DEVICE_CONFIG="${PRESENCE_DEVICE_CONFIG:-$HOME/.openclaw/presence-devices.json}"
SITE_DEVICES=""

load_site_devices() {
  local expected_site="$1" parsed

  if ! parsed=$("$NODE" - "$PRESENCE_DEVICE_CONFIG" "$expected_site" <<'NODE'
"use strict";
const fs = require("fs");
const path = require("path");

const [configPath, expectedSite] = process.argv.slice(2);
const expectedPeople = ["Dylan", "Julia"];

function fail() {
  process.exit(2);
}

function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function hasExactKeys(value, expected) {
  if (!isObject(value)) return false;
  const actual = Object.keys(value).sort();
  const wanted = [...expected].sort();
  return actual.length === wanted.length && actual.every((key, index) => key === wanted[index]);
}

if (!configPath || !["cabin", "crosstown"].includes(expectedSite)) fail();

let descriptor;
try {
  const directory = path.dirname(configPath);
  const directoryMetadata = fs.lstatSync(directory);
  const owner = typeof process.getuid === "function" ? process.getuid() : null;
  if (!directoryMetadata.isDirectory() || directoryMetadata.isSymbolicLink() ||
      (owner !== null && directoryMetadata.uid !== owner) ||
      (directoryMetadata.mode & 0o077) !== 0) fail();

  descriptor = fs.openSync(
    configPath,
    fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW
  );
  const metadata = fs.fstatSync(descriptor);
  if (!metadata.isFile() || metadata.nlink !== 1 || metadata.size < 2 || metadata.size > 16384 ||
      (owner !== null && metadata.uid !== owner) ||
      (metadata.mode & 0o7777) !== 0o600) fail();

  const raw = fs.readFileSync(descriptor, "utf8");
  const config = JSON.parse(raw);

  function parseBindings(people, expectedKind, valuePattern) {
    if (!hasExactKeys(people, expectedPeople)) fail();
    const devices = [];
    const identities = new Set();
    for (const person of expectedPeople) {
      const binding = people[person];
      if (!hasExactKeys(binding, ["kind", "value"]) ||
          binding.kind !== expectedKind ||
          typeof binding.value !== "string" ||
          !valuePattern.test(binding.value)) fail();
      const value = binding.value.toLowerCase();
      if (identities.has(value)) fail();
      identities.add(value);
      devices.push({ person, kind: binding.kind, value });
    }
    return devices;
  }

  if (expectedSite === "crosstown") {
    if (!hasExactKeys(config, ["schema_version", "site", "people"]) ||
        ![1, 2].includes(config.schema_version) || config.site !== expectedSite) fail();
    const macPattern = /^([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$/;
    if (config.schema_version === 1) {
      process.stdout.write(JSON.stringify(parseBindings(config.people, "mac", macPattern)));
    } else {
      if (!hasExactKeys(config.people, expectedPeople)) fail();
      const devices = [];
      const identities = new Set();
      for (const person of expectedPeople) {
        const binding = config.people[person];
        if (!hasExactKeys(binding, ["kind", "values"]) || binding.kind !== "mac" ||
            !Array.isArray(binding.values) || binding.values.length < 1 || binding.values.length > 8) fail();
        for (const candidate of binding.values) {
          if (typeof candidate !== "string" || !macPattern.test(candidate)) fail();
          const value = candidate.toLowerCase();
          if (identities.has(value) || value === "00:00:00:00:00:00" ||
              (Number.parseInt(value.slice(0, 2), 16) & 1) !== 0) fail();
          identities.add(value);
          devices.push({person, kind: "mac", value});
        }
      }
      process.stdout.write(JSON.stringify(devices));
    }
  } else if (config.schema_version === 1) {
    // Migration compatibility for the original controller-only Cabin binding
    // file. Schema v2 is required as soon as any mesh source is monitored.
    if (!hasExactKeys(config, ["schema_version", "site", "people"]) ||
        config.site !== expectedSite) fail();
    process.stdout.write(JSON.stringify({
      schema_version: 1,
      sources: [{
        kind: "starlink_controller",
        bindings: parseBindings(
          config.people,
          "starlink_captive_client_id",
          /^[0-9a-fA-F]{64}$/
        )
      }]
    }));
  } else {
    if (!hasExactKeys(config, ["schema_version", "site", "sources"]) ||
        config.schema_version !== 2 || config.site !== expectedSite ||
        !Array.isArray(config.sources) ||
        config.sources.length < 2 || config.sources.length > 16) fail();

    const sources = [];
    const targetIds = new Set();
    let controllerCount = 0;
    for (const source of config.sources) {
      if (!isObject(source) || typeof source.kind !== "string") fail();
      if (source.kind === "starlink_controller") {
        if (!hasExactKeys(source, ["kind", "bindings"])) fail();
        controllerCount += 1;
        sources.push({
          kind: source.kind,
          bindings: parseBindings(
            source.bindings,
            "starlink_captive_client_id",
            /^[0-9a-fA-F]{64}$/
          )
        });
      } else if (source.kind === "starlink_mesh") {
        if (!hasExactKeys(source, ["kind", "target_id", "bindings"]) ||
            typeof source.target_id !== "string" ||
            !/^[A-Za-z0-9_.:-]{1,128}$/.test(source.target_id)) fail();
        const targetKey = source.target_id.toLowerCase();
        if (targetIds.has(targetKey)) fail();
        targetIds.add(targetKey);
        sources.push({
          kind: source.kind,
          target_id: source.target_id,
          bindings: parseBindings(
            source.bindings,
            "starlink_captive_client_id",
            /^[0-9a-fA-F]{64}$/
          )
        });
      } else {
        fail();
      }
    }
    if (controllerCount !== 1 || targetIds.size < 1) fail();
    const identityPeople = new Map();
    for (const source of sources) {
      for (const binding of source.bindings) {
        const previousPerson = identityPeople.get(binding.value);
        if (previousPerson !== undefined && previousPerson !== binding.person) fail();
        identityPeople.set(binding.value, binding.person);
      }
    }
    process.stdout.write(JSON.stringify({ schema_version: 2, sources }));
  }
} catch {
  fail();
} finally {
  if (descriptor !== undefined) {
    try { fs.closeSync(descriptor); } catch {}
  }
}
NODE
  ); then
    log "ERROR: Protected presence device config is unavailable or invalid for $expected_site"
    return 1
  fi
  SITE_DEVICES="$parsed"
}

# ── Cabin: Starlink gRPC API ────────────────────────────────────────────────

scan_cabin() {
  local source_count source_index request grpc_response encoded_response
  local response_records="" parsed
  if ! load_site_devices cabin; then
    echo '{"error":"cabin_device_config_unavailable","location":"cabin"}'
    return 1
  fi

  if ! source_count=$(printf '%s' "$SITE_DEVICES" | "$NODE" -e '
const config = JSON.parse(require("fs").readFileSync(0, "utf8"));
if (!config || !Array.isArray(config.sources) || config.sources.length < 1) process.exit(2);
process.stdout.write(String(config.sources.length));
' 2>/dev/null); then
    log "ERROR: Protected Cabin source config failed strict parsing"
    echo '{"error":"parse_failed","location":"cabin"}'
    return 1
  fi

  source_index=0
  while [ "$source_index" -lt "$source_count" ]; do
    if ! request=$(printf '%s' "$SITE_DEVICES" | "$NODE" -e '
const config = JSON.parse(require("fs").readFileSync(0, "utf8"));
const source = config.sources[Number(process.argv[1])];
if (!source || !["starlink_controller", "starlink_mesh"].includes(source.kind)) process.exit(2);
const request = { wifiGetClients: {} };
if (source.kind === "starlink_mesh") request.targetId = source.target_id;
process.stdout.write(JSON.stringify(request));
' "$source_index" 2>/dev/null); then
      log "ERROR: Protected Cabin source request failed strict construction"
      echo '{"error":"parse_failed","location":"cabin"}'
      return 1
    fi

    if ! grpc_response=$(printf '%s' "$request" | \
        "$GRPCURL" -plaintext -d @ \
        192.168.1.1:9000 SpaceX.API.Device.Device/Handle 2>/dev/null); then
      log "ERROR: Starlink source gRPC API unreachable"
      echo '{"error":"starlink_unreachable","location":"cabin"}'
      return 1
    fi
    if [ "$grpc_response" = "{}" ] || [ -z "$grpc_response" ]; then
      log "ERROR: Starlink source gRPC API returned no response"
      echo '{"error":"starlink_unreachable","location":"cabin"}'
      return 1
    fi

    encoded_response=$(printf '%s' "$grpc_response" | /usr/bin/base64 | /usr/bin/tr -d '\n')
    response_records="${response_records}${source_index}:${encoded_response}"$'\n'
    source_index=$((source_index + 1))
  done

  if ! parsed=$({ printf '%s\0%s' "$SITE_DEVICES" "$response_records"; } | "$NODE" -e "
const input = require('fs').readFileSync(0);
const separator = input.indexOf(0);
if (separator < 0) process.exit(2);
const config = JSON.parse(input.subarray(0, separator).toString('utf8'));
const recordLines = input.subarray(separator + 1).toString('utf8').trim().split('\n').filter(Boolean);
if (!config || !Array.isArray(config.sources) ||
    recordLines.length !== config.sources.length) process.exit(2);

const responses = new Map();
for (const line of recordLines) {
  const delimiter = line.indexOf(':');
  if (delimiter < 1) process.exit(2);
  const sourceIndex = Number(line.slice(0, delimiter));
  if (!Number.isSafeInteger(sourceIndex) || sourceIndex < 0 ||
      sourceIndex >= config.sources.length || responses.has(sourceIndex)) process.exit(2);
  let response;
  try {
    response = JSON.parse(Buffer.from(line.slice(delimiter + 1), 'base64').toString('utf8'));
  } catch {
    process.exit(2);
  }
  responses.set(sourceIndex, response);
}

function validControllerLiveness(client) {
  return typeof client.dhcpLeaseFound === 'boolean' &&
    typeof client.dhcpLeaseActive === 'boolean' &&
    Number.isFinite(client.secondsUntilDhcpLeaseExpires) &&
    Number.isInteger(client.noDataIdleS) && client.noDataIdleS >= 0;
}

function validMeshLiveness(client) {
  return client.role === 'CLIENT' &&
    Number.isFinite(client.associatedTimeS) && client.associatedTimeS >= 0 &&
    Number.isFinite(client.signalStrength) &&
    client.rxStatsValid === true &&
    client.txStatsValid === true;
}

const results = {
  Dylan: { present: false, unknown: false },
  Julia: { present: false, unknown: false }
};
let totalClients = 0;

for (let sourceIndex = 0; sourceIndex < config.sources.length; sourceIndex += 1) {
  const source = config.sources[sourceIndex];
  const response = responses.get(sourceIndex);
  const clients = response?.wifiGetClients?.clients;
  if (!Array.isArray(clients) || !Array.isArray(source.bindings)) process.exit(2);
  totalClients += clients.length;

  for (const dev of source.bindings) {
    if (dev.kind !== 'starlink_captive_client_id' ||
        !Object.prototype.hasOwnProperty.call(results, dev.person)) process.exit(2);
    const matches = clients.filter(client => client &&
      typeof client === 'object' && !Array.isArray(client) &&
      typeof client.captiveClientId === 'string' &&
      /^[0-9a-fA-F]{64}$/.test(client.captiveClientId) &&
      client.captiveClientId.toLowerCase() === dev.value);
    if (matches.length > 1) process.exit(2);
    if (matches.length === 0) continue;

    const client = matches[0];
    let present;
    if (source.kind === 'starlink_controller') {
      if (!validControllerLiveness(client)) {
        results[dev.person].unknown = true;
        continue;
      }
      present = client.dhcpLeaseFound === true &&
        client.dhcpLeaseActive === true &&
        client.secondsUntilDhcpLeaseExpires > 0 &&
        client.noDataIdleS <= 300;
    } else if (source.kind === 'starlink_mesh') {
      if (!validMeshLiveness(client)) {
        results[dev.person].unknown = true;
        continue;
      }
      // Targeted mesh responses can keep the active field false for a
      // connected client.
      // The exact node-local row plus strict association evidence is the
      // authoritative signal; the active field is deliberately
      // diagnostic-only.
      present = true;
    } else {
      process.exit(2);
    }
    if (present) results[dev.person].present = true;
  }
}

for (const person of Object.keys(results)) {
  // Presence is a per-person union. A strict positive from one successful
  // source safely overrides an incomplete duplicate view from another source.
  // Without any positive, incomplete selected-row evidence remains unknown
  // and fails the whole observation rather than becoming absence.
  if (!results[person].present && results[person].unknown) process.exit(2);
  delete results[person].unknown;
}

console.log(JSON.stringify({
  location: 'cabin',
  timestamp: new Date().toISOString(),
  totalClients,
  presence: results
}, null, 2));
" 2>/dev/null); then
    log "ERROR: Starlink client response failed strict parsing"
    echo '{"error":"parse_failed","location":"cabin"}'
    return 1
  fi
  printf '%s\n' "$parsed"
}

# ── Crosstown: ARP scan ─────────────────────────────────────────────────────

scan_crosstown() {
  if ! load_site_devices crosstown; then
    echo '{"error":"crosstown_device_config_unavailable","location":"crosstown"}'
    return 1
  fi
  # Step 1: Probe the subnet. iPhones may ignore ICMP while still answering
  # link-layer resolution, so ping success is not used as the presence signal.
  local gateway_ip="192.168.165.1"
  local known_ips="192.168.165.124 192.168.165.248"
  local probe_ips="$gateway_ip $known_ips"
  local sweep_hosts
  if [ "${PRESENCE_CROSSTOWN_SWEEP_HOSTS+x}" = "x" ]; then
    # Test seam: an explicitly empty value disables only the broad sweep.
    sweep_hosts="$PRESENCE_CROSSTOWN_SWEEP_HOSTS"
  else
    sweep_hosts=$(/usr/bin/seq 1 254)
  fi
  for ip in $probe_ips; do
    "$PING" -c3 -W2 "$ip" >/dev/null 2>&1 &
  done
  for i in $sweep_hosts; do
    "$PING" -c1 -W1 "192.168.165.$i" >/dev/null 2>&1 &
  done
  wait

  # Step 2: Re-probe tracked IPs, then require fresh inbound link-layer
  # reachability from `arp -anl`; cached/static rows cannot prove presence.
  sleep 1
  for ip in $probe_ips; do
    "$PING" -c2 -W3 "$ip" >/dev/null 2>&1 &
  done
  wait

  local reachability_all
  if ! reachability_all=$("$ARP" -anl 2>/dev/null); then
    log "ERROR: Extended ARP reachability query failed"
    echo '{"error":"arp_reachability_failed","location":"crosstown"}'
    return 1
  fi
  if [ -z "$reachability_all" ]; then
    log "ERROR: Extended ARP reachability query returned no output"
    echo '{"error":"arp_scan_failed","location":"crosstown"}'
    return 1
  fi

  local parsed
  if ! parsed=$({ printf '%s\0%s' "$SITE_DEVICES" "$reachability_all"; } | "$NODE" -e "
const input = require('fs').readFileSync(0);
const firstSeparator = input.indexOf(0);
if (firstSeparator < 0) process.exit(2);
const devices = JSON.parse(input.subarray(0, firstSeparator).toString('utf8'));
const rawReachabilityLines = input.subarray(firstSeparator + 1).toString('utf8').split('\n').map(line => line.trim()).filter(Boolean);
const results = {};

function fail(message) {
  console.error(message);
  process.exit(2);
}

function normalizeMac(value) {
  const parts = String(value || '').toLowerCase().split(':');
  if (parts.length !== 6 || parts.some(part => !/^[0-9a-f]{1,2}$/.test(part))) return null;
  return parts.map(part => Number.parseInt(part, 16).toString(16).padStart(2, '0')).join(':');
}

function inboundExpiryIsLive(value) {
  // macOS arp -anl renders live durations as combinations such as 52s,
  // 2m21s, or 1h3m. Unknown/expired/static entries must not prove presence.
  if (value === 'expired' || value === '(none)') return false;
  if (!/^[1-9][0-9dhms]{1,8}$/.test(value || '')) fail('unexpected inbound reachability value');
  return true;
}

const header = rawReachabilityLines.shift() || '';
if (!/^Neighbor\s+Linklayer Address\s+Expire\(O\)\s+Expire\(I\)\s+Netif(?:\s+Refs\s+Prbs)?$/.test(header)) {
  fail('unexpected arp -anl header');
}

const liveRows = [];
const liveKeys = new Map();
for (const line of rawReachabilityLines) {
  const columns = line.trim().split(/\s+/);
  if (columns.length < 5) continue;
  const [ip, rawMac, , inboundExpiry, iface] = columns;
  if (!/^192\.168\.165\.[0-9]+$/.test(ip)) continue;
  if (rawMac === '(incomplete)') continue;
  const mac = normalizeMac(rawMac);
  if (!mac) fail('malformed in-subnet link-layer address');
  if (!inboundExpiryIsLive(inboundExpiry)) continue;
  const key = ip + '|' + iface;
  const previous = liveKeys.get(key);
  if (previous && previous !== mac) fail('conflicting live link-layer rows');
  if (!previous) {
    liveKeys.set(key, mac);
    liveRows.push({ ip, mac, iface });
  }
}

const gatewayRows = liveRows.filter(row => row.ip === '192.168.165.1');
if (gatewayRows.length !== 1) fail('gateway lacks unambiguous fresh inbound reachability');
const activeInterface = gatewayRows[0].iface;
const activeRows = liveRows.filter(row => row.iface === activeInterface);

for (const dev of devices) {
  if (dev.kind !== 'mac') fail('unexpected identity kind');
  const expectedMac = normalizeMac(dev.value);
  if (!expectedMac) fail('malformed configured link-layer address');
  results[dev.person] = {
    present: results[dev.person]?.present === true || activeRows.some(row => row.mac === expectedMac)
  };
}

console.log(JSON.stringify({
  location: 'crosstown',
  timestamp: new Date().toISOString(),
  totalDevices: activeRows.length,
  presence: results
}, null, 2));
" 2>/dev/null); then
    log "ERROR: ARP reachability parsing failed"
    echo '{"error":"parse_failed","location":"crosstown"}'
    return 1
  fi
  printf '%s\n' "$parsed"
}

# ── Potato: Fi collar GPS (runs on Mac Mini, queries cellular API) ──────────
# Fi-collar already classifies coords against CROSSTOWN_LAT/LON and CABIN_LAT/LON
# (radii 150m/300m); we just relay its `location`/`at_location` fields.

scan_potato() {
  local fi_response
  fi_response=$(
    set -a
    [ -f "$HOME/.openclaw/.secrets-cache" ] && . "$HOME/.openclaw/.secrets-cache"
    set +a
    /usr/bin/python3 -I -c '
import subprocess, sys
try:
    result = subprocess.run(["/opt/homebrew/bin/fi-collar", "location"],
                            stdout=subprocess.PIPE, timeout=30, check=True)
except (OSError, subprocess.SubprocessError):
    sys.exit(1)
sys.stdout.buffer.write(result.stdout)
' 2>/dev/null
  )

  if [ -z "$fi_response" ] || [ "$fi_response" = "{}" ]; then
    echo '{"error":"fi_unreachable","name":"Potato"}'
    return 1
  fi

  printf '%s' "$fi_response" | "$NODE" -e "
const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));
if (data.error) { console.log(JSON.stringify({error: data.error, name: 'Potato'})); process.exit(0); }
console.log(JSON.stringify({
  name: 'Potato',
  timestamp: new Date().toISOString(),
  location: data.location,
  at_location: data.at_location,
  distance_m: data.distance_m,
  activity: data.activity,
  lastReport: data.lastReport,
  latitude: data.latitude,
  longitude: data.longitude
}, null, 2));
" 2>/dev/null || echo '{"error":"parse_failed","name":"Potato"}'
}

# Validate the strict stdout contract used by side-effect-free callers. This is
# intentionally separate from scheduled scan modes so their behavior is
# unchanged.
validate_observation() {
  local result="$1" expected_location="$2"
  printf '%s' "$result" | "$NODE" -e '
let observation;
try {
  observation = JSON.parse(require("fs").readFileSync(0, "utf8"));
} catch {
  process.exit(2);
}
if (!observation || typeof observation !== "object" || Array.isArray(observation)) process.exit(2);
if (observation.error || observation.location !== process.argv[1]) process.exit(2);
const timestamp = Date.parse(observation.timestamp);
const ageMs = Date.now() - timestamp;
if (!Number.isFinite(timestamp) || ageMs < -60000 || ageMs > 300000) process.exit(2);
const presence = observation.presence;
if (!presence || typeof presence !== "object" || Array.isArray(presence)
    || Object.keys(presence).length === 0) process.exit(2);
for (const [person, info] of Object.entries(presence)) {
  if (!person || !info || typeof info !== "object" || Array.isArray(info)
      || typeof info.present !== "boolean") process.exit(2);
}
console.log(JSON.stringify(observation, null, 2));
' "$expected_location"
}

observe_network() {
  local location="$1" result validated scan_status
  case "$location" in
    cabin)
      if result=$(scan_cabin); then scan_status=0; else scan_status=$?; fi
      ;;
    crosstown)
      if result=$(scan_crosstown); then scan_status=0; else scan_status=$?; fi
      ;;
    *)
      echo '{"error":"unknown_observation_location"}'
      return 2
      ;;
  esac

  if [ "$scan_status" -ne 0 ]; then
    log "ERROR: Read-only $location observation failed (status $scan_status)"
    echo "{\"error\":\"observation_failed\",\"location\":\"$location\"}"
    return "$scan_status"
  fi
  if ! validated=$(validate_observation "$result" "$location" 2>/dev/null); then
    log "ERROR: Read-only $location observation returned malformed data"
    echo "{\"error\":\"invalid_observation\",\"location\":\"$location\"}"
    return 1
  fi
  printf '%s\n' "$validated"
}

# ── Evaluate: Correlate both locations (runs on Mac Mini) ────────────────────

presence_state_worker() {
  local mode="$1"
  shift

  PRESENCE_STATE_DIR="$STATE_DIR" \
  PRESENCE_OUTBOX_DIR="$PRESENCE_EVENT_OUTBOX_DIR" \
  PRESENCE_OUTBOX_ENABLED="$HOME_EVENTS_PRESENCE_ENABLED" \
    "$NODE" "$(dirname "$0")/$PRESENCE_RUNTIME_DIR/publisher.cjs" \
      "$mode" "$CABIN_TRACKED" "$CROSSTOWN_TRACKED" "$@"
}

publish_presence_ready() {
  local ready ready_list payloads event publish_failed
  local -a ready_files=()

  if ! ready_list=$(presence_state_worker list-ready 2>/dev/null); then
    log "ERROR: Presence event outbox ordering failed closed"
    return 1
  fi
  if [[ -n "$ready_list" ]]; then
    while IFS= read -r ready; do
      [[ -n "$ready" ]] && ready_files+=("$ready")
    done <<< "$ready_list"
  fi

  [[ "${#ready_files[@]}" -gt 0 ]] || return 0

  for ready in "${ready_files[@]}"; do
    if ! payloads=$(presence_state_worker ready-events "$ready" 2>/dev/null); then
      log "ERROR: Presence event outbox contains an invalid ready batch"
      return 1
    fi

    publish_failed=0
    if [[ -n "$payloads" ]]; then
      while IFS= read -r event; do
        if [[ ! -x "$HOME_EVENTCTL" ]] ||
            ! printf '%s\n' "$event" | "$HOME_EVENTCTL" enqueue --source presence >/dev/null 2>&1; then
          publish_failed=1
          break
        fi
      done <<< "$payloads"
    fi

    if [[ "$publish_failed" -eq 1 ]]; then
      log "WARN: Home-event bus unavailable; retaining presence batch for retry"
      break
    fi
    if ! presence_state_worker ack-ready "$ready" >/dev/null 2>&1; then
      log "ERROR: Failed to acknowledge a published presence batch"
      return 1
    fi
  done
}

prepare_presence_outbox() {
  if ! presence_state_worker recover >/dev/null 2>&1; then
    log "ERROR: Presence event outbox recovery failed closed"
    return 1
  fi
  publish_presence_ready
}

evaluate_locked() {
  local result

  if [[ "$HOME_EVENTS_PRESENCE_ENABLED" != "0" && "$HOME_EVENTS_PRESENCE_ENABLED" != "1" ]]; then
    log "ERROR: HOME_EVENTS_PRESENCE_ENABLED must be 0 or 1"
    echo '{"error":"invalid_home_events_presence_flag"}'
    return 1
  fi

  if [[ "$HOME_EVENTS_PRESENCE_ENABLED" = "1" ]] && ! prepare_presence_outbox; then
    echo '{"error":"presence_outbox_recovery_failed"}'
    return 1
  fi

  # The worker snapshots fixed protected-state paths only after pending work
  # has been reconciled under the evaluator lock. Raw network/GPS observations
  # never enter argv or the environment.
  if ! result=$(presence_state_worker evaluate 2>/dev/null); then
    log "ERROR: Presence evaluation or durable state commit failed"
    echo '{"error":"evaluate_failed"}'
    return 1
  fi
  printf '%s\n' "$result"

  # Bus availability is deliberately not part of canonical presence success.
  # Valid ready batches survive and retry during the next serialized evaluation.
  if [[ "$HOME_EVENTS_PRESENCE_ENABLED" = "1" ]] && ! publish_presence_ready; then
    log "ERROR: Presence event outbox acknowledgement failed closed"
    return 1
  fi
}

prepare_evaluate_lock_file() {
  local metadata

  if [[ -L "$EVALUATE_LOCK_FILE" ]]; then
    log "ERROR: Presence evaluation lock file is unsafe"
    return 1
  fi
  if [[ ! -e "$EVALUATE_LOCK_FILE" ]]; then
    if ! (umask 077; set -o noclobber; : > "$EVALUATE_LOCK_FILE") 2>/dev/null; then
      [[ -e "$EVALUATE_LOCK_FILE" && ! -L "$EVALUATE_LOCK_FILE" ]] || return 1
    fi
  fi
  [[ -f "$EVALUATE_LOCK_FILE" && ! -L "$EVALUATE_LOCK_FILE" ]] || return 1
  metadata=$(/usr/bin/stat -f '%u %Lp' "$EVALUATE_LOCK_FILE" 2>/dev/null) || return 1
  [[ "$metadata" = "$(/usr/bin/id -u) 600" ]] || {
    [[ "${metadata%% *}" = "$(/usr/bin/id -u)" ]] || return 1
    /bin/chmod 600 "$EVALUATE_LOCK_FILE" || return 1
  }
}

# Cabin scans and Taildrop receipts can request correlation concurrently. Keep
# network scanning outside this lock, but serialize every evaluation from its
# first scan read through all correlated state, event, and history writes.
evaluate() (
  local lock_status path_inode fd_inode

  if ! prepare_evaluate_lock_file; then
    log "ERROR: Presence evaluation lock file validation failed"
    echo '{"error":"evaluate_lock_unsafe"}'
    return 1
  fi
  exec 9<>"$EVALUATE_LOCK_FILE"
  path_inode=$(/usr/bin/stat -f '%i' "$EVALUATE_LOCK_FILE" 2>/dev/null) || return 1
  fd_inode=$(/usr/bin/stat -f '%i' /dev/fd/9 2>/dev/null) || return 1
  if [[ -L "$EVALUATE_LOCK_FILE" || "$path_inode" != "$fd_inode" ]]; then
    log "ERROR: Presence evaluation lock file changed during open"
    echo '{"error":"evaluate_lock_unsafe"}'
    return 1
  fi
  if /usr/bin/lockf -s -t "$EVALUATE_LOCK_TIMEOUT_SECONDS" 9; then
    evaluate_locked
    return
  else
    lock_status=$?
  fi

  if [ "$lock_status" -eq 75 ]; then
    log "ERROR: Presence evaluation lock timed out after ${EVALUATE_LOCK_TIMEOUT_SECONDS}s"
    echo '{"error":"evaluate_lock_timeout"}'
  else
    log "ERROR: Presence evaluation lock acquisition failed (status $lock_status)"
    echo '{"error":"evaluate_lock_failed"}'
  fi
  return "$lock_status"
)

# ── Main ─────────────────────────────────────────────────────────────────────

LOCATION="${1:-}"
if [ -z "$LOCATION" ]; then
  hostname=$(hostname -s 2>/dev/null || echo "unknown")
  case "$hostname" in
    *mac-mini*|*dylans-mac-mini*) LOCATION="cabin" ;;
    *macbook-pro*) LOCATION="crosstown" ;;
    *) LOCATION="unknown" ;;
  esac
fi

log "Running: $LOCATION"

case "$LOCATION" in
  validate-config)
    if [ "$#" -ne 2 ] || [[ ! "$2" =~ ^(cabin|crosstown)$ ]]; then
      echo '{"error":"usage","message":"presence-detect.sh validate-config <cabin|crosstown>"}'
      exit 2
    fi
    if ! load_site_devices "$2"; then
      echo "{\"error\":\"device_config_invalid\",\"site\":\"$2\"}"
      exit 1
    fi
    echo "{\"ok\":true,\"site\":\"$2\"}"
    ;;
  observe)
    if [ "$#" -ne 2 ]; then
      echo '{"error":"usage","message":"presence-detect.sh observe <cabin|crosstown>"}'
      exit 2
    fi
    observe_network "$2"
    ;;
  cabin)
    result=$(scan_cabin)
    printf '%s\n' "$result" | write_private_state_file "${STATE_DIR}/cabin-scan.json"
    log "Cabin scan completed"
    # Commit human presence first. Fi is informational and may be offline.
    evaluate >/dev/null
    if potato_result=$(scan_potato) && printf '%s\n' "$potato_result" | \
        write_private_state_file "${STATE_DIR}/potato-scan.json"; then
      log "Potato scan completed"
    else
      log "WARN: Collar update unavailable; human presence committed"
    fi
    ;;
  potato)
    result=$(scan_potato)
    printf '%s\n' "$result" | write_private_state_file "${STATE_DIR}/potato-scan.json"
    log "Potato scan completed"
    echo "$result"
    ;;
  crosstown)
    result=$(scan_crosstown)
    printf '%s\n' "$result" | write_private_state_file "${STATE_DIR}/crosstown-scan.json"
    log "Crosstown scan completed"
    # Push state to Mac Mini via Tailscale; capture stderr so failures don't go silent
    push_err=$(echo "$result" | $TAILSCALE file cp --name crosstown-scan.json - dylans-mac-mini: 2>&1 >/dev/null) && \
      log "Pushed crosstown state to Mac Mini via Tailscale" || \
      log "WARN: Failed to push crosstown state to Mac Mini"
    echo "$result"
    ;;
  evaluate)
    evaluate
    ;;
  *)
    log "ERROR: Unknown location '$LOCATION'"
    echo "{\"error\":\"unknown_location\",\"location\":\"$LOCATION\"}"
    exit 1
    ;;
esac
