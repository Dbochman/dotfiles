# Dotfiles

macOS dotfiles with extensive Claude Code customization - shell config, git, Homebrew, plus Claude commands, hooks, skills, and plugins for AI-assisted development.

## Install on new machine

```bash
git clone git@github.com:Dbochman/dotfiles.git ~/dotfiles
~/dotfiles/install.sh
```

## What's included

### Shell & Git
- `.zshrc` - Shell config with PATH and aliases
- `.gitconfig` - Git user info, LFS, sensible defaults

### Codex CLI
- `.codex/config.toml` - Project-scoped Codex feature and sandbox settings
- `.codex/profiles/` - User-level Codex profiles linked by `install.sh`
- `.local/bin/codex-quick` - Fast Codex CLI wrapper (medium reasoning)
- `.local/bin/codex-skill-budget` - Verify the model-visible skill list fits without description shortening
- `bin/cmux-agent` - Run one-shot Codex workers in tracked cmux tabs with safe handoff and cleanup
- `bin/cmux-orchestrator-doctor` - Diagnose and reconnect a stale managed-SSH orchestrator bridge without touching remote tmux

The staged whitespace-check approval rule requires an explicit option terminator:
`git diff --cached --check -- [paths...]`. It does not approve extra Git options
such as `--output`. Its inline positive/negative regression examples run when
Codex loads the rules; validate them locally with
`codex execpolicy check --rules .codex/rules/default.rules -- git diff --cached --check --`.

### Claude Code
- `.claude/CLAUDE.md` - Global instructions for all projects
- `.claude/preferences.md` - User preferences and working style
- `.claude/settings.json` - Hooks config, enabled plugins
- `.claude/skills/` - 14 custom skills (debugging patterns, gotchas)
- `.claude/commands/` - Custom slash commands (rams, ui-skills, etc.)
- `.claude/hooks/` - Pre-tool hooks (no-rm safety, continuous learning)

Claude keeps automatic memory and session history in each machine's
`~/.claude/projects/`. Git ignores that tree. The installer converts old
memory links into private local files, preserving edits in the checkout.
If a pull already removed a link's target, the installer recovers the last
committed copy from local Git history. Fresh installs start without memory.

