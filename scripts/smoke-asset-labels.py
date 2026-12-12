#!/usr/bin/env python3
"""导出设备标签 PDF，解码二维码并打开对应资产详情。"""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPCookieProcessor, OpenerDirector, Request, build_opener, urlopen

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_SELECTION = ROOT / "examples" / "asset_labels" / "example-selection.json"
POINTS_PER_MM = 72 / 25.4
QR_ROW_ALIGNMENT_TOLERANCE_MM = 1.0


@dataclass(frozen=True)
class DecodedQr:
    text: str
    center_x_mm: float
    center_y_mm: float


class ChineseHelpFormatter(argparse.HelpFormatter):
    def _format_usage(self, usage, actions, groups, prefix):
        if prefix is None:
            prefix = "用法："
        return super()._format_usage(usage, actions, groups, prefix)

    def start_section(self, heading: str) -> None:
        if heading == "options":
            heading = "选项"
        super().start_section(heading)


def sort_qr_reading_order(barcodes: list[DecodedQr]) -> list[DecodedQr]:
    rows: list[list[DecodedQr]] = []
    for barcode in sorted(barcodes, key=lambda item: item.center_y_mm):
        if (
            not rows
            or barcode.center_y_mm - rows[-1][0].center_y_mm
            > QR_ROW_ALIGNMENT_TOLERANCE_MM
        ):
            rows.append([barcode])
        else:
            rows[-1].append(barcode)
    return [
        barcode
        for row in rows
        for barcode in sorted(row, key=lambda item: item.center_x_mm)
    ]


def request_json(
    url: str,
    payload: dict[str, Any] | None = None,
    opener: OpenerDirector | None = None,
) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    open_request = opener.open if opener else urlopen
    with open_request(request, timeout=20) as response:
        return json.loads(response.read())


def request_bytes(url: str, payload: dict[str, Any], opener: OpenerDirector) -> bytes:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with opener.open(request, timeout=30) as response:
        if response.headers.get_content_type() != "application/pdf":
            raise AssertionError(
                f"PDF download returned {response.headers.get_content_type()}, expected application/pdf."
            )
        if "attachment" not in response.headers.get("Content-Disposition", ""):
            raise AssertionError("PDF download did not use an attachment response.")
        return response.read()


def application_asset_url(base_url: str, asset_id: str) -> str:
    parts = urlsplit(base_url)
    path = f"{parts.path.rstrip('/')}/assets/{quote(asset_id, safe='')}"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def decode_pdf(
    pdf_bytes: bytes,
) -> tuple[list[list[DecodedQr]], list[tuple[float, float]], list[str]]:
    try:
        import pypdfium2 as pdfium
        import zxingcpp
    except ImportError as exc:
        raise RuntimeError(
            "Install QR/PDF smoke dependencies with "
            "python -m pip install -r examples/asset_labels/requirements-smoke.txt"
        ) from exc

    document = pdfium.PdfDocument(pdf_bytes)
    decoded_pages: list[list[DecodedQr]] = []
    all_page_sizes: list[tuple[float, float]] = []
    page_text: list[str] = []
    for page_index in range(len(document)):
        page = document.get_page(page_index)
        page_width, page_height = page.get_size()
        all_page_sizes.append((page_width, page_height))
        page_text.append(page.get_textpage().get_text_range())
        image = page.render(scale=4).to_pil()
        barcodes = zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.QRCode)
        positioned: list[DecodedQr] = []
        for barcode in barcodes:
            position = barcode.position
            corners = (
                position.top_left,
                position.top_right,
                position.bottom_left,
                position.bottom_right,
            )
            center_x = sum(point.x for point in corners) / 4
            center_y = sum(point.y for point in corners) / 4
            positioned.append(
                DecodedQr(
                    text=barcode.text,
                    center_x_mm=center_x / image.width * page_width / POINTS_PER_MM,
                    center_y_mm=center_y / image.height * page_height / POINTS_PER_MM,
                )
            )
        decoded_pages.append(sort_qr_reading_order(positioned))
    return decoded_pages, all_page_sizes, page_text


