#!/usr/bin/env python3
"""Real-browser smoke test for persisted asset-model previews."""

from __future__ import annotations

import json
import os
import secrets
import socket
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from smoke_asset_model_preview_ui import (  # noqa: E402
    _assert_browser_clean,
    _assert_preview_png,
    _attach_browser_monitors,
    running_app,
)

ASSET_ID = "EQ-A105-001"
MODEL_PATH = ROOT / "backend/sample_data/models/workstation.obj"


def _open_asset_from_list(page, base_url: str):
    from playwright.sync_api import expect

    page.goto(f"{base_url}/")
    page.get_by_role("button", name="资产借还与到期", exact=True).click()
    page.get_by_label("搜索设备").fill(ASSET_ID)
    row = page.locator(
        ".checkout-center > .checkout-assets-heading ~ .table-wrap table.checkout-table"
    ).locator("tbody tr").filter(has_text=ASSET_ID)
    expect(row).to_be_visible()
    return row


def _verify_detail_preview(page) -> dict[str, object]:
    from playwright.sync_api import expect

    preview = page.locator("#asset-model-preview")
    expect(preview).to_contain_text("workstation.obj")
    return _assert_preview_png(page, preview.locator("img"))


def verify() -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm run build。")
    if not MODEL_PATH.is_file():
        raise RuntimeError(f"缺少烟测模型文件：{MODEL_PATH}")

    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()
    temp_root.mkdir(parents=True, exist_ok=True)
    evidence_dir = Path(
        tempfile.mkdtemp(prefix="spatial-asset-ci-recovery-", dir=temp_root)
    )
    log_path = evidence_dir / "uvicorn.log"
    report_path = evidence_dir / "report.json"
    screenshot_names = [
        "01-detail-after-upload.png",
        "02-list-thumbnail-after-upload.png",
        "03-detail-after-refresh.png",
    ]
    screenshots: list[str] = []
    checks: list[str] = []
    failures = {"console_errors": [], "page_errors": [], "server_errors": []}
    report: dict[str, object] = {
        "status": "failed",
        "verified_at": datetime.now(UTC).isoformat(),
        "asset_id": ASSET_ID,
        "model_file": MODEL_PATH.name,
        "evidence_dir": str(evidence_dir),
        "uvicorn_log": str(log_path),
        "screenshots": screenshots,
        "checks": checks,
        "png_checks": {},
    }

    username = "spatial-asset-ci-recovery-admin"
    password = secrets.token_urlsafe(32)
    users = {username: {"password": password, "role": "admin"}}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    env = {
        **os.environ,
        "SPATIAL_HUB_DB_PATH": str(evidence_dir / "spatial-asset-smoke.sqlite3"),
        "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
        "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
        "SPATIAL_HUB_COOKIE_SECURE": "false",
        "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
    }
    chrome_temp_fd = os.open(temp_root, os.O_RDONLY | os.O_DIRECTORY)
    chrome_env = {
        **os.environ,
        "TMPDIR": f"/proc/{os.getpid()}/fd/{chrome_temp_fd}",
    }

    try:
        with sync_playwright() as playwright:
            chromium_path = Path(
                os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
                or playwright.chromium.executable_path
            )
            if not chromium_path.is_file():
                raise RuntimeError(f"找不到缓存的 Chromium：{chromium_path}")
            browser = playwright.chromium.launch(
                executable_path=str(chromium_path), env=chrome_env
            )
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 1000})
                _attach_browser_monitors(context, failures)
                page = context.new_page()
                with running_app(port, env, log_path) as base_url:
                    page.goto(f"{base_url}/auth/login?next=%2F")
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(f"{base_url}/")

                    row = _open_asset_from_list(page, base_url)
                    with page.expect_navigation(wait_until="load"):
                        row.locator("a.checkout-asset-link").click()
                    expect(page).to_have_url(f"{base_url}/assets/{ASSET_ID}")
                    expect(page.locator("#asset-model-form")).to_be_visible()
                    checks.append("真实登录后从资产列表搜索并打开 EQ-A105-001 详情")

                    form = page.locator("#asset-model-form")
                    form.locator('input[type="file"]').set_input_files(
                        str(MODEL_PATH)
                    )
                    upload_button = form.get_by_role(
                        "button", name="导入模型", exact=True
                    )
                    upload_button.wait_for(state="visible")
                    with page.expect_navigation(wait_until="load"):
                        with page.expect_response(
                            lambda response: response.request.method == "PUT"
                            and urlsplit(response.url).path
                            == f"/api/assets/{ASSET_ID}/model"
                        ) as upload_info:
                            upload_button.click()
                    upload_response = upload_info.value
                    if upload_response.status != 200:
                        raise AssertionError(
                            f"模型上传接口返回 HTTP {upload_response.status}。"
                        )
                    detail_png = _verify_detail_preview(page)
                    checks.append("上传 OBJ 后详情页返回有效 PNG 预览")
                    detail_screenshot = evidence_dir / screenshot_names[0]
                    page.screenshot(path=str(detail_screenshot), full_page=True)
                    screenshots.append(str(detail_screenshot))

                    row = _open_asset_from_list(page, base_url)
                    card = row.locator(".asset-model-preview")
                    expect(card).to_contain_text("workstation.obj")
                    expect(card).to_contain_text("OBJ")
                    list_png = _assert_preview_png(page, card.locator("img"))
                    list_screenshot = evidence_dir / screenshot_names[1]
                    page.screenshot(path=str(list_screenshot), full_page=True)
                    screenshots.append(str(list_screenshot))
                    checks.append("资产借还列表显示 OBJ 文件信息和有效 PNG 缩略图")

                    page.reload(wait_until="load")
                    refreshed_row = _open_asset_from_list(page, base_url)
                    refreshed_card = refreshed_row.locator(".asset-model-preview")
                    expect(refreshed_card).to_contain_text("workstation.obj")
                    refreshed_list_png = _assert_preview_png(
                        page, refreshed_card.locator("img")
                    )
                    with page.expect_navigation(wait_until="load"):
                        refreshed_row.locator("a.checkout-asset-link").click()
                    expect(page).to_have_url(f"{base_url}/assets/{ASSET_ID}")
                    refreshed_detail_png = _verify_detail_preview(page)
                    refresh_screenshot = evidence_dir / screenshot_names[2]
                    page.screenshot(path=str(refresh_screenshot), full_page=True)
                    screenshots.append(str(refresh_screenshot))
                    checks.append("刷新后列表缩略图和重新打开的详情预览仍可正常读取")

                    _assert_browser_clean(failures)
                context.close()
            finally:
                browser.close()

        report.update(
            {
                "status": "passed",
                "upload_status": upload_response.status,
                "png_checks": {
                    "detail_after_upload": detail_png,
                    "list_after_upload": list_png,
                    "list_after_refresh": refreshed_list_png,
                    "detail_after_refresh": refreshed_detail_png,
                },
                "browser_errors": failures,
            }
        )
        return report
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
        report["browser_errors"] = failures
        raise
    finally:
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"烟测产物目录：{evidence_dir}", file=sys.stderr)
        os.close(chrome_temp_fd)


def main() -> None:
    try:
        print(json.dumps(verify(), ensure_ascii=False, indent=2))
    except ImportError as error:
        print(f"缺少 Python 浏览器依赖（{error}），请使用预装 Playwright 环境。", file=sys.stderr)
        raise SystemExit(1) from error
    except Exception as error:
        print(f"空间资产 CI 恢复真实浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
