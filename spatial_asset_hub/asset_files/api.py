"""Upload, download, and batch-export original asset files."""

from __future__ import annotations

import csv
import hashlib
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


class AssetInventoryExportRequest(BaseModel):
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


def _safe_archive_component(value: str, fallback: str) -> str:
    cleaned = "".join(
        character
        for character in value
        if character.isprintable()
        and character not in "/\\:"
        and unicodedata.category(character) not in {"Cc", "Cf"}
    ).strip(" .")
    return cleaned[:160].rstrip(" .") or fallback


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


def _safe_csv_cell(value: str) -> str:
    if value[:1] in {"\t", "\r", "\n"} or value.lstrip(" \t\r\n")[:1] in {
        "=",
        "+",
        "-",
        "@",
    }:
        return "'" + value
    return value


def register_asset_original_file_routes(app, get_db, auth) -> None:
    @app.get("/api/assets/type-inventory", tags=["Asset files"])
    def asset_file_type_inventory(
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> dict[str, list[dict[str, str]]]:
        original_rows = conn.execute(
            """SELECT f.asset_id, a.name AS asset_name, f.file_name
               FROM asset_original_files AS f
               JOIN room_assets AS a ON a.asset_id = f.asset_id
               ORDER BY f.asset_id ASC"""
        ).fetchall()
        model_rows = conn.execute(
            """SELECT m.id AS model_id, a.asset_id, a.name AS asset_name,
                      m.filename AS file_name
               FROM asset_models AS m
               JOIN room_assets AS a ON a.asset_id = m.asset_id
               ORDER BY a.asset_id ASC"""
        ).fetchall()

        files = []
        for row in original_rows:
            filename = str(row["file_name"])
            files.append(
                {
                    "asset_id": str(row["asset_id"]),
                    "asset_name": str(row["asset_name"] or ""),
                    "file_name": filename,
                    "file_type": PurePosixPath(filename).suffix.lower().lstrip(".") or "无扩展名",
                    "path": f"/api/assets/{quote(str(row['asset_id']), safe='')}/original-file",
                    "category": "原文件",
                }
            )
        for row in model_rows:
            filename = str(row["file_name"])
            files.append(
                {
                    "asset_id": str(row["asset_id"]),
                    "asset_name": str(row["asset_name"] or ""),
                    "file_name": filename,
                    "file_type": PurePosixPath(filename).suffix.lower().lstrip(".") or "无扩展名",
                    "path": f"/api/asset-models/{int(row['model_id'])}/download",
                    "category": "三维模型",
                }
            )
        return {"files": files}

    @app.post("/api/assets/inventory/export.csv", tags=["Asset files"])
    def export_asset_inventory_csv(
        request: AssetInventoryExportRequest,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> Response:
        requested_ids = list(dict.fromkeys(_safe_asset_id(asset_id) for asset_id in request.asset_ids))
        rows = []
        if requested_ids:
            placeholders = ",".join("?" for _ in requested_ids)
            rows = conn.execute(
                f"""SELECT a.asset_id, a.name, m.filename,
                           length(m.original) AS file_size_bytes, m.triangle_count
                    FROM room_assets AS a
                    LEFT JOIN asset_models AS m ON m.asset_id = a.asset_id
                    WHERE a.asset_id IN ({placeholders})""",
                requested_ids,
            ).fetchall()

        records = {str(row["asset_id"]): row for row in rows}
        output = io.StringIO(newline="")
        writer = csv.writer(output, lineterminator="\r\n")
        writer.writerow(
            [
                "资产编号",
                "资产名称",
                "文件名",
                "文件格式",
                "文件大小（字节）",
                "当前预览状态",
            ]
        )
        for asset_id in requested_ids:
            row = records.get(asset_id)
            if row is None:
                continue
            filename = str(row["filename"] or "")
            has_model = row["filename"] is not None
            writer.writerow(
                [
                    _safe_csv_cell(str(row["asset_id"] or "")),
                    _safe_csv_cell(str(row["name"] or "")),
                    _safe_csv_cell(filename),
                    _safe_csv_cell(
                        PurePosixPath(filename).suffix.upper().lstrip(".") or "未知格式"
                    )
                    if has_model
                    else "",
                    row["file_size_bytes"] if has_model else "",
                    "可预览" if row["triangle_count"] else "不可预览" if has_model else "无模型",
                ]
            )

        return Response(
            content="\ufeff" + output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": _attachment_header("资产清单.csv"),
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/assets/duplicate-review", tags=["Asset files"])
    def review_duplicate_original_files(
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> dict[str, list[dict[str, object]]]:
        rows = conn.execute(
            """SELECT a.asset_id, f.file_name, f.file_data
               FROM room_assets AS a
               JOIN asset_original_files AS f ON f.asset_id = a.asset_id
               WHERE f.file_data IS NOT NULL
               ORDER BY a.asset_id ASC"""
        )
        groups_by_content: dict[tuple[str, int], dict[str, object]] = {}
        for row in rows:
            file_data = bytes(row["file_data"])
            size_bytes = len(file_data)
            sha256 = hashlib.sha256(file_data).hexdigest()
            group_key = (sha256, size_bytes)
            group = groups_by_content.setdefault(
                group_key,
                {
                    "sha256": sha256,
                    "size_bytes": size_bytes,
                    "match_basis": "sha256+size",
                    "files": [],
                },
            )
            group["files"].append(
                {
                    "asset_id": str(row["asset_id"]),
                    "file_name": str(row["file_name"]),
                    "path": f"/api/assets/{quote(str(row['asset_id']), safe='')}/original-file",
                }
            )

        duplicate_groups = [
            group for group in groups_by_content.values() if len(group["files"]) > 1
        ]
        duplicate_groups.sort(key=lambda group: (group["sha256"], group["size_bytes"]))
        return {"groups": duplicate_groups}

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

    @app.post("/api/assets/selected-bundle", tags=["Asset files"])
    def download_selected_asset_bundle(
        request: BatchDownloadRequest,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> Response:
        if not request.asset_ids:
            raise HTTPException(400, "请至少选择一项资产。")

        requested_ids = list(dict.fromkeys(_safe_asset_id(asset_id) for asset_id in request.asset_ids))
        placeholders = ",".join("?" for _ in requested_ids)
        rows = conn.execute(
            f"""SELECT a.asset_id, a.name,
                       f.asset_id AS original_file_asset_id,
                       f.file_name AS original_file_name,
                       f.file_data AS original_file_data,
                       m.preview_png AS model_preview_png
                FROM room_assets AS a
                LEFT JOIN asset_original_files AS f ON f.asset_id = a.asset_id
                LEFT JOIN asset_models AS m ON m.asset_id = a.asset_id
                WHERE a.asset_id IN ({placeholders})""",
            requested_ids,
        ).fetchall()
        records = {str(row["asset_id"]): row for row in rows}

        archive_buffer = io.BytesIO()
        exported_ids = []
        missing_asset_ids = []
        missing_preview_asset_ids = []
        with ZipFile(archive_buffer, "w", compression=ZIP_DEFLATED) as archive:
            for asset_id in requested_ids:
                row = records.get(asset_id)
                if row is None or row["original_file_asset_id"] is None or row["original_file_data"] is None:
                    missing_asset_ids.append(asset_id)
                    continue

                asset_component = _safe_archive_component(asset_id, "资产")
                name_component = _safe_archive_component(str(row["name"] or ""), "未命名资产")
                asset_folder = f"资源/{len(exported_ids) + 1:04d}-{name_component}-{asset_component}"
                filename = _safe_filename(str(row["original_file_name"] or ""))
                archive.writestr(
                    f"{asset_folder}/原文件/{filename}",
                    bytes(row["original_file_data"]),
                )

                preview_png = bytes(row["model_preview_png"] or b"")
                if not preview_png:
                    try:
                        preview_png = build_image_thumbnail(bytes(row["original_file_data"]))
                    except ValueError:
                        preview_png = b""
                if preview_png:
                    archive.writestr(f"{asset_folder}/预览图/预览.png", preview_png)
                else:
                    missing_preview_asset_ids.append(asset_id)
                exported_ids.append(asset_id)

        return Response(
            content=archive_buffer.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": _attachment_header("asset-selected-bundle.zip"),
                "X-Exported-Count": str(len(exported_ids)),
                "X-Missing-Asset-Ids": ",".join(
                    quote(asset_id, safe="-._~") for asset_id in missing_asset_ids
                ),
                "X-Missing-Preview-Asset-Ids": ",".join(
                    quote(asset_id, safe="-._~") for asset_id in missing_preview_asset_ids
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    @app.post("/api/assets/handoff-pack", tags=["Asset files"])
    def download_asset_handoff_pack(
        request: BatchDownloadRequest,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> Response:
        if not request.asset_ids:
            raise HTTPException(400, "请至少选择一项资产。")

        requested_ids = list(dict.fromkeys(_safe_asset_id(asset_id) for asset_id in request.asset_ids))
        placeholders = ",".join("?" for _ in requested_ids)
        rows = conn.execute(
            f"""SELECT a.asset_id, a.name, a.asset_type, a.serial_number, a.tags,
                       r.room_code, r.room_name,
                       f.asset_id AS original_file_asset_id,
                       f.file_name AS original_file_name,
                       f.content_type AS original_content_type,
                       f.file_data AS original_file_data,
                       m.id AS model_id, m.filename AS model_file_name,
                       m.original AS model_file_data
                FROM room_assets AS a
                LEFT JOIN rooms AS r ON r.id = a.assigned_room_id
                LEFT JOIN asset_original_files AS f ON f.asset_id = a.asset_id
                LEFT JOIN asset_models AS m ON m.asset_id = a.asset_id
                WHERE a.asset_id IN ({placeholders})""",
            requested_ids,
        ).fetchall()
        records = {str(row["asset_id"]): row for row in rows}

        archive_buffer = io.BytesIO()
        exported_count = 0
        missing_count = 0
        missing_asset_ids = []
        with ZipFile(archive_buffer, "w", compression=ZIP_DEFLATED) as archive:
            report_buffer = io.StringIO(newline="")
            report = csv.writer(report_buffer)
            report.writerow(
                [
                    "资产编号",
                    "资产名称",
                    "资产类型",
                    "序列号",
                    "标签",
                    "房间",
                    "文件类别",
                    "原文件名",
                    "归档相对路径",
                    "文件媒体类型/格式",
                    "状态",
                ]
            )

            for asset_id in requested_ids:
                row = records.get(asset_id)
                if row is None:
                    asset_name = asset_type = serial_number = tags = room = ""
                else:
                    asset_name = str(row["name"] or "")
                    asset_type = str(row["asset_type"] or "")
                    serial_number = str(row["serial_number"] or "")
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
                    room = (
                        f"{row['room_code']} · {row['room_name']}"
                        if row["room_code"] and row["room_name"]
                        else str(row["room_code"] or row["room_name"] or "未分配")
                    )

                files = (
                    (
                        "原文件",
                        "original_file_asset_id",
                        "original_file_name",
                        "original_file_data",
                        "original_content_type",
                    ),
                    ("三维模型", "model_id", "model_file_name", "model_file_data", None),
                )
                asset_has_missing_file = False
                for category, present_column, filename_column, data_column, content_type_column in files:
                    archive_path = ""
                    media_type = ""
                    if row is None:
                        filename = ""
                        status = "资产不存在，无法归档"
                        missing_count += 1
                        asset_has_missing_file = True
                    else:
                        present = row[present_column] is not None
                        filename = str(row[filename_column] or "") if present else ""
                        file_data = row[data_column] if present else None
                        if not present:
                            status = "原文件未上传" if category == "原文件" else "三维模型未上传"
                            missing_count += 1
                            asset_has_missing_file = True
                        elif file_data is None:
                            status = "原文件数据缺失" if category == "原文件" else "三维模型原文件缺失"
                            missing_count += 1
                            asset_has_missing_file = True
                        else:
                            exported_count += 1
                            asset_component = _safe_archive_component(asset_id, "资产")
                            name_component = _safe_archive_component(asset_name, "未命名资产")
                            filename_component = _safe_archive_component(_safe_filename(filename), "原文件")
                            archive_folder = f"{exported_count:04d}-{asset_component}-{name_component}"
                            category_component = "原文件" if category == "原文件" else "三维模型"
                            archive_path = f"资源/{archive_folder}/{category_component}-{filename_component}"
                            archive.writestr(archive_path, bytes(file_data))
                            if content_type_column is not None:
                                media_type = str(row[content_type_column] or "application/octet-stream")
                            else:
                                suffix = PurePosixPath(filename_component).suffix.lstrip(".")
                                media_type = suffix.upper() or "未知格式"
                            status = "已归档"

                    report.writerow(
                        [
                            asset_id,
                            asset_name,
                            asset_type,
                            serial_number,
                            tags,
                            room,
                            category,
                            filename,
                            archive_path,
                            media_type,
                            status,
                        ]
                    )
                if asset_has_missing_file:
                    missing_asset_ids.append(asset_id)

            archive.writestr("清单.csv", "\ufeff" + report_buffer.getvalue())

        return Response(
            content=archive_buffer.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": _attachment_header("asset-handoff-pack.zip"),
                "X-Exported-Count": str(exported_count),
                "X-Missing-Count": str(missing_count),
                "X-Missing-Asset-Ids": ",".join(
                    quote(asset_id, safe="-._~") for asset_id in missing_asset_ids
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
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
