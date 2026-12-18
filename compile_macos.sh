#!/bin/bash
# Build a standalone MusicWrapper.app bundle on macOS.
set -e
cd "$(dirname "$0")"

PYTHON=python3
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  PYTHON=python
fi

"$PYTHON" -m pip install -r requirements.txt
"$PYTHON" -m PyInstaller \
  --noconfirm \
  --windowed \
  --name MusicWrapper \
  --osx-bundle-identifier com.musicwrapper.app \
  --icon "Assets/Logov1.icns" \
  --add-data "Assets:Assets" \
  main.py
