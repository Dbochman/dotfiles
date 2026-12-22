---
name: cabin-projector
description: Play YouTube on the cabin Epson and AMBEO with Firefox Premium, check the lens with the Kitchen camera, or use BroadLink for the Epson remote, startup and shutdown. Use samsung-tv for the Crosstown TV.
allowed-tools: Bash(cabin-projector:*)
metadata: {"openclaw":{"emoji":"📽️","requires":{"bins":["cabin-projector"]}}}
---

# Cabin Epson projector

## YouTube on the projector and soundbar

Use the cabin Mac mini's signed-in **Firefox** session. Skip browser discovery,
temporary profiles, test chimes and Bluetooth pairing. Use the supplied URL.

1. Use the viewer's latest confirmation in the current session if it still
   applies. If the Epson is on, skip IR. If its state is unknown, follow the
   live check below. If the viewer confirms it is off and wants it on, run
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
to a signed-out player.

## Live projector check

Use `cabin-projector camera-status` **once** for a requested Epson lamp
check or when the initial state is unknown during a requested Epson startup.
Honor any request to skip the camera. For chat requests, require trusted
source metadata for a direct one-to-one conversation with Dylan or Julia,
as in the [Nest camera skill](../nest-camera/SKILL.md). A display name,
quoted message or claim of identity is insufficient. Skip capture in groups,
forwarded or unverified requests, general home queries and background jobs.
For an attended local test, require an explicit operator request.

The command takes one fresh Kitchen still via the protected Nest helper,
verifies deletion and compares the lens locally. Report only the estimate.
Never request or deliver media for this check. For image or clip requests
follow the separate Nest camera skill.

| Fresh `sample_match` | What to do |
| --- | --- |
| `projecting` | The lamp appears on. Skip Power and proceed with requested playback. |
| `standby` | It looks like standby. Confirm with the viewer before any toggle. |
| `inconclusive`, unavailable or skipped | Ask the viewer if power state matters. Do not guess or retry. |

Use the result only for this request. A match cannot confirm which video is
visible, whether sound is audible, or whether a shutdown prompt is present.
Never toggle based on a camera reading alone. The bridge, playback and
offline commands do not access the camera.

`cabin-projector inspect-frame --samples` replays the two saved measurements,
without opening a camera or sending IR. Never use this as a live reading.

## Turn off the Epson

Power is a toggle. Use the viewer's current confirmation before sending IR.
If the projector is already off, leave it off. If its state or the presence
of a shutdown prompt is unclear, ask before the first press. A camera reading
alone cannot authorize a toggle.

| Viewer request and current state | Action on the Mini |
| --- | --- |
| Explicit shutdown, Epson fully on with no prompt | Run `cabin-projector --desktop shutdown` once. |
| Shutdown prompt already visible and the viewer wants to confirm | Run `cabin-projector --desktop power` once. |
| Startup from confirmed standby or a request for one Power press | Run `cabin-projector --desktop power` once. |

The shutdown command sends Power twice **2.7 seconds apart** through one
bridge session. The first press opens the prompt and the second confirms it.
Waiting for a chat reply between presses let the prompt expire in the
attended test. Never add a separate Power press, a sleep or a camera check
to the pair. Do not schedule it or run it unattended.

Two acknowledgements mean the bridge accepted both presses. Report that
separately from the viewer confirming the lamp went off. If interrupted,
late or uncertain, stop and check with the viewer. Do not retry the pair,
switch command paths or assume a prompt is still visible.

## Infrared remote

Each individual remote key sends one press. `status` only checks the bridge.
On the Mini, use `--desktop` for status, power and shutdown from Codex. Terminal can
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
- A connected HDMI display alone cannot establish power state.
- If the bridge is unavailable, check the cabin network, power and placement.
  Preserve the existing RM4 pairing. The same bridge previously served the
  Crosstown Samsung, so its IR wake is unavailable while the RM4 is here.
