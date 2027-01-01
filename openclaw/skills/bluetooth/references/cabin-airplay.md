# Cabin AMBEO Mini: AirPlay control

For the cabin Epson, follow the [projector skill](../../cabin-projector/SKILL.md)
on startup, playback, resume and shutdown. A normal “turn it on” includes
AMBEO and a playback offer. `cabin-projector on` prepares the route while
the lamp warms. When already on, use `cabin-projector audio` to verify or
reconnect AMBEO. Check with `cabin-projector audio --check` after playback.
The YouTube launcher performs both checks itself. A normal shutdown stops
sound at the player and closes the playback tab. An explicit “power only”
leaves the player and soundbar alone.

For music on **AMBEO + Kitchen speaker + Bedroom speaker**, use the **Great room**
Google Cast group described in the [Spotify/speaker skill](../../spotify-speakers/SKILL.md).
That separate route worked after the owner raised individual member volumes in
Google Home; the owner subsequently added Bedroom speaker, whose audible playback
still needs confirmation. Changing the Mac's AirPlay output volume does not
control the Cast group's individual members. Keep AirPlay for individual
Mac-to-AMBEO audio.

## Binding and verified behavior

Use the **Cabin Mac Mini**, locally or through its existing
`dylans-mac-mini` SSH alias. Run GUI automation in that Mac's logged-in desktop
session, not on the operator's laptop. An active GUI session and existing
Accessibility/Automation permissions are needed for System Events selection;
do not change security settings to make it work.

On December 21 the receiver advertised **Living Room speaker** over AirPlay.
The earlier AirPlay name was **AMBEO Soundbar Mini**. The Bluetooth
entry was renamed **Soundbar**. Prefer AirPlay: audible playback was confirmed
December 4, 2026 after Bluetooth connected but remained silent. This is an
observed recovery, not a diagnosis of a defective Bluetooth implementation.

The soundbar is on Wi-Fi and must be reachable on the same LAN as the Mac.
The phone app crashed after Wi-Fi enrollment, but AirPlay worked without it.
Do not require app setup or a factory reset before trying this working route.

## Read-only status

On the Mini (prefix with SSH when operating remotely):

```bash
/opt/homebrew/bin/SwitchAudioSource -c -t output -f json
/opt/homebrew/bin/SwitchAudioSource -a -t output -f json
osascript -e 'get volume settings'
```

An active route reported the generic name `AirPlay`. Before activation, the
receiver did not appear in the CLI output list even though Sound Settings could
discover it. Its UID and numeric device ID are transient: do not reuse captured
IDs across sessions. A generic `AirPlay` name alone does not identify the AMBEO.

For the current name, resolve only `dns-sd -L 'Living Room speaker' _airplay._tcp local.`
and match manufacturer **Sennheiser** and model **AMBEO Soundbar Mini**.
Bound the lookup to a few seconds and avoid logging raw records. Discovery
alone cannot establish output selection or audible playback.

## Select the receiver

When asked to use the soundbar, open Sound Settings on the Mini:

```bash
open -a 'System Settings' 'x-apple.systempreferences:com.apple.Sound-Settings.extension'
```

Select the verified **Output → Living Room speaker** with type **AirPlay**.
For automation, inspect the current Sound window's
accessibility tree with System Events (or the `peekaboo` skill in the GUI
session). Match the live output row's exact device name and type, then select
that row. In the attended setup, System Events successfully selected the row
in the output outline. Do not hardcode its row number, screen coordinates, or
the entire accessibility hierarchy; those depend on the current window.

After GUI selection, verify with `SwitchAudioSource -c -t output -f json`.
If an AirPlay route is already connected and its target has been identified,
`SwitchAudioSource -u 'CURRENT_UID' -t output` can select that current route.
This command does not discover or initiate a new receiver connection.

If the receiver is absent, check network reachability and refresh the Sound
pane once. If it remains absent or the GUI is inaccessible, report that specific
blocker and ask for the local selection; do not repeatedly reset Bluetooth or
restart shared macOS services.

## Volume and audible verification

For YouTube on the Epson, `cabin-projector youtube 'URL'` sets the verified
AMBEO output to **50%** once at startup. A requested level takes precedence.
Keep manual changes during playback. Use `--check` for read-only verification.

Volume applies to the current default output. Verify the route first. For an
agreed test, 30% was used successfully:

```bash
osascript -e 'set volume output volume 30 without output muted'
afplay -v 0.4 /System/Library/Sounds/Glass.aiff
```

Announce the test before playing it. Ask whether it came from the **physical
Sennheiser**, rather than just whether a chime was heard. A selected device,
successful playback process, or Spotify's `playing` state does not prove sound
reached the speaker. Allow for AirPlay buffering before judging the result.

System alerts have a separate volume. During setup, `alert volume` was zero
while media playback volume was nonzero. If the user wants alerts restored,
set an appropriate alert level and test separately:

```bash
osascript -e 'set volume alert volume 30' -e 'beep 1'
```

An attended OpenClaw test verified a temporary volume change from 63% to 5%
for ten seconds and restoration to 63%. Independent polling measured a
10.1-second hold with the AirPlay output unchanged and no fallback intervention.
For temporary adjustments, capture the current level each time, perform the
change/wait/restore in one bounded execution with restoration cleanup, and
verify the final level. The 63% value is test history, not a default volume.

