#!/usr/bin/env python3
"""用两个真实 glTF 独立预览验证移走和补回一张贴图的影响。"""

from __future__ import annotations

import json
import os
import secrets
import sys
import tempfile
import zlib
from datetime import UTC, datetime
from pathlib import Path
from shutil import copyfile
from struct import pack
from urllib.parse import urlsplit

sys.dont_write_bytecode = True

from smoke_gltf_offline_package import chromium_executable, directory_hashes, running_app, sha256, write_json
from smoke_spatial_asset_ci_recovery import BUFFER_PATH, IMAGE_PATH, inspect_preview_state, require, triangle_document

ROOT = Path(__file__).resolve().parents[1]
MODEL_FILENAME = "scene.gltf"
ASSETS = {"target": "EQ-STK-101-003", "control": "EQ-STK-101-004"}
PHASES = ("complete", "missing", "restored")


def fixture(source: Path, width: float, color: bytes, asset_id: str) -> dict[str, bytes]:
    def png_chunk(kind: bytes, data: bytes) -> bytes:
        payload = kind + data
        return pack(">I", len(data)) + payload + pack(">I", zlib.crc32(payload))

    buffer = (
        pack("<9f", 0, 0, 0, width, 0, 0, 0, 1, 0)
        + pack("<6f", 0, 0, 1, 0, 0, 1)
        + pack("<3H", 0, 1, 2)
        + b"\0\0"
    )
    document = triangle_document(len(buffer))
    document["nodes"][0]["name"] = asset_id
    document["accessors"][0]["max"] = [width, 1, 0]
    image = (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + png_chunk(b"IDAT", zlib.compress(b"\0" + color))
        + png_chunk(b"IEND", b"")
    )
    contents = {
        MODEL_FILENAME: (json.dumps(document, indent=2) + "\n").encode(),
        BUFFER_PATH: buffer,
        IMAGE_PATH: image,
    }
    for relative, content in contents.items():
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return contents


def monitor(context, base_url: str, errors: dict[str, list[str]]) -> None:
    local = urlsplit(base_url)

    def guard(route) -> None:
        request = urlsplit(route.request.url)
        if (request.scheme, request.netloc) == (local.scheme, local.netloc):
            route.continue_()
        else:
            errors["external_requests"].append(route.request.url)
            route.abort()

    def console(message) -> None:
        if message.type == "error":
            errors["console_errors"].append(message.text)

    def response(received) -> None:
        if received.status >= 500:
            errors["server_errors"].append(
                f"{received.status} {received.request.method} {received.url}"
            )

    context.on("console", console)
    context.on("weberror", lambda event: errors["page_errors"].append(str(event.error)))
    context.on("response", response)
    context.on("requestfailed", lambda request: errors["request_failures"].append(
        f"{request.method} {request.url}: {request.failure}"
    ))
    context.route("**/*", guard)


def upload_model(page, asset_id: str, source: Path) -> dict:
    endpoint = f"/api/assets/{asset_id}/model"
    form = page.locator("#asset-model-form")
    form.locator('input[type="file"]').set_input_files(str(source / MODEL_FILENAME))
    page.evaluate(
        """endpoint => {
          const key = "__gltfPreviewRecoveryUpload";
          localStorage.removeItem(key);
          const fetch = window.fetch.bind(window);
          window.fetch = async (input, init) => {
            const response = await fetch(input, init);
            const method = (init?.method ?? input.method ?? "GET").toUpperCase();
            const url = new URL(input.url ?? input, window.location.href);
            if (method === "PUT" && url.origin === location.origin && url.pathname === endpoint) {
              const body = await response.clone().json().catch(() => null);
              localStorage.setItem(key, JSON.stringify({status: response.status, body}));
            }
            return response;
          };
        }""",
        endpoint,
    )
    with page.expect_navigation(wait_until="load"):
        with page.expect_response(
            lambda response: response.request.method == "PUT"
            and urlsplit(response.url).path == endpoint
        ) as sent:
            form.locator('button[type="submit"]').click()
        require(sent.value.status == 200, f"{asset_id} 上传失败，HTTP {sent.value.status}。")
    upload = page.evaluate(
        """() => {
          const key = "__gltfPreviewRecoveryUpload";
          const captured = localStorage.getItem(key);
          localStorage.removeItem(key);
          return captured && JSON.parse(captured);
        }"""
    )
    require(isinstance(upload, dict) and upload.get("status") == 200, f"{asset_id} 未捕获上传响应。")
    metadata = upload.get("body")
    require(isinstance(metadata, dict), f"{asset_id} 上传响应缺少模型元数据。")
    model_id = metadata.get("model_id")
    require(type(model_id) is int and model_id > 0, f"{asset_id} 上传响应缺少有效模型编号。")
    require(
        metadata.get("download_url") == f"/api/asset-models/{model_id}/download",
        f"{asset_id} 上传响应的原文件地址与模型编号不符。",
    )
    return metadata


