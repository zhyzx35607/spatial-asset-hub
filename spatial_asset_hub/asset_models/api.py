"""上传时生成预览；替换后为新版本分配独立的图片地址。"""

import sqlite3
from pathlib import PureWindowsPath
from urllib.parse import quote

from fastapi import Depends, HTTPException, Response, UploadFile

from . import _spatial_metadata, model_format, model_metadata
from .geometry import build_preview

MAX_MODEL_BYTES = 10 * 1024 * 1024


def register_asset_model_routes(app, get_db, auth) -> None:
    reader = Depends(auth.require_roles("admin", "manager", "requester", "auditor"))

    @app.put("/api/assets/{asset_id:path}/model", tags=["Assets"])
    def upload_model(
        asset_id: str,
        file: UploadFile,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager")),
    ) -> dict:
        if not conn.execute("SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)).fetchone():
            raise HTTPException(404, "资产不存在。")
        filename = PureWindowsPath(file.filename or "").name.strip()
        if not filename or filename == ".." or len(filename) > 255 or not filename.isprintable():
            raise HTTPException(422, "请使用有效的模型文件名。")
        data = file.file.read(MAX_MODEL_BYTES + 1)
        if not data:
            raise HTTPException(422, "模型文件不能为空。")
        if len(data) > MAX_MODEL_BYTES:
            raise HTTPException(413, "模型文件不能超过 10 MiB。")

        preview = None
        if model_format(filename) in {"OBJ", "STL"}:
            try:
                preview = build_preview(filename, data)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        count = preview.triangle_count if preview else None
        cursor = conn.execute(
            """INSERT OR REPLACE INTO asset_models
               (asset_id, filename, triangle_count, thumbnail_png, preview_png,
                spatial_metadata_json, original)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (asset_id, filename, count, preview.thumbnail_png if preview else None,
             preview.preview_png if preview else None,
             _spatial_metadata(preview) if preview else None, data),
        )
        conn.commit()
        spatial_data = {
            "dimensions": preview.dimensions,
            "box_corners": preview.box_corners,
        } if preview else None
        return model_metadata(cursor.lastrowid, filename, count, spatial_data)

    @app.get("/api/asset-models/{model_id}/thumbnail", tags=["Assets"])
    def thumbnail(model_id: int, conn: sqlite3.Connection = Depends(get_db)) -> Response:
        row = conn.execute("SELECT thumbnail_png FROM asset_models WHERE id = ?", (model_id,)).fetchone()
        if not row or not row[0]:
            raise HTTPException(404, "没有可用的模型缩略图。")
        return Response(row[0], media_type="image/png", headers={"Cache-Control": "max-age=3600"})

    @app.get("/api/asset-models/{model_id}/preview", tags=["Assets"], dependencies=[reader])
    def preview_image(model_id: int, conn: sqlite3.Connection = Depends(get_db)) -> Response:
        row = conn.execute("SELECT preview_png FROM asset_models WHERE id = ?", (model_id,)).fetchone()
        if not row or not row[0]:
            raise HTTPException(404, "没有可用的模型预览。")
        return Response(row[0], media_type="image/png", headers={"Cache-Control": "private, no-store"})

    @app.get("/api/asset-models/{model_id}/download", tags=["Assets"], dependencies=[reader])
    def download_model(model_id: int, conn: sqlite3.Connection = Depends(get_db)) -> Response:
        row = conn.execute("SELECT filename, original FROM asset_models WHERE id = ?", (model_id,)).fetchone()
        if not row:
            raise HTTPException(404, "模型文件不存在。")
        return Response(row[1], media_type="application/octet-stream", headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(row[0], safe='')}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        })
