"""上传时生成预览；替换后为新版本分配独立的图片地址。"""

import sqlite3
import json
import mimetypes
import os
import stat
import unicodedata
from contextlib import ExitStack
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
MAX_GLTF_PREVIEW_RESOURCE_BYTES = 32 * 1024 * 1024
MAX_GLTF_PREVIEW_TOTAL_BYTES = 100 * 1024 * 1024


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


def _model_files_root(app) -> Path:
    return Path(
        os.environ.get("SPATIAL_HUB_MODEL_FILES_ROOT")
        or Path(app.state.db_path).parent / "model-files"
    )


def _read_model_dependency(
    files_root: Path,
    model_id: int,
    relative_path: str,
    max_bytes: int | None = None,
) -> bytes:
    files_directory = files_root.resolve(strict=True)
    model_directory = files_directory / str(model_id)
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as resources:
        root_descriptor = os.open(files_directory, directory_flags)
        resources.callback(os.close, root_descriptor)
        directory_descriptor = os.open(
            str(model_id), directory_flags, dir_fd=root_descriptor
        )
        resources.callback(os.close, directory_descriptor)
        dependency = (model_directory / relative_path).resolve(strict=True)
        dependency_path = dependency.relative_to(model_directory)
        for component in dependency_path.parts[:-1]:
            directory_descriptor = os.open(
                component, directory_flags, dir_fd=directory_descriptor
            )
            resources.callback(os.close, directory_descriptor)
        descriptor = os.open(
            dependency_path.name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=directory_descriptor,
        )
        with os.fdopen(descriptor, "rb") as dependency_file:
            metadata = os.fstat(dependency_file.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                raise ValueError("依赖文件不安全。")
            if max_bytes is not None and metadata.st_size > max_bytes:
                raise ValueError("依赖文件超过预览大小限制。")
            content = dependency_file.read(max_bytes + 1 if max_bytes is not None else -1)
            if max_bytes is not None and len(content) > max_bytes:
                raise ValueError("依赖文件超过预览大小限制。")
            return content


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
        files_root = _model_files_root(app)
        try:
            result = inspect_gltf_dependencies(model_id, row[0], row[1], files_root)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        response.headers["Cache-Control"] = "private, no-store"
        return result

    @app.get(
        "/api/asset-models/{model_id}/gltf/{path:path}",
        tags=["Assets"],
        dependencies=[reader],
    )
    def gltf_preview_resource(
        model_id: int, path: str, conn: sqlite3.Connection = Depends(get_db)
    ) -> Response:
        row = conn.execute(
            "SELECT filename, original FROM asset_models WHERE id = ?", (model_id,)
        ).fetchone()
        if not row or model_format(row[0]).casefold() != "gltf":
            raise HTTPException(404, "glTF 模型文件不存在。")

        files_root = _model_files_root(app)
        try:
            dependencies = inspect_gltf_dependencies(model_id, row[0], row[1], files_root)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

        if path == row[0]:
            unavailable = [
                item for item in dependencies["dependencies"]
                if item["status"] not in {"present", "embedded"}
            ]
            if unavailable:
                raise HTTPException(
                    409,
                    detail={
                        "message": "glTF 资源不完整，已阻止预览加载。",
                        "missing_files": dependencies["missing_files"],
                        "unavailable_count": len(unavailable),
                    },
                )

            dependency_paths = {
                item["path"]
                for item in dependencies["dependencies"]
                if item["status"] == "present"
            }
            if row[0] in dependency_paths:
                raise HTTPException(409, "依赖路径与主模型文件冲突，已阻止预览加载。")

            total_bytes = 0
            try:
                for dependency_path in dependency_paths:
                    content = _read_model_dependency(
                        files_root,
                        model_id,
                        dependency_path,
                        max_bytes=MAX_GLTF_PREVIEW_RESOURCE_BYTES,
                    )
                    total_bytes += len(content)
                    if total_bytes > MAX_GLTF_PREVIEW_TOTAL_BYTES:
                        raise ValueError("glTF 依赖总大小超过预览限制。")
            except (FileNotFoundError, OSError, RuntimeError, ValueError) as exc:
                raise HTTPException(409, "glTF 依赖已缺失或超过预览大小限制。") from exc

            return Response(
                row[1],
                media_type="model/gltf+json",
                headers={
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": "private, no-store",
                },
            )

        allowed_paths = {
            item["path"]
            for item in dependencies["dependencies"]
            if item["status"] == "present"
        }
        if path not in allowed_paths or path == row[0]:
            raise HTTPException(404, "此 glTF 资源不在模型声明的本地依赖中。")

        try:
            content = _read_model_dependency(
                files_root,
                model_id,
                path,
                max_bytes=MAX_GLTF_PREVIEW_RESOURCE_BYTES,
            )
        except (FileNotFoundError, OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(409, "glTF 依赖已缺失或超过预览大小限制。") from exc
        media_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        return Response(
            content,
            media_type=media_type,
            headers={
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    @app.get(
        "/api/asset-models/{model_id}/offline-package",
        tags=["Assets"],
        dependencies=[reader],
    )
    def download_model_offline_package(
        model_id: int, conn: sqlite3.Connection = Depends(get_db)
    ) -> Response:
        row = conn.execute(
            "SELECT filename, original FROM asset_models WHERE id = ?", (model_id,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "模型文件不存在。")

        files_root = _model_files_root(app)
        try:
            result = inspect_gltf_dependencies(model_id, row[0], row[1], files_root)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

        missing_files = list(result["missing_files"])
        missing_paths = set(missing_files)
        unpackaged_files = []
        packaged_dependencies = {}
        for dependency in result["dependencies"]:
            path = dependency["path"]
            status = dependency["status"]
            if status in {"remote", "blocked"}:
                unpackaged_files.append(
                    {
                        "path": path,
                        "status": status,
                        "reason": (
                            "远程文件不会被打包。"
                            if status == "remote"
                            else "不安全路径已阻止。"
                        ),
                    }
                )
            elif status == "present" and path not in packaged_dependencies:
                try:
                    packaged_dependencies[path] = _read_model_dependency(
                        files_root, model_id, path
                    )
                except FileNotFoundError:
                    if path not in missing_paths:
                        missing_paths.add(path)
                        missing_files.append(path)
                except (OSError, RuntimeError, ValueError):
                    unpackaged_files.append(
                        {
                            "path": path,
                            "status": "blocked",
                            "reason": "本地文件无法安全读取，未打包。",
                        }
                    )

        archive_filename = _safe_model_filename(str(row[0]))
        if any(
            path == archive_filename or path.startswith(f"{archive_filename}/")
            for path in packaged_dependencies
        ):
            unpackaged_files.append(
                {
                    "path": archive_filename,
                    "status": "blocked",
                    "reason": "依赖路径与主模型文件冲突，未打包。",
                }
            )

        if missing_files or unpackaged_files:
            raise HTTPException(
                409,
                detail={
                    "message": "离线包不可用，存在缺失或未打包的 glTF 依赖。",
                    "missing_files": missing_files,
                    "unpackaged_files": unpackaged_files,
                },
            )

        archive_buffer = BytesIO()
        with ZipFile(archive_buffer, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr(archive_filename, bytes(row[1]))
            for path, content in packaged_dependencies.items():
                archive.writestr(path, content)

        download_filename = f"model-{model_id}-offline-package.zip"
        return Response(
            content=archive_buffer.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(download_filename, safe='')}",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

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
