#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEMP_ROOT="${TMPDIR:-/tmp}"

if [[ "${1:-}" == "--help" ]]; then
  printf '%s\n' \
    'Usage: scripts/smoke_linked_model_comparison.sh [output-directory]' \
    'Requires installed backend requirements, Python Playwright and cached Chromium.' \
    'SMOKE_PYTHON overrides Python; SMOKE_SKIP_BUILD=1 reuses frontend/dist.' \
    'SMOKE_STATIC_DIR selects an existing build when SMOKE_SKIP_BUILD=1.' \
    'PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH (or SMOKE_CHROMIUM) selects cached Chromium.' \
    'Only sanitized reports and cropped screenshots are retained; runtime logs are temporary.'
  exit 0
fi

mkdir -p "$TEMP_ROOT"
OUTPUT_DIR="${1:-${SMOKE_OUTPUT_DIR:-}}"
if [[ -z "$OUTPUT_DIR" ]]; then
  OUTPUT_DIR="$(mktemp -d "$TEMP_ROOT/linked-model-comparison-smoke-XXXXXXXX")"
else
  mkdir -p "$OUTPUT_DIR"
  OUTPUT_DIR="$(cd "$OUTPUT_DIR" && pwd)"
fi
PRIVATE_DIR="$(mktemp -d "$TEMP_ROOT/linked-model-runtime-XXXXXXXX")"
rm -f "$OUTPUT_DIR/report.json"

finish() {
  local status="$?"
  trap - EXIT
  rm -rf "$PRIVATE_DIR"
  printf '%s\n' "$status" > "$OUTPUT_DIR/exit-code.txt"
  if [[ ! -f "$OUTPUT_DIR/report.json" ]]; then
    printf '{"status":"failed","phase":"bootstrap","exit_code":%s}\n' "$status" > "$OUTPUT_DIR/report.json"
  fi
  printf 'Smoke exit status: %s\n' "$status"
  exit "$status"
}
trap finish EXIT
exec > >(tee "$OUTPUT_DIR/run.log") 2>&1

PYTHON="${SMOKE_PYTHON:-${VIRTUAL_ENV:+$VIRTUAL_ENV/bin/python}}"
PYTHON="${PYTHON:-$(command -v python3)}"
if [[ "${SMOKE_SKIP_BUILD:-0}" != "1" ]]; then
  if ! (cd "$ROOT/frontend" && npm run build) > "$PRIVATE_DIR/build.log" 2>&1; then
    printf 'FAIL frontend_build\n'
    exit 1
  fi
  printf 'PASS frontend_build\n'
else
  printf 'Reusing production frontend build\n'
fi

"$PYTHON" "$ROOT/scripts/smoke_linked_model_comparison.py" "$OUTPUT_DIR"
