---
name: mysa-thermostat
description: Read Mysa baseboard heater thermostat status at Crosstown. Use when asked about baseboard heaters, electric heat, Mysa thermostats, or room temperature at Crosstown (for baseboard heaters specifically).
allowed-tools: Bash(mysa:*)
metadata: {"openclaw":{"emoji":"🔥","requires":{"bins":["mysa"]}}}
---

# Mysa Thermostat - Baseboard Heater Monitoring

Read-only monitoring of Mysa BB-V1-1 baseboard heater thermostats at Crosstown via the Mysa REST API.

## Check Status

```bash
mysa
```

## Fields

| Field | Description |
|-------|-------------|
| `temp_f` / `temp_c` | Calibrated ambient temperature |
| `sensor_temp_f` / `sensor_temp_c` | Raw sensor temperature (before calibration) |
| `duty_pct` | Heater duty cycle (% of max current draw) |
| `current_a` | Amperage draw |

## Limitations

- **Read-only** — this skill cannot change setpoints or turn heaters on/off
- Temperature changes must be made via the Mysa app or the physical thermostat
- Auth tokens expire after ~30 days of inactivity; if the script returns an auth error, Dylan needs to re-authenticate interactively on the Mini

## Disambiguation

These are **baseboard electric heaters** controlled by Mysa smart thermostats. When the user asks about:
- "Baseboard heater", "electric heat", "Mysa" — use this skill
- "Thermostat" — could be Nest (central HVAC), Mysa (baseboard), or Cielo (minisplit); ask if ambiguous
- "Temperature" at Crosstown — could be any of the three systems; ask which one, or check all three

The Nest thermostats control central HVAC. The Cielo minisplits are supplemental AC/heat. The Mysa thermostats control baseboard electric heaters.

## Notes

- Duty cycle indicates how hard the heater is working (0% = off, 100% = max)
- The API is reverse-engineered from the Mysa app — may break with app updates
- Auth is AWS Cognito; tokens cached at `~/.config/mysotherm`
