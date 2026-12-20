#!/usr/bin/env python3
"""验证 glTF 贴图缺失后恢复时，依赖检查 CLI 状态正确回归。"""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "spatial_asset_hub" / "asset_models" / "gltf_dependencies.py"
BUFFER_PATH = "geometry/triangle.bin"
IMAGE_PATH = "textures/albedo.png"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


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


def triangle_document(byte_length: int) -> dict:
    return {
        "asset": {"version": "2.0", "generator": "spatial asset CI recovery smoke"},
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
        "buffers": [{"uri": BUFFER_PATH, "byteLength": byte_length}],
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
        "images": [{"uri": IMAGE_PATH}],
        "textures": [{"source": 0}],
        "materials": [
            {
                "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}},
                "doubleSided": True,
            }
        ],
    }


def require_model_links(model: Path, model_bytes: bytes, buffer: Path, buffer_bytes: bytes) -> None:
    require(model.read_bytes() == model_bytes, "检查流程改写了 glTF 模型文件。")
    require(buffer.read_bytes() == buffer_bytes, "检查流程改写或移走了几何 buffer。")
    document = json.loads(model_bytes)
    primitive = document["meshes"][0]["primitives"][0]
    require(primitive.get("material") == 0, "三角形未关联预期材质。")
    require(
        document["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["index"] == 0,
        "材质未关联预期贴图。",
    )
    require(
        document["textures"][0]["source"] == 0
        and document["images"][0]["uri"] == IMAGE_PATH,
        "材质贴图未关联待恢复的图片文件。",
    )


def inspect(model: Path, working_directory: Path, temporary_root: Path, expected_exit: int) -> dict:
    environment = os.environ.copy()
    environment["TMPDIR"] = str(temporary_root)
    command = [sys.executable, "-I", "-B", str(ENTRYPOINT), str(model), "--json"]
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
    require(
        result.returncode == expected_exit,
        f"检查器退出码应为 {expected_exit}，实际为 {result.returncode}；"
        f"诊断：{(result.stderr or result.stdout).strip() or '无输出'}",
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"检查器未输出有效 JSON：{result.stdout[:400]!r}") from exc
    require(isinstance(payload, dict), "检查器 JSON 顶层不是对象。")
    return payload


def require_state(payload: dict, status: str, missing: bool) -> None:
    expected_dependencies = [
        {"kind": "buffer", "index": 0, "path": BUFFER_PATH, "status": "present"},
        {"kind": "image", "index": 0, "path": IMAGE_PATH, "status": status},
    ]
    require(
        payload.get("dependencies") == expected_dependencies,
        f"贴图状态应为“{status}”，实际依赖为 {payload.get('dependencies')!r}。",
    )
    expected_missing = [IMAGE_PATH] if missing else []
    require(
        payload.get("missing_files") == expected_missing,
        f"缺失文件列表应为 {expected_missing!r}，实际为 {payload.get('missing_files')!r}。",
    )
    missing_text = payload.get("missing_text")
    require(isinstance(missing_text, str), "检查器缺少中文缺失提示。")
    if missing:
        require(
            IMAGE_PATH in missing_text,
            f"中文缺失提示未列出 {IMAGE_PATH}：{missing_text!r}",
        )
    else:
        require("未发现缺失文件" in missing_text, f"完整状态提示不明确：{missing_text!r}")


def run_smoke() -> None:
    configured_tmpdir = os.environ.get("TMPDIR", "")
    require(bool(configured_tmpdir), "必须设置指向仓库外现有目录的 TMPDIR。")
    temporary_parent = Path(configured_tmpdir).expanduser().resolve()
    require(temporary_parent.is_dir(), f"TMPDIR 不是已存在的目录：{temporary_parent}")
    require(
        not temporary_parent.is_relative_to(ROOT),
        f"TMPDIR 必须位于仓库外：{temporary_parent}",
    )

    with tempfile.TemporaryDirectory(prefix="spatial-asset-ci-recovery-", dir=temporary_parent) as name:
        temporary_root = Path(name)
        working_directory = temporary_root / "cli-workdir"
        model_directory = temporary_root / "model"
        buffer = model_directory / BUFFER_PATH
        image = model_directory / IMAGE_PATH
        model = model_directory / "scene.gltf"
        working_directory.mkdir()
        buffer.parent.mkdir(parents=True)
        image.parent.mkdir(parents=True)

        buffer_bytes = struct.pack(
            "<9f6f3H", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 0, 1, 2
        ) + b"\x00\x00"
        model_bytes = (
            json.dumps(triangle_document(len(buffer_bytes)), ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")
        image_bytes = png_bytes()
        model.write_bytes(model_bytes)
        buffer.write_bytes(buffer_bytes)
        image.write_bytes(image_bytes)

        complete = inspect(model, working_directory, temporary_root, 0)
        require_state(complete, "present", missing=False)
        require_model_links(model, model_bytes, buffer, buffer_bytes)
        print("资源齐全：退出码 0，buffer 与贴图均为 present，模型已关联材质及贴图。", flush=True)

        parked_image = temporary_root / "parked-albedo.png"
        image.rename(parked_image)
        missing = inspect(model, working_directory, temporary_root, 1)
        require_state(missing, "missing", missing=True)
        repair_items = missing.get("repair_items")
        expected_repair_items = [
            {"model": str(model), "uri": IMAGE_PATH, "expected_path": str(image)}
        ]
        require(
            repair_items == expected_repair_items,
            f"修复清单应为 {expected_repair_items!r}，实际为 {repair_items!r}。",
        )
        repair_text = missing.get("repair_text")
        expected_repair_lines = {f"模型：{model}", f"引用 URI：{IMAGE_PATH}", f"预期路径：{image}"}
        require(
            isinstance(repair_text, str) and expected_repair_lines.issubset(repair_text.splitlines()),
            f"中文修复说明未准确列出模型、引用 URI 和预期路径：{repair_text!r}",
        )
        require_model_links(model, model_bytes, buffer, buffer_bytes)
        print(f"移走贴图：退出码 1，{BUFFER_PATH} 仍为 present。", flush=True)
        print(missing["missing_text"], flush=True)

        parked_image.rename(image)
        require(image.read_bytes() == image_bytes, "移回贴图后内容与原始字节不一致。")
        restored = inspect(model, working_directory, temporary_root, 0)
        require_state(restored, "present", missing=False)
        require_model_links(model, model_bytes, buffer, buffer_bytes)
        require(restored == complete, "恢复后的检查结果未与初始完整状态一致。")
        print(
            f"修复后：退出码 0，{IMAGE_PATH} 与 {BUFFER_PATH} 均为 present，"
            "未发现缺失文件，模型/材质关联保持不变。",
            flush=True,
        )


def main() -> int:
    try:
        run_smoke()
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"失败诊断：{exc}", file=sys.stderr)
        return 1
    print("空间资产 CI 恢复 smoke 通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
