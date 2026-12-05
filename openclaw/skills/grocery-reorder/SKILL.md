---
name: grocery-reorder
description: Reorder groceries from Star Market by replaying the most recent order. Adds items to cart but does NOT checkout. Use when asked to reorder groceries, restock the kitchen, or place a Star Market order.
allowed-tools: Bash(pinchtab:*),Bash(grocery:*),Bash(bash:*)
metadata: {"openclaw":{"emoji":"G","requires":{"bins":["pinchtab","gws"]}}}
---

# Star Market Grocery Reorder

Automates grocery reordering from Star Market (Albertsons family) using a managed headless Pinchtab instance plus the CSMS API. Logs in as Julia, finds the most recent order, clicks Reorder to add all items to the cart, then verifies. Does NOT checkout.

## Usage

```bash
# Reorder most recent order (default)
python3 ~/.openclaw/workspace/scripts/grocery-reorder.py

# Reorder a specific order
python3 ~/.openclaw/workspace/scripts/grocery-reorder.py --order-id 160816581

# Dry run (login + list orders, no reorder)
python3 ~/.openclaw/workspace/scripts/grocery-reorder.py --dry-run
```

## Environment

Requires all Star Market env vars loaded from `~/.openclaw/.secrets-cache`:

| Variable | Source | Description |
|----------|--------|-------------|
| `STARMARKET_PASSWORD` | 1Password | Account password |
| `STARMARKET_USERNAME` | 1Password | Login email |
| `STARMARKET_GMAIL` | secrets-cache | Gmail for MFA code retrieval |
| `STARMARKET_USER_HASH` | secrets-cache | Account-specific API hash |
| `STARMARKET_DEVICE_TOKEN` | secrets-cache | Remembered device token (skips MFA) |

```bash
set -a && source ~/.openclaw/.secrets-cache && set +a
PATH=/opt/homebrew/bin:/opt/homebrew/opt/node@22/bin:/usr/bin:/bin:$PATH
python3 ~/.openclaw/workspace/scripts/grocery-reorder.py
```

## How It Works

**Browser**: Acquires the persistent `grocery` profile as a managed headless Pinchtab instance, opens an isolated Star Market tab, and cleans up only its own resources.

## Key Technical Details

- **Angular event dispatch**: Standard `.click()` doesn't work on Angular buttons. Must dispatch full event sequence: pointerdown, mousedown, pointerup, mouseup, click (both Pointer and Mouse) with real `clientX`/`clientY` from `getBoundingClientRect()`
- **Device remembered**: After first MFA, the device token is remembered and subsequent logins skip MFA

## Scheduling

No recurring grocery reorder job is currently installed. Run it on demand; any
future scheduled job must retain the no-checkout rule and report results so
Julia can review the cart and complete pickup scheduling.

## Safety

- **NEVER checks out** — only adds items to cart
- Requires all `STARMARKET_*` env vars (see Environment section above)
- MFA codes read from Julia's Gmail via `gws` (requires auth for the account in `STARMARKET_GMAIL`)
- Requires `~/.openclaw/bin/pinchtab-headless-instance`; the script starts and scopes the browser instance itself

## Troubleshooting

- **"No orders found"**: The Angular SPA may need more time to load.
- **"SWY.OKTA not available"**: Pinchtab isn't on a Star Market page. Navigate to starmarket.com first.
- **MFA keeps being required**: The device token may have been invalidated. After one successful MFA, it should be remembered.
- **Reorder button "not found"**: The order detail page may have a different button label. Check the page text for the exact wording.
