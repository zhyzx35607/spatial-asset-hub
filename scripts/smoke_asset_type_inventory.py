#!/usr/bin/env python3
"""真实端到端验证原文件类型清单 API、筛选与 CSV 导出。"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import zlib
from contextlib import contextmanager
from pathlib import Path
from struct import pack
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
INVENTORY_PATH = "/api/assets/type-inventory"
CSV_FILENAME = "资产文件类型汇总.csv"
CSV_COLUMNS = ["文件类型", "资源名称", "资产编号", "文件名", "相对路径", "资源类别"]


class HttpClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.opener = build_opener(HTTPCookieProcessor())

    def request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        content_type: str | None = None,
    ) -> tuple[int, object, bytes]:
        headers = {"Content-Type": content_type} if content_type else {}
        request = Request(f"{self.base_url}{path}", data=body, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=20) as response:
                return response.status, response.headers, response.read()
        except HTTPError as error:
            return error.code, error.headers, error.read()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def allocate_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


@contextmanager
def running_app(port: int, env: dict[str, str], log_path: Path) -> Iterator[str]:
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
                    details = log_path.read_text(encoding="utf-8")[-4000:]
                    raise RuntimeError(f"FastAPI 启动失败：\n{details}")
                try:
                    with build_opener().open(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            yield base_url
                            return
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            details = log_path.read_text(encoding="utf-8")[-4000:]
            raise RuntimeError(f"等待 FastAPI 启动超时：\n{details}")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def _png_bytes() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        payload = kind + data
        return pack(">I", len(data)) + payload + pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\x35\x82\xc8"))
        + chunk(b"IEND", b"")
    )


def login(client: HttpClient, username: str, password: str) -> None:
    body = urlencode({"username": username, "password": password, "next": "/"}).encode()
    status, _, response_body = client.request(
        "POST", "/auth/login", body, "application/x-www-form-urlencoded"
    )
    require(status == 200, f"HTTP 管理员登录失败，HTTP {status}：{response_body[:500]!r}")
    status, _, response_body = client.request("GET", "/auth/me")
    require(
        status == 200 and json.loads(response_body).get("username") == username,
        "HTTP 登录会话未成功建立。",
    )


def upload_file(client: HttpClient, asset_id: str, filename: str, data: bytes) -> None:
    boundary = f"----asset-type-inventory-{secrets.token_hex(12)}"
    body = b"".join(
        (
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode(),
            b"Content-Type: application/octet-stream\r\n\r\n",
            data,
            f"\r\n--{boundary}--\r\n".encode(),
        )
    )
    status, _, response_body = client.request(
        "PUT",
        f"/api/assets/{quote(asset_id, safe='')}/original-file",
        body,
        f"multipart/form-data; boundary={boundary}",
    )
    require(
        status == 200,
        f"上传 {filename} 失败，HTTP {status}：{response_body.decode('utf-8', 'replace')}",
    )
    result = json.loads(response_body)
    require(result.get("file_name") == filename, f"上传文件名响应异常：{result}")


def downloaded_sha256(client: HttpClient, asset_id: str) -> str:
    status, _, body = client.request(
        "GET", f"/api/assets/{quote(asset_id, safe='')}/original-file"
    )
    require(status == 200, f"下载 {asset_id} 原文件失败，HTTP {status}。")
    return hashlib.sha256(body).hexdigest()


def chromium_executable(playwright) -> str:
    configured = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
    if configured:
        executable = Path(configured).expanduser()
        require(executable.is_file() and os.access(executable, os.X_OK), f"Chromium 不可执行：{executable}")
        return str(executable)

    cache_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ".cache/ms-playwright"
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


def verify() -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    static_dir = Path(os.environ.get("SMOKE_STATIC_DIR", ROOT / "frontend/dist")).expanduser().resolve()
    require(
        (static_dir / "index.html").is_file(),
        f"前端构建目录缺少 index.html：{static_dir}（可通过 SMOKE_STATIC_DIR 指定既有构建）",
    )
    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()
    temp_parent.mkdir(parents=True, exist_ok=True)
    username = "asset-type-inventory-smoke-admin"
    password = secrets.token_urlsafe(24)
    users = {username: {"password": password, "role": "admin"}}
    csv_bytes = b"reading,value\npressure,101.3\n"
    png_bytes = _png_bytes()
    fixture_data = {
        "csv": ("inventory-reading.CSV", csv_bytes, "csv"),
        "png": ("inspection-photo.PNG", png_bytes, "png"),
    }
    checks: list[str] = []

    with tempfile.TemporaryDirectory(prefix="asset-type-inventory-", dir=temp_parent) as temp_dir:
        work_dir = Path(temp_dir)
        fixtures_dir = work_dir / "fixtures"
        fixtures_dir.mkdir()
        fixture_paths: dict[str, Path] = {}
        for key, (filename, data, _) in fixture_data.items():
            fixture_path = fixtures_dir / filename
            fixture_path.write_bytes(data)
            fixture_paths[key] = fixture_path
        download_dir = work_dir / "downloads"
        download_dir.mkdir()
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "smoke.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(static_dir),
        }
        browser_errors: list[str] = []
        with running_app(allocate_port(), env, work_dir / "app.log") as base_url:
            client = HttpClient(base_url)
            login(client, username, password)
            status, _, body = client.request("GET", "/api/assets")
            require(status == 200, f"读取种子资产失败，HTTP {status}。")
            assets = json.loads(body)
            require(len(assets) >= 2, "临时种子数据库至少需要两项资产。")
            selected_assets = assets[:2]
            asset_by_key = {"csv": selected_assets[0], "png": selected_assets[1]}

            for key, asset in asset_by_key.items():
                filename, data, _ = fixture_data[key]
                upload_file(client, str(asset["asset_id"]), filename, data)
            checks.append("真实 FastAPI 登录后，以 HTTP multipart 上传 CSV 与 PNG 原文件")

            status, _, body = client.request("GET", INVENTORY_PATH)
            require(status == 200, f"类型清单接口失败，HTTP {status}：{body[:500]!r}")
            files = json.loads(body).get("files")
            require(isinstance(files, list), f"类型清单缺少 files 数组：{body[:500]!r}")
            expected_items: dict[str, dict[str, str]] = {}
            for key, asset in asset_by_key.items():
                filename, _, file_type = fixture_data[key]
                asset_id = str(asset["asset_id"])
                expected_items[key] = {
                    "asset_id": asset_id,
                    "asset_name": str(asset["name"]),
                    "file_name": filename,
                    "file_type": file_type,
                    "path": f"/api/assets/{quote(asset_id, safe='')}/original-file",
                    "category": "原文件",
                }
            for key, expected in expected_items.items():
                matches = [item for item in files if item.get("asset_id") == expected["asset_id"]]
                require(len(matches) == 1, f"{key} 类型记录数量应为 1，实际 {len(matches)}。")
                for field, value in expected.items():
                    require(matches[0].get(field) == value, f"{key} 记录的 {field} 不匹配：{matches[0]}")
                typed = [item for item in files if item.get("file_type") == expected["file_type"]]
                require(len(typed) == 1 and typed[0] == matches[0], f"{expected['file_type']} 类型筛选记录不唯一：{typed}")
            checks.append("接口按 .csv/.png 返回正确数量、资产/文件名、类别及相对下载路径")

            before_hashes = {
                key: downloaded_sha256(client, str(asset["asset_id"]))
                for key, asset in asset_by_key.items()
            }
            expected_hashes = {
                key: hashlib.sha256(data).hexdigest()
                for key, (_, data, _) in fixture_data.items()
            }
            require(before_hashes == expected_hashes, f"导出前原文件 SHA-256 不匹配：{before_hashes}")

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=chromium_executable(playwright),
                    downloads_path=str(download_dir),
                )
                try:
                    context = browser.new_context(
                        viewport={"width": 1440, "height": 1000}, accept_downloads=True
                    )
                    page = context.new_page()
                    page.set_default_timeout(15_000)
                    page.on(
                        "console",
                        lambda message: browser_errors.append(message.text)
                        if message.type == "error"
                        else None,
                    )
                    page.on("pageerror", lambda error: browser_errors.append(str(error)))
                    page.on(
                        "response",
                        lambda response: browser_errors.append(
                            f"HTTP {response.status} {response.request.method} {urlsplit(response.url).path}"
                        )
                        if response.status >= 500
                        else None,
                    )
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")
                    page.get_by_test_id("room-assets-tab").click()
                    expect(page.get_by_role("heading", name="房间设备清单", exact=True)).to_be_visible()
                    page.get_by_test_id("toggle-asset-type-inventory").click()
                    panel = page.get_by_test_id("asset-type-inventory-panel")
                    expect(panel).to_be_visible()
                    expect(panel.get_by_role("heading", name="按文件类型汇总", exact=True)).to_be_visible()

                    type_filter = panel.get_by_test_id("asset-type-filter")
                    type_filter.select_option(label=".csv")
                    for item in (expected_items["csv"],):
                        expect(panel).to_contain_text(item["file_name"])
                        expect(panel).to_contain_text(item["asset_name"])
                        expect(panel).to_contain_text(item["path"])
                    expect(panel).not_to_contain_text(expected_items["png"]["file_name"])
                    checks.append("真实浏览器筛选 .csv，面板仅呈现匹配文件及其名称/路径")

                    with page.expect_download() as download_info:
                        panel.get_by_test_id("export-asset-type-csv").click()
                    download = download_info.value
                    require(not download.failure(), f"浏览器 CSV 下载失败：{download.failure()}")
                    require(download.suggested_filename == CSV_FILENAME, f"CSV 下载名不符：{download.suggested_filename}")
                    csv_path = download_dir / download.suggested_filename
                    download.save_as(str(csv_path))
                    with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
                        reader = csv.DictReader(csv_file)
                        rows = list(reader)
                        require(reader.fieldnames == CSV_COLUMNS, f"CSV 表头不匹配：{reader.fieldnames}")
                    require(len(rows) == 1, f"当前 .csv 筛选导出应有一行：{rows}")
                    expected_csv_row = {
                        "文件类型": expected_items["csv"]["file_type"],
                        "资源名称": expected_items["csv"]["asset_name"],
                        "资产编号": expected_items["csv"]["asset_id"],
                        "文件名": expected_items["csv"]["file_name"],
                        "相对路径": expected_items["csv"]["path"],
                        "资源类别": expected_items["csv"]["category"],
                    }
                    require(rows[0] == expected_csv_row, f"导出 CSV 记录不符：{rows[0]}")
                    checks.append("浏览器下载 UTF-8 BOM CSV，核对文件名、表头及当前筛选的一条记录")

                    type_filter.select_option(label="无扩展名")
                    empty_state = panel.inner_text()
                    require(
                        any(text in empty_state for text in ("暂无文件", "没有符合条件的文件", "当前筛选无结果", "没有文件")),
                        f"无扩展名筛选为空时缺少明确提示：{empty_state}",
                    )
                    require(not panel.get_by_text(expected_items["csv"]["file_name"], exact=True).count(), "空结果仍显示 CSV 文件。")
                    require(not panel.get_by_text(expected_items["png"]["file_name"], exact=True).count(), "空结果仍显示 PNG 文件。")
                    checks.append("选择无扩展名空筛选时显示明确的无结果提示")
                    context.close()
                finally:
                    browser.close()

            after_hashes = {
                key: downloaded_sha256(client, str(asset["asset_id"]))
                for key, asset in asset_by_key.items()
            }
            require(after_hashes == before_hashes, f"CSV 导出前后原文件 SHA-256 变化：{before_hashes} -> {after_hashes}")
            require(after_hashes == expected_hashes, f"导出后原文件字节与上传源不一致：{after_hashes}")
            checks.append("CSV 导出前后重新下载原文件并核对 SHA-256，确认原文件未修改")
            require(not browser_errors, f"浏览器控制台/页面或服务端错误：{browser_errors}")

    return {
        "application": "FastAPI over uvicorn and HTTP",
        "temporary_directory": "$TMPDIR/asset-type-inventory-*",
        "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "checks": checks,
        "csv_filename": CSV_FILENAME,
        "csv_columns": CSV_COLUMNS,
        "original_file_sha256": expected_hashes,
    }


def main() -> None:
    print(json.dumps(verify(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
