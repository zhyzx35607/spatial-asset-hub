"""资产清单只读取模型元数据，不加载原文件或图片。"""

import sqlite3
from pathlib import PurePath


def model_format(filename: str) -> str:
    return PurePath(filename).suffix[1:].upper() or "未知格式"


def model_metadata(model_id: int, filename: str, triangle_count: int | None) -> dict:
    base = f"/api/asset-models/{model_id}"
    return {
        "filename": filename,
        "format": model_format(filename),
        "triangle_count": triangle_count,
        "thumbnail_url": f"{base}/thumbnail" if triangle_count else None,
        "preview_url": f"{base}/preview" if triangle_count else None,
        "download_url": f"{base}/download",
    }


def attach_model_previews(conn: sqlite3.Connection, assets: list[dict]) -> None:
    if not assets:
        return
    asset_ids = [asset["asset_id"] for asset in assets]
    placeholders = ",".join("?" for _ in asset_ids)
    rows = conn.execute(
        f"SELECT asset_id, id, filename, triangle_count FROM asset_models WHERE asset_id IN ({placeholders})",
        asset_ids,
    )
    models = {asset_id: model_metadata(model_id, name, count) for asset_id, model_id, name, count in rows}
    for asset in assets:
        asset["model_preview"] = models.get(asset["asset_id"])
