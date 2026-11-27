#!/usr/bin/env bash
# Check that every link the dashboard shows still opens a real page (see check-links.ps1 for options).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/backend"
exec .venv/bin/python -m app.linkcheck "$@"
