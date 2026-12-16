#!/usr/bin/env python3
"""通过真实 HTTP 服务验证房间场景模型 ZIP 下载。"""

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
from pathlib import Path
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from http.cookiejar import CookieJar
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ROOM_CODE = "STK-101"
OTHER_ROOM_CODE = "A105"
NO_MODEL_ROOM_CODE = "A102"
MODEL_SAMPLES = {
    "STK-101": ROOT / "examples/asset_download/sample-triangle.obj",
    "A105": ROOT / "examples/asset_download/sample-triangle.stl",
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
    status, _, response_body = client.request("GET", "/auth/me")
    if status != 200 or json.loads(response_body).get("username") != username:
        raise AssertionError("HTTP 会话未成功建立管理员身份。")


def upload_model(client: HttpClient, asset_id: str, source: Path) -> None:
    boundary = f"----scene-asset-bundle-smoke-{secrets.token_hex(16)}"
    content = source.read_bytes()
    body = b"".join(
        [
            f"--{boundary}\r\n".encode("ascii"),
            (
                f'Content-Disposition: form-data; name="file"; '
                f'filename="{source.name}"\r\n'
            ).encode("utf-8"),
            b"Content-Type: application/octet-stream\r\n\r\n",
            content,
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
    if json.loads(response_body).get("filename") != source.name:
        raise AssertionError(f"{asset_id} 模型上传响应未保留文件名 {source.name}。")


def request_json(client: HttpClient, method: str, path: str) -> object:
    status, _, body = client.request(method, path)
    if status != 200:
        raise AssertionError(
            f"请求 {path} 失败，HTTP {status}：{body.decode('utf-8', 'replace')}"
        )
    return json.loads(body)


def get_room(client: HttpClient, room_code: str) -> dict:
    rooms = request_json(client, "GET", "/api/rooms")
    for room in rooms:
        if room["room_code"] == room_code:
            return room
    raise AssertionError(f"种子数据中未找到房间 {room_code}。")


def get_inventory(client: HttpClient, room_id: int) -> dict:
    return request_json(client, "GET", f"/api/rooms/{room_id}/inventory")


def error_detail(body: bytes) -> str:
    try:
        return str(json.loads(body).get("detail", ""))
    except (json.JSONDecodeError, AttributeError):
        return body.decode("utf-8", "replace")


def find_empty_room(client: HttpClient, excluded_room_ids: set[int]) -> dict:
    rooms = request_json(client, "GET", "/api/rooms")
    for room in rooms:
        if room["id"] in excluded_room_ids:
            continue
        inventory = get_inventory(client, room["id"])
        if inventory["counts"]["total"] == 0 and not inventory["assets"]:
            return room
    raise AssertionError("真实种子数据中未找到无资产房间。")


def verify() -> dict[str, object]:
    missing_samples = [path.name for path in MODEL_SAMPLES.values() if not path.is_file()]
    if missing_samples:
        raise RuntimeError(f"缺少模型烟测样例：{', '.join(missing_samples)}")

    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temp_parent.mkdir(parents=True, exist_ok=True)
    checks: list[str] = []

    with tempfile.TemporaryDirectory(
        prefix="scene-asset-bundle-", dir=temp_parent
    ) as temp_dir:
        work_dir = Path(temp_dir)
        storage_dir = work_dir / "storage"
        storage_dir.mkdir()
        staged_samples = {}
        for room_code, source in MODEL_SAMPLES.items():
            staged = work_dir / f"{room_code}-{source.name}"
            staged.write_bytes(source.read_bytes())
            staged_samples[room_code] = staged

        username = "scene-asset-bundle-smoke-admin"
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
            checks.append("真实 uvicorn 服务启动并通过 HTTP 管理员登录")

            main_room = get_room(client, ROOM_CODE)
            other_room = get_room(client, OTHER_ROOM_CODE)
            no_model_room = get_room(client, NO_MODEL_ROOM_CODE)
            main_inventory = get_inventory(client, main_room["id"])
            other_inventory = get_inventory(client, other_room["id"])
            no_model_inventory = get_inventory(client, no_model_room["id"])
            main_asset_id = "EQ-STK-101-001"
            second_main_asset_id = "EQ-STK-101-002"
            other_asset_id = "EQ-A105-001"
            main_asset_ids = {asset["asset_id"] for asset in main_inventory["assets"]}
            if not {main_asset_id, second_main_asset_id}.issubset(main_asset_ids):
                raise AssertionError(
                    f"{main_asset_id} 和 {second_main_asset_id} 未同时关联到 {ROOM_CODE}。"
                )
            if other_asset_id not in {asset["asset_id"] for asset in other_inventory["assets"]}:
                raise AssertionError(f"{other_asset_id} 未关联到 {OTHER_ROOM_CODE}。")
            if not no_model_inventory["assets"]:
                raise AssertionError(f"{NO_MODEL_ROOM_CODE} 没有可用于无模型验证的资产。")
            checks.append("通过 HTTP 清单确认跨房间及无模型种子资产")

            upload_model(client, main_asset_id, staged_samples[ROOM_CODE])
            upload_model(client, second_main_asset_id, staged_samples[OTHER_ROOM_CODE])
            upload_model(client, other_asset_id, staged_samples[OTHER_ROOM_CODE])
            checks.append("通过真实 multipart HTTP 为同房间两项资产上传不同模型，并上传另一房间模型")

            download_status, download_headers, archive_bytes = client.json_request(
                "POST",
                f"/api/rooms/{main_room['id']}/model-files/batch-download",
                {"asset_ids": [main_asset_id, second_main_asset_id]},
            )
            if download_status != 200:
                raise AssertionError(
                    f"房间模型 ZIP 下载失败，HTTP {download_status}："
                    f"{archive_bytes.decode('utf-8', 'replace')}"
                )
            expected_archive_name = f"room-{main_room['id']}-model-files.zip"
            disposition = download_headers.get("Content-Disposition", "")
            expected_disposition = f"filename*=UTF-8''{expected_archive_name}"
            if expected_disposition not in disposition:
                raise AssertionError(
                    f"ZIP 下载文件名错误：{disposition}，预期 {expected_archive_name}。"
                )
            if download_headers.get("Content-Type", "").split(";", 1)[0] != "application/zip":
                raise AssertionError("房间模型批量下载未返回 application/zip。")

            with ZipFile(io.BytesIO(archive_bytes)) as archive:
                names = archive.namelist()
                if names.count("导出说明.json") != 1:
                    raise AssertionError(f"ZIP 缺少唯一导出说明：{names}")
                manifest = json.loads(archive.read("导出说明.json"))
                if manifest.get("room_id") != main_room["id"]:
                    raise AssertionError("ZIP 清单中的房间编号不匹配。")
                assets = manifest.get("assets", [])
                expected_asset_ids = {main_asset_id, second_main_asset_id}
                if len(assets) != 2 or {asset.get("asset_id") for asset in assets} != expected_asset_ids:
                    raise AssertionError(f"ZIP 清单包含非所选房间资产：{assets}")
                exported_entries = {}
                for asset in assets:
                    model_entry = asset.get("archive_filename")
                    if asset.get("status") != "已导出" or model_entry not in names:
                        raise AssertionError(f"ZIP 清单未标记所选模型已导出：{asset}")
                    exported_entries[asset["asset_id"]] = model_entry
                if len(names) != 3 or other_asset_id in "\n".join(names):
                    raise AssertionError(f"ZIP 含有预期之外的文件或另一房间模型：{names}")
                expected_samples = {
                    main_asset_id: staged_samples[ROOM_CODE],
                    second_main_asset_id: staged_samples[OTHER_ROOM_CODE],
                }
                for asset_id, source in expected_samples.items():
                    model_entry = exported_entries[asset_id]
                    if not model_entry.endswith(source.name):
                        raise AssertionError(f"ZIP 模型成员未保留原文件名：{model_entry}")
                    if archive.read(model_entry) != source.read_bytes():
                        raise AssertionError(
                            f"ZIP 中 {asset_id} 的模型字节与上传的原始内容不一致。"
                        )
            checks.append("ZIP 文件名、房间清单、两项成员范围及原始模型字节均正确")

            cross_room_status, _, cross_room_body = client.json_request(
                "POST",
                f"/api/rooms/{main_room['id']}/model-files/batch-download",
                {"asset_ids": [main_asset_id, other_asset_id]},
            )
            cross_room_detail = error_detail(cross_room_body)
            if cross_room_status != 400 or "未关联到该房间" not in cross_room_detail:
                raise AssertionError(
                    f"跨房间资产请求未被拒绝：HTTP {cross_room_status} {cross_room_detail}"
                )
            checks.append("跨房间资产混合请求被 HTTP 400 拒绝")

            no_model_asset_id = no_model_inventory["assets"][0]["asset_id"]
            no_model_status, _, no_model_body = client.json_request(
                "POST",
                f"/api/rooms/{no_model_room['id']}/model-files/batch-download",
                {"asset_ids": [no_model_asset_id]},
            )
            no_model_detail = error_detail(no_model_body)
            if no_model_status != 404 or "没有可下载的模型原文件" not in no_model_detail:
                raise AssertionError(
                    f"无模型资产未返回明确提示：HTTP {no_model_status} {no_model_detail}"
                )
            checks.append("有资产但无模型的房间返回明确模型文件提示")

            empty_room = find_empty_room(
                client, {main_room["id"], other_room["id"], no_model_room["id"]}
            )
            empty_status, _, empty_body = client.json_request(
                "POST",
                f"/api/rooms/{empty_room['id']}/model-files/batch-download",
                {"asset_ids": []},
            )
            empty_detail = error_detail(empty_body)
            if empty_status != 400 or "请至少选择一项资产" not in empty_detail:
                raise AssertionError(
                    f"空房间请求未返回明确提示：HTTP {empty_status} {empty_detail}"
                )
            checks.append("无资产房间请求返回明确的非空选择提示")

    return {
        "status": "passed",
        "checks": checks,
        "download_filename": expected_archive_name,
        "downloaded_asset_ids": [main_asset_id, second_main_asset_id],
        "other_room_asset_id_excluded": other_asset_id,
        "empty_room_code": empty_room["room_code"],
        "no_model_room_code": NO_MODEL_ROOM_CODE,
    }


def main() -> None:
    print(json.dumps(verify(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
