# iCloud Shared Album Ingest

The iCloud Shared Album ingest service is a deterministic, non-model data
pump. It reads one or more albums whose **Public Website** option is enabled,
downloads assets that have not been seen before, updates local deduplication
state, and exits. It does not publish a home event, notify another service, or
require an Apple ID.

## Configuration

The public-website toggle is the entire authentication boundary. The config is
kept owner-only (`0600`). Do not add an Apple ID, OAuth token, Photos library
access, browser profile, or other signed-in iCloud path to this service.

## State and Idempotency

Each inbox contains `.icloud-shared-album-ingest.state.json`, keyed by the
iCloud asset GUID. Downloads use an inbox-local temporary file followed by an
atomic rename; state is then replaced atomically. If a run is interrupted
between those operations, the next run reconciles the already-written
timestamp/GUID file into state instead of downloading it again.

The config directory also contains `.ingest.lock`. A second process exits zero
when another ingest is active, so a manual run cannot race the daily job.

## Logs and Exit Status

Log lines use UTC timestamps and grep-friendly fields:

```text
2026-10-12T13:15:00Z level=info album=album-0123456789ab event=album_complete discovered=12 downloaded=2 recovered=0 failed=0
```

An empty config logs `no albums configured` and exits 0. Album metadata,
download, config, or state failures log a bounded reason and make the overall
run exit nonzero. Album log IDs are one-way hashes of share tokens. Full share
tokens, temporary CloudKit tokens, signed URLs, and response bodies are never
logged.

## Verification

```bash
python3 -m py_compile \
  openclaw/bin/icloud-shared-album-ingest.py \
  openclaw/tests/test_icloud_shared_album_ingest.py
plutil -lint \
  openclaw/launchagents/ai.openclaw.icloud-shared-album-ingest.plist
python3 -m unittest -v openclaw.tests.test_icloud_shared_album_ingest
```

Installing or bootstrapping the LaunchAgent is an attended deployment step and
is not performed merely by updating this repository.
