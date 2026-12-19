#!/usr/bin/env python3
"""Verify the built wheel's installed glTF checker outside the source tree."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
BUFFER_PATH = "几何 资源/三角 缓冲.bin"
IMAGE_PATH = "贴图 资源/木纹 贴图.png"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def run_logged(
    command: list[str],
    name: str,
    output: Path,
    environment: dict[str, str],
    cwd: Path,
    expected_status: int = 0,
) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    log = (
        f"命令：{shlex.join(command)}\n"
        f"工作目录：{cwd}\n"
        f"退出状态：{completed.returncode}\n"
        f"--- 标准输出 ---\n{completed.stdout}"
        f"--- 标准错误 ---\n{completed.stderr}"
    )
    (output / f"{name}.log").write_text(log, encoding="utf-8")
    require(
        completed.returncode == expected_status,
        f"{name} 退出状态为 {completed.returncode}，预期 {expected_status}；详见 {output / f'{name}.log'}",
    )
    return completed


def png_bytes() -> bytes:
    return bytes.fromhex(
        "89504e470d0a1a0a"
        "0000000d4948445200000001000000010802000000907753de"
        "0000000b49444154789c6360d0c8c00000040001a5f64540"
        "0000000049454e44ae426082"
    )


def fixture_document() -> tuple[bytes, bytes]:
    buffer = bytes.fromhex(
        "0000000000000000000000000000803f0000000000000000"
        "000000000000803f0000000000000000000000000000803f"
        "0000000000000000000000000000803f0000000000000000"
        "000000000000803f0000000000000000000000000000803f"
        "000001000200"
    )
    document = {
        "asset": {"version": "2.0", "generator": "SpatialAssetHub installed checker smoke"},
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
        "buffers": [{"uri": quote(BUFFER_PATH, safe="/"), "byteLength": len(buffer)}],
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
        "images": [{"uri": quote(IMAGE_PATH, safe="/")}],
        "textures": [{"source": 0}],
        "materials": [
            {
                "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}},
                "doubleSided": True,
            }
        ],
    }
    return json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8"), buffer


def run() -> Path:
    configured_tmp = os.environ.get("TMPDIR")
    require(bool(configured_tmp), "请先将 TMPDIR 指向临时目录，烟测不会在仓库内创建环境或夹具。")
    temp_root = Path(configured_tmp).expanduser().resolve(strict=True)
    require(temp_root.is_dir(), f"TMPDIR 不是目录：{temp_root}")
    output = Path(tempfile.mkdtemp(prefix="spatial-installed-model-check-", dir=temp_root))
    wheelhouse = output / "wheelhouse"
    wheelhouse.mkdir()
    cache = output / "pip-cache"
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment.pop("PYTHONHOME", None)
    environment["PYTHONNOUSERSITE"] = "1"
    environment["PIP_CACHE_DIR"] = str(cache)
    environment["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    environment["TMPDIR"] = str(temp_root)

    build = run_logged(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--wheel-dir",
            str(wheelhouse),
            str(ROOT / "backend"),
        ],
        "build",
        output,
        environment,
        ROOT,
    )
    wheels = sorted(wheelhouse.glob("spatial_asset_hub_backend-*.whl"))
    require(len(wheels) == 1, f"构建应仅生成一个后端 wheel，实际为：{wheels}")
    wheel = wheels[0]

    venv = output / "venv"
    run_logged(
        [sys.executable, "-m", "venv", str(venv)],
        "venv",
        output,
        environment,
        ROOT,
    )
    python = venv / "bin" / "python"
    entrypoint = venv / "bin" / "spatial-gltf-check"
    run_logged(
        [str(python), "-m", "pip", "install", str(wheel)],
        "install",
        output,
        environment,
        output,
    )
    require(entrypoint.is_file(), f"安装产物缺少正式入口：{entrypoint}")

    fixture_root = output / "模型资料 中文与空格"
    model_directory = fixture_root / "样例 模型"
    (model_directory / Path(BUFFER_PATH).parent).mkdir(parents=True)
    (model_directory / Path(IMAGE_PATH).parent).mkdir(parents=True)
    model = model_directory / "主模型.gltf"
    original, buffer = fixture_document()
    model.write_bytes(original)
    (model_directory / BUFFER_PATH).write_bytes(buffer)
    image = model_directory / IMAGE_PATH
    image.write_bytes(png_bytes())
    workdir = output / "与源码无关的工作目录"
    workdir.mkdir()
    environment["PATH"] = f"{venv / 'bin'}{os.pathsep}{environment.get('PATH', '')}"

    help_output = run_logged(
        [str(entrypoint), "--help"], "installed-help", output, environment, workdir
    )
    require("模型路径" in help_output.stdout and "退出码" in help_output.stdout, "已安装入口帮助信息不符合预期。")

    complete_before = run_logged(
        [str(entrypoint), str(model)], "complete-before-move", output, environment, workdir
    )
    require("[已找到] " + BUFFER_PATH in complete_before.stdout, "完整模型的缓冲文件未被识别。")
    require("[已找到] " + IMAGE_PATH in complete_before.stdout, "完整模型的贴图未被识别。")
    require("本地依赖齐全" in complete_before.stdout, "完整模型未报告依赖齐全。")

    moved_image = output / "移走的木纹贴图.png"
    image.rename(moved_image)
    missing = run_logged(
        [str(entrypoint), str(model)], "missing-image", output, environment, workdir, 1
    )
    require("[已找到] " + BUFFER_PATH in missing.stdout, "缺件状态错误地影响缓冲文件。")
    require("[缺失] " + IMAGE_PATH in missing.stdout, "入口未定位缺失贴图的相对路径。")
    expected_path = str(image)
    require("预期路径：" + expected_path in missing.stdout, "缺件修复提示未给出可复制的预期路径。")
    missing_json = run_logged(
        [str(entrypoint), str(model), "--json"],
        "missing-image-json",
        output,
        environment,
        workdir,
        1,
    )
    payload = json.loads(missing_json.stdout)
    require(payload["missing_files"] == [IMAGE_PATH], f"缺件路径不符：{payload['missing_files']}")
    require(
        payload["repair_items"]
        == [{"model": str(model), "uri": quote(IMAGE_PATH, safe="/"), "expected_path": expected_path}],
        f"缺件修复提示不符：{payload['repair_items']}",
    )
    require(payload["dependencies"] == [
        {"kind": "buffer", "index": 0, "path": BUFFER_PATH, "status": "present"},
        {"kind": "image", "index": 0, "path": IMAGE_PATH, "status": "missing"},
    ], f"依赖状态不符：{payload['dependencies']}")

    moved_image.rename(image)
    restored = run_logged(
        [str(entrypoint), str(model)], "complete-after-restore", output, environment, workdir
    )
    require("[已找到] " + BUFFER_PATH in restored.stdout, "补回贴图后缓冲文件状态异常。")
    require("[已找到] " + IMAGE_PATH in restored.stdout, "补回贴图后未恢复为已找到。")
    require("本地依赖齐全" in restored.stdout, "补回贴图后未恢复为依赖齐全。")
    require(model.read_bytes() == original, "检查过程改写了模型文件。")

    report = {
        "wheel": wheel.name,
        "wheel_sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
        "entrypoint": str(entrypoint),
        "source_tree": str(ROOT),
        "work_directory": str(workdir),
        "fixture_model": str(model),
        "states": [
            {"name": "齐全", "exit_status": complete_before.returncode},
            {"name": "移走贴图", "exit_status": missing.returncode, "missing_files": payload["missing_files"], "repair_items": payload["repair_items"]},
            {"name": "补回贴图", "exit_status": restored.returncode},
        ],
        "logs": sorted(path.name for path in output.glob("*.log")),
    }
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"发行包安装烟测通过；完整证据：{output}")
    print(f"构建 wheel：{wheel.name}（SHA-256 {report['wheel_sha256']}）")
    print(f"安装入口：{entrypoint}")
    print("模型：" + str(model))
    for result in (complete_before, missing, restored):
        print(f"$ {entrypoint} \"{model}\"  # 退出状态 {result.returncode}")
        print(result.stdout, end="")
    print("缺件 JSON 与构建、安装完整日志保存在 report.json 和对应 *.log 文件中。")
    return output


def main() -> int:
    try:
        run()
    except Exception as exc:
        print(f"发行包安装烟测失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