Keep reusable guidance in the relevant project docs, such as
[Cabin Magazine](openclaw/CABIN-MAGAZINE.md#editing-and-publishing) and
[iMessage operations](openclaw/workspace/OPERATIONS.md#imessage).
Reserve `.claude/CLAUDE.md` for instructions that apply across projects.

Rex is optional. If Rex.app is installed and `rex` is missing from the
command path, `install.sh` links the bundled CLI into `~/.local/bin` for
the Claude session hook. Existing installations take precedence. The SSH
configuration includes Rex's local terminal compatibility settings when
present. Check both integrations with `rex skill status` and
`rex terminfo status`.

### Genealogy

Start genealogy work in `~/repos/genealogy`. The
[private genealogy repository](https://github.com/Dbochman/genealogy)
has the project guides, offline checks and backup instructions. Keep family
records and media out of this public checkout.

### OpenClaw Operations
- [Mini runtime and December migration](openclaw/plans/openclaw-upgrade-2026-12-23.md) - OpenClaw 2026.12.18, Node 24.24.0, live verification and recovery
- [Household Tasks](openclaw/TASKS-DASHBOARD.md) - Occupancy-based home checklists, vacancy resets, recurring chores, and magazine project ideas
- [Cabin audio](openclaw/CABIN-AUDIO.md) - AMBEO Mini AirPlay setup, Mac control, and projector verification status
- [Bluetooth bridges](openclaw/bluetooth/README.md) - ATOM Lite firmware, private enrollment, Crosstown routing, and Airvalent discovery status
- [Google OAuth maintenance](openclaw/GOOGLE-OAUTH-MAINTENANCE.md) - Completed inactivity-notice review, Workspace agent classification, Nest migration, and remaining device follow-up
- [Nest OAuth operations](openclaw/NEST-OAUTH.md) - Production credential routing, secure authorization, validation, and rollback
- `openclaw/CRON-JOBS.md` - SQLite-backed cron lifecycle, one-shot safety, and canonical restaurant-coordinator runbook
- `openclaw/DASHBOARDS.md` - Dashboard catalog, ports, data cadence, and service ownership
- `openclaw/FINANCIAL-DASHBOARD.md` - Financial source, cache-only Plaid sync, and forecast-baseline contract
- `openclaw/FORECAST-DASHBOARD.md` - Forecast service, current-day baseline application, and override rules
- `openclaw/LAUNCHAGENTS.md` - Mac Mini service lifecycle, validation, and deployment ordering
- `openclaw/REACHY.md` - Reachy Mini architecture, voice, continuity, physical controls, deployment, and recovery

### SSH & Secrets (via 1Password)
- `ssh_config` - Uses 1Password SSH Agent by default, with dedicated on-disk keys for a few Tailscale hosts
- `docs/setup-1password.md` - Guide for SSH keys and environment variables
- [SSH host access](docs/ssh-host-access.md) - Host trust topology and bidirectional Cabin–Crosstown ZeroTier recovery commands
- [Work Mac recovery](docs/ssh-host-access.md#work-mac-recovery-from-the-cabin) - Use `ssh work-mbp-recovery` from the Cabin when Tailscale is unavailable. See the [connectivity monitor](openclaw/LAUNCHAGENTS.md#work-mac-connectivity-monitor) for alert timing and checks.
- [Julia's clipboard over SSH](docs/ssh-host-access.md#julias-macbook-neo-ssh-and-clipboard-delivery) - Mini-to-Julia aliases, clipboard commands, and key provisioning
- [Tailscale security](docs/tailscale-security.md) - EchoNest isolation, Funnel retirement, enrollment, independent recovery access, and policy rollback
- `docs/setup-devcontainer-ssh.md` - Devcontainer aliases, connection path, and latency checks
- `.claude/docs/cmux-remote-sessions.md` - Persistent cmux/SSH/tmux sessions and Codex orchestration

## SSH Keys

SSH keys are usually stored in 1Password and served via the SSH Agent. A few host-to-host Tailscale paths use dedicated on-disk keys such as `~/.ssh/id_work_mbp` to bypass agent/keychain issues.

The devcontainer aliases are:

```bash
ssh devc              # Plain container shell
ssh lpu-kb-container  # Attach directly to the lpu-kb tmux session
```

See `docs/setup-devcontainer-ssh.md` for the connection path and troubleshooting notes.

**Setup:**
1. Install 1Password desktop app
2. Settings → Developer → Enable "SSH Agent"
3. Settings → Developer → Enable "Integrate with 1Password CLI"
4. Run `install.sh` (links `~/.ssh/config`)

## API Keys & Secrets

Secrets are stored in 1Password and accessed via `op` CLI. Never in dotfiles.

**Install CLI:**
```bash
brew install 1password-cli
op signin
```

**Common references:**
```bash
# OpenAI
export OPENAI_API_KEY=$(op read "op://Private/OpenAI API Key/password")

# GitHub
export GITHUB_TOKEN=$(op read "op://Private/GitHub Personal Access Token/token")

# Codex
export CODEX_API_KEY=$(op read "op://Private/API Credentials - Codex/credential")
```

**Per-project secrets:** See `setup-1password.md` for direnv integration.

## Homebrew Packages

Install all packages from Brewfile:
```bash
brew bundle --file=~/dotfiles/Brewfile
```

To update Brewfile after installing new packages:
```bash
brew bundle dump --file=~/dotfiles/Brewfile --force
cd ~/dotfiles && git add Brewfile && git commit -m "Update Brewfile"
```

## OpenClaw Git sync

`openclaw/git-sync.sh` handles approved changes to the public dotfiles and
OpenClaw workspace repositories on `main`. Review the entire contents of
each changed file and the message for private data first. Run the helper
from this checkout with Python 3 and Git available. For example, after
reviewing an edit to the sync tests, run the preview before the write.

```bash
./openclaw/git-sync.sh --dry-run dotfiles "test: cover Git retries" -- openclaw/tests/test_git_sync.py
./openclaw/git-sync.sh dotfiles "test: cover Git retries" -- openclaw/tests/test_git_sync.py
```

- Use exact repository-relative files after `--`. A message alone is rejected.
  The helper commits whole files and preserves unrelated staging. It rejects
  partial staging, directories, symlinks, ignored files and common private
  paths. Path checks cannot detect private content in an ordinary file.
- For `both`, prefix each file with `dotfiles:` or `workspace:`. Each repository
  runs independently. Check both results if the exit status is nonzero.
- The helper checks the expected GitHub destinations and upstream before
  staging. Review any branch mismatch, divergence or unrecognized local
  commits manually. If a hook fails, check the index and local history.
- A failed push leaves the exact local commit recorded at
  `refs/openclaw/git-sync/pending`. Use `./openclaw/git-sync.sh dotfiles --retry`
  (or `workspace` or `both`) even with a clean checkout. A normal sync also
  checks pending delivery before committing. Success requires verification
  on `origin/main`. No background retry job is installed.

Run `python3 -B -m unittest discover -s openclaw/tests -p test_git_sync.py`
to exercise the CLI with disposable local remotes.

## Sync Workflow

The `sync.sh` script manages synchronization between your local Claude Code config and this repo.

### Check Status
```bash
./sync.sh              # Show what's synced vs local-only
```

### Add Local Items to Repo
```bash
# Created a new skill locally? Add it to the repo:
./sync.sh add skill my-new-skill

# Same for commands and hooks:
./sync.sh add command my-command
./sync.sh add hook my-hook
```

### Remove Items (Keep Local)
```bash
# Remove from repo but keep your local copy:
./sync.sh remove skill experimental-skill
```

### Sync with Remote
```bash
# Pull latest changes and reinstall:
./sync.sh pull

# Push your changes:
./sync.sh push "Add new skill for X"
```

### Undo Last Operation
```bash
./sync.sh undo         # Restore from last backup
```

### Validate Configuration
```bash
./sync.sh validate     # Check all skills, commands, hooks
```

### Flags
- `-n, --dry-run`: Preview changes without making them
- `-f, --force`: Replace conflicts without prompting

## Adding new dotfiles

1. Copy the file to `~/dotfiles/`
2. Add the appropriate symlink, copy, or machine-local seed step to `install.sh`
3. Commit and push
