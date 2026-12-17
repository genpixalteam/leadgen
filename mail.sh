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
MAILER_PY="$ROOT/mailer.py"

if command -v cygpath >/dev/null 2>&1; then
  MAILER_PY_WIN="$(cygpath -w "$MAILER_PY")"
else
  MAILER_PY_WIN="$MAILER_PY"
fi

"$PYTHON_EXE" "$MAILER_PY_WIN" "$@"
