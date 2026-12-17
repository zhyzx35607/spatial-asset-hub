"""Upload, download, and batch-export original asset files."""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import unicodedata
from pathlib import PurePosixPath
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import IMAGE_CONTENT_TYPES, build_image_thumbnail, image_content_type

MAX_FILE_SIZE = 50 * 1024 * 1024


class BatchDownloadRequest(BaseModel):
    asset_ids: list[str] = Field(max_length=1000)


def _safe_asset_id(asset_id: str) -> str:
    asset_id = asset_id.strip()
    if (
        not asset_id
        or len(asset_id) > 100
        or asset_id in {".", ".."}
        or "/" in asset_id
        or "\\" in asset_id
        or any(unicodedata.category(character) in {"Cc", "Cf"} for character in asset_id)
    ):
        raise HTTPException(400, "资产编号格式无效。")
    return asset_id


def _safe_filename(filename: str | None) -> str:
    basename = PurePosixPath((filename or "").replace("\\", "/")).name
    cleaned = "".join(
        character
        for character in basename
        if unicodedata.category(character) not in {"Cc", "Cf"}
    ).strip(" .")
    if cleaned in {"", ".", ".."}:
        return "原文件"
    return cleaned[:255]


def _safe_content_type(content_type: str | None) -> str:
    value = (content_type or "application/octet-stream").strip()
    if "\r" in value or "\n" in value:
        return "application/octet-stream"
    mime = value.split(";", 1)[0].strip()
    if not re.fullmatch(r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+", mime):
        return "application/octet-stream"
    return value[:255]


def _attachment_header(filename: str) -> str:
    return f"attachment; filename*=UTF-8''{quote(filename, safe='')}"


def register_asset_original_file_routes(app, get_db, auth) -> None:
    @app.post(
        "/api/assets/original-files/batch-download",
        tags=["Asset files"],
    )
    def download_original_files_batch(
        request: BatchDownloadRequest,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> Response:
        if not request.asset_ids:
            raise HTTPException(400, "请至少选择一项资产。")

        requested_ids = list(dict.fromkeys(_safe_asset_id(asset_id) for asset_id in request.asset_ids))
        placeholders = ",".join("?" for _ in requested_ids)
        rows = conn.execute(
            f"""SELECT a.asset_id, a.name, a.tags,
                       r.room_code, r.room_name,
                       f.file_name, f.content_type, f.file_data
                FROM room_assets AS a
                LEFT JOIN rooms AS r ON r.id = a.assigned_room_id
                LEFT JOIN asset_original_files AS f ON f.asset_id = a.asset_id
                WHERE a.asset_id IN ({placeholders})""",
            requested_ids,
        ).fetchall()
        records = {str(row["asset_id"]): row for row in rows}
        exported = [
            (asset_id, records[asset_id])
            for asset_id in requested_ids
            if asset_id in records and records[asset_id]["file_data"] is not None
        ]
        missing_ids = [
            asset_id
            for asset_id in requested_ids
            if asset_id not in records or records[asset_id]["file_data"] is None
        ]

        archive_buffer = io.BytesIO()
        with ZipFile(archive_buffer, "w", compression=ZIP_DEFLATED) as archive:
            report_buffer = io.StringIO(newline="")
            report = csv.writer(report_buffer)
            report.writerow(
                [
                    "资产编号",
                    "资产名称",
                    "标签",
                    "来源/房间",
                    "详情链接",
                    "归档文件名",
                    "导出状态",
                ]
            )
            exported_names: dict[str, str] = {}
            for index, (asset_id, row) in enumerate(exported, start=1):
                filename = _safe_filename(str(row["file_name"]))
                archive_name = f"{index:04d}-{asset_id}-{filename}"
                exported_names[asset_id] = archive_name
                archive.writestr(archive_name, bytes(row["file_data"]))
            for asset_id in requested_ids:
                row = records.get(asset_id)
                if asset_id in exported_names:
                    status = "已导出"
                elif asset_id not in records:
                    status = "资产不存在"
                else:
                    status = "尚未上传原文件"

                if row is None:
                    name = ""
                    tags = ""
                    source_room = ""
                else:
                    name = str(row["name"] or "")
                    try:
                        parsed_tags = json.loads(str(row["tags"] or "[]"))
                    except (TypeError, ValueError):
                        parsed_tags = []
                    if isinstance(parsed_tags, str):
                        parsed_tags = [parsed_tags]
                    if not isinstance(parsed_tags, list):
                        parsed_tags = []
                    tags = "、".join(
                        tag.strip()
                        for tag in parsed_tags
                        if isinstance(tag, str) and tag.strip()
                    )
                    source_room = (
                        f"{row['room_code']} · {row['room_name']}"
                        if row["room_code"] and row["room_name"]
                        else str(row["room_code"] or row["room_name"] or "未分配")
                    )

                report.writerow(
                    [
                        asset_id,
                        name,
                        tags,
                        source_room,
                        f"/assets/{quote(asset_id, safe='')}",
                        exported_names.get(asset_id, ""),
                        status,
                    ]
                )
            archive.writestr("导出说明.csv", "\ufeff" + report_buffer.getvalue())

        headers = {
            "Content-Disposition": _attachment_header("asset-original-files.zip"),
            "X-Exported-Count": str(len(exported)),
            "X-Missing-Asset-Ids": ",".join(quote(asset_id, safe="-._~") for asset_id in missing_ids),
            "X-Content-Type-Options": "nosniff",
        }
        return Response(
            content=archive_buffer.getvalue(),
            media_type="application/zip",
            headers=headers,
        )

    @app.put("/api/assets/{asset_id:path}/original-file", tags=["Asset files"])
    async def upload_original_file(
        asset_id: str,
        file: UploadFile = File(...),
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager")),
    ) -> dict[str, object]:
        asset_id = _safe_asset_id(asset_id)
        if conn.execute(
            "SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)
        ).fetchone() is None:
            raise HTTPException(404, f"资产 {asset_id} 不存在。")

        file_name = _safe_filename(file.filename)
        content_type = _safe_content_type(file.content_type)
        file_data = await file.read(MAX_FILE_SIZE + 1)
        if len(file_data) > MAX_FILE_SIZE:
            raise HTTPException(413, "单个原文件不能超过 50 MiB。")
        detected_content_type = image_content_type(file_data)
        if detected_content_type is not None:
            content_type = detected_content_type
        elif content_type.split(";", 1)[0].strip().lower() in IMAGE_CONTENT_TYPES.values():
            content_type = "application/octet-stream"
        conn.execute(
            """INSERT INTO asset_original_files (asset_id, file_name, content_type, file_data)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(asset_id) DO UPDATE SET
                   file_name = excluded.file_name,
                   content_type = excluded.content_type,
                   file_data = excluded.file_data""",
            (asset_id, file_name, content_type, file_data),
        )
        conn.commit()
        return {"asset_id": asset_id, "file_name": file_name, "size": len(file_data)}

    @app.get("/api/assets/{asset_id:path}/original-file/thumbnail", tags=["Asset files"])
    def original_file_thumbnail(
        asset_id: str,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> Response:
        asset_id = _safe_asset_id(asset_id)
        headers = {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        }
        row = conn.execute(
            """SELECT f.file_data
               FROM room_assets AS a
               JOIN asset_original_files AS f ON f.asset_id = a.asset_id
               WHERE a.asset_id = ?""",
            (asset_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "资产原文件不存在。", headers=headers)
        try:
            thumbnail = build_image_thumbnail(bytes(row["file_data"]))
        except ValueError as exc:
            raise HTTPException(404, str(exc), headers=headers) from exc
        return Response(
            content=thumbnail,
            media_type="image/png",
            headers=headers,
        )

    @app.get("/api/assets/{asset_id:path}/original-file", tags=["Asset files"])
    def download_original_file(
        asset_id: str,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> Response:
        asset_id = _safe_asset_id(asset_id)
        row = conn.execute(
            """SELECT f.file_name, f.content_type, f.file_data
               FROM room_assets AS a
               JOIN asset_original_files AS f ON f.asset_id = a.asset_id
               WHERE a.asset_id = ?""",
            (asset_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "资产原文件不存在。")
        file_name = _safe_filename(str(row["file_name"]))
        return Response(
            content=bytes(row["file_data"]),
            media_type=_safe_content_type(str(row["content_type"])),
            headers={
                "Content-Disposition": _attachment_header(file_name),
                "X-Content-Type-Options": "nosniff",
            },
        )
