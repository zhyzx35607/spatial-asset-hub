#!/usr/bin/env python3
"""用真实浏览器验证房间场景资产画廊、模型下载及原文件下载回归。"""

from __future__ import annotations

import json
import os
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
ROOM_CODE = "STK-101"
ASSET_IDS = [f"EQ-STK-101-{suffix:03d}" for suffix in range(1, 6)]
MODEL_ASSET_ID = ASSET_IDS[0]
MODEL_SAMPLE = ROOT / "backend/sample_data/models/workstation.obj"
ORIGINAL_SAMPLE = ROOT / "examples/asset_download/sample-triangle.stl"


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
                    raise RuntimeError("FastAPI 启动失败，请检查临时运行日志。")
                try:
                    with urlopen(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                raise RuntimeError("等待 FastAPI 启动超时。")
            yield base_url
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def _chromium_executable(playwright) -> str:
    configured = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
    if configured:
        executable = Path(configured).expanduser()
        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise RuntimeError(f"指定的 Chromium 不可执行：{executable}")
        return str(executable)

    cache_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
        or Path.home() / ".cache/ms-playwright"
    ).expanduser()
    candidates = [Path(playwright.chromium.executable_path)]
    for pattern in (
        "chromium-*/chrome-linux*/chrome",
        "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell",
        "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-win*/chrome.exe",
    ):
        candidates.extend(sorted(cache_path.glob(pattern), reverse=True))
    for executable in candidates:
        if executable.is_file() and os.access(executable, os.X_OK):
            return str(executable)
    raise RuntimeError(
        "未找到现有 Chromium；请设置 PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH "
        "或 PLAYWRIGHT_BROWSERS_PATH。本脚本不会下载浏览器。"
    )


def _record_server_error(response, failures: dict[str, list[str]]) -> None:
    if response.status >= 500:
        failures["server_errors"].append(
            f"{response.status} {response.request.method} {urlsplit(response.url).path}"
        )


def _attach_browser_monitors(context, failures: dict[str, list[str]]) -> None:
    def watch_page(page) -> None:
        page.on(
            "console",
            lambda message: failures["console_errors"].append(message.text)
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: failures["page_errors"].append(str(error)))

    context.on("page", watch_page)
    context.on("response", lambda response: _record_server_error(response, failures))


def _api_json(response, failures: dict[str, list[str]]) -> dict | list:
    if response.status >= 500:
        failures["server_errors"].append(
            f"{response.status} API {urlsplit(response.url).path}"
        )
    if response.status != 200:
        raise AssertionError(
            f"真实 API 返回 HTTP {response.status}：{response.url} {response.text()[:500]}"
        )
    return response.json()


def _upload_file(page, base_url: str, endpoint: str, source: Path, failures):
    response = page.request.put(
        f"{base_url}/api/assets/{MODEL_ASSET_ID}/{endpoint}",
        multipart={
            "file": {
                "name": source.name,
                "mimeType": "application/octet-stream",
                "buffer": source.read_bytes(),
            }
        },
    )
    return _api_json(response, failures)


def _assert_thumbnail(thumbnail, thumbnail_url: str) -> dict:
    thumbnail.scroll_into_view_if_needed()
    thumbnail.wait_for(state="visible")
    image = thumbnail.evaluate(
        """async (image) => {
          await image.decode();
          const response = await fetch(image.currentSrc);
          const bytes = new Uint8Array(await response.arrayBuffer());
          return {
            src: image.currentSrc,
            complete: image.complete,
            width: image.naturalWidth,
            height: image.naturalHeight,
            status: response.status,
            content_type: response.headers.get('content-type') || '',
            bytes: bytes.length,
            png_signature: [137, 80, 78, 71, 13, 10, 26, 10]
              .every((value, index) => bytes[index] === value),
          };
        }"""
    )
    if (
        not image["complete"]
        or image["width"] <= 0
        or image["height"] <= 0
        or image["status"] != 200
        or not image["content_type"].startswith("image/png")
        or image["bytes"] <= 100
        or not image["png_signature"]
        or urlsplit(image["src"]).path != urlsplit(thumbnail_url).path
    ):
        raise AssertionError(f"画廊缩略图未成功解码为真实模型 PNG：{image}")
    return image


def _download_and_compare(page, button, source: Path, destination: Path) -> dict:
    with page.expect_download() as download_info:
        button.click()
    download = download_info.value
    failure = download.failure()
    if failure:
        raise AssertionError(f"浏览器下载失败：{failure}")
    download.save_as(str(destination))
    if download.suggested_filename != source.name:
        raise AssertionError(
            f"下载文件名错误：{download.suggested_filename}，预期 {source.name}。"
        )
    data = destination.read_bytes()
    if data != source.read_bytes() or data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise AssertionError(f"{source.name} 下载内容不是对应的原始文件字节。")
    return {
        "filename": download.suggested_filename,
        "bytes": len(data),
        "matches_source_bytes": True,
    }


