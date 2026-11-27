#!/usr/bin/env bash
# Ransomware dashboard - macOS/Linux quick start (needs Python 3.10+).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/backend"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip --quiet
  .venv/bin/python -m pip install -r requirements.txt --quiet
fi
.venv/bin/python -m app.dbsetup   # builds db/cti.sqlite from data/raw if it is missing or a Git LFS pointer
echo "Dashboard: http://localhost:8000   API docs: http://localhost:8000/docs   (Ctrl+C to stop)"
exec .venv/bin/python -m uvicorn app.api:app --host 127.0.0.1 --port 8000