def assert_preview(
    preview: dict[str, Any],
    payload: dict[str, Any],
    asset_ids: list[str],
    expected_size: tuple[float, float],
    expected_pages: int,
) -> list[dict[str, Any]]:
    labels = preview["labels"]
    if [label["asset_id"] for label in labels] != asset_ids:
        raise AssertionError("Preview did not preserve the selected-asset order.")
    for key, expected in (
        ("layout", payload["layout"]),
        ("start_position", payload["start_position"] if payload["layout"] == "sheet" else 1),
        ("page_width_mm", expected_size[0]),
        ("page_height_mm", expected_size[1]),
        ("pages", expected_pages),
    ):
        if preview.get(key) != expected:
            raise AssertionError(f"Preview {key} is {preview.get(key)!r}, expected {expected!r}.")
    if payload["layout"] == "sheet" and preview.get("paper_size") != payload["paper_size"]:
        raise AssertionError("Preview did not preserve the requested sheet paper size.")
    return labels


def preview_page_count(preview: dict[str, Any], label_count: int) -> int:
    if preview["layout"] == "small":
        return label_count
    occupied_slots = preview["start_position"] - 1 + label_count
    return math.ceil(occupied_slots / preview["labels_per_page"])


def assert_page_sizes(
    actual_sizes: list[tuple[float, float]], expected_mm: tuple[float, float], name: str
) -> None:
    expected = tuple(value * POINTS_PER_MM for value in expected_mm)
    if not actual_sizes:
        raise AssertionError(f"{name} PDF has no pages")
    for page_number, (width, height) in enumerate(actual_sizes, start=1):
        if not (
            math.isclose(width, expected[0], abs_tol=2)
            and math.isclose(height, expected[1], abs_tol=2)
        ):
            raise AssertionError(
                f"{name} page {page_number} is {width:.1f} × {height:.1f} pt, "
                f"expected {expected[0]:.1f} × {expected[1]:.1f} pt"
            )


def assert_decoded_order(
    decoded_pages: list[list[DecodedQr]], labels: list[dict[str, Any]], name: str
) -> None:
    actual = [barcode.text for page in decoded_pages for barcode in page]
    expected = [label["asset_url"] for label in labels]
    if actual != expected:
        raise AssertionError(f"{name} QR order mismatch. Expected {expected}, decoded {actual}")


def assert_pdf_text(page_text: list[str], labels: list[dict[str, Any]], name: str) -> None:
    text = " ".join(" ".join(page.split()) for page in page_text)
    for label in labels:
        if label["asset_id"] not in text or label["name"] not in text:
            raise AssertionError(f"{name} PDF text is missing the name or identifier for {label['asset_id']}.")


def assert_sheet_positions(
    decoded_pages: list[list[DecodedQr]],
    labels: list[dict[str, Any]],
    layout: dict[str, Any],
    name: str,
) -> None:
    capacity = layout["labels_per_page"]
    first_slot = layout["start_position"] - 1
    for label_index, label in enumerate(labels):
        slot = first_slot + label_index
        page_index, slot_index = divmod(slot, capacity)
        first_label_on_page = max(0, page_index * capacity - first_slot)
        qr_index = label_index - first_label_on_page
        barcode = decoded_pages[page_index][qr_index]
        column = slot_index % layout["columns"]
        row = slot_index // layout["columns"]
        left = layout["margin_left_mm"] + column * (
            layout["label_width_mm"] + layout["column_gap_mm"]
        )
        top = layout["margin_top_mm"] + row * (
            layout["label_height_mm"] + layout["row_gap_mm"]
        )
        if not (
            left <= barcode.center_x_mm <= left + layout["label_width_mm"]
            and top <= barcode.center_y_mm <= top + layout["label_height_mm"]
        ):
            raise AssertionError(
                f"{name} QR for asset {label['asset_id']} is outside requested label position {slot_index + 1}."
            )


def expect_unauthenticated_access_is_rejected(api_url: str, label: dict[str, Any]) -> None:
    asset_id = str(label["asset_id"])
    for url, payload in (
        (f"{api_url}/api/assets/{quote(asset_id, safe='')}", None),
        (f"{api_url}/api/asset-labels/preview", {"asset_ids": [asset_id], "base_url": api_url}),
        (f"{api_url}/api/asset-labels/pdf", {"asset_ids": [asset_id], "base_url": api_url}),
    ):
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8") if payload else None,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=20) as response:
                status = response.status
        except HTTPError as exc:
            status = exc.code
        if status != 401:
            raise AssertionError(f"Unauthenticated request to {url} returned {status}, expected 401.")

    with urlopen(label["asset_url"], timeout=20) as response:
        if urlsplit(response.url).path != "/auth/login" or "登录" not in response.read().decode("utf-8"):
            raise AssertionError(f"Unauthenticated QR URL did not redirect to the login page: {label['asset_url']}")


def login_opener(base_url: str, username: str, password: str) -> OpenerDirector:
    cookies = CookieJar()
    opener = build_opener(HTTPCookieProcessor(cookies))
    login = Request(
        f"{base_url.rstrip('/')}/auth/login",
        data=urlencode(
            {"username": username, "password": password, "next": "/api/health"}
        ).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with opener.open(login, timeout=20) as response:
        if response.status != 200 or json.loads(response.read()).get("status") != "ok":
            raise AssertionError(f"Could not authenticate smoke account against {base_url}.")
    if not any(cookie.name == "spatial_hub_session" for cookie in cookies):
        raise AssertionError(f"Login at {base_url} did not set the application session cookie.")
    return opener


def verify_asset_detail(
    api_url: str,
    label: dict[str, Any],
    api_opener: OpenerDirector,
    app_opener: OpenerDirector,
    maintenance_orders: list[dict[str, Any]],
) -> None:
    asset_id = str(label["asset_id"])
    page_url = label["asset_url"]
    with app_opener.open(page_url, timeout=20) as response:
        if response.status != 200:
            raise AssertionError(f"Application page failed for {page_url}: {response.status}")
        page = response.read().decode("utf-8")
    escaped_name = html.escape(label["name"])
    escaped_asset_id = html.escape(asset_id)
    if f"<h1>{escaped_name}</h1>" not in page or f"<dd>{escaped_asset_id}</dd>" not in page:
        raise AssertionError(f"Application detail page did not open the intended asset for {page_url}.")
    if 'id="repair-request-form"' not in page or "提交报修" not in page:
        raise AssertionError(f"Application detail page did not expose the existing repair form for {page_url}.")
    if "<h2>加入当前盘点</h2>" not in page:
        raise AssertionError(f"Asset detail for {asset_id} does not expose the room stocktake entry.")

    record = request_json(
        f"{api_url}/api/assets/{quote(asset_id, safe='')}", opener=api_opener
    )
    if record.get("asset_id") != asset_id or record.get("name") != label["name"]:
        raise AssertionError(f"QR opened the wrong catalog record for {page_url}.")

    condition_labels = {
        "normal": "正常使用",
        "observing": "观察使用",
        "unavailable": "暂不可用",
        "assessment_required": "待评估",
    }
    location = " · ".join(
        part
        for part in (record.get("assigned_room_code"), record.get("assigned_room_name"))
        if part
    ) or "未分配"
    holder = record.get("current_holder")
    if holder:
        availability = {
            "overdue": "逾期",
            "upcoming": "即将到期",
        }.get(str(record.get("due_status")), "借出中")
        expected_fields = {
            "当前借用人": str(holder),
        }
    else:
        availability = "可借用"
        expected_fields = {}
    expected_fields.update(
        {
            "当前归属": location,
            "设备状态": condition_labels.get(
                str(record.get("condition_status")), "未知"
            ),
            "借用状态": availability,
        }
    )
    for field, expected in expected_fields.items():
        rendered = f"<dt>{html.escape(field)}</dt><dd>{html.escape(expected)}</dd>"
        if rendered not in page:
            raise AssertionError(
                f"Asset detail for {asset_id} does not show {field}={expected!r}."
            )

    status_labels = {
        "pending": "待处理",
        "in_progress": "处理中",
        "completed": "已完成",
    }
    asset_orders = [
        order for order in maintenance_orders if str(order.get("asset_id")) == asset_id
    ]
    if not asset_orders and "<p>暂无维修记录。</p>" not in page:
        raise AssertionError(
            f"Asset detail for {asset_id} does not show its empty maintenance history."
        )
    for order in asset_orders:
        heading = (
            f"<h3>{html.escape(str(order['order_no']))} · "
            f"{status_labels.get(str(order['status']), '未知')}</h3>"
        )
        description = f"<p>{html.escape(str(order['description']))}</p>"
        if heading not in page or description not in page:
            raise AssertionError(
                f"Asset detail for {asset_id} does not show maintenance order {order['order_no']}."
            )

    maintenance_summary = "、".join(
        f"{order['order_no']} {status_labels.get(str(order['status']), '未知')}"
        for order in asset_orders
    ) or "暂无维修记录"
    condition = condition_labels.get(str(record.get("condition_status")), "未知")
    print(
        f"DETAIL_OK: {asset_id} | 房间={location} | 借用人={holder or '无'} | "
        f"设备状态={condition} | 维护={maintenance_summary}"
    )


def verify_downloaded_pdf(
    args: argparse.Namespace,
    api_url: str,
    username: str,
    password: str,
    start_position: int,
) -> int:
    app_base_url = (args.application_base_url or api_url).rstrip("/")
    asset_ids = [asset_id.strip() for asset_id in args.asset_ids.split(",") if asset_id.strip()]
    if not asset_ids or len(asset_ids) != len(set(asset_ids)):
        raise ValueError("Provide a non-empty list of unique equipment IDs.")
    if not args.verify_pdf.is_file():
        raise FileNotFoundError(f"Downloaded label PDF does not exist: {args.verify_pdf}")

    if request_json(f"{api_url}/api/health").get("status") != "ok":
        raise AssertionError(f"Asset API is not healthy: {api_url}")
    api_opener = login_opener(api_url, username, password)
    app_opener = api_opener if app_base_url == api_url else login_opener(app_base_url, username, password)
    catalog = request_json(f"{api_url}/api/assets", opener=api_opener)
    maintenance_orders = request_json(
        f"{api_url}/api/maintenance-orders", opener=api_opener
    )
    by_id = {str(asset["asset_id"]): asset for asset in catalog}
    missing = [asset_id for asset_id in asset_ids if asset_id not in by_id]
    if missing:
        raise AssertionError(f"Example equipment is missing from the live catalog: {missing}")

    labels = [
        {
            "asset_id": asset_id,
            "name": by_id[asset_id]["name"],
            "asset_url": application_asset_url(app_base_url, asset_id),
        }
        for asset_id in asset_ids
    ]
    payload = {
        "asset_ids": asset_ids,
        "base_url": app_base_url,
        "layout": "sheet",
        "paper_size": "a4",
        "start_position": start_position,
    }
    preview = request_json(
        f"{api_url}/api/asset-labels/preview", payload, opener=api_opener
    )
    preview_labels = assert_preview(
        preview, payload, asset_ids, (210, 297), preview_page_count(preview, len(labels))
    )
    for label, preview_label in zip(labels, preview_labels, strict=True):
        if preview_label["asset_url"] != label["asset_url"] or preview_label["name"] != label["name"]:
            raise AssertionError(f"Live preview does not match the catalog asset {label['asset_id']}.")

    decoded_pages, page_sizes, page_text = decode_pdf(args.verify_pdf.read_bytes())
    expected_pages = preview_page_count(preview, len(labels))
    if len(decoded_pages) != expected_pages:
        raise AssertionError(
            f"Downloaded A4 label PDF has {len(decoded_pages)} pages, expected {expected_pages}."
        )
    assert_page_sizes(page_sizes, (210, 297), "downloaded A4 label")
    assert_decoded_order(decoded_pages, labels, "downloaded A4 label")
    assert_pdf_text(page_text, labels, "downloaded A4 label")
    assert_sheet_positions(decoded_pages, labels, preview, "downloaded A4 label")
    for label in labels:
        verify_asset_detail(
            api_url, label, api_opener, app_opener, maintenance_orders
        )

    print("VERIFIED_ASSET_LABELS_JSON=" + json.dumps(labels, ensure_ascii=False))
    print(
        f"PASS: decoded the {expected_pages}-page frontend-downloaded A4 PDF, checked label positions, and opened the matching "
        f"asset details for {', '.join(asset_ids)}."
    )
    return 0


def run_smoke(
    args: argparse.Namespace,
    selection: dict[str, Any],
    api_url: str,
    username: str,
    password: str,
) -> int:
    app_base_url = (args.application_base_url or api_url).rstrip("/")
    asset_ids = (
        [asset_id.strip() for asset_id in args.asset_ids.split(",") if asset_id.strip()]
        if args.asset_ids
        else selection["asset_ids"]
    )
    if not asset_ids or len(asset_ids) != len(set(asset_ids)):
        raise ValueError("Provide a non-empty list of unique equipment IDs.")
    start_position = (
        args.start_position if args.start_position is not None else selection["start_position"]
    )

    health = request_json(f"{api_url}/api/health")
    if health.get("status") != "ok":
        raise AssertionError(f"Asset API is not healthy: {health}")
    api_opener = login_opener(api_url, username, password)
    app_opener = (
        api_opener
        if app_base_url == api_url
        else login_opener(app_base_url, username, password)
    )
    catalog = request_json(f"{api_url}/api/assets", opener=api_opener)
    maintenance_orders = request_json(
        f"{api_url}/api/maintenance-orders", opener=api_opener
    )
    by_id = {str(asset["asset_id"]): asset for asset in catalog}
    missing = [asset_id for asset_id in asset_ids if asset_id not in by_id]
    if missing:
        raise AssertionError(f"Example equipment is missing from the live catalog: {missing}")
    selected = [by_id[asset_id] for asset_id in asset_ids]

    base_payload = {
        "asset_ids": asset_ids,
        "base_url": app_base_url,
        "layout": selection["layout"],
        "paper_size": selection["paper_size"],
        "start_position": start_position,
    }
    preview = request_json(
        f"{api_url}/api/asset-labels/preview", base_payload, opener=api_opener
    )
    labels = assert_preview(
        preview,
        base_payload,
        asset_ids,
        (210, 297),
        preview_page_count(preview, len(asset_ids)),
    )
    for asset, label in zip(selected, labels, strict=True):
        expected_url = application_asset_url(app_base_url, asset["asset_id"])
        if label["asset_url"] != expected_url:
            raise AssertionError(
                f"QR URL for asset {asset['asset_id']} is {label['asset_url']}, expected {expected_url}"
            )
        for field in ("asset_id", "name"):
            if label.get(field) != asset.get(field):
                raise AssertionError(f"Preview label {field} does not match asset {asset['asset_id']}.")
        if "asset_type" in label or "serial_number" in label:
            raise AssertionError("Label preview exposed fields that are not needed on equipment labels.")

    expect_unauthenticated_access_is_rejected(api_url, labels[0])

    saved_output = args.output.resolve() if args.output else None
    if saved_output:
        saved_output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".asset-label-smoke-") as temporary_dir:
        temp_path = Path(temporary_dir)
        a4_pdf = b""
        for layout, paper_size, start_position, expected_size, expected_pages in (
            ("sheet", "a4", start_position, (210, 297), 0),
            ("sheet", "letter", start_position, (215.9, 279.4), 0),
            ("small", "a4", 1, (50, 30), len(asset_ids)),
        ):
            payload = {
                **base_payload,
                "layout": layout,
                "paper_size": paper_size,
                "start_position": start_position,
            }
            layout_preview = request_json(
                f"{api_url}/api/asset-labels/preview", payload, opener=api_opener
            )
            if layout != "small":
                expected_pages = preview_page_count(layout_preview, len(asset_ids))
            layout_labels = assert_preview(
                layout_preview, payload, asset_ids, expected_size, expected_pages
            )
            if [label["asset_url"] for label in layout_labels] != [
                label["asset_url"] for label in labels
            ]:
                raise AssertionError(f"{layout}/{paper_size} preview changed the QR payloads.")
            pdf_bytes = request_bytes(f"{api_url}/api/asset-labels/pdf", payload, api_opener)
            if not pdf_bytes.startswith(b"%PDF-"):
                raise AssertionError(f"{layout}/{paper_size} export did not return a PDF.")
            decoded_pages, page_sizes, page_text = decode_pdf(pdf_bytes)
            if len(decoded_pages) != expected_pages:
                raise AssertionError(
                    f"{layout}/{paper_size} PDF has {len(decoded_pages)} pages, expected {expected_pages}."
                )
            assert_page_sizes(page_sizes, expected_size, f"{layout}/{paper_size}")
            assert_decoded_order(decoded_pages, labels, f"{layout}/{paper_size}")
            assert_pdf_text(page_text, labels, f"{layout}/{paper_size}")
            if layout == "sheet":
                assert_sheet_positions(decoded_pages, labels, layout_preview, f"{paper_size} sheet")

            if layout == "sheet" and paper_size == "a4":
                a4_pdf = pdf_bytes
                for page in decoded_pages:
                    for barcode in page:
                        print(f"QR_DECODED: {barcode.text}")

        if not saved_output:
            saved_output = temp_path / "asset-labels-a4.pdf"
        saved_output.write_bytes(a4_pdf)
        for label in labels:
            verify_asset_detail(
                api_url, label, api_opener, app_opener, maintenance_orders
            )

        print(
            "PASS: exported and decoded A4, Letter, and small-label PDFs. "
            f"The ordered labels {', '.join(asset_ids)} open their existing asset details."
        )
        if args.output:
            print(f"A4 PDF saved to {saved_output}")
    return 0


