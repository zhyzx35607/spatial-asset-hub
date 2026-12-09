#!/usr/bin/env python3
"""通过运行中的应用验证 STK-101 房间盘点、续盘及完整 CSV 导出。"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOM_CODE = "STK-101"
OTHER_ROOM_CODE = "A102"
ASSET_IDS = [f"EQ-STK-101-{index:03d}" for index in range(1, 6)]
OBSERVATIONS = [f"现场盘点记录 {index}" for index in range(1, 6)]
STATUSES = ["found", "found", "found", "not_found", "location_mismatch"]


class SmokeError(RuntimeError):
    """可直接向烟测操作者展示的验收失败。"""


class ChineseArgumentParser(argparse.ArgumentParser):
    def format_usage(self) -> str:
        return super().format_usage().replace("usage: ", "用法：")

    def format_help(self) -> str:
        return (
            super()
            .format_help()
            .replace("usage: ", "用法：")
            .replace("options:", "可选参数：")
            .replace("optional arguments:", "可选参数：")
        )


class Api:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def request(self, method: str, path: str, payload: dict | None = None, allow_404: bool = False):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=20) as response:
                body = response.read()
                content_type = response.headers.get("Content-Type", "")
                return response.status, body, content_type
        except HTTPError as error:
            body = error.read()
            if allow_404 and error.code == 404:
                return error.code, body, error.headers.get("Content-Type", "")
            detail = body.decode("utf-8", errors="replace")
            raise SmokeError(f"{method} {path} 返回 HTTP {error.code}：{detail}") from error
        except URLError as error:
            raise SmokeError(f"无法连接应用 {self.base_url}：{error.reason}") from error

    def json(self, method: str, path: str, payload: dict | None = None):
        _, body, _ = self.request(method, path, payload)
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise SmokeError(f"{method} {path} 未返回有效 JSON。") from error

    def get_asset(self, asset_id: str) -> dict:
        # The public catalog supports exact ID filtering; asset detail is login-protected.
        matches = self.json("GET", f"/api/assets?{urlencode({'id': asset_id})}")
        if not isinstance(matches, list) or len(matches) != 1:
            raise SmokeError(f"公共资产目录中无法唯一查询 {asset_id}。")
        return matches[0]


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeError(message)


def status_value(value: str) -> str:
    return {
        "已找到": "found",
        "未找到": "not_found",
        "未核实": "pending",
        "未盘": "pending",
        "位置不符": "location_mismatch",
    }.get(value.strip(), value.strip())


def csv_column(headers: list[str], *names: str) -> str:
    for name in names:
        if name in headers:
            return name
    raise SmokeError(f"CSV 缺少列：{' / '.join(names)}；实际列为 {headers}。")


def run(base_url: str) -> None:
    api = Api(base_url)
    # 新路由是产品入口；保留旧路由回退，方便此脚本也检查兼容部署。
    status, _, _ = api.request("GET", "/api/room-stocktakes?status=all", allow_404=True)
    collection = "/api/room-stocktakes"
    if status == 404:
        collection = "/api/room-inventories"
    elif status != 200:
        raise SmokeError(f"盘点接口探测返回 HTTP {status}。")

    rooms = api.json("GET", "/api/rooms")
    room = next((item for item in rooms if item.get("room_code") == ROOM_CODE), None)
    other_room = next((item for item in rooms if item.get("room_code") == OTHER_ROOM_CODE), None)
    require(room is not None, f"找不到 {ROOM_CODE} 示例房间；请使用已加载演示数据的应用。")
    require(other_room is not None, f"找不到用于记录发现位置的 {OTHER_ROOM_CODE} 房间。")

    originals = {asset_id: api.get_asset(asset_id) for asset_id in ASSET_IDS}
    for asset_id, asset in originals.items():
        require(
            asset.get("assigned_room_id") == room["id"],
            f"示例资产 {asset_id} 原始归属不在 {ROOM_CODE}。",
        )

    inventory = api.json("POST", collection, {"room_id": room["id"]})
    inventory_id = inventory.get("id", inventory.get("stocktake_id"))
    require(inventory_id is not None, "创建接口没有返回盘点编号。")
    detail_path = f"{collection}/{inventory_id}"
    entries = {item["asset_id"]: item for item in inventory.get("entries", [])}
    require(
        set(entries) == set(ASSET_IDS) and len(entries) == 5,
        f"{ROOM_CODE} 的盘点快照应恰含五件指定资产，实际为 {sorted(entries)}。",
    )
    for asset_id, entry in entries.items():
        require(entry.get("is_expected", True), f"{asset_id} 没有保存在预期资产快照中。")

    # 清理可能由上次中断烟测留下的状态，让脚本可重复运行。
    for entry in entries.values():
        api.json(
            "PATCH",
            f"{detail_path}/entries/{entry['id']}",
            {"status": "pending", "observation": "", "observed_room_id": None},
        )

    def record(asset_id: str) -> None:
        entry = entries[asset_id]
        index = ASSET_IDS.index(asset_id)
        payload = {"status": STATUSES[index], "observation": OBSERVATIONS[index]}
        if STATUSES[index] == "location_mismatch":
            payload["observed_room_id"] = other_room["id"]
        api.json("PATCH", f"{detail_path}/entries/{entry['id']}", payload)

    for asset_id in ASSET_IDS[:3]:
        record(asset_id)

    # 与现场关页再打开相同：新请求重新载入明细，并再次进入进行中的盘点。
    resumed = api.json("GET", detail_path)
    resumed_entries = {item["asset_id"]: item for item in resumed.get("entries", [])}
    require(len(resumed_entries) == 5, "重新进入盘点后快照资产数量发生变化。")
    for asset_id in ASSET_IDS[:3]:
        require(status_value(resumed_entries[asset_id]["status"]) == "found", f"续盘后 {asset_id} 的记录未保留。")
    counts = resumed.get("counts", {})
    require(counts.get("found") == 3 and counts.get("pending") == 2, f"续盘汇总不符：{counts}。")
    reentered = api.json("POST", collection, {"room_id": room["id"]})
    require(reentered.get("id", reentered.get("stocktake_id")) == inventory_id, "继续进行中的盘点时创建了另一份记录。")

    for asset_id in ASSET_IDS[3:]:
        record(asset_id)
    completed = api.json("POST", f"{detail_path}/complete")
    expected_counts = {
        "expected": 5,
        "found": 3,
        "not_found": 1,
        "pending": 0,
        "location_mismatch": 1,
        "unverified": 0,
    }
    require(completed.get("status") == "completed", f"盘点没有完成：{completed.get('status')}。")
    require(completed.get("counts") == expected_counts, f"完成汇总不符：{completed.get('counts')}。")

    for status_name, asset_id in zip(STATUSES, ASSET_IDS):
        filtered = api.json("GET", f"{detail_path}?{urlencode({'status': status_name})}")
        filtered_ids = {item["asset_id"] for item in filtered.get("entries", [])}
        require(asset_id in filtered_ids, f"按状态 {status_name} 筛选时没有找到 {asset_id}。")

    _, csv_bytes, _ = api.request("GET", f"{detail_path}/export.csv")
    try:
        csv_text = csv_bytes.decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(csv_text)))
    except (UnicodeDecodeError, csv.Error) as error:
        raise SmokeError(f"盘点 CSV 解析失败：{error}。") from error
    require(len(rows) == 5, f"完整结果 CSV 应有五件资产，实际为 {len(rows)} 行。")
    headers = list(rows[0]) if rows else []
    asset_col = csv_column(headers, "资产编号")
    status_col = csv_column(headers, "盘点状态", "状态", "差异类型")
    expected_room_col = csv_column(headers, "预期位置", "应在位置", "预期房间")
    observed_room_col = csv_column(headers, "发现位置", "实物位置", "实际位置")
    note_col = csv_column(headers, "备注")
    exported = {row[asset_col]: row for row in rows}
    require(len(exported) == 5 and set(exported) == set(ASSET_IDS), "CSV 资产编号不完整或存在重复。")

    for index, asset_id in enumerate(ASSET_IDS):
        row = exported[asset_id]
        expected_room = originals[asset_id].get("assigned_room_code", ROOM_CODE)
        require(status_value(row[status_col]) == STATUSES[index], f"CSV 中 {asset_id} 的状态不符。")
        require(expected_room in row[expected_room_col], f"CSV 中 {asset_id} 的预期位置不符。")
        require(row[note_col] == OBSERVATIONS[index], f"CSV 中 {asset_id} 的备注不符。")
        if STATUSES[index] == "location_mismatch":
            require(OTHER_ROOM_CODE in row[observed_room_col], f"CSV 中 {asset_id} 的发现位置不符。")
        elif STATUSES[index] == "not_found":
            require(row[observed_room_col] in ("", "未记录"), f"未找到的 {asset_id} 不应伪造发现位置。")

    for asset_id, original in originals.items():
        current = api.get_asset(asset_id)
        require(
            current.get("assigned_room_id") == original.get("assigned_room_id"),
            f"盘点意外改写了 {asset_id} 的原资产位置。",
        )

    print(
        f"房间盘点 API 烟测通过：{ROOM_CODE} 五件资产，已找到 3 件、未找到 1 件、位置不符 1 件；"
        f"续盘、完整 CSV 与原资产位置均已核验（盘点编号 {inventory_id}）。"
    )


def main() -> int:
    parser = ChineseArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("-h", "--help", action="help", help="显示此帮助并退出")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="正在运行的应用地址")
    args = parser.parse_args()
    try:
        run(args.base_url)
    except (SmokeError, KeyError, TypeError, ValueError) as error:
        print(f"房间盘点 API 烟测失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
