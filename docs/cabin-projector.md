# Cabin Epson projector

The cabin projector is an [Epson PowerLite 1795F](../openclaw/CABIN-AUDIO.md).
The Mac mini checks and controls power over Wi-Fi in **Advanced** mode.
Wi-Fi shutdown worked in the [attended test](#what-was-verified). The
Epson stopped responding in standby. The Mini uses the BroadLink RM4 Pro
and learned **217700200** remote commands for [automatic IR fallback](#automatic-ir-fallback).

## Everyday requests

| What the viewer asks | What OpenClaw does |
| --- | --- |
| “Turn on the projector” | Wakes the Epson, prepares AMBEO and asks what to play. It waits for a choice without starting a default video. |
| “Play this” or “resume” | Includes startup and audio. Uses the requested content and preserves progress on resume. A title in response to the playback offer doesn't trigger a second wake. |
| “Turn it off” | Stops the video's sound at the source, closes the playback tab and verifies shutdown. |
| “Turn it off but leave the tab open” | Pauses the video and leaves the tab open. |
| “Power only” or “keep playing” | Changes projector power alone. |

Status, pause, individual remote keys and routine background activity
do not start or end a viewing session.

## Soundbar for Netflix and other projector playback

The default for every OpenClaw projector start or resume is the AMBEO
over AirPlay, unless the viewer requests another output or no audio.
Use the logged-in cabin Mac mini. Follow [startup](#start-the-epson) once
unless the Epson is known on. The normal startup command prepares audio.
Even with the lamp on, verify the audio route each time.

For Netflix and other players, if startup hasn't already prepared audio
on this request, run `cabin-projector audio` **before**
opening an autoplay link, playing or resuming. It checks the Epson main
display, verifies the manufacturer and model of **Living Room speaker**
over Bonjour, and checks both the selected Sound output row and the Mac's
active AirPlay output. It opens Sound Settings and selects the receiver
only as needed. It never operates the player, sets volume or changes mute.

Start or resume with the requested player. Preserve the current position
if already playing. Confirm playback and run `cabin-projector audio --check`
before reporting success. This read-only check needs the Sound pane open
(it may be hidden). If the route dropped, restore it with the audio command
alone. If verification fails, report that and leave running content alone.
Do not start on a different output without the viewer's agreement. A
successful route check cannot confirm audible sound in the room.
If the Mini passes this check but all apps are silent, follow the
[AMBEO recovery steps](../openclaw/skills/bluetooth/references/cabin-airplay.md#airplay-selected-but-silent)
without cycling projector power or restarting the video.

## Play YouTube on the Epson and AMBEO

Follow [startup](#start-the-epson) as above. Set `video_url` to the viewer's
HTTPS YouTube link.

Once startup and audio preparation finish, start playback. A new YouTube
start checks the route itself before and after starting the player.

```bash
cabin-projector youtube "$video_url"
```

The Mini sends picture over HDMI and audio over AirPlay. The command checks
for the Epson main display, verifies the Sennheiser AMBEO Mini advertised as
**Living Room speaker**, and sets its output to **50%** at startup. It uses
the Mini's signed-in Firefox, checks YouTube Premium and operates the requested
player's controls. An explicit `--volume 35` overrides the default. This uses
the Mini's existing Swift tools, Accessibility access and SwitchAudioSource.

For a resume, run `cabin-projector audio`, then
`cabin-projector youtube "$video_url" --check` with Firefox in front. This
checks existing playback without resetting volume or position. Resume a
paused video in place and check again. Leave the soundbar selected between
videos. No background job overrides manual output changes.
The viewer confirmed that one Power press brought the picture back after
shutdown on December 21, 2026.

## Check the Epson's power

For a status request on the cabin Mini, use the logged-in Terminal path.

```bash
cabin-projector --desktop power-status
```

The [LAN controller](../openclaw/skills/cabin-projector/lan.py) looks up
the enrolled Epson on the main network and sends one [ESC/VP.net power
query](https://www.epson.eu/en_EU/faq/KA-01646). It never sends IR,
opens the camera, changes settings or tries a password. The result
contains only `projector_power` and `sent: null`. The separate `status`
command checks the BroadLink bridge.

Each `--desktop` command uses a unique Terminal title. When the worker
exits, the Mini closes only the matching single-tab window once it has
no processes left. It leaves other shells, shared windows and Terminal
preferences alone. Window cleanup never resends a projector command.

| `projector_power` | What to do |
| --- | --- |
| `on` | The Epson replied `PWR=01`. Skip Power and the camera. |
| `standby` | Report standby from `00` or `04`. A status request never starts the projector. |
| `warming` or `cooling` | Report the transition from `02` or `03`. Wait without sending IR. |
| `unknown` | The lookup, connection or response was inconclusive. Never interpret silence as off. |

This unit has reported `02` during warm-up and then `01`. The other readings follow
[Epson's command table](https://files.support.epson.com/pdf/pl600p/pl600pcm.pdf#page=13).
Power status cannot establish playback, sound or whether a prompt is open.

## Start the Epson

For an explicit request to turn on the Epson or play a video, the
[agent](../openclaw/skills/cabin-projector/SKILL.md#start-the-epson)
uses one command on the Mini. Skip it if the Epson is known on. Leave
Power alone during a transition, with a shutdown prompt open or after an uncertain attempt.
For unknown power and an [eligible camera fallback](#live-projector-check),
run the following.

```bash
cabin-projector on --allow-camera
```

If camera use is ineligible or declined, omit `--allow-camera`. This disables
the assumed-off fallback. The `on` command includes desktop control and
verification. It prepares the verified receiver while waiting for the
lamp. Check `audio` for `ambeo_ready`, `unverified` or `skipped`. Only the
first confirms routing. A routing failure never triggers another Power press.

For an explicit power-only request or an audio override, use
`cabin-projector --desktop power-on --allow-camera --verify` with the same
camera rules. Older calls with `--for-playback` still work with
`power-on --allow-camera`. This lower-level command handles power alone.

The Mini checks Wi-Fi first. If power is unknown before a write and the
camera check is authorized, it checks the Kitchen lens once. A projecting
match skips Power. Otherwise the Mini reads power again in case the
Epson came online during capture.
An on, warming or cooling reply prevents a press. If the projector still
appears off or its state is unknown, the Mini tries one IR wake even if
the camera comparison was inconclusive or the camera was unavailable.
This preference accepts the risk of opening a shutdown prompt if an
already running projector goes undetected. Never send a second press.

For an ordinary start without a title, offer playback once setup is ready.
For playback, proceed on `already_on`, `skip_power`, verified `on` or a `warming` reply.
After an IR attempt, inconclusive [verification](#power-verification)
allows playback with lamp power reported as unconfirmed. Do not ask for
a power check. Request manual help only if automatic wake failed and
intervention is needed, such as a bridge that cannot send or a verified
`still_off` result.

### Legacy Quick startup

The following table applies only after [restoring Quick mode](#network-setup).
In that mode `startup --allow-camera` can send a real Power press. With a
LAN binding the legacy `startup` command only checks state and never sends
Power. Do not run it to retry a network request.

| Fresh Wi-Fi | Kitchen lens | `outcome` and action |
| --- | --- | --- |
| `present` | Skipped | `skip_power`. Proceed with playback. |
| No match during the 90-second startup guard | Skipped | `start_pending`. Allow warm-up. Keep existing playback and leave Power alone. |
| `absent` or `unavailable` | `projecting` | `skip_power`. Proceed with playback. |
| `absent` | `standby` | `power_sent` after one acknowledged press. Proceed during warm-up. |
| `unavailable` | `standby` | `confirm`. No reliable radio evidence. Leave Power alone. |
| No positive evidence | Skipped, failed or inconclusive | `confirm`. Report uncertainty and stop. |

Honor the returned outcome. A guard can return `confirm` even when both
signals suggest standby. The bridge lock covers the scan, capture,
discovery and send.
For a Terminal start, the worker also checks that the calling process still
holds its request lock before capture and again before sending.
Both elapsed and wall time must remain within 30 seconds before sending.
An empty private marker in `~/.openclaw/state/cabin-projector-start` records
the attempt time before transmission. Another guarded start within **90
seconds** skips the camera and cannot send, even if the first acknowledgement
was lost. The guard checks the request time before scanning and checks again
before transmission. It does not cover manual button presses. A failed or
interrupted command leaves power uncertain. Never repeat it or switch paths.

### Wi-Fi evidence

In **Quick** mode, `cabin-projector wifi-status` runs a single read-only
scan. The Mini stays connected to the cabin network. The
[CoreWLAN reader](../openclaw/skills/cabin-projector/wifi.swift) compares
the exact SSID bytes against a private local fingerprint. One match yields
`present`. Multiple matches, missing configuration, errors, redacted or
empty results and misses under two seconds yield `unavailable`. A valid
miss with other readable networks yields `absent`. Only the guarded
startup command may combine an absence with an authorized standby match.

During one attended cycle on December 21, 2026, a scan using the viewer's
prefix found one broadcast on both initial scans, none on three standby
scans and one on all three scans after startup. The first observation
included HDMI playback with the menu overlaid. The cache was stale after
both changes. Most scans took 6.2–6.9 seconds. A close repeat took 0.65
seconds, motivating the conservative cutoff for misses. This cycle and
the earlier camera measurements were separate. A visible radio cannot
prove the image is on the wall. Recheck enrollment if wireless settings
change, and suspend camera-based decisions if the framing changes.

### Network setup

The Mini stays on the cabin LAN for AirPlay and bridge control. In
[Quick mode](https://files.support.epson.com/docid/cpd5/cpd52793/source/network/reference/network_wirelesslan_settings_pl1780w_1795f.html)
the Epson advertises its own network. In Advanced mode it joins an access
point. Losing the old broadcast after changing modes says nothing about
the lamp. Never enroll the cabin router's network name as the projector.

1. With no command running, move the Mini's private binding from
   `~/.openclaw/cabin-projector-wifi.sha256` to
   `~/.openclaw/cabin-projector-wifi.quick.sha256` without overwriting an
   existing backup. Verify `wifi-status` reports `unavailable` before saving
   changes on the Epson.
2. On the remote, open **Menu → Network → Network Configuration → Wireless
   LAN**. Set **Connection Mode → Advanced**, use **Search Access Point**,
   then select the **same main network as the Mini**. The Epson can use
   2.4 GHz while the Mini uses 5 GHz. Use **WPA2-PSK** and enter the password
   privately on the projector. Keep **DHCP** on. Save with **Complete**.
   [Epson wireless security settings](https://files.support.epson.com/docid/cpd5/cpd52793/source/network/tasks/selecting_wireless_security_plhc2000_2030.html)
3. Exit configuration. Check **Network → Net. Info – Wireless LAN** for
   Advanced, antenna level and a cabin IP. Check the live status here
   instead of using the manual address fields under **IP Settings**.
   Verify the address against the router before testing
   [Epson's read-only power query](https://www.epson.eu/en_EU/faq/KA-01646)
   (`PWR?` over ESC/VP.net on TCP 3629). A DHCP lease, a timeout or a
   missing network reply cannot establish the lamp state. Do not assume
   the projector stays connected in standby.

The first successful association was on a separate cabin subnet. Both router
nodes saw the Epson and its DHCP lease, but the Mini timed out connecting
to both the power service and Web Control. Check the network and subnet
before debugging the protocol. [Starlink Guest mode](https://starlink.com/support/article/a76c4d68-2add-93dd-e5e1-6bb2d72623e6)
isolates devices. A different subnet alone does not establish the router's
isolation settings. Leave the router configuration alone.

On December 21, 2026, both nodes identified the same projector after the
viewer moved it to the Mini's main network. A direct Codex connection
failed with “No route to host.” A single read from the Mini's logged-in
Terminal completed the ESC/VP.net handshake and returned **`PWR=01`**
while the viewer was using the projector. No power command or camera was
needed. See the [attended power test](#what-was-verified) for standby
behavior. Do not cache its current address or infer standby from silence.

Before relying on LAN control, review the projector's separate
[Remote and Web Control passwords](https://files.support.epson.com/docid/cpd5/cpd52793/source/network/tasks/selecting_wireless_network_settings_1775w.html)
in **Network Configuration → Basic**. Set unique values privately if the
factory defaults are still in use. Keep management on the trusted LAN.

If the status screen shows zero bars and no IP, check **Info → Projector
Info → Event ID**. During setup the Epson reported **089D**, a failed
Wi-Fi key exchange. On a personal network, reselect the access point,
verify WPA2-PSK, enter the passphrase privately and confirm both the
keyboard and configuration screens. Leave DHCP enabled. **0898** indicates
a separate address assignment problem. See [Epson's event codes, page
134](https://files.support.epson.com/docid/cpd5/cpd52793.pdf#page=134)
and [wireless troubleshooting](https://files.support.epson.com/docid/cpd5/cpd52793/source/troubleshooting/reference/problem_network_authentication.html).

To roll back, restore **Quick** on the Epson and confirm the original
broadcast while projecting. With commands idle, move the LAN binding
aside privately and restore the saved Quick binding without overwriting
any new one. Verify `present` while projecting before using guarded startup.
Suspend the binding again if the check fails. Never reset the router or
move the Mini to the projector's network for this procedure.

## How the power command travels

The Mini checks the [enrolled device](#private-lan-enrollment) on both
router nodes, opens one ESC/VP.net connection and sends `PWR?`. It waits
for the Epson's ready prompt before sending at most one
[power command](https://www.epson.com.au/d/pub/epson/techtips/usersguide%20eb-17%20series.pdf#page=112)
over that connection. A `standby` reply permits `PWR ON`. An `on` reply
permits `PWR OFF`. The network commands leave input, mute and audio alone.

The power and IR paths share a nonblocking lock. The Terminal worker
checks that the caller is still waiting. A network write must begin within
12 seconds. A wake attempt reserves the 90-second start guard before
sending, even if its reply is lost. The Mini never switches to IR after
attempting a network power command.

| Power `outcome` | Meaning |
| --- | --- |
| `already_on` or `already_off` | The requested state was reported. No write. |
| `transition` or `start_pending` | Allow warm-up or cooldown. Leave power alone. |
| `skip_power` | An authorized lens check suggests projection. No write. |
| `blocked` or `unavailable` | No Power was sent. Report the unresolved state and stop. |
| `acknowledged` | The Epson accepted the network command or the bridge accepted the IR sequence. Check the separate verification result. |
| `rejected` or `uncertain` | The Epson returned an error or delivery could not be confirmed. Never retry automatically. |

`before` describes the power state before an action. `attempted` records whether the Mini
attempted a write. Neither establishes the final state. Check `transport`
for `lan` or `ir`. A missing result is uncertain. Never repeat the command.

### Automatic IR fallback

An explicit request for power or playback authorizes the appropriate IR
fallback without a second question. The [controller](../openclaw/skills/cabin-projector/projector.py)
makes this decision inside the same request. Status, verification and
background activity never send IR.

| `evidence` | Required observations | Automatic action |
| --- | --- | --- |
| `assumed_off` | For standalone wake or playback, Wi-Fi was ambiguous, the authorized Kitchen check did not detect projection and a fresh power query found standby or remained inconclusive. | One wake press. |
| `recent` | Both show activity within 5 seconds, connections fail before a handshake and an explicitly requested visual check matches projection. | Esc followed by one shutdown pair. |
| `reply` | A complete power reading was received but the socket stopped responding before the ready prompt. A separate read confirms the same state. | Wake only from standby or shut down only from on. No camera needed. |

For shutdown based on recent traffic, the Mini rechecks both nodes after
the still. The address and recent activity must be unchanged, and the
second connection must also fail before the handshake. A single miss,
a stale lease alone, a refused connection, a bad handshake or contradictory
readings cannot trigger this shutdown. The camera comparison still has
only two calibration samples.

Automatic IR must fit within 30 seconds of the request, including capture,
bridge discovery and confirmation. The Mini sends the learned Esc key
before an automatic shutdown pair because [Epson's shutdown prompt](https://files.support.epson.com/docid/cpd5/cpd52793.pdf#page=65)
accepts another key to cancel. It waits half a second before opening a new
prompt. A missing Esc acknowledgement aborts the pair. The bridge cannot
prove that the Epson saw the key. Never add a key or repeat a sequence.

## Turn off the Epson

For ordinary shutdown, run this **once**. If the viewer reports an open
prompt or a transition, resolve that first. Avoid another power attempt.

```bash
cabin-projector off
```

Add `--camera-after-shutdown` for Dylan's [verified direct](#live-projector-check)
shutdown request without a camera opt-out. Keep it off for other viewers.
The `off` command includes desktop control and verification. It runs the
[playback helper](../openclaw/skills/cabin-projector/finish.swift) before
Terminal or the display can move focus. It handles playback even if the
Epson is already off. A media failure does not block the power request.

The helper checks the focused window on the Epson main display in
Firefox, Safari or Chrome. It requires a single top-level Netflix or
YouTube watch page with a playing control or full-screen presentation.
It pauses when the control is available and rechecks the app, window,
page and URL before sending one process-scoped Close Tab. It never
quits the browser, scans background tabs, logs URLs, mutes the Mac or
changes other speakers. Use `off --keep-open` to pause without closing.

| `playback` | Interpretation |
| --- | --- |
| `closed` | The original page went away. Its playback ended. |
| `paused` | Playback stopped. The tab may remain open. |
| `no_match` | No eligible player was identified. No browser action taken. |
| `unverified` | The helper could not verify the result. Do not repeat against a new tab. |

For another player, stop and close only the exact known playback target,
then send `cabin-projector --desktop power-off --verify` with the same
camera rules. Use that bare command alone for “power only” or “keep
playing.” For a separate attended IR shutdown, `cabin-projector finish`
performs only the playback step. Never append it to `off`.

An acknowledged shutdown can take the radio offline before the
[verification](#power-verification) checks. Wait for the result before
asking Dylan to verify power. A standby lens match without conflicting
evidence means the lamp appears off. Ask only if the result remains
unclear and help is needed. Report
the acknowledgement, playback result and any uncertainty separately.

### Direct IR controls

Use these controls for a direct remote request or a viewer-supplied
current state when the network is known to be unavailable. No extra
permission is needed. Never append these commands to an automatic attempt.
The Mini sends a LAN command to the paired BroadLink RM4 Pro. The bridge
emits the Epson remote's infrared frame. Its acknowledgement ends at the
bridge. HDMI reported the Epson online even while the projector was off.
Use `cabin-projector --desktop status` to test the bridge without sending a key.

For an attended IR shutdown, first confirm with the viewer that the Epson
is fully on and no shutdown prompt is open. Run this command **once**.

```bash
cabin-projector --desktop shutdown --verify
```

Omit `--desktop` for direct bridge access. Bare `shutdown` sends the same
pair without checking the result. Power is a toggle. A shutdown attempt
in standby can wake the projector.

| Current situation | Action |
| --- | --- |
| Viewer requests shutdown and confirms the projector is off | Leave it off. |
| State or prompt is uncertain | Leave the raw toggle alone. |
| Viewer sees the shutdown prompt and wants to confirm | Send a single `power` press. Do not start a new pair. |
| Viewer requests wake from confirmed standby | Run `cabin-projector --desktop power` once. After warm-up, verify with `--desktop power-status`. |

On December 21, waiting for a chat response let the shutdown prompt expire.
The viewer explained that two presses in slow succession were needed.
Two Power presses **2.7 seconds apart** worked with the viewer present.
The viewer confirmed the Epson was off.

The [shutdown command](../openclaw/skills/cabin-projector/projector.py)
discovers and authenticates the bridge once, then sends the same learned
Power frame twice. It measures the gap between the starts of the two sends.
Time waiting for the first acknowledgement counts toward the gap. A missing
acknowledgement stops the sequence. Interruption, a clock stall or a delay
beyond 3 seconds skips the confirmation. The extra 300 ms is a local guard
against late sends. The actual prompt timeout is unknown.

Overlapping bridge commands are rejected. The bare IR pair leaves playback
and soundbar volume alone. Never add a third press, automatically repeat the
command or try the other path after uncertainty.
Report any uncertainty and stop.

On success, `acknowledged_presses` is 2 and `interval_ms` reports the measured
spacing. `projector_power` stays `unknown` because the RM4 cannot observe
the lamp.

### Power verification

The `on` and `off` commands include verification. Use `--verify` on the
original low-level request. After an acknowledged or uncertain
network write, or both IR shutdown acknowledgements, the Mini checks
power at 15 seconds and again at 30 seconds if needed. After an automatic
IR wake the checks run at 30 and 65 seconds to allow Wi-Fi to rejoin.
Both standalone and playback wakes verify a lost IR acknowledgement without resending.
These read-only queries appear in `verification.power`. A reply matching the target ends
the check early. With Quick restored, IR shutdown uses the enrolled
broadcast and reports `verification.wifi`.

For either shutdown command use at most one [authorized](#live-projector-check)
camera flag on the original request.

- `--camera-after-shutdown` requires `off`, `power-off --verify` or `shutdown --verify`.
  If the network checks remain inconclusive after a shutdown attempt,
  the verifier checks the Kitchen lens once at about 40 seconds. The power
  handler receives no camera permission. The result cannot trigger IR.
- `--allow-camera` requires a separate, explicit visual request for shutdown.
  It can also check the lens **before** a possible IR shutdown on an
  unreachable active client. There is never a second capture.

Wake verification only reads power. Observation expires after 90 seconds
for IR wake and 60 seconds otherwise.

| `verification.outcome` | Interpretation |
| --- | --- |
| `on` | The Epson reported on after wake. |
| `still_off` | The Epson still reported standby after wake. Leave Power alone. |
| `likely_off` | The Epson reports standby, the enrolled Quick broadcast is absent or the lens matches standby without conflicting evidence. |
| `still_on` | The last power query returned on. Report this and stop. |
| `transition` | The projector reports warm-up or cooldown. Leave Power alone. |
| `still_visible` | The last scan still found the broadcast. Shutdown is unconfirmed. |
| `still_projecting` | The lens appears lit. Shutdown likely failed. |
| `inconclusive` or missing | Evidence is unclear, conflicting or interrupted. |

None of these checks identifies an open prompt.
Never repeat a power command or use `startup` for verification.

## Live projector check

For a requested visual lamp check on the cabin Mini, run the following
read-only command once when authorized.

```bash
cabin-projector camera-status
```

The [projector skill](../openclaw/skills/cabin-projector/SKILL.md#live-projector-check)
uses the same protected lens reader for a requested startup with unknown
state, only if the power check was inconclusive and camera
access is authorized. Only Dylan's verified direct request to turn off
the Epson includes the [post-shutdown check](#turn-off-the-epson) without
a separate visual request. Do not add a separate capture to either flow.
Honor camera opt-outs. For chat, the agent checks trusted one-to-one sender
metadata against the [Nest camera rules](../openclaw/skills/nest-camera/SKILL.md)
before invoking the command. The local CLI cannot verify chat identity.
An attended local test requires an explicit request. Never run on a timer,
in a group, for an unverified sender or for a general home status query.

Standalone `camera-status` reports `projecting`, `standby` or
`inconclusive`. An obscured lens can also look dark. Never use a standalone
reading to authorize IR or automatically retry a capture.

The command uses the [Nest helper](../openclaw/bin/nest-camera-image)
in process. It requires the protected [agent route](../openclaw/NEST-OAUTH.md)
and the exact **Kitchen** alias. Both Living Room cameras are at Crosstown.
The helper validates one fresh owner-only JPEG, arms its normal crash cleanup,
removes the file and verifies its absence before passing the bytes to the
local Swift reader. The result excludes media, identifiers, paths and tokens.
No media is sent or cached. The command never sends IR or changes playback.

`frame_retired: true` means deletion was verified. A completed comparison
returns exit code 0, including an inconclusive match. Capture, cleanup and
reader failures return exit code 1 with a safe reason. Use only the current
`sample_match` as visual evidence. The bridge has no lamp telemetry, so
`projector_power` stays `unknown`. A lens match cannot establish which video
is visible or whether a shutdown prompt is present.

On December 21, 2026, after the viewer confirmed the picture had returned,
one live check on the installed Mini took **10.5 seconds** and reported
`projecting` with a contrast of **182**. Deletion was verified and no IR
was sent. The standby test used the earlier confirmed measurement.

## Kitchen camera calibration

On December 21, 2026 the viewer confirmed projection and later shutdown. The
Kitchen camera sees both the wall and projector. The viewer's 2056 × 1156
PNG established the locations only. Use original helper JPEGs to compare
operating states. A screenshot has different scaling and color processing.

Run the [offline comparison](../openclaw/skills/cabin-projector/lens.py)
on the two saved measurements with this command.

```bash
cabin-projector inspect-frame --samples
```

This replay reads no images and sends no IR. Each `sample_match` describes
a past frame. Only `camera-status` and authorized fallbacks using
`--allow-camera` or `--camera-after-shutdown` can open a camera.
During playback setup only the startup step can
check the lens. The `youtube` subcommand, individual remote keys,
Wi-Fi checks and offline replay never open a camera.

Without `--samples`, the [Swift reader](../openclaw/skills/cabin-projector/inspect-frame.swift)
accepts one existing image on standard input. It measures the lens, its
surroundings, an indicator and two patches of wall in memory. The comparison
assumes unchanged framing. Cropping or moving the camera invalidates the
sample locations, even when dimensions stay the same.

| Measurement | Projecting | Standby |
| --- | ---: | ---: |
| Native JPEG size | 640 × 360 | 640 × 360 |
| Capture time | 9.5 seconds | 9.4 seconds |
| Lens peak brightness (0–255) | 208 | 43 |
| Mean brightness around the lens | 26 | 27 |
| Lens peak minus nearby mean | **182** | **16** |
| Bright neutral pixels in the lens area | 1 of 30 | 0 of 30 |
| Bright neutral pixels around the lens | 0 | 0 |
| Peak blue excess near the indicator | 0 | 0 |
| Wall minus nearby wall, mean R/G/B | −36, −17, +3 | −27, −32, −33 |

The Swift reader produced these measurements. An independent decode of the
standby JPEG gave a lens peak of 44 and nearby mean of 26. Cleanup succeeded
for both samples. Only the measurements remain.

Lens contrast separated this pair even though the ambient reading changed
by only one level. A single bright pixel could still be a reflection.
The wall varied with the scene. The [Epson light guide](https://files.support.epson.com/docid/cpd5/cpd52793/source/troubleshooting/reference/light_status/problem_light_status_pl1780w_1795f.html)
for the 1795F distinguishes the power and Status lights.
Power can stay blue in standby. A still cannot rule out flashing.

The provisional comparison uses the two measurements above. It checks the
640 × 360 JPEG geometry, the 30-pixel lens region and the bright pixel
counts. It rejects saturated peaks, nearby highlights and backgrounds that
differ by more than half the reference mean. The contrast tolerance is the
smaller of a quarter of the gap between the two samples and half the reference
contrast, rounded down. This gives **141–223** for projecting and **8–24**
for standby. Other contrasts or conflicting cues return `inconclusive`.
Replaying the calibration pair tests the implementation. Accuracy under
other lighting is unknown. A lens reading alone never authorizes a power press.

The [capture helper](../openclaw/bin/nest-camera-snap.py) uses the first
decoded WebRTC frame for a still. During a separate 15-second test on
December 21, all 169 incoming frames measured **640 × 360** before encoding.
The Mini measured dimensions only, saved no media and received the stream
stop acknowledgement. Waiting for later frames did not improve resolution.

The owner confirmed [Google Home bandwidth usage](https://support.google.com/googlehome/answer/9218596?hl=en)
was already **Max**. The Mini offered no explicit 360p limit and its decoder
preserved 1280 × 720 in an offline test. The observed 360p stream does not
establish a hardware ceiling.

Kitchen reported WebRTC only. [Google Device Access](https://developers.google.com/nest/device-access/traits/device/camera-live-stream)
omits the maximum resolution for WebRTC and provides no explicit resolution
selector for this command. The separate Google Home APIs for
[iOS](https://developers.home.google.com/apis/ios/device/camera) and
[Android](https://developers.home.google.com/apis/android/device/camera)
can query supported stream qualities and request one per session. Kitchen's
available options through those APIs are unverified. For now, compare the
native 640 × 360 JPEGs before pursuing a separate mobile integration.

## How to use it

- In Google Home, look under **Living Room** for the Epson added through
  BroadLink. The owner confirmed “Hey Google, turn the projector off” worked.
  Turning it on by voice still needs an attended test.
- In OpenClaw, ask “Is the cabin Epson on?” or “Turn off the projector.”
  The [cabin-projector skill](../openclaw/skills/cabin-projector/SKILL.md)
  runs locally on the cabin Mac mini. From a trusted machine, check the bridge
  with `ssh dylans-mac-mini /opt/homebrew/bin/cabin-projector status`.
- The RM4 previously supplied [Crosstown Samsung IR wake](samsung-tv-developer-control.md).
  The Samsung network wake path remains available. Keep the two remotes separate.

The Mini discovers and authenticates the RM4 only for bridge requests.
An online bridge tells you nothing about projector power.

## What was verified

On December 22, 2026, Wi-Fi and the lens check were inconclusive. After
the viewer confirmed the Epson was off, one IR wake produced a `warming`
reply followed by `on`. The Mini also verified an existing AMBEO route
without changing playback or volume. The new automatic wake decision
and audio selection from a disconnected state were tested offline.

On December 21, 2026, in Advanced mode, the Epson reported on and
acknowledged one `PWR OFF`. Both follow-up reads were inconclusive. The
router still showed a lease. The wake check also got no reply, so the
Mini sent **no** `PWR ON`. The viewer confirmed full shutdown and approved
one IR Power press. After warm-up the Epson again returned **`PWR=01`**.
This test used no camera, input, mute, volume or playback commands.

The viewer found no **Standby Mode** under **ECO**. This agrees with
[Epson's ECO menu guide](https://files.support.epson.com/docid/cpd5/cpd52793/source/menus/reference/pl1780w_1795f/menu_eco_settings_pl1780w_1795f.html).
The [1795F support FAQ](https://epson.com/faq/SPT_V11H796020~faq-000089f-pl1785w_1795f?faq_cat=faq-8796127635532)
mentions **Communication On** for browser access in standby. Wi-Fi wake
remains unverified on this unit. The combined automatic IR decision and
Esc before the shutdown pair have been checked offline. The live test
used a separately requested wake.

The owner saw Menu open after the Mini sent one IR command and confirmed
the single-press startup and two-press shutdown. In a subsequent attended
Quick-mode test on December 21, 2026, the RM4 acknowledged a **2.708 s**
pair. The broadcast remained visible at +11 s and the viewer still saw
projection with no prompt. A separately authorized **2.707 s** pair was
followed by an absent broadcast at +13 s. Timing alone did not separate
the two outcomes.

After five minutes, a fresh Wi-Fi miss and Kitchen standby match allowed
one guarded Power press at +5 min 39 s from the second pair. Wi-Fi was
still absent 21 seconds after startup and visible at 64 seconds. There
was no observation in between. That delay motivated the 90-second guard.

The following 13 buttons produced matching repeated frames from the handheld
remote. The other local commands still need an on-screen check. Each frame
uses address bytes `83 55`, the command byte below, and its complement.

| Remote controls | CLI arguments | Command bytes in order |
| --- | --- | --- |
| Power and Menu | `power`, `menu` | `90 9A` |
| Home, Esc and Enter | `home`, `esc`, `enter` | `95 84 85` |
| Navigation clockwise | `up`, `right`, `down`, `left` | `B0 B1 B2 B3` |
| HDMI/Video and Source Search | `hdmi-video`, `source-search` | `70 8C` |
| A/V Mute and Freeze | `av-mute`, `freeze` | `93 92` |

[The matching Epson remote layout](https://files.support.epson.com/docid/cpd5/cpd52793/source/product_info/reference/pl1780w_1795f/projector_parts_remote_pl1780w_1795f.html)
describes HDMI/Video as a source cycle. The separate `hdmi1`, `hdmi2`,
`volume-up` and `volume-down` commands are unverified
[reference codes](https://github.com/Lucaslhm/Flipper-IRDB/blob/main/Projectors/Epson/Epson.ir).
Freeze holds the image and A/V Mute blanks the picture and mutes the projector.
Source playback continues. The AMBEO soundbar has its own audio path.

## Resume with Focus

Focus ◀ and ▶ share buttons 4 and 5. The first left capture mixed navigation
Left (`B3`) and `B7`. Right repeated navigation Right (`B1`). The retry timed
out. Neither focus direction is enabled. Do not substitute arrow commands or
guess which way is plus.

1. With the projector off, learn one short tap of each upper Focus button
   without holding Num. Repeat each independently and label by direction.
2. Check for consistent frames distinct from the navigation keys. Add only
   confirmed bindings and extend the [frame tests](../openclaw/tests/test_cabin_projector.py).
3. When someone is watching the projected image, test a single step and
   ask whether sharpness changed before sending another.

## Private LAN enrollment

The Mini stores one owner-only fingerprint outside Git in
`~/.openclaw/cabin-projector-lan.sha256`. The archived Quick binding stays
in place. Either file disables the old broadcast path even if a stale
Quick binding remains. The LAN reader uses the existing
[Starlink query helper](../openclaw/bin/presence-cabin-mesh-enroll) and
`grpcurl`. It reads only the client lists, with no presence enrollment,
presence state or router changes.

For a replacement Mini, verify the address on the live **Net. Info**
screen and check the same device on the primary and mesh nodes. Both
must independently identify one main-network client at that address with
the same 64-character lowercase hexadecimal `captiveClientId`. The MAC
field is partially masked. Never identify the projector from the vendor,
name or address alone. Store only the lowercase SHA-256 hex digest of the
client ID's ASCII text with an optional trailing newline. Use an exclusively
created, single-link regular file owned by the Mini user with mode `0600`.
Keep identifiers, network names and fingerprints out of logs and Git.

Every read repeats the lookup. The nodes must agree on one address on
the Mini's directly attached subnet, with a DHCP lease and Wi-Fi metrics.
Changes of identity, inconsistent reports, routing through a gateway,
protocol errors, timeouts and unknown reply codes all leave power unknown.
Recheck enrollment locally after a router change. Never fall back to a
cached address. No periodic checks run.

## Private Wi-Fi enrollment

This enrollment is for **Quick mode only**. Keep it suspended in Advanced.

The enrolled fingerprint lives outside the checkout at
`~/.openclaw/cabin-projector-wifi.sha256`. Store only the lowercase SHA-256
hex digest of the exact full SSID in UTF-8, with an optional trailing newline.
The file must be a regular, single-link file owned by the Mini user with
mode `0600`. Never put the SSID or fingerprint into Git, command arguments,
chat or logs. The fingerprint verifies an exact name match. Another radio
could advertise the same name.

On a replacement Mini, confirm the projector's full broadcast name locally
while it is projecting. Use this interactive command from a private terminal.
It creates a new binding and refuses to overwrite an existing one.

```bash
python3 -I -B - <<'PY'
import getpass, hashlib, os
from pathlib import Path

root = Path.home() / ".openclaw"
(root / "state").mkdir(exist_ok=True, mode=0o700)
ssid = getpass.getpass("Exact Epson SSID (hidden) > ").encode("utf-8")
if not 1 <= len(ssid) <= 32:
    raise SystemExit("Invalid SSID length")
fd = os.open(root / "cabin-projector-wifi.sha256", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
with os.fdopen(fd, "w") as output:
    output.write(hashlib.sha256(ssid).hexdigest() + "\n")
PY
cabin-projector wifi-status
```

Verify `present` while projecting before enabling the camera fallback.
For an attended validation, repeat the read-only Wi-Fi check after a normal
shutdown and startup. Expect `absent` and then `present`. To disable guarded
power while troubleshooting, omit `--allow-camera`.

## Rebuild the Mini environment

The wrapper runs Python from a dedicated environment. On a fresh cabin Mini
with the dotfiles skill and wrapper deployed, run these commands from the
dotfiles root.

```bash
envdir="$HOME/.openclaw/venvs/cabin-projector"
uv venv --python 3.12 "$envdir"
uv pip install --python "$envdir/bin/python" -r openclaw/skills/cabin-projector/requirements.txt
python3 -B -m unittest openclaw/tests/test_{cabin_projector,cabin_lens,cabin_youtube,nest_camera_image,nest_camera_capture_safety,nest_oauth}.py
cabin-projector inspect-frame --samples
cabin-projector --desktop power-status --help
cabin-projector status
```

The tests, replay and help are offline. The last command checks only the
bridge. Use a live power query only for a requested check.
Deploy the matching `nest-camera-image`, `cabin-projector` wrapper and
projector skill together. To check the installed interface without capture,
run `cabin-projector camera-status --help`. A live test requires the separate
authorization above. Check for `frame_retired: true` and `sent: null` and
compare the estimate with the viewer's observation.

If discovery fails, confirm the Mini and RM4 are on the same cabin LAN and
local control is still available. Preserve the existing pairing and Google
Home link. A failed acknowledgement can still mean the key reached the Epson.
