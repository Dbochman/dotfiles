# Plugin Setup

After running `install.sh`, open Claude Code and run these commands to install plugins:

## Required Plugins

```
/plugin marketplace add jarrodwatts/claude-hud
/plugin install claude-hud
/claude-hud:setup

```

## Additional Plugins

```
/plugin marketplace add anthropics/claude-plugins-official
/plugin install code-simplifier

/plugin marketplace add jarrodwatts/claude-delegator
/plugin install claude-delegator
```

## Configure Claude HUD

After installation, configure with:
```
/claude-hud:configure
```

Recommended preset: **Essential** (activity lines with minimal clutter)