Do not change alert preferences merely to fix media playback. Check app/player
mute and app-specific output only after confirming the system test. For Spotify
music requests, follow the `spotify-speakers` skill; direct Spotify Connect to
this receiver has not been validated. Leave unrelated rooms and outputs alone.

## AirPlay selected but silent

On December 31, 2026, reconnecting AirPlay alone left every app silent.
During a spoken test the AMBEO switched from `airplay` to `hdmiarc` within
three seconds, stayed in ECO and reported no decoded audio. Both ends
were unmuted at 55%. **One normal soundbar restart followed by AirPlay
reconnection restored audible playback.** The underlying cause is unknown.

1. Verify **Living Room speaker** as above. Check the Mac and AMBEO
   volume, mute and source. With the Epson as main display, use
   `cabin-projector audio --check` with Sound Settings open. If the route
   dropped, use `cabin-projector audio` to reconnect it first.
2. Observe the AMBEO **during** several seconds of real playback. Use
   existing media or an agreed, announced speech test. A short chime can
   miss the dropout. HDMI or ECO while idle is inconclusive. If just one
   app is silent, check that player's mute and output first.
3. If the fault persists and the user has authorized a restart, wait for
   playback to stop. Check that the soundbar is idle and no firmware update
   is running. Choose **System → Restart Soundbar** once in the AMBEO
   controls. Leave Reset, network settings, calibration, Mac services and
   projector power alone. Never restart automatically during routine setup.
4. Wait for the AMBEO to come back online and advertise AirPlay again.
   The Mini may temporarily fall back to its own speakers. With the Epson
   as main display, run `cabin-projector audio` then
   `cabin-projector audio --check`. Otherwise use
   [Sound Settings](#select-the-receiver). Preserve volume and mute.
5. Verify again during playback. In the successful test the source stayed
   on `airplay`, ECO cleared, playback reached `playing` and the decoder
   reported two-channel PCM at 48 kHz. The listener confirmed speech from
   the soundbar. This Mini had no audio input for an acoustic check.
   If still silent, report the observed state and stop after one restart.

For the agreed speech test, confirm the route and a comfortable volume
first. The following plays about ten seconds at reduced gain and leaves
the system volume alone.

```bash
(
  test_dir=$(mktemp -d) || exit 1
  trap 'rm -f "$test_dir/check.aiff" && rmdir "$test_dir"' EXIT
  say -r 145 -o "$test_dir/check.aiff" \
    'This is a sound check from the Mac mini. Testing the living room soundbar. One, two, three. End of sound check.' &&
    [ "$(SwitchAudioSource -c -t output)" = AirPlay ] &&
    afplay -v 0.55 "$test_dir/check.aiff"
)
```

### Receiver checks from the Mini

Resolve the verified AirPlay service's current local host. Use the Mini's
logged-in Terminal if a direct process reports `No route to host`. In this
incident the desktop could reach the same AMBEO. Keep requests bounded
and extract only the fields below. Never log raw discovery or media data.

On firmware 1.0.138 the local web interface used HTTP GET on port 80 with
`/api/getData?path=<URL-encoded path>&roles=%40all`. Read inside `value`.

| Path | Field |
|---|---|
| `popcorn:inputChange/selected` | `popcornInputId` |
| `settings:/mediaPlayer/mute` and `player:volume` | `bool_` and `i32_` respectively |
| `powermanager:target` and `uipopcorn:ecoModeState` | `powerTarget.target` and `bool_` |
| `player:player/data/value` | `playLogicData.state` |
| `imx8af:decoderAudioFormat` | `imx8AfAudioFormat` fields `codec`, `channels`, `sampleRate` |
| `firmwareupdate:updateStatus` | `firmwareUpdateStatus.state` must be `idle` before restart |

For the authorized restart in step 3, the verified action path was
`ui:/settings/system/settings/restart` (both `settings` segments matter).
First read it with `getData` and require that exact path, type `action`
and title `Restart Soundbar`. If they match, the programmatic equivalent
of the UI step is one GET to `/api/setData` with URL-encoded parameters
`path` as above, `role=activate` and `value={"type":"bool_","bool_":true}`.
Use only one method. The power target changed to `reboot`, the interface
briefly timed out and then returned `online`. A timeout is no reason to
resend the action. Recheck status and continue at step 4.

## Troubleshooting and scope limits

- A direct `blueutil --power` query reported `0` while `system_profiler` and
  Bluetooth Settings showed Bluetooth on. Direct power-on/inquiry hung or timed
  out. Use the parent skill's GUI-session workaround for authorized Bluetooth
  work; do not treat that false reading as a reason to toggle the radio.
- Bluetooth pairing and CoreAudio registration succeeded but did not establish
  reliable sound. Prefer the known working AirPlay route rather than repeating
  pairing or factory resets. No soundbar power cycle was confirmed in this setup.
- For [silent AirPlay](#airplay-selected-but-silent), check the AMBEO during
  playback. Preserve pairings, Wi-Fi enrollment and the Mac's audio service.
- Preserve the audio-only AirPlay route while video goes to the Epson. Do not
  enable screen mirroring as an audio workaround. Projector lip-sync remains
  untested; the owner only checked latency over VNC with the Epson disconnected.
- Keep automatic AMBEO selection tied to requested projector startup or playback.
  Leave goodnight, away and other background routines alone.
