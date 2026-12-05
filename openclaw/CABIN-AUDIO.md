# Cabin audio and projection

## Working setup — December 4, 2026

- **Source:** Cabin Mac Mini, streaming Netflix, YouTube, and music.
- **Audio:** Sennheiser AMBEO Soundbar Mini, powered near the projection wall
  and enrolled on Wi-Fi. The verified route is **Mac Mini → AirPlay → AMBEO**,
  with no audio cable to the Mac or projector.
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

## OpenClaw control

Use the `bluetooth` skill's
[Cabin AirPlay reference](skills/bluetooth/references/cabin-airplay.md) for output
selection, volume, and bounded troubleshooting. The `spotify-speakers` skill
routes soundbar requests there; playback controls remain specific to the source app.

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

## Remaining checks

- Connect the Epson and test dialogue in Netflix and YouTube against the actual
  projected picture; VNC timing is not a substitute.
- Complete room calibration and check firmware when Smart Control is usable.
- Long-term AirPlay reconnection after sleep/reboot and direct Spotify Connect
  control have not been verified. Do not add automatic reconnect or power routines
  based solely on this attended setup.

## Manufacturer references

- [AMBEO Mini quick guide](https://cdn.sennheiser-hearing.com/product-documents/product-downloads/ambeo-soundbar-mini-refurbished/Quick%20Guide%20AMBEO%20Soundbar%20Mini/Quick_Guide_AMBEO_Soundbar_Mini.pdf)
- [Apple AirPlay audio instructions](https://support.apple.com/en-uz/105068)
- [Epson 1795F specifications](https://files.support.epson.com/docid/cpd5/cpd52766.pdf)
