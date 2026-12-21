---
name: samsung-tv
description: Control the Crosstown Samsung Frame TV, resolve and play YouTube videos, Netflix, Apple TV, HBO Max and Peacock content, Spotify, and Twitch channels in their native apps, and operate remote keys, volume, inputs, power, and Art Mode.
allowed-tools: Bash(samsung-tv:*), Bash(samsung-tv-dev:*), Bash(samsung-tv-spotify:*), Bash(python3:*), Bash(websearch:*)
metadata: {"openclaw":{"emoji":"T","requires":{"bins":["samsung-tv","samsung-tv-dev"]}}}
---

# Crosstown Samsung Frame

Use `samsung-tv-dev` for installed-app discovery, app launches, content links,
browser navigation, focused-app inspection, and LAN wake. It runs through SSH on the **Crosstown MacBook,
`dylans-macbook-pro`**. Its TV-facing IPv4 address is discovered from the
current local route/interface; do not bind to a remembered DHCP address.
The TV uses Ethernet at `192.168.165.172`, MAC `B0:99:D7:36:26:2B`, model
QN65LS03BAFXZA, firmware 1720.7 / Tizen 6.5. Its old Wi-Fi address/MAC are no
longer the control or wake target.
`dylans-mac` is a different Mac, not this developer host.
The owner renamed the device to **TV** on 2026-10-25; use that name for Google
Home requests and Spotify Connect. Local remote commands accept `TV`, `frame`,
or `crosstown`; the saved pairing token retains its original identity so the
rename does not require another approval. The Spotify helper requires a unique,
unrestricted device named exactly `TV` with device type `TV`.

Use the existing `samsung-tv` CLI for remote buttons, volume, power and
Art Mode. **All TV-LAN traffic goes through the always-on Crosstown MacBook**:
`samsung-tv` creates temporary SSH forwards for REST/status and WebSockets,
while `samsung-tv-dev` runs its LAN operations there directly. Credentials stay
on the Mini; the forwards close when the command finishes. No developer-shell
session is needed for ordinary remote controls. Do not use the Mini's direct
subnet route or `dylans-mac` as a fallback: that route depends on a workstation
that can go offline. If SSH to `dylans-macbook-pro` fails, report that transport
failure rather than concluding the TV is off or needs an approval prompt.

## Choose the operation

- **Find content by title:** read [title lookup](references/lookup.md). Search for
  candidate provider links, then use `scripts/content_lookup.py` to check YouTube
  title/channel metadata or resolve Netflix's actual season/episode IDs. The
  lookup is read-only; send the resolved link to the playback helper only for a
  play request. Clarify meaningful ambiguity instead of selecting the first hit.
- **Open an app:** discover its exact installed ID, then launch it. App IDs from
  Samsung's store, Tizen and the native player can differ. Do not guess IDs or
  fuzzy-select the first ambiguous match.
- **Play a YouTube video:** use `youtube` below. It targets the YouTube TV app,
  not the Internet browser. Accept the user's link/ID, or find the intended
  public video with available search tools. Clarify ambiguous titles.
- **Play content in another app:** read [content routing](references/content.md).
  For Prime Video, Apple TV, HBO Max, Peacock, Spotify, Crunchyroll or Twitch,
  consult the [installed-app survey](references/apps.md) for real app IDs,
  lookup options and the distinction between inspected and verified routes.
  Discover its link handlers and submit an appropriate link to that explicit app.
  App launch does not establish content selection, autoplay, or subscription access.
- **Play Netflix content:** use `netflix` with an exact content ID or Netflix
  watch/title link. It gracefully restarts Netflix to deliver the request;
  this briefly interrupts current Netflix playback. The normal SDK account
  suffices. Read [content routing](references/content.md) for episode resolution
  and verification. Use ordinary `launch` when only opening the app is wanted.
