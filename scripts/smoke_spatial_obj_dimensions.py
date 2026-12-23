#!/usr/bin/env python3
"""在临时虚拟环境中调用正式 OBJ 尺寸 CLI 并核对只读行为。"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples" / "obj_dimensions"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def snapshot(directory: Path) -> dict[str, tuple[str, bytes | str]]:
    contents: dict[str, tuple[str, bytes | str]] = {}
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory).as_posix()
        if path.is_symlink():
            contents[relative] = ("symlink", os.readlink(path))
        elif path.is_file():
            contents[relative] = ("file", path.read_bytes())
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
    expected_exit: int,
    timeout: int = 180,
) -> subprocess.CompletedProcess[str]:
    print(f"\n[{label}]\n命令：{shlex.join(command)}", flush=True)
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
    print(f"退出码：{result.returncode}", flush=True)
    require(
        result.returncode == expected_exit,
        f"{label}：预期退出码 {expected_exit}，实际 {result.returncode}。\n"
        f"stdout：{result.stdout}\nstderr：{result.stderr}",
    )
    return result


def install_package(temporary_root: Path, environment: dict[str, str]) -> Path:
    virtualenv = temporary_root / "venv"
    run_checked(
        [sys.executable, "-m", "venv", str(virtualenv)],
        cwd=ROOT,
        environment=environment,
        label="创建临时虚拟环境",
        expected_exit=0,
        timeout=60,
    )
    virtualenv_python = virtualenv / "bin" / "python"
    require(virtualenv_python.is_file(), f"虚拟环境 Python 不存在：{virtualenv_python}")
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
        label="安装仓库正式后端包",
        expected_exit=0,
        timeout=300,
    )
    command = virtualenv / "bin" / "spatial-obj-dimensions"
    require(command.is_file(), f"正式 CLI 未安装：{command}")
    return command


def create_temporary_assets(directory: Path) -> None:
    directory.mkdir(parents=True)
    model = FIXTURES / "known-1000-edge.obj"
    (directory / "model.obj").write_bytes(
        model.read_bytes() + b"\nmtllib model.mtl\n"
    )
    (directory / "model.mtl").write_text(
        "newmtl smoke-material\nmap_Kd checker.ppm\n", encoding="utf-8"
    )
    (directory / "checker.ppm").write_text(
        "P3\n1 1\n255\n255 255 255\n", encoding="ascii"
    )


def main() -> int:
    require(FIXTURES.is_dir(), f"缺少 OBJ 尺寸样例目录：{FIXTURES}")
    tmpdir_value = os.environ.get("TMPDIR")
    require(tmpdir_value, "请先将 TMPDIR 设置为专用临时目录，再运行 OBJ 尺寸烟测。")
    temporary_parent = Path(tmpdir_value).expanduser().resolve()
    temporary_parent.mkdir(parents=True, exist_ok=True)

    fixtures_before = snapshot(FIXTURES)
    with tempfile.TemporaryDirectory(
        prefix="spatial-obj-dimensions-", dir=temporary_parent
    ) as name:
        temporary_root = Path(name)
        environment = clean_environment(temporary_root)
        temporary_assets = temporary_root / "assets"
        create_temporary_assets(temporary_assets)
        temporary_assets_before = snapshot(temporary_assets)
        try:
            cli = install_package(temporary_root, environment)

            millimetres = run_checked(
                [str(cli), str(FIXTURES), "--unit", "mm"],
                cwd=temporary_root,
                environment=environment,
                label="明确毫米单位并测量样例",
                expected_exit=1,
            )
            require(
                "源单位：mm；显示尺寸已换算为米。" in millimetres.stdout,
                "毫米场景未说明已换算为米。",
            )
            require(
                "文件：known-1000-edge.obj" in millimetres.stdout
                and "包围盒尺寸：X 1 米，Y 1 米，Z 1 米" in millimetres.stdout,
                "1000 坐标单位加 --unit mm 后未显示为 1 米。",
            )
            require(
                "文件：negative-coordinates.obj" in millimetres.stdout
                and "包围盒尺寸：X 0.04 米，Y 0.02 米，Z 0.015 米" in millimetres.stdout,
                "全为负坐标的模型尺寸计算不正确。",
            )
            require(
                "无法测量：empty-vertices.obj：OBJ 文件没有顶点" in millimetres.stderr,
                "空顶点 OBJ 未报告可定位的测量错误。",
            )
            require(
                "文件：planar.obj" in millimetres.stdout
                and "包围盒尺寸：X 0.01 米，Y 0.005 米，Z 0 米" in millimetres.stdout,
                "有效 OBJ 未因空顶点文件错误而中止。",
            )

            model_units = run_checked(
                [str(cli), str(FIXTURES)],
                cwd=temporary_root,
                environment=environment,
                label="不声明单位时保持模型单位",
                expected_exit=1,
            )
            require(
                "源单位：未指定；尺寸仅表示模型坐标单位。" in model_units.stdout,
                "未声明单位时未明确提示模型坐标单位。",
            )
            require(
                "包围盒尺寸：X 1000 模型单位，Y 1000 模型单位，Z 1000 模型单位"
                in model_units.stdout,
                "未声明单位时未保留 1000 的模型坐标数值。",
            )
            require(
                "米" not in model_units.stdout and "毫米" not in model_units.stdout,
                "未声明单位时错误推断了米或毫米。",
            )

            target = run_checked(
                [
                    str(cli),
                    str(temporary_assets),
                    "--unit",
                    "mm",
                    "--target-size",
                    "500",
                    "900",
                    "800",
                ],
                cwd=temporary_root,
                environment=environment,
                label="逐轴比较目标空间",
                expected_exit=0,
            )
            require(
                "目标空间：X 0.5 米，Y 0.9 米，Z 0.8 米" in target.stdout,
                "目标空间未按输入单位换算并逐轴显示。",
            )
            for message in (
                "X 轴超出 0.5 米",
                "Y 轴超出 0.1 米",
                "Z 轴超出 0.2 米",
            ):
                require(message in target.stdout, f"目标空间比较遗漏：{message}")
            require(not target.stderr, f"有效临时资产不应产生错误：{target.stderr}")
        finally:
            require(
                snapshot(FIXTURES) == fixtures_before,
                "仓库 OBJ 样例在烟测后发生变化。",
            )
            require(
                snapshot(temporary_assets) == temporary_assets_before,
                "临时 OBJ、MTL 或贴图在烟测后发生变化。",
            )
            print("\n只读核对：样例及临时 OBJ/MTL/贴图字节均保持不变。")
    print("OBJ 尺寸烟测通过：单位换算、负坐标、目标空间和空文件隔离均已核对。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, subprocess.SubprocessError, ValueError) as error:
        print(f"OBJ 尺寸烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
