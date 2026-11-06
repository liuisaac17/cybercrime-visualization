#!/usr/bin/env bash
# Refresh all sources and rebuild the derived layers (see update.ps1 for options). Run start.sh once first.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/backend"
exec .venv/bin/python -m app.pipeline update "$@"
