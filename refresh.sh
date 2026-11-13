#!/usr/bin/env bash
# Keep the database fresh while the dashboard runs (see refresh.ps1 for options). Run start.sh once first.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/backend"
exec .venv/bin/python -m app.scheduler "$@"
