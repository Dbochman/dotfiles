# Cabin audio and projection

## Projector playback

Use **AMBEO AirPlay** by default for every OpenClaw start or resume on
the Epson, including Netflix. Honor an explicit audio override. Follow the
[projector audio steps](../docs/cabin-projector.md#soundbar-for-netflix-and-other-projector-playback)
even if the projector is already on. A normal start prepares AMBEO. When
already on, run `cabin-projector audio` before playback to reuse or
reconnect the verified receiver without changing
volume, mute or position. Verify the route with `cabin-projector audio --check`
afterward. A new YouTube start performs both checks itself.

Playback includes [Epson startup](../docs/cabin-projector.md#start-the-epson).
Skip Power if already on. For eligible power-on or playback requests with
unknown power use `cabin-projector on --allow-camera`. The Mini checks
Wi-Fi, checks the Kitchen lens if needed and tries one guarded IR wake if
power remains ambiguous. Omit `--allow-camera` for an opt-out or an
ineligible request. Offer to play something if no title was given.

For [shutdown](../docs/cabin-projector.md#turn-off-the-epson) use
`cabin-projector off`. It stops sound at the player and closes the
identified playback tab before shutting down. Add `--keep-open` to pause
without closing, and `--camera-after-shutdown` only for Dylan's verified
direct requests without a camera opt-out. Confirm the media and power
results separately. Explicit power-only requests use the bare power
commands and leave the player and Mac audio alone.

## YouTube playback

For a [new YouTube video](../docs/cabin-projector.md#play-youtube-on-the-epson-and-ambeo)
let `cabin-projector on` prepare the soundbar during warm-up.
Keep the soundbar selected between videos.
`cabin-projector youtube 'URL'` uses the signed-in Firefox
YouTube Premium session and starts the AMBEO at **50%** over AirPlay. Pass
`--volume N` to override it. On resume run `cabin-projector audio` and
use `cabin-projector youtube 'URL' --check` to inspect without changes. The
AirPlay receiver now advertises **Living Room speaker**. Verify manufacturer
Sennheiser and model AMBEO Soundbar Mini before selecting it.

The viewer confirmed full-screen picture on the Epson and audio from the
soundbar together. Precise dialogue sync still needs a separate check.

## Working setup — December 4, 2026

- **Source:** Cabin Mac Mini, streaming Netflix, YouTube, and music.
- **Audio:** Sennheiser AMBEO Soundbar Mini, powered near the projection wall
  and enrolled on Wi-Fi. For Mac video/system audio, the verified route is
  **Mac Mini → AirPlay → AMBEO**, with no audio cable to the Mac or projector.
- **Group music:** Google Home speaker group **Great room**, set up for the
  AMBEO, Cabin **Kitchen speaker** (Nest Audio), and **Bedroom speaker** (Nest
  Mini), with bedroom membership subsequently reported by the owner. Select
  **Great room** in Spotify's device picker for Google Cast group playback. This is separate from
  the Mac's single-speaker AirPlay output and needs no Airfoil or custom bridge.
- **Picture:** Epson PowerLite 1795F, retained because the owner is happy with
  its picture. Projection is directly onto a wall, approximately **120 inches
  wide** (about 138 inches diagonal at 16:9), from roughly 12–13 feet, with mixed
  ambient light. A projector upgrade is deferred.

The owner confirmed audible output after switching from Bluetooth to AirPlay.
Latency looked good over VNC, but the projector was disconnected. Check lip-sync
again with the Epson attached before claiming the complete movie setup is verified.

An attended OpenClaw control test also passed: the agent lowered the current
AirPlay output from 63% to 5% for ten seconds, then restored 63%. Independent
polling observed a 10.1-second hold, the same output UID throughout, and no
supervisor restoration fallback. This verifies volume control on the active
route, not automatic receiver discovery or reconnection after reboot.

## Great room music and member volume

The owner created **Great room** in Google Home. Initial Spotify playback seemed
to reach only the AMBEO. Raising the other devices' **individual volumes in the
Google Home group controls** resolved it, and the owner confirmed playback worked
across the intended speakers. Do not infer that a playing group means every
member is audible, or that adjusting the group level sets each member equally.

The owner then added **Bedroom speaker** to the same group. The current intended
membership is all three devices; audible bedroom playback has not yet been
confirmed separately.

For a silent member, check the selected Spotify destination, group membership,
and that member's mute/volume before recreating the group or changing protocols.
Adjust only the requested speakers to suitable levels; there is no established
default group or member volume. Ask for an audible check at each speaker.

Both the group and Kitchen speaker were visible through native mDNS discovery.
However, `catt scan` found no devices in the agent session, and direct Cast status
requests failed (`No route to host`/timeout). Group membership was not read back
programmatically. These failures did not mean playback was broken: the owner's
Google Home volume adjustment succeeded. OpenClaw's direct group playback,
per-member volume, and stop controls remain unverified; only the single-output
AirPlay volume test above was automated successfully.

## OpenClaw control

Use the `bluetooth` skill's
[Cabin AirPlay reference](skills/bluetooth/references/cabin-airplay.md) for output
selection, volume, and bounded troubleshooting. The `spotify-speakers` skill
handles **Great room** music and routes individual Mac-to-AMBEO audio requests
to the AirPlay reference; playback controls remain specific to the source app.

On this setup, Sound Settings listed two entries for the same physical speaker:

| Entry | Transport | Result during setup |
|---|---|---|
| AMBEO Soundbar Mini | AirPlay | Selected and audible playback confirmed |
| Soundbar (initially AMBEO Soundbar Mini) | Bluetooth | Paired/connected, but playback became silent |

The cause of the Bluetooth silence was not established. The Smart Control phone
app crashed during setup, but Wi-Fi enrollment had succeeded. The app is not
required for everyday AirPlay playback. Completion of room calibration and
firmware updates has not been confirmed.

Do not hardcode the observed CoreAudio numeric ID or AirPlay UID: discover the
receiver by name and transport in the GUI, then read the current output. Avoid
changing the working route during a documentation or read-only status request.

## AirPlay connected but silent

On December 31, 2026, the Mac passed its route check while the AMBEO
dropped back to HDMI within three seconds of starting speech. Reconnecting
alone failed. One **Restart Soundbar** followed by `cabin-projector audio`
restored stereo playback, confirmed by the listener. Volume stayed at 55%.
Use the [attended recovery steps](skills/bluetooth/references/cabin-airplay.md#airplay-selected-but-silent)
to check the receiver during playback and distinguish this failure from a
muted app or an idle speaker.

## Remaining checks

- Test dialogue in Netflix and YouTube against the actual
  projected picture; VNC timing is not a substitute.
- Complete room calibration and check firmware when Smart Control is usable.
- Long-term AirPlay reconnection after sleep/reboot and direct Spotify Connect
  control of the individual AMBEO have not been verified. Direct OpenClaw Cast
  group/member controls also need verification. Keep reconnection tied to
  projector startup or playback requests. This setup has no background reconnect or power job.

## Manufacturer references

- [AMBEO Mini quick guide](https://cdn.sennheiser-hearing.com/product-documents/product-downloads/ambeo-soundbar-mini-refurbished/Quick%20Guide%20AMBEO%20Soundbar%20Mini/Quick_Guide_AMBEO_Soundbar_Mini.pdf)
- [Apple AirPlay audio instructions](https://support.apple.com/en-uz/105068)
- [Google Home speaker groups](https://support.google.com/assistant/answer/9210727?hl=en)
- [Epson 1795F specifications](https://files.support.epson.com/docid/cpd5/cpd52766.pdf)
