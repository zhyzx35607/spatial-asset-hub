#!/usr/bin/env python3
"""通过真实 HTTP 服务验证已存储三维模型重复审查及 CSV 导出。"""

from __future__ import annotations

import csv
import hashlib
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
from urllib.parse import quote, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = ROOT / "examples" / "duplicate_assets"
REVIEW_PATH = "/api/assets/spatial-model-duplicate-review"
CSV_FILENAME = "已存储三维模型重复审查.csv"
CSV_COLUMNS = [
    "重复组",
    "SHA-256",
    "重复数量",
    "模型名称",
    "格式",
    "文件大小（字节）",
    "处理建议",
    "路径",
]
MODEL_FILES = {
    "duplicate_first": "synthetic-triangle.obj",
    "duplicate_second": "synthetic-triangle-copy.obj",
    "near_similar": "synthetic-triangle-near.obj",
    "standalone_stl": "synthetic-tetrahedron.stl",
    "standalone_ply": "synthetic-points.ply",
}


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
                    with build_opener().open(
                        f"{base_url}/api/health", timeout=1
                    ) as response:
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


def upload_model(
    client: HttpClient, asset_id: str, source_path: Path, filename: str
) -> str:
    boundary = f"----spatial-model-duplicate-{secrets.token_hex(16)}"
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
        f"/api/assets/{quote(asset_id, safe='')}/model",
        body,
        f"multipart/form-data; boundary={boundary}",
    )
    if status != 200:
        raise AssertionError(
            f"上传 {asset_id} 模型失败，HTTP {status}："
            f"{response_body.decode('utf-8', 'replace')}"
        )
    result = json.loads(response_body)
    if result.get("filename") != filename:
        raise AssertionError(f"{asset_id} 模型上传响应文件名不匹配：{result}")
    download_url = result.get("download_url")
    if not isinstance(download_url, str) or not download_url.startswith(
        "/api/asset-models/"
    ):
        raise AssertionError(f"{asset_id} 模型上传响应缺少下载路径：{result}")
    return download_url


def find_chromium(playwright) -> tuple[str | None, str | None]:
    configured = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
    if configured:
        executable = Path(configured).expanduser()
        if executable.is_file() and os.access(executable, os.X_OK):
            return str(executable), None
        return None, f"配置的 Chromium 不可执行：{executable}"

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
            return str(executable), None
    return None, "未找到现有 Chromium，浏览器界面验证已跳过"


def browser_prerequisite(static_dir: Path) -> tuple[object | None, str | None]:
    if not (static_dir / "index.html").is_file():
        return None, f"前端构建目录缺少 index.html：{static_dir}"
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, "未安装 Playwright，浏览器界面验证已跳过"
    return sync_playwright, None


def verify_browser(
    sync_playwright,
    executable: str,
    base_url: str,
    username: str,
    password: str,
    expected_group: dict[str, object],
    expected_sha256: str,
    download_dir: Path,
) -> dict[str, object]:
    from playwright.sync_api import expect

    browser_failures: dict[str, list[str]] = {
        "console_errors": [],
        "page_errors": [],
        "server_errors": [],
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=executable,
            downloads_path=str(download_dir),
        )
        try:
            context = browser.new_context(
                viewport={"width": 1440, "height": 1000}, accept_downloads=True
            )
            def watch_page(page) -> None:
                page.on(
                    "console",
                    lambda message: browser_failures["console_errors"].append(
                        message.text
                    )
                    if message.type == "error"
                    else None,
                )
                page.on(
                    "pageerror",
                    lambda error: browser_failures["page_errors"].append(str(error)),
                )

            context.on("page", watch_page)
            context.on(
                "response",
                lambda response: browser_failures["server_errors"].append(
                    f"{response.status} {response.request.method} {response.url}"
                )
                if response.status >= 500
                else None,
            )
            page = context.new_page()
            page.set_default_timeout(15_000)
            page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
            page.get_by_label("账号").fill(username)
            page.get_by_label("密码").fill(password)
            page.get_by_role("button", name="登录", exact=True).click()
            expect(page).to_have_url(base_url + "/")
            page.get_by_test_id("room-assets-tab").click()
            page.get_by_test_id("toggle-spatial-model-duplicate-review").click()

            panel = page.get_by_test_id("spatial-model-duplicate-review-panel")
            expect(panel).to_be_visible()
            groups = panel.locator(".spatial-model-duplicate-review-group")
            expect(groups).to_have_count(1)
            group = groups.first
            expect(group.locator("h4")).to_have_text("重复组 1")
            expect(group.locator(".duplicate-group-heading")).to_contain_text(
                f"{expected_group['duplicate_count']} 个模型"
            )
            expect(group.locator(".duplicate-group-heading")).to_contain_text(
                f"{expected_group['size_bytes']} 字节"
            )
            file_rows = group.locator(".spatial-model-duplicate-review-files li")
            expect(file_rows).to_have_count(2)
            for item in expected_group["files"]:
                file_row = file_rows.filter(has_text=item["file_name"])
                expect(file_row).to_have_count(1)
                expect(file_row).to_contain_text(item["asset_id"])
                expect(file_row).to_contain_text(
                    "建议保留"
                    if item["recommendation"] == "keep"
                    else "清理候选"
                )
                expect(file_row.locator(".spatial-model-duplicate-file-path")).to_have_text(
                    item["path"]
                )

            with page.expect_download() as download_info:
                page.get_by_test_id(
                    "export-spatial-model-duplicate-review-csv"
                ).click()
            download = download_info.value
            if download.failure():
                raise AssertionError(f"浏览器 CSV 下载失败：{download.failure()}")
            if download.suggested_filename != CSV_FILENAME:
                raise AssertionError(f"CSV 下载文件名错误：{download.suggested_filename}")
            csv_path = download_dir / download.suggested_filename
            download.save_as(str(csv_path))
            if not csv_path.read_bytes().startswith(b"\xef\xbb\xbf"):
                raise AssertionError("空间模型审查 CSV 缺少 UTF-8 BOM。")
            with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
                reader = csv.DictReader(csv_file)
                rows = list(reader)
                if reader.fieldnames != CSV_COLUMNS:
                    raise AssertionError(f"空间模型 CSV 列不符合预期：{reader.fieldnames}")
            expected_rows = []
            for item in expected_group["files"]:
                expected_rows.append(
                    {
                        "重复组": "重复组 1",
                        "SHA-256": expected_sha256,
                        "重复数量": str(expected_group["duplicate_count"]),
                        "模型名称": item["file_name"],
                        "格式": item["format"],
                        "文件大小（字节）": str(item["size_bytes"]),
                        "处理建议": (
                            "建议保留"
                            if item["recommendation"] == "keep"
                            else "清理候选"
                        ),
                        "路径": item["path"],
                    }
                )
            if rows != expected_rows:
                raise AssertionError(f"空间模型审查 CSV 记录不匹配：{rows}")

            context.close()
        finally:
            browser.close()
    problems = [f"{name}: {items}" for name, items in browser_failures.items() if items]
    if problems:
        raise AssertionError("浏览器错误或服务端 5xx：" + "；".join(problems))
    return {
        "csv_filename": CSV_FILENAME,
        "csv_columns": CSV_COLUMNS,
        "csv_rows": 2,
        "browser_errors": browser_failures,
    }


