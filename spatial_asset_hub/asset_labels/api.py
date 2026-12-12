"""Asset label preview and PDF export routes."""

from __future__ import annotations

import sqlite3
from typing import Annotated, Literal
from urllib.parse import quote, urlsplit, urlunsplit

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from spatial_asset_hub.label_sheet import build_label_layout, count_pages, qr_svg, render_labels_pdf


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
            raise ValueError("资产编号不能为空。")
        if len(set(normalized)) != len(normalized):
            raise ValueError("同一批标签中不能重复选择资产。")
        return normalized


def _asset_url(base_url: str, asset_id: str) -> str:
    try:
        parsed = urlsplit(base_url.strip())
        host = parsed.hostname
        parsed.port
    except ValueError as exc:
        raise HTTPException(422, "应用访问地址无效，请检查网址和端口。") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not host
        or any(character.isspace() for character in host)
        or parsed.username
        or parsed.password
    ):
        raise HTTPException(422, "应用访问地址必须是有效的 HTTP 或 HTTPS 网址，且不能包含账号密码。")
    path = f"{parsed.path.rstrip('/')}/assets/{quote(str(asset_id), safe='')}"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def _qr_svg(payload: str) -> str:
    return qr_svg(payload)


def _load_labels(conn: sqlite3.Connection, req: LabelRequest) -> list[dict[str, object]]:
    placeholders = ",".join("?" for _ in req.asset_ids)
    rows = conn.execute(
        f"SELECT asset_id, name FROM room_assets WHERE asset_id IN ({placeholders})",
        req.asset_ids,
    ).fetchall()
    records = {str(row["asset_id"]): row for row in rows}
    missing = [asset_id for asset_id in req.asset_ids if asset_id not in records]
    if missing:
        raise HTTPException(404, f"未找到以下资产：{', '.join(missing)}。")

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
    try:
        layout = build_label_layout(
            layout=req.layout,
            paper_size=req.paper_size,
            start_position=req.start_position,
            label_width_mm=req.label_width_mm,
            label_height_mm=req.label_height_mm,
        )
    except ValueError as exc:
        if "start_position" in str(exc) and req.layout == "sheet":
            capacity = build_label_layout(
                layout=req.layout,
                paper_size=req.paper_size,
                start_position=1,
                label_width_mm=req.label_width_mm,
                label_height_mm=req.label_height_mm,
            ).labels_per_page
            raise HTTPException(422, f"起始位置须在 1 到 {capacity} 之间。") from exc
        if "dimensions" in str(exc):
            raise HTTPException(422, "标签尺寸超出所选纸张范围。") from exc
        raise HTTPException(422, "标签版式或尺寸无效。") from exc
    return layout.as_dict()


def _create_pdf(labels: list[dict[str, object]], req: LabelRequest, layout: dict[str, object]) -> bytes:
    core_layout = build_label_layout(
        layout=req.layout,
        paper_size=req.paper_size,
        start_position=int(layout["start_position"]),
        label_width_mm=float(layout["label_width_mm"]),
        label_height_mm=float(layout["label_height_mm"]),
    )
    return render_labels_pdf(
        labels,
        core_layout,
        show_name=req.show_name,
        show_code=req.show_code,
    )


def register_asset_label_routes(app: FastAPI, get_db, auth):
    manage_labels = auth.require_roles("admin", "manager")

    @app.post("/api/asset-labels/preview", tags=["资产标签"])
    def preview_asset_labels(
        req: LabelRequest,
        conn=Depends(get_db),
        _principal=Depends(manage_labels),
    ):
        labels = _load_labels(conn, req)
        layout = _layout(req)
        pages = count_pages(len(labels), build_label_layout(
            layout=req.layout,
            paper_size=req.paper_size,
            start_position=req.start_position,
            label_width_mm=req.label_width_mm,
            label_height_mm=req.label_height_mm,
        ))
        return {**layout, "pages": pages, "labels": labels}

    @app.post("/api/asset-labels/pdf", tags=["资产标签"], response_class=Response)
    def download_asset_labels(
        req: LabelRequest,
        conn=Depends(get_db),
        _principal=Depends(manage_labels),
    ):
        labels = _load_labels(conn, req)
        layout = _layout(req)
        data = _create_pdf(labels, req, layout)
        filename = quote(f"资产二维码标签-{req.paper_size}.pdf")
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )
