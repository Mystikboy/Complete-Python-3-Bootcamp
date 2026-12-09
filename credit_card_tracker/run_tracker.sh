#!/usr/bin/env bash
# Start the card tracker (macOS / Linux). First run creates .venv and installs packages.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/streamlit ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
fi
# open the browser once the server has had a moment to start
( sleep 4; { command -v open && open http://localhost:8501; } || { command -v xdg-open && xdg-open http://localhost:8501; } ) >/dev/null 2>&1 &
exec .venv/bin/streamlit run app.py "$@"
