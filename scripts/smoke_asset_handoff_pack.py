#!/usr/bin/env python3
"""通过真实 HTTP 服务验证资产交接包 ZIP、清单路径和原始字节。"""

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
from http.cookiejar import CookieJar
from pathlib import Path, PurePosixPath
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
ASSET_IDS = [
    "EQ-STK-101-001",
    "EQ-STK-101-002",
    "EQ-STK-101-003",
]
MISSING_ASSET_ID = "EQ-HANDOFF-SMOKE-MISSING-001"
UPLOAD_FILENAME = "交接附件.bin"
MODEL_FIXTURE_PATH = ROOT / "examples/asset_download/sample-triangle.obj"
MANIFEST_COLUMNS = [
    "资产编号",
    "资产名称",
    "资产类型",
    "序列号",
    "标签",
    "房间",
    "文件类别",
    "原文件名",
    "归档相对路径",
    "文件媒体类型/格式",
    "状态",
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
            f"{self.base_url}{path}",
            data=body,
            headers=headers,
            method=method,
        )
        try:
            with self.opener.open(request, timeout=30) as response:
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
                    raise RuntimeError(f"FastAPI 启动失败。运行日志：\n{details}")
                try:
                    with build_opener().open(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            yield base_url
                            return
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            details = log_path.read_text(encoding="utf-8")[-4000:]
            raise RuntimeError(f"等待 FastAPI 启动超时。运行日志：\n{details}")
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
            f"管理员登录失败，HTTP {status}：{response_body.decode('utf-8', 'replace')}"
        )
    status, _, response_body = client.request("GET", "/auth/me")
    if status != 200 or json.loads(response_body).get("username") != username:
        raise AssertionError("HTTP 会话未成功建立管理员身份。")


def upload_file(
    client: HttpClient,
    asset_id: str,
    source_path: Path,
    resource_type: str,
    filename: str,
) -> None:
    boundary = f"----asset-handoff-smoke-{secrets.token_hex(16)}"
    content = source_path.read_bytes()
    body = b"".join(
        [
            f"--{boundary}\r\n".encode("ascii"),
            (
                f'Content-Disposition: form-data; name="file"; '
                f'filename="{filename}"\r\n'
            ).encode("utf-8"),
            b"Content-Type: application/octet-stream\r\n\r\n",
            content,
            f"\r\n--{boundary}--\r\n".encode("ascii"),
        ]
    )
    status, _, response_body = client.request(
        "PUT",
        f"/api/assets/{quote(asset_id, safe='')}/{resource_type}",
        body,
        f"multipart/form-data; boundary={boundary}",
    )
    if status != 200:
        raise AssertionError(
            f"上传 {asset_id} 失败，HTTP {status}："
            f"{response_body.decode('utf-8', 'replace')}"
        )
    upload_result = json.loads(response_body)
    if resource_type == "original-file" and upload_result.get("size") != len(content):
        raise AssertionError(f"原文件上传 API 对 {asset_id} 返回的文件大小不匹配。")
    if resource_type == "model" and upload_result.get("filename") != filename:
        raise AssertionError(f"模型上传 API 对 {asset_id} 返回的文件名不匹配。")


def _manifest_rows(
    archive: ZipFile, archive_names: list[str]
) -> tuple[str, list[dict[str, str]]]:
    manifest_name = "清单.csv"
    if archive_names.count(manifest_name) != 1:
        raise AssertionError(f"ZIP 必须在根目录包含唯一‘清单.csv’：{archive_names}")

    raw = archive.read(manifest_name)
    if not raw.startswith(b"\xef\xbb\xbf"):
        raise AssertionError("清单.csv 必须使用 UTF-8 BOM。")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if reader.fieldnames != MANIFEST_COLUMNS:
        raise AssertionError(
            f"清单.csv 列名或顺序不符合契约：{reader.fieldnames}"
        )
    rows = list(reader)
    if not rows:
        raise AssertionError("清单.csv 缺少记录。")
    return manifest_name, rows


def _safe_relative_archive_path(value: str) -> str:
    normalized = value.replace("\\", "/")
    path = PurePosixPath(normalized)
    if not normalized or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise AssertionError(f"清单包含不安全或空的 ZIP 相对路径：{value!r}")
    return path.as_posix()


