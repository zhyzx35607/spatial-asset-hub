"""上传时生成预览；替换后为新版本分配独立的图片地址。"""

import json
import re
import sqlite3
from io import BytesIO
from pathlib import PurePosixPath, PureWindowsPath
from urllib.parse import unquote, quote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import Depends, File, Form, HTTPException, Response, UploadFile

from . import model_format, model_metadata
from .geometry import build_preview

MAX_MODEL_BYTES = 10 * 1024 * 1024
MAX_PACKAGE_BYTES = 50 * 1024 * 1024
MAX_DEPENDENCIES = 100
MAX_DEPENDENCY_PATH_LENGTH = 1024
INVALID_PERCENT_ESCAPE = re.compile(r"%(?![0-9a-fA-F]{2})")
ENCODED_SEPARATOR = re.compile(r"%(?:2f|5c|00)", re.IGNORECASE)


def _is_safe_relative_path(path: str) -> bool:
    if (
        not path
        or len(path) > MAX_DEPENDENCY_PATH_LENGTH
        or not path.isprintable()
        or path.startswith("/")
        or "\\" in path
    ):
        return False
    if PureWindowsPath(path).drive or PureWindowsPath(path).root:
        return False
    parts = path.split("/")
    return all(
        part not in {"", ".", ".."} and len(part.encode("utf-8")) <= 255
        for part in parts
    ) and PurePosixPath(path).as_posix() == path


def _read_upload(upload: UploadFile, limit: int, label: str) -> bytes:
    data = upload.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"{label}不能超过 {limit // (1024 * 1024)} MiB。")
    return data


