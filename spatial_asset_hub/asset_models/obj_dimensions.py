"""只读批量测量 OBJ 模型包围盒尺寸。"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from .geometry import _parse_obj

UNIT_FACTORS = {"mm": 0.001, "cm": 0.01, "m": 1.0}
AXES = ("X", "Y", "Z")


class _ChineseArgumentParser(argparse.ArgumentParser):
    def format_help(self) -> str:
        return super().format_help().replace("usage: ", "用法：", 1)

    def error(self, message: str) -> None:
        self.exit(2, "错误：命令参数无效，请使用 --help 查看用法。\n")


def _format(value: float) -> str:
    return format(value, ".12g")


def _measure(path: Path) -> tuple[int, tuple[float, float, float]]:
    vertices, _triangles = _parse_obj(path.read_bytes())
    if not vertices:
        raise ValueError("OBJ 文件没有顶点，无法测量尺寸。")
    dimensions = tuple(
        max(vertex[axis] for vertex in vertices) - min(vertex[axis] for vertex in vertices)
        for axis in range(3)
    )
    if not all(math.isfinite(value) for value in dimensions):
        raise ValueError("模型坐标范围过大，无法测量尺寸。")
    return len(vertices), dimensions


def _display_size(values: tuple[float, float, float], label: str) -> str:
    return "，".join(f"{axis} {_format(value)} {label}" for axis, value in zip(AXES, values))


def _scan(root: Path, unit: str | None, target_size: tuple[float, float, float] | None) -> int:
    factor = UNIT_FACTORS[unit] if unit else 1.0
    label = "米" if unit else "模型单位"
    if unit:
        print(f"源单位：{unit}；显示尺寸已换算为米。")
    else:
        print("源单位：未指定；尺寸仅表示模型坐标单位。")
    files = sorted(
        (path for path in root.rglob("*") if path.suffix.lower() == ".obj"),
        key=lambda path: path.relative_to(root).as_posix().casefold(),
    )
    if not files:
        print(f"未发现 OBJ 文件：{root}", file=sys.stderr)
        return 1

    failures = 0
    for path in files:
        relative = path.relative_to(root).as_posix()
        try:
            if path.is_symlink():
                raise ValueError("符号链接不是可测量的普通文件。")
            if not path.is_file():
                raise ValueError("路径不是普通文件。")
            vertex_count, raw_dimensions = _measure(path)
        except (OSError, ValueError) as exc:
            print(f"无法测量：{relative}：{exc}", file=sys.stderr)
            failures += 1
            continue

        dimensions = tuple(value * factor for value in raw_dimensions)
        print(f"文件：{relative}")
        print(f"顶点数：{vertex_count}")
        print(f"包围盒尺寸：{_display_size(dimensions, label)}")
        if target_size is not None:
            target = tuple(value * factor for value in target_size)
            print(f"目标空间：{_display_size(target, label)}")
            for axis, raw_dimension, raw_target in zip(AXES, raw_dimensions, target_size):
                if raw_dimension > raw_target:
                    excess = (raw_dimension - raw_target) * factor
                    print(f"{axis} 轴超出 {_format(excess)} {label}")
                else:
                    print(f"{axis} 轴未超出")
        print()

    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = _ChineseArgumentParser(
        description="批量只读测量 OBJ 模型的三轴包围盒，并可核对目标空间尺寸。",
        epilog="尺寸按当前模型坐标轴比较，不计算旋转后的摆放方案或几何碰撞；测量不会改写源文件。",
        add_help=False,
    )
    parser._positionals.title = "位置参数"
    parser._optionals.title = "选项"
    parser.add_argument("asset_dir", metavar="资产目录", help="递归扫描此目录中的 OBJ 文件")
    parser.add_argument(
        "--unit", choices=tuple(UNIT_FACTORS), metavar="{mm,cm,m}",
        help="明确声明 OBJ 坐标的源单位，并将尺寸与目标空间统一显示为米",
    )
    parser.add_argument(
        "--target-size", nargs=3, type=float, metavar=("X", "Y", "Z"),
        help="目标空间 X、Y、Z 尺寸；使用与 OBJ 坐标相同的单位",
    )
    parser.add_argument("-h", "--help", action="help", help="显示中文帮助并退出")
    arguments = parser.parse_args(argv)

    if arguments.target_size is not None and any(
        not math.isfinite(value) or value < 0 for value in arguments.target_size
    ):
        print("错误：目标空间尺寸必须是非负有限数值。", file=sys.stderr)
        return 2

    root = Path(arguments.asset_dir).expanduser()
    if not root.is_dir():
        print("错误：资产目录不存在或不是目录。", file=sys.stderr)
        return 2
    target_size = tuple(arguments.target_size) if arguments.target_size is not None else None
    return _scan(root, arguments.unit, target_size)


if __name__ == "__main__":
    raise SystemExit(main())
