#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -x "$ROOT/.venv/bin/python" ]; then
  PYTHON_EXE="$ROOT/.venv/bin/python"
elif [ -x "$ROOT/.venv/Scripts/python.exe" ]; then
  PYTHON_EXE="$ROOT/.venv/Scripts/python.exe"
else
  PYTHON_EXE="$(command -v python3 || command -v python)"
fi
DAILY_PY="$ROOT/daily_leads.py"

if command -v cygpath >/dev/null 2>&1; then
  DAILY_PY_WIN="$(cygpath -w "$DAILY_PY")"
else
  DAILY_PY_WIN="$DAILY_PY"
fi

"$PYTHON_EXE" "$DAILY_PY_WIN" "$@"
