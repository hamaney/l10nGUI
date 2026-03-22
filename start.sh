#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

PORT=5555

# Kill any existing instance
if pgrep -f "python.*l10n_editor.py" &>/dev/null; then
  echo "Stopping existing l10n_editor..."
  pkill -f "python.*l10n_editor.py" 2>/dev/null || true
  sleep 1
fi

# Find python3
if command -v python3 &>/dev/null; then
  PY=python3
elif command -v python &>/dev/null; then
  PY=python
else
  echo "Python 3 not found. Install it first:"
  echo "  macOS:  brew install python3"
  echo "  Ubuntu: sudo apt install python3 python3-venv"
  exit 1
fi

# Create venv if missing
if [ ! -d "venv" ]; then
  echo "Creating virtual environment..."
  $PY -m venv venv
fi

# Activate and install deps
source venv/bin/activate
pip install -q -r requirements.txt

# Launch
echo "Starting l10n GUI Editor at http://localhost:$PORT"
python l10n_editor.py "$@"