def capture_previews(previews: dict, output: Path, phase: str) -> dict[str, str]:
    screenshots = {}
    for role, preview in previews.items():
        name = f"{phase}-{role}.png"
        preview.screenshot(path=output / name, full_page=True)
        screenshots[role] = name
    return screenshots


def inspect_files(context, source: Path, installed: Path, model: dict, missing: bool) -> dict:
    expected = model["fixture_sha256"]
    source_hashes = directory_hashes(source)
    installed_hashes = directory_hashes(installed)
    expected_installed = {BUFFER_PATH: expected[BUFFER_PATH]}
    if not missing:
        expected_installed[IMAGE_PATH] = expected[IMAGE_PATH]
    require(source_hashes == expected, f"{model['asset_id']} 源文件在预览过程中改变。")
    require(installed_hashes == expected_installed, f"{model['asset_id']} 已部署依赖与预期不符。")

    download = context.request.get(model["download_url"], max_redirects=0)
    try:
        require(download.status == 200, f"{model['asset_id']} 原文件下载失败，HTTP {download.status}。")
        original_hash = sha256(download.body())
        require(original_hash == expected[MODEL_FILENAME], f"{model['asset_id']} 上传的 glTF 原文件改变。")
    finally:
        download.dispose()
    return {
        "source_sha256": source_hashes,
        "installed_sha256": installed_hashes,
        "original_sha256": original_hash,
    }


def smoke(context, base_url: str, username: str, password: str, work: Path, output: Path, report: dict) -> None:
    from playwright.sync_api import expect

    context.set_default_timeout(15_000)
    report["stage"] = "login"
    page = context.new_page()
    page.goto("/auth/login?next=%2F")
    page.get_by_label("账号").fill(username)
    page.get_by_label("密码").fill(password)
    page.get_by_role("button", name="登录", exact=True).click()
    expect(page).to_have_url(base_url + "/")

    models = report["models"]
    previews = {}
    for role, model in models.items():
        asset_id = model["asset_id"]
        report["stage"] = f"upload_{role}"
        page.goto(f"/assets/{asset_id}")
        source = work / "fixtures" / role
        metadata = upload_model(page, asset_id, source)
        model_id = metadata["model_id"]
        require(
            all(previous.get("model_id") != model_id for previous in models.values()),
            "两条资产记录返回了相同的模型编号。",
        )
        model["model_id"] = model_id
        model["download_url"] = metadata["download_url"]
        model["preview_url"] = f"{base_url}/gltf-preview.html?model={model_id}"

        iframe = page.frame_locator("#gltf-model-preview")
        expect(iframe.locator("#gltf-preview-status")).to_have_attribute("data-state", "blocked")
        installed = work / "model-files" / str(model_id)
        for relative in (BUFFER_PATH, IMAGE_PATH):
            destination = installed / relative
            destination.parent.mkdir(parents=True)
            copyfile(source / relative, destination)

        report["stage"] = f"open_{role}_preview"
        with page.expect_popup() as opened:
            page.get_by_role("link", name="单独打开 glTF 预览", exact=True).click()
        preview = opened.value
        expect(preview).to_have_url(model["preview_url"])
        previews[role] = preview

    texture = work / "model-files" / str(models["target"]["model_id"]) / IMAGE_PATH
    parked_texture = work / "parked-albedo.png"
    try:
        for phase in PHASES:
            report["stage"] = phase
            results = report["phases"][phase] = {}
            if phase == "missing":
                texture.rename(parked_texture)
            elif phase == "restored":
                parked_texture.rename(texture)
            for role, preview in previews.items():
                model = models[role]
                blocked = role == "target" and phase == "missing"
                if phase != "complete":
                    preview.reload(wait_until="domcontentloaded")
                expect(preview).to_have_url(model["preview_url"])
                state = inspect_preview_state(preview, missing=blocked)
                if blocked:
                    require(
                        sha256(parked_texture.read_bytes()) == model["fixture_sha256"][IMAGE_PATH],
                        "移走的贴图与目标夹具不符。",
                    )
                results[role] = {"preview": state}
                results[role].update(inspect_files(
                    context, work / "fixtures" / role, work / "model-files" / str(model["model_id"]),
                    model, missing=blocked,
                ))
            screenshots = capture_previews(previews, output, phase)
            for role, name in screenshots.items():
                results[role]["screenshot"] = name
            print(
                f"{phase}：目标 {results['target']['preview']['state']}，"
                f"对照 {results['control']['preview']['state']}。",
                flush=True,
            )
    finally:
        if parked_texture.is_file():
            parked_texture.rename(texture)