def verify() -> dict[str, object]:
    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()
    temp_parent.mkdir(parents=True, exist_ok=True)
    checks: list[str] = []
    exported_files: list[dict[str, object]] = []

    with tempfile.TemporaryDirectory(prefix="asset-handoff-pack-", dir=temp_parent) as temp_dir:
        work_dir = Path(temp_dir)
        fixture_dir = work_dir / "fixtures"
        storage_dir = work_dir / "tmp"
        fixture_dir.mkdir()
        storage_dir.mkdir()

        fixture_bytes = {
            ASSET_IDS[0]: b"handoff fixture one\x00\xff\r\n\x80",
            ASSET_IDS[1]: b"handoff fixture two\x00\xfe\n\x81",
        }
        fixture_paths: dict[str, Path] = {}
        original_hashes: dict[str, str] = {}
        for asset_id, content in fixture_bytes.items():
            fixture_path = fixture_dir / f"{asset_id}.bin"
            fixture_path.write_bytes(content)
            fixture_paths[asset_id] = fixture_path
            original_hashes[asset_id] = hashlib.sha256(content).hexdigest()

        username = "asset-handoff-smoke-admin"
        password = secrets.token_urlsafe(32)
        users = {username: {"password": password, "role": "admin"}}
        env = {
            **os.environ,
            "TMPDIR": str(storage_dir),
            "SPATIAL_HUB_DB_PATH": str(work_dir / "smoke.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend" / "dist"),
        }

        with running_app(allocate_port(), env, work_dir / "app.log") as base_url:
            client = HttpClient(base_url)
            login(client, username, password)
            checks.append("通过真实 uvicorn FastAPI 服务和管理员 HTTP 会话")

            status, _, body = client.request("GET", "/api/assets")
            if status != 200:
                raise AssertionError(f"读取资产清单失败，HTTP {status}。")
            assets = {row["asset_id"]: row for row in json.loads(body)}
            requested_ids = [*ASSET_IDS, MISSING_ASSET_ID]
            if any(asset_id not in assets for asset_id in ASSET_IDS):
                raise AssertionError("隔离临时数据库未提供 smoke 所需的种子资产。")
            checks.append("在隔离临时 SQLite 数据库中读取真实资产 fixture")

            for asset_id, fixture_path in fixture_paths.items():
                upload_file(
                    client, asset_id, fixture_path, "original-file", UPLOAD_FILENAME
                )
            model_filename = MODEL_FIXTURE_PATH.name
            upload_file(
                client,
                ASSET_IDS[0],
                MODEL_FIXTURE_PATH,
                "model",
                model_filename,
            )
            model_bytes = MODEL_FIXTURE_PATH.read_bytes()
            model_hash = hashlib.sha256(model_bytes).hexdigest()
            checks.append("通过原文件和三维模型上传 API 导入二进制与 OBJ fixture")

            status, headers, response_body = client.json_request(
                "POST", "/api/assets/handoff-pack", {"asset_ids": requested_ids}
            )
            if status != 200:
                raise AssertionError(
                    f"交接包请求失败，HTTP {status}："
                    f"{response_body.decode('utf-8', 'replace')}"
                )
            if "zip" not in headers.get("Content-Type", "").lower():
                raise AssertionError(
                    f"交接包响应不是 ZIP：{headers.get('Content-Type')}"
                )
            checks.append("通过 POST /api/assets/handoff-pack 获得真实 ZIP 响应")

            try:
                archive = ZipFile(io.BytesIO(response_body))
            except BadZipFile as exc:
                raise AssertionError("交接包响应无法作为 ZIP 解包。") from exc
            with archive:
                archive_names = archive.namelist()
                if len(archive_names) != len(set(archive_names)):
                    raise AssertionError(f"ZIP 中存在重名成员：{archive_names}")
                manifest_name, rows = _manifest_rows(archive, archive_names)
                rows_by_asset: dict[str, dict[str, dict[str, object]]] = {}
                for row in rows:
                    asset_id = row["资产编号"]
                    category = row["文件类别"]
                    if not asset_id or not category:
                        raise AssertionError(
                            f"交接清单记录缺少资产编号或文件类别：{row}"
                        )
                    categories = rows_by_asset.setdefault(asset_id, {})
                    if category in categories:
                        raise AssertionError(
                            f"资产 {asset_id} 的清单重复记录文件类别 {category!r}。"
                        )
                    categories[category] = row
                if set(rows_by_asset) != set(requested_ids):
                    raise AssertionError(
                        "交接清单资产编号与请求不一致："
                        f"期望 {requested_ids}，实际 {list(rows_by_asset)}"
                    )
                expected_categories = {"原文件", "三维模型"}
                if len(rows) != len(requested_ids) * len(expected_categories):
                    raise AssertionError(
                        "每个所选资产必须在清单中各有原文件和三维模型两条记录。"
                    )
                for asset_id, categories in rows_by_asset.items():
                    if set(categories) != expected_categories:
                        raise AssertionError(
                            f"{asset_id} 清单必须各含原文件和三维模型记录，"
                            f"实际类别为 {list(categories)}。"
                        )

                expected_archive_paths: set[str] = set()
                expected_original_paths: set[str] = set()
                for asset_id, expected_bytes in fixture_bytes.items():
                    row = rows_by_asset[asset_id]["原文件"]
                    if row["状态"] != "已归档":
                        raise AssertionError(
                            f"{asset_id} 原文件状态不是‘已归档’：{row['状态']!r}"
                        )
                    if row["原文件名"] != UPLOAD_FILENAME:
                        raise AssertionError(
                            f"{asset_id} 清单中的原文件名不匹配：{row['原文件名']!r}"
                        )
                    if row["文件媒体类型/格式"] != "application/octet-stream":
                        raise AssertionError(f"{asset_id} 原文件媒体类型不匹配。")
                    relative_path = _safe_relative_archive_path(row["归档相对路径"])
                    if relative_path not in archive_names:
                        raise AssertionError(
                            f"{asset_id} 清单相对路径不存在于 ZIP：{relative_path}"
                        )
                    if relative_path in expected_archive_paths:
                        raise AssertionError(f"不同资产发生 ZIP 路径冲突：{relative_path}")
                    expected_archive_paths.add(relative_path)
                    expected_original_paths.add(relative_path)
                    archived_bytes = archive.read(relative_path)
                    expected_hash = original_hashes[asset_id]
                    if hashlib.sha256(archived_bytes).hexdigest() != expected_hash:
                        raise AssertionError(f"{asset_id} ZIP 文件 SHA-256 与原 fixture 不一致。")
                    if archived_bytes != expected_bytes:
                        raise AssertionError(f"{asset_id} ZIP 文件字节与原 fixture 不一致。")
                    if fixture_paths[asset_id].read_bytes() != expected_bytes:
                        raise AssertionError(f"{asset_id} 上传源 fixture 字节发生变化。")
                    if hashlib.sha256(fixture_paths[asset_id].read_bytes()).hexdigest() != expected_hash:
                        raise AssertionError(f"{asset_id} 上传源 fixture SHA-256 发生变化。")
                    exported_files.append(
                        {
                            "asset_id": asset_id,
                            "relative_path": relative_path,
                            "bytes": len(expected_bytes),
                            "sha256": expected_hash,
                        }
                    )

                model_row = rows_by_asset[ASSET_IDS[0]]["三维模型"]
                if model_row["状态"] != "已归档":
                    raise AssertionError("已上传的三维模型状态不是‘已归档’。")
                if model_row["原文件名"] != model_filename:
                    raise AssertionError("清单中的三维模型原文件名不匹配。")
                if model_row["文件媒体类型/格式"] != "OBJ":
                    raise AssertionError("清单中的三维模型格式不匹配。")
                model_relative_path = _safe_relative_archive_path(
                    model_row["归档相对路径"]
                )
                if model_relative_path not in archive_names:
                    raise AssertionError("清单中的三维模型路径不存在于 ZIP。")
                if model_relative_path in expected_archive_paths:
                    raise AssertionError("三维模型路径与其他归档文件冲突。")
                expected_archive_paths.add(model_relative_path)
                archived_model_bytes = archive.read(model_relative_path)
                if archived_model_bytes != model_bytes:
                    raise AssertionError("ZIP 内三维模型原始字节与 OBJ fixture 不匹配。")
                if hashlib.sha256(archived_model_bytes).hexdigest() != model_hash:
                    raise AssertionError("ZIP 内三维模型 SHA-256 与 OBJ fixture 不匹配。")
                exported_files.append(
                    {
                        "asset_id": ASSET_IDS[0],
                        "relative_path": model_relative_path,
                        "bytes": len(model_bytes),
                        "sha256": model_hash,
                    }
                )

                if len(expected_original_paths) != len(fixture_bytes):
                    raise AssertionError("ZIP 清单没有为每个已上传原文件提供唯一相对路径。")
                if len({PurePosixPath(path).name for path in expected_original_paths}) != 1:
                    raise AssertionError("两份同名原文件在 ZIP 中意外变成不同文件名。")
                file_members = set(archive_names) - {manifest_name}
                if file_members != expected_archive_paths:
                    raise AssertionError(
                        "ZIP 文件成员与清单所列已上传资源不一致："
                        f"清单 {sorted(expected_archive_paths)}，ZIP {sorted(file_members)}"
                    )

                for asset_id in ASSET_IDS[1:2]:
                    model_row = rows_by_asset[asset_id]["三维模型"]
                    if model_row["状态"] != "三维模型未上传":
                        raise AssertionError(
                            f"{asset_id} 缺少三维模型时未返回预期中文状态："
                            f"{model_row['状态']!r}"
                        )
                    if model_row["归档相对路径"]:
                        raise AssertionError("未上传的三维模型不应声明 ZIP 文件路径。")

                missing_asset_rows = rows_by_asset[ASSET_IDS[2]]
                if missing_asset_rows["原文件"]["状态"] != "原文件未上传":
                    raise AssertionError("未上传原文件的资产缺少预期中文状态。")
                if missing_asset_rows["三维模型"]["状态"] != "三维模型未上传":
                    raise AssertionError("未上传三维模型的资产缺少预期中文状态。")
                if any(row["归档相对路径"] for row in missing_asset_rows.values()):
                    raise AssertionError("未上传文件不应在清单中声明 ZIP 文件路径。")

                absent_rows = rows_by_asset[MISSING_ASSET_ID]
                if any("不存在" not in row["状态"] for row in absent_rows.values()):
                    raise AssertionError("不存在资产缺少预期中文状态。")
                if any(row["归档相对路径"] for row in absent_rows.values()):
                    raise AssertionError("不存在资产不应在清单中声明 ZIP 文件路径。")

                expected_exported_count = len(fixture_bytes) + 1
                if headers.get("X-Exported-Count") != str(expected_exported_count):
                    raise AssertionError(
                        "交接包导出数量与成功上传的原文件及模型数量不一致："
                        f"{headers.get('X-Exported-Count')!r}"
                    )
                if headers.get("X-Missing-Count") != "5":
                    raise AssertionError(
                        f"交接包缺失文件数量不符合预期：{headers.get('X-Missing-Count')!r}"
                    )
                missing_ids = [
                    quote(asset_id, safe="-._~")
                    for asset_id in (ASSET_IDS[1], ASSET_IDS[2], MISSING_ASSET_ID)
                ]
                if headers.get("X-Missing-Asset-Ids", "").split(",") != missing_ids:
                    raise AssertionError(
                        "交接包缺失资产编号与缺失原文件/模型不一致："
                        f"{headers.get('X-Missing-Asset-Ids')!r}"
                    )

            checks.append("严格核对根目录 UTF-8 BOM 清单、固定列及每项资产的两条记录")
            checks.append("解包核对两份同名原文件和 OBJ 模型的 SHA-256/原始字节")
            checks.append("清单对未上传和不存在资产返回中文状态，且未生成伪文件路径")

    return {
        "application": "FastAPI over uvicorn and HTTP",
        "temporary_directory": "$TMPDIR/asset-handoff-pack-*",
        "checks": checks,
        "handoff_pack": {"status": status, "content_type": headers.get("Content-Type")},
        "exported_files": exported_files,
        "result": "PASS",
    }


def main() -> None:
    result = verify()
    print("资产交接包端到端烟测 PASS：隔离数据库、真实上传、ZIP 清单与原始字节均已验证。")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
