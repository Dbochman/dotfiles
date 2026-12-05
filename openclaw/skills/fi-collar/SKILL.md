---
name: fi-collar
description: Check Potato's Fi collar GPS location, battery, and connection status. Use when asked where Potato is, collar battery level, or whether Potato is at Crosstown or the Cabin.
allowed-tools: Bash(fi-collar:*)
metadata: {"openclaw":{"emoji":"F","requires":{"bins":["fi-collar"]}}}
---

# Fi Collar — Potato's GPS Tracker

Check Potato's real-time GPS location, battery, and connection status via the Fi Series 3+ collar API.

## Commands

### Get current location
```bash
fi-collar location
```

### Get full status
```bash
fi-collar status
```

### Get walk path (during active walk only)
```bash
fi-collar walk-path
```

### Set collar mode
```bash
fi-collar set-mode NORMAL      # standard GPS (~3-7min updates)
fi-collar set-mode LOST_DOG    # high-frequency GPS (~15-30s updates)
```
LOST_DOG mode drains battery faster — used automatically by the dog walk listener during walks, then reset to NORMAL on return.

### Test login
```bash
fi-collar login
```

## Integration with Dog Walk Listener

Fi GPS is polled every 60s during dog walk return monitoring. When Potato re-enters the home geofence, Roombas are docked automatically. This works at both Crosstown and Cabin locations.

## Auth

- Account: `${TRYFI_EMAIL}` (password in `TRYFI_PASSWORD` env var)
- Credentials: `TRYFI_EMAIL` + `TRYFI_PASSWORD` in `~/.openclaw/.secrets-cache`

## Collar Details

- **Dog**: Potato
- **Collar**: Fi Series 3+, Serial `${TRYFI_COLLAR_SERIAL}`
- **Pet ID**: `${TRYFI_PET_ID}`
- **Base station**: "Crosstown" at Crosstown Ave (always online, WiFi connected)
- **GPS**: GNSS (GPS + GLONASS + Galileo), updates every ~7 min at rest, more frequent during walks
- **Cellular**: Built-in LTE for GPS reporting when away from WiFi/base

## Geofence

Home locations loaded from env vars (`CROSSTOWN_LAT/LON`, `CABIN_LAT/LON` in secrets-cache):
- Crosstown: 150m radius
- Cabin: 300m radius (larger due to rural setting)