def _find_empty_room(page, base_url: str, failures) -> dict:
    rooms = _api_json(page.request.get(f"{base_url}/api/rooms"), failures)
    candidates = sorted(
        rooms,
        key=lambda room: (room["room_code"] != "A101", room["room_code"]),
    )
    for room in candidates:
        if room["room_code"] == ROOM_CODE:
            continue
        inventory = _api_json(
            page.request.get(f"{base_url}/api/rooms/{room['id']}/inventory"),
            failures,
        )
        if inventory["counts"]["total"] == 0 and not inventory["assets"]:
            return room
    raise AssertionError("真实种子数据中未找到用于验证空场景的无设备房间。")


def verify() -> dict:
    from playwright.sync_api import expect, sync_playwright

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm run build。")
    if not os.environ.get("TMPDIR"):
        raise RuntimeError("请设置 TMPDIR；数据库、fixture 与下载文件只写入该临时目录。")
    for source in (MODEL_SAMPLE, ORIGINAL_SAMPLE):
        if not source.is_file():
            raise RuntimeError(f"缺少仓库中的脱敏烟测样例：{source}")

    username = "scene-asset-gallery-smoke-admin"
    password = secrets.token_urlsafe(32)
    users = {username: {"password": password, "role": "admin"}}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    checks: list[str] = []
    failures: dict[str, list[str]] = {
        "console_errors": [],
        "page_errors": [],
        "server_errors": [],
    }
    with tempfile.TemporaryDirectory(
        prefix="scene-asset-gallery-", dir=os.environ["TMPDIR"]
    ) as temp_dir:
        work_dir = Path(temp_dir)
        fixture_dir = work_dir / "fixtures"
        fixture_dir.mkdir()
        model_path = fixture_dir / MODEL_SAMPLE.name
        original_path = fixture_dir / ORIGINAL_SAMPLE.name
        model_path.write_bytes(MODEL_SAMPLE.read_bytes())
        original_path.write_bytes(ORIGINAL_SAMPLE.read_bytes())
        download_dir = work_dir / "downloads"
        download_dir.mkdir()
        log_path = work_dir / "app.log"
        env = {
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "SPATIAL_HUB_DB_PATH": str(work_dir / "scene-asset-gallery.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
        }
        try:
            with running_app(port, env, log_path) as base_url, sync_playwright() as playwright:
                    browser = playwright.chromium.launch(
                        executable_path=_chromium_executable(playwright),
                        downloads_path=str(download_dir),
                    )
                    try:
                        context = browser.new_context(
                            viewport={"width": 1440, "height": 1000},
                            accept_downloads=True,
                        )
                        try:
                            _attach_browser_monitors(context, failures)
                            page = context.new_page()
                            page.set_default_timeout(15_000)
                            page.goto(
                                f"{base_url}/auth/login?{urlencode({'next': '/'})}"
                            )
                            page.get_by_label("账号").fill(username)
                            page.get_by_label("密码").fill(password)
                            page.get_by_role("button", name="登录", exact=True).click()
                            expect(page).to_have_url(base_url + "/")
                            checks.append("真实登录表单进入生产构建的房间设备清单")

                            model = _upload_file(
                                page, base_url, "model", model_path, failures
                            )
                            _upload_file(
                                page, base_url, "original-file", original_path, failures
                            )
                            if not model.get("thumbnail_url") or not model.get("download_url"):
                                raise AssertionError("真实模型上传未返回缩略图和模型源文件地址。")

                            page.get_by_test_id("room-assets-tab").click()
                            inventory_page = page.locator(".room-assets-page")
                            expect(
                                inventory_page.get_by_role("heading", name="房间设备清单", exact=True)
                            ).to_be_visible()
                            room_picker = inventory_page.get_by_label("选择房间")
                            room_picker.select_option(label="STK-101 · 房间盘点演示间")
                            expect(inventory_page.locator(".selected-room-line")).to_contain_text(ROOM_CODE)
                            room_id = room_picker.input_value()
                            inventory = _api_json(
                                page.request.get(f"{base_url}/api/rooms/{room_id}/inventory"),
                                failures,
                            )
                            if {asset["asset_id"] for asset in inventory["assets"]} != set(ASSET_IDS):
                                raise AssertionError("STK-101 未包含预期的五项脱敏示例资产。")

                            gallery = page.get_by_test_id("scene-asset-gallery")
                            expect(gallery).to_be_visible()
                            cards = gallery.get_by_test_id("scene-asset-card")
                            expect(cards).to_have_count(len(ASSET_IDS))
                            for asset in inventory["assets"]:
                                card = gallery.locator(
                                    f".scene-asset-card[data-asset-id='{asset['asset_id']}']"
                                )
                                for value in (
                                    asset["asset_id"], asset["name"], asset["asset_type"],
                                    asset["serial_number"],
                                ):
                                    if value:
                                        expect(card).to_contain_text(value)
                                expect(
                                    card.get_by_role("link", name="打开详情 ↗", exact=True)
                                ).to_have_attribute("href", asset["asset_url"])
                            checks.append("画廊展示五项关联资产的编号、名称、类型、序列号与详情入口")

                            model_card = gallery.locator(
                                f".scene-asset-card[data-asset-id='{MODEL_ASSET_ID}']"
                            )
                            expect(model_card).to_contain_text(model_path.name)
                            expect(model_card).to_contain_text("OBJ")
                            thumbnail = _assert_thumbnail(
                                model_card.locator("img"), model["thumbnail_url"]
                            )
                            checks.append("OBJ 模型缩略图成功解码，真实端点返回非空 PNG")

                            no_model_card = gallery.locator(
                                f".scene-asset-card[data-asset-id='{ASSET_IDS[-1]}']"
                            )
                            placeholder = no_model_card.get_by_test_id(
                                "scene-asset-thumbnail-placeholder"
                            )
                            expect(placeholder).to_contain_text("暂无预览图")
                            expect(placeholder).to_contain_text("尚未关联模型")
                            expect(no_model_card.locator("img")).to_have_count(0)
                            checks.append("未关联模型的资产显示清晰占位提示且不渲染损坏图片")

                            screenshot_path = (
                                Path(os.environ["TMPDIR"])
                                / "scene-asset-gallery-smoke.png"
                            )
                            page.screenshot(path=str(screenshot_path), full_page=True)

                            model_download = _download_and_compare(
                                page,
                                model_card.get_by_test_id(f"scene-asset-download-{MODEL_ASSET_ID}"),
                                model_path,
                                download_dir / "gallery-workstation.obj",
                            )
                            checks.append("真实画廊下载按钮导出 OBJ 模型源文件，文件名与字节完全一致")
                            table_row = inventory_page.locator(".asset-table tbody tr").filter(
                                has_text=MODEL_ASSET_ID
                            )
                            table_button = table_row.get_by_role(
                                "button", name="下载原文件", exact=True
                            )
                            expect(table_button).to_be_enabled()
                            original_download = _download_and_compare(
                                page,
                                table_button,
                                original_path,
                                download_dir / "table-sample-triangle.stl",
                            )
                            checks.append("原清单下载仍导出独立 STL 原文件，与模型下载互不混淆")

                            empty_room = _find_empty_room(page, base_url, failures)
                            room_picker.select_option(str(empty_room["id"]))
                            expect(inventory_page.locator(".selected-room-line")).to_contain_text(
                                empty_room["room_code"]
                            )
                            expect(gallery.get_by_test_id("scene-asset-card")).to_have_count(0)
                            expect(page.get_by_test_id("scene-asset-gallery-empty")).to_contain_text(
                                "当前房间场景暂无关联资产"
                            )
                            checks.append("切换真实无设备房间后清空旧卡片并显示空场景提示")
                            page.wait_for_load_state("networkidle")
                        finally:
                            context.close()
                    finally:
                        browser.close()
            problems = [f"{name}: {items}" for name, items in failures.items() if items]
            if problems:
                raise AssertionError("浏览器错误或服务端 5xx：" + "；".join(problems))
        except Exception as error:
            log_tail = log_path.read_text(encoding="utf-8")[-3000:] if log_path.exists() else ""
            raise RuntimeError(
                f"{error}\n浏览器监控：{json.dumps(failures, ensure_ascii=False)}"
                f"\nFastAPI 临时日志：\n{log_tail}"
            ) from error

    return {
        "result": "场景资产预览画廊真实浏览器烟测通过",
        "verified_at": datetime.now(UTC).isoformat(),
        "room_code": ROOM_CODE,
        "empty_room_code": empty_room["room_code"],
        "checks": checks,
        "thumbnail": {"width": thumbnail["width"], "height": thumbnail["height"]},
        "model_download": model_download,
        "original_file_download": original_download,
        "browser_errors": failures,
        "screenshot": str(screenshot_path),
    }


def main() -> None:
    try:
        print(json.dumps(verify(), ensure_ascii=False, indent=2))
    except ImportError as error:
        print(f"缺少 Python 浏览器依赖（{error}），请使用预装 Playwright 环境。", file=sys.stderr)
        raise SystemExit(1) from error
    except Exception as error:
        print(f"场景资产画廊真实浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
