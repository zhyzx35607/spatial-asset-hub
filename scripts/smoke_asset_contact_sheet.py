#!/usr/bin/env python3
"""复用联系表浏览器烟测，自动定位 Python Playwright 与现有 Chromium。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    sys.dont_write_bytecode = True
    environment = os.environ.copy()
    environment["PYTHON"] = sys.executable
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.setdefault("SMOKE_CONTACT_SHEET_MODE", "images")
    try:
        import playwright
        from playwright.sync_api import sync_playwright

        from smoke_scene_asset_gallery import _chromium_executable

        environment.setdefault(
            "SMOKE_PLAYWRIGHT_MODULE",
            str(Path(playwright.__file__).parent / "driver/package/index.mjs"),
        )
        if not environment.get("SMOKE_CHROMIUM") or environment.get(
            "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"
        ):
            with sync_playwright() as runtime:
                environment["PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"] = (
                    _chromium_executable(runtime)
                )
        return subprocess.call(
            [
                "node",
                str(ROOT / "frontend" / "smoke" / "asset-contact-sheet.mjs"),
                *sys.argv[1:],
            ],
            cwd=ROOT,
            env=environment,
        )
    except (ImportError, OSError, RuntimeError) as error:
        print(f"联系表烟测无法启动：{error}；本脚本不安装依赖或下载浏览器。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
