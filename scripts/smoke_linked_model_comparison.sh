#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEMP_ROOT="${TMPDIR:-/tmp}"

if [[ "${1:-}" == "--help" ]]; then
  printf '%s\n' \
    'Usage: scripts/smoke_linked_model_comparison.sh [output-directory]' \
    'Requires installed backend requirements, Python Playwright and cached Chromium.' \
    'Uses $TMPDIR/linked-model-venv when available; never installs dependencies or browsers.' \
    'SMOKE_PYTHON overrides Python; SMOKE_SKIP_BUILD=1 reuses frontend/dist.' \
    'PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH overrides the cached Chromium executable.'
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

finish() {
  local status="$?"
  trap - EXIT
  printf '%s\n' "$status" > "$OUTPUT_DIR/exit-code.txt"
  printf '{"exit_code":%s}\n' "$status" > "$OUTPUT_DIR/exit-status.json"
  if [[ ! -f "$OUTPUT_DIR/report.json" ]]; then
    printf '{"status":"failed","phase":"bootstrap","exit_code":%s,"error":"See run.log and build.log for details."}\n' "$status" > "$OUTPUT_DIR/report.json"
  fi
  printf '\nSmoke exit status: %s\nEvidence: %s\n' "$status" "$OUTPUT_DIR"
  exit "$status"
}
trap finish EXIT
exec > >(tee "$OUTPUT_DIR/run.log") 2>&1

if [[ -n "${SMOKE_PYTHON:-}" ]]; then
  PYTHON="$SMOKE_PYTHON"
elif [[ -x "$TEMP_ROOT/linked-model-venv/bin/python" ]]; then
  PYTHON="$TEMP_ROOT/linked-model-venv/bin/python"
elif [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/bin/python" ]]; then
  PYTHON="$VIRTUAL_ENV/bin/python"
else
  PYTHON="$(command -v python3)"
fi

printf 'Python: %s\nEvidence: %s\n' "$PYTHON" "$OUTPUT_DIR"
if [[ "${SMOKE_SKIP_BUILD:-0}" != "1" ]]; then
  (cd "$ROOT/frontend" && npm run build) > "$OUTPUT_DIR/build.log" 2>&1 || {
    cat "$OUTPUT_DIR/build.log"
    exit 1
  }
fi

"$PYTHON" - "$ROOT" "$OUTPUT_DIR" <<'PYTHON'
from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import socket
import subprocess
import sys
import time
import traceback
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen


ROOT = Path(sys.argv[1])
OUTPUT = Path(sys.argv[2])
SCREENSHOTS = OUTPUT / "screenshots"
SCREENSHOTS.mkdir(exist_ok=True)
REPORT = {
    "status": "running",
    "started_at": datetime.now(UTC).isoformat(),
    "application": "FastAPI with production-built Vue frontend",
    "root": str(ROOT),
    "output_directory": str(OUTPUT),
    "checks": [],
    "screenshots": [],
    "uploads": [],
    "downloads": [],
    "view_states": {},
    "browser_errors": {"console_errors": [], "page_errors": [], "server_errors": []},
    "application_log": str(OUTPUT / "app.log"),
}


def save_report():
    (OUTPUT / "report.json").write_text(
        json.dumps(REPORT, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def check(name, details=None):
    REPORT["checks"].append({"name": name, "status": "passed", "details": details})
    save_report()
    print(f"PASS {name}", flush=True)


def screenshot(page, name):
    path = SCREENSHOTS / f"{name}.png"
    page.screenshot(path=str(path), full_page=True)
    REPORT["screenshots"].append(str(path))
    save_report()


@contextmanager
def running_app(env):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    REPORT["base_url"] = base_url
    with (OUTPUT / "app.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        REPORT["application_pid"] = process.pid
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("FastAPI exited before health check; see app.log.")
                try:
                    with urlopen(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                raise RuntimeError("Timed out waiting for /api/health; see app.log.")
            check("real_fastapi_health", {"status": 200})
            yield base_url
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            REPORT["application_exit_code"] = process.returncode


def attach_monitors(context):
    def watch_page(page):
        def console_message(message):
            if message.type == "error":
                REPORT["browser_errors"]["console_errors"].append(
                    {"text": message.text, "location": message.location, "url": page.url}
                )

        page.on("console", console_message)
        page.on("pageerror", lambda error: REPORT["browser_errors"]["page_errors"].append({"error": str(error), "url": page.url}))
        page.on("response", lambda response: REPORT["browser_errors"]["server_errors"].append(
            {"status": response.status, "method": response.request.method, "url": response.url}
        ) if response.status >= 500 else None)

    context.on("page", watch_page)


def upload_model(page, base_url, asset_id, path):
    from playwright.sync_api import expect

    page.goto(f"{base_url}/assets/{asset_id}")
    form = page.locator("#asset-model-form")
    expect(form).to_be_visible()
    form.locator('input[type="file"]').set_input_files(str(path))
    with page.expect_navigation(wait_until="load"):
        with page.expect_response(lambda response: response.request.method == "PUT" and urlsplit(response.url).path == f"/api/assets/{asset_id}/model") as response_info:
            form.locator('button[type="submit"]').click()
    response = response_info.value
    if response.status != 200:
        raise AssertionError(f"Model upload failed: HTTP {response.status} for {asset_id}")
    metadata = response.json()
    expect(page.locator("#asset-model-preview")).to_contain_text(path.name)
    REPORT["uploads"].append({"asset_id": asset_id, "filename": path.name, "status": response.status, "metadata": metadata})
    check("upload_original_model", {"asset_id": asset_id, "filename": path.name})
    return metadata


def verify():
    raise RuntimeError("Linked model comparison UI selector contract is not yet available.")


save_report()
exit_code = 1
try:
    verify()
    REPORT["status"] = "passed"
    exit_code = 0
except BaseException as error:
    REPORT["status"] = "failed"
    REPORT["error"] = {"type": type(error).__name__, "message": str(error), "traceback": traceback.format_exc()}
    print(REPORT["error"]["traceback"], file=sys.stderr, flush=True)
finally:
    REPORT["finished_at"] = datetime.now(UTC).isoformat()
    REPORT["exit_code"] = exit_code
    save_report()
    print(json.dumps(REPORT, ensure_ascii=False, indent=2), flush=True)
sys.exit(exit_code)
PYTHON
