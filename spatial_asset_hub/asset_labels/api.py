"""Asset label preview and PDF export routes."""

from __future__ import annotations

import io
import sqlite3
from typing import Annotated, Literal
from urllib.parse import quote, urlsplit, urlunsplit

import qrcode
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from qrcode.image.svg import SvgPathImage
from reportlab.lib.colors import black, white
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))


class LabelRequest(BaseModel):
    asset_ids: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(min_length=1, max_length=500)
    base_url: str = Field(min_length=1, max_length=2048)
    layout: Literal["small", "sheet"] = "sheet"
    paper_size: Literal["a4", "letter"] = "a4"
    start_position: int = Field(default=1, ge=1, le=150)
    label_width_mm: float | None = Field(default=None, ge=30, le=210)
    label_height_mm: float | None = Field(default=None, ge=20, le=297)
    show_name: bool = True
    show_code: bool = True

    @field_validator("asset_ids")
    @classmethod
    def normalize_asset_ids(cls, asset_ids: list[str]) -> list[str]:
        normalized = [asset_id.strip() for asset_id in asset_ids]
        if any(not asset_id for asset_id in normalized):
            raise ValueError("Asset identifiers cannot be blank.")
        if len(set(normalized)) != len(normalized):
            raise ValueError("Each asset identifier may appear only once.")
        return normalized


def _asset_url(base_url: str, asset_id: str) -> str:
    try:
        parsed = urlsplit(base_url.strip())
        host = parsed.hostname
        parsed.port
    except ValueError as exc:
        raise HTTPException(422, "Application base URL is invalid.") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not host
        or any(character.isspace() for character in host)
        or parsed.username
        or parsed.password
    ):
        raise HTTPException(422, "Application base URL must be an http or https URL without credentials.")
    path = f"{parsed.path.rstrip('/')}/assets/{quote(str(asset_id), safe='')}"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def _qr_svg(payload: str) -> str:
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=4, border=2)
    code.add_data(payload)
    code.make(fit=True)
    image = code.make_image(image_factory=SvgPathImage)
    return image.to_string(encoding="unicode")


def _load_labels(conn: sqlite3.Connection, req: LabelRequest) -> list[dict[str, object]]:
    placeholders = ",".join("?" for _ in req.asset_ids)
    rows = conn.execute(
        f"SELECT asset_id, name FROM room_assets WHERE asset_id IN ({placeholders})",
        req.asset_ids,
    ).fetchall()
    records = {str(row["asset_id"]): row for row in rows}
    missing = [asset_id for asset_id in req.asset_ids if asset_id not in records]
    if missing:
        raise HTTPException(404, f"Asset records not found: {', '.join(missing)}.")

    labels = []
    for asset_id in req.asset_ids:
        record = records[asset_id]
        asset_url = _asset_url(req.base_url, asset_id)
        labels.append({
            "asset_id": asset_id,
            "name": str(record["name"]),
            "asset_url": asset_url,
            "qr_svg": _qr_svg(asset_url),
        })
    return labels


