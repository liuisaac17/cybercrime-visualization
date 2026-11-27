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
.venv/bin/python -m app.dbsetup   # downloads the published db/cti.sqlite (db/DATABASE.json), or builds it from data/raw
if curl -fsS -m 2 http://127.0.0.1:8000/api/meta >/dev/null 2>&1; then
  echo "The dashboard is already running: http://localhost:8000"; exit 0
fi
# the live refresh in the background (NO_REFRESH=1 ./start.sh to skip it); exec keeps this shell's pid for the
# server, so --exit-with-pid stops the refresh when the server stops
if [ -z "${NO_REFRESH:-}" ]; then
  .venv/bin/python -m app.scheduler --exit-with-pid $$ --log refresh.log >/dev/null 2>&1 &
  echo "Live refresh: on (new posts every 10 min, news every 30 min; log in backend/refresh.log)"
fi
echo "Dashboard: http://localhost:8000   API docs: http://localhost:8000/docs   (Ctrl+C to stop)"
exec .venv/bin/python -m uvicorn app.api:app --host 127.0.0.1 --port 8000
