"""Inspect glTF resource references without opening dependency contents."""

import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import unquote, urlsplit

BLOCKED_PATH = "（不安全路径已隐藏）"


def _invalid_constant(value: str) -> None:
    raise ValueError("glTF JSON 不能包含非有限数字。")


def _local_status(files_root: Path, model_id: int, relative_path: str) -> str:
    try:
        model_directory = files_root.resolve() / str(model_id)
        if model_directory.is_symlink():
            return "blocked"
        dependency = (model_directory / relative_path).resolve()
        if not dependency.is_relative_to(model_directory):
            return "blocked"
        return "present" if dependency.is_file() else "missing"
    except (OSError, RuntimeError, ValueError):
        return "blocked"


def _uri_dependency(uri: str, files_root: Path, model_id: int) -> tuple[str, str]:
    try:
        uri.encode("utf-8")
        if uri.lower().startswith("data:"):
            return "data:（内嵌资源）", "embedded"
        parsed = urlsplit(uri)
        if parsed.scheme.lower() in {"http", "https"} or (
            uri.startswith("//") and parsed.netloc
        ):
            return uri, "remote"
        if parsed.scheme or parsed.netloc or re.search(r"%(?![0-9a-fA-F]{2})", parsed.path):
            return BLOCKED_PATH, "blocked"
        decoded_path = unquote(parsed.path, errors="strict").replace("\\", "/")
        if (
            not decoded_path
            or decoded_path.startswith("/")
            or PureWindowsPath(decoded_path).drive
            or urlsplit(decoded_path).scheme
            or any(not character.isprintable() for character in decoded_path)
        ):
            return BLOCKED_PATH, "blocked"
        components = []
        for component in PurePosixPath(decoded_path).parts:
            if component == "..":
                if not components:
                    return BLOCKED_PATH, "blocked"
                components.pop()
            else:
                components.append(component)
        relative_path = "/".join(components)
        if (
            not relative_path
            or PureWindowsPath(relative_path).drive
            or urlsplit(relative_path).scheme
        ):
            return BLOCKED_PATH, "blocked"
    except (UnicodeError, ValueError):
        return BLOCKED_PATH, "blocked"
    status = _local_status(files_root, model_id, relative_path)
    return (BLOCKED_PATH if status == "blocked" else relative_path), status


def inspect_gltf_dependencies(
    model_id: int, filename: str, original: bytes, files_root: Path
) -> dict:
    if Path(filename).suffix.lower() != ".gltf":
        raise ValueError("仅支持检查 .gltf 模型的依赖文件。")
    try:
        document = json.loads(original, parse_constant=_invalid_constant)
    except (UnicodeError, TypeError, ValueError, RecursionError) as exc:
        raise ValueError("模型不是有效的 glTF JSON 文件。") from exc
    if not isinstance(document, dict):
        raise ValueError("glTF 文件结构无效：顶层必须为对象。")

    dependencies = []
    missing_files = []
    missing_paths = set()
    for collection, kind in (("buffers", "buffer"), ("images", "image")):
        entries = document.get(collection, [])
        if not isinstance(entries, list):
            raise ValueError(f"glTF 文件结构无效：{collection} 必须为数组。")
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                raise ValueError(f"glTF 文件结构无效：{collection}[{index}] 必须为对象。")
            if kind == "image" and "bufferView" in entry:
                buffer_view = entry["bufferView"]
                if (
                    "uri" in entry
                    or not isinstance(buffer_view, int)
                    or isinstance(buffer_view, bool)
                    or buffer_view < 0
                ):
                    raise ValueError(f"glTF 文件结构无效：images[{index}] 的 bufferView 无效。")
                path, status = f"bufferView:{buffer_view}", "embedded"
            else:
                uri = entry.get("uri")
                if not isinstance(uri, str) or not uri:
                    raise ValueError(f"glTF 文件结构无效：{collection}[{index}] 缺少有效 URI。")
                path, status = _uri_dependency(uri, files_root, model_id)
            dependencies.append({"kind": kind, "index": index, "path": path, "status": status})
            if status == "missing" and path not in missing_paths:
                missing_paths.add(path)
                missing_files.append(path)

    return {
        "model_id": model_id,
        "filename": filename,
        "dependencies": dependencies,
        "missing_files": missing_files,
        "missing_text": "缺失文件：\n" + "\n".join(missing_files) if missing_files else "未发现缺失文件。",
    }
