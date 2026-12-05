---
name: spotify-speakers
description: Play music via Spotify and control Google Home speakers. Use when asked to play music, songs, artists, playlists, podcasts, or control speakers/volume/audio.
allowed-tools: Bash(spogo:*) Bash(catt:*) Bash(samsung-tv-spotify:*)
metadata: {"openclaw":{"emoji":"M","requires":{"bins":["spogo","catt"]}}}
---

# Spotify & Speaker Control

Control Spotify playback via `spogo` and Google Home speakers via `catt`.

## Cabin AMBEO Mini

The Cabin's **Sennheiser AMBEO Soundbar Mini** uses the Mac Mini's verified
**AirPlay output**. For Netflix, YouTube, or Spotify playing locally on the Mac,
read the [Bluetooth/audio skill's AirPlay reference](../bluetooth/references/cabin-airplay.md)
to select and verify that route, then control the requested app's playback.
Spotify Connect alone does not route browser or system audio.

AirPlay playback was confirmed December 4, 2026; direct AMBEO Spotify Connect
and Chromecast/`catt` control have not been tested. Do not assume the existing
Google speaker commands or `spogo device set` provide verified soundbar control.

## Spotify Commands (spogo)

### Playback
```bash
spogo status                       # what's playing now
spogo play                         # resume playback
spogo pause                        # pause
spogo next                         # skip track
spogo prev                         # previous track
spogo volume 50                    # set volume (0-100)
spogo shuffle on                   # enable shuffle
spogo repeat track                 # repeat modes: off, context, track
```

### Search and play
```bash
spogo search track "bohemian rhapsody"    # search for a track
spogo play spotify:track:<id>             # play a specific track by URI
spogo search artist "miles davis"         # search artists
spogo search playlist "chill vibes"       # search playlists
spogo play spotify:playlist:<id>          # play a playlist by URI
```

### Devices

For the **Crosstown Frame TV** (Spotify Connect name **TV**), use `samsung-tv-spotify play URI`, `pause`,
`resume`, or `status [TRACK_URI]`; see the [TV control notes](../samsung-tv/references/apps.md#spotify).
That helper uses a tested isolated client with explicit device targeting.
Homebrew `spogo` 0.1.0 remains unchanged and must not be used to target TV
playback: its Connect path ignores `--device`. Read-only search and metadata
through `spogo` remain usable.

For TV power/off requests, also read the `samsung-tv` skill: the owner's
preferred off behavior is pause playback, then native screen-off to preserve
network control. Screen-off alone does not stop Spotify. Ordinary Google Home
off bypasses that path. The normal TV power-on helper now uses the Crosstown
RM4 Pro's tested discrete infrared ON command, with Ethernet wake available;
verify power-on before starting playback. Long standby reliability is unproven.

```bash
spogo device list                  # list Spotify Connect devices
spogo device set "Kitchen speaker" # transfer playback to a device
```

### Queue
```bash
spogo queue show                   # show upcoming tracks
spogo queue add spotify:track:<id> # add track to queue
```

## Speaker Commands (catt)

### Available speakers (Cabin — Philly)
- **Kitchen speaker** — Nest Audio (192.168.1.66)
- **Bedroom speaker** — Nest Mini (192.168.1.163)

These speakers are at the **Cabin (Philly)** only. For Crosstown (Boston) speakers, use the `google-speakers` skill.

### Control
```bash
catt -d "Kitchen speaker" volume 50       # set volume (0-100)
catt -d "Kitchen speaker" stop            # stop playback
catt -d "Kitchen speaker" pause           # pause
catt -d "Kitchen speaker" play            # resume
catt -d "Kitchen speaker" status          # what's playing
catt -d "Bedroom speaker" volume 30       # control other speaker
catt scan                                 # discover speakers
```

### Cast audio
```bash
catt -d "Kitchen speaker" cast <url>      # cast an audio URL
catt -d "Kitchen speaker" cast_site <url> # cast a website
```

## Common Workflows

### "Play jazz in the kitchen"
1. Search: `spogo search playlist "jazz"`
2. Play: `spogo play spotify:playlist:<id>`
3. Transfer: `spogo device set "Kitchen speaker"`

### "Play something chill on all speakers"
Note: Google Home speakers appear as Spotify Connect devices only when actively playing. Start playback on one device first, then the others may appear.

### "What's playing?"
```bash
spogo status
```

### "Turn it down"
```bash
spogo volume 30
```

## Notes

- Spotify requires Premium for most playback features
- Speaker names must be quoted in catt commands
- If speakers don't show in `spogo device list`, they may need to be actively playing first
- Use `spogo --json` for machine-readable output when parsing results
- Always check `spogo status` before trying to control playback to see if anything is active
