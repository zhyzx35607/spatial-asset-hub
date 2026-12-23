"""只读检查 OBJ 材质、贴图，并保留相对路径生成交付 ZIP。"""

from __future__ import annotations

import argparse
import json
import math
import os
import shlex
import stat
import sys
from contextlib import ExitStack, contextmanager
from io import BytesIO
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

MANIFEST = "交付清单.txt"
TEXTURE_COMMANDS = {"bump", "disp", "decal", "refl", "norm"}
SINGLE_OPTIONS = {
    "-blendu", "-blendv", "-cc", "-clamp", "-imfchan", "-type", "-colorspace",
}
NUMERIC_OPTIONS = {"-boost": 1, "-bm": 1, "-texres": 1, "-mm": 2}


@contextmanager
def _open_relative(root: Path, relative: str):
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as resources:
        descriptor = os.open(root, directory_flags)
        resources.callback(os.close, descriptor)
        parts = PurePosixPath(relative).parts
        for component in parts[:-1]:
            descriptor = os.open(component, directory_flags, dir_fd=descriptor)
            resources.callback(os.close, descriptor)
        file_descriptor = os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor,
        )
        with os.fdopen(file_descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("引用不是普通文件，未读取。")
            yield stream


def _relative_reference(source: str, reference: str) -> tuple[str, str, str]:
    if not reference or any(not character.isprintable() for character in reference):
        return reference, "blocked", "引用路径为空或含控制字符。"
    try:
        reference.encode("utf-8")
        parsed = urlsplit(reference)
    except (UnicodeError, ValueError):
        return "（无效路径）", "blocked", "引用路径无效。"
    if parsed.scheme.lower() in {"http", "https"} or reference.startswith("//"):
        return reference, "remote", "远程引用仅提示位置，不访问网络或打包。"
    if (
        parsed.scheme or PureWindowsPath(reference).drive
        or reference.startswith("/") or "\\" in reference
    ):
        return reference, "blocked", "绝对路径、反斜杠或目录外引用不受支持，未读取。"
    components = list(PurePosixPath(source).parent.parts)
    for component in PurePosixPath(reference).parts:
        if component == "..":
            if not components:
                return reference, "blocked", "引用超出所选资产根目录，未读取。"
            components.pop()
        else:
            components.append(component)
    if not components:
        return reference, "blocked", "引用没有指向文件。"
    normalized = "/".join(components)
    if PureWindowsPath(normalized).drive or urlsplit(normalized).scheme:
        return reference, "blocked", "规范化后的引用不是安全的相对路径，未读取。"
    return normalized, "present", ""


def _records(content: bytes, material: bool):
    text = content.decode("utf-8-sig")
    pending = ""
    start = 1
    for number, line in enumerate(text.splitlines(), 1):
        if not pending:
            start = number
        pending += line.rstrip()
        if pending.endswith("\\"):
            pending = pending[:-1] + " "
            continue
        statement, pending = pending.strip(), ""
        command = statement.split(maxsplit=1)[0].lower() if statement else ""
        relevant = (
            command.startswith("map_") or command in TEXTURE_COMMANDS
        ) if material else command == "mtllib"
        if relevant:
            lexer = shlex.shlex(statement, posix=True)
            lexer.whitespace_split = True
            lexer.escape = ""
            try:
                tokens = list(lexer)
                yield start, tokens[1:], ""
            except ValueError:
                yield start, [], "引用中的引号未闭合。"
    if pending.strip():
        command = pending.split(maxsplit=1)[0].lower()
        relevant = (
            command.startswith("map_") or command in TEXTURE_COMMANDS
        ) if material else command == "mtllib"
        if relevant:
            yield start, [], "文件末尾的续行引用不完整。"


def _number(value: str) -> bool:
    try:
        return math.isfinite(float(value))
    except ValueError:
        return False


def _texture_path(tokens: list[str]) -> str:
    cursor = 0
    while cursor < len(tokens) and tokens[cursor].startswith("-"):
        option = tokens[cursor].lower()
        cursor += 1
        if option in {"-o", "-s", "-t"}:
            start = cursor
            while cursor < min(start + 3, len(tokens)) and _number(tokens[cursor]):
                cursor += 1
            if cursor == start:
                raise ValueError(f"贴图选项 {option} 缺少数值。")
        elif option in SINGLE_OPTIONS or option in NUMERIC_OPTIONS:
            count = NUMERIC_OPTIONS.get(option, 1)
            arguments = tokens[cursor:cursor + count]
            if len(arguments) != count or (
                option in NUMERIC_OPTIONS and not all(_number(value) for value in arguments)
            ):
                raise ValueError(f"贴图选项 {option} 的参数无效。")
            cursor += count
        elif option != "-halo":
            raise ValueError(f"尚不支持贴图选项 {option}，请确认引用后再交付。")
    if cursor == len(tokens):
        raise ValueError("缺少贴图路径。")
    return " ".join(tokens[cursor:])


def _scan(filename: str, original: bytes, asset_root: Path, model_path: str | None, package: bool):
    if Path(filename).suffix.lower() != ".obj":
        raise ValueError("仅支持检查 .obj 模型的材质与贴图。")
    model_path = model_path or filename
    normalized, status, _reason = _relative_reference("", model_path)
    if status != "present" or normalized != model_path:
        raise ValueError("模型必须位于所选资产根目录内，且使用规范的相对路径。")
    if model_path == MANIFEST or model_path.startswith(MANIFEST + "/"):
        raise ValueError("模型路径与交付清单冲突，无法保留原引用。")
    dependencies = []
    contents = {model_path: bytes(original)}
    parsed_materials = set()

    def collect(source: str, line: int, reference: str, kind: str, error: str = ""):
        path, status, reason = _relative_reference(source, reference)
        if error:
            status, reason = "blocked", error
        dependency = {
            "kind": kind, "index": len(dependencies), "source": source, "line": line,
            "reference": reference, "path": path, "status": status, "reason": reason,
        }
        dependencies.append(dependency)
        content = None
        if status == "present":
            try:
                with _open_relative(asset_root, path) as stream:
                    if kind == "material" or package:
                        content = stream.read()
            except FileNotFoundError:
                dependency.update(status="missing", reason="未找到引用文件。")
            except (OSError, ValueError):
                dependency.update(status="blocked", reason="路径含符号链接、不是普通文件或不可安全读取。")
        return dependency, content

    try:
        records = list(_records(original, material=False))
    except UnicodeError as exc:
        raise ValueError("OBJ 必须为 UTF-8 文本（可带 BOM）。") from exc
    for line, tokens, error in records:
        for reference in tokens or [""]:
            material, content = collect(model_path, line, reference, "material", error)
            path = material["path"]
            if content is None or path in parsed_materials:
                continue
            parsed_materials.add(path)
            contents[path] = content
            try:
                texture_records = list(_records(content, material=True))
            except UnicodeError:
                material.update(status="blocked", reason="MTL 必须为 UTF-8 文本（可带 BOM），未解析贴图。")
                continue
            for texture_line, texture_tokens, texture_error in texture_records:
                try:
                    reference = _texture_path(texture_tokens)
                except ValueError as exc:
                    reference, texture_error = " ".join(texture_tokens), str(exc)
                texture, texture_content = collect(path, texture_line, reference, "texture", texture_error)
                if texture_content is not None:
                    contents[texture["path"]] = texture_content

    paths = {model_path, MANIFEST, *(item["path"] for item in dependencies if item["status"] == "present")}
    for dependency in dependencies:
        path = dependency["path"]
        if dependency["status"] == "present" and (
            path in {model_path, MANIFEST}
            or any(other != path and (path.startswith(other + "/") or other.startswith(path + "/")) for other in paths)
        ):
            dependency.update(status="blocked", reason="依赖路径与模型或交付清单冲突，无法保留原引用。")
    missing = list(dict.fromkeys(item["path"] for item in dependencies if item["status"] == "missing"))
    unavailable = [item for item in dependencies if item["status"] != "present"]
    repair_text = "\n\n".join(
        f"引用来源：{item['source']}:{item['line']}\n原始引用：{item['reference']}\n"
        f"预期路径：{item['path']}\n说明：{item['reason']}"
        for item in unavailable
    ) or "未发现缺失文件；材质与贴图引用齐全。"
    report = {
        "filename": filename, "model_path": model_path, "dependencies": dependencies,
        "missing_files": missing, "unpackaged_files": unavailable,
        "missing_text": "缺失文件：\n" + "\n".join(missing) if missing else "未发现缺失文件。",
        "repair_text": repair_text,
        "repair_items": [
            {"model": f"{item['source']}:{item['line']}", "uri": item["reference"], "expected_path": item["path"]}
            for item in unavailable
        ],
        "remote_text": "目录外与远程引用仅提示位置，不读取、不打包、不访问网络。",
        "ready": not unavailable,
    }
    return report, contents


def inspect_obj_dependencies(filename: str, original: bytes, asset_root: Path, *, model_path: str | None = None) -> dict:
    return _scan(filename, original, asset_root, model_path, package=False)[0]


def build_obj_delivery(filename: str, original: bytes, asset_root: Path, *, model_path: str | None = None) -> tuple[dict, bytes | None]:
    report, contents = _scan(filename, original, asset_root, model_path, package=True)
    if not report["ready"]:
        return report, None
    manifest = [
        "OBJ 交付清单", f"主模型：{report['model_path']}",
        "检查结果：引用文件齐全，已保留所选资产根目录内的相对目录关系。",
        "请完整解压 ZIP 后打开主模型，不要单独移动 OBJ、MTL 或贴图。",
        "本检查不验证图像解码、材质渲染效果或 usemtl 名称是否已定义。", "", "归档文件：",
        *contents, MANIFEST, "", "引用明细：",
        *(f"{item['source']}:{item['line']} → {item['reference']} → {item['path']}" for item in report["dependencies"]),
    ]
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for path, content in contents.items():
            archive.writestr(path, content)
        archive.writestr(MANIFEST, "\n".join(manifest) + "\n")
    return report, buffer.getvalue()


class _ChineseArgumentParser(argparse.ArgumentParser):
    def format_help(self) -> str:
        return super().format_help().replace("usage: ", "用法：", 1)

    def error(self, message: str) -> None:
        self.exit(2, "错误：命令参数无效，请使用 --help 查看用法。\n")


def main(argv: list[str] | None = None) -> int:
    parser = _ChineseArgumentParser(
        description="只读检查 OBJ 材质与贴图；齐全时打包到用户指定的新 ZIP，不访问网络。",
        epilog="退出码：0＝依赖齐全；1＝缺件或受阻，未交付；2＝输入或输出错误。", add_help=False,
    )
    parser._positionals.title = "位置参数"
    parser._optionals.title = "选项"
    parser.add_argument("model", metavar="模型路径", help="要检查的 OBJ 文件")
    parser.add_argument("--root", required=True, metavar="资产根目录", help="只允许收集此目录内的引用")
    parser.add_argument("--output", metavar="新ZIP路径", help="检查齐全后写入新文件；不覆盖现有文件")
    parser.add_argument("--json", action="store_true", help="输出含来源与行号的 JSON 检查结果")
    parser.add_argument("-h", "--help", action="help", help="显示中文帮助并退出")
    arguments = parser.parse_args(argv)
    try:
        root = Path(arguments.root).absolute()
        model = Path(arguments.model).absolute()
        relative = model.relative_to(root).as_posix()
        normalized, status, _reason = _relative_reference("", relative)
        if status != "present" or relative != normalized:
            raise ValueError("模型必须位于所选资产根目录内，不能通过 .. 或符号链接选择。")
        with _open_relative(root, relative) as stream:
            original = stream.read()
        inspect = build_obj_delivery if arguments.output else inspect_obj_dependencies
        result = inspect(model.name, original, root, model_path=relative)
        report, archive = result if arguments.output else (result, None)
        if report["ready"] and arguments.output:
            with Path(arguments.output).open("xb") as output:
                output.write(archive)
            report["output"] = arguments.output
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if arguments.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        labels = {"present": "已找到", "missing": "缺失", "blocked": "受阻", "remote": "远程未检查"}
        print("检查结果：依赖齐全。" if report["ready"] else "检查结果：缺件或引用受阻，未生成交付包。")
        for item in report["dependencies"]:
            print(f"[{labels[item['status']]}] {item['source']}:{item['line']} → {item['reference']} → {item['path']}")
        print(report["repair_text"])
        print(report["remote_text"])
        if report.get("output"):
            print(f"交付成功：{report['output']}（包含 {MANIFEST}）")
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
