#!/usr/bin/env python3
"""真实页面联动对比、同尺度投影及离线下载验收；仅输出脱敏证据。"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import xml.etree.ElementTree as ElementTree
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
MODELS = [
    ("EQ-STK-101-001", "研发工作站", "comparison-workstation.obj", 132),
    ("EQ-STK-101-002", "热成像巡检仪", "comparison-inspection-camera.obj", 104),
]
PNG_SIGNATURE = bytes([137, 80, 78, 71, 13, 10, 26, 10])


class Verification:
    def __init__(self, output: Path, static_dir: Path | None = None):
        self.output = output
        self.static_dir = (static_dir or Path(os.environ.get("SMOKE_STATIC_DIR", ROOT / "frontend/dist"))).resolve()
        (output / "screenshots").mkdir(parents=True, exist_ok=True)
        self.report = {
            "status": "running",
            "started_at": datetime.now(UTC).isoformat(),
            "application": "FastAPI with production-built Vue frontend; isolated synthetic data",
            "checks": [],
            "actions": [],
            "view_states": {},
            "screenshots": [],
            "browser_errors": {"console": 0, "page": 0, "http_5xx": 0},
            "privacy": "No credentials, cookies, hosts, absolute paths, raw logs or traces retained",
        }

    def save(self):
        (self.output / "report.json").write_text(
            json.dumps(self.report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def phase(self, name):
        self.report["phase"] = name
        self.save()

    def check(self, name, details=None):
        self.report["checks"].append({"name": name, "status": "passed", "details": details})
        self.save()
        print(f"PASS {name}", flush=True)

    def screenshot(self, locator, name):
        relative = f"screenshots/{name}.png"
        locator.screenshot(path=str(self.output / relative))
        self.report["screenshots"].append(relative)
        self.save()

    def monitor(self, page):
        def count(kind):
            self.report["browser_errors"][kind] += 1

        page.on("console", lambda message: count("console") if message.type == "error" else None)
        page.on("pageerror", lambda error: count("page"))
        page.on("response", lambda response: count("http_5xx") if response.status >= 500 else None)

    def state(self, dialog, name):
        panels = dialog.locator('svg[role="img"]').evaluate_all(
            "panels => panels.map(panel => Array.from(panel.querySelectorAll('polygon'), polygon => polygon.getAttribute('points')))"
        )
        summaries = []
        for panel in panels:
            points = [tuple(map(float, point.split(","))) for triangle in panel for point in triangle.split()]
            summaries.append({
                "triangles": len(panel),
                "sha256": hashlib.sha256("|".join(panel).encode()).hexdigest(),
                "bounds": [min(point[0] for point in points), min(point[1] for point in points),
                           max(point[0] for point in points), max(point[1] for point in points)],
            })
        self.report["view_states"][name] = summaries
        self.save()
        return summaries

    def act(self, page, dialog, control, name):
        self.phase(name)
        page.get_by_test_id(control).click()
        self.report["actions"].append({"control": control, "result_state": name})
        return self.state(dialog, name)

    @contextmanager
    def app(self, work, env):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        base_url = f"http://127.0.0.1:{port}"
        with (work / "app.log").open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError("app_start_failed")
                    try:
                        with urlopen(f"{base_url}/api/health", timeout=1) as response:
                            if response.status == 200:
                                break
                    except (URLError, TimeoutError):
                        time.sleep(0.2)
                else:
                    raise TimeoutError("app_start_timeout")
                self.check("real_fastapi_health", {"status": 200})
                yield base_url
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                debug_log = os.environ.get("SMOKE_DEBUG_APP_LOG")
                if debug_log:
                    shutil.copyfile(work / "app.log", debug_log)

    def upload(self, page, base_url, model, fixtures):
        from playwright.sync_api import expect

        asset_id, _, filename, triangle_count = model
        source = fixtures / filename
        page.goto(f"{base_url}/assets/{asset_id}")
        form = page.locator("#asset-model-form")
        form.locator('input[type="file"]').set_input_files(str(source))
        page.evaluate("""expectedPath => {
          const key = "__linkedModelSmokeUpload";
          localStorage.removeItem(key);
          const originalFetch = window.fetch.bind(window);
          window.fetch = async (...args) => {
            const response = await originalFetch(...args);
            const request = args[0];
            const requestUrl = typeof request === "string" ? request : request.url;
            const method = (args[1]?.method ?? request.method ?? "GET").toUpperCase();
            if (method === "PUT" && new URL(requestUrl, window.location.href).pathname === expectedPath) {
              localStorage.setItem(key, JSON.stringify({status: response.status, body: await response.clone().json()}));
            }
            return response;
          };
        }""", f"/api/assets/{asset_id}/model")
        with page.expect_navigation(wait_until="load"):
            form.locator('button[type="submit"]').click()
        uploaded = page.evaluate("""() => {
          const key = "__linkedModelSmokeUpload";
          const value = localStorage.getItem(key);
          localStorage.removeItem(key);
          return value ? JSON.parse(value) : null;
        }""")
        assert uploaded is not None and uploaded["status"] == 200
        assert uploaded["body"]["triangle_count"] == triangle_count
        preview = page.locator("#asset-model-preview")
        expect(preview).to_contain_text(filename)
        image = preview.locator("img")
        image.evaluate("image => image.decode()")
        assert image.evaluate("image => image.naturalWidth > 0 && image.naturalHeight > 0")
        thumbnail = page.request.get(urljoin(base_url, uploaded["body"]["thumbnail_url"]))
        assert thumbnail.status == 200 and thumbnail.body().startswith(PNG_SIGNATURE)
        self.check("upload_and_single_model_preview", {"asset_id": asset_id, "triangles": triangle_count})
        if asset_id == MODELS[0][0]:
            self.screenshot(preview, "01-single-model-preview")
        self.phase("download_model_original")
        with page.expect_download() as downloaded:
            preview.get_by_role("link", name="下载原文件", exact=True).click()
        destination = fixtures / f"download-{asset_id}.obj"
        downloaded.value.save_as(str(destination))
        assert downloaded.value.failure() is None
        assert destination.read_bytes() == source.read_bytes()
        self.check("model_original_download_matches_uploaded_bytes", {"asset_id": asset_id})
        return source, thumbnail.body()

    def verify_scale(self, initial, fixtures):
        geometries = []
        for _, _, filename, _ in MODELS:
            vertices = [list(map(float, line.split()[1:4])) for line in
                        (fixtures / filename).read_text().splitlines()
                        if line.startswith("v ")]
            minimum = [min(vertex[axis] for vertex in vertices) for axis in range(3)]
            maximum = [max(vertex[axis] for vertex in vertices) for axis in range(3)]
            geometries.append((vertices, minimum, maximum))
        dimensions = [[maximum[axis] - minimum[axis] for axis in range(3)] for _, minimum, maximum in geometries]
        ratios = [dimensions[0][axis] / dimensions[1][axis] for axis in range(3)]
        assert all(math.isclose(actual, expected) for actual, expected in zip(ratios, [5, 4.5, 2]))
        extent = max(1, *(max(size) for size in dimensions))
        scale = 112 / extent
        yaw, pitch = math.radians(28), math.radians(-18)
        for index, (vertices, minimum, maximum) in enumerate(geometries):
            projected = []
            for vertex in vertices:
                centered = [vertex[axis] - (minimum[axis] + maximum[axis]) / 2 for axis in range(3)]
                yaw_x = centered[0] * math.cos(yaw) - centered[2] * math.sin(yaw)
                yaw_z = centered[0] * math.sin(yaw) + centered[2] * math.cos(yaw)
                pitch_y = centered[1] * math.cos(pitch) - yaw_z * math.sin(pitch)
                pitch_z = centered[1] * math.sin(pitch) + yaw_z * math.cos(pitch)
                projected.append([160 + (yaw_x - pitch_z * 0.48) * scale,
                                  130 - (pitch_y + yaw_x * 0.18 + pitch_z * 0.18) * scale])
            expected = [min(point[0] for point in projected), min(point[1] for point in projected),
                        max(point[0] for point in projected), max(point[1] for point in projected)]
            actual = initial[index]["bounds"]
            assert all(abs(observed - reference) <= 0.01 for observed, reference in zip(actual, expected))
            assert 0 < actual[0] < actual[2] < 320 and 0 < actual[1] < actual[3] < 260
        self.check("shared_fit_preserves_original_dimensions", {
            "dimensions": dimensions, "axis_ratios": ratios, "shared_extent": extent,
            "pixels_per_world_unit": scale, "projection_tolerance_px": 0.01,
            "both_models_inside_viewbox": True,
        })

    def offline_sheet(self, page, browser, work, thumbnails):
        from playwright.sync_api import expect

        self.phase("offline_contact_sheet")
        for asset_id, _, _, _ in MODELS:
            page.get_by_test_id(f"asset-contact-sheet-select-{asset_id}").check()
        sheet = page.get_by_test_id("asset-contact-sheet")
        expect(sheet.locator(".contact-sheet-card")).to_have_count(2)
        self.screenshot(sheet, "07-contact-sheet-ui")
        with page.expect_download() as downloaded:
            page.get_by_test_id("download-asset-contact-sheet").click()
        assert downloaded.value.suggested_filename == "设备联系表.svg"
        svg_path = work / "contact-sheet.svg"
        downloaded.value.save_as(str(svg_path))
        assert downloaded.value.failure() is None
        root = ElementTree.fromstring(svg_path.read_bytes())
        namespace = {"svg": "http://www.w3.org/2000/svg"}
        assert root.tag == "{http://www.w3.org/2000/svg}svg"
        assert not root.findall(".//svg:script", namespace) and not root.findall(".//svg:foreignObject", namespace)
        groups = root.findall("svg:a/svg:g", namespace) + root.findall("svg:g", namespace)
        assert len(groups) == 2
        for index, (asset_id, name, _, _) in enumerate(MODELS):
            assert groups[index].find("svg:title", namespace).text == f"{name} · {asset_id}"
            texts = ["".join(element.itertext()) for element in groups[index].findall("svg:text", namespace)]
            assert texts == [name, asset_id]
            image = groups[index].find("svg:image", namespace).attrib["href"]
            assert image.startswith("data:image/png;base64,")
            embedded_thumbnail = base64.b64decode(image.split(",", 1)[1])
            if embedded_thumbnail != thumbnails[index]:
                self.report["sanitized_failure_details"] = {
                    "check": "contact_sheet_thumbnail_bytes_match_uploaded_thumbnail",
                    "asset_id": asset_id,
                    "expected_sha256": hashlib.sha256(thumbnails[index]).hexdigest(),
                    "actual_sha256": hashlib.sha256(embedded_thumbnail).hexdigest(),
                    "expected_bytes": len(thumbnails[index]),
                    "actual_bytes": len(embedded_thumbnail),
                }
                self.save()
            assert embedded_thumbnail == thumbnails[index]
        offline = browser.new_context(offline=True, service_workers="block", viewport={"width": 1000, "height": 700})
        external_requests = []
        offline.on("request", lambda request: external_requests.append(True)
                   if urlsplit(request.url).scheme not in ("file", "data") else None)
        offline_page = offline.new_page()
        self.monitor(offline_page)
        offline_page.goto(svg_path.as_uri())
        for asset_id, name, _, _ in MODELS:
            expect(offline_page.locator("text").filter(has_text=name)).to_be_visible()
            expect(offline_page.locator("text").filter(has_text=asset_id)).to_be_visible()
        assert offline_page.evaluate("""async () => {
          await document.fonts.ready;
          for (const element of document.querySelectorAll('image')) {
            const image = new Image();
            image.src = element.getAttribute('href');
            await image.decode();
            if (!image.naturalWidth || !image.naturalHeight) return false;
          }
          return true;
        }""")
        self.screenshot(offline_page.locator("svg"), "08-contact-sheet-offline")
        assert not external_requests
        offline.close()
        self.check("contact_sheet_download_opens_offline", {"embedded_pngs": 2, "external_requests": 0})

    def verify(self):
        from playwright.sync_api import expect, sync_playwright

        self.phase("bootstrap")
        assert (self.static_dir / "index.html").is_file()
        username, password, session_secret = "linked-model-smoke-admin", secrets.token_urlsafe(32), secrets.token_hex(32)
        with tempfile.TemporaryDirectory(prefix="linked-model-private-") as temporary:
            work = Path(temporary)
            fixtures = work / "models"
            fixtures.mkdir()
            for _, _, filename, _ in MODELS:
                shutil.copyfile(ROOT / "frontend/public/sample-data/models" / filename, fixtures / filename)
            env = {**os.environ, "SPATIAL_HUB_DB_PATH": str(work / "demo.sqlite3"),
                   "SPATIAL_HUB_SESSION_SECRET": session_secret,
                   "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps({username: {"password": password, "role": "admin"}}),
                   "SPATIAL_HUB_COOKIE_SECURE": "false", "SPATIAL_HUB_STATIC_DIR": str(self.static_dir),
                   "PYTHONDONTWRITEBYTECODE": "1"}
            with self.app(work, env) as base_url, sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=(
                    os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or os.environ.get("SMOKE_CHROMIUM")
                ))
                try:
                    context = browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 1000})
                    context.on("page", self.monitor)
                    page = context.new_page()
                    page.set_default_timeout(15_000)
                    page.goto(f"{base_url}/auth/login?next=/")
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")
                    self.phase("real_form_uploads")
                    uploads = [self.upload(page, base_url, model, fixtures) for model in MODELS]
                    page.goto(base_url + "/")
                    page.get_by_test_id("room-assets-tab").click()
                    inventory = page.locator(".room-assets-page")
                    inventory.get_by_label("选择房间").select_option(label="STK-101 · 房间盘点演示间")
                    start = page.get_by_role("button", name="开始联动对比", exact=True)
                    expect(start).to_be_disabled()
                    for index, (asset_id, _, _, _) in enumerate(MODELS):
                        page.get_by_test_id(f"model-comparison-select-{asset_id}").check()
                        if index == 0:
                            expect(start).to_be_disabled()
                    expect(start).to_be_enabled()
                    expect(page.get_by_test_id("download-asset-contact-sheet")).to_be_disabled()
                    handoff_export = page.get_by_test_id("export-selected-handoff-pack")
                    expect(handoff_export).to_be_enabled()
                    handoff_export.click()
                    expect(page.get_by_role("alert")).to_contain_text(
                        "请先勾选至少一台设备，再导出交接资产包"
                    )
                    self.screenshot(page.locator(".comparison-selection"), "02-existing-entry-two-selected")
                    self.check("existing_entry_requires_exactly_two_independent_selections")
                    start.click()
                    dialog = page.get_by_role("dialog", name="联动模型对比")
                    expect(dialog.locator("polygon")).to_have_count(236)
                    toggle = page.get_by_test_id("toggle-model-link")
                    expect(toggle).to_have_attribute("aria-pressed", "true")
                    expect(dialog).to_contain_text("尺寸（单位未知）：1.600 × 1.350 × 0.800")
                    expect(dialog).to_contain_text("尺寸（单位未知）：0.320 × 0.300 × 0.400")
                    expect(dialog).to_contain_text("模型尺寸单位：未知")
                    expect(dialog).to_contain_text("同一比例尺：1.600 世界单位范围")
                    initial = self.state(dialog, "default_linked")
                    assert [panel["triangles"] for panel in initial] == [132, 104]
                    self.screenshot(dialog, "03-default-linked-shared-scale")
                    self.check("default_linked_and_unknown_units")
                    self.verify_scale(initial, fixtures)
                    rotated = self.act(page, dialog, "model-rotate-right", "linked_rotation")
                    assert all(current["sha256"] != original["sha256"] for current, original in zip(rotated, initial))
                    self.check("linked_rotation_changes_both_panels")
                    zoomed = self.act(page, dialog, "model-zoom-in", "linked_zoom")
                    for current, previous in zip(zoomed, rotated):
                        for axis in range(2):
                            ratio = (current["bounds"][axis + 2] - current["bounds"][axis]) / (previous["bounds"][axis + 2] - previous["bounds"][axis])
                            assert abs(ratio - 1.15) < 0.002
                    self.screenshot(dialog, "04-linked-rotation-and-zoom")
                    self.check("linked_zoom_changes_both_by_same_factor", {"zoom_factor": 1.15})
                    unlinked = self.act(page, dialog, "toggle-model-link", "unlink")
                    expect(toggle).to_have_attribute("aria-pressed", "false")
                    assert unlinked == zoomed
                    independent_rotation = self.act(page, dialog, "model-0-rotate-left", "independent_rotation")
                    assert independent_rotation[0] != unlinked[0] and independent_rotation[1] == unlinked[1]
                    independent_zoom = self.act(page, dialog, "model-0-zoom-in", "independent_zoom")
                    assert independent_zoom[0] != independent_rotation[0] and independent_zoom[1] == unlinked[1]
                    self.screenshot(dialog, "05-independent-left-only")
                    self.check("unlink_preserves_views_and_left_controls_leave_right_unchanged")
                    single_reset = self.act(page, dialog, "model-0-reset", "single_reset")
                    assert single_reset[0] == initial[0] and single_reset[1] == zoomed[1]
                    relinked = self.act(page, dialog, "toggle-model-link", "relink_from_left")
                    expect(toggle).to_have_attribute("aria-pressed", "true")
                    assert relinked == initial
                    self.check("single_reset_and_relink_use_left_camera")
                    self.act(page, dialog, "model-rotate-left", "before_global_reset")
                    reset = self.act(page, dialog, "model-reset-camera", "global_reset")
                    assert reset == initial
                    self.screenshot(dialog, "06-reset-matches-default")
                    self.check("global_reset_restores_both_original_views")
                    self.phase("close_comparison_dialog")
                    page.get_by_test_id("close-model-comparison").click()
                    expect(dialog).to_have_count(0)
                    for index, (asset_id, _, _, _) in enumerate(MODELS):
                        row = inventory.locator(".asset-table tbody tr").filter(has_text=asset_id)
                        source = uploads[index][0]
                        source_size = source.stat().st_size
                        self.phase(f"upload_original_{index + 1}")
                        with page.expect_response(
                            lambda response: response.request.method == "PUT" and
                            urlsplit(response.url).path == f"/api/assets/{asset_id}/original-file"
                        ) as uploaded_original:
                            row.get_by_label(f"上传或替换资产 {asset_id} 的原文件").set_input_files(str(source))
                        uploaded_original = uploaded_original.value
                        assert uploaded_original.status == 200
                        upload_result = uploaded_original.json()
                        assert upload_result["asset_id"] == asset_id
                        assert upload_result["file_name"] == source.name
                        assert upload_result["size"] == source_size
                        upload_message = page.get_by_role("status").filter(
                            has_text=f"资产 {asset_id} 的原文件已上传：{source.name}（{source_size} 字节）。"
                        )
                        expect(upload_message).to_be_visible()

                        self.phase(f"download_original_{index + 1}")
                        with page.expect_response(
                            lambda response: response.request.method == "GET" and
                            urlsplit(response.url).path == f"/api/assets/{asset_id}/original-file"
                        ) as original_file_response:
                            with page.expect_download() as downloaded:
                                row.get_by_role("button", name="下载原文件", exact=True).click()
                        assert original_file_response.value.status == 200
                        destination = work / f"download-{index}.obj"
                        downloaded.value.save_as(str(destination))
                        assert downloaded.value.failure() is None
                        assert destination.read_bytes() == source.read_bytes()
                    self.check("single_original_downloads_match_uploaded_bytes", {"files": 2})
                    self.offline_sheet(page, browser, work, [upload[1] for upload in uploads])
                    self.phase("browser_error_assertion")
                    assert not any(self.report["browser_errors"].values())
                    self.check("browser_console_page_and_server_errors_zero")
                    self.phase("context_cleanup")
                    context.close()
                finally:
                    browser.close()
        serialized = json.dumps(self.report, ensure_ascii=False)
        assert all(value not in serialized for value in (username, password, session_secret, base_url, str(ROOT), str(work)))
        self.check("evidence_does_not_contain_runtime_secrets_or_paths")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", nargs="?", type=Path, help="legacy positional output directory")
    parser.add_argument("--output-dir", type=Path, help="evidence directory (default: SMOKE_OUTPUT_DIR or a directory in TMPDIR)")
    parser.add_argument("--static-dir", type=Path, help="existing frontend build (default: SMOKE_STATIC_DIR or frontend/dist)")
    args = parser.parse_args(argv)
    if args.output_directory is not None and args.output_dir is not None:
        parser.error("use either the positional output directory or --output-dir")
    output = args.output_dir or args.output_directory or os.environ.get("SMOKE_OUTPUT_DIR")
    output = Path(output).resolve() if output else Path(tempfile.mkdtemp(prefix="linked-model-comparison-smoke-"))
    verification = Verification(output, args.static_dir)
    started = time.monotonic()
    exit_code = 1
    try:
        verification.verify()
        verification.report["status"] = "passed"
        exit_code = 0
    except BaseException as error:
        exit_code = 130 if isinstance(error, KeyboardInterrupt) else 1
        verification.report["status"] = "failed"
        verification.report["error_type"] = type(error).__name__
        frames = traceback.extract_tb(error.__traceback__)
        if frames:
            frame = frames[-1]
            verification.report["error_location"] = {
                "file": Path(frame.filename).name, "function": frame.name, "line": frame.lineno,
            }
        print(f"FAIL {verification.report.get('phase', 'bootstrap')} ({type(error).__name__})", flush=True)
    finally:
        verification.report["finished_at"] = datetime.now(UTC).isoformat()
        verification.report["duration_seconds"] = round(time.monotonic() - started, 3)
        verification.report["exit_code"] = exit_code
        verification.save()
        (output / "exit-code.txt").write_text(f"{exit_code}\n", encoding="utf-8")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
