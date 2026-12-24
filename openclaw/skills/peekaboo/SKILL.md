---
name: peekaboo
description: macOS GUI automation via Peekaboo. Use when asked to interact with the Mac Mini desktop, click buttons, type text, take screenshots, control windows/apps, navigate menus, or perform any visual UI automation.
allowed-tools: Bash(peekaboo:*), Bash(/usr/bin/python3 -I -B ~/.openclaw/skills/peekaboo/capture.py:*), image
metadata: {"openclaw":{"emoji":"P","requires":{"bins":["peekaboo"]}}}
---

# Peekaboo - macOS GUI Automation

Control the Mac Mini desktop via the `peekaboo` CLI (v3.0.0-beta3). Provides screenshot capture, UI element detection, clicking, typing, window/app management, menu interaction, and AI-powered multi-step automation.

## Local desktop viewing

For the Mini's local screen, use this installed skill first. See OPERATIONS.md
→ “Mac Mini Desktop — Peekaboo”. A missing Gateway `computer` provider does
not block this path. The Control UI's VNC viewer is separate. Do not install
another provider, change permissions or enable a viewer to take a screenshot.

Run one of these locally on the Mini from an authorized session:

```bash
# Just the frontmost window
/usr/bin/python3 -I -B ~/.openclaw/skills/peekaboo/capture.py --frontmost

# The desktop, when the task needs a wider view
/usr/bin/python3 -I -B ~/.openclaw/skills/peekaboo/capture.py

# Check capture, focus and cleanup without keeping or displaying an image
/usr/bin/python3 -I -B ~/.openclaw/skills/peekaboo/capture.py --check
```

- Use only a JSON result with `success: true`. Pass the returned `capture`
  path to the image tool. Read the relevant window text as needed. Remove
  only that file immediately after use. A five-minute deletion timer is a
  fallback. Keep private screen contents out of logs and unrelated replies.
- The helper launches its own private, single-use `.command` through
  `open -gj -a Terminal`. It checks the foreground app before, at capture
  and after, and skips a visible Terminal. Its EXIT trap starts `window.js`
  to close one exact, idle, single-tab window with no running processes.
  It checks that the window disappeared before releasing the image.
- If viewing fails, report the failed check. Stop on a focus change or an
  unconfirmed cleanup. Never hide user windows, quit Terminal, restore focus
  with blind keystrokes, or change playback to inspect the screen.
- On 2026-12-24 the Mini passed both capture modes with Chrome frontmost
  before and after and no helper left open. Clicks and typing require their
  own verification.

## Requested UI control

Use the signed-in GUI session on the Mini. The examples below describe
Peekaboo CLI arguments. For a command from the Gateway or SSH, use the
authorized Terminal session with the same unique background `.command`
and scoped cleanup pattern as `capture.py`. The capture helper accepts
only viewing options. Never use it to run arbitrary commands or pass raw
message text into a shell script. Honor explicit permission denials.

1. Use a fresh `peekaboo see` for the target window. Read its labels and text
   to identify the right control. Capture alone grants no permission to act.
2. Recheck the target app and use its element ID for the requested action.
   For typing, first confirm which input has focus.
3. Check the resulting state with a fresh observation. Stop if the target
   or focus changes unexpectedly. IDs expire between snapshots.

Use the projector skill for playback. Diagnose Screen Recording and
Accessibility separately from Full Disk Access. A failed playback permission
check alone says nothing about whether local viewing works.

## Vision / UI Element Detection

```bash
# Analyze frontmost window, get element IDs
peekaboo see --json

# Annotate only in a private request directory, then remove the image after use
peekaboo see --annotate --path "${private_request_dir:?}/see.png" --json

# Analyze a specific app
peekaboo see --app Safari --json

# Analyze a specific window
peekaboo see --app Safari --window-title "Login" --json

# Capture and ask AI about what's visible
peekaboo see --analyze "What buttons are visible?"
```

## Click

```bash
# Click on an element ID from `see`
peekaboo click --on B1

# Click by text query
peekaboo click "Submit"

# Click at specific coordinates
peekaboo click --coords 500,300

# Double-click
peekaboo click --on B1 --double

# Right-click
peekaboo click --on B1 --right

# Click in a specific app
peekaboo click --on T2 --app Safari
```

## Type Text

```bash
# Type text (human-like cadence by default)
peekaboo type "Hello World"

# Type and press return
peekaboo type "search query" --return

# Clear field first, then type
peekaboo type "new value" --clear

# Type at maximum speed
peekaboo type "fast text" --delay 0

# Press tab 3 times
peekaboo type --tab 3

# Type into a specific app
peekaboo type "text" --app "TextEdit"
```

## Keyboard Shortcuts (Hotkey)

