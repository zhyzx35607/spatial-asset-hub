"""上传时生成预览；替换后为新版本分配独立的图片地址。"""

import sqlite3
import json
import os
import unicodedata
from io import BytesIO
from pathlib import Path, PureWindowsPath
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import Depends, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from . import _spatial_metadata, model_format, model_metadata
from .geometry import build_preview
from .gltf_dependencies import inspect_gltf_dependencies

MAX_MODEL_BYTES = 10 * 1024 * 1024


class RoomModelBatchDownloadRequest(BaseModel):
    asset_ids: list[str] = Field(max_length=1000)


def _limit_utf8(value: str, max_bytes: int) -> str:
    return value.encode("utf-8")[:max_bytes].decode("utf-8", "ignore")


def _safe_archive_component(value: str, fallback: str, max_bytes: int) -> str:
    cleaned = "".join(
        character
        for character in value
        if character.isprintable() and character not in "/\\:"
        and unicodedata.category(character) not in {"Cc", "Cf"}
    ).strip(" .")
    return _limit_utf8(cleaned, max_bytes).strip(" .") or fallback


def _safe_model_filename(filename: str) -> str:
    basename = PureWindowsPath(filename.replace("/", "\\")).name
    cleaned = _safe_archive_component(basename, "model", 128)
    suffix = PureWindowsPath(cleaned).suffix
    suffix = _limit_utf8(suffix, 32)
    stem = cleaned[: -len(PureWindowsPath(cleaned).suffix)] if PureWindowsPath(cleaned).suffix else cleaned
    stem = _limit_utf8(stem, 128 - len(suffix.encode("utf-8"))).strip(" .")
    return f"{stem or 'model'}{suffix}"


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

    @app.get("/api/asset-models/{model_id}/dependencies", tags=["Assets"], dependencies=[reader])
    def model_dependencies(
        model_id: int,
        response: Response,
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict:
        row = conn.execute("SELECT filename, original FROM asset_models WHERE id = ?", (model_id,)).fetchone()
        if not row:
            raise HTTPException(404, "模型文件不存在。")
        files_root = Path(
            os.environ.get("SPATIAL_HUB_MODEL_FILES_ROOT")
            or Path(app.state.db_path).parent / "model-files"
        )
        try:
            result = inspect_gltf_dependencies(model_id, row[0], row[1], files_root)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        response.headers["Cache-Control"] = "private, no-store"
        return result

    @app.post("/api/rooms/{room_id}/model-files/batch-download", tags=["Assets"])
    def download_room_models_batch(
        room_id: int,
        request: RoomModelBatchDownloadRequest,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> Response:
        if conn.execute("SELECT 1 FROM rooms WHERE id = ?", (room_id,)).fetchone() is None:
            raise HTTPException(404, "房间不存在。")
        if not request.asset_ids:
            raise HTTPException(400, "请至少选择一项资产。")

        requested_ids = list(dict.fromkeys(asset_id.strip() for asset_id in request.asset_ids))
        if any(not asset_id or len(asset_id) > 100 for asset_id in requested_ids):
            raise HTTPException(400, "资产编号格式无效。")
        placeholders = ",".join("?" for _ in requested_ids)

        rows = conn.execute(
            f"""SELECT a.asset_id, a.name, m.id AS model_id, m.filename, m.original
               FROM room_assets AS a
               LEFT JOIN asset_models AS m ON m.asset_id = a.asset_id
               WHERE a.assigned_room_id = ? AND a.asset_id IN ({placeholders})
               ORDER BY a.asset_id""",
            [room_id, *requested_ids],
        ).fetchall()
        found_ids = {str(row["asset_id"]) for row in rows}
        if found_ids != set(requested_ids):
            raise HTTPException(400, "所选资产不存在或当前未关联到该房间。")
        exported = [row for row in rows if row["model_id"] is not None and row["original"] is not None]
        if not exported:
            raise HTTPException(404, "所选资产没有可下载的模型原文件。")

        archive_buffer = BytesIO()
        manifest = []
        with ZipFile(archive_buffer, "w", compression=ZIP_DEFLATED) as archive:
            export_names = {}
            for index, row in enumerate(exported, start=1):
                asset_id = str(row["asset_id"])
                archive_name = "-".join(
                    (
                        f"{index:04d}",
                        _safe_archive_component(asset_id, "asset", 48),
                        _safe_archive_component(str(row["name"] or ""), "未命名资产", 48),
                        _safe_model_filename(str(row["filename"] or "")),
                    )
                )
                export_names[asset_id] = archive_name
                archive.writestr(archive_name, bytes(row["original"]))

            for row in rows:
                asset_id = str(row["asset_id"])
                if asset_id in export_names:
                    status = "已导出"
                elif row["model_id"] is None:
                    status = "模型不存在"
                else:
                    status = "模型原文件缺失"
                manifest.append(
                    {
                        "asset_id": asset_id,
                        "asset_name": str(row["name"] or ""),
                        "archive_filename": export_names.get(asset_id),
                        "status": status,
                    }
                )

            archive.writestr(
                "导出说明.json",
                json.dumps(
                    {"room_id": room_id, "assets": manifest},
                    ensure_ascii=False,
                    indent=2,
                ).encode("utf-8"),
            )

        archive_filename = f"room-{room_id}-model-files.zip"
        return Response(
            content=archive_buffer.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(archive_filename, safe='')}",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )
