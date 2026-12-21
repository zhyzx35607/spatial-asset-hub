#!/usr/bin/env python3
"""用真实浏览器验证场景资产缩略图加载失败后的详情与回退路径。"""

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
MODEL_ASSET_ID = "EQ-STK-101-001"
MODEL_SAMPLE = ROOT / "backend/sample_data/models/workstation.obj"
EXPECTED_THUMBNAIL_FAILURE_STATUS = 503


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
                    raise RuntimeError("FastAPI 启动失败，请检查输出目录中的 backend.log。")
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


def _sanitize(value, sensitive: list[str]):
    if isinstance(value, str):
        for entry in sensitive:
            value = value.replace(entry, "[redacted]")
        return value
    if isinstance(value, list):
        return [_sanitize(entry, sensitive) for entry in value]
    if isinstance(value, dict):
        return {key: _sanitize(entry, sensitive) for key, entry in value.items()}
    return value


def _attach_browser_monitors(context, failures: dict[str, list[dict | str]], expected_paths: set[str]) -> None:
    def watch_page(page) -> None:
        page.on(
            "console",
            lambda message: failures["console_errors"].append(
                {"text": message.text, "url": message.location.get("url", "")}
            )
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: failures["page_errors"].append(str(error)))

    def watch_response(response) -> None:
        if response.status < 500:
            return
        path = urlsplit(response.url).path
        description = f"{response.status} {response.request.method} {path}"
        if path in expected_paths and response.status == EXPECTED_THUMBNAIL_FAILURE_STATUS:
            failures["expected_injected_thumbnail_failures"].append(description)
        else:
            failures["server_errors"].append(description)

    context.on("page", watch_page)
    context.on("response", watch_response)


def _assert_no_unexpected_browser_errors(failures: dict[str, list[dict | str]]) -> None:
    problems = []
    for name in ("console_errors", "page_errors", "server_errors"):
        if failures[name]:
            problems.append(f"{name}: {failures[name]}")
    if problems:
        raise AssertionError("浏览器错误或服务端 5xx：" + "；".join(problems))


def _api_json(response, failures: dict[str, list[dict | str]]) -> dict:
    if response.status >= 500:
        failures["server_errors"].append(
            f"{response.status} API {urlsplit(response.url).path}"
        )
    if response.status != 200:
        raise AssertionError(
            f"真实 API 返回 HTTP {response.status}：{response.url} {response.text()[:500]}"
        )
    return response.json()


def _assert_png(image, expected_thumbnail_url: str) -> dict:
    image.wait_for(state="visible")
    details = image.evaluate(
        """async (element) => {
          await element.decode();
          const response = await fetch(element.currentSrc);
          const bytes = new Uint8Array(await response.arrayBuffer());
          const canvas = document.createElement('canvas');
          canvas.width = element.naturalWidth;
          canvas.height = element.naturalHeight;
          const context = canvas.getContext('2d', { willReadFrequently: true });
          context.drawImage(element, 0, 0);
          const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
          let non_background_pixels = 0;
          const distinct_colors = new Set();
          for (let offset = 0; offset < pixels.length; offset += 4) {
            const red = pixels[offset];
            const green = pixels[offset + 1];
            const blue = pixels[offset + 2];
            if (red !== 246 || green !== 248 || blue !== 252) {
              non_background_pixels += 1;
            }
            if (offset % 64 === 0) {
              distinct_colors.add(`${red},${green},${blue}`);
            }
          }
          return {
            src: element.currentSrc,
            complete: element.complete,
            width: element.naturalWidth,
            height: element.naturalHeight,
            status: response.status,
            content_type: response.headers.get('content-type') || '',
            bytes: bytes.length,
            png_signature: [137, 80, 78, 71, 13, 10, 26, 10]
              .every((value, index) => bytes[index] === value),
            non_background_pixels,
            distinct_sampled_colors: distinct_colors.size,
          };
        }"""
    )
    if (
        not details["complete"]
        or details["width"] <= 0
        or details["height"] <= 0
        or details["status"] != 200
        or not details["content_type"].startswith("image/png")
        or details["bytes"] <= 100
        or not details["png_signature"]
        or details["non_background_pixels"] <= 100
        or details["distinct_sampled_colors"] <= 2
        or urlsplit(details["src"]).path != urlsplit(expected_thumbnail_url).path
    ):
        raise AssertionError(f"真实模型预览未解码为非空有效 PNG：{details}")
    return details


