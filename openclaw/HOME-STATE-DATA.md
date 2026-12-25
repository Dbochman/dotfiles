# Home State Data — Implementation Spec

## Overview

Centralized state tracking across Crosstown and Cabin locations. Data is collected from multiple IoT devices and services, stored as daily JSONL history files for trend analysis, and exposed via `current.json` as the last complete daily snapshot.

## Data Sources

### Daily Snapshot (once per day, 9 AM ET)

Collected by `home-state-snapshot.py` via LaunchAgent `ai.openclaw.home-state-snapshot`.
The job reads private same-day numeric summaries from the validated morning
producer. Dates are wake dates in America/New_York. An explicit `no_data`
result is valid. Missing, stale or incorrect-owner input degrades the run.
Deploy the morning producer first so it publishes `metrics`. Historical files
from before this change may use the preceding day for sleep.
`presence_start_epoch` is when that side got into bed (Eight Sleep `presenceStart`,
Unix seconds), stored as a number so the archive stays numeric-only.

The job serializes runs, writes new records and status files with mode 0600,
and logs only operational results. A partial run appends usable sections to
history, exits nonzero and preserves the last complete snapshot. Total failure
writes only status and exits nonzero. No tracked dashboard depends on this
archive, but it still owns daily weights and battery history.

| Source | Data | CLI | Update Frequency |
|--------|------|-----|-----------------|
| Litter-Robot 4 (Crosstown + Cabin) | Cat weights and last measurement time | `litter-robot --json pets` | Daily |
| Eight Sleep | Verified duration and optional numeric metrics by owner | `~/.openclaw/8sleep-snapshots/<owner>.json` | 06:50 ET |
| Ring Doorbell | Battery level per doorbell | `ring status` | On-demand |

### Event-Driven (Dog Walk Automation)

The [manual walk service](DOG-WALK-DETECTION.md) records explicit start
requests, walker checks, Wi-Fi return checks, dock results and timeouts.
There is no collar poll. Ring motion cannot trigger a walk or a return.

### Existing (not part of this system)

| Source | Data | Location |
|--------|------|----------|
| Nest/Cielo/Mysa | Temperature, humidity, HVAC state | `~/.openclaw/nest-history/` |
| Presence detection | Person locations, occupancy | `~/.openclaw/presence/` |
| Usage tracking | API token consumption | `~/.openclaw/usage-history/` |

## File Layout

```
~/.openclaw/
├── home-state/                          # Daily snapshot data
│   ├── current.json                     # Last complete snapshot
│   ├── status.json                      # Latest attempt and source outcomes
│   └── YYYY-MM-DD.jsonl                 # Daily history (appended)
│
├── dog-walk/                            # Event-driven data
│   ├── state.json                       # Current dog walk + Roomba state
│   └── history/
│       └── YYYY-MM-DD.jsonl             # Dog walk event history
│
├── nest-history/                        # Climate data (existing)
│   └── YYYY-MM-DD.jsonl
│
├── presence/                            # Presence data (existing)
│   ├── state.json
│   └── history/
│       └── YYYY-MM-DD.jsonl
│
└── usage-history/                       # API usage (existing)
    └── YYYY-MM-DD.jsonl
```

## Schemas

### Daily Snapshot (`home-state/current.json`)

