# Cabin Epson projector

As of December 21, 2026, the BroadLink RM4 Pro is at the cabin. The Epson
remote is marked **217700200**. That number identifies the remote. The
projector model has not been confirmed.

## Play YouTube on the Epson and AMBEO

Use the logged-in cabin Mac mini. If the Epson is already on, go straight to
playback. If the state is unknown, use the [live check](#live-projector-check)
when authorized. If it is confirmed off and the viewer wants it on, send
`cabin-projector --desktop power` once. The command discovers and authenticates
the bridge, so a separate status check is optional. Begin setup during warm-up.
Set `video_url` to the viewer's HTTPS YouTube link and run the playback command.

```bash
cabin-projector youtube "$video_url"
```

The Mini sends picture over HDMI and audio over AirPlay. The command checks
for the Epson main display, verifies the Sennheiser AMBEO Mini advertised as
**Living Room speaker**, and sets its output to **50%** at startup. It uses
the Mini's signed-in Firefox, checks YouTube Premium and operates the requested
player's controls. An explicit `--volume 35` overrides the default. This uses
the Mini's existing Swift tools, Accessibility access and SwitchAudioSource.

Append `--check` to verify an existing session without opening windows, sending
IR or changing volume. Keep Firefox in front and Sound Settings on the Sound
pane, which may be hidden. A successful check describes the Mini's software
state. If the video is still playing when the projector turns back on, use
this check to avoid resetting the volume. The viewer confirmed that one Power
press brought the picture back after shutdown on December 21, 2026.

## How the power command travels

The Mini sends a LAN command to the paired BroadLink RM4 Pro. The bridge
emits the Epson remote's infrared frame. The acknowledgement ends at the
bridge. HDMI reported the Epson online even while the projector was off.
The Mini's Terminal reached the bridge when direct discovery from Codex
reported “No route to host.” Use `cabin-projector --desktop status` to test
that path without sending a key. Avoid retries after uncertain delivery.

## Turn off the Epson

Use `cabin-projector shutdown` for an explicit, attended shutdown when the
viewer confirms the Epson is fully on and no shutdown prompt is open. From
Codex on the Mini, use the Terminal path instead.

```bash
cabin-projector --desktop shutdown
```

Run just one of these commands. Both use the same sequence. Power is a
toggle, so an attempt to shut down a projector in standby can wake it.

| Current situation | Action |
| --- | --- |
| Viewer confirms the projector is off | Leave it off. |
| State or prompt is uncertain | Ask before sending IR. |
| Viewer sees the shutdown prompt and wants to confirm | Send a single `power` press. Do not start a new pair. |
| Viewer requests startup from standby | Send a single `power` press. |

On December 21, waiting for a chat response let the shutdown prompt expire.
The viewer explained that two presses in slow succession were needed.
Two Power presses **2.7 seconds apart** worked with the viewer present, and
the viewer confirmed the Epson was off. That was one observed success.

The [shutdown command](../openclaw/skills/cabin-projector/projector.py)
discovers and authenticates the bridge once, then sends the same learned
Power frame twice. It measures the gap between the starts of the two sends.
Time waiting for the first acknowledgement counts toward the gap. A missing
acknowledgement stops the sequence. Interruption, a clock stall or a delay
beyond 3 seconds skips the confirmation. The extra 300 ms is a local guard
against late sends. The actual prompt timeout is unknown.

Overlapping bridge commands are rejected. The command does not access the
camera, control playback or change soundbar volume. Never add a third press,
automatically repeat the command or try the other path after uncertainty.
Ask the viewer what is visible before taking further action.

On success, `acknowledged_presses` is 2 and `interval_ms` reports the measured
spacing. `projector_power` stays `unknown` because the RM4 cannot observe
the lamp. Confirm the outcome with the viewer. The Kitchen lens check
cannot establish that a shutdown prompt is visible.

## Live projector check

On the cabin Mini, run the following command for a single authorized check.

```bash
cabin-projector camera-status
```

The [projector skill](../openclaw/skills/cabin-projector/SKILL.md#live-projector-check)
uses this once for an explicit Epson lamp check or an Epson startup with
unknown power state. Skip it when the viewer already confirmed the state or
declined camera access. For chat, the agent checks trusted one-to-one sender
metadata against the [Nest camera rules](../openclaw/skills/nest-camera/SKILL.md)
before invoking the command. The local CLI cannot verify chat identity.
An attended local test requires an explicit request. Never run on a timer,
in a group, for an unverified sender or for a general home status query.

| Result | Startup behavior |
| --- | --- |
| `projecting` | Skip Power and continue playback setup. |
| `standby` | Ask the viewer to confirm before toggling. An obscured lens can also look dark. |
| `inconclusive`, skipped or failed | Ask if the answer affects power control. Do not automatically retry. |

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
a past frame. The `youtube`, `status`, `power`, `shutdown` and `inspect-frame` commands
never open a camera. Only the separate `camera-status` command captures.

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
for the possible 1795F family distinguishes the power and Status lights.
Power can stay blue in standby. A still cannot rule out flashing.

The provisional comparison uses the two measurements above. It checks the
640 × 360 JPEG geometry, the 30-pixel lens region and the bright pixel
counts. It rejects saturated peaks, nearby highlights and backgrounds that
differ by more than half the reference mean. The contrast tolerance is the
smaller of a quarter of the gap between the two samples and half the reference
contrast, rounded down. This gives **141–223** for projecting and **8–24**
for standby. Other contrasts or conflicting cues return `inconclusive`.
Replaying the calibration pair tests the implementation. Accuracy under
other lighting is unknown. The result never authorizes a power press.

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
- In OpenClaw, ask “Open the cabin projector menu” or “Press HDMI/Video on
  the Epson.” The [cabin-projector skill](../openclaw/skills/cabin-projector/SKILL.md)
  runs locally on the cabin Mac mini. From a trusted machine, check the bridge
  with `ssh dylans-mac-mini /opt/homebrew/bin/cabin-projector status`.
- The RM4 previously supplied [Crosstown Samsung IR wake](samsung-tv-developer-control.md).
  The Samsung network wake path remains available. Keep the two remotes separate.

The Mini discovers the enrolled RM4 on the cabin LAN and authenticates before
each request. An online bridge tells you nothing about projector power.
For Power, follow the [attended shutdown procedure](#turn-off-the-epson).
The command for a single button press remains `power`.

## What was verified

The owner saw Menu open after the Mini sent one IR command and confirmed
the single-press startup and two-press shutdown. The new combined command
was tested with a simulated bridge. To verify it on hardware, wait for a
requested, attended shutdown, check both acknowledgements and the reported
interval, then have the viewer confirm that projection ended.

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
cabin-projector status
```

The tests and replay are offline. The last command checks only the bridge.
Deploy the matching `nest-camera-image`, `cabin-projector` wrapper and
projector skill together. To check the installed interface without capture,
run `cabin-projector camera-status --help`. A live test requires the separate
authorization above. Check for `frame_retired: true` and `sent: null` and
compare the estimate with the viewer's observation.

If discovery fails, confirm the Mini and RM4 are on the same cabin LAN and
local control is still available. Preserve the existing pairing and Google
Home link. A failed acknowledgement can still mean the key reached the Epson.