def verify() -> dict[str, object]:
    static_dir = Path(
        os.environ.get("SMOKE_STATIC_DIR", ROOT / "frontend/dist")
    ).expanduser().resolve()
    source_paths = {
        key: EXAMPLES_DIR / filename for key, filename in MODEL_FILES.items()
    }
    source_bytes = {key: path.read_bytes() for key, path in source_paths.items()}
    if source_bytes["duplicate_first"] != source_bytes["duplicate_second"]:
        raise AssertionError("两份合成重复 OBJ 示例的内容应逐字节相同。")
    if source_bytes["duplicate_first"] == source_bytes["near_similar"]:
        raise AssertionError("近似模型示例应具有不同内容。")

    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()
    temp_parent.mkdir(parents=True, exist_ok=True)
    checks: list[str] = []
    with tempfile.TemporaryDirectory(
        prefix="spatial-model-duplicate-assets-", dir=temp_parent
    ) as temp_dir:
        work_dir = Path(temp_dir)
        username = "spatial-model-duplicate-smoke-admin"
        password = secrets.token_urlsafe(32)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "smoke.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(
                {username: {"password": password, "role": "admin"}}
            ),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(static_dir),
        }
        with running_app(allocate_port(), env, work_dir / "app.log") as base_url:
            client = HttpClient(base_url)
            login(client, username, password)
            checks.append("真实 uvicorn 应用启动并通过 HTTP 建立管理员会话")

            status, _, response_body = client.request("GET", "/api/assets")
            if status != 200:
                raise AssertionError(f"读取资产失败，HTTP {status}。")
            assets = json.loads(response_body)
            if len(assets) < len(MODEL_FILES):
                raise AssertionError(
                    f"临时数据库资产数不足以上传所有模型：{len(assets)}"
                )
            asset_ids = [str(asset["asset_id"]) for asset in assets[: len(MODEL_FILES)]]
            if len(set(asset_ids)) != len(MODEL_FILES):
                raise AssertionError(f"测试资产编号不唯一：{asset_ids}")

            uploads: dict[str, dict[str, str]] = {}
            for key, asset_id in zip(MODEL_FILES, asset_ids, strict=True):
                filename = MODEL_FILES[key]
                download_url = upload_model(
                    client, asset_id, source_paths[key], filename
                )
                uploads[key] = {
                    "asset_id": asset_id,
                    "file_name": filename,
                    "download_url": download_url,
                }
            checks.append(
                "上传两份异名相同 OBJ、近似但不同 OBJ，以及独立 STL 和 PLY"
            )

            status, _, response_body = client.request("GET", REVIEW_PATH)
            if status != 200:
                raise AssertionError(
                    f"三维模型重复审查失败，HTTP {status}："
                    f"{response_body.decode('utf-8', 'replace')}"
                )
            review = json.loads(response_body)
            groups = review.get("groups")
            expected_sha256 = hashlib.sha256(source_bytes["duplicate_first"]).hexdigest()
            duplicate_keys = {"duplicate_first", "duplicate_second"}
            duplicate_asset_ids = {uploads[key]["asset_id"] for key in duplicate_keys}
            duplicate_names = {uploads[key]["file_name"] for key in duplicate_keys}
            if (
                review.get("read_only") is not True
                or review.get("algorithm") != "sha256"
                or review.get("scope") != "stored_spatial_models"
                or not isinstance(groups, list)
                or len(groups) != 1
            ):
                raise AssertionError(f"重复审查返回不符合预期：{review}")
            group = groups[0]
            files = group.get("files", [])
            if (
                group.get("sha256") != expected_sha256
                or group.get("size_bytes") != len(source_bytes["duplicate_first"])
                or group.get("duplicate_count") != 2
                or {item.get("asset_id") for item in files} != duplicate_asset_ids
                or {item.get("file_name") for item in files} != duplicate_names
                or any(item.get("format") != "OBJ" for item in files)
                or {item.get("recommendation") for item in files}
                != {"keep", "cleanup_candidate"}
            ):
                raise AssertionError(f"重复分组或建议不符合预期：{group}")
            unrelated_names = {
                uploads["near_similar"]["file_name"],
                uploads["standalone_stl"]["file_name"],
                uploads["standalone_ply"]["file_name"],
            }
            if any(item.get("file_name") in unrelated_names for item in files):
                raise AssertionError("近似模型或独立模型被误报为重复内容。")
            expected_duplicate_files = sorted(
                (uploads[key] for key in duplicate_keys),
                key=lambda item: (
                    item["asset_id"].casefold(),
                    item["asset_id"],
                    item["file_name"].casefold(),
                    item["file_name"],
                ),
            )
            expected_file_names = [
                item["file_name"] for item in expected_duplicate_files
            ]
            actual_file_names = [item["file_name"] for item in files]
            if actual_file_names != expected_file_names:
                raise AssertionError(
                    f"重复模型顺序与资产编号排序不匹配：{actual_file_names}"
                )
            expected_recommendations = {
                expected_file_names[0]: "keep",
                expected_file_names[1]: "cleanup_candidate",
            }
            actual_recommendations = {
                item["file_name"]: item["recommendation"] for item in files
            }
            if actual_recommendations != expected_recommendations:
                raise AssertionError(
                    f"重复建议与资产编号排序不匹配：{actual_recommendations}"
                )
            checks.append("审查仅将 SHA-256 完全相同的两项 OBJ 分组并返回两种建议")

            for key, uploaded in uploads.items():
                status, _, downloaded = client.request("GET", uploaded["download_url"])
                if status != 200 or downloaded != source_bytes[key]:
                    raise AssertionError(
                        f"{uploaded['file_name']} 审查后下载字节与上传内容不同。"
                    )
            checks.append("审查后通过模型下载 API 逐字节核对全部五个已上传模型")

            static_result = browser_prerequisite(static_dir)
            browser_result: dict[str, object] | None = None
            original_file_smoke: dict[str, object] | None = None
            browser_skip_reason = static_result[1]
            if static_result[0] is not None:
                sync_playwright = static_result[0]
                with sync_playwright() as playwright:
                    executable, browser_skip_reason = find_chromium(playwright)
                if executable:
                    from smoke_asset_duplicate_review import verify as verify_original_files

                    original_file_smoke = verify_original_files()
                    checks.append("原文件重复审查冒烟仍通过真实 HTTP 和浏览器验证")
                    try:
                        browser_result = verify_browser(
                            static_result[0],
                            executable,
                            base_url,
                            username,
                            password,
                            group,
                            expected_sha256,
                            work_dir / "downloads",
                        )
                    except Exception as error:
                        raise RuntimeError(f"浏览器界面验证失败：{error}") from error
                    checks.append("浏览器界面显示重复模型、建议并导出字段正确的 UTF-8 CSV")
                    for uploaded in uploads.values():
                        status, _, downloaded = client.request(
                            "GET", uploaded["download_url"]
                        )
                        key = next(
                            model_key
                            for model_key, model in uploads.items()
                            if model["download_url"] == uploaded["download_url"]
                        )
                        if status != 200 or downloaded != source_bytes[key]:
                            raise AssertionError(
                                f"CSV 导出后 {uploaded['file_name']} 下载字节不匹配。"
                            )
                    checks.append("浏览器 CSV 导出后再次逐字节核对全部模型下载")

        return {
            "verified_at": datetime.now(UTC).isoformat(),
            "application": "FastAPI over uvicorn and HTTP",
            "temporary_directory": "$TMPDIR/spatial-model-duplicate-assets-*",
            "checks": checks,
            "browser": browser_result
            if browser_result is not None
            else {"skipped": browser_skip_reason},
            "original_file_smoke": original_file_smoke
            if original_file_smoke is not None
            else {"skipped": browser_skip_reason},
            "duplicate_group": {
                "sha256": expected_sha256,
                "size_bytes": len(source_bytes["duplicate_first"]),
                "asset_ids": sorted(duplicate_asset_ids),
                "file_names": sorted(duplicate_names),
                "recommendations": {
                    item["file_name"]: item["recommendation"] for item in files
                },
            },
            "uploaded_model_count": len(uploads),
            "source_files_unchanged": {
                path.name: path.read_bytes() == source_bytes[key]
                for key, path in source_paths.items()
            },
        }


def main() -> None:
    print(json.dumps(verify(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