def _assert_page_rendered(page, label: str) -> dict:
    details = page.evaluate(
        """() => {
          const body = document.body;
          const bounds = body.getBoundingClientRect();
          const visible_text = (body.innerText || '').trim();
          const visible_elements = [...body.querySelectorAll('*')].filter((element) => {
            const rectangle = element.getBoundingClientRect();
            const style = getComputedStyle(element);
            return rectangle.width > 0 && rectangle.height > 0
              && style.visibility !== 'hidden' && style.display !== 'none';
          }).length;
          return {
            title: document.title,
            body_width: bounds.width,
            body_height: bounds.height,
            visible_text_length: visible_text.length,
            visible_elements,
          };
        }"""
    )
    if (
        details["body_width"] <= 0
        or details["body_height"] <= 0
        or details["visible_text_length"] == 0
        or details["visible_elements"] == 0
    ):
        raise AssertionError(f"{label} 页面内容为空白：{details}")
    return details


@contextmanager
def _changed_directory(path: Path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


def _verify_browser(work_dir: Path, output_dir: Path, static_dir: Path, report: dict, sensitive: list[str]) -> None:
    from playwright.sync_api import expect, sync_playwright

    username = "spatial-render-recovery-smoke-admin"
    password = secrets.token_urlsafe(32)
    session_secret = secrets.token_hex(32)
    sensitive.extend((username, password, session_secret))
    users = {username: {"password": password, "role": "admin"}}
    environment = {
        **os.environ,
        "TMPDIR": str(work_dir.parent),
        "TMP": str(work_dir.parent),
        "TEMP": str(work_dir.parent),
        "PYTHONDONTWRITEBYTECODE": "1",
        "SPATIAL_HUB_DB_PATH": str(work_dir / "spatial-render-recovery.sqlite3"),
        "SPATIAL_HUB_SESSION_SECRET": session_secret,
        "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
        "SPATIAL_HUB_COOKIE_SECURE": "false",
        "SPATIAL_HUB_STATIC_DIR": str(static_dir),
    }
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    failures: dict[str, list[dict | str]] = {
        "console_errors": [],
        "page_errors": [],
        "server_errors": [],
        "expected_injected_thumbnail_failures": [],
    }
    expected_paths: set[str] = set()
    report["browser_errors"] = failures
    # Chromium's process-singleton socket has a 108-byte Unix pathname limit.
    # The factory workspace can make an absolute TMPDIR long enough to exceed
    # that limit, so launch the browser from the isolated work directory with
    # relative temporary/XDG paths.  The working directory is still inside the
    # caller-provided TMPDIR, keeping every browser temporary file there.
    browser_environment = {
        **environment,
        "TMPDIR": ".",
        "TMP": ".",
        "TEMP": ".",
        "HOME": ".",
        "XDG_CONFIG_HOME": "./xdg-config",
        "XDG_CACHE_HOME": "./xdg-cache",
        "XDG_RUNTIME_DIR": "./xdg-runtime",
    }
    for directory in ("xdg-config", "xdg-cache", "xdg-runtime"):
        (work_dir / directory).mkdir()
    # Keep the short working directory until Chromium and its Playwright
    # driver have both shut down.  Some launch-time helpers resolve relative
    # XDG paths in the parent process as well as in Chromium itself.
    with _changed_directory(work_dir), sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=_chromium_executable(playwright),
            args=["--no-sandbox"],
            env=browser_environment,
        )
        try:
            with browser.new_context(
                service_workers="block", viewport={"width": 1440, "height": 1000}
            ) as context:
                _attach_browser_monitors(context, failures, expected_paths)
                context.set_default_timeout(20_000)
                page = context.new_page()
                with running_app(port, environment, work_dir / "backend.log") as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(f"{base_url}/")
                    expect(page.get_by_test_id("room-assets-tab")).to_be_visible()
                    report.setdefault("page_render_checks", {})["application"] = (
                        _assert_page_rendered(page, "空间资产管理")
                    )
                    session_user = page.evaluate(
                        "async () => await (await fetch('/auth/me')).json()"
                    )
                    if session_user != {"username": username, "role": "admin"}:
                        raise AssertionError(f"登录会话身份异常：{session_user}")
                    report["checks"].append("真实登录进入生产构建的空间资产管理界面")

                    page.goto(f"{base_url}/")
                    page.get_by_test_id("room-assets-tab").click()
                    inventory_page = page.locator(".room-assets-page")
                    room_picker = inventory_page.get_by_label("选择房间")
                    room_picker.select_option(label=f"{ROOM_CODE} · 房间盘点演示间")
                    expect(inventory_page.locator(".selected-room-line")).to_contain_text(ROOM_CODE)
                    table_row = inventory_page.locator(".asset-table tbody tr").filter(
                        has_text=MODEL_ASSET_ID
                    )
                    expect(table_row).to_contain_text("研发工作站")

                    with page.expect_popup() as detail_popup:
                        table_row.locator("a.detail-link").click()
                    detail_page = detail_popup.value
                    detail_page.wait_for_url(f"{base_url}/assets/{MODEL_ASSET_ID}")
                    model_form = detail_page.locator("#asset-model-form")
                    model_input = model_form.get_by_label("选择模型文件")
                    model_input.set_input_files(str(MODEL_SAMPLE))
                    detail_page.evaluate(
                        """expectedPath => {
                          const key = "__spatialAssetRenderRecoveryUpload";
                          localStorage.removeItem(key);
                          const originalFetch = window.fetch.bind(window);
                          window.fetch = async (...args) => {
                            const response = await originalFetch(...args);
                            const request = args[0];
                            const requestUrl = typeof request === "string" ? request : request.url;
                            const method = (args[1]?.method ?? request.method ?? "GET").toUpperCase();
                            const path = new URL(requestUrl, window.location.href).pathname;
                            if (method === "PUT" && path === expectedPath && response.ok) {
                              localStorage.setItem(key, JSON.stringify(await response.clone().json()));
                            }
                            return response;
                          };
                        }""",
                        f"/api/assets/{MODEL_ASSET_ID}/model",
                    )
                    with detail_page.expect_navigation(wait_until="load"):
                        with detail_page.expect_response(
                            lambda response: (
                                response.request.method == "PUT"
                                and urlsplit(response.url).path
                                == f"/api/assets/{MODEL_ASSET_ID}/model"
                            )
                        ) as upload_response:
                            model_form.get_by_role("button", name="导入模型").click()
                    if upload_response.value.status != 200:
                        raise AssertionError(
                            "资产详情中的模型表单上传失败，"
                            f"HTTP {upload_response.value.status}。"
                        )
                    upload = detail_page.evaluate(
                        """() => {
                          const key = "__spatialAssetRenderRecoveryUpload";
                          const value = localStorage.getItem(key);
                          localStorage.removeItem(key);
                          return value ? JSON.parse(value) : null;
                        }"""
                    )
                    if not isinstance(upload, dict) or upload.get("filename") != MODEL_SAMPLE.name:
                        raise AssertionError(
                            f"资产详情中的模型表单未导入预期文件：{upload}"
                        )
                    report["checks"].append(
                        "通过资产详情中的可见模型表单导入本地 OBJ 样例"
                    )

                    detail = detail_page.locator("#asset-model-preview")
                    expect(detail).to_contain_text(MODEL_SAMPLE.name)
                    preview_image = detail.locator("img")
                    preview_url = upload.get("preview_url")
                    thumbnail_url = upload.get("thumbnail_url")
                    download_url = upload.get("download_url")
                    download_link_url = detail.get_by_role(
                        "link", name="下载原文件"
                    ).get_attribute("href")
                    if not preview_url or not thumbnail_url or not download_url:
                        raise AssertionError("模型上传未返回预览图和模型原文件地址。")
                    if preview_image.get_attribute("src") != preview_url:
                        raise AssertionError("资产详情预览图地址与模型上传响应不一致。")
                    if download_link_url != download_url:
                        raise AssertionError("资产详情下载链接与模型上传响应不一致。")
                    report["page_render_checks"]["asset_detail"] = _assert_page_rendered(
                        detail_page, "资产详情"
                    )
                    detail_png = _assert_png(detail.locator("img"), preview_url)
                    report["screenshots"].append("detail-preview.png")
                    detail_page.screenshot(
                        path=str(output_dir / "detail-preview.png"), full_page=True
                    )
                    report["checks"].append(
                        "资产详情预览成功解码为真实 PNG"
                    )
                    detail_page.close()

                    page.goto(f"{base_url}/")
                    page.get_by_test_id("room-assets-tab").click()
                    inventory_page = page.locator(".room-assets-page")
                    room_picker = inventory_page.get_by_label("选择房间")
                    room_picker.select_option(label=f"{ROOM_CODE} · 房间盘点演示间")
                    expect(inventory_page.locator(".selected-room-line")).to_contain_text(ROOM_CODE)
                    gallery = page.get_by_test_id("scene-asset-gallery")
                    card = gallery.locator(
                        f".scene-asset-card[data-asset-id='{MODEL_ASSET_ID}']"
                    )
                    table_row = inventory_page.locator(".asset-table tbody tr").filter(
                        has_text=MODEL_ASSET_ID
                    )
                    expect(table_row).to_contain_text(MODEL_SAMPLE.name)
                    expect(card).to_contain_text(MODEL_SAMPLE.name)
                    expect(card).to_contain_text("OBJ")

                    list_png = _assert_png(
                        table_row.locator(".asset-model-preview img"), thumbnail_url
                    )
                    gallery_png = _assert_png(card.locator("img"), thumbnail_url)
                    report["page_render_checks"]["room_inventory"] = _assert_page_rendered(
                        page, "房间资产清单"
                    )
                    report["screenshots"].append("room-list-thumbnail-loaded.png")
                    page.screenshot(
                        path=str(output_dir / "room-list-thumbnail-loaded.png"),
                        full_page=True,
                    )
                    report["checks"].append(
                        "房间资产列表中的模型预览成功解码为带非背景像素的真实 PNG"
                    )

                    report["screenshots"].append("gallery-thumbnail-loaded.png")
                    page.screenshot(
                        path=str(output_dir / "gallery-thumbnail-loaded.png"),
                        full_page=True,
                    )
                    report["checks"].append("房间场景画廊缩略图成功解码为真实 PNG")

                    thumbnail_path = urlsplit(thumbnail_url).path
                    expected_paths.add(thumbnail_path)
                    route_hits: list[str] = []

                    def fail_thumbnail(route):
                        if (
                            route.request.method == "GET"
                            and urlsplit(route.request.url).path == thumbnail_path
                        ):
                            route_hits.append(route.request.url)
                            route.fulfill(
                                status=EXPECTED_THUMBNAIL_FAILURE_STATUS,
                                content_type="text/plain",
                                body="injected thumbnail failure",
                            )
                        else:
                            route.continue_()

                    context.route("**/*", fail_thumbnail)
                    console_start = len(failures["console_errors"])
                    current_room_id = room_picker.input_value()
                    alternate_room_id = next(
                        (
                            option.get_attribute("value")
                            for option in room_picker.locator("option").all()
                            if option.get_attribute("value")
                            and option.get_attribute("value") != current_room_id
                        ),
                        None,
                    )
                    if alternate_room_id is None:
                        raise AssertionError("没有可用于重新加载画廊缩略图的其他房间。")
                    for room_id in (alternate_room_id, current_room_id):
                        with page.expect_response(
                            lambda response, selected_room_id=room_id: (
                                response.request.method == "GET"
                                and urlsplit(response.url).path
                                == f"/api/rooms/{selected_room_id}/inventory"
                            )
                        ) as inventory_response:
                            room_picker.select_option(room_id)
                        _api_json(inventory_response.value, failures)
                    placeholder = card.get_by_test_id(
                        "scene-asset-thumbnail-placeholder"
                    )
                    expect(placeholder).to_contain_text(
                        "预览图加载失败，可打开详情或下载原文件查看。"
                    )
                    expect(card.locator("img")).to_have_count(0)
                    report["page_render_checks"]["gallery_fallback"] = (
                        _assert_page_rendered(page, "缩略图失败回退")
                    )
                    if len(route_hits) != 1:
                        raise AssertionError(
                            f"预期只拦截一次模型缩略图请求，实际拦截 {len(route_hits)} 次。"
                        )
                    if len(failures["expected_injected_thumbnail_failures"]) != 1:
                        raise AssertionError(
                            "注入的模型缩略图失败未收到预期 HTTP 503 响应。"
                        )

                    new_console_errors = failures["console_errors"][console_start:]
                    expected_console_error = None
                    for error in new_console_errors:
                        if (
                            expected_console_error is None
                            and isinstance(error, dict)
                            and error["text"].startswith("Failed to load resource:")
                        ):
                            expected_console_error = error
                        else:
                            raise AssertionError(
                                f"缩略图失败期间出现非预期浏览器控制台错误：{error}"
                            )
                    if expected_console_error is not None:
                        failures["expected_injected_thumbnail_failures"].append(
                            {"console_error": expected_console_error}
                        )
                        failures["console_errors"].remove(expected_console_error)

                    report["screenshots"].append("gallery-thumbnail-fallback.png")
                    page.screenshot(
                        path=str(output_dir / "gallery-thumbnail-fallback.png"),
                        full_page=True,
                    )
                    report["checks"].append(
                        "缩略图端点返回注入的 HTTP 503 后，画廊显示可继续打开详情或下载原文件的回退提示"
                    )
                    report["thumbnail_failure"] = {
                        "status": EXPECTED_THUMBNAIL_FAILURE_STATUS,
                        "request_path": thumbnail_path,
                        "route_hits": len(route_hits),
                    }
                    _assert_no_unexpected_browser_errors(failures)
                    report["png_checks"] = {
                        "detail": detail_png,
                        "room_list": list_png,
                        "gallery": gallery_png,
                    }
                    page.wait_for_load_state("networkidle")
        finally:
            browser.close()


def main() -> int:
    sensitive = [str(ROOT)]
    report = {
        "result": "FAIL",
        "verified_at": datetime.now(UTC).isoformat(),
        "asset_id": MODEL_ASSET_ID,
        "checks": [],
        "screenshots": [],
        "browser_errors": {
            "console_errors": [],
            "page_errors": [],
            "server_errors": [],
            "expected_injected_thumbnail_failures": [],
        },
    }
    try:
        if not os.environ.get("TMPDIR"):
            raise RuntimeError("请设置仓库外的 TMPDIR；临时文件及烟测产物写入该目录。")
        temp_root = Path(os.environ["TMPDIR"]).expanduser().resolve()
        if not temp_root.is_dir() or temp_root.is_relative_to(ROOT):
            raise RuntimeError("TMPDIR 必须是仓库之外的已有临时目录。")
        output_dir = Path(
            os.environ.get("SMOKE_OUTPUT_DIR")
            or temp_root / "spatial-asset-render-recovery-smoke"
        ).expanduser().resolve()
        if output_dir == temp_root or not output_dir.is_relative_to(temp_root):
            raise RuntimeError("SMOKE_OUTPUT_DIR 必须位于 TMPDIR 内。")
        output_dir.mkdir(parents=True, exist_ok=True)
        report["output_dir"] = str(output_dir)
        static_dir = Path(
            os.environ.get("SMOKE_STATIC_DIR") or ROOT / "frontend/dist"
        ).expanduser().resolve()
        sensitive.append(str(static_dir))
        if not (static_dir / "index.html").is_file():
            raise RuntimeError(
                "缺少前端生产构建；请先完成 npm run build 或设置 SMOKE_STATIC_DIR。"
            )
        if not MODEL_SAMPLE.is_file():
            raise RuntimeError(f"缺少烟测模型文件：{MODEL_SAMPLE}")

        with tempfile.TemporaryDirectory(
            prefix="spatial-render-recovery-work-", dir=temp_root
        ) as temporary:
            work_dir = Path(temporary)
            sensitive.append(str(work_dir))
            try:
                _verify_browser(work_dir, output_dir, static_dir, report, sensitive)
            finally:
                backend_log = work_dir / "backend.log"
                if backend_log.is_file():
                    log = backend_log.read_text(encoding="utf-8", errors="replace")
                    (output_dir / "backend.log").write_text(
                        _sanitize(log, sensitive), encoding="utf-8"
                    )
        report["result"] = "PASS"
    except ImportError as error:
        report["error"] = f"缺少 Python 浏览器依赖（{error}），请使用预装 Playwright 环境。"
    except Exception as error:
        report["error"] = str(error)

    report["temporary_files_removed"] = (
        "work_dir" not in locals() or not work_dir.exists()
    )
    report = _sanitize(report, sensitive)
    if "output_dir" in locals() and output_dir.is_dir():
        (output_dir / "browser-errors.json").write_text(
            json.dumps(report["browser_errors"], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (output_dir / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
