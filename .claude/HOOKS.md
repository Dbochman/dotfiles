# Claude Code Hooks

Hook registration: [settings.json](settings.json). Implementations: [hooks](hooks/).

## Deployment Model: Copies, Not Symlinks

**Why:** OpenClaw v2026.3.7+ rejects symlinked files whose `realPath` resolves outside the configured `rootDir`. When hooks were symlinked to `~/repos/dotfiles/`, they resolved outside `~/.claude/` and broke. See `openclaw/plans/archive/skills-symlink-fix.md` for the full incident writeup.

**To update a hook after editing the repo copy:** run `./install.sh` or manually copy the file.

## Current Hooks

### no-rm.mjs

Source: [zcaceres/claude-rm-rf](https://github.com/zcaceres/claude-rm-rf).

### continuous-learning-activator.sh

This is the mechanism that grows the skill library over time.

### skill-to-dotfiles.sh

Source: [skill-to-dotfiles.sh](hooks/skill-to-dotfiles.sh).

## Adding a New Hook

1. Create the script in `~/.claude/hooks/` (must have a shebang and be executable)
2. Register it in `~/.claude/settings.json` under the appropriate event
3. Track it: `cd ~/repos/dotfiles && ./sync.sh add hook <filename>`
4. Push: `./sync.sh push "Add <hook-name> hook"`

## Hook Events Reference

| Event | When | Use For |
|-------|------|---------|
| `PreToolUse` | Before a tool runs | Blocking dangerous operations, validation |
| `PostToolUse` | After a tool runs | Auto-tracking, side effects |
| `UserPromptSubmit` | After user sends a message | Prompt injection, reminders |

Each hook receives JSON on stdin with tool context. Exit code 0 allows, exit code 2 blocks (PreToolUse only).
