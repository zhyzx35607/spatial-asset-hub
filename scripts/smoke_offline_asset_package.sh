#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT_DIR="$(mktemp -d "${TMPDIR:-/tmp}/spatial-offline-asset-package.XXXXXX")"

printf 'Offline asset package smoke artifacts: %s\n' "$OUTPUT_DIR"
python "${SCRIPT_DIR}/smoke_offline_asset_package.py" --output-dir "$OUTPUT_DIR"
