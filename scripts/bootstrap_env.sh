#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEFAULT_PYTHON_BIN="/opt/homebrew/bin/python3.12"

if [[ $# -ge 1 ]]; then
  PYTHON_BIN="$1"
elif [[ -n "${PYTHON_BIN:-}" ]]; then
  :
elif command -v python3.12 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3.12)"
elif [[ -x "$DEFAULT_PYTHON_BIN" ]]; then
  PYTHON_BIN="$DEFAULT_PYTHON_BIN"
else
  echo "Python 3.12 is required." >&2
  echo "Install it first, for example: brew install python@3.12" >&2
  echo "Then rerun this script with an explicit interpreter if needed:" >&2
  echo "  bash scripts/bootstrap_env.sh /path/to/python3.12" >&2
  exit 1
fi

PYTHON_VERSION="$("$PYTHON_BIN" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
if [[ "$PYTHON_VERSION" != "3.12" ]]; then
  echo "Expected Python 3.12, found $PYTHON_VERSION at $PYTHON_BIN" >&2
  exit 1
fi

cd "$ROOT_DIR"

if [[ -d ".venv" ]]; then
  echo "Removing existing .venv"
  rm -rf .venv
fi

echo "Creating virtual environment with $PYTHON_BIN"
"$PYTHON_BIN" -m venv .venv

echo "Upgrading pip"
.venv/bin/python -m pip install --upgrade pip

echo "Installing requirements"
.venv/bin/pip install -r requirements.txt

cat <<'EOF'

Environment ready.
Activate it with:
  source .venv/bin/activate

Validate with:
  python --version
  python -m unittest tests.test_architect_hld tests.test_architect_package tests.test_architect_handoff tests.test_analyst_coverage
EOF
