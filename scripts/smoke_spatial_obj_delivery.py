#!/usr/bin/env python3
"""仅用标准库，调用正式 CLI 验证 OBJ 依赖检查和真实 ZIP 交付。"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples" / "obj_delivery"
MANIFEST = "交付清单.txt"
DEPENDENCY_FIELDS = {"kind", "source", "line", "reference", "path", "status", "reason"}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def snapshot(directory: Path) -> dict[str, tuple[str, bytes | str]]:
    contents = {}
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory).as_posix()
        if path.is_symlink():
            contents[relative] = ("symlink", os.readlink(path))
        elif path.is_file():
            contents[relative] = ("file", path.read_bytes())
    return contents


def invoke(
    label: str,
    model: Path,
    asset_root: Path,
    output: Path,
    expected_exit: int,
    temporary_root: Path,
) -> dict:
    command = [
        sys.executable, "-m", "spatial_asset_hub.asset_models.obj_dependencies",
        str(model), "--root", str(asset_root), "--output", str(output), "--json",
    ]
    print(f"\n[{label}]\n命令：{shlex.join(command)}", flush=True)
    environment = os.environ.copy()
    environment.update(TMPDIR=str(temporary_root), PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run(
        command, cwd=ROOT, env=environment, capture_output=True,
        text=True, encoding="utf-8", timeout=30, check=False,
    )
    print(f"退出码：{result.returncode}", flush=True)
    require(
        result.returncode == expected_exit,
        f"{label}：预期退出码 {expected_exit}，实际 {result.returncode}。\n"
        f"stdout：{result.stdout}\nstderr：{result.stderr}",
    )
    if expected_exit == 2:
        require("错误" in result.stderr, f"{label}：输入输出错误缺少中文说明。")
        print(result.stderr.strip())
        return {}
    report = json.loads(result.stdout)
    require(isinstance(report, dict), f"{label}：CLI 未返回 JSON 对象。")
    require(
        {"ready", "model_path", "dependencies", "repair_text"} <= report.keys(),
        f"{label}：JSON 缺少核心报告字段。",
    )
    require(report["ready"] is (expected_exit == 0), f"{label}：ready 与退出码不一致。")
    require(
        report["model_path"] == model.relative_to(asset_root).as_posix(),
        f"{label}：model_path 未保留根目录内相对路径。",
    )
    require(isinstance(report["dependencies"], list), f"{label}：dependencies 不是列表。")
    require(isinstance(report["repair_text"], str), f"{label}：repair_text 不是文本。")
    for dependency in report["dependencies"]:
        require(
            isinstance(dependency, dict) and DEPENDENCY_FIELDS <= dependency.keys(),
            f"{label}：依赖记录缺少来源、路径或状态。",
        )
        require(
            dependency["kind"] in {"material", "texture"}
            and isinstance(dependency["line"], int) and dependency["line"] > 0
            and all(isinstance(dependency[field], str) for field in DEPENDENCY_FIELDS - {"line"}),
            f"{label}：依赖字段类型或行号无效。",
        )
        print(
            f"依赖：{dependency['kind']} {dependency['source']}:{dependency['line']}"
            f" → {dependency['reference']} → {dependency['path']} [{dependency['status']}]"
        )
        if dependency["status"] != "present":
            require(bool(dependency["reason"]), f"{label}：不可交付依赖缺少原因。")
            for detail in (
                f"{dependency['source']}:{dependency['line']}",
                dependency["reference"], dependency["path"],
            ):
                require(detail in report["repair_text"], f"{label}：补件文本遗漏 {detail}。")
    require(output.is_file() if expected_exit == 0 else not output.exists(), f"{label}：ZIP 生成状态错误。")
    return report


def inspect_archive(archive_path: Path, asset_root: Path, extracted: Path, report: dict) -> None:
    expected_files = {"model.obj", "materials/model.mtl", "textures/checker.ppm"}
    with ZipFile(archive_path) as archive:
        members = archive.namelist()
        print("归档成员：" + "、".join(members))
        require(archive.testzip() is None, "交付 ZIP 存在损坏成员。")
        require(len(members) == len(set(members)), "交付 ZIP 存在重复成员。")
        require(set(members) == expected_files | {MANIFEST}, f"交付 ZIP 成员不符：{members}")
        for member in archive.infolist():
            relative = PurePosixPath(member.filename)
            require(
                not relative.is_absolute() and ".." not in relative.parts
                and "\\" not in member.filename and not stat.S_ISLNK(member.external_attr >> 16),
                f"交付 ZIP 包含不安全路径或符号链接：{member.filename}",
            )
        extracted.mkdir()
        archive.extractall(extracted)
    for relative in expected_files:
        require(
            (extracted / relative).read_bytes() == (asset_root / relative).read_bytes(),
            f"归档改变了源文件字节：{relative}",
        )
    manifest = (extracted / MANIFEST).read_text(encoding="utf-8")
    require("OBJ 交付清单" in manifest and "主模型：model.obj" in manifest, "归档缺少中文交付清单。")
    require(all(relative in manifest for relative in expected_files), "交付清单遗漏归档文件。")
    require(len(report["dependencies"]) == 2, "完整样例应找到一个材质和一个贴图引用。")
    for dependency in report["dependencies"]:
        require(dependency["status"] == "present", "完整样例仍有不可交付引用。")
        source = extracted / dependency["source"]
        source_lines = source.read_text(encoding="utf-8-sig").splitlines()
        require(
            dependency["line"] <= len(source_lines)
            and dependency["reference"] in source_lines[dependency["line"] - 1],
            "报告的来源行号与解压文件不一致。",
        )
        resolved = (source.parent / dependency["reference"]).resolve()
        require(resolved.is_relative_to(extracted.resolve()), "解压后的相对引用越界。")
        require(
            resolved == (extracted / dependency["path"]).resolve() and resolved.is_file(),
            f"解压后的相对引用无法解析：{dependency['reference']}",
        )
        require(
            f"{dependency['source']}:{dependency['line']}" in manifest
            and dependency["reference"] in manifest,
            "交付清单遗漏引用来源。",
        )
    print("真实解压：源字节一致，OBJ → MTL → 贴图的相对引用均可解析。")


def main() -> int:
    require(FIXTURES.is_dir(), f"缺少交付样例目录：{FIXTURES}")
    fixtures_before = snapshot(FIXTURES)
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()
    with tempfile.TemporaryDirectory(prefix="spatial-obj-delivery-", dir=temporary_parent) as name:
        temporary_root = Path(name)
        sources = temporary_root / "sources"
        shutil.copytree(FIXTURES, sources / "examples")
        safety_root = sources / "safety"
        safety_root.mkdir()
        (sources / "parent-sentinel.mtl").write_bytes(b"newmtl parent-sentinel\n# do not collect\n")
        (sources / "parent-sentinel.ppm").write_bytes(b"P3\n1 1\n255\n255 0 0\n")
        (safety_root / "linked.mtl").symlink_to("../parent-sentinel.mtl")
        (safety_root / "linked.ppm").symlink_to("../parent-sentinel.ppm")
        (safety_root / "linked-directory").symlink_to("..", target_is_directory=True)
        unsafe_cases = [
            ("outside-material", "material", "../parent-sentinel.mtl", "blocked"),
            ("outside-texture", "texture", "../parent-sentinel.ppm", "blocked"),
            ("remote-material", "material", "https://obj-delivery.invalid/model.mtl", "remote"),
            ("remote-texture", "texture", "https://obj-delivery.invalid/checker.ppm", "remote"),
            ("symlink-material", "material", "linked.mtl", "blocked"),
            ("symlink-texture", "texture", "linked.ppm", "blocked"),
            ("symlink-directory", "material", "linked-directory/parent-sentinel.mtl", "blocked"),
        ]
        for label, kind, reference, _status in unsafe_cases:
            material = reference
            if kind == "texture":
                material = f"{label}.mtl"
                (safety_root / material).write_text(f"newmtl smoke\nmap_Kd {reference}\n", encoding="utf-8")
            (safety_root / f"{label}.obj").write_text(
                f"mtllib {material}\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8",
            )
        sources_before = snapshot(sources)
        try:
            complete = sources / "examples" / "complete"
            archive_path = temporary_root / "complete.zip"
            report = invoke("完整交付", complete / "model.obj", complete, archive_path, 0, temporary_root)
            inspect_archive(archive_path, complete, temporary_root / "extracted", report)
            for scenario, kind in (("missing_mtl", "material"), ("missing_texture", "texture")):
                asset_root = sources / "examples" / scenario
                report = invoke(
                    scenario, asset_root / "model.obj", asset_root,
                    temporary_root / f"{scenario}.zip", 1, temporary_root,
                )
                require(
                    any(item["kind"] == kind and item["status"] == "missing" for item in report["dependencies"]),
                    f"{scenario}：未定位缺失的 {kind} 及其来源、预期路径。",
                )
            for label, kind, reference, status in unsafe_cases:
                report = invoke(
                    label, safety_root / f"{label}.obj", safety_root,
                    temporary_root / f"{label}.zip", 1, temporary_root,
                )
                require(
                    any(
                        item["kind"] == kind and item["reference"] == reference and item["status"] == status
                        for item in report["dependencies"]
                    ),
                    f"{label}：未安全阻断引用 {reference}。",
                )
            missing_output = temporary_root / "missing-input.zip"
            invoke("输入不存在", complete / "not-found.obj", complete, missing_output, 2, temporary_root)
            require(not missing_output.exists(), "输入错误仍生成了 ZIP。")
            archive_before = archive_path.read_bytes()
            invoke("拒绝覆盖已有 ZIP", complete / "model.obj", complete, archive_path, 2, temporary_root)
            require(archive_path.read_bytes() == archive_before, "已存在的交付 ZIP 被覆盖。")
        finally:
            require(snapshot(sources) == sources_before, "输入文件、符号链接或父目录哨兵发生变化。")
            require(snapshot(FIXTURES) == fixtures_before, "仓库交付样例的源字节发生变化。")
            print("\n只读核对：仓库样例、全部输入源字节及父目录哨兵均保持不变。")
    print("OBJ 交付烟测通过：真实 ZIP、中文清单、相对引用、缺件阻断和退出码 0/1/2。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"OBJ 交付烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
