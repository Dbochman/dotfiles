# Dog Walk dashboard

[Port 8552](http://dylans-mac-mini:8552/) shows manual walk starts, durations,
Wi-Fi return monitoring and historical routes. Use the separate
[Roomba dashboard](ROOMBA-DASHBOARD.md) for cleaner status and automation pauses.

## Read paths

| Endpoint | Purpose |
|---|---|
| `GET /api/current` | Latest event state, manual walk mode and return source |
| `GET /api/events?days=N` | Walk history, starts, returns and timeouts |
| `GET /api/routes?days=N&location=all` | Walk summaries for all homes or a selected site |
| `GET /api/route?id=<walk_id>` | Archived points for one walk |
| `GET /api/heatmap?days=N&location=cabin` | Historical map coverage |
| `GET /api/homes` | Home map metadata |
| `GET /api/presence` | Cached household presence |
| `GET /api/fi` | HTTP 410 for older clients, no provider request |

The page refreshes every five minutes while visible. A quiet walk history
can be old. The dashboard shows the last event time and active return
monitor. It no longer expects a collar heartbeat. Historical Fi signals
and routes remain visible in charts and maps. New walks contribute times
and counts, with no inferred coordinates or distance.

## Operation

[Manual walk automation](DOG-WALK-DETECTION.md) owns
`~/.openclaw/dog-walk/state.json`, `history/YYYY-MM-DD.jsonl` and
`routes/<location>/<YYYY-MM-DD>/<walk_id>.json`. The dashboard reads those
files. Keep route details and home coordinates private.

Install `bin/dog-walk-dashboard.py` at `~/.openclaw/bin/dog-walk-dashboard.py`
and reload `ai.openclaw.dog-walk-dashboard` on the Mini. Verify that
`/api/current` reports `manual`, the page makes no collar request and
historical route summaries load. Check `ai.openclaw.dog-walk-automation`
separately without starting cleaners.
