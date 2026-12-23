#!/usr/bin/env bash
# Public OpenClaw repositories only. Run git-sync.sh --help for path syntax.
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
export PATH="$HOME/.local/bin:$PATH"
exec python3 -IB "$script_dir/lib/git_sync.py" "$@"
