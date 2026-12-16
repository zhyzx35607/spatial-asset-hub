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


def _package_component(value: str) -> str:
    """Encode a path component so it is safe to extract on common platforms."""
    encoded = quote(value, safe="-_~").replace(".", "%2E")
    return encoded or "_"


def _package_filename(filename: str | None) -> str:
    filename = _safe_filename(filename)
    cleaned = "".join("_" if character in '<>:"|?*' else character for character in filename)
    cleaned = cleaned.rstrip(" .")
    if not cleaned:
        return "原文件"
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$", cleaned, re.IGNORECASE):
        cleaned = f"_{cleaned}"
    return cleaned


def register_asset_original_file_routes(app, get_db, auth) -> None:
    @app.post(
        "/api/assets/selected-package",
        tags=["Asset files"],
    )
    def download_selected_package(
        request: BatchDownloadRequest,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> Response:
        if not request.asset_ids:
            raise HTTPException(400, "请至少选择一项资产。")

        requested_ids = list(
            dict.fromkeys(_safe_asset_id(asset_id) for asset_id in request.asset_ids)
        )
        placeholders = ",".join("?" for _ in requested_ids)
        rows = conn.execute(
            f"""SELECT a.asset_id, a.name, a.asset_type,
                       f.file_name AS original_file_name,
                       f.content_type AS original_content_type,
                       f.file_data AS original_file_data,
                       m.filename AS model_file_name,
                       m.original AS model_file_data
                FROM room_assets AS a
                LEFT JOIN asset_original_files AS f ON f.asset_id = a.asset_id
                LEFT JOIN asset_models AS m ON m.asset_id = a.asset_id
                WHERE a.asset_id IN ({placeholders})""",
            requested_ids,
        ).fetchall()
        records = {str(row["asset_id"]): row for row in rows}

        missing_assets: list[dict[str, str]] = []
        missing_files: list[dict[str, str]] = []
        for asset_id in requested_ids:
            row = records.get(asset_id)
            if row is None:
                missing_assets.append(
                    {
                        "asset_id": asset_id,
                        "error": f"资产 {asset_id} 不存在。",
                    }
                )
                continue
            asset_name = str(row["name"])
            if row["original_file_data"] is None:
                missing_files.append(
                    {
                        "asset_id": asset_id,
                        "asset_name": asset_name,
                        "file_type": "原文件",
                        "error": f"资产“{asset_name}”（{asset_id}）尚未登记原文件。",
                    }
                )
            if row["model_file_name"] is not None and row["model_file_data"] is None:
                missing_files.append(
                    {
                        "asset_id": asset_id,
                        "asset_name": asset_name,
                        "file_name": _safe_filename(str(row["model_file_name"])),
                        "file_type": "关联模型",
                        "error": f"资产“{asset_name}”（{asset_id}）的关联模型缺少文件内容。",
                    }
                )

        if missing_assets or missing_files:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "部分选中资产或关联文件缺失，无法生成离线交付包。",
                    "missing_assets": missing_assets,
                    "missing_files": missing_files,
                },
            )

        manifest_assets: list[dict[str, object]] = []
        archive_buffer = io.BytesIO()
        with ZipFile(archive_buffer, "w", compression=ZIP_DEFLATED) as archive:
            for asset_id in requested_ids:
                row = records[asset_id]
                asset_path = f"assets/asset-{_package_component(asset_id)}"
                manifest_files: list[dict[str, object]] = []

                original_name = _package_filename(str(row["original_file_name"]))
                original_path = f"{asset_path}/原文件/{original_name}"
                original_data = bytes(row["original_file_data"])
                archive.writestr(original_path, original_data)
                manifest_files.append(
                    {
                        "文件类型": "原文件",
                        "文件名": _safe_filename(str(row["original_file_name"])),
                        "包内相对路径": original_path,
                        "媒体类型": _safe_content_type(str(row["original_content_type"])),
                        "字节数": len(original_data),
                    }
                )

                if row["model_file_name"] is not None:
                    model_name = _package_filename(str(row["model_file_name"]))
                    model_path = f"{asset_path}/关联文件/{model_name}"
                    model_data = bytes(row["model_file_data"])
                    archive.writestr(model_path, model_data)
                    manifest_files.append(
                        {
                            "文件类型": "关联模型",
                            "文件名": _safe_filename(str(row["model_file_name"])),
                            "包内相对路径": model_path,
                            "媒体类型": "application/octet-stream",
                            "字节数": len(model_data),
                        }
                    )

                manifest_assets.append(
                    {
                        "资产编号": asset_id,
                        "名称": str(row["name"]),
                        "资产类型": str(row["asset_type"]),
                        "文件列表": manifest_files,
                    }
                )

            manifest = {
                "格式版本": 1,
                "资产列表": manifest_assets,
            }
            archive.writestr(
                "资产清单.json",
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            )

        return Response(
            content=archive_buffer.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": _attachment_header("asset-selected-package.zip"),
                "X-Content-Type-Options": "nosniff",
            },
        )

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
            f"""SELECT a.asset_id, f.file_name, f.content_type, f.file_data
                FROM room_assets AS a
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
            report.writerow(["资产编号", "导出结果"])
            exported_names: dict[str, str] = {}
            for index, (asset_id, row) in enumerate(exported, start=1):
                filename = _safe_filename(str(row["file_name"]))
                archive_name = f"{index:04d}-{asset_id}-{filename}"
                exported_names[asset_id] = archive_name
                archive.writestr(archive_name, bytes(row["file_data"]))
            for asset_id in requested_ids:
                if asset_id in exported_names:
                    result = f"已导出：{exported_names[asset_id]}"
                elif asset_id not in records:
                    result = "资产不存在"
                else:
                    result = "尚未上传原文件"
                report.writerow([asset_id, result])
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
        conn.execute(
            """INSERT INTO asset_original_files (asset_id, file_name, content_type, file_data)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(asset_id) DO UPDATE SET
                   file_name = excluded.file_name,
                   content_type = excluded.content_type,
                   file_data = excluded.file_data""",
            (asset_id, file_name, content_type, file_data),
        )
        return {"asset_id": asset_id, "file_name": file_name, "size": len(file_data)}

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