def start_local_app(data_dir: Path) -> tuple[str, subprocess.Popen[bytes]]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    environment = os.environ.copy()
    environment["SPATIAL_HUB_DB_PATH"] = str(data_dir / "asset-label-smoke.db")
    environment["SPATIAL_HUB_SESSION_SECRET"] = "asset-label-smoke-session-secret-32-bytes-minimum"
    environment["SPATIAL_HUB_AUTH_USERS_JSON"] = json.dumps(
        {"asset-label-smoke": {"password": "asset-label-smoke-pass", "role": "admin"}}
    )
    environment["SPATIAL_HUB_COOKIE_SECURE"] = "false"
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT / "backend",
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    api_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("The local asset app stopped during startup. Check backend dependencies.")
        try:
            if request_json(f"{api_url}/api/health").get("status") == "ok":
                return api_url, process
        except (HTTPError, URLError, TimeoutError):
            time.sleep(0.25)
    process.terminate()
    process.wait(timeout=5)
    raise RuntimeError("The local asset app did not become ready within 90 seconds.")


def stop_local_app(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=ChineseHelpFormatter, add_help=False
    )
    parser.add_argument("-h", "--help", action="help", help="显示此帮助信息并退出")
    parser.add_argument(
        "--api-url",
        metavar="接口地址",
        help="使用已运行的接口（需设置 SPATIAL_HUB_SMOKE_USERNAME 和 SPATIAL_HUB_SMOKE_PASSWORD）",
    )
    parser.add_argument(
        "--application-base-url",
        metavar="应用地址",
        help="二维码中写入的手机可访问应用地址",
    )
    parser.add_argument(
        "--asset-ids",
        metavar="资产编号列表",
        help="按标签顺序排列、以逗号分隔的资产编号",
    )
    parser.add_argument(
        "--start-position",
        type=int,
        metavar="格位",
        help="网格中首张标签的位置（默认为示例清单中配置的格位）",
    )
    parser.add_argument(
        "--output",
        type=Path,
        metavar="PDF路径",
        help="将导出的 A4 PDF 保存在此路径",
    )
    parser.add_argument(
        "--verify-pdf",
        type=Path,
        metavar="PDF路径",
        help="解码已运行应用下载的 A4 PDF 并打开对应资产详情",
    )
    args = parser.parse_args()
    selection = json.loads(EXAMPLE_SELECTION.read_text(encoding="utf-8"))

    if args.verify_pdf:
        if not args.api_url:
            raise ValueError("--verify-pdf requires --api-url for the running application.")
        if not args.asset_ids:
            raise ValueError("--verify-pdf requires --asset-ids for the selected labels.")
        username = os.getenv("SPATIAL_HUB_SMOKE_USERNAME", "")
        password = os.getenv("SPATIAL_HUB_SMOKE_PASSWORD", "")
        if not username or not password:
            raise ValueError(
                "Set SPATIAL_HUB_SMOKE_USERNAME and SPATIAL_HUB_SMOKE_PASSWORD for the running API."
            )
        return verify_downloaded_pdf(
            args,
            args.api_url.rstrip("/"),
            username,
            password,
            args.start_position if args.start_position is not None else selection["start_position"],
        )

    if args.api_url:
        username = os.getenv("SPATIAL_HUB_SMOKE_USERNAME", "")
        password = os.getenv("SPATIAL_HUB_SMOKE_PASSWORD", "")
        if not username or not password:
            raise ValueError(
                "Set SPATIAL_HUB_SMOKE_USERNAME and SPATIAL_HUB_SMOKE_PASSWORD for the running API."
            )
        return run_smoke(args, selection, args.api_url.rstrip("/"), username, password)

    with tempfile.TemporaryDirectory(prefix="asset-label-app-") as temporary_dir:
        api_url, process = start_local_app(Path(temporary_dir))
        try:
            return run_smoke(
                args, selection, api_url, "asset-label-smoke", "asset-label-smoke-pass"
            )
        finally:
            stop_local_app(process)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (HTTPError, URLError) as exc:
        raise SystemExit(f"Smoke failed to reach the running app: {exc}") from exc
