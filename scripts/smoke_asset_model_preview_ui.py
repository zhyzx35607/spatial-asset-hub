#!/usr/bin/env python3
"""用真实浏览器验证资产模型预览、列表缩略图及不支持格式回退。"""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSTATION_ID = "EQ-A105-001"
CAMERA_ID = "EQ-A105-002"


@contextmanager
def running_app(port: int, env: dict[str, str], log_path: Path):
    base_url = f"http://127.0.0.1:{port}"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "backend.app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(
                        f"应用启动失败：{log_path.read_text(encoding='utf-8')[-3000:]}"
                    )
                try:
                    with urlopen(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                raise RuntimeError("等待应用启动超时。")
            yield base_url
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def _attach_browser_monitors(context, failures: dict[str, list[str]]) -> None:
    def watch_page(page) -> None:
        page.on(
            "console",
            lambda message: failures["console_errors"].append(message.text)
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: failures["page_errors"].append(str(error)))
        page.on(
            "response",
            lambda response: failures["server_errors"].append(
                f"{response.status} {response.request.method} {urlsplit(response.url).path}"
            )
            if response.status >= 500
            else None,
        )

    context.on("page", watch_page)


def _assert_browser_clean(failures: dict[str, list[str]]) -> None:
    problems = [f"{name}: {items}" for name, items in failures.items() if items]
    if problems:
        raise AssertionError("浏览器错误或服务端 5xx：" + "；".join(problems))


def _open_asset_from_list(page, asset_id: str, base_url: str) -> None:
    page.goto(f"{base_url}/")
    page.get_by_role("button", name="资产借还与到期", exact=True).click()
    page.get_by_label("搜索设备").fill(asset_id)
    catalog = page.locator(
        ".checkout-center > .checkout-assets-heading ~ .table-wrap table.checkout-table"
    )
    row = catalog.locator("tbody tr").filter(has_text=asset_id)
    link = row.locator("a.checkout-asset-link").first
    link.wait_for(state="visible")
    link.click()
    page.wait_for_url(f"{base_url}/assets/{asset_id}")
    page.locator("#asset-model-form").wait_for(state="visible")


def _upload_model(page, asset_id: str, model_path: Path) -> int:
    form = page.locator("#asset-model-form")
    form.locator('input[type="file"]').set_input_files(str(model_path))
    upload_button = form.get_by_role(
        "button", name=re.compile(r"^(?:导入模型|替换模型)$")
    )
    upload_button.wait_for(state="visible")
    with page.expect_navigation(wait_until="load"):
        with page.expect_response(
            lambda response: response.request.method == "PUT"
            and urlsplit(response.url).path == f"/api/assets/{asset_id}/model"
        ) as response_info:
            upload_button.click()
    response = response_info.value
    if response.status != 200:
        raise AssertionError(f"模型上传接口返回 HTTP {response.status}。")
    return response.status


def _assert_preview_png(page, preview) -> dict[str, object]:
    preview.wait_for(state="visible")
    image_info = preview.evaluate(
        """async (image) => {
          await image.decode();
          const response = await fetch(image.currentSrc);
          const blob = await response.blob();
          const bytes = new Uint8Array(await blob.arrayBuffer());
          return {
            complete: image.complete,
            width: image.naturalWidth,
            height: image.naturalHeight,
            contentType: response.headers.get('content-type') || '',
            byteLength: bytes.length,
            hasPngSignature: [137, 80, 78, 71, 13, 10, 26, 10]
              .every((value, index) => bytes[index] === value),
          };
        }"""
    )
    if (
        not image_info["complete"]
        or image_info["width"] <= 0
        or image_info["height"] <= 0
        or not image_info["contentType"].startswith("image/png")
        or image_info["byteLength"] <= 100
        or not image_info["hasPngSignature"]
    ):
        raise AssertionError(f"模型预览不是有效的非空 PNG：{image_info}")
    return image_info


def verify() -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm run build。")

    workstation_model = ROOT / "backend/sample_data/models/workstation.obj"
    camera_model = ROOT / "backend/sample_data/models/camera.ply"
    for model_path in (workstation_model, camera_model):
        if not model_path.is_file():
            raise RuntimeError(f"缺少烟测模型文件：{model_path}")

    username = "asset-model-preview-smoke-admin"
    password = secrets.token_urlsafe(32)
    users = {username: {"password": password, "role": "admin"}}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    checks: list[str] = []
    upload_statuses: list[int] = []
    screenshot_dir = ROOT / "artifacts/asset-model-preview-ui"
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    screenshots: list[str] = []
    failures = {"console_errors": [], "page_errors": [], "server_errors": []}
    with tempfile.TemporaryDirectory(
        prefix="asset-model-preview-ui-", dir=tempfile.gettempdir()
    ) as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "asset-model-preview.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
        }
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
            )
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 1000})
                _attach_browser_monitors(context, failures)
                page = context.new_page()
                with running_app(port, env, work_dir / "app.log") as base_url:
                    page.goto(
                        f"{base_url}/auth/login?{urlencode({'next': '/'})}"
                    )
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")
                    session_user = page.evaluate(
                        "async () => await (await fetch('/auth/me')).json()"
                    )
                    if session_user != {"username": username, "role": "admin"}:
                        raise AssertionError(f"登录会话身份异常：{session_user}")

                    _open_asset_from_list(page, WORKSTATION_ID, base_url)
                    upload_statuses.append(
                        _upload_model(page, WORKSTATION_ID, workstation_model)
                    )
                    detail_preview = page.locator("#asset-model-preview img")
                    expect(page.locator("#asset-model-preview")).to_contain_text(
                        "workstation.obj"
                    )
                    workstation_png = _assert_preview_png(page, detail_preview)
                    screenshot_path = screenshot_dir / "01-model-detail-preview.png"
                    page.screenshot(path=str(screenshot_path), full_page=True)
                    screenshots.append(screenshot_path.relative_to(ROOT).as_posix())
                    checks.append("从资产列表打开工作站详情，导入 OBJ 并确认详情预览为有效 PNG")

                    _open_asset_from_list(page, CAMERA_ID, base_url)
                    upload_statuses.append(
                        _upload_model(page, CAMERA_ID, camera_model)
                    )
                    detail_fallback = page.locator("#asset-model-preview")
                    expect(detail_fallback).to_contain_text("camera.ply")
                    expect(detail_fallback).to_contain_text("PLY")
                    expect(detail_fallback).to_contain_text("暂不支持预览")
                    expect(detail_fallback.locator("img")).to_have_count(0)
                    checks.append("导入 PLY 后在详情显示文件名、格式与不支持预览提示")

                    page.goto(f"{base_url}/")
                    page.get_by_role("button", name="资产借还与到期", exact=True).click()
                    page.get_by_label("搜索设备").fill(WORKSTATION_ID)
                    catalog = page.locator(
                        ".checkout-center > .checkout-assets-heading ~ .table-wrap table.checkout-table"
                    )
                    workstation_row = catalog.locator("tbody tr").filter(
                        has_text=WORKSTATION_ID
                    )
                    workstation_card = workstation_row.locator(
                        ".asset-model-preview"
                    )
                    expect(workstation_card).to_contain_text("workstation.obj")
                    expect(workstation_card).to_contain_text("OBJ")
                    thumbnail = workstation_card.locator("img")
                    list_png = _assert_preview_png(page, thumbnail)
                    screenshot_path = screenshot_dir / "02-asset-list-thumbnail.png"
                    page.screenshot(path=str(screenshot_path), full_page=True)
                    screenshots.append(screenshot_path.relative_to(ROOT).as_posix())
                    with page.expect_popup() as popup_info:
                        thumbnail.click()
                    popup = popup_info.value
                    popup.wait_for_url(f"{base_url}/assets/{WORKSTATION_ID}")
                    expect(popup.locator("#asset-model-form")).to_be_visible()
                    checks.append("列表显示 OBJ 缩略图，点击缩略图会打开对应资产详情")
                    popup.close()

                    page.get_by_label("搜索设备").fill(CAMERA_ID)
                    camera_row = catalog.locator("tbody tr").filter(has_text=CAMERA_ID)
                    camera_card = camera_row.locator(".asset-model-preview")
                    expect(camera_card).to_contain_text("camera.ply")
                    expect(camera_card).to_contain_text("PLY")
                    expect(camera_card).to_contain_text("暂不支持预览")
                    expect(camera_card.locator("img")).to_have_count(0)
                    screenshot_path = screenshot_dir / "03-unsupported-format.png"
                    page.screenshot(path=str(screenshot_path), full_page=True)
                    screenshots.append(screenshot_path.relative_to(ROOT).as_posix())
                    checks.append("列表对 PLY 显示文件名、格式与不支持预览提示，不渲染缩略图")

                    page.get_by_label("搜索设备").fill(WORKSTATION_ID)
                    workstation_row = catalog.locator("tbody tr").filter(
                        has_text=WORKSTATION_ID
                    )
                    with page.expect_navigation(wait_until="load"):
                        workstation_row.locator("a.checkout-asset-link").click()
                    expect(page).to_have_url(f"{base_url}/assets/{WORKSTATION_ID}")
                    expect(page.locator("#asset-model-preview")).to_contain_text(
                        "workstation.obj"
                    )
                    checks.append("新增缩略图后，原有资产名称链接仍可打开资产详情")
                    _assert_browser_clean(failures)
                context.close()
            finally:
                browser.close()

    return {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI with production-built Vue frontend",
        "assets": [WORKSTATION_ID, CAMERA_ID],
        "checks": checks,
        "upload_statuses": upload_statuses,
        "png_checks": {"detail": workstation_png, "list": list_png},
        "screenshots": screenshots,
        "browser_errors": failures,
    }


def main() -> None:
    try:
        print(json.dumps(verify(), ensure_ascii=False, indent=2))
    except ImportError as error:
        print(f"缺少 Python 浏览器依赖（{error}），请使用预装 Playwright 环境。", file=sys.stderr)
        raise SystemExit(1) from error
    except Exception as error:
        print(f"资产模型预览真实浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