def run(temp_parent: Path, output: Path) -> dict:
    errors: dict[str, list[str]] = {
        "console_errors": [],
        "page_errors": [],
        "server_errors": [],
        "request_failures": [],
        "external_requests": [],
    }
    report = {
        "status": "running",
        "stage": "setup",
        "started_at": datetime.now(UTC).isoformat(),
        "output_directory": str(output),
        "models": {role: {"asset_id": asset_id} for role, asset_id in ASSETS.items()},
        "phases": {},
        "browser_errors": errors,
    }
    log_path = output / "app.log"
    log_path.write_text("", encoding="utf-8")
    try:
        from playwright.sync_api import sync_playwright

        static_dir = Path(os.environ.get("SPATIAL_HUB_STATIC_DIR", ROOT / "frontend/dist")).expanduser().resolve()
        require(
            (static_dir / "index.html").is_file() and (static_dir / "gltf-preview.html").is_file(),
            f"缺少前端构建，请将 SPATIAL_HUB_STATIC_DIR 指向包含 gltf-preview.html 的目录：{static_dir}",
        )
        username = "gltf-preview-recovery-admin"
        password = secrets.token_urlsafe(24)
        with tempfile.TemporaryDirectory(prefix="gltf-preview-recovery-work-", dir=temp_parent) as directory:
            work = Path(directory)
            for role, width, color in (
                ("target", 1.0, bytes((53, 130, 200))),
                ("control", 1.5, bytes((224, 118, 43))),
            ):
                model = report["models"][role]
                content = fixture(work / "fixtures" / role, width, color, model["asset_id"])
                model["fixture_sha256"] = {path: sha256(data) for path, data in content.items()}
            hashes = [model["fixture_sha256"] for model in report["models"].values()]
            require(all(hashes[0][path] != hashes[1][path] for path in hashes[0]), "两份夹具必须使用不同的文件字节。")
            environment = {
                **os.environ,
                "TMPDIR": str(work),
                "PYTHONDONTWRITEBYTECODE": "1",
                "SPATIAL_HUB_DB_PATH": str(work / "smoke.sqlite3"),
                "SPATIAL_HUB_MODEL_FILES_ROOT": str(work / "model-files"),
                "SPATIAL_HUB_STATIC_DIR": str(static_dir),
                "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
                "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps({username: {"password": password, "role": "admin"}}),
                "SPATIAL_HUB_COOKIE_SECURE": "false",
            }
            report["stage"] = "start_application"
            with running_app(environment, log_path) as base_url, sync_playwright() as playwright:
                report["stage"] = "start_browser"
                executable = chromium_executable(playwright)
                report["chromium_executable"] = executable
                browser = playwright.chromium.launch(
                    executable_path=executable,
                    args=["--enable-unsafe-swiftshader"],
                    env={**os.environ, "TMPDIR": str(work)},
                )
                try:
                    context = browser.new_context(
                        base_url=base_url, viewport={"width": 1100, "height": 760},
                        service_workers="block",
                    )
                    monitor(context, base_url, errors)
                    try:
                        smoke(context, base_url, username, password, work, output, report)
                        report["stage"] = "browser_errors"
                        require(not any(errors.values()), f"浏览器或网络错误：{errors}")
                    finally:
                        context.close()
                finally:
                    browser.close()
        require(not any(errors.values()), f"浏览器或网络收尾错误：{errors}")
        report["status"] = "passed"
        report["stage"] = "finished"
    except Exception as error:
        report["status"] = "failed"
        report["error"] = str(error)
    finally:
        report["finished_at"] = datetime.now(UTC).isoformat()
        write_json(output / "browser-errors.json", errors)
        write_json(output / "report.json", report)
    return report


def main() -> int:
    try:
        configured_tmpdir = os.environ.get("TMPDIR")
        require(bool(configured_tmpdir), "请设置 TMPDIR 为仓库外的现有目录。")
        temp_parent = Path(configured_tmpdir).expanduser().resolve()
        require(temp_parent.is_dir() and not temp_parent.is_relative_to(ROOT), "TMPDIR 必须是仓库外的现有目录。")
        configured_output = os.environ.get("SMOKE_OUTPUT_DIR")
        if configured_output:
            output = Path(configured_output).expanduser().resolve()
            require(
                output.is_relative_to(temp_parent) and not output.is_relative_to(ROOT),
                "SMOKE_OUTPUT_DIR 必须位于仓库外的 TMPDIR 内。",
            )
            output.mkdir(parents=True, exist_ok=True)
            require(not any(output.iterdir()), f"证据目录必须为空：{output}")
        else:
            output = Path(tempfile.mkdtemp(prefix="gltf-preview-recovery-evidence-", dir=temp_parent))
        report = run(temp_parent, output)
    except Exception as error:
        print(str(error), file=sys.stderr)
        return 1
    print(f"{report['status']} · {output / 'report.json'}")
    if report["status"] == "failed":
        print(f"{report['stage']} · {report['error']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
