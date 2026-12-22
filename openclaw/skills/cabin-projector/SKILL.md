---
name: cabin-projector
description: Start the cabin Epson with Wi-Fi and authorized Kitchen lens verification, play YouTube Premium in Firefox with AMBEO audio, check projector status or use the BroadLink remote for attended shutdown. Use samsung-tv for the Crosstown TV.
allowed-tools: Bash(cabin-projector:*)
metadata: {"openclaw":{"emoji":"📽️","requires":{"bins":["cabin-projector"]}}}
---

# Cabin Epson projector

## YouTube on the projector and soundbar

Use the cabin Mac mini's signed-in **Firefox** session. Skip browser discovery,
temporary profiles, test chimes and Bluetooth pairing. Use the supplied URL.

1. For a request to play on the Epson, follow [startup](#start-the-epson)
   first. Skip the initial power question unless the result is uncertain.
   Begin playback setup while the lamp warms up.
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

## Start the Epson

Only for an explicit request to turn on or play on the cabin Epson. Use
the viewer's current confirmation first. If on, skip Power. If fully off
and the viewer wants it on, send `cabin-projector --desktop power` once.
Skip both checks in those cases. During a known transition or after an
uncertain press, stop. Never run startup to retry an earlier press.

When power is unknown, choose **one** command on the Mini. Do not precede
it with a separate scan, camera check or bridge discovery.

- If the [camera rules](#live-projector-check) below permit a fallback, run
  `cabin-projector --desktop startup --allow-camera` once.
- Otherwise run `cabin-projector startup` once. This uses Wi-Fi alone and
  cannot open a camera or send IR.

| `outcome` | Next step |
| --- | --- |
| `skip_power` | The Epson's exact Wi-Fi broadcast was visible or the lens matched projection. Continue without asking or sending IR. |
| `power_sent` | A valid fresh scan missed the Epson and one fresh Kitchen still matched standby. The bridge already accepted one Power press. Start playback setup without asking or pressing again. |
| `confirm` | No IR was sent. Ask the viewer if power matters. Never overrule this result using a separate scan or image. |

On an error, interruption or missing result, stop and check with the viewer.
Do not retry or switch paths. A bridge acknowledgement cannot prove the
lamp lit. The command never opens a camera on a Wi-Fi match. A missing
broadcast, a failed scan or a camera match alone cannot trigger Power.

## Live projector check

For a power-status question, use `cabin-projector wifi-status`. A fresh
`present` means likely on. `absent` or `unavailable` leaves power uncertain.
For an explicit visual lamp check use `cabin-projector camera-status` once
when authorized, even if Wi-Fi is visible. Both checks are read-only.
Do not use `startup` for a status question.

Camera access is limited to an explicit Epson lamp check or the fallback
during a requested startup with unknown state. Honor any request to skip
the camera. For chat requests, require trusted
source metadata for a direct one-to-one conversation with Dylan or Julia,
as in the [Nest camera skill](../nest-camera/SKILL.md). A display name,
quoted message or claim of identity is insufficient. Skip capture in groups,
forwarded or unverified requests, general home queries and background jobs.
For an attended local request, the operator must explicitly request startup,
playback on the Epson or a lamp check. An eligible startup already permits
one fallback. The CLI cannot verify chat identity. Apply these rules before
passing `--allow-camera`.

Either camera path takes at most one fresh Kitchen still via the protected Nest helper,
verifies deletion and compares the lens locally. Report only the estimate.
Never request or deliver media for this check. For image or clip requests
follow the separate Nest camera skill.

Use a standalone `sample_match` only to report likely projection, likely
standby or uncertainty. Never reuse it on another request or combine it
manually with a scan to send IR. A match cannot confirm which video is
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

Two acknowledgements mean the bridge accepted both presses. After a completed
pair, if the viewer has not confirmed shutdown, run `cabin-projector wifi-status`
once. A disappearing broadcast supports shutdown. If it persists or the scan
fails, use a separately authorized visual check or ask the viewer. Never use
`startup` to check shutdown. If interrupted, late or uncertain, stop and
check with the viewer. Do not retry the pair,
switch command paths or assume a prompt is still visible.

## Infrared remote

Each individual remote key sends one press. `status` only checks the bridge.
On the Mini, use `--desktop` for bridge commands from Codex. Terminal can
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