- **Open/play Apple TV content:** use `apple-tv URL` for details or
  `apple-tv-play URL` for playback. Resolve the exact movie/show/episode link;
  these native requests work without restarting the app. Read
  [Apple TV routing](references/apps.md#apple-tv) for lookup and verification.
- **Open/play HBO Max content:** use `max-show ID_OR_URL`, `max-play ID_OR_URL`,
  or `max-search TITLE`. Resolve the exact video for an episode request. These
  commands gracefully restart HBO Max; see [Max routing](references/apps.md#hbo-max).
- **Open/play Peacock content:** use `peacock-episode ID_OR_URL` for episode
  details or `peacock-play ID_OR_URL` for that episode's playback; `peacock-show`
  opens a series and `peacock-search` accepts title text. Commands gracefully
  restart Peacock. Read [Peacock routing](references/apps.md#peacock) for ID
  resolution and the current verification limits.
- **Open Prime Video content:** use `prime-video GTI` with the exact provider
  episode/movie GTI. Read [Prime routing](references/apps.md#prime-video).
  This opens content; inspect the page before choosing its Play button.
- **Play Spotify on the TV:** use `samsung-tv-spotify play URI`, `pause`,
  `resume`, or `status [TRACK_URI]`. Read [Spotify control](references/apps.md#spotify)
  for title lookup and the isolated client. Do not use Homebrew `spogo` for TV
  playback; it does not reliably honor the selected device.
- **Open a Twitch channel:** use `twitch` with its channel login or exact HTTPS
  channel link. It gracefully restarts Twitch to consume the link, briefly
  interrupting current Twitch playback. Live channels can autoplay; offline
  channels show their page. Use ordinary `launch` just to open the app.
  Read [app validation](references/apps.md) for evidence and limitations.
  VOD links are not yet supported by this command.
- **Open a web page:** use `open` only when a browser is wanted. Never silently
  substitute browser playback for an app request.
- **Pause, volume, input, Art Mode:** use the remote operations below.

A user's request to open/play/control content authorizes that ordinary action;
perform it without an extra confirmation. Stop for login, purchases, ambiguous
content selection, or a new on-screen authorization that needs the owner.

## RM4 Pro moved to the cabin on December 21, 2026

The cabin Epson now uses this bridge via `cabin-projector`. Expect Crosstown
IR discovery to fail while the bridge is away. Use the usual verified power
helper and let it fall back to network wake. Never redirect Samsung commands
to the cabin or reset the bridge to repair Samsung wake.

## Before opening or playing content

1. Run `samsung-tv power frame on` and require `power_on_verified: true`
   before launching an app or capturing its UI. Already-on is a passive REST
   check. `pictureoff` restores the display through the SDK and verifies REST
   `on`, without WoL or a power toggle. Standby or unreachable first uses the
   RM4 Pro's discrete IR ON through Crosstown, then verifies REST power. If
   needed, the helper falls back to LAN wake and a remote connection that
   rechecks power before sending at most one power key in confirmed standby.
   Unknown state never authorizes a blind toggle.
   Allow the helper's bounded 90-second readiness wait after LAN wake; a cold
   boot can expose the developer port before REST and remote control are ready.
   Failure means stop and report the specific obstacle, not "Netflix is open."
2. Launch the requested app, then capture and inspect its current UI. An app
   launch acknowledgment or focused PID can exist while the panel is off.
3. For a requested profile, inspect the chooser or account UI and select that
   exact profile before submitting content. Do not assume the previous profile,
   infer it from playback, or blindly press Enter. If the home screen is visible,
   use observed navigation to its profile switcher, then verify the selection.

Title lookup can run independently, but power-on, app launch, capture, profile
selection and playback must follow their dependencies in that order.

## App and content commands

```sh
samsung-tv status                         # REST power/reachability; no WS wake
samsung-tv-dev status                     # Developer connection/capabilities
samsung-tv-dev foreground                 # Focused app; not pixels, menus, or playback
samsung-tv-dev screenshot --output /tmp/frame-UNIQUE.png # New private local PNG
samsung-tv-dev apps YouTube                # Filter installed names/IDs
samsung-tv-dev apps                        # Full installed catalog when needed
samsung-tv-dev app-info 9Ur5IzDKqV.TizenYouTube
samsung-tv-dev launch 9Ur5IzDKqV.TizenYouTube
samsung-tv-dev app-state com.samsung.tv.cobalt-yt
samsung-tv-dev youtube 'https://www.youtube.com/watch?v=VIDEO_ID'
samsung-tv-dev youtube-state VIDEO_ID      # Read player-reported state; not screen proof
samsung-tv-dev netflix 'https://www.netflix.com/watch/80094030' # Example: Our Planet S1E3
samsung-tv-dev twitch 'https://www.twitch.tv/bobross'
samsung-tv-dev apple-tv 'https://tv.apple.com/episode/umc.cmc.23qox5n6larygqgg6u74fvyj'
samsung-tv-dev apple-tv-play 'https://tv.apple.com/episode/umc.cmc.23qox5n6larygqgg6u74fvyj'
samsung-tv-dev max-search 'The Last of Us'
samsung-tv-dev max-show '93ba22b1-833e-47ba-ae94-8ee7b9eefa9a'
samsung-tv-dev max-play 'https://play.hbomax.com/video/watch/dae9e532-3714-4f2e-b758-fb9a13def902'
samsung-tv-dev peacock-search 'The Office'
samsung-tv-dev peacock-episode '58fabbf4-9291-3575-bcdc-bd25eee192c8'
samsung-tv-dev peacock-play '58fabbf4-9291-3575-bcdc-bd25eee192c8'
samsung-tv-dev browser                    # Launch Internet, retain current page
samsung-tv-dev open 'https://example.com/' # Navigate Internet
samsung-tv-dev launch APP_ID --url 'CONTENT_URI'
```

Replace placeholders; always quote links. `youtube` accepts ordinary watch,
short, shorts, live and embed links or an 11-character ID; `t`/`start` offsets
are supported. It uses local DIAL discovery and YouTube's playback-control API,
keeps session values in memory, and has no browser fallback. The generic
`launch --url` path is useful for apps that handle Tizen `view` URIs; it did
**not** select the video in our YouTube test. Use the dedicated command there.

`netflix` accepts numeric content IDs or exact `netflix.com` / `www.netflix.com`
HTTPS watch/title links. Query parameters are not forwarded. Use an episode's
watch ID for an exact episode; a series title ID leaves episode choice to Netflix.
Netflix controls saved progress, profile selection and entitlement. Do not call
`netflix` to check status: each call can restart the app and change playback.
An accepted request remains separate from observed playback.

## Remote, power and Art Mode

```sh
samsung-tv-dev wake                       # Ethernet WoL from Crosstown Mac; packet only
samsung-tv-dev ir-wake                    # RM4 Pro discrete ON; transmission only
samsung-tv power frame on                 # Verified power-on; safe already-on check
samsung-tv screen frame off               # Black screen, network stays running; audio unchanged
samsung-tv screen frame status            # Native display state through SDK
samsung-tv power frame off                # Actual standby; use the normal on helper to wake
samsung-tv key frame KEY_PLAY
samsung-tv key frame KEY_PAUSE
samsung-tv key frame KEY_STOP
samsung-tv key frame KEY_RETURN
samsung-tv key frame KEY_HOME
samsung-tv key frame KEY_ENTER
samsung-tv key frame KEY_UP               # Also DOWN / LEFT / RIGHT
samsung-tv keys frame LEFT ENTER          # Short observed batch, one WS connection
samsung-tv key frame KEY_HDMI1
samsung-tv volume frame up                # Or down / signed number of presses
samsung-tv mute frame                     # Toggle, not an absolute mute setting
samsung-tv art frame                      # Read Art Mode (opens WS)
samsung-tv art frame on                   # Or off
samsung-tv art frame list
samsung-tv art frame select ART_ID
```

The owner's preferred ordinary **off/sleep** result is a black screen with
network control available. Pause active playback first (for Spotify, use
`samsung-tv-spotify pause` and check its result; otherwise use the app's pause
control and verify where supported), then `samsung-tv screen frame off`.
The screen command alone leaves audio unchanged: do not claim silence from
display-state readback. If pausing cannot be verified, report that limitation.
For an explicit screen-only request, leave playback alone. Do not open a remote
WebSocket or send more navigation keys after blanking, since these can relight
the panel. Use REST `samsung-tv status` for subsequent reachability checks.
If screen-off fails, report failure without falling back to a power toggle.
Use `power frame off` only when actual standby/power-off is specifically wanted.

This is picture-off while the TV remains running, not low-power standby.
On 2026-10-26 the owner confirmed black, REST reported `pictureoff`, and both
REST and SDK remained available after 4.5 minutes without diagnostic traffic.
The normal `power frame on` helper restored the picture without the remote.
Overnight endurance is not yet verified. Ordinary Google Home voice/app off
still follows Samsung's power path and bypasses this workaround; do not claim
it was changed or that Google Home can recover an unreachable TV.

Volume numbers count key presses; they are not an absolute volume level.
`keys` accepts 1–16 navigation/transport keys, closes its connection, and never
retries a partially sent batch. Inspect the screen before resuming after failure.
Avoid unbounded or blind key sequences. `mute` is a toggle: do not claim a known
muted state when the starting state is unknown. `wake` sends a packet only;
use `power frame on` for ordinary wake requests and to recover from unsuccessful
WoL. Do not stop at failed WoL and ask the owner to use a remote when the verified
remote fallback remains available. Do not send WoL from the Mini and assume it
crossed Tailscale.

For ordinary power/playback requests, if the complete `power frame on` command
finishes with `power_on_verified: false` and `power: unknown` while Crosstown SSH
works, report that the TV stayed unreachable after the wake attempt and any
requested playback has not started. This does not
establish a pairing problem; do not trigger pairing or repeat wake/toggle loops.
Ask for remote power-on once. When the owner confirms it is on, rerun the normal
power check and continue the original playback request after verification.

The normal `power frame on` helper now tries the attended-tested RM4 Pro
**discrete ON** command when the TV is in standby or unreachable, then checks
REST power before continuing. An already-on TV sends nothing; `pictureoff`
still uses native display-on. If IR is unavailable or does not restore the TV,
the bounded LAN wake/verified remote path remains available. Neither an IR
acknowledgment nor a WoL packet alone confirms power-on.

The RM4 Pro is identified by MAC `EC:0B:AE:8C:38:AF` and model/type, with
local control unlocked. Its IP is discovered on the current Crosstown LAN
for every IR request; do not use a remembered IP. **Samsung IR requests run through `dylans-macbook-pro`**,
using its isolated BroadLink environment. Do not send Samsung IR directly from the Mini,
learn a toggle as a wake command, reset the bridge, or re-pair the TV to fix wake.
On October 26, Ethernet wake passed a short test; RM4 discrete ON restored the
picture in two seconds and did not switch off an already-on TV. The owner
confirmed the picture. A later integrated on test succeeded using both IR and
the network/remote fallback; do not promise a two-second wake every time.
Long standby/overnight reliability has not been tested.

A subsequent DHCP change moved the Mac and RM4 and broke the old fixed-address
wake path. Wake broadcasts, SDK callbacks and screenshot callbacks now use the
Mac's current LAN address; IR discovery selects the known bridge by identity.
The owner subsequently configured AmpliFi DHCP leases for TV Ethernet `.172`,
RM4 `.162`, and Mac `.164` (all `192.168.165.*`), and updated the TV's Developer
Mode host to `192.168.165.164`. SDB connection and native Spotify launch then
succeeded. Keep these reservations; dynamic discovery remains in use.
The TV's Developer Mode host address is separate: if its TCP port is reachable
but SDB rejects connection after the Mac moves, check that configured host IP.
IR wake does not require SDB. Do not describe an SDB failure as an offline IR
bridge, or claim playback started from power-on alone.

Before Ethernet and IR were added, standby wake was intermittent. Power On with Mobile and IP
Remote were both enabled during investigation; a later three-minute standby test
woke successfully in 27 seconds, but longer standby reliability is unproven.
Do not routinely toggle these settings as a fix. Google acknowledged a power-on
request during an earlier failed state without waking the TV. On October 26,
both Assistant and the owner's Google Home iOS app reported TV unavailable;
neither woke it. A cloud acknowledgment does not establish success or a verified fallback. Detailed evidence is in
`/Users/dbochman/dotfiles/docs/samsung-tv-developer-control.md`, section
"Unresolved standby wake failure".

A WebSocket connection can light the panel/show a notification; use REST status
for passive checks. Stop after a connection timeout or prompt rather than repeatedly
triggering approval dialogs or toggles.

After a transport change or revoked TV approval, use `samsung-tv pair frame`
only with the owner present and authorizing the connection. It opens one request,
waits up to 60 seconds for approval, saves the token on the Mini, and sends no
keys. Do not repeatedly run navigation commands to get paired. Ordinary commands
keep their short handshake timeout; pairing is not an automatic retry. Inform
the owner when a single pairing request is waiting and stop if it fails.

For an owner-requested **full TV restart**, use the maintainer procedure in
`/Users/dbochman/dotfiles/docs/samsung-tv-developer-control.md`, section
"Full remote restart (maintainer operation)". A full remote restart was verified
through Tizen's vendor API; ordinary off/on is not reboot proof, and there is no
`samsung-tv-dev reboot` command. The procedure gates dispatch on completed
temporary-root cleanup and verifies a changed boot ID. Do not substitute a
forced reboot or run the raw reboot request inside a live root probe.

Current privacy state and remaining checks are summarized in
`/Users/dbochman/dotfiles/docs/samsung-tv-privacy-catalogue.md`. On October 26,
the owner authorized a controlled restoration of 16 Bixby/shared voice and
AOV/far-field app records and removal of three voice stop markers to test wake
reliability. After the first test failed, voice recognition and assistant
prelaunch were also restored to their recorded original true values. Alexa,
advertising and TV Plus remain disabled; AOV mode was not changed. Do not reapply the older voice-disable batch during this trial.
An inactive voice service or AOV gate's exit 123 is not a reason to change
additional settings for ordinary playback. The runbook records the trial and
its separate inverse. Both ten-minute trials (services alone, then services
plus original voice preferences) failed Google and LAN wake. Do not describe
the restoration as a fix or repeat it as a routine playback recovery.

## Verification and recovery

The helper distinguishes `launch_acknowledged`, `uri_submitted`,
`playback_request_accepted`, and `playback_verified`. A running process is not
proof of foreground display or playback. Confirm actual playback through reliable
player state when available, or ask what the owner sees. Otherwise report the
request as sent/accepted, not “now playing.” Avoid resending a successful playback
request just to check status; that restarts the video.

Use `foreground` after an app launch to identify the focused window's application.
It checks focus before and after PID-to-app mapping; unstable or unmapped focus
does not verify an app. `foreground_verified` confirms that mapping only, not
the current page, selected profile, highlighted control, panel power, or playback.
Do not claim to see Netflix's home screen or chooser from a focused Netflix PID.

For visual navigation, use `screenshot --output NEW_LOCAL_PNG`, then inspect that
file with the available image-viewing tool. The owner authorized temporary root
for this purpose. The helper uses the reviewed archive-launcher route, captures
the focused application's surface, transfers only that image, and removes its
TV staging. It checks root identity, focus stability, source hashes and cleanup.
No kernel-memory exploit, UEP change, or persistent root daemon is involved.
Netflix screenshots were visually verified on 2026-10-24, including readable
menus and selection highlighting. Prefer capture → a small number of purposeful
remote keys → fresh capture. Do not treat the image as a live stream, a complete
composite of system overlays, or proof that protected video is playing. Store
screenshots outside Git and avoid capturing login/payment details unnecessarily.
Settings menus can close while capture runs. If the menu has closed or focus
has changed, reopen and inspect it before sending another toggle; a successful
key-send result does not verify a setting changed.

If capture fails, read its actual error and check REST power. A standby/no-focus
failure does not establish that screenshots are unavailable. When the helper
confirms cleanup, verify power-on, allow the UI to settle, then retry capture
once with a new output path. If cleanup is unconfirmed, stop developer operations
until a maintainer verifies the exact reported staging paths; do not bypass that
guard. Stop on ownership/hash/root verification errors. After a bounded retry
fails, describe that failure and ask what the owner sees; do not ask them to
identify a profile before attempting this supported recovery.

After a YouTube play request, use `youtube-state VIDEO_ID` for supporting evidence
without starting a stopped app or changing playback. A matching video and playing
state produce `requested_video_playing_in_api: true`, but **not** verified visible
playback: this TV reported the requested video and advancing time while the owner
still saw its account chooser. `playback_verified` therefore remains false.
Treat screen observation as authoritative when it conflicts with the API.

If an account chooser is visible, use the owner's requested profile. Inspect a
fresh screenshot for the highlighted tile and send only the necessary keys.
For **Netflix**, the owner confirmed on 2026-10-24 that **Julia's profile is blue
and at the top of the profile list**. Use this as a navigation hint; confirm the
Julia label and current highlight before selecting, since layout/order can change.
This chooser shows the name beside the highlighted profile only. If Dylan's
yellow tile is highlighted directly below Julia's blue tile, move Up once and
capture to confirm Julia; do not explore unrelated profiles to find her name.
If capture still fails after the recovery above or the highlight is ambiguous,
ask the owner. Dylan's profile was selected
with Enter when highlighted on 2026-10-24; do not assume it will always be highlighted.
Confirm the chooser closed. If the owner sees the home screen, one fresh request
for the already-requested video is appropriate after that state change. Do not
infer successful profile selection from API playback state.

Netflix-specific recovery and resume behavior from the successful follow-up:

- A full-screen promotional screensaver can hide the chooser. When a fresh
  capture identifies that state, one `KEY_RETURN` dismissed it in the verified
  run. Capture again; do not use Return indiscriminately during playback.
- After Enter on Julia, the chooser closed and Netflix home showed her blue
  avatar at top left. That observed transition confirms selection; highlighting
  a profile alone does not.
- For a general "put on SHOW under PROFILE" request, select the profile first
  and use the resolved series ID to let Netflix choose its saved/preferred
  episode. Do not substitute episode one or the latest episode. An explicit
  episode request still needs its exact watch ID. See [Netflix routing](references/content.md#profile-selection-and-series-resume).
- Once the owner confirms playback, stop verification and leave it running.
  A black video layer can coexist with readable episode/subtitle overlays;
  report those as supporting evidence, not independent proof of moving video.

If developer access fails, check the Crosstown Mac's SSH reachability and that
its LAN address still matches the TV's Developer IP. If an SDB server already
exists, leave it alone. The helper owns only its temporary server, listener,
and staging files; it reports uncertain cleanup as a failure. Do not replace
it with arbitrary SDK shell injection, install a root controller, alter Home
routing, or disable TV security settings to complete ordinary controls.

The browser and stock curl accepted compromised eMudhra test chains on
2026-10-24. Avoid sensitive browser logins until remediated; this finding does
not imply every streaming app uses the same trust path. For maintainer diagnostics
and evidence, see `/Users/dbochman/dotfiles/docs/samsung-tv-developer-control.md`.
