---
name: dog-walk
description: Start a manual dog walk and Roomba cleaning at the Cabin or Crosstown, check Wi-Fi return docking, or review walk history. Use for explicit requests such as “Start a dog walk at the Cabin.”
allowed-tools: Bash(dog-walk-start:*)
metadata: {"openclaw":{"emoji":"🐕"}}
---

# Dog walks

Use this skill when the resident explicitly asks to start a dog walk with
cleaning. The phrase “Start a dog walk at the Cabin” requests both. If the
home is unclear, ask which home. A casual mention of walking the dog, a
request for instructions or a request for history never starts a cleaner.

Run exactly one command on the Mini for the requested home.

| Resident request | Command |
|---|---|
| Start a dog walk at the Cabin | `~/.openclaw/bin/dog-walk-start cabin` |
| Start a dog walk at Crosstown | `~/.openclaw/bin/dog-walk-start crosstown` |

Report the result accurately. The command sends start requests to both
cleaners and queues return monitoring. Check `http://127.0.0.1:8552/api/current`
for an active walk at the requested location and `return_monitoring.active`
before claiming that monitoring is armed. The inbox is checked every five
seconds. On an error, report whether the start was partial or unconfirmed.
Do not replay a start or run a second start through the Roomba skills.

## Return and history

- After ten minutes the monitor checks the departure home's Wi-Fi every
  30 seconds. Any tracked resident seen there can trigger docking, including
  someone who stayed home. The timeout is two hours.
- Use the home-specific Roomba skill for an explicit immediate dock or
  ordinary cleaning. Walk starts are manual at any time of day.
- Read walk times and return signals on the [Dog Walk dashboard](http://dylans-mac-mini:8552/).
  Historical routes remain available. New walks have no GPS or distance.
- The Fi subscription ended. Never use an old location as a current reading.
  Ring motion and household presence changes cannot start a walk.
