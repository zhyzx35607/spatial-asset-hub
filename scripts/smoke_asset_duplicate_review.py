#!/usr/bin/env python3
"""通过真实 HTTP 服务验证原文件重复审核及导出内容。"""

from __future__ import annotations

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
from contextlib import contextmanager
from datetime import UTC, datetime
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
REVIEW_PATH = "/api/assets/duplicate-review"
EXPORT_PATH = "/api/assets/original-files/batch-download"
EXPORT_COLUMNS = [
    "资产编号",
    "资产名称",
    "标签",
    "来源/房间",
    "详情链接",
    "归档文件名",
    "导出状态",
]
DUPLICATE_REVIEW_EXPORT_COLUMNS = [
    "重复组",
    "匹配依据",
    "SHA-256",
    "文件大小（字节）",
    "资产编号",
    "文件名",
    "原文件路径",
]


class HttpClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        content_type: str | None = None,
    ) -> tuple[int, object, bytes]:
        headers = {"Content-Type": content_type} if content_type else {}
        request = Request(
            f"{self.base_url}{path}", data=body, headers=headers, method=method
        )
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


def allocate_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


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


def login(client: HttpClient, username: str, password: str) -> None:
    body = urlencode(
        {"username": username, "password": password, "next": "/api/health"}
    ).encode("utf-8")
    status, _, response_body = client.request(
        "POST", "/auth/login", body, "application/x-www-form-urlencoded"
    )
    if status != 200:
        raise AssertionError(
            f"管理员登录失败，HTTP {status}："
            f"{response_body.decode('utf-8', 'replace')}"
        )
    status, _, response_body = client.request("GET", "/auth/me")
    if status != 200 or json.loads(response_body).get("username") != username:
        raise AssertionError("HTTP 会话未成功建立管理员身份。")


def upload_file(
    client: HttpClient, asset_id: str, source_path: Path, filename: str
) -> None:
    boundary = f"----asset-duplicate-review-{secrets.token_hex(16)}"
    body = b"".join(
        [
            f"--{boundary}\r\n".encode("ascii"),
            (
                f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            ).encode("ascii"),
            b"Content-Type: application/octet-stream\r\n\r\n",
            source_path.read_bytes(),
            f"\r\n--{boundary}--\r\n".encode("ascii"),
        ]
    )
    status, _, response_body = client.request(
        "PUT",
        f"/api/assets/{quote(asset_id, safe='')}/original-file",
        body,
        f"multipart/form-data; boundary={boundary}",
    )
    if status != 200:
        raise AssertionError(
            f"上传 {asset_id} 原文件失败，HTTP {status}："
            f"{response_body.decode('utf-8', 'replace')}"
        )
    result = json.loads(response_body)
    if result.get("file_name") != filename or result.get("size") != source_path.stat().st_size:
        raise AssertionError(f"{asset_id} 原文件上传响应不匹配：{result}")


def verify() -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    static_dir = Path(
        os.environ.get("SMOKE_STATIC_DIR", ROOT / "frontend/dist")
    ).expanduser().resolve()
    if not (static_dir / "index.html").is_file():
        raise RuntimeError(f"所选前端构建目录缺少 index.html：{static_dir}")

    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()
    temp_parent.mkdir(parents=True, exist_ok=True)
    checks: list[str] = []

    with tempfile.TemporaryDirectory(
        prefix="asset-duplicate-review-", dir=temp_parent
    ) as temp_dir:
        work_dir = Path(temp_dir)
        source_files = {
            "first": work_dir / "incoming" / "north" / "calibration-original.bin",
            "second": work_dir / "incoming" / "south" / "renamed-calibration.dat",
            "different": work_dir / "incoming" / "south" / "different-record.bin",
        }
        source_bytes = {
            "first": b"duplicate-review-source\x00\xff\nrecord\x80",
            "second": b"duplicate-review-source\x00\xff\nrecord\x80",
            "different": b"nonduplicate-review-source\x00\xfe",
        }
        for key, path in source_files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(source_bytes[key])
        original_snapshots = {
            key: path.read_bytes() for key, path in source_files.items()
        }

        username = "asset-duplicate-review-smoke-admin"
        password = secrets.token_urlsafe(32)
        users = {username: {"password": password, "role": "admin"}}
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "smoke.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(static_dir),
        }
        failures: dict[str, list[str]] = {
            "console_errors": [],
            "page_errors": [],
            "server_errors": [],
        }
        download_dir = work_dir / "downloads"
        download_dir.mkdir()

        with running_app(allocate_port(), env, work_dir / "app.log") as base_url:
            client = HttpClient(base_url)
            login(client, username, password)
            checks.append("真实 uvicorn 应用启动并通过 HTTP 建立管理员会话")

            status, _, response_body = client.request("GET", "/api/assets")
            if status != 200:
                raise AssertionError(f"读取资产失败，HTTP {status}。")
            assets = json.loads(response_body)
            if len(assets) < 3:
                raise AssertionError("临时数据库未提供三项种子资产。")
            first_id, second_id, different_id = [
                str(asset["asset_id"]) for asset in assets[:3]
            ]

            upload_file(client, first_id, source_files["first"], source_files["first"].name)
            upload_file(client, second_id, source_files["second"], source_files["second"].name)
            upload_file(
                client,
                different_id,
                source_files["different"],
                source_files["different"].name,
            )
            checks.append("上传两个异路径异文件名的相同原文件及一个不同原文件")

            status, _, response_body = client.request("GET", REVIEW_PATH)
            if status != 200:
                raise AssertionError(
                    f"重复原文件审核失败，HTTP {status}："
                    f"{response_body.decode('utf-8', 'replace')}"
                )
            groups = json.loads(response_body).get("groups")
            if not isinstance(groups, list) or len(groups) != 1:
                raise AssertionError(f"重复审核应仅返回一组重复内容：{groups}")
            group = groups[0]
            expected_sha256 = hashlib.sha256(source_bytes["first"]).hexdigest()
            review_files = group.get("files", [])
            if (
                group.get("sha256") != expected_sha256
                or group.get("size_bytes") != len(source_bytes["first"])
                or group.get("match_basis") != "sha256+size"
                or {item.get("asset_id") for item in review_files}
                != {first_id, second_id}
                or {item.get("file_name") for item in review_files}
                != {source_files["first"].name, source_files["second"].name}
            ):
                raise AssertionError(f"内容重复分组或元数据不符合预期：{group}")
            expected_paths = {
                first_id: f"/api/assets/{quote(first_id, safe='')}/original-file",
                second_id: f"/api/assets/{quote(second_id, safe='')}/original-file",
            }
            if {item["asset_id"]: item["path"] for item in review_files} != expected_paths:
                raise AssertionError("重复审核结果中的原文件 API 路径不匹配。")
            checks.append("重复审核按 SHA-256 和大小分组，忽略文件名及本地路径差异")

            for asset_id in (first_id, second_id):
                status, _, downloaded = client.request(
                    "GET", f"/api/assets/{quote(asset_id, safe='')}/original-file"
                )
                if status != 200 or downloaded != source_bytes["first"]:
                    raise AssertionError(f"{asset_id} 单项原文件下载字节不匹配。")
            checks.append("单项原文件下载逐字节匹配上传源文件")

            export_status, _, export_body = client.json_request(
                "POST", EXPORT_PATH, {"asset_ids": [first_id, second_id]}
            )
            if export_status != 200:
                raise AssertionError(
                    f"重复原文件导出失败，HTTP {export_status}："
                    f"{export_body.decode('utf-8', 'replace')}"
                )
            with ZipFile(io.BytesIO(export_body)) as archive:
                archive_names = archive.namelist()
                if archive_names.count("导出说明.csv") != 1:
                    raise AssertionError(f"导出 ZIP 清单不符合预期：{archive_names}")
                rows = list(
                    csv.DictReader(
                        io.StringIO(archive.read("导出说明.csv").decode("utf-8-sig"))
                    )
                )
                if not rows or list(rows[0]) != EXPORT_COLUMNS:
                    raise AssertionError("导出说明 CSV 列不符合当前契约。")
                report = {row["资产编号"]: row for row in rows}
                if set(report) != {first_id, second_id}:
                    raise AssertionError(f"导出说明 CSV 资产不匹配：{list(report)}")
                for export_index, (asset_id, expected_name) in enumerate(
                    (
                        (first_id, source_files["first"].name),
                        (second_id, source_files["second"].name),
                    ),
                    start=1,
                ):
                    row = report[asset_id]
                    archive_name = row["归档文件名"]
                    if (
                        row["导出状态"] != "已导出"
                        or not archive_name.startswith(f"{export_index:04d}-{asset_id}-")
                        or not archive_name.endswith(expected_name)
                        or archive_name not in archive_names
                        or archive.read(archive_name) != source_bytes["first"]
                    ):
                        raise AssertionError(f"{asset_id} ZIP 导出内容或清单不匹配：{row}")
            checks.append("批量导出 ZIP 清单关联两项资产，解压内容逐字节匹配")

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=_chromium_executable(playwright),
                    downloads_path=str(download_dir),
                )
                try:
                    context = browser.new_context(
                        viewport={"width": 1440, "height": 1000},
                        accept_downloads=True,
                    )

                    def watch_page(page) -> None:
                        page.on(
                            "console",
                            lambda message: failures["console_errors"].append(
                                message.text
                            )
                            if message.type == "error"
                            else None,
                        )
                        page.on(
                            "pageerror",
                            lambda error: failures["page_errors"].append(str(error)),
                        )

                    context.on("page", watch_page)
                    context.on(
                        "response",
                        lambda response: failures["server_errors"].append(
                            f"{response.status} {response.request.method} "
                            f"{urlsplit(response.url).path}"
                        )
                        if response.status >= 500
                        else None,
                    )
                    page = context.new_page()
                    page.set_default_timeout(15_000)
                    page.goto(
                        f"{base_url}/auth/login?{urlencode({'next': '/'})}"
                    )
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")
                    page.get_by_test_id("room-assets-tab").click()
                    expect(
                        page.get_by_role("heading", name="房间设备清单", exact=True)
                    ).to_be_visible()

                    page.get_by_test_id("toggle-duplicate-review").click()
                    panel = page.get_by_test_id("duplicate-review-panel")
                    expect(panel).to_be_visible()
                    expect(panel.locator(".duplicate-review-group")).to_have_count(1)
                    review_group = panel.locator(".duplicate-review-group").first
                    expect(review_group.locator("h4")).to_have_text("重复组 1")
                    expect(review_group.locator(".duplicate-group-heading")).to_contain_text(
                        f"{len(source_bytes['first'])} 字节"
                    )
                    expect(review_group.locator(".duplicate-match-basis")).to_contain_text(
                        "SHA-256 + 文件大小"
                    )
                    file_rows = review_group.locator(".duplicate-file-list li")
                    expect(file_rows).to_have_count(2)
                    for asset_id, file_path in (
                        (first_id, source_files["first"]),
                        (second_id, source_files["second"]),
                    ):
                        file_row = file_rows.filter(has_text=asset_id)
                        expect(file_row).to_have_count(1)
                        expect(file_row).to_contain_text(file_path.name)
                        expect(file_row.locator(".duplicate-file-path")).to_have_text(
                            expected_paths[asset_id]
                        )
                    checks.append(
                        "真实浏览器登录生产构建，审查面板显示一组预期大小及两项原文件路径"
                    )

                    with page.expect_download() as download_info:
                        page.get_by_test_id("export-duplicate-review-csv").click()
                    download = download_info.value
                    if download.failure():
                        raise AssertionError(f"浏览器 CSV 下载失败：{download.failure()}")
                    if download.suggested_filename != "资产重复原文件审查.csv":
                        raise AssertionError(
                            f"CSV 下载文件名错误：{download.suggested_filename}"
                        )
                    csv_path = download_dir / download.suggested_filename
                    download.save_as(str(csv_path))
                    with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
                        reader = csv.DictReader(csv_file)
                        csv_rows = list(reader)
                        if reader.fieldnames != DUPLICATE_REVIEW_EXPORT_COLUMNS:
                            raise AssertionError(
                                f"浏览器 CSV 列不符合预期：{reader.fieldnames}"
                            )
                    if len(csv_rows) != 2:
                        raise AssertionError(
                            f"浏览器 CSV 应包含两个重复文件记录：{csv_rows}"
                        )
                    csv_by_asset_id = {row["资产编号"]: row for row in csv_rows}
                    if set(csv_by_asset_id) != {first_id, second_id}:
                        raise AssertionError(
                            f"浏览器 CSV 资产编号不匹配：{list(csv_by_asset_id)}"
                        )
                    for asset_id, file_path in (
                        (first_id, source_files["first"]),
                        (second_id, source_files["second"]),
                    ):
                        expected_row = {
                            "重复组": "重复组 1",
                            "匹配依据": "SHA-256 + 文件大小",
                            "SHA-256": expected_sha256,
                            "文件大小（字节）": str(len(source_bytes["first"])),
                            "资产编号": asset_id,
                            "文件名": file_path.name,
                            "原文件路径": expected_paths[asset_id],
                        }
                        if csv_by_asset_id[asset_id] != expected_row:
                            raise AssertionError(
                                f"浏览器 CSV 记录不匹配：{csv_by_asset_id[asset_id]}"
                            )
                    checks.append(
                        "真实浏览器下载 CSV，校验 UTF-8 BOM、列名及两项记录"
                    )
                    context.close()
                finally:
                    browser.close()

            problems = [
                f"{name}: {items}" for name, items in failures.items() if items
            ]
            if problems:
                raise AssertionError("浏览器错误或服务端 5xx：" + "；".join(problems))

        unchanged_sources = {
            key: path.read_bytes() == original_snapshots[key]
            for key, path in source_files.items()
        }
        if not all(unchanged_sources.values()):
            raise AssertionError(f"烟测源文件字节被意外修改：{unchanged_sources}")
        checks.append("确认全部临时源文件在上传、审核和导出后保持原始字节")

    return {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI over uvicorn and HTTP",
        "temporary_directory": "$TMPDIR/asset-duplicate-review-*",
        "checks": checks,
        "browser_errors": failures,
        "duplicate_group": {
            "sha256": expected_sha256,
            "size_bytes": len(source_bytes["first"]),
            "asset_ids": [first_id, second_id],
            "different_file_names": [source_files["first"].name, source_files["second"].name],
        },
        "exported_file_count": 2,
        "source_files_unchanged": unchanged_sources,
    }


def main() -> None:
    print(json.dumps(verify(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
