---
name: cabin-projector
description: Control the cabin Epson projector via the BroadLink RM4 Pro. Use for projector power, navigation, HDMI/Video, Source Search, focus, A/V Mute, Freeze or projector volume. Use samsung-tv for the Crosstown TV and bluetooth or spotify-speakers for the AMBEO soundbar.
allowed-tools: Bash(cabin-projector:*)
metadata: {"openclaw":{"emoji":"📽️","requires":{"bins":["cabin-projector"]}}}
---

# Cabin Epson projector

Run on the cabin Mac mini. Each command sends one press except `status`, which
only checks the bridge. IR offers no power, input or playback feedback. Report
the command sent and distinguish that from what someone saw on screen.

```bash
cabin-projector status
cabin-projector menu
cabin-projector power
```

The Epson 217700200 remote supplied these keys. Menu was also verified on screen.

| Control | Commands |
| --- | --- |
| Navigation | `home`, `menu`, `esc`, `enter`, `up`, `right`, `down`, `left` |
| Inputs | `hdmi-video` cycles HDMI/video sources. `source-search` searches connected sources. |
| Picture | `av-mute` toggles picture and projector sound. `freeze` holds or releases the image. |
| Power | `power` |

Focus is pending. The first captures included navigation codes. Never send
`left` or `right` to adjust focus. Relearn the dedicated Focus ◀ (4) and ▶ (5)
keys without Num before enabling either command.

Freeze and A/V Mute leave source playback running.

`hdmi1`, `hdmi2`, `volume-up` and `volume-down` are unverified library codes.
Prefer `hdmi-video` for the physical input button. Projector volume and A/V Mute
are separate from the AMBEO soundbar. Leave Mac audio routing unchanged.

- Google Home also has the Epson in Living Room. The owner verified voice-off.
  This does not establish the current power state.
- Power is a **toggle**. Only send it for a requested press or when the user
  confirms the current state is opposite their request. If the current state
  is unknown, ask before toggling. For shutdown, send another press only if
  someone sees the shutdown confirmation and wants to proceed.
- Never retry a missed acknowledgement automatically. Avoid timers and unattended
  power routines. A connected HDMI display alone cannot establish power state.
- If the bridge is unavailable, check the cabin network, power and placement.
  Preserve the existing RM4 pairing. The same bridge previously served the
  Crosstown Samsung, so its IR wake is unavailable while the RM4 is here.
