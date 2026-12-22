#!/usr/bin/env python3
"""验证资产格式筛选 API、匹配结果导出和夹具只读性。"""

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
from pathlib import Path
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ROOT / "examples" / "format_filter"
ASSET_PATH = "/api/equipment-checkout/assets"
EXPORT_PATH = "/api/assets/inventory/export.csv"
CSV_HEADER = [
    "资产编号",
    "资产名称",
    "文件名",
    "文件格式",
    "文件大小（字节）",
    "当前预览状态",
]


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
    ) -> tuple[int, bytes]:
        headers = {"Content-Type": content_type} if content_type else {}
        request = Request(f"{self.base_url}{path}", data=body, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=20) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, error.read()

    def json_request(self, method: str, path: str, value: object) -> tuple[int, bytes]:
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
                    raise RuntimeError("隔离 FastAPI 服务启动失败。")
                try:
                    with build_opener().open(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            yield base_url
                            return
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            raise RuntimeError("等待隔离 FastAPI 服务启动超时。")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def fixture_snapshot() -> dict[str, str]:
    return {
        path.relative_to(FIXTURE_DIR).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(FIXTURE_DIR.rglob("*"))
        if path.is_file()
    }


def snapshot_digest(snapshot: dict[str, str]) -> str:
    content = "".join(f"{path}\0{digest}\n" for path, digest in sorted(snapshot.items()))
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def require_fixture_unchanged(before: dict[str, str]) -> dict[str, object]:
    after = fixture_snapshot()
    if before != after:
        before_paths = set(before)
        after_paths = set(after)
        added = sorted(after_paths - before_paths)
        removed = sorted(before_paths - after_paths)
        changed = sorted(path for path in before_paths & after_paths if before[path] != after[path])
        raise AssertionError(
            "格式筛选输入夹具在运行期间发生变化："
            f"新增={added}，删除={removed}，内容变化={changed}"
        )
    return {
        "file_count_before": len(before),
        "file_count_after": len(after),
        "snapshot_sha256_before": snapshot_digest(before),
        "snapshot_sha256_after": snapshot_digest(after),
    }


def login(client: HttpClient, username: str, password: str) -> None:
    body = urlencode({"username": username, "password": password, "next": "/"}).encode()
    status, response_body = client.request(
        "POST", "/auth/login", body, "application/x-www-form-urlencoded"
    )
    require(status == 200, f"隔离管理员登录失败，HTTP {status}。")
    status, response_body = client.request("GET", "/auth/me")
    require(
        status == 200 and json.loads(response_body).get("username") == username,
        "隔离管理员会话未建立。",
    )


def create_asset(client: HttpClient, asset_id: str, name: str) -> None:
    status, body = client.json_request(
        "POST",
        "/api/assets",
        {
            "asset_id": asset_id,
            "name": name,
            "asset_type": "格式筛选烟测",
            "serial_number": asset_id,
        },
    )
    require(status == 201, f"创建合成资产失败，HTTP {status}。")
    require(json.loads(body).get("asset_id") == asset_id, "创建资产响应编号异常。")


def upload_model(client: HttpClient, asset_id: str, filename: str, data: bytes) -> None:
    boundary = f"----spatial-format-filter-{secrets.token_hex(12)}"
    body = b"".join(
        (
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode(),
            b"Content-Type: application/octet-stream\r\n\r\n",
            data,
            f"\r\n--{boundary}--\r\n".encode(),
        )
    )
    status, response_body = client.request(
        "PUT",
        f"/api/assets/{quote(asset_id, safe='')}/model",
        body,
        f"multipart/form-data; boundary={boundary}",
    )
    require(status == 200, f"上传合成模型失败，HTTP {status}。")
    require(json.loads(response_body).get("filename") == filename, "模型文件名响应异常。")


def parse_csv(body: bytes) -> list[list[str]]:
    require(body.startswith(b"\xef\xbb\xbf"), "导出 CSV 缺少 UTF-8 BOM。")
    csv_bytes = body[3:]
    require(csv_bytes.endswith(b"\r\n"), "导出 CSV 未使用 CRLF 行结束符。")
    require(b"\n" not in csv_bytes.replace(b"\r\n", b""), "导出 CSV 含有裸 LF。")
    try:
        text = csv_bytes.decode("utf-8")
        return list(csv.reader(io.StringIO(text, newline="")))
    except (UnicodeError, csv.Error) as exc:
        raise AssertionError(f"导出 CSV 解析失败：{exc}") from exc


def verify_live_api() -> dict[str, object]:
    assets_data = json.loads((FIXTURE_DIR / "assets.json").read_text(encoding="utf-8"))
    filters_data = json.loads(
        (FIXTURE_DIR / "expected_filters.json").read_text(encoding="utf-8")
    )
    fixture_assets = assets_data["assets"]
    expected_filters = filters_data["filters"]
    require(len(fixture_assets) == 4, "格式筛选夹具必须包含四项合成资产。")
    require(len(expected_filters) == 8, "格式筛选夹具必须包含八组筛选预期。")

    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()
    temp_parent.mkdir(parents=True, exist_ok=True)
    username = "spatial-format-filter-smoke-admin"
    password = secrets.token_urlsafe(24)
    users = {username: {"password": password, "role": "admin"}}
    token = secrets.token_hex(5).upper()

    with tempfile.TemporaryDirectory(prefix="spatial-format-filter-", dir=temp_parent) as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "smoke.sqlite3"),
            "SPATIAL_HUB_MODEL_FILES_ROOT": str(work_dir / "model-files"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
        }
        with running_app(allocate_port(), env, work_dir / "app.log") as base_url:
            client = HttpClient(base_url)
            login(client, username, password)

            mapped_ids: dict[str, str] = {}
            for fixture in fixture_assets:
                fixture_id = fixture["asset_id"]
                asset_id = f"FF-SMOKE-{token}-{fixture_id}"
                mapped_ids[fixture_id] = asset_id
                create_asset(client, asset_id, f"{token} {fixture['name']}")
                model_path = fixture.get("model_path")
                if model_path is not None:
                    upload_model(
                        client,
                        asset_id,
                        fixture["filename"],
                        (FIXTURE_DIR / model_path).read_bytes(),
                    )

            filter_results: list[dict[str, object]] = []
            empty_filter_count = 0
            for expected in expected_filters:
                params = {"q": token}
                if expected["file_format"] is not None:
                    params["file_format"] = expected["file_format"]
                if expected["preview_status"] is not None:
                    params["preview_status"] = expected["preview_status"]
                status, body = client.request("GET", f"{ASSET_PATH}?{urlencode(params)}")
                require(status == 200, f"筛选 {expected['name']} 返回 HTTP {status}。")
                assets = json.loads(body)
                require(isinstance(assets, list), f"筛选 {expected['name']} 未返回数组。")
                actual_ids = [asset["asset_id"] for asset in assets]
                expected_ids = [mapped_ids[asset_id] for asset_id in expected["asset_ids"]]
                require(
                    len(actual_ids) == len(expected_ids),
                    f"筛选 {expected['name']} 匹配数量不正确：预期 {len(expected_ids)}，实际 {len(actual_ids)}。",
                )
                require(
                    len(actual_ids) == len(set(actual_ids)) and set(actual_ids) == set(expected_ids),
                    f"筛选 {expected['name']} 匹配资产不正确。",
                )

                export_status, export_body = client.json_request(
                    "POST", EXPORT_PATH, {"asset_ids": actual_ids}
                )
                require(export_status == 200, f"筛选 {expected['name']} 导出失败。")
                rows = parse_csv(export_body)
                require(rows and rows[0] == CSV_HEADER, "导出 CSV 六列表头不匹配。")
                exported_ids = [row[0] for row in rows[1:]]
                require(
                    len(exported_ids) == len(expected_ids)
                    and set(exported_ids) == set(expected_ids),
                    f"筛选 {expected['name']} 的 CSV 含非匹配资产或缺少匹配资产。",
                )
                if not expected_ids:
                    empty_filter_count += 1
                    require(rows == [CSV_HEADER], "无匹配筛选导出应仅包含 CSV 表头。")
                filter_results.append(
                    {"name": expected["name"], "matched_count": len(actual_ids)}
                )

            return {
                "formal_list_endpoint": ASSET_PATH,
                "formal_export_endpoint": EXPORT_PATH,
                "filter_cases": len(filter_results),
                "matched_counts": [result["matched_count"] for result in filter_results],
                "no_match_cases": empty_filter_count,
                "checks": [
                    "八组正式 API 筛选的匹配资产和数量均与夹具预期一致",
                    "每组 CSV 仅包含该筛选的匹配资产",
                    "空交集返回 []，其 CSV 仅包含六列表头",
                ],
            }


def main() -> int:
    before = fixture_snapshot()
    try:
        subprocess.run(
            [sys.executable, str(FIXTURE_DIR / "verify.py")],
            cwd=ROOT,
            check=True,
        )
        result = verify_live_api()
    finally:
        input_snapshot = require_fixture_unchanged(before)
    result["input_files_before"] = input_snapshot["file_count_before"]
    result["input_files_after"] = input_snapshot["file_count_after"]
    result["input_snapshot_sha256_before"] = input_snapshot["snapshot_sha256_before"]
    result["input_snapshot_sha256_after"] = input_snapshot["snapshot_sha256_after"]
    result["input_files_unchanged"] = True
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"格式筛选 smoke 失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