def _parse_dependency_paths(raw_paths: str | None, count: int) -> list[str]:
    if raw_paths is None:
        if count:
            raise HTTPException(422, "上传依赖文件时必须提供 dependency_paths JSON 数组。")
        return []
    try:
        paths = json.loads(raw_paths)
    except (TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(422, "dependency_paths 必须是 JSON 字符串数组。") from exc
    if not isinstance(paths, list) or len(paths) != count or not all(
        isinstance(path, str) and _is_safe_relative_path(path) for path in paths
    ):
        raise HTTPException(
            422,
            "dependency_paths 必须与 dependencies 一一对应，并使用规范 POSIX 相对路径。",
        )
    if len(set(paths)) != len(paths):
        raise HTTPException(422, "dependency_paths 不能包含重复路径。")
    if count > MAX_DEPENDENCIES:
        raise HTTPException(413, f"依赖文件不能超过 {MAX_DEPENDENCIES} 个。")
    return paths


def _gltf_document(data: bytes) -> dict:
    try:
        document = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(422, "glTF 文件必须是有效的 UTF-8 JSON。") from exc
    if not isinstance(document, dict):
        raise HTTPException(422, "glTF 文件顶层必须是 JSON 对象。")
    return document


def _resolve_gltf_uri(uri: str) -> tuple[str | None, str | None]:
    try:
        parts = urlsplit(uri)
    except ValueError:
        return None, "invalid_uri"
    if parts.scheme.lower() == "data":
        return None, None
    if parts.scheme or parts.netloc:
        return None, "remote_uri"
    if parts.query or parts.fragment:
        return None, "query_or_fragment"
    if not parts.path or INVALID_PERCENT_ESCAPE.search(parts.path):
        return None, "invalid_uri"
    if ENCODED_SEPARATOR.search(parts.path):
        return None, "unsafe_path"
    try:
        path = unquote(parts.path, errors="strict")
    except UnicodeDecodeError:
        return None, "invalid_uri_encoding"
    if not _is_safe_relative_path(path):
        return None, "unsafe_path"
    return path, None


def _gltf_references(document: dict) -> tuple[list[str], list[dict[str, str]]]:
    paths: list[str] = []
    unsupported: list[dict[str, str]] = []
    for section in ("buffers", "images"):
        entries = document.get(section, [])
        if not isinstance(entries, list):
            unsupported.append({"uri": section, "reason": "invalid_reference_list"})
            continue
        for index, entry in enumerate(entries):
            reference = f"{section}[{index}]"
            if not isinstance(entry, dict):
                unsupported.append({"uri": reference, "reason": "invalid_reference"})
                continue
            if "uri" not in entry:
                if section == "images" and "bufferView" in entry:
                    continue
                unsupported.append({"uri": reference, "reason": "missing_uri"})
                continue
            uri = entry["uri"]
            if not isinstance(uri, str):
                unsupported.append({"uri": reference, "reason": "invalid_uri"})
                continue
            path, reason = _resolve_gltf_uri(uri)
            if reason:
                unsupported.append({"uri": uri, "reason": reason})
            elif path is not None and path not in paths:
                paths.append(path)
    return paths, unsupported


def _offline_package_data(conn: sqlite3.Connection, model_id: int):
    model = conn.execute(
        "SELECT id, filename, model_path, original FROM asset_models WHERE id = ?",
        (model_id,),
    ).fetchone()
    if not model:
        raise HTTPException(404, "模型文件不存在。")
    dependencies = conn.execute(
        "SELECT path, file_data FROM asset_model_dependencies WHERE model_id = ? ORDER BY path",
        (model_id,),
    ).fetchall()
    main_path = str(model["model_path"] or model["filename"])
    dependency_data: dict[str, bytes] = {}
    package_dependencies: dict[str, bytes] = {}
    unsupported: list[dict[str, str]] = []
    for dependency in dependencies:
        path = str(dependency["path"])
        if not _is_safe_relative_path(path) or path == main_path:
            unsupported.append({"uri": path, "reason": "unsafe_dependency_path"})
        else:
            dependency_data[path] = bytes(dependency["file_data"])

    missing: list[str] = []
    if str(model["filename"]).lower().endswith(".gltf"):
        try:
            document = _gltf_document(bytes(model["original"]))
            references, reference_issues = _gltf_references(document)
            unsupported.extend(reference_issues)
            available_paths = set(dependency_data) | {main_path}
            missing = [path for path in references if path not in available_paths]
            package_dependencies = {
                path: dependency_data[path]
                for path in references
                if path in dependency_data
            }
        except HTTPException:
            unsupported.append({"uri": str(model["filename"]), "reason": "invalid_gltf_json"})

    files = []
    if _is_safe_relative_path(main_path):
        files.append({"path": main_path, "size": len(model["original"])})
    else:
        unsupported.append({"uri": main_path, "reason": "unsafe_model_path"})
    files.extend(
        {"path": path, "size": len(data)}
        for path, data in sorted(package_dependencies.items())
    )
    manifest = {
        "format": model_format(str(model["filename"])),
        "filename": str(model["filename"]),
        "complete": not missing and not unsupported,
        "files": files,
        "missing_dependencies": missing,
        "unsupported_dependencies": unsupported,
        "download_url": f"/api/asset-models/{model_id}/offline-package/download",
    }
    return model, package_dependencies, main_path, manifest


def register_asset_model_routes(app, get_db, auth) -> None:
    reader = Depends(auth.require_roles("admin", "manager", "requester", "auditor"))

    @app.put("/api/assets/{asset_id:path}/model", tags=["Assets"])
    def upload_model(
        asset_id: str,
        file: UploadFile,
        dependencies: list[UploadFile] = File(default=[]),
        dependency_paths: str | None = Form(default=None),
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager")),
    ) -> dict:
        if not conn.execute("SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)).fetchone():
            raise HTTPException(404, "资产不存在。")
        filename = PureWindowsPath(file.filename or "").name.strip()
        if not filename or filename == ".." or len(filename) > 255 or not filename.isprintable():
            raise HTTPException(422, "请使用有效的模型文件名。")
        paths = _parse_dependency_paths(dependency_paths, len(dependencies))
        if len(set(paths + [filename])) != len(paths) + 1:
            raise HTTPException(422, "依赖路径不能与主模型文件路径重复。")
        if dependencies and not filename.lower().endswith(".gltf"):
            raise HTTPException(422, "仅 .gltf 模型支持上传离线依赖文件。")

        data = _read_upload(file, MAX_MODEL_BYTES, "模型文件")
        if not data:
            raise HTTPException(422, "模型文件不能为空。")
        dependency_data = []
        total_size = len(data)
        for path, upload in zip(paths, dependencies):
            dependency = _read_upload(upload, MAX_MODEL_BYTES, "单个依赖文件")
            total_size += len(dependency)
            if total_size > MAX_PACKAGE_BYTES:
                raise HTTPException(413, "模型与依赖文件总量不能超过 50 MiB。")
            dependency_data.append((path, dependency))

        if filename.lower().endswith(".gltf"):
            _gltf_document(data)

        preview = None
        if model_format(filename) in {"OBJ", "STL"}:
            try:
                preview = build_preview(filename, data)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        count = preview.triangle_count if preview else None
        cursor = conn.execute(
            """INSERT OR REPLACE INTO asset_models
               (asset_id, filename, model_path, triangle_count, thumbnail_png, preview_png, original)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (asset_id, filename, filename, count, preview.thumbnail_png if preview else None,
             preview.preview_png if preview else None, data),
        )
        model_id = cursor.lastrowid
        conn.executemany(
            "INSERT INTO asset_model_dependencies (model_id, path, file_data) VALUES (?, ?, ?)",
            [(model_id, path, contents) for path, contents in dependency_data],
        )
        conn.commit()
        return model_metadata(cursor.lastrowid, filename, count)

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

    @app.get(
        "/api/asset-models/{model_id}/offline-package/manifest",
        tags=["Assets"],
        dependencies=[reader],
    )
    def offline_package_manifest(
        model_id: int, conn: sqlite3.Connection = Depends(get_db)
    ) -> dict:
        return _offline_package_data(conn, model_id)[3]

    @app.get(
        "/api/asset-models/{model_id}/offline-package/download",
        tags=["Assets"],
        dependencies=[reader],
    )
    def download_offline_package(
        model_id: int, conn: sqlite3.Connection = Depends(get_db)
    ) -> Response:
        model, dependency_data, main_path, manifest = _offline_package_data(conn, model_id)
        filename = str(model["filename"])
        if filename.lower().endswith(".gltf"):
            if not manifest["complete"]:
                raise HTTPException(
                    409,
                    detail={
                        "message": "glTF 离线包不完整，请先解决清单中的依赖问题。",
                        "manifest": manifest,
                    },
                )
            archive_name = f"{filename[:-5]}.zip"
            archive = BytesIO()
            with ZipFile(archive, "w", compression=ZIP_DEFLATED) as package:
                package.writestr(main_path, bytes(model["original"]))
                for path, contents in sorted(dependency_data.items()):
                    package.writestr(path, contents)
            return Response(archive.getvalue(), media_type="application/zip", headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(archive_name, safe='')}",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            })

        return Response(bytes(model["original"]), media_type="application/octet-stream", headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        })
