#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -z "${TMPDIR:-}" ]]; then
  echo "请先将 TMPDIR 设置为专用临时目录，再运行模型尺寸烟测。" >&2
  exit 2
fi
TMP_ROOT="$TMPDIR"
mkdir -p "$TMP_ROOT"
WORK_DIR="$(mktemp -d "$TMP_ROOT/model-dimensions-smoke.XXXXXX")"
trap 'rm -rf "$WORK_DIR"' EXIT

if [[ -z "${SMOKE_STATIC_DIR:-}" ]]; then
  cp -a "$ROOT/frontend" "$WORK_DIR/frontend"
  (
    cd "$WORK_DIR/frontend"
    npm ci
    npm run build
  )
  export SMOKE_STATIC_DIR="$WORK_DIR/frontend/dist"
fi

PYTHON="${PYTHON:-python3}"
"$PYTHON" -m venv "$WORK_DIR/venv"
VENV_PYTHON="$WORK_DIR/venv/bin/python"
"$VENV_PYTHON" -m pip install --disable-pip-version-check \
  -r "$ROOT/backend/requirements.txt" playwright

export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-${HOME}/.cache/ms-playwright}"
"$VENV_PYTHON" "$ROOT/scripts/smoke_model_dimensions.py"
