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
EXPORTS_DIR="$ROOT/data/exports"

MARKET="Vadodara, Gujarat, India"
VERTICAL="web_design"
NAME=""
LIMIT=""
EXTRA_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --market)
      MARKET="$2"
      shift 2
      ;;
    --vertical)
      VERTICAL="$2"
      shift 2
      ;;
    --name)
      NAME="$2"
      shift 2
      ;;
    --limit)
      LIMIT="$2"
      shift 2
      ;;
    *)
      EXTRA_ARGS+=("$1")
      shift
      ;;
  esac
done

mkdir -p "$EXPORTS_DIR"

if [[ -z "$NAME" ]]; then
  SAFE_MARKET="$(echo "$MARKET" | tr '[:upper:]' '[:lower:]' | sed -E 's/[^a-z0-9]+/_/g; s/^_+|_+$//g')"
  [[ -z "$SAFE_MARKET" ]] && SAFE_MARKET="leads"
  STAMP="$(date +%Y%m%d_%H%M%S)"
  NAME="${SAFE_MARKET}_${VERTICAL}_${STAMP}"
fi

OUT_STEM="$EXPORTS_DIR/$NAME"
if command -v cygpath >/dev/null 2>&1; then
  OUT_STEM_WIN="$(cygpath -w "$OUT_STEM")"
else
  OUT_STEM_WIN="$OUT_STEM"
fi

CMD=(
  "$PYTHON_EXE"
  -m leadgen
  --vertical "$VERTICAL"
  --market "$MARKET"
  --out "$OUT_STEM_WIN"
  --format json
  --deep-contacts
)
export LEADGEN_EMAIL_CONTACT_CRAWL="${LEADGEN_EMAIL_CONTACT_CRAWL:-1}"

if [[ -n "$LIMIT" ]]; then
  CMD+=(--limit "$LIMIT")
fi

if [[ ${#EXTRA_ARGS[@]} -gt 0 ]]; then
  CMD+=("${EXTRA_ARGS[@]}")
fi

echo "Running: ${CMD[*]}"
"${CMD[@]}"

echo ""
echo "Generated files:"
echo "  $OUT_STEM.xlsx"
echo "  ${OUT_STEM}_crm.csv"
echo "  $OUT_STEM.json"
