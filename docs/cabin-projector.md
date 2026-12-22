# Cabin Epson projector

As of December 21, 2026, the BroadLink RM4 Pro is at the cabin. The Epson
remote is marked **217700200**. That number identifies the remote. The
projector model has not been confirmed.

## Play YouTube on the Epson and AMBEO

Use the logged-in cabin Mac mini. If the Epson is already on, go straight to
playback. If the state is unknown, ask the viewer. If the viewer confirms
it is off and wants it on, send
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

During the December 21 attended shutdown, waiting for a chat response let
the confirmation prompt expire. The viewer reported that shutdown requires
two presses in slow succession. With the viewer present, two acknowledged
presses **2.7 seconds apart** worked. The viewer confirmed the Epson was off.
This timing is a single observation. Use the prompt and viewer confirmation
to guide shutdown. Never send a second press for startup.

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
The physical Power button toggles state. Check the screen before using it.
Avoid automatic retries or a fixed double press. If the Epson asks to confirm
shutdown, confirm only when someone sees the prompt and wants it off.

## What was verified

The owner saw Menu open after the Mini sent one IR command. The following
13 buttons produced matching repeated frames from the handheld remote.
The rest of the local commands still need an on-screen check. Each frame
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
python3 -B -m unittest openclaw/tests/test_cabin_{projector,youtube}.py
cabin-projector status
```

If discovery fails, confirm the Mini and RM4 are on the same cabin LAN and
local control is still available. Preserve the existing pairing and Google
Home link. A failed acknowledgement can still mean the key reached the Epson.
