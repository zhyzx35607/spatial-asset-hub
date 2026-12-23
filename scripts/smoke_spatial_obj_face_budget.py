#!/usr/bin/env python3
"""Run the installed OBJ face-budget CLI against temporary OBJ files."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def snapshot(directory: Path) -> dict[str, bytes | str]:
    contents: dict[str, bytes | str] = {}
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory).as_posix()
        if path.is_symlink():
            contents[relative] = os.readlink(path)
        elif path.is_file():
            contents[relative] = path.read_bytes()
    return contents


def clean_environment(temporary_root: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment.update(
        TMPDIR=str(temporary_root),
        PYTHONDONTWRITEBYTECODE="1",
        PIP_DISABLE_PIP_VERSION_CHECK="1",
    )
    return environment


def run_checked(
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str],
    label: str,
    expected_exit: int = 0,
    timeout: int = 300,
) -> subprocess.CompletedProcess[str]:
    print(f"\n[{label}]\nCommand: {shlex.join(command)}", flush=True)
    result = subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )
    require(
        result.returncode == expected_exit,
        f"{label}: expected exit {expected_exit}, got {result.returncode}.\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
    )
    return result


def install_cli(temporary_root: Path, environment: dict[str, str]) -> Path:
    virtualenv = temporary_root / "venv"
    run_checked(
        [sys.executable, "-m", "venv", str(virtualenv)],
        cwd=ROOT,
        environment=environment,
        label="Create isolated CLI environment",
        timeout=60,
    )
    virtualenv_python = virtualenv / "bin" / "python"
    require(virtualenv_python.is_file(), f"venv Python is missing: {virtualenv_python}")
    run_checked(
        [
            str(virtualenv_python),
            "-m",
            "pip",
            "install",
            "--no-cache-dir",
            "--no-deps",
            str(ROOT / "backend"),
        ],
        cwd=ROOT,
        environment=environment,
        label="Install repository backend package",
    )
    cli = virtualenv / "bin" / "spatial-obj-face-budget"
    require(cli.is_file(), f"Official face-budget CLI is missing: {cli}")
    return cli


def write_obj(path: Path, face_sizes: tuple[int, ...]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# Synthetic OBJ: {path.name}"]
    vertex_index = 1
    for _ in range(sum(face_sizes)):
        lines.append(f"v {vertex_index} 0 0")
        vertex_index += 1
    vertex_index = 1
    for face_size in face_sizes:
        indexes = range(vertex_index, vertex_index + face_size)
        lines.append("f " + " ".join(str(index) for index in indexes))
        vertex_index += face_size
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def create_fixtures(root: Path) -> dict[str, tuple[int, int, int]]:
    fixtures = {
        "中文 目录/超大 模型.obj": (9, 2, 5),
        "English folder/medium model.obj": (7, 2, 3),
        "边界 测试/预算相等.obj": (6, 2, 2),
        "small model.obj": (3, 1, 1),
    }
    face_sizes = {
        "中文 目录/超大 模型.obj": (5, 4),
        "English folder/medium model.obj": (4, 3),
        "边界 测试/预算相等.obj": (3, 3),
        "small model.obj": (3,),
    }
    for relative, sizes in face_sizes.items():
        write_obj(root / relative, sizes)
    return fixtures


def parse_records(output: str) -> list[tuple[str, int, int, int]]:
    records: list[tuple[str, int, int, int]] = []
    current: dict[str, str] = {}
    for line in output.splitlines():
        if line.startswith("文件："):
            if current:
                records.append(
                    (
                        current["path"],
                        int(current["vertices"]),
                        int(current["faces"]),
                        int(current["triangles"]),
                    )
                )
            current = {"path": line.removeprefix("文件：")}
        elif line.startswith("顶点数："):
            current["vertices"] = line.removeprefix("顶点数：")
        elif line.startswith("多边形面数："):
            current["faces"] = line.removeprefix("多边形面数：")
        elif line.startswith("估算三角面数："):
            current["triangles"] = line.removeprefix("估算三角面数：")
    if current:
        records.append(
            (
                current["path"],
                int(current["vertices"]),
                int(current["faces"]),
                int(current["triangles"]),
            )
        )
    return records


def main() -> int:
    tmpdir_value = os.environ.get("TMPDIR")
    require(tmpdir_value, "Set TMPDIR to a dedicated temporary directory before running this smoke.")
    temporary_parent = Path(tmpdir_value).expanduser().resolve()
    temporary_parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix="spatial-obj-face-budget-", dir=temporary_parent
    ) as name:
        temporary_root = Path(name)
        environment = clean_environment(temporary_root)
        assets = temporary_root / "临时 资产"
        expected = create_fixtures(assets)
        assets_before = snapshot(assets)

        cli = install_cli(temporary_root, environment)
        complete = run_checked(
            [str(cli), str(assets)],
            cwd=temporary_root,
            environment=environment,
            label="Scan all temporary OBJ assets",
        )
        records = parse_records(complete.stdout)

        expected_order = sorted(expected, key=lambda relative: expected[relative][2], reverse=True)
        actual_order = [record[0] for record in records]
        require(
            actual_order == expected_order,
            f"OBJ results are not in descending estimated-triangle order: {actual_order}",
        )
        for relative, vertex_count, face_count, triangle_count in records:
            require(
                expected[relative] == (vertex_count, face_count, triangle_count),
                f"Wrong counts for {relative}: {(vertex_count, face_count, triangle_count)}",
            )

        require(
            sum(record[3] for record in records) == 11,
            "Estimated triangle total should equal the fixture sum of 11.",
        )
        require(not complete.stderr, f"Valid temporary OBJ files produced errors: {complete.stderr}")

        budgeted = run_checked(
            [str(cli), str(assets), "--max-triangles", "2"],
            cwd=temporary_root,
            environment=environment,
            label="Filter temporary OBJ assets above a triangle budget of 2",
        )
        budget_records = parse_records(budgeted.stdout)
        require(
            [record[0] for record in budget_records] == expected_order[:2],
            f"Budget filtering did not return only over-budget models: {budget_records}",
        )
        equality_path = "边界 测试/预算相等.obj"
        require(
            equality_path not in budgeted.stdout and "超出预算：2 个 OBJ 文件" in budgeted.stdout,
            "A model exactly at the triangle budget was incorrectly flagged.",
        )
        require(not budgeted.stderr, f"Valid temporary OBJ files produced errors: {budgeted.stderr}")

        all_pass = run_checked(
            [str(cli), str(assets), "--max-triangles", "5"],
            cwd=temporary_root,
            environment=environment,
            label="Confirm all temporary OBJ assets meet a budget of 5",
        )
        require(
            not parse_records(all_pass.stdout)
            and "全部达标：4 个 OBJ 文件" in all_pass.stdout,
            f"Expected a clear all-assets-pass result: {all_pass.stdout}",
        )
        require(not all_pass.stderr, f"Valid temporary OBJ files produced errors: {all_pass.stderr}")

        empty_assets = temporary_root / "空目录"
        empty_assets.mkdir()
        no_assets = run_checked(
            [str(cli), str(empty_assets), "--max-triangles", "2"],
            cwd=temporary_root,
            environment=environment,
            label="Confirm an empty directory reports no matching OBJ assets",
            expected_exit=1,
        )
        require(
            "未发现 OBJ 文件" in no_assets.stderr,
            f"Expected a clear no-OBJ result: {no_assets.stderr}",
        )

        unreadable_assets = temporary_root / "损坏 文件"
        unreadable_assets.mkdir()
        (unreadable_assets / "坏模型.obj").write_text(
            "v 0 0 0\nf 1 2 3\n", encoding="utf-8"
        )
        unreadable = run_checked(
            [str(cli), str(unreadable_assets), "--max-triangles", "2"],
            cwd=temporary_root,
            environment=environment,
            label="Confirm malformed OBJ input is reported as unreadable, not zero faces",
            expected_exit=1,
        )
        require(
            "无法读取：坏模型.obj" in unreadable.stderr
            and "读取失败：1 个 OBJ 文件" in unreadable.stderr
            and "没有可确认的预算结果" in unreadable.stdout,
            f"Unreadable OBJ was not clearly separated from scanned assets.\n"
            f"stdout:\n{unreadable.stdout}\nstderr:\n{unreadable.stderr}",
        )
        require(snapshot(assets) == assets_before, "Smoke modified a source OBJ file.")

    print("OBJ face-budget CLI smoke passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
