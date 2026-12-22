#!/usr/bin/env python3
"""通过真实 FastAPI 服务验证所选资产清单 CSV 导出。"""

from __future__ import annotations

import csv
import io
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
EXPORT_PATH = "/api/assets/inventory/export.csv"
CSV_COLUMNS = [
    "资产编号",
    "资产名称",
    "文件名",
    "文件格式",
    "文件大小（字节）",
    "当前预览状态",
]

OBJ_BYTES = b"v 0 0 0\nv 2 0 0\nv 2 1 0\nf 1 2 3\n"
STL_BYTES = b"""solid smoke
facet normal 0 0 1
  outer loop
    vertex 0 0 0
    vertex 1 0 0
    vertex 0 1 0
  endloop
endfacet
endsolid smoke
"""
PLY_BYTES = b"ply\nformat ascii 1.0\nelement vertex 0\nend_header\n"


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

    def json_request(
        self, method: str, path: str, value: object
    ) -> tuple[int, object, bytes]:
        return self.request(
            method,
            path,
            json.dumps(value, ensure_ascii=False).encode("utf-8"),
            "application/json",
        )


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


def login(client: HttpClient, username: str, password: str) -> None:
    body = urlencode({"username": username, "password": password, "next": "/"}).encode()
    status, _, response_body = client.request(
        "POST", "/auth/login", body, "application/x-www-form-urlencoded"
    )
    require(status == 200, f"管理员登录失败，HTTP {status}：{response_body[:500]!r}")
    status, _, response_body = client.request("GET", "/auth/me")
    require(
        status == 200 and json.loads(response_body).get("username") == username,
        "登录会话未成功建立。",
    )


def create_asset(client: HttpClient, asset_id: str, name: str, room_id: int) -> None:
    status, _, body = client.json_request(
        "POST",
        "/api/assets",
        {
            "asset_id": asset_id,
            "name": name,
            "asset_type": "烟测设备",
            "serial_number": asset_id,
            "assigned_room_id": room_id,
        },
    )
    require(
        status == 201,
        f"创建合成资产 {asset_id} 失败，HTTP {status}：{body.decode('utf-8', 'replace')}",
    )
    created = json.loads(body)
    require(created.get("asset_id") == asset_id, f"创建资产响应编号异常：{created}")


def upload_model(client: HttpClient, asset_id: str, filename: str, data: bytes) -> None:
    boundary = f"----asset-inventory-export-{secrets.token_hex(12)}"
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
        f"/api/assets/{quote(asset_id, safe='')}/model",
        body,
        f"multipart/form-data; boundary={boundary}",
    )
    require(
        status == 200,
        f"上传模型 {filename} 失败，HTTP {status}："
        f"{response_body.decode('utf-8', 'replace')}",
    )
    metadata = json.loads(response_body)
    require(metadata.get("filename") == filename, f"模型文件名响应异常：{metadata}")


def export_csv(client: HttpClient, asset_ids: list[str]) -> tuple[object, bytes]:
    status, headers, body = client.json_request(
        "POST", EXPORT_PATH, {"asset_ids": asset_ids}
    )
    require(status == 200, f"导出资产清单失败，HTTP {status}：{body[:500]!r}")
    return headers, body


def chromium_executable(playwright) -> str:
    configured = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
    if configured:
        executable = Path(configured).expanduser()
        require(
            executable.is_file() and os.access(executable, os.X_OK),
            f"Chromium 不可执行：{executable}",
        )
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


def parse_csv(body: bytes) -> list[list[str]]:
    require(body.startswith(b"\xef\xbb\xbf"), "CSV 缺少 UTF-8 BOM。")
    csv_bytes = body[3:]
    require(b"\r\n" in csv_bytes, "CSV 未使用 CRLF 行结束符。")
    require(
        csv_bytes.replace(b"\r\n", b"").find(b"\n") == -1
        and csv_bytes.replace(b"\r\n", b"").find(b"\r") == -1,
        "CSV 包含非 CRLF 的换行符。",
    )
    try:
        text = csv_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise AssertionError(f"CSV 不是有效 UTF-8：{error}") from error
    return list(csv.reader(io.StringIO(text, newline="")))


