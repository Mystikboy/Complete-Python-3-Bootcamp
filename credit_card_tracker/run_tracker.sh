#!/usr/bin/env bash
# Start the card tracker (macOS / Linux). First run creates .venv and installs packages.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/streamlit ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
fi
exec .venv/bin/streamlit run app.py "$@"