```json
{
  "timestamp": "2026-03-25T13:00:00Z",
  "type": "daily_snapshot",
  "status": "ok",
  "sources": {"cats": "ok", "sleep": "ok", "doorbell_battery": "ok"},
  "cats": [
    {
      "name": "Sopaipilla",
      "weight_lbs": 10.09,
      "gender": "female",
      "last_weighed": "2026-03-24T21:27:23+00:00"
    },
    {
      "name": "Burrito",
      "weight_lbs": 12.07,
      "gender": "female",
      "last_weighed": "2026-03-23T13:08:18+00:00"
    }
  ],
  "sleep": {
    "dylan": {
      "date": "2026-03-25",
      "observed_at": "2026-03-25T06:50:00-04:00",
      "score": 77,
      "duration_min": 416,
      "rem_pct": 21,
      "deep_pct": 10,
      "light_pct": null,
      "awake_pct": null,
      "snoring_min": 2,
      "tosses_turns": null,
      "time_in_bed": null,
      "presence_start_epoch": null,
      "room_temp_c": null,
      "hrv_avg": null,
      "hr_avg": null,
      "rr_avg": null
    },
    "julia": {
      "date": "2026-03-25",
      "observed_at": "2026-03-25T06:50:00-04:00",
      "score": 60,
      "duration_min": 284,
      "rem_pct": 17,
      "deep_pct": 33,
      "snoring_min": 8
    }
  },
  "doorbell_battery": [
    {
      "name": "Front Door",
      "id": 684794187,
      "battery_pct": 70,
      "location": "crosstown"
    },
    {
      "name": "Front Door",
      "id": 697442349,
      "battery_pct": 78,
      "location": "cabin"
    }
  ]
}
```

### Dog walk state (`dog-walk/state.json`)

`dog_walk` records the active flag, walk ID, location, start and return times,
walkers, duration and return signal. `return_monitoring` records active status,
poll count and the last network check. `roombas` holds the last command
outcome per home. Older records may include historical collar fields.

Per-walk files under `~/.openclaw/dog-walk/routes/<location>/<YYYY-MM-DD>/`
preserve archived points and summaries. New manual walks have no GPS points
and a null distance. The dashboard filters historical inter-home transfers.

## LaunchAgent

**Label:** `ai.openclaw.home-state-snapshot`
**Schedule:** Once daily at 9 AM ET
**Script:** `~/.openclaw/bin/home-state-snapshot.py`

```xml
<key>Label</key>        ai.openclaw.home-state-snapshot
<key>StartCalendarInterval</key>
  <key>Hour</key>    9
  <key>Minute</key>  0
<key>ProgramArguments</key>  /bin/bash home-state-wrapper.sh
<key>StandardOutPath</key>   ~/.openclaw/logs/home-state-snapshot.log
<key>StandardErrorPath</key> ~/.openclaw/logs/home-state-snapshot.log
```

The wrapper script sources `~/.openclaw/.secrets-cache` for API credentials before running the Python snapshot script.

## Data Retention

- **Daily JSONL files**: kept indefinitely (small, ~1-5 KB per day)
- **current.json** is replaced atomically after complete collection.
- **Dog walk state.json**: overwritten on each event (history in JSONL)
- **Dog walk route files**: one JSON file per walk under `dog-walk/routes/`

## Trend Analysis Opportunities

### Cat Health
- Weight trends per cat over weeks/months
- Weight variance (consistent vs fluctuating)
- Visit frequency from Litter-Robot activity history

### Sleep Quality
- Sleep score trends per person
- Duration patterns (weekday vs weekend)
- Deep sleep and REM percentages over time
- Snoring trends
- HRV and heart rate baselines

### Device Health
- Ring doorbell battery drain rate → predict when to charge
- Battery level correlation with temperature (batteries drain faster in cold)

### Dog Walk Patterns
- Walk frequency per day/week
- Walk duration (departed_at → returned_at)
- Time-of-day patterns
- Wi-Fi returns compared with two-hour timeouts

## Dependencies

| Dependency | Required For | Auth |
|------------|-------------|------|
| Locked Litter-Robot venv | Cat weights and two-site LR4 status | Whisker/AWS Cognito at `~/.config/litter-robot/config.yaml`; exact protected bindings at `bindings.json` |
| Eight Sleep API | Sleep data | Token at `~/.config/eightctl/token-cache.json` |
| Ring venv | Doorbell dings + return-motion signal | OAuth at `~/.config/ring/token-cache.json` |

## Future Extensions

- **Petlibro**: food level, water level, feeding schedule adherence
- **HVAC runtime**: aggregate heating/cooling hours from nest-history snapshots
- **Dashboard integration**: serve home-state data from nest-dashboard on port 8550
- **Alerts**: OpenClaw notifies if cat weight changes >10% in a week, or Ring battery drops below 20%
