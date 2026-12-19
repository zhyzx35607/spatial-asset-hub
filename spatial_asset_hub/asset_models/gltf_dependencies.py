"""Inspect glTF resource references without opening dependency contents."""

import argparse
import json
import re
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import unquote, urlsplit

BLOCKED_PATH = "（不安全路径已隐藏）"


def _invalid_constant(value: str) -> None:
    raise ValueError("glTF JSON 不能包含非有限数字。")


def _local_status(model_directory: Path, relative_path: str) -> str:
    try:
        model_directory = model_directory.parent.resolve() / model_directory.name
        if model_directory.is_symlink():
            return "blocked"
        dependency = (model_directory / relative_path).resolve()
        if not dependency.is_relative_to(model_directory):
            return "blocked"
        return "present" if dependency.is_file() else "missing"
    except (OSError, RuntimeError, ValueError):
        return "blocked"


def _uri_dependency(uri: str, model_directory: Path) -> tuple[str, str]:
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
    status = _local_status(model_directory, relative_path)
    return (BLOCKED_PATH if status == "blocked" else relative_path), status


def _inspect_gltf_dependencies(
    filename: str,
    original: bytes,
    model_directory: Path,
    model: str,
    expected_directory: Path | PurePosixPath,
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
    repair_items = []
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
                path, status = _uri_dependency(uri, model_directory)
            dependencies.append({"kind": kind, "index": index, "path": path, "status": status})
            if status == "missing" and path not in missing_paths:
                missing_paths.add(path)
                missing_files.append(path)
                repair_items.append(
                    {
                        "model": model,
                        "uri": uri,
                        "expected_path": str(expected_directory / path),
                    }
                )

    repair_text = "\n\n".join(
        f"模型：{item['model']}\n引用 URI：{item['uri']}\n预期路径：{item['expected_path']}"
        for item in repair_items
    )
    if not repair_text:
        repair_text = "未发现缺失文件。"
    if any(dependency["status"] == "blocked" for dependency in dependencies):
        repair_text += "\n存在受阻引用，原路径已隐藏；请改用模型目录内的安全相对路径。"

    return {
        "filename": filename,
        "dependencies": dependencies,
        "missing_files": missing_files,
        "missing_text": "缺失文件：\n" + "\n".join(missing_files) if missing_files else "未发现缺失文件。",
        "repair_items": repair_items,
        "repair_text": repair_text,
        "remote_text": "远程引用仅列出，未检查其可用性；检查过程不访问网络。",
    }


def inspect_gltf_dependencies(
    model_id: int, filename: str, original: bytes, files_root: Path
) -> dict:
    return {
        "model_id": model_id,
        **_inspect_gltf_dependencies(
            filename,
            original,
            files_root / str(model_id),
            filename,
            PurePosixPath(str(model_id)),
        ),
    }


def inspect_local_gltf_dependencies(model_path: str | Path) -> dict:
    try:
        supplied_path = Path(model_path)
    except (TypeError, ValueError) as exc:
        raise ValueError("模型文件路径无效。") from exc
    if supplied_path.suffix.lower() != ".gltf":
        raise ValueError("仅支持检查 .gltf 模型的依赖文件。")
    try:
        model_file = supplied_path.resolve(strict=True)
        original = model_file.read_bytes()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError("无法读取模型文件，请确认路径指向可读取的 .gltf 文件。") from exc
    return {
        "model": str(model_file),
        **_inspect_gltf_dependencies(
            supplied_path.name,
            original,
            model_file.parent,
            str(model_file),
            model_file.parent,
        ),
    }


class _ChineseArgumentParser(argparse.ArgumentParser):
    def format_usage(self) -> str:
        return super().format_usage().replace("usage: ", "用法：", 1)

    def format_help(self) -> str:
        return super().format_help().replace("usage: ", "用法：", 1)

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, "错误：命令参数无效，请使用 --help 查看用法。\n")


def main(argv: list[str] | None = None) -> int:
    parser = _ChineseArgumentParser(
        description="只读检查 glTF 本地依赖；引用始终相对于模型目录解析，不访问网络。",
        epilog="退出码：0＝本地依赖齐全（远程引用未检查）；1＝存在缺失或受阻引用；2＝输入无效。",
        add_help=False,
    )
    parser._positionals.title = "位置参数"
    parser._optionals.title = "选项"
    parser.add_argument("model", metavar="模型路径", help="要检查的 .gltf 文件，可使用绝对或相对路径")
    parser.add_argument("--json", action="store_true", help="输出包含修复清单的 JSON 结果")
    parser.add_argument("-h", "--help", action="help", help="显示此帮助信息并退出")
    arguments = parser.parse_args(argv)
    try:
        result = inspect_local_gltf_dependencies(arguments.model)
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    unavailable = any(
        dependency["status"] in {"missing", "blocked"}
        for dependency in result["dependencies"]
    )
    if arguments.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"模型：{result['model']}")
        print("检查结果：存在缺失或受阻的本地引用。" if unavailable else "检查结果：本地依赖齐全。")
        status_labels = {
            "present": "已找到",
            "missing": "缺失",
            "blocked": "受阻",
            "embedded": "内嵌",
            "remote": "远程，未检查",
        }
        for dependency in result["dependencies"]:
            print(f"[{status_labels[dependency['status']]}] {dependency['path']}")
        print(result["repair_text"])
        print(result["remote_text"])
    return 1 if unavailable else 0


if __name__ == "__main__":
    raise SystemExit(main())
