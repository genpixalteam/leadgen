#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_EXE="$ROOT/.venv/Scripts/python.exe"
SERVER_PY="$ROOT/server.py"

if command -v cygpath >/dev/null 2>&1; then
  SERVER_PY_WIN="$(cygpath -w "$SERVER_PY")"
else
  SERVER_PY_WIN="$SERVER_PY"
fi

"$PYTHON_EXE" "$SERVER_PY_WIN" &
API_PID=$!

cleanup() {
  kill "$API_PID" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

echo "Starting Vite UI at http://localhost:5173 (API on http://127.0.0.1:8787)..."
cd "$ROOT/ui"
npm run dev
