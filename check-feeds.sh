#!/usr/bin/env bash
# Check that every news feed URL in backend/app/data/news_feeds.json works (see check-feeds.ps1 for options).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/backend"
exec .venv/bin/python -m app.news check "$@"
