"""仅用标准库，从仓库外验证 glTF 文件路径检查的首次使用流程。"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shlex
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "spatial_asset_hub" / "asset_models" / "gltf_dependencies.py"
BUFFER_PATH = "缓冲 数据/三角 形.bin"
IMAGE_PATH = "贴图 图像/蓝色 贴图.png"
BUFFER_URI = quote(BUFFER_PATH, safe="/")
IMAGE_URI = quote(IMAGE_PATH, safe="/")
REMOTE_URI = "https://gltf-smoke.invalid/" + IMAGE_URI


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def png_bytes() -> bytes:
    def chunk(kind: bytes, content: bytes) -> bytes:
        payload = kind + content
        return (
            struct.pack(">I", len(content))
            + payload
            + struct.pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\x35\x82\xc8"))
        + chunk(b"IEND", b"")
    )


def triangle_document(buffer_uri: str, byte_length: int, image: dict) -> dict:
    return {
        "asset": {"version": "2.0", "generator": "glTF 文件路径首次使用烟测"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "TEXCOORD_0": 1},
                        "indices": 2,
                        "material": 0,
                    }
                ]
            }
        ],
        "buffers": [{"uri": buffer_uri, "byteLength": byte_length}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 36, "target": 34962},
            {"buffer": 0, "byteOffset": 36, "byteLength": 24, "target": 34962},
            {"buffer": 0, "byteOffset": 60, "byteLength": 6, "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "min": [0, 0, 0],
                "max": [1, 1, 0],
            },
            {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC2"},
            {"bufferView": 2, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
        "images": [image],
        "textures": [{"source": 0}],
        "materials": [
            {
                "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}},
                "doubleSided": True,
            }
        ],
    }


def write_document(path: Path, document: dict) -> None:
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def data_uri(mime_type: str, content: bytes) -> str:
    return f"data:{mime_type};base64," + base64.b64encode(content).decode("ascii")


def snapshot(directory: Path) -> dict[str, bytes]:
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def snapshot_text(contents: dict[str, bytes]) -> str:
    return json.dumps(
        {
            name: {"字节数": len(content), "sha256": hashlib.sha256(content).hexdigest()}
            for name, content in contents.items()
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def redact(text: str, temporary_root: Path) -> str:
    replacement = "$TMPDIR/gltf-path-first-use-临时名"
    for original in (
        str(temporary_root),
        json.dumps(str(temporary_root), ensure_ascii=True)[1:-1],
        json.dumps(str(temporary_root), ensure_ascii=False)[1:-1],
    ):
        text = text.replace(original, replacement)
    return text


def invoke(
    label: str,
    model_argument: str,
    working_directory: Path,
    temporary_root: Path,
    expected_exit: int,
    json_output: bool = True,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-I", "-B", str(ENTRYPOINT), model_argument]
    if json_output:
        command.append("--json")
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment.pop("PYTHONHOME", None)
    environment["TMPDIR"] = str(temporary_root)
    before = snapshot(temporary_root)
    print(f"\n=== {label} ===", flush=True)
    print("执行命令：" + redact(shlex.join(command), temporary_root), flush=True)
    print("cwd：" + redact(str(working_directory), temporary_root), flush=True)
    print("执行前内容快照：" + snapshot_text(before), flush=True)
    result = subprocess.run(
        command,
        cwd=working_directory,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )
    after = snapshot(temporary_root)
    print(f"退出码：{result.returncode}", flush=True)
    for stream_name, content in (("stdout", result.stdout), ("stderr", result.stderr)):
        print(f"{stream_name}（完整，临时路径已脱敏）：", flush=True)
        print(redact(content, temporary_root) if content else "（空）", end="", flush=True)
        if not content or not content.endswith("\n"):
            print(flush=True)
    print("执行后内容快照：" + snapshot_text(after), flush=True)
    require(before == after, f"{label}改写了模型、已有资源或临时工作区。")
    require(
        result.returncode == expected_exit,
        f"{label}退出码应为 {expected_exit}，实际为 {result.returncode}。",
    )
    require("Traceback" not in result.stderr, f"{label}出现了 Python 异常堆栈。")
    print("只读校验：模型及已有资源逐字节一致。", flush=True)
    return result


def check_payload(
    result: subprocess.CompletedProcess[str],
    dependencies: list[dict],
    missing_files: list[str],
    repair_items: list[dict],
) -> dict:
    payload = json.loads(result.stdout)
    require(isinstance(payload, dict), "JSON 输出顶层必须为对象。")
    require(payload.get("dependencies") == dependencies, "关联资源分类或状态不符。")
    require(payload.get("missing_files") == missing_files, "缺件列表不符。")
    require(isinstance(payload.get("missing_text"), str), "缺少中文缺件文本。")
    require(payload.get("repair_items") == repair_items, "补件清单不符。")
    require(isinstance(payload.get("repair_text"), str), "缺少中文补件文本。")
    for item in repair_items:
        require(Path(item["model"]).is_absolute(), "补件所属模型必须为绝对路径。")
        require(Path(item["expected_path"]).is_absolute(), "补件预期位置必须为绝对路径。")
        require(
            all(value in payload["repair_text"] for value in item.values()),
            "中文补件文本必须包含原始 URI、所属模型与预期绝对位置。",
        )
    for missing_file in missing_files:
        require(missing_file in payload["missing_text"], "中文缺件文本遗漏了缺件。")
    return payload


def run_smoke(temporary_root: Path) -> None:
    working_directory = temporary_root / "仓库外 工作目录"
    source_directory = temporary_root / "中文 模型资源"
    working_directory.mkdir()
    source_directory.mkdir()
    buffer_path = source_directory / BUFFER_PATH
    image_path = source_directory / IMAGE_PATH
    buffer_path.parent.mkdir()
    image_path.parent.mkdir()
    triangle = struct.pack(
        "<9f6f3H", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 0, 1, 2
    ) + b"\x00\x00"
    image = png_bytes()
    buffer_path.write_bytes(triangle)
    image_path.write_bytes(image)
    model = source_directory / "三角 模型.gltf"
    write_document(model, triangle_document(BUFFER_URI, len(triangle), {"uri": IMAGE_URI}))
    embedded_model = source_directory / "内嵌 数据模型.gltf"
    write_document(
        embedded_model,
        triangle_document(
            data_uri("application/octet-stream", triangle),
            len(triangle),
            {"uri": data_uri("image/png", image)},
        ),
    )
    buffer_view_model = source_directory / "内嵌 缓冲视图模型.gltf"
    combined = triangle + image
    document = triangle_document(
        data_uri("application/octet-stream", combined),
        len(combined),
        {"bufferView": 3, "mimeType": "image/png"},
    )
    document["bufferViews"].append(
        {"buffer": 0, "byteOffset": len(triangle), "byteLength": len(image)}
    )
    write_document(buffer_view_model, document)
    remote_model = source_directory / "远程 资源模型.gltf"
    write_document(
        remote_model,
        triangle_document(
            data_uri("application/octet-stream", triangle), len(triangle), {"uri": REMOTE_URI}
        ),
    )
    original = snapshot(temporary_root)
    arguments = (
        ("绝对路径", str(model)),
        ("相对路径", os.path.relpath(model, working_directory)),
    )
    for phase, missing in (("资源齐全", False), ("移走贴图后缺件", True), ("补回贴图后恢复", False)):
        if phase == "移走贴图后缺件":
            image_path.rename(temporary_root / "暂存 蓝色贴图.png")
        elif phase == "补回贴图后恢复":
            (temporary_root / "暂存 蓝色贴图.png").rename(image_path)
            require(snapshot(temporary_root) == original, "补回后内容与初始资源不一致。")
        repair_items = (
            [{"model": str(model), "uri": IMAGE_URI, "expected_path": str(image_path)}]
            if missing
            else []
        )
        dependencies = [
            {"kind": "buffer", "index": 0, "path": BUFFER_PATH, "status": "present"},
            {
                "kind": "image",
                "index": 0,
                "path": IMAGE_PATH,
                "status": "missing" if missing else "present",
            },
        ]
        for argument_kind, argument in arguments:
            check_payload(
                invoke(
                    f"{phase}，{argument_kind}，JSON",
                    argument,
                    working_directory,
                    temporary_root,
                    int(missing),
                ),
                dependencies,
                [IMAGE_PATH] if missing else [],
                repair_items,
            )
        if missing:
            result = invoke(
                "缺件中文补件说明，相对路径",
                arguments[1][1],
                working_directory,
                temporary_root,
                1,
                json_output=False,
            )
            require(
                all(value in result.stdout for value in repair_items[0].values()),
                "终端中文说明必须保留原始 URI、所属模型与预期绝对补件位置。",
            )
    require(snapshot(temporary_root) == original, "缺件与恢复流程改写了原始模型或资源。")
    for label, embedded_path, embedded_image in (
        ("data URI 内嵌资源", embedded_model, "data:（内嵌资源）"),
        ("bufferView 内嵌贴图", buffer_view_model, "bufferView:3"),
    ):
        check_payload(
            invoke(
                label,
                os.path.relpath(embedded_path, working_directory),
                working_directory,
                temporary_root,
                0,
            ),
            [
                {"kind": "buffer", "index": 0, "path": "data:（内嵌资源）", "status": "embedded"},
                {"kind": "image", "index": 0, "path": embedded_image, "status": "embedded"},
            ],
            [],
            [],
        )
    check_payload(
        invoke("远程引用独立分类，不联网", str(remote_model), working_directory, temporary_root, 0),
        [
            {"kind": "buffer", "index": 0, "path": "data:（内嵌资源）", "status": "embedded"},
            {"kind": "image", "index": 0, "path": REMOTE_URI, "status": "remote"},
        ],
        [],
        [],
    )
    remote_result = invoke(
        "远程引用中文独立说明，不联网",
        os.path.relpath(remote_model, working_directory),
        working_directory,
        temporary_root,
        0,
        json_output=False,
    )
    require(
        REMOTE_URI in remote_result.stdout
        and "远程" in remote_result.stdout
        and ("未" in remote_result.stdout or "不" in remote_result.stdout),
        "远程引用必须独立说明未检查，不可作为本地缺件或宣称已验证。",
    )
    invalid_result = invoke(
        "不存在的模型为输入错误",
        str(source_directory / "不存在的 模型.gltf"),
        working_directory,
        temporary_root,
        2,
        json_output=False,
    )
    require(bool(invalid_result.stdout or invalid_result.stderr), "输入错误缺少诊断信息。")
    require(snapshot(temporary_root) == original, "完整流程改写了原始模型或已有资源。")
    print("\n烟测通过：齐全 → 缺件 → 补回恢复；绝对/相对路径、内嵌、远程与输入错误均符合预期。")
    print("全流程只读：每阶段模型及已有资源逐字节一致；临时目录将在退出时清理。")


def main() -> int:
    if sys.argv[1:] in (["-h"], ["--help"]):
        print("用法：python scripts/smoke_gltf_path_first_use.py [--help]")
        print("先设置仓库外已存在的 TMPDIR；所有临时文件只写入该目录，结束后自动清理。")
        print("仅使用 Python 标准库，从临时工作目录执行正式检查脚本，不依赖仓库 cwd 或 PYTHONPATH。")
        print("输出完整命令、cwd、退出码、stdout/stderr 和前后内容快照；临时路径统一脱敏。")
        return 0
    if sys.argv[1:]:
        print("参数错误：仅支持 --help。", file=sys.stderr)
        return 2
    configured = os.environ.get("TMPDIR")
    if not configured:
        print("环境错误：请先设置仓库外已存在的 TMPDIR。", file=sys.stderr)
        return 2
    temporary_root = None
    try:
        temporary_parent = Path(configured).expanduser().resolve(strict=True)
        require(
            temporary_parent.is_dir() and not temporary_parent.is_relative_to(ROOT),
            "TMPDIR 必须是仓库之外的已有目录。",
        )
        require(ENTRYPOINT.is_file(), "未找到正式 glTF 依赖检查入口。")
        with tempfile.TemporaryDirectory(prefix="gltf-path-first-use-", dir=temporary_parent) as directory:
            temporary_root = Path(directory)
            run_smoke(temporary_root)
    except (AssertionError, OSError, ValueError, subprocess.SubprocessError) as error:
        message = str(error)
        if temporary_root is not None:
            message = redact(message, temporary_root)
        else:
            message = message.replace(configured, "$TMPDIR")
        print("烟测失败：" + message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
