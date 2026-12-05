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

### Claude Code
- `.claude/CLAUDE.md` - Global instructions for all projects
- `.claude/preferences.md` - User preferences and working style
- `.claude/settings.json` - Hooks config, enabled plugins
- `.claude/skills/` - Custom skills (debugging patterns, gotchas)
- `.claude/commands/` - Custom slash commands (rams, ui-skills, etc.)
- `.claude/hooks/` - Pre-tool hooks (no-rm safety, continuous learning)

### OpenClaw Operations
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

## Sync Workflow

Run `./sync.sh --help` for commands, options, and examples.

## Adding new dotfiles

1. Copy the file to `~/dotfiles/`
2. Add the appropriate symlink, copy, or machine-local seed step to `install.sh`
3. Commit and push