def verify() -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    static_dir = Path(
        os.environ.get("SMOKE_STATIC_DIR", ROOT / "frontend/dist")
    ).expanduser().resolve()
    require(
        (static_dir / "index.html").is_file(),
        f"前端构建目录缺少 index.html：{static_dir}（请先运行前端构建，或通过 SMOKE_STATIC_DIR 指定既有构建）",
    )
    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()
    temp_parent.mkdir(parents=True, exist_ok=True)
    username = "asset-inventory-export-smoke-admin"
    password = secrets.token_urlsafe(24)
    users = {username: {"password": password, "role": "admin"}}

    with tempfile.TemporaryDirectory(prefix="asset-inventory-export-", dir=temp_parent) as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "smoke.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(static_dir),
        }
        download_dir = work_dir / "downloads"
        download_dir.mkdir()
        browser_errors: list[str] = []
        with running_app(allocate_port(), env, work_dir / "app.log") as base_url:
            client = HttpClient(base_url)
            login(client, username, password)

            status, _, body = client.request("GET", "/api/rooms")
            require(status == 200, f"读取房间列表失败，HTTP {status}：{body[:500]!r}")
            rooms = json.loads(body)
            room = next((item for item in rooms if item.get("room_code") == "STK-101"), None)
            if room is None:
                require(bool(rooms), "临时数据库中没有可用于合成资产的房间。")
                room = rooms[0]
            room_id = int(room["id"])

            fixture_prefix = f"EQ-SMOKE-INVEXP-{secrets.token_hex(4).upper()}"
            fixture_specs = {
                "stl": (f"{fixture_prefix}-STL", "STL 烟测模型", "inspection-part.Stl", STL_BYTES),
                "obj": (f"{fixture_prefix}-OBJ", "OBJ 烟测模型", "frame.oBj", OBJ_BYTES),
                "unsupported": (
                    f"{fixture_prefix}-PLY",
                    "不支持预览烟测模型",
                    "camera.pLy",
                    PLY_BYTES,
                ),
                "none": (f"{fixture_prefix}-NONE", "无模型烟测资产", None, None),
            }
            for asset_id, name, _, _ in fixture_specs.values():
                create_asset(client, asset_id, name, room_id)
            for key in ("stl", "obj", "unsupported"):
                asset_id, _, filename, data = fixture_specs[key]
                assert filename is not None and data is not None
                upload_model(client, asset_id, filename, data)

            status, _, body = client.request("GET", f"/api/rooms/{room_id}/inventory")
            require(status == 200, f"读取房间设备清单失败，HTTP {status}：{body[:500]!r}")
            inventory_assets = json.loads(body).get("assets")
            require(isinstance(inventory_assets, list), "房间清单缺少 assets 数组。")
            inventory_by_id = {
                str(asset.get("asset_id")): asset
                for asset in inventory_assets
                if str(asset.get("asset_id")) in {spec[0] for spec in fixture_specs.values()}
            }
            require(
                len(inventory_by_id) == len(fixture_specs),
                f"房间清单未包含全部合成资产：{sorted(inventory_by_id)}",
            )

            request_ids = [
                fixture_specs["obj"][0],
                fixture_specs["none"][0],
                fixture_specs["unsupported"][0],
                fixture_specs["stl"][0],
                fixture_specs["obj"][0],
                fixture_specs["none"][0],
            ]
            _, csv_body = export_csv(client, request_ids)
            rows = parse_csv(csv_body)
            require(rows and rows[0] == CSV_COLUMNS, f"CSV 表头不匹配：{rows[:1]}")
            expected_ids = list(dict.fromkeys(request_ids))
            require(
                [row[0] for row in rows[1:]] == expected_ids,
                f"CSV 未保持请求顺序并去重：{[row[0] for row in rows[1:]]}",
            )
            require(
                all(len(row) == len(CSV_COLUMNS) for row in rows),
                f"CSV 存在列数异常的行：{rows}",
            )

            specs_by_id = {spec[0]: spec for spec in fixture_specs.values()}
            preview_checks: list[str] = []
            for row in rows[1:]:
                asset_id, asset_name, filename, file_format, file_size, preview_status = row
                spec_id, _, expected_filename, fixture_bytes = specs_by_id[asset_id]
                inventory_asset = inventory_by_id[spec_id]
                require(
                    asset_name == inventory_asset.get("name"),
                    f"{asset_id} 的 CSV 资产名称与房间清单不一致：{asset_name!r} / "
                    f"{inventory_asset.get('name')!r}",
                )
                model = inventory_asset.get("model_preview")
                if expected_filename is None:
                    require(model is None, f"{asset_id} 应无模型：{model}")
                    require(
                        [filename, file_format, file_size, preview_status]
                        == ["", "", "", "无模型"],
                        f"{asset_id} 无模型 CSV 字段异常：{row}",
                    )
                    continue

                require(isinstance(model, dict), f"{asset_id} 的房间清单缺少模型元数据。")
                require(
                    model.get("filename") == expected_filename,
                    f"{asset_id} 房间清单的模型文件名异常：{model}",
                )
                model_format = str(model.get("format"))
                expected_status = "可预览" if model.get("preview_url") else "不可预览"
                require(
                    filename == model.get("filename")
                    and file_format == model_format
                    and file_format == file_format.upper()
                    and preview_status == expected_status,
                    f"{asset_id} 的 CSV 模型元数据与房间清单不一致：{row} / {model}",
                )
                download_url = model.get("download_url")
                require(
                    isinstance(download_url, str) and download_url.startswith("/"),
                    f"{asset_id} 模型元数据缺少相对下载地址：{model}",
                )
                download_status, _, download_body = client.request("GET", download_url)
                require(
                    download_status == 200,
                    f"下载 {asset_id} 模型字节失败，HTTP {download_status}。",
                )
                require(
                    fixture_bytes is not None and download_body == fixture_bytes,
                    f"{asset_id} 下载模型字节与合成 fixture 不一致。",
                )
                require(
                    file_size == str(len(download_body)),
                    f"{asset_id} 的 CSV 文件大小不是模型字节数：{file_size} / "
                    f"{len(download_body)}",
                )
                preview_checks.append(f"{file_format}:{preview_status}")

            _, empty_body = export_csv(client, [])
            empty_rows = parse_csv(empty_body)
            require(empty_rows == [CSV_COLUMNS], f"空请求应只返回表头：{empty_rows}")

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=chromium_executable(playwright)
                )
                try:
                    context = browser.new_context(
                        viewport={"width": 1440, "height": 1000},
                        accept_downloads=True,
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
                            f"HTTP {response.status} {response.request.method} {response.url}"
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
                    inventory = page.locator(".room-assets-page")
                    expect(
                        inventory.get_by_role("heading", name="房间设备清单", exact=True)
                    ).to_be_visible()
                    room_label = f"{room['room_code']} · {room['room_name']}"
                    inventory.get_by_label("选择房间").select_option(label=room_label)
                    expect(inventory.locator(".selected-room-line")).to_contain_text(
                        str(room["room_code"])
                    )
                    rows_locator = inventory.locator(".asset-table tbody tr")
                    for asset_id in (spec[0] for spec in fixture_specs.values()):
                        expect(rows_locator.filter(has_text=asset_id)).to_be_visible()

                    visible_ids = [
                        asset_id.strip()
                        for asset_id in inventory.locator(
                            ".asset-table tbody tr .asset-number"
                        ).all_text_contents()
                    ]
                    require(visible_ids, "浏览器房间清单没有可导出的资产编号。")
                    require(
                        len(visible_ids) == len(set(visible_ids)),
                        f"浏览器房间清单中资产编号重复：{visible_ids}",
                    )
                    download_path = download_dir / "asset-inventory.csv"
                    with page.expect_download() as download_info:
                        page.get_by_test_id("export-asset-inventory-csv").click()
                    download = download_info.value
                    require(
                        download.failure() is None,
                        f"浏览器 CSV 下载失败：{download.failure()}",
                    )
                    require(
                        download.suggested_filename == "资产清单.csv",
                        f"浏览器 CSV 文件名不符：{download.suggested_filename}",
                    )
                    download.save_as(str(download_path))
                    browser_rows = parse_csv(download_path.read_bytes())
                    require(
                        browser_rows and browser_rows[0] == CSV_COLUMNS,
                        f"浏览器下载 CSV 表头不匹配：{browser_rows[:1]}",
                    )
                    exported_ids = [row[0] for row in browser_rows[1:]]
                    require(
                        exported_ids == visible_ids,
                        "浏览器 CSV 资产编号未与房间清单显示顺序一致："
                        f"{exported_ids} / {visible_ids}",
                    )
                    require(
                        all(len(row) == len(CSV_COLUMNS) for row in browser_rows),
                        f"浏览器下载 CSV 存在列数异常的行：{browser_rows}",
                    )
                    checks = [
                        "真实浏览器登录后打开合成资产所在房间清单",
                        "通过界面按钮下载 CSV，资产编号与可见房间清单顺序完全一致",
                    ]
                    require(
                        not browser_errors,
                        f"浏览器控制台/页面或服务端错误：{browser_errors}",
                    )
                    context.close()
                finally:
                    browser.close()

            return {
                "room_id": room_id,
                "asset_ids": expected_ids,
                "preview_statuses": preview_checks,
                "checks": [
                    "HTTP 创建四项合成资产并上传 STL、OBJ、PLY 模型",
                    "CSV 与房间设备清单中的资产名、模型元数据及下载字节一致",
                    "重复资产按请求首次出现顺序去重，格式大写且大小按字节计",
                    "无模型字段为空、三种预览状态正确，空请求仅返回表头",
                    "非空和空 CSV 均包含 UTF-8 BOM 并使用 CRLF",
                    *checks,
                ],
                "browser_errors": browser_errors,
            }


def main() -> int:
    result = verify()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
