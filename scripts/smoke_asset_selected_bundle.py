#!/usr/bin/env python3
"""通过真实 HTTP 服务验证所选资产原文件与预览 ZIP 下载。"""

from __future__ import annotations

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
from pathlib import Path
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
MODEL_OBJ = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
MODEL_PLY = (
    b"ply\nformat ascii 1.0\nelement vertex 3\n"
    b"property float x\nproperty float y\nproperty float z\n"
    b"element face 1\nproperty list uchar int vertex_indices\n"
    b"end_header\n0 0 0\n1 0 0\n0 1 0\n3 0 1 2\n"
)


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
                    with build_opener().open(
                        f"{base_url}/api/health", timeout=1
                    ) as response:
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


def upload_file(client: HttpClient, asset_id: str, path: Path, route: str) -> dict:
    boundary = f"----selected-bundle-smoke-{secrets.token_hex(16)}"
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
        f"/api/assets/{quote(asset_id, safe='')}/{route}",
        body,
        f"multipart/form-data; boundary={boundary}",
    )
    if status != 200:
        raise AssertionError(
            f"上传 {asset_id} 的 {path.name} 失败，HTTP {status}："
            f"{response_body.decode('utf-8', 'replace')}"
        )
    return json.loads(response_body)


def verify() -> dict[str, object]:
    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temp_parent.mkdir(parents=True, exist_ok=True)
    checks: list[str] = []

    with tempfile.TemporaryDirectory(
        prefix="asset-selected-bundle-", dir=temp_parent
    ) as temp_dir:
        work_dir = Path(temp_dir)
        storage_dir = work_dir / "storage"
        materials_dir = work_dir / "materials"
        model_files_dir = work_dir / "model-files"
        storage_dir.mkdir()
        materials_dir.mkdir()
        model_files_dir.mkdir()

        original_files = {
            "selected-preview.txt": b"synthetic selected original with model preview\n",
            "selected-no-preview.txt": b"synthetic selected original without preview\n",
            "unselected.txt": b"synthetic unselected original must stay out of ZIP\n",
        }
        staged_originals = {}
        for filename, content in original_files.items():
            staged_path = materials_dir / filename
            staged_path.write_bytes(content)
            staged_originals[filename] = staged_path
        staged_models = {
            "preview.obj": materials_dir / "preview.obj",
            "no-preview.ply": materials_dir / "no-preview.ply",
            "unselected.obj": materials_dir / "unselected.obj",
        }
        staged_models["preview.obj"].write_bytes(MODEL_OBJ)
        staged_models["no-preview.ply"].write_bytes(MODEL_PLY)
        staged_models["unselected.obj"].write_bytes(MODEL_OBJ)

        username = "asset-selected-bundle-smoke-admin"
        password = secrets.token_urlsafe(32)
        users = {username: {"password": password, "role": "admin"}}
        env = {
            **os.environ,
            "TMPDIR": str(storage_dir),
            "SPATIAL_HUB_DB_PATH": str(work_dir / "smoke.sqlite3"),
            "SPATIAL_HUB_MODEL_FILES_ROOT": str(model_files_dir),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
        }

        with running_app(allocate_port(), env, work_dir / "app.log") as base_url:
            client = HttpClient(base_url)
            login(client, username, password)
            checks.append("真实 uvicorn 服务启动，并通过 HTTP 登录管理员会话")

            status, _, response_body = client.request("GET", "/api/assets")
            if status != 200:
                raise AssertionError(f"读取资产清单失败，HTTP {status}。")
            assets = json.loads(response_body)
            if len(assets) < 3:
                raise AssertionError("临时种子数据库中少于三项资产，无法验证 ZIP 范围。")
            selected_ids = [asset["asset_id"] for asset in assets[:2]]
            unselected_id = assets[2]["asset_id"]
            selected_with_preview, selected_without_preview = selected_ids
            checks.append("通过 HTTP 读取临时数据库资产，并选择两项及一项未选资产")

            original_uploads = [
                (selected_with_preview, staged_originals["selected-preview.txt"]),
                (selected_without_preview, staged_originals["selected-no-preview.txt"]),
                (unselected_id, staged_originals["unselected.txt"]),
            ]
            for asset_id, path in original_uploads:
                upload = upload_file(client, asset_id, path, "original-file")
                if upload.get("file_name") != path.name:
                    raise AssertionError(f"{asset_id} 原文件上传响应未保留文件名。")

            model_uploads = [
                (selected_with_preview, staged_models["preview.obj"], True),
                (selected_without_preview, staged_models["no-preview.ply"], False),
                (unselected_id, staged_models["unselected.obj"], True),
            ]
            for asset_id, path, has_preview in model_uploads:
                metadata = upload_file(client, asset_id, path, "model")
                if (metadata.get("preview_url") is not None) != has_preview:
                    raise AssertionError(
                        f"{asset_id} 模型预览状态与预期不符：{metadata.get('preview_url')}"
                    )
            checks.append("真实 multipart HTTP 上传合成原文件及 OBJ/PLY，建立预览与缺预览样例")

            status, headers, archive_bytes = client.json_request(
                "POST",
                "/api/assets/selected-bundle",
                {"asset_ids": selected_ids},
            )
            if status != 200:
                raise AssertionError(
                    f"所选资产 ZIP 下载失败，HTTP {status}："
                    f"{archive_bytes.decode('utf-8', 'replace')}"
                )
            if headers.get("Content-Type", "").split(";", 1)[0] != "application/zip":
                raise AssertionError("所选资产下载未返回 application/zip。")
            if headers.get("X-Exported-Count") != "2":
                raise AssertionError(
                    f"所选资产导出数量错误：{headers.get('X-Exported-Count')}"
                )
            missing_preview_ids = [
                unquote(value)
                for value in headers.get("X-Missing-Preview-Asset-Ids", "").split(",")
                if value
            ]
            if missing_preview_ids != [selected_without_preview]:
                raise AssertionError(
                    "缺少预览反馈错误："
                    f"{headers.get('X-Missing-Preview-Asset-Ids')}，"
                    f"预期 {selected_without_preview}。"
                )
            if headers.get("X-Missing-Asset-Ids", ""):
                raise AssertionError(
                    f"所选资产原文件意外缺失：{headers.get('X-Missing-Asset-Ids')}"
                )
            checks.append("HTTP POST 返回 ZIP，并用 URL 解码校验缺少预览的资产反馈")

            with ZipFile(io.BytesIO(archive_bytes)) as archive:
                members = archive.namelist()
                if archive.testzip() is not None:
                    raise AssertionError("下载 ZIP 的 CRC 校验失败。")
                if len(members) != len(set(members)):
                    raise AssertionError("ZIP 中出现重复成员。")
                if any(part in {".", ".."} for name in members for part in name.split("/")):
                    raise AssertionError(f"ZIP 成员包含不安全路径：{members}")

                expected_originals = {
                    selected_with_preview: staged_originals["selected-preview.txt"],
                    selected_without_preview: staged_originals["selected-no-preview.txt"],
                }
                for asset_id, source in expected_originals.items():
                    matching = [
                        name
                        for name in members
                        if asset_id in name and name.endswith(f"/原文件/{source.name}")
                    ]
                    if len(matching) != 1:
                        raise AssertionError(
                            f"ZIP 未为 {asset_id} 精确包含一份原文件：{matching}"
                        )
                    if archive.read(matching[0]) != source.read_bytes():
                        raise AssertionError(f"ZIP 中 {asset_id} 原文件字节不匹配。")
                preview_members = [
                    name
                    for name in members
                    if selected_with_preview in name and name.endswith("/预览图/预览.png")
                ]
                if len(preview_members) != 1:
                    raise AssertionError(
                        f"ZIP 未为有预览资产精确包含一张预览图：{preview_members}"
                    )
                if not archive.read(preview_members[0]).startswith(b"\x89PNG\r\n\x1a\n"):
                    raise AssertionError("ZIP 中的资产预览不是 PNG 文件。")
                if any(
                    selected_without_preview in name and name.endswith("/预览图/预览.png")
                    for name in members
                ):
                    raise AssertionError("无预览资产意外包含预览图。")
                if any(unselected_id in name for name in members):
                    raise AssertionError("ZIP 包含未选资产。")
                if len(members) != 3:
                    raise AssertionError(f"ZIP 成员数量错误：{members}")
            checks.append("解压校验两项原文件字节、有预览资产 PNG、缺预览资产及未选资产范围")

    return {
        "application": "FastAPI over uvicorn and HTTP",
        "temporary_directory": "$TMPDIR/asset-selected-bundle-*",
        "selected_asset_ids": selected_ids,
        "unselected_asset_id": unselected_id,
        "missing_preview_asset_ids": missing_preview_ids,
        "checks": checks,
    }


def main() -> None:
    print(json.dumps(verify(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