```bash
# Copy
peekaboo hotkey "cmd,c"

# Paste
peekaboo hotkey "cmd,v"

# Select all
peekaboo hotkey "cmd,a"

# Open Spotlight
peekaboo hotkey "cmd,space"

# Reopen closed tab
peekaboo hotkey "cmd,shift,t"

# Target a specific app
peekaboo hotkey "cmd,s" --app "TextEdit"
```

## Scroll

```bash
# Scroll down 5 ticks
peekaboo scroll --direction down --amount 5

# Smooth scroll up
peekaboo scroll --direction up --amount 10 --smooth

# Scroll on a specific element
peekaboo scroll --direction down --amount 3 --on element_42
```

## Drag and Drop

```bash
# Drag element to element
peekaboo drag --from B1 --to T2

# Drag by coordinates
peekaboo drag --from-coords "100,200" --to-coords "400,300"

# Drag to an app (e.g., Trash)
peekaboo drag --from B1 --to-app Trash
```

## App Control

```bash
# List running apps
peekaboo app list --json

# Launch an app
peekaboo app launch "Safari"
peekaboo app launch "Safari" --open https://example.com

# Quit an app
peekaboo app quit --app Safari

# Quit all except certain apps
peekaboo app quit --all --except "Finder,Terminal"

# Switch to an app
peekaboo app switch --to Terminal

# Hide / unhide
peekaboo app hide --app Slack
peekaboo app unhide --app Slack

# Relaunch
peekaboo app relaunch Safari
```

## Window Management

```bash
# List windows for an app
peekaboo window list --app Safari --json

# Focus a window
peekaboo window focus --app "Visual Studio Code"
peekaboo window focus --app Safari --window-title "GitHub"

# Move a window
peekaboo window move --app TextEdit --x 100 --y 100

# Resize a window
peekaboo window resize --app Safari --width 1200 --height 800

# Set position and size together
peekaboo window set-bounds --app Chrome --x 50 --y 50 --width 1024 --height 768

# Minimize / maximize
peekaboo window minimize --app Finder
peekaboo window maximize --app Terminal

# Close a window
peekaboo window close --app Safari --window-title "GitHub"
```

## Menu Bar

```bash
# List all menu items for an app
peekaboo menu list --app Finder --json

# Click a menu item
peekaboo menu click --app Safari --item "New Window"

# Navigate nested menus
peekaboo menu click --app TextEdit --path "Format > Font > Show Fonts"

# Click system menu extras (WiFi, Bluetooth, etc.)
peekaboo menu click-extra --title "WiFi"
```

## System Info

```bash
# List running apps
peekaboo list apps --json

# List windows
peekaboo list windows --app Safari --json

# List screens/displays
peekaboo list screens --json

# List menu bar status items
peekaboo list menubar --json

# Check permissions
peekaboo list permissions
```

## Clipboard

```bash
# Read clipboard
peekaboo clipboard read

# Write to clipboard
peekaboo clipboard write "some text"
```

## AI Agent (Multi-Step Automation)

For complex tasks, use the built-in agent which plans and executes multiple steps autonomously:

```bash
# Run a multi-step task
peekaboo agent "Open Safari, navigate to example.com, and take a screenshot"

# Dry run to see planned steps
peekaboo agent "Prepare the TestFlight build" --dry-run

# Limit steps
peekaboo agent "Fill out the form" --max-steps 10

# Choose AI model
peekaboo agent "Describe the screen" --model claude-opus-4-5
```

## Global Flags

All commands support these flags:

| Flag | Description |
|------|-------------|
| `--json` / `-j` | Machine-readable JSON output |
| `--verbose` / `-v` | Enable verbose logging |
| `--no-remote` | Force local execution, skip remote bridge hosts |

## Notes

- Always use `--json` when parsing output programmatically
- Element IDs from `see` are ephemeral -- they change between captures. Always run `see` immediately before using IDs.
- The `see` + `click`/`type` pattern is the fundamental workflow. Do not guess coordinates; use element IDs.
- `peekaboo agent` calls external AI APIs and may incur costs. Prefer manual see/click/type sequences for predictable operations.
- Binary is at `/opt/homebrew/bin/peekaboo` on the Mac Mini.
- Permissions check: `peekaboo list permissions` (but must run from GUI session).

## Troubleshooting

- **Remote viewing fails**: Run the local capture check on the Mini. Report the specific failure and respect any permission denial.
- **Element IDs not found**: The snapshot expired. Run `peekaboo see` again to get fresh IDs.
- **Click hits wrong target**: Use `--coords` with exact coordinates, or re-run `see --annotate` to verify element positions visually.
- **`see` returns no elements**: The app window may be minimized or behind other windows. Use `peekaboo window focus --app <name>` first.
- **Typing goes to wrong field**: Use `peekaboo click` to focus the target input field before `peekaboo type`.
