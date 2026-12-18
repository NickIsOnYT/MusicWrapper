#!/bin/bash
# Double-click launcher for macOS. Installs missing Python packages and starts
# MusicWrapper with console output available for troubleshooting.
set -e
cd "$(dirname "$0")"

PYTHON=python3
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  PYTHON=python
fi

"$PYTHON" -m pip install -q -r requirements.txt
exec "$PYTHON" main.py
