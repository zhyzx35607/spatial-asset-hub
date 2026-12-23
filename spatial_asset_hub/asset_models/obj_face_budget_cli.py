"""只读统计 OBJ 几何，并按估算三角面数筛选资产。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .obj_face_budget import scan_obj_face_budget


class _ChineseArgumentParser(argparse.ArgumentParser):
    def format_help(self) -> str:
        return super().format_help().replace("usage: ", "用法：", 1)

    def error(self, message: str) -> None:
        self.exit(2, "错误：命令参数无效，请使用 --help 查看用法。\n")


def _nonnegative_integer(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("必须是非负整数") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("必须是非负整数")
    return number


def _scan(root: Path, max_triangles: int | None) -> int:
    files = sorted(
        (path for path in root.rglob("*") if path.suffix.lower() == ".obj"),
        key=lambda path: path.relative_to(root).as_posix().casefold(),
    )
    if not files:
        print("未发现 OBJ 文件。", file=sys.stderr)
        return 1

    scanned = []
    failures = []
    for path in files:
        relative = path.relative_to(root).as_posix()
        try:
            geometry = scan_obj_face_budget(path)
        except OSError:
            failures.append((relative, "文件读取失败。"))
            continue
        except ValueError as exc:
            failures.append((relative, str(exc)))
            continue
        scanned.append((relative, geometry))

    scanned.sort(
        key=lambda item: (
            -item[1].triangle_count,
            item[0].casefold(),
            item[0],
        )
    )
    matching = [
        item
        for item in scanned
        if max_triangles is None or item[1].triangle_count > max_triangles
    ]

    for relative, geometry in matching:
        print(f"文件：{relative}")
        print(f"顶点数：{geometry.vertex_count}")
        print(f"多边形面数：{geometry.face_count}")
        print(f"估算三角面数：{geometry.triangle_count}")
        print()

    if max_triangles is None:
        print(f"扫描完成：已读取 {len(scanned)} 个 OBJ 文件。")
    elif matching:
        print(
            f"超出预算：{len(matching)} 个 OBJ 文件的估算三角面数超过 "
            f"{max_triangles}。"
        )
    elif failures:
        if scanned:
            print(
                f"已读取的 {len(scanned)} 个 OBJ 文件均未超过预算 {max_triangles}；"
                "由于存在读取失败，结果不完整。"
            )
        else:
            print("没有可确认的预算结果；所有发现的 OBJ 文件均读取失败。")
    else:
        print(
            f"全部达标：{len(scanned)} 个 OBJ 文件的估算三角面数均未超过"
            f"预算 {max_triangles}。"
        )

    for relative, reason in failures:
        print(f"无法读取：{relative}：{reason}", file=sys.stderr)
    if failures:
        print(
            f"读取失败：{len(failures)} 个 OBJ 文件；失败文件未按零面数计入结果。",
            file=sys.stderr,
        )
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _ChineseArgumentParser(
        description="递归只读统计 OBJ 顶点、多边形面及估算三角面数。",
        epilog=(
            "指定预算时仅列出估算三角面数严格大于预算的文件；"
            "预算相等视为达标。源文件不会被修改。"
        ),
        add_help=False,
    )
    parser._positionals.title = "位置参数"
    parser._optionals.title = "选项"
    parser.add_argument("asset_dir", metavar="资产目录", help="递归扫描此目录中的 OBJ 文件")
    parser.add_argument(
        "--max-triangles",
        metavar="数量",
        type=_nonnegative_integer,
        help="估算三角面数预算；只列出超过此值的 OBJ 文件",
    )
    parser.add_argument("-h", "--help", action="help", help="显示中文帮助并退出")
    arguments = parser.parse_args(argv)

    root = Path(arguments.asset_dir).expanduser()
    if not root.is_dir():
        print("错误：资产目录不存在或不是目录。", file=sys.stderr)
        return 2
    return _scan(root, arguments.max_triangles)


if __name__ == "__main__":
    raise SystemExit(main())
