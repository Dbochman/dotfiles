---
name: presence
description: Check who is home at the cabin (Philly) or Crosstown (Boston). Use when the user asks "is anyone home", "who's home", "is Julia/Dylan home", "is anyone at the cabin", or presence detection. Cached reporting is read-only; strict network observation is allowed only after the deployed scanner contract check passes, and scheduled state-refresh scans can trigger separate vacancy automation.
allowed-tools: Bash(presence:*)
metadata: {"openclaw":{"emoji":"P"}}
---

# Household presence

Use the Mini's read-only CLI. Start with the cache for questions about who is
home, which house is occupied, or when someone moved.

```bash
presence status
presence health
presence history --since 24h
```

## Interpret the evidence

- Report the home and whether the phone was seen in a recent scan. Include
  scan age when freshness matters. An assignment lasts until the phone is
  positively detected at the other home. A sleeping phone does not prove departure.
- `people.*.last_assigned` is sticky. `observed_at_sites` lists direct positives
  from usable scans. If `ambiguous` is true, say the phone appeared at both
  homes and its location is uncertain. Never break ties by timestamp.
- Use `sites.*.current` for current occupancy. `vacant` requires canonical
  confirmation and fresh evidence from both homes. `uncertain` includes
  possible vacancy, missing evidence and conflicting observations.
- If health is degraded, identify the affected site and age or error.
  Describe the last assignment as historical. A gap is never proof of vacancy.
- History covers at most 100 transitions. A first assignment is a baseline.
  For delivery outcomes, local excursions and incident evidence, use
  `home-events`. Avoid sharing private household or device details in groups.

## Fresh observation

Only when a fresh check is requested, run one observation for the relevant site.

```bash
presence observe cabin
presence observe crosstown
```

The CLI checks the strict scanner contract on the Mini or MacBook Pro before
observing. It returns phone detections for that site only. If unavailable,
report the gap and the cached result. Never bypass the contract check.
An observation changes neither the canonical state nor the vacancy markers.

## Boundaries

Never run scheduled scans, publish events, edit bindings, reset tasks or
operate devices through this skill. Scheduled scans can trigger lighting,
heating, locks and cleaning. The [Household Tasks dashboard](http://dylans-mac-mini:8556)
follows whole-home occupancy. One resident moving does not reset a checklist.
Use the dog-walk skill for manual starts and walk history. Live pet location is unavailable.

Operator procedures live in `~/dotfiles/openclaw/PRESENCE.md`.