def _layout(req: LabelRequest) -> dict[str, object]:
    if req.layout == "small":
        label_width = req.label_width_mm or 50
        label_height = req.label_height_mm or 30
        return {
            "layout": "small",
            "paper_size": "label",
            "page_width_mm": label_width,
            "page_height_mm": label_height,
            "label_width_mm": label_width,
            "label_height_mm": label_height,
            "column_gap_mm": 0,
            "row_gap_mm": 0,
            "margin_left_mm": 0,
            "margin_top_mm": 0,
            "columns": 1,
            "rows": 1,
            "labels_per_page": 1,
            "start_position": 1,
        }
    if req.paper_size == "a4":
        page_width, page_height = 210, 297
        label_width, label_height = req.label_width_mm or 63.5, req.label_height_mm or 29.7
        column_gap, row_gap = 2.5, 3.1
    else:
        page_width, page_height = 215.9, 279.4
        label_width, label_height = req.label_width_mm or 66.675, req.label_height_mm or 25.4
        column_gap, row_gap = 3.175, 2.54
    if label_width > page_width or label_height > page_height:
        raise HTTPException(422, "Label dimensions must fit on the selected paper size.")
    columns = max(1, int((page_width + column_gap) // (label_width + column_gap)))
    rows = max(1, int((page_height + row_gap) // (label_height + row_gap)))
    labels_per_page = columns * rows
    if req.start_position > labels_per_page:
        raise HTTPException(422, f"Start position must be from 1 to {labels_per_page} for {req.paper_size.upper()} sheets.")
    grid_width = columns * label_width + (columns - 1) * column_gap
    grid_height = rows * label_height + (rows - 1) * row_gap
    return {
        "layout": "sheet",
        "paper_size": req.paper_size,
        "page_width_mm": page_width,
        "page_height_mm": page_height,
        "label_width_mm": label_width,
        "label_height_mm": label_height,
        "column_gap_mm": column_gap,
        "row_gap_mm": row_gap,
        "margin_left_mm": (page_width - grid_width) / 2,
        "margin_top_mm": (page_height - grid_height) / 2,
        "columns": columns,
        "rows": rows,
        "labels_per_page": labels_per_page,
        "start_position": req.start_position,
    }


def _draw_label(
    pdf: canvas.Canvas,
    label: dict[str, object],
    x: float,
    y: float,
    width: float,
    height: float,
    show_name: bool,
    show_code: bool,
) -> None:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=1, border=2)
    qr.add_data(str(label["asset_url"]))
    qr.make(fit=True)
    matrix = qr.get_matrix()
    qr_limit = min(20 * mm, height * 0.8, width * 0.4)
    module_size = qr_limit / len(matrix)
    qr_size = module_size * len(matrix)
    qr_x = x + 3 * mm
    qr_y = y + (height - qr_size) / 2
    pdf.setFillColor(white)
    pdf.rect(qr_x, qr_y, qr_size, qr_size, stroke=0, fill=1)
    pdf.setFillColor(black)
    for row_index, row in enumerate(matrix):
        for column_index, is_dark in enumerate(row):
            if is_dark:
                pdf.rect(
                    qr_x + column_index * module_size,
                    qr_y + (len(matrix) - row_index - 1) * module_size,
                    module_size,
                    module_size,
                    stroke=0,
                    fill=1,
                )
    text_x = qr_x + qr_size + 2.5 * mm
    text_width = x + width - text_x - 2.5 * mm
    pdf.setFillColor(black)
    text_clip = pdf.beginPath()
    text_clip.rect(text_x, y + 2 * mm, text_width, height - 4 * mm)
    pdf.saveState()
    pdf.clipPath(text_clip, stroke=0, fill=0)
    font_size = 8.5 if height > 30 * mm else 6.5
    line_y = y + height - 7 * mm
    if show_name:
        pdf.setFont("STSong-Light", font_size)
        name_lines = simpleSplit(str(label["name"]), "STSong-Light", font_size, text_width)
        for line in name_lines[:2]:
            pdf.drawString(text_x, line_y, line)
            line_y -= (font_size + 1) * 0.42 * mm
    if show_code:
        pdf.setFont("STSong-Light", 8 if height > 30 * mm else 6.5)
        pdf.drawString(text_x, max(y + 5 * mm, line_y - 1.2 * mm), f"资产编号 {label['asset_id']}")
    pdf.restoreState()


def _create_pdf(labels: list[dict[str, object]], req: LabelRequest, layout: dict[str, object]) -> bytes:
    output = io.BytesIO()
    if req.layout == "small":
        page_size = (
            float(layout["page_width_mm"]) * mm,
            float(layout["page_height_mm"]) * mm,
        )
        pdf = canvas.Canvas(output, pagesize=page_size)
        for label in labels:
            _draw_label(
                pdf,
                label,
                0,
                0,
                *page_size,
                req.show_name,
                req.show_code,
            )
            pdf.showPage()
        pdf.save()
        return output.getvalue()

    page_size = A4 if req.paper_size == "a4" else letter
    page_width, page_height = page_size
    columns = int(layout["columns"])
    rows = int(layout["rows"])
    if req.paper_size == "a4":
        horizontal_gap, vertical_gap = 2.5 * mm, 3.1 * mm
    else:
        horizontal_gap, vertical_gap = 3.175 * mm, 2.54 * mm
    label_width = float(layout["label_width_mm"]) * mm
    label_height = float(layout["label_height_mm"]) * mm
    grid_width = columns * label_width + (columns - 1) * horizontal_gap
    grid_height = rows * label_height + (rows - 1) * vertical_gap
    left = (page_width - grid_width) / 2
    top = (page_height - grid_height) / 2
    pdf = canvas.Canvas(output, pagesize=page_size)

    slot = int(req.start_position) - 1
    for label in labels:
        if slot == columns * rows:
            pdf.showPage()
            slot = 0
        col = slot % columns
        row = slot // columns
        x = left + col * (label_width + horizontal_gap)
        y = page_height - top - label_height - row * (label_height + vertical_gap)
        _draw_label(pdf, label, x, y, label_width, label_height, req.show_name, req.show_code)
        slot += 1
    pdf.save()
    return output.getvalue()


def register_asset_label_routes(app: FastAPI, get_db, auth):
    manage_labels = auth.require_roles("admin", "manager")

    @app.post("/api/asset-labels/preview", tags=["Asset labels"])
    def preview_asset_labels(
        req: LabelRequest,
        conn=Depends(get_db),
        _principal=Depends(manage_labels),
    ):
        labels = _load_labels(conn, req)
        layout = _layout(req)
        pages = len(labels) if req.layout == "small" else (req.start_position - 1 + len(labels) + layout["labels_per_page"] - 1) // layout["labels_per_page"]
        return {**layout, "pages": pages, "labels": labels}

    @app.post("/api/asset-labels/pdf", tags=["Asset labels"], response_class=Response)
    def download_asset_labels(
        req: LabelRequest,
        conn=Depends(get_db),
        _principal=Depends(manage_labels),
    ):
        labels = _load_labels(conn, req)
        layout = _layout(req)
        data = _create_pdf(labels, req, layout)
        filename = f"asset-labels-{req.layout}-{req.paper_size}.pdf"
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
