#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_EXE="$ROOT/.venv/Scripts/python.exe"
DAILY_PY="$ROOT/daily_leads.py"

if command -v cygpath >/dev/null 2>&1; then
  DAILY_PY_WIN="$(cygpath -w "$DAILY_PY")"
else
  DAILY_PY_WIN="$DAILY_PY"
fi

"$PYTHON_EXE" "$DAILY_PY_WIN" "$@"
