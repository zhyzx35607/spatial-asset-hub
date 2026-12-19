"""从仓库根目录验证正式 glTF 检查入口的缺件定位与补回恢复。"""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

from smoke_gltf_path_first_use import (
    BUFFER_PATH,
    BUFFER_URI,
    ENTRYPOINT,
    IMAGE_PATH,
    IMAGE_URI,
    ROOT,
    check_payload,
    invoke,
    png_bytes,
    redact,
    require,
    snapshot,
    triangle_document,
    write_document,
)


def run_smoke(temporary_root: Path) -> None:
    source_directory = temporary_root / "中文 模型资源"
    source_directory.mkdir()
    buffer_path = source_directory / BUFFER_PATH
    image_path = source_directory / IMAGE_PATH
    buffer_path.parent.mkdir()
    image_path.parent.mkdir()
    triangle = struct.pack(
        "<9f6f3H", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 0, 1, 2
    ) + b"\x00\x00"
    buffer_path.write_bytes(triangle)
    image_path.write_bytes(png_bytes())
    model = source_directory / "三角 模型.gltf"
    write_document(model, triangle_document(BUFFER_URI, len(triangle), {"uri": IMAGE_URI}))
    original = snapshot(temporary_root)
    initial_payload = None
    staged_image = temporary_root / "暂存 蓝色贴图.png"

    for phase, missing in (("资源齐全", False), ("移走贴图后缺件", True), ("补回贴图后恢复", False)):
        if missing:
            image_path.rename(staged_image)
        elif initial_payload is not None:
            staged_image.rename(image_path)
            require(snapshot(temporary_root) == original, "补回后内容与初始资源不一致。")
        dependencies = [
            {"kind": "buffer", "index": 0, "path": BUFFER_PATH, "status": "present"},
            {
                "kind": "image",
                "index": 0,
                "path": IMAGE_PATH,
                "status": "missing" if missing else "present",
            },
        ]
        repair_items = (
            [{"model": str(model), "uri": IMAGE_URI, "expected_path": str(image_path)}]
            if missing
            else []
        )
        result = invoke(
            f"仓库根目录，{phase}", str(model), ROOT, temporary_root, int(missing)
        )
        require(not result.stderr, f"{phase}不应产生标准错误输出。")
        payload = check_payload(
            result, dependencies, [IMAGE_PATH] if missing else [], repair_items
        )
        require(payload.get("model") == str(model), "检查结果未指向真实模型的绝对路径。")
        require(payload.get("filename") == model.name, "检查结果的模型文件名不符。")
        if initial_payload is None:
            initial_payload = payload
        elif not missing:
            require(payload == initial_payload, "补回贴图后的检查结果与初始结果不一致。")

    require(snapshot(temporary_root) == original, "完整流程改写了原始模型或已有资源。")
    print("\n烟测通过：仓库根目录正式入口完成齐全 0 → 缺件 1 → 补回恢复 0。")
    print("缺失相对路径与补件绝对路径准确；检查全程只读，临时目录将在退出时清理。")


def main() -> int:
    if sys.argv[1:] in (["-h"], ["--help"]):
        print("用法：python scripts/smoke_spatial_current_ci_recovery.py [--help]")
        print("先设置仓库外已存在的 TMPDIR；所有临时文件只写入该目录，结束后自动清理。")
        print("复用既有夹具和只读断言，从仓库根目录调用正式 glTF 检查入口验证缺件与补回。")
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
        with tempfile.TemporaryDirectory(
            prefix="spatial-current-ci-recovery-", dir=temporary_parent
        ) as directory:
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
