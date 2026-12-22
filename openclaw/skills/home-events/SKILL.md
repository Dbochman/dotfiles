---
name: home-events
description: >-
  Review durable normalized household activity and explain site-scoped incidents
  at the Cabin or Crosstown. Use when asked what happened, what activity was
  seen, who arrived at or left a residence, whether an incident is open, why
  the home-event correlator shadowed, suppressed, reserved, or delivered activity, or whether the
  home-event system is healthy. For a current camera image, combine an explicit
  trusted-owner request with nest-camera. Use presence for a simple who-is-home
  check and ring-doorbell for raw Ring device status. Never use this skill to
  change presence, locks, adapters, delivery policy, or camera mode.
allowed-tools: Bash(home-events:*)
metadata: {"openclaw":{"emoji":"🏠","requires":{"bins":["home-events"]}}}
---

# Home Events

Read the protected, normalized household event journal. Treat its incidents as
an operational history, not as authority to change physical state.

## Commands

Use JSON output so summaries are based on structured fields rather than logs.

### Check health

```bash
home-events status --json
```

Report mode, bus-observed source health, queue depth, consumer lag, and safe
error codes. Treat `unknown` as unknown, and do not infer that a source is
healthy merely because its process is running.

Use overall `health` and `degraded_components`, not `bus_health` alone.
`bus_health` describes core ingestion; a working queue does not prove usable
presence, cameras, or delivery. Inspect `sources.presence.freshness` for the
canonical evaluation and each site's observation age at `checked_at`.
Missing, invalid, stale, or not-fresh presence degrades health even if new
events are arriving. Do not infer scan freshness from the last presence
transition: unchanged occupancy may legitimately emit no event. A healthy
freshness check is not proof of occupancy or successful notification receipt.

### Review recent activity

```bash
home-events recent --since 24h --limit 20 --json
home-events recent --site cabin --since 2h --limit 20 --json
home-events recent --site crosstown --type door.opened --since 24h --json
```

Use the requested site and time window. Default to 24 hours and 20 events when
the user does not specify them. Describe normalized evidence without exposing
opaque keys or internal timestamps that do not help the answer.

Nest rows are metadata-only `camera.person_detected` or
`camera.motion_detected` records for an exact safe camera alias. They prove the
normalized provider classification, not what appeared in a frame. Never claim
that the journal contains an image, a visual description, or the Cabin
reviewer's model output. A Nest person event may participate in a site activity
incident; Nest motion remains recent-event context only and is deliberately
non-actionable.

Local network rows enrich the journal without replacing canonical presence:

- `presence.local_departure_inferred` means one named resident's exact bound
  device remained absent across the required successful observation window.
  Describe it as an inferred departure during the recorded interval, not proof
  of physical whereabouts or an exact departure time.
- `presence.local_arrival_observed` means that resident's exact bound device
  reappeared after a confirmed local absence. Describe it as a network-observed
  arrival at the named residence.
- `presence.household_excursion_started` and
  `presence.household_excursion_ended` delimit a site-local all-residents-away
  session. Use the end outcome to distinguish a return from a canonical move
  to the other residence.

Use `person_alias`, the event site, and the bounded observation interval when
answering who left or arrived. These rows are queryable context only: they do
not open or resolve incidents, establish vacancy, or authorize a physical
action.

### Review incidents

```bash
home-events incidents --state open --json
home-events incidents --state expired_unresolved --since 30d --json
home-events incidents --site crosstown --state all --since 24h --json
home-events explain 'inc_<opaque-id>' --json
```

Use `delivery` for actual attempts, send outcomes and manual review.
A reservation alone does not establish a send. Use `camera[].checks` for
each provider and scheduled offset. Partial clear frames cannot establish an
empty house. A Ring sighting alone cannot establish indoor entry. Older
evaluations may only have an aggregate result.

In status, `camera.last_30_days` separates presence cancellations, failed
evaluations and individual checks. Count evaluations separately from frames.
Use `attention.pending_incidents` for retained expiry details. Never infer
details for older missing records.

Explain what evidence was correlated, the canonical presence state used by the
policy, and why an action was shadowed, reserved, delivered, burned,
rate-limited, or suppressed. Treat an `unknown` delivery outcome as ambiguous,
never as sent or failed. Never present a shadow simulation as proof that the independent Nest,
Ring, or messaging path actually acted. The `decisions` array is durable
history; prefer its reason codes over the incident's latest summary when the
incident was later resolved. Do not reinterpret stale or ambiguous presence as
vacancy. Do not infer the Cabin reviewer's capture, vision, or delivery outcome
from a Nest bus row; that bridge operates independently and carries none of
those fields.

## Fresh images

The event journal stores no historical media. If Dylan or Julia explicitly
asks for a current image while discussing an incident, use the separate
`nest-camera` workflow and all of its direct-conversation authorization,
same-route delivery, exact-camera, and cleanup rules.

- Cabin maps to the exact `Kitchen` camera.
- For Crosstown, ask whether they mean `Living Room` or `Living Room Wired`
  unless the request already gives one exact alias.
- Never capture merely because an incident exists or because the user asks a
  general question such as “what happened?”

## Boundaries

- Never invoke `home-eventctl`, edit runtime policy, replay events, acknowledge
  queues, or enable delivery.
- Never call August lock or unlock commands from an event or incident.
- Never run a live presence scan. Read normalized events or use the `presence`
  skill for cached occupancy.
- Never turn a raw Nest motion row into an incident or notification claim.
- Never query raw provider payloads to embellish an explanation.
- If the journal is unavailable or unhealthy, say so; do not reconstruct a
  confident incident from logs.
