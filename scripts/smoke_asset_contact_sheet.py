#!/usr/bin/env python3
"""串联 SVG 联系表与离线 HTML 目录烟测，复用现有浏览器。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    sys.dont_write_bytecode = True
    environment = os.environ.copy()
    environment["PYTHON"] = sys.executable
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.setdefault("SMOKE_CONTACT_SHEET_MODE", "images")
    environment["TMPDIR"] = environment.get("TMPDIR") or tempfile.gettempdir()
    output_dir = (
        ROOT
        / (
            (sys.argv[1] if len(sys.argv) > 1 else "")
            or environment.get("SMOKE_OUTPUT_DIR")
            or str(Path(environment["TMPDIR"]) / "asset-contact-sheet-smoke")
        )
    ).resolve()
    environment["SMOKE_OUTPUT_DIR"] = str(output_dir)
    try:
        import playwright
        from playwright.sync_api import sync_playwright

        from smoke_scene_asset_gallery import _chromium_executable

        environment.setdefault(
            "SMOKE_PLAYWRIGHT_MODULE",
            str(Path(playwright.__file__).parent / "driver/package/index.mjs"),
        )
        if environment.get("SMOKE_CHROMIUM") and not environment.get(
            "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"
        ):
            environment["PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"] = environment[
                "SMOKE_CHROMIUM"
            ]
        else:
            with sync_playwright() as runtime:
                environment["PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"] = (
                    _chromium_executable(runtime)
                )
        result = subprocess.call(
            [
                "node",
                str(ROOT / "frontend" / "smoke" / "asset-contact-sheet.mjs"),
                *sys.argv[1:],
            ],
            cwd=ROOT,
            env=environment,
        )
        if result:
            return result
        environment["SMOKE_OUTPUT_DIR"] = str(output_dir / "catalog")
        return subprocess.call(
            [sys.executable, str(ROOT / "scripts" / "smoke_asset_preview_catalog.py")],
            cwd=ROOT,
            env=environment,
        )
    except (ImportError, OSError, RuntimeError) as error:
        print(f"联系表烟测无法启动：{error}；本脚本不安装依赖或下载浏览器。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
