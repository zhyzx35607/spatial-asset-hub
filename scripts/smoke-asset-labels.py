#!/usr/bin/env python3
"""Export label PDFs, decode their QR codes, and verify the linked room records."""

from __future__ import annotations

import argparse
import json
import math
import tempfile
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_SELECTION = ROOT / "examples" / "asset_labels" / "example-selection.json"
POINTS_PER_MM = 72 / 25.4


def request_json(url: str, payload: dict[str, Any] | None = None) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=20) as response:
        return json.loads(response.read())


def request_bytes(url: str, payload: dict[str, Any]) -> bytes:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=30) as response:
        return response.read()


def application_asset_url(base_url: str, asset_id: int) -> str:
    parts = urlsplit(base_url)
    query = parse_qs(parts.query)
    query["asset_id"] = [str(asset_id)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query, doseq=True), ""))


def decode_pdf(pdf_bytes: bytes) -> tuple[list[list[str]], list[tuple[float, float]]]:
    try:
        import pypdfium2 as pdfium
        import zxingcpp
    except ImportError as exc:
        raise RuntimeError(
            "Install QR/PDF smoke dependencies with "
            "python -m pip install -r examples/asset_labels/requirements-smoke.txt"
        ) from exc

    document = pdfium.PdfDocument(pdf_bytes)
    decoded_pages: list[list[str]] = []
    all_page_sizes: list[tuple[float, float]] = []
    for page_index in range(len(document)):
        page = document.get_page(page_index)
        all_page_sizes.append(page.get_size())
        image = page.render(scale=4).to_pil()
        barcodes = zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.QRCode)
        positioned = []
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
            positioned.append((center_y, center_x, barcode.text))
        positioned.sort(key=lambda item: (item[0], item[1]))
        decoded_pages.append([text for _y, _x, text in positioned])
    return decoded_pages, all_page_sizes


def assert_preview(
    preview: dict[str, Any],
    payload: dict[str, Any],
    asset_ids: list[int],
    expected_size: tuple[float, float],
    expected_pages: int,
) -> list[dict[str, Any]]:
    labels = preview["labels"]
    if [label["id"] for label in labels] != asset_ids:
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
    decoded_pages: list[list[str]], labels: list[dict[str, Any]], name: str
) -> None:
    actual = [payload for page in decoded_pages for payload in page]
    expected = [label["asset_url"] for label in labels]
    if actual != expected:
        raise AssertionError(f"{name} QR order mismatch. Expected {expected}, decoded {actual}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--application-base-url")
    parser.add_argument("--room-codes", help="Comma-separated room codes in label order")
    parser.add_argument("--output", type=Path, help="Keep the exported A4 PDF at this path")
    args = parser.parse_args()

    api_url = args.api_url.rstrip("/")
    selection = json.loads(EXAMPLE_SELECTION.read_text(encoding="utf-8"))
    app_base_url = (
        args.application_base_url or selection["application_base_url"]
    ).rstrip("/")
    room_codes = (
        [code.strip() for code in args.room_codes.split(",") if code.strip()]
        if args.room_codes
        else selection["room_codes"]
    )
    if not room_codes or len(room_codes) != len(set(room_codes)):
        raise ValueError("Provide a non-empty list of unique room codes.")

    health = request_json(f"{api_url}/api/health")
    if health.get("status") != "ok":
        raise AssertionError(f"Asset API is not healthy: {health}")
    catalog = request_json(f"{api_url}/api/rooms")
    by_code = {room["room_code"]: room for room in catalog}
    missing = [code for code in room_codes if code not in by_code]
    if missing:
        raise AssertionError(f"Example rooms are missing from the live catalog: {missing}")
    selected = [by_code[code] for code in room_codes]
    asset_ids = [room["id"] for room in selected]

    base_payload = {
        "asset_ids": asset_ids,
        "base_url": app_base_url,
        "layout": selection["layout"],
        "paper_size": selection["paper_size"],
        "start_position": selection["start_position"],
    }
    preview = request_json(f"{api_url}/api/asset-labels/preview", base_payload)
    labels = assert_preview(preview, base_payload, asset_ids, (210, 297), 1)
    for room, label in zip(selected, labels, strict=True):
        expected_url = application_asset_url(app_base_url, room["id"])
        if label["asset_url"] != expected_url:
            raise AssertionError(
                f"QR URL for asset {room['id']} is {label['asset_url']}, expected {expected_url}"
            )
        if label["room_code"] != room["room_code"] or label["room_name"] != room["room_name"]:
            raise AssertionError(f"Preview label details do not match room {room['id']}.")

    saved_output = args.output.resolve() if args.output else None
    if saved_output:
        saved_output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".asset-label-smoke-", dir=ROOT) as temporary_dir:
        temp_path = Path(temporary_dir)
        a4_pdf = b""
        for layout, paper_size, start_position, expected_size, expected_pages in (
            ("sheet", "a4", selection["start_position"], (210, 297), 1),
            ("sheet", "letter", selection["start_position"], (215.9, 279.4), 1),
            ("small", "a4", 1, (50, 30), len(asset_ids)),
        ):
            payload = {
                **base_payload,
                "layout": layout,
                "paper_size": paper_size,
                "start_position": start_position,
            }
            layout_preview = request_json(f"{api_url}/api/asset-labels/preview", payload)
            layout_labels = assert_preview(
                layout_preview, payload, asset_ids, expected_size, expected_pages
            )
            if [label["asset_url"] for label in layout_labels] != [
                label["asset_url"] for label in labels
            ]:
                raise AssertionError(f"{layout}/{paper_size} preview changed the QR payloads.")
            pdf_bytes = request_bytes(f"{api_url}/api/asset-labels/pdf", payload)
            if not pdf_bytes.startswith(b"%PDF-"):
                raise AssertionError(f"{layout}/{paper_size} export did not return a PDF.")
            decoded_pages, page_sizes = decode_pdf(pdf_bytes)
            if len(decoded_pages) != expected_pages:
                raise AssertionError(
                    f"{layout}/{paper_size} PDF has {len(decoded_pages)} pages, expected {expected_pages}."
                )
            assert_page_sizes(page_sizes, expected_size, f"{layout}/{paper_size}")
            assert_decoded_order(decoded_pages, labels, f"{layout}/{paper_size}")

            if layout == "sheet" and paper_size == "a4":
                a4_pdf = pdf_bytes

        if not saved_output:
            saved_output = temp_path / "asset-labels-a4.pdf"
        saved_output.write_bytes(a4_pdf)
        for label in labels:
            page_url = label["asset_url"]
            with urlopen(page_url, timeout=20) as response:
                if response.status != 200:
                    raise AssertionError(f"Application page failed for {page_url}: {response.status}")
            asset_id = parse_qs(urlsplit(page_url).query).get("asset_id", [None])[0]
            if asset_id != str(label["id"]):
                raise AssertionError(f"QR URL does not identify real asset {label['id']}.")
            record = request_json(f"{api_url}/api/rooms/{asset_id}")
            if record["id"] != label["id"] or record["room_code"] != label["room_code"]:
                raise AssertionError(f"QR opened the wrong asset record for {page_url}.")

        print(
            "PASS: exported and decoded A4, Letter, and small-label PDFs. "
            f"The ordered labels {', '.join(room_codes)} link to their real records."
        )
        if args.output:
            print(f"A4 PDF saved to {saved_output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (HTTPError, URLError) as exc:
        raise SystemExit(f"Smoke failed to reach the running app: {exc}") from exc
