#!/usr/bin/env python3
"""Verify the self-contained multi-format asset-filter fixture."""

from __future__ import annotations

import csv
import json
import sys
from io import StringIO
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
ASSETS_PATH = ROOT / "assets.json"
FILTERS_PATH = ROOT / "expected_filters.json"
INVENTORY_PATH = ROOT / "expected_inventory.csv"
EXPECTED_HEADER = [
    "资产编号",
    "资产名称",
    "文件名",
    "文件格式",
    "文件大小（字节）",
    "当前预览状态",
]


def load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise AssertionError(f"缺少预期文件：{path.relative_to(ROOT)}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AssertionError(f"无法读取 JSON：{path.relative_to(ROOT)}：{exc}") from exc
    if not isinstance(value, dict):
        raise AssertionError(f"JSON 顶层必须是对象：{path.relative_to(ROOT)}")
    return value


def normalize_format(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    normalized = value.lstrip(".").upper()
    if not normalized:
        raise AssertionError("筛选格式不能只包含点号")
    return normalized


def verify_assets() -> list[dict[str, Any]]:
    data = load_json(ASSETS_PATH)
    assets = data.get("assets")
    if not isinstance(assets, list) or not assets:
        raise AssertionError("assets.json 的 assets 必须是非空数组")

    seen_ids: set[str] = set()
    root_resolved = ROOT.resolve()
    for index, asset in enumerate(assets, start=1):
        if not isinstance(asset, dict):
            raise AssertionError(f"第 {index} 项资产必须是对象")
        asset_id = asset.get("asset_id")
        name = asset.get("name")
        if not isinstance(asset_id, str) or not asset_id:
            raise AssertionError(f"第 {index} 项资产缺少 asset_id")
        if asset_id in seen_ids:
            raise AssertionError(f"资产编号重复：{asset_id}")
        seen_ids.add(asset_id)
        if not isinstance(name, str) or not name:
            raise AssertionError(f"资产 {asset_id} 缺少名称")

        preview_status = asset.get("preview_status")
        preview_label = asset.get("preview_label")
        if preview_status not in {"available", "missing"}:
            raise AssertionError(f"资产 {asset_id} 的 preview_status 无效：{preview_status!r}")
        if preview_label not in {"可预览", "不可预览", "无模型"}:
            raise AssertionError(f"资产 {asset_id} 的 preview_label 无效：{preview_label!r}")

        model_path_value = asset.get("model_path")
        filename = asset.get("filename")
        file_format = asset.get("file_format")
        model_size = asset.get("model_size_bytes")
        if model_path_value is None:
            if any(value is not None for value in (filename, file_format, model_size)):
                raise AssertionError(f"无模型资产 {asset_id} 的模型字段必须为空")
            if preview_status != "missing" or preview_label != "无模型":
                raise AssertionError(f"无模型资产 {asset_id} 的预览状态不一致")
            continue

        if not isinstance(model_path_value, str) or not model_path_value:
            raise AssertionError(f"资产 {asset_id} 的 model_path 无效")
        model_path = (ROOT / model_path_value).resolve()
        try:
            model_path.relative_to(root_resolved)
        except ValueError as exc:
            raise AssertionError(f"资产 {asset_id} 的模型路径越出夹具目录") from exc
        if not model_path.is_file():
            raise AssertionError(f"模型文件不存在：{model_path_value}")
        if not isinstance(filename, str) or filename != model_path.name:
            raise AssertionError(f"资产 {asset_id} 的 filename 与模型路径不一致")
        suffix = model_path.suffix
        if not suffix:
            raise AssertionError(f"模型文件没有扩展名：{model_path_value}")
        expected_format = suffix[1:].upper()
        if file_format != expected_format:
            raise AssertionError(
                f"资产 {asset_id} 的格式不一致：清单={file_format!r}，扩展名={expected_format!r}"
            )
        actual_size = model_path.stat().st_size
        if model_size != actual_size:
            raise AssertionError(
                f"资产 {asset_id} 的字节数不一致：清单={model_size!r}，实际={actual_size}"
            )
        if preview_status == "available" and preview_label != "可预览":
            raise AssertionError(f"资产 {asset_id} 的可用预览标签不一致")
        if preview_status == "missing" and preview_label != "不可预览":
            raise AssertionError(f"资产 {asset_id} 的缺失预览标签不一致")

    return assets


def verify_filters(assets: list[dict[str, Any]]) -> int:
    data = load_json(FILTERS_PATH)
    filters = data.get("filters")
    if not isinstance(filters, list) or not filters:
        raise AssertionError("expected_filters.json 的 filters 必须是非空数组")
    asset_ids = {asset["asset_id"] for asset in assets}
    names: set[str] = set()

    for index, item in enumerate(filters, start=1):
        if not isinstance(item, dict):
            raise AssertionError(f"第 {index} 个筛选预期必须是对象")
        name = item.get("name")
        if not isinstance(name, str) or not name:
            raise AssertionError(f"第 {index} 个筛选预期缺少名称")
        if name in names:
            raise AssertionError(f"筛选预期名称重复：{name}")
        names.add(name)
        query_format = item.get("file_format")
        query_status = item.get("preview_status")
        if query_format is not None and not isinstance(query_format, str):
            raise AssertionError(f"筛选 {name} 的 file_format 必须是字符串或 null")
        if query_status is not None and query_status not in {"available", "missing"}:
            raise AssertionError(f"筛选 {name} 的 preview_status 无效：{query_status!r}")
        normalized_format = normalize_format(query_format)
        expected_ids = item.get("asset_ids")
        if not isinstance(expected_ids, list) or any(
            not isinstance(asset_id, str) for asset_id in expected_ids
        ):
            raise AssertionError(f"筛选 {name} 的 asset_ids 必须是字符串数组")
        if len(expected_ids) != len(set(expected_ids)):
            raise AssertionError(f"筛选 {name} 的 asset_ids 不能重复")
        if any(asset_id not in asset_ids for asset_id in expected_ids):
            raise AssertionError(f"筛选 {name} 引用了不存在的资产")

        actual_ids = []
        for asset in assets:
            matches_format = (
                normalized_format is None or asset["file_format"] == normalized_format
            )
            matches_status = (
                query_status is None or asset["preview_status"] == query_status
            )
            if matches_format and matches_status:
                actual_ids.append(asset["asset_id"])
        if actual_ids != expected_ids:
            raise AssertionError(
                f"筛选 {name} 结果不一致：预期 {expected_ids!r}，实际 {actual_ids!r}"
            )
    return len(filters)


def verify_inventory(assets: list[dict[str, Any]]) -> int:
    if not INVENTORY_PATH.is_file():
        raise AssertionError(f"缺少预期 CSV：{INVENTORY_PATH.relative_to(ROOT)}")
    raw = INVENTORY_PATH.read_bytes()
    bom = b"\xef\xbb\xbf"
    if not raw.startswith(bom):
        raise AssertionError("expected_inventory.csv 必须包含 UTF-8 BOM")
    csv_bytes = raw[len(bom) :]
    if not csv_bytes.endswith(b"\r\n"):
        raise AssertionError("expected_inventory.csv 必须以 CRLF 结束")
    if csv_bytes.replace(b"\r\n", b"").find(b"\n") != -1:
        raise AssertionError("expected_inventory.csv 含有裸 LF 行结束符")
    try:
        rows = list(csv.reader(StringIO(raw.decode("utf-8-sig"), newline="")))
    except (UnicodeError, csv.Error) as exc:
        raise AssertionError(f"无法解析 expected_inventory.csv：{exc}") from exc
    if not rows or rows[0] != EXPECTED_HEADER:
        raise AssertionError(f"CSV 表头不一致：{rows[0] if rows else None!r}")

    expected_rows = [
        EXPECTED_HEADER,
        *[
            [
                asset["asset_id"],
                asset["name"],
                asset["filename"] or "",
                asset["file_format"] or "",
                ""
                if asset["model_size_bytes"] is None
                else str(asset["model_size_bytes"]),
                asset["preview_label"],
            ]
            for asset in assets
        ],
    ]
    if rows != expected_rows:
        raise AssertionError(f"CSV 内容或行顺序不一致：预期 {expected_rows!r}，实际 {rows!r}")
    return len(rows) - 1


def main() -> None:
    assets = verify_assets()
    filter_count = verify_filters(assets)
    row_count = verify_inventory(assets)
    model_count = sum(asset["model_path"] is not None for asset in assets)
    print(
        f"格式筛选夹具验证通过：{len(assets)} 项资产，{model_count} 个模型，"
        f"{filter_count} 个组合筛选，CSV {row_count} 行。"
    )


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, OSError) as exc:
        print(f"验证失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
