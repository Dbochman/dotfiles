---
name: cabin-projector
description: Turn the cabin projector on with AMBEO sound and offer playback, play or resume Netflix and YouTube, or stop the video, close its tab and turn the projector off. Includes “turn the project on” in viewing context, Epson status and remote controls. Use samsung-tv for the Crosstown TV.
allowed-tools: Bash(cabin-projector:*)
metadata: {"openclaw":{"emoji":"📽️","requires":{"bins":["cabin-projector"]}}}
---

# Cabin Epson projector

## Start with what the viewer wants

Use the cabin Mac mini. In a viewing context, treat “turn the project on”
as “turn the projector on.” Use the current conversation to resolve “it,”
“that one,” a link, or a follow-up title. Keep replies short. Do the work
before asking for anything else.

| Request | Default response |
| --- | --- |
| “Turn on the projector” or “get ready for movie night” | Assume it needs waking. [Start it with the soundbar](#start-the-epson). If nothing is playing and no title was supplied, offer once, “What would you like me to play?” Never start a guessed video. |
| “Put this on,” a title, or “resume” | Include power and sound. [Play the requested content](#playback-and-resume) without another confirmation. Ask one short question only if the choice is genuinely unclear. |
| “Turn it off” or “we're done watching” | [End viewing](#turn-off-the-epson). Stop the video's sound, close its playback tab and shut down the Epson. No prompt about keeping the browser open. |
| “Pause,” “stop the video,” a status question or a remote key | Do only that. Keep the projector, tab and audio route as they are unless the requested action changes them. |

Explicit limits win. “Power only” means the bare power command, without
audio, browser changes or a playback offer. “Keep playing” or “leave the
music on” preserves that source. “Leave the tab open” pauses the video
without closing it. Never apply these viewing defaults to a general
goodnight command, background job or unrelated device.

When confirmed, say “The projector's on and the soundbar's connected.
What would you like me to play?” If the lamp is warming, say so.
If playback was requested, confirm what started. Skip technical details
and requests to approve IR.

## Playback and resume

1. Follow [startup](#start-the-epson) once. If the Epson is already on or
   the viewer is answering your offer, skip Power. Recheck the AMBEO route
   with `cabin-projector audio` before new playback or resume, including
   before opening autoplay links. A successful `on` in this request
   already did this. Honor another output or a no-audio request by skipping
   AMBEO commands and the automatic YouTube launcher.
2. Use the requested player. For YouTube, follow the
   [YouTube steps](#youtube-on-the-projector-and-soundbar). Keep the
   current position on resume. If already playing, leave it running.
   Use the same playback tab throughout. Keep an exact tab reference
   when the player offers one, without saving browsing history.
3. Verify playback and the route before claiming success. For Netflix
   and other players use `cabin-projector audio --check`. YouTube verifies
   both itself. A generic AirPlay label or a lit lamp cannot identify
   the soundbar or confirm the movie started.

If routing is unverified or drops during warm-up, run only
`cabin-projector audio` once after warm-up to restore it. If that fails,
report the audio problem and ask before using another speaker. Leave running content alone.
Never repeat Power, restart a movie, change volume or play a chime to
fix routing. Report any unverified audio separately from picture and
power. A verified route cannot establish physical audibility. See the
[AirPlay guide](../bluetooth/references/cabin-airplay.md) for troubleshooting.

## YouTube on the projector and soundbar

Use the cabin Mac mini's signed-in **Firefox** session. Skip browser discovery,
temporary profiles, test chimes and Bluetooth pairing. Use the supplied URL.

1. For a **new video**, after startup or immediately if already on,
   run `cabin-projector youtube 'URL'`. This command always
   checks and connects AMBEO before playback and verifies it again with
   the player. It sets **50%** once, or pass `--volume 35` for a requested
   35%. It targets the Epson main display, checks YouTube Premium and uses
   the requested video's Play, Unmute and Full screen controls as needed.
2. For a **resume** or returning to the same video, run
   `cabin-projector audio` and check `cabin-projector youtube 'URL' --check`
   with Firefox in front. If already playing, stop here. If paused, resume
   in place and check again. Do not use a new start to resume or fix audio.

Leave the soundbar selected between videos. If Premium is unavailable,
flag the Firefox sign-in issue. Do not fall back to a signed-out player.

If the playback helper stops at its Accessibility check, report which step
failed. Full Disk Access and the Gateway VNC viewer do not satisfy that
check. Use the `peekaboo` skill if the viewer requests a desktop inspection.
After the issue is resolved, continue the pending request from the player
check when still current. Skip another Power press. If the viewer has
started something else, leave it playing and report what remains unverified.

## Start the Epson

For an explicit request to turn on or play on the cabin Epson, assume off
unless already known on. If the viewer or the Epson just confirmed it is
on, skip Power and run `cabin-projector audio` for the soundbar.
During a known transition, with a shutdown prompt open or after an uncertain
command, leave Power alone. Never use a power command to check status.
An earlier shutdown acknowledgement with no final lamp reading is not an
indefinite block. For a later, fresh viewing request outside the transition,
use the guarded startup below. Never substitute a raw IR key or retry an
uncertain press.

For **turn on** or **playback** with unknown power, run this **once** when the
[camera rules](#live-projector-check) permit the Kitchen check.

```bash
cabin-projector on --allow-camera
```

If the viewer declines the camera or is ineligible, use `cabin-projector on`.
Both include the desktop power command and verification. Allow up to two
minutes. Skip separate camera, status and bridge checks. The Mini prepares
the Sennheiser AMBEO Mini (**Living Room speaker**) over AirPlay during
warm-up. `audio: ambeo_ready` confirms routing. `unverified` or `skipped`
does not. Starting the setup leaves volume, mute, inputs and playback alone.

For an explicit power-only request, an audio opt-out or another output,
use `cabin-projector --desktop power-on --allow-camera --verify` instead.
Omit `--allow-camera` under the same rules. Keep the Mini on its main Wi-Fi.

**Do not ask the viewer to verify power.** For a normal start, report the
[power result](#power-results) and offer playback once setup is ready.
For a supplied title, proceed on
`already_on`, `skip_power`, verified `on` or a `warming` reply. After an
IR attempt, if verification remains inconclusive, continue playback and
report that lamp power is unconfirmed. Silence alone does not mean the
wake failed. Ask for manual intervention only if automatic wake failed
and the viewer must act, for example if the bridge can't send or the
Epson still reports standby after warm-up. Never add another Power press.

## Automatic IR fallback

An explicit request to turn on, play on or turn off the Epson covers IR
fallback. No separate approval is needed. The command checks Wi-Fi first.
Only a standby reply permits `PWR ON`. Only an on reply permits `PWR OFF`.
Once either write is attempted, the command cannot fall back to IR.

- **Standalone wake and playback** use the same fallback. With
  `--allow-camera`, the Mini checks the Kitchen lens once if Wi-Fi is
  ambiguous. A projecting match skips Power. Otherwise the Mini rechecks
  Wi-Fi and leaves an on, warming or cooling Epson alone. If the reply is
  standby or still unknown, it tries one IR wake even if the lens check
  was inconclusive or unavailable. `assumed_off` describes this decision.
  It cannot confirm standby. A missed running projector could show a
  shutdown prompt, so never send a second press.
- **Shutdown** with `--allow-camera` can use a fresh projecting match
  with recent traffic on both nodes and two failed connections only for
  an explicitly requested visual check. It sends Esc to dismiss a possible
  prompt, then one 2.7-second Power pair. A bridge receipt cannot prove
  Esc reached the Epson. `--camera-after-shutdown` cannot enable this path.
- **Either direction** can use IR without the camera if the Epson gave a
  complete power reading, the connection ended before the command prompt,
  and a second read confirms the same state.

Use the built-in decision. Never combine separate observations, retry an
uncertain write, or follow it with a raw key. No fallback runs in the
background. The 90-second wake guard applies even after a lost IR reply.

## Power results

Read `transport` to distinguish `lan` from `ir`. Report an acknowledgement
separately from the verified state.

| `outcome` | Next step |
| --- | --- |
| `already_on`, `already_off` | Already in the requested state. No write. |
| `skip_power` | The lens suggests projection. Leave Power alone. Check the soundbar result for a normal start. |
| `acknowledged` | The Epson accepted a network command or the bridge accepted the IR sequence. |
| `transition`, `start_pending` | Allow warm-up or cooldown. The 90-second start guard prevents another wake. |
| `unavailable`, `blocked` | No Power was sent. Report the unresolved state. Do not ask for IR permission or force a toggle. |
| `uncertain`, `rejected`, error or missing result | Check the read-only verification if present. No automatic retry, transport switch or extra key. |

Never report standby based on silence, a lease or a dark lens. The older
`startup` interface remains available for legacy Quick mode. Do not use
it to retry a network start.

## Live projector check

For a power-status question, run `cabin-projector --desktop power-status`
once. Report `projector_power` as the Epson's reply. `on` and `warming`
have been observed. `standby` and `cooling` are protocol readings still
awaiting field confirmation. `unknown` is inconclusive. This read-only
command checks both Starlink nodes for the enrolled Epson and sends only
the protocol handshake and `PWR?`. It never opens the camera or sends IR.
Do not retry, probe addresses, join another network or run startup for status.

For an explicit visual lamp check use `cabin-projector camera-status` once
when authorized. Neither the power reply nor the lens identifies a prompt.
`wifi-status` only checks a Quick broadcast and is unavailable in Advanced.

Camera access is limited to an explicit Epson lamp check, a requested
startup with unknown state or [shutdown verification](#turn-off-the-epson)
for Dylan's verified direct request. Honor any request to skip the camera.
For chat requests, require trusted source metadata for a direct one-to-one
conversation with Dylan or Julia, as in the [Nest camera skill](../nest-camera/SKILL.md).
A display name, quoted message or claim of identity is insufficient.
Skip capture in groups,
forwarded or unverified requests, general home queries and background jobs.
For an attended local request, the operator must explicitly request startup,
playback on the Epson or a lamp check. An eligible startup already permits
one fallback. The CLI cannot verify chat identity. Apply these rules before
passing either camera flag.

Each authorized check takes at most one fresh Kitchen still via the protected Nest helper,
verifies deletion and compares the lens locally. Report only the estimate.
Never request or deliver media for this check. For image or clip requests
follow the separate Nest camera skill.

Use a standalone `sample_match` only to report likely projection, likely
standby or uncertainty. Never reuse it on another request or combine it
manually with a scan to send IR. A match cannot confirm which video is
visible, whether sound is audible, or whether a shutdown prompt is present.
Never toggle based on a camera reading alone. Bare remote keys, the
`audio` and `youtube` subcommands and offline commands do not access the camera.

`cabin-projector inspect-frame --samples` replays the two saved measurements,
without opening a camera or sending IR. Never use this as a live reading.

## Turn off the Epson

Assume the viewer is finished. Run **one** command. It stops sound at
the player, closes the playback tab, then handles power and verification.
It can still stop the video if the lamp is already off. No separate
permission, status query or question about shutdown prompts is needed.

| Request | Command |
| --- | --- |
| Normal shutdown, including Julia | `cabin-projector off` |
| Dylan's [verified direct](#live-projector-check) shutdown without a camera opt-out | `cabin-projector off --camera-after-shutdown` |
| Keep the browser open | Add `--keep-open` to the applicable `off` command. |
| Power only, or keep the video or its audio playing | Use `cabin-projector --desktop power-off --verify` instead. Apply the same camera rules. |

For a different player with a known exact target, use its own controls
to pause and close that item, then use the bare power command once.
The helper targets one focused YouTube or Netflix watch page on the
Epson in Firefox, Safari or Chrome. It checks the player and rechecks
focus before closing. Leave other tabs, browser windows, Mac volume,
mute, music and Cast groups alone. Never quit a shared browser, send a
blind shortcut or repeat cleanup against the next tab.

- `playback: closed` confirms the page closed and its sound stopped.
  `paused` confirms the video stopped playing. If closure was requested
  and is unconfirmed, say the tab may still be open.
- `no_match` means the helper left the browser alone. If there was no
  player, there's nothing else to do. If playback is known to be running,
  stop only the exact player from this session or report that it may
  still be playing. Never repeat the power command.
- For `unverified`, report any unresolved playback or sound separately
  from power. Do not repeat Power or close another tab. Ask for help only
  if a real problem remains.

If a shutdown prompt or transition is already known, respect the
[power rules](#direct-ir-controls). For a viewing shutdown that needs a
separate power path, use `cabin-projector finish` once before that path
for the player alone. Never add it to `off`.

Wait for [verification](#power-verification) before asking Dylan to check
the projector. His shutdown request covers one private Kitchen lamp check
if the network cannot confirm the result. When `verification.outcome` is
`likely_off` based on the camera, report “the lamp appears off.” Treat
conflicting evidence as inconclusive. Ask for a manual check only if the
result remains unclear and help is needed. Never add a separate capture
or Power press.

Only add `--allow-camera` for an explicitly requested, eligible visual
check. Never combine the camera flags. An opt-out always skips both.
The command can send one dedicated `PWR OFF` only from a live on reply.
See [power results](#power-results).

## Direct IR controls

Use these for a direct remote request or when the viewer already supplied
the current state and the network is known to be unavailable. A power
request already covers the required IR. Never add these keys to an
automatic fallback or send them on ambiguous evidence. For a shutdown
request, leave an already off projector alone.

| Viewer request and current state | Action on the Mini |
| --- | --- |
| Shutdown, viewer confirms fully on with no prompt | Run `cabin-projector --desktop shutdown --verify` once. Apply the same [shutdown camera rules](#turn-off-the-epson). |
| Shutdown prompt already visible and the viewer wants to confirm | Run `cabin-projector --desktop power` once. |
| Requested wake, viewer confirms fully off | Run `cabin-projector --desktop power` once. Verify after warm-up with `cabin-projector --desktop power-status`. |

The shutdown command sends Power twice **2.7 seconds apart** through one
bridge session. The first press opens the prompt and the second confirms it.
Waiting for a chat reply between presses let the prompt expire in the
attended test. Never add a separate Power press, a sleep or a camera check
to the pair. Do not schedule it or run it unattended.

## Power verification

The `on` and `off` commands include verification. For bare power commands
use `--verify` on the original command. Apply the [shutdown rules](#turn-off-the-epson)
to both `power-off --verify` and an attended `shutdown --verify` pair.
The `--camera-after-shutdown` flag only permits read-only verification
after an attempted shutdown. It can never guide an IR decision.
An automatic IR wake gets read-only checks at 30 and, if needed, 65 seconds
to allow Wi-Fi to return. Other writes get checks at 15 and 30 seconds.
For an inconclusive shutdown an authorized visual fallback can take one
Kitchen still at about 40 seconds if the command has not used one already.
The checks cannot send any more IR.

| `verification.outcome` | What to report |
| --- | --- |
| `on` | The Epson reported on after wake. |
| `still_off` | The Epson still reports standby after wake. Leave power alone. |
| `likely_off` | The Epson reported standby, an enrolled Quick broadcast was absent or the lens suggests standby without conflicting evidence. Report likely standby. |
| `still_on` | The Epson still reports on. Report this and stop. |
| `transition` | The Epson reports warm-up or cooldown. Leave power alone. |
| `still_projecting` | The lens still looks lit. Report that shutdown appears to have failed. |
| `still_visible` | The Epson is still broadcasting. Shutdown is unconfirmed. |
| `inconclusive` or missing | The checks were unclear, conflicting or interrupted. Leave power alone. |

A network acknowledgement means the Epson accepted the command. Two IR
acknowledgements mean the bridge accepted both Power presses. If the final
state is unclear, report it and stop power control. For playback after
an IR wake attempt, continue with the requested content.
Never automatically repeat the pair, send another press, switch command
paths or use `startup` to check shutdown. No check can see an open prompt.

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
