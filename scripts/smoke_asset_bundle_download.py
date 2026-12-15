#!/usr/bin/env python3
"""通过真实 HTTP 服务验证资产原文件 ZIP 导出及清单字段。"""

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
from datetime import UTC, datetime
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ROOM_CODE = "STK-101"
ASSET_IDS = [f"EQ-STK-101-{suffix:03d}" for suffix in range(1, 6)]
MISSING_ASSET_ID = "EQ-SYNTHETIC-MISSING-001"
SAMPLE_FILES = {
    "obj": ROOT / "examples/asset_download/sample-triangle.obj",
    "stl": ROOT / "examples/asset_download/sample-triangle.stl",
    "gltf": ROOT / "examples/asset_download/sample-triangle.gltf",
}
MANIFEST_COLUMNS = [
    "资产编号",
    "资产名称",
    "标签",
    "来源/房间",
    "详情链接",
    "归档文件名",
    "导出状态",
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
        return listener.getsockname()[1]


def login(client: HttpClient, username: str, password: str) -> None:
    body = urlencode(
        {"username": username, "password": password, "next": "/api/health"}
    ).encode("utf-8")
    status, _, _ = client.request(
        "POST", "/auth/login", body, "application/x-www-form-urlencoded"
    )
    if status != 200:
        raise AssertionError(f"管理员登录失败，HTTP {status}。")
    status, _, body = client.request("GET", "/auth/me")
    if status != 200 or json.loads(body).get("username") != username:
        raise AssertionError("HTTP 会话未成功建立管理员身份。")


def upload_file(client: HttpClient, asset_id: str, path: Path) -> None:
    boundary = f"----asset-bundle-smoke-{secrets.token_hex(16)}"
    content = path.read_bytes()
    body = b"".join(
        [
            f"--{boundary}\r\n".encode("ascii"),
            (
                f'Content-Disposition: form-data; name="file"; '
                f'filename="{path.name}"\r\n'
            ).encode("utf-8"),
            b"Content-Type: application/octet-stream\r\n\r\n",
            content,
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
            f"上传 {asset_id} 失败，HTTP {status}：{response_body.decode('utf-8', 'replace')}"
        )


def verify(output_path: Path | None = None) -> dict[str, object]:
    missing_samples = [path.name for path in SAMPLE_FILES.values() if not path.is_file()]
    if missing_samples:
        raise RuntimeError(f"缺少脱敏示例文件：{', '.join(missing_samples)}")

    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temp_parent.mkdir(parents=True, exist_ok=True)
    checks: list[str] = []
    exported_files: list[dict[str, object]] = []
    batch_response_summary: dict[str, object] = {}

    with tempfile.TemporaryDirectory(
        prefix="asset-bundle-download-", dir=temp_parent
    ) as temp_dir:
        work_dir = Path(temp_dir)
        material_dir = work_dir / "materials"
        storage_dir = work_dir / "storage"
        material_dir.mkdir()
        storage_dir.mkdir()
        staged_files = {
            file_type: material_dir / source.name
            for file_type, source in SAMPLE_FILES.items()
        }
        for file_type, source in SAMPLE_FILES.items():
            staged_files[file_type].write_bytes(source.read_bytes())

        username = "asset-bundle-smoke-admin"
        password = secrets.token_urlsafe(32)
        users = {username: {"password": password, "role": "admin"}}
        env = {
            **os.environ,
            "TMPDIR": str(storage_dir),
            "SPATIAL_HUB_DB_PATH": str(work_dir / "smoke.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
        }

        with running_app(allocate_port(), env, work_dir / "app.log") as base_url:
            client = HttpClient(base_url)
            login(client, username, password)
            checks.append("真实 uvicorn 服务启动，并通过 HTTP 登录管理员会话")

            status, _, body = client.request("GET", "/api/assets")
            if status != 200:
                raise AssertionError(f"读取资产清单失败，HTTP {status}。")
            assets = {asset["asset_id"]: asset for asset in json.loads(body)}
            if any(asset_id not in assets for asset_id in ASSET_IDS):
                raise AssertionError("临时数据库未提供 STK-101 的五项脱敏资产。")
            checks.append("通过真实 HTTP API 读取 STK-101 五项种子资产")

            tags_by_asset = {
                ASSET_IDS[0]: ["烟测标签", "原文件归档"],
                ASSET_IDS[1]: ["同名文件验证"],
            }
            for asset_id, tags in tags_by_asset.items():
                status, _, response_body = client.json_request(
                    "PATCH",
                    f"/api/assets/{quote(asset_id, safe='')}/tags",
                    {"tags": tags},
                )
                if status != 200:
                    raise AssertionError(
                        f"设置 {asset_id} 标签失败，HTTP {status}："
                        f"{response_body.decode('utf-8', 'replace')}"
                    )
                assets[asset_id]["tags"] = tags
            checks.append("通过标签管理 API 设置可核对的清单标签")

            uploads = [
                (ASSET_IDS[0], "obj"),
                (ASSET_IDS[1], "obj"),
                (ASSET_IDS[2], "stl"),
                (ASSET_IDS[3], "gltf"),
            ]
            for asset_id, file_type in uploads:
                upload_file(client, asset_id, staged_files[file_type])
            checks.append("通过 HTTP 上传 OBJ、同名 OBJ、STL 和 glTF 原文件")

            status, headers, single_bytes = client.request(
                "GET",
                f"/api/assets/{quote(ASSET_IDS[0], safe='')}/original-file",
            )
            expected_single = staged_files["obj"].read_bytes()
            if status != 200 or single_bytes != expected_single:
                raise AssertionError("单项原文件下载未保留上传的原始字节。")
            if "filename*=UTF-8''sample-triangle.obj" not in headers.get(
                "Content-Disposition", ""
            ):
                raise AssertionError("单项原文件下载响应未返回原文件名。")
            checks.append("单项 HTTP 下载返回正确原文件名和原始字节")

            empty_status, _, empty_body = client.json_request(
                "POST",
                "/api/assets/original-files/batch-download",
                {"asset_ids": []},
            )
            empty_detail = json.loads(empty_body).get("detail", "")
            if empty_status != 400 or "请至少选择一项资产" not in empty_detail:
                raise AssertionError(
                    f"空选择未返回预期中文 HTTP 400 反馈：{empty_status} {empty_body!r}"
                )
            checks.append("空选择请求返回 HTTP 400 和中文提示")

            requested_ids = [*ASSET_IDS, MISSING_ASSET_ID]
            batch_status, batch_headers, archive_bytes = client.json_request(
                "POST",
                "/api/assets/original-files/batch-download",
                {"asset_ids": requested_ids},
            )
            if batch_status != 200:
                raise AssertionError(
                    f"批量下载失败，HTTP {batch_status}："
                    f"{archive_bytes.decode('utf-8', 'replace')}"
                )
            if batch_headers.get("X-Exported-Count") != "4":
                raise AssertionError(
                    f"批量下载导出数量错误：{batch_headers.get('X-Exported-Count')}"
                )
            if batch_headers.get("X-Missing-Asset-Ids") != (
                f"{ASSET_IDS[4]},{MISSING_ASSET_ID}"
            ):
                raise AssertionError(
                    "批量下载响应未列出未上传和不存在的资产编号："
                    f"{batch_headers.get('X-Missing-Asset-Ids')}"
                )
            batch_response_summary = {
                "status": batch_status,
                "exported_count": batch_headers.get("X-Exported-Count"),
                "missing_asset_ids": batch_headers.get("X-Missing-Asset-Ids"),
            }
            checks.append("批量 HTTP 下载导出四个原文件并报告未上传及不存在的资产")

            with ZipFile(io.BytesIO(archive_bytes)) as archive:
                archive_names = archive.namelist()
                if archive_names.count("导出说明.csv") != 1:
                    raise AssertionError(f"ZIP 缺少唯一导出说明 CSV：{archive_names}")
                rows = list(
                    csv.DictReader(
                        io.StringIO(
                            archive.read("导出说明.csv").decode("utf-8-sig")
                        )
                    )
                )
                if not rows or list(rows[0]) != MANIFEST_COLUMNS:
                    actual_columns = list(rows[0]) if rows else []
                    raise AssertionError(
                        f"导出说明 CSV 列不符合预期：{actual_columns}"
                    )
                report = {row["资产编号"]: row for row in rows}
                if list(report) != requested_ids:
                    raise AssertionError(
                        f"清单资产顺序或成员与请求不符：{list(report)}"
                    )

                for asset_id, file_type in uploads:
                    row = report[asset_id]
                    asset = assets[asset_id]
                    expected_tags = "、".join(asset["tags"])
                    expected_room = (
                        f"{asset['assigned_room_code']} · {asset['assigned_room_name']}"
                    )
                    expected_detail = f"/assets/{quote(asset_id, safe='')}"
                    archive_name = row["归档文件名"]
                    if row["资产名称"] != asset["name"]:
                        raise AssertionError(f"{asset_id} 清单资产名称不匹配。")
                    if row["标签"] != expected_tags:
                        raise AssertionError(f"{asset_id} 清单标签不匹配。")
                    if row["来源/房间"] != expected_room:
                        raise AssertionError(f"{asset_id} 清单来源/房间不匹配。")
                    if row["详情链接"] != expected_detail:
                        raise AssertionError(f"{asset_id} 清单详情链接不匹配。")
                    if row["导出状态"] != "已导出":
                        raise AssertionError(f"{asset_id} 清单导出状态不匹配。")
                    if not archive_name or archive_name not in archive_names:
                        raise AssertionError(f"{asset_id} 清单归档文件名未指向 ZIP 成员。")
                    expected_bytes = staged_files[file_type].read_bytes()
                    if archive.read(archive_name) != expected_bytes:
                        raise AssertionError(f"{asset_id} ZIP 内容与原始字节不匹配。")
                    if archive_name.endswith(".png"):
                        raise AssertionError(f"{asset_id} 导出了 PNG 缩略图而非原文件。")
                    exported_files.append(
                        {
                            "asset_id": asset_id,
                            "archive_name": archive_name,
                            "format": file_type,
                            "bytes": len(expected_bytes),
                        }
                    )

                if report[ASSET_IDS[4]]["导出状态"] != "尚未上传原文件":
                    raise AssertionError("未上传资产的清单状态不符合中文契约。")
                if report[MISSING_ASSET_ID]["导出状态"] != "资产不存在":
                    raise AssertionError("不存在资产的清单状态不符合中文契约。")
                if any(
                    report[asset_id]["归档文件名"]
                    for asset_id in (ASSET_IDS[4], MISSING_ASSET_ID)
                ):
                    raise AssertionError("缺失资产不应有归档文件名。")
                duplicate_obj_names = [
                    report[asset_id]["归档文件名"]
                    for asset_id in ASSET_IDS[:2]
                ]
                if len(set(duplicate_obj_names)) != 2:
                    raise AssertionError("两个同名 OBJ 在 ZIP 中发生文件名冲突。")

            checks.append("ZIP 清单包含资产名称、标签、房间、详情链接、归档名及中文状态")
            checks.append("解压核对四个 ZIP 文件的原始字节，并确认同名 OBJ 均保留")

    result: dict[str, object] = {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI over uvicorn and HTTP",
        "temporary_directory": "$TMPDIR/asset-bundle-download-*",
        "room_code": ROOM_CODE,
        "checks": checks,
        "batch_download_api": batch_response_summary,
        "exported_files": exported_files,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        result["output"] = str(output_path)
    return result


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        help="可选的 JSON 验证报告路径，默认只打印到标准输出。",
    )
    args = parser.parse_args()
    result = verify(args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
