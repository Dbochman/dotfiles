---
name: cabin-projector
description: Play YouTube on the cabin Epson and AMBEO soundbar with Firefox Premium, or control the projector remote via BroadLink. Use samsung-tv for the Crosstown TV.
allowed-tools: Bash(cabin-projector:*)
metadata: {"openclaw":{"emoji":"📽️","requires":{"bins":["cabin-projector"]}}}
---

# Cabin Epson projector

## YouTube on the projector and soundbar

Use the cabin Mac mini's signed-in **Firefox** session. Skip browser discovery,
temporary profiles, test chimes and Bluetooth pairing. Use the supplied URL.

1. Use the viewer's latest confirmation in the current session if it still
   applies. If the Epson is on, skip IR. If its state is unknown, ask before
   pressing Power. If the viewer confirms it is off and wants it on, run
   `cabin-projector --desktop power` once. This includes bridge discovery.
   Start playback setup while the lamp warms up.
2. When turning the projector back on during the same video, use
   `cabin-projector youtube 'URL' --check` first. If the video is already
   playing, stop here to preserve the viewer's position and volume. The check
   leaves volume and playback alone. It needs the Sound pane to remain open
   (it may be hidden) and Firefox to be in front. Report software state
   separately from what the viewer sees and hears.
3. For a new start, run `cabin-projector youtube 'URL'`. This sets the verified
   AMBEO AirPlay output to **50%** once. Pass `--volume 35` for a requested 35%.
   The command targets the Epson main display, checks YouTube Premium and
   uses the requested video's Play, Unmute and Full screen controls as needed.

If the soundbar check fails, see the [AirPlay guide](../bluetooth/references/cabin-airplay.md).
If Premium is unavailable, flag the Firefox sign-in issue. Do not fall back
to a signed-out player. A playback request never triggers camera capture.

## Infrared remote

Each remote key sends one press. `status` only checks the bridge. On the Mini,
use `--desktop` for status and power when running from Codex. Terminal can
reach the bridge even when direct discovery reports "No route to host".
Never switch paths to retry an uncertain power press.

```bash
cabin-projector --desktop status
cabin-projector menu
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
are separate from the AMBEO soundbar. Leave Mac audio unchanged for IR requests.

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
