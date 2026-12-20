"""资产清单只读取模型元数据，不加载原文件或图片。"""

import sqlite3
import json
from pathlib import PurePath

from .geometry import ModelPreview, build_preview

UNIT_LABEL = "模型单位（文件未声明物理单位）"


def _spatial_metadata(preview: ModelPreview) -> str:
    return json.dumps(
        {
            "dimensions": preview.dimensions,
            "box_corners": preview.box_corners,
        },
        separators=(",", ":"),
    )


def backfill_model_spatial_metadata(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        """SELECT id, filename FROM asset_models
           WHERE triangle_count IS NOT NULL AND spatial_metadata_json IS NULL"""
    ).fetchall()
    for row in rows:
        model = conn.execute(
            "SELECT original FROM asset_models WHERE id = ?", (row["id"],)
        ).fetchone()
        if model is None:
            continue
        try:
            preview = build_preview(row["filename"], model["original"])
        except ValueError:
            conn.execute(
                "UPDATE asset_models SET spatial_metadata_json = '{}' WHERE id = ?",
                (row["id"],),
            )
        else:
            conn.execute(
                """UPDATE asset_models
                   SET thumbnail_png = ?, preview_png = ?, spatial_metadata_json = ?
                   WHERE id = ?""",
                (
                    preview.thumbnail_png,
                    preview.preview_png,
                    _spatial_metadata(preview),
                    row["id"],
                ),
            )
    if rows:
        conn.commit()


def model_format(filename: str) -> str:
    return PurePath(filename).suffix[1:].upper() or "未知格式"


def model_metadata(
    model_id: int,
    filename: str,
    triangle_count: int | None,
    spatial_data: dict | None = None,
) -> dict:
    base = f"/api/asset-models/{model_id}"
    dimensions = spatial_data.get("dimensions") if spatial_data else None
    return {
        "model_id": model_id,
        "filename": filename,
        "format": model_format(filename),
        "triangle_count": triangle_count,
        "thumbnail_url": f"{base}/thumbnail" if triangle_count else None,
        "preview_url": f"{base}/preview" if triangle_count else None,
        "gltf_preview_url": f"/gltf-preview.html?model={model_id}"
        if model_format(filename).casefold() == "gltf"
        else None,
        "download_url": f"{base}/download",
        "dimensions": dimensions,
        "unit_label": UNIT_LABEL if dimensions is not None else None,
        "box_corners": spatial_data.get("box_corners") if spatial_data else None,
    }


def attach_model_previews(conn: sqlite3.Connection, assets: list[dict]) -> None:
    if not assets:
        return
    asset_ids = [asset["asset_id"] for asset in assets]
    placeholders = ",".join("?" for _ in asset_ids)
    rows = conn.execute(
        f"SELECT asset_id, id, filename, triangle_count, spatial_metadata_json FROM asset_models WHERE asset_id IN ({placeholders})",
        asset_ids,
    )
    models = {}
    for asset_id, model_id, name, count, spatial_json in rows:
        try:
            spatial_data = json.loads(spatial_json) if spatial_json else None
        except (TypeError, json.JSONDecodeError):
            spatial_data = None
        if not isinstance(spatial_data, dict):
            spatial_data = None
        models[asset_id] = model_metadata(model_id, name, count, spatial_data)
    for asset in assets:
        asset["model_preview"] = models.get(asset["asset_id"])
