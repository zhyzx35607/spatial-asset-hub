"""通过运行中的应用检查房间盘点、资产详情入口和差异 CSV。"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from html.parser import HTMLParser

import httpx


class ChineseArgumentParser(argparse.ArgumentParser):
    def format_help(self) -> str:
        return super().format_help().replace("usage:", "用法：")


class AssetInventoryPageParser(HTMLParser):
    """读取资产详情页的 HTML 表单动作、字段和提交状态。"""

    def __init__(self) -> None:
        super().__init__()
        self.form_action: str | None = None
        self.form_method: str | None = None
        self.in_form = False
        self.current_select_name: str | None = None
        self.in_inventory_select = False
        self.selected_inventory_id: str | None = None
        self.statuses: set[str] = set()
        self.hidden_fields: dict[str, str] = {}
        self.select_names: set[str] = set()
        self.option_values: dict[str, set[str]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "form" and not self.in_form:
            self.in_form = True
            self.form_action = values.get("action")
            self.form_method = (values.get("method") or "get").lower()
        elif tag == "input" and self.in_form and values.get("type") == "hidden":
            name, value = values.get("name"), values.get("value")
            if name and value is not None:
                self.hidden_fields[name] = value
        elif tag == "select" and self.in_form:
            self.current_select_name = values.get("name")
            if self.current_select_name:
                self.select_names.add(self.current_select_name)
            self.in_inventory_select = values.get("id") == "inventory"
        elif tag == "option" and self.current_select_name:
            value = values.get("value") or ""
            self.option_values.setdefault(self.current_select_name, set()).add(value)
            if self.in_inventory_select and "selected" in values:
                self.selected_inventory_id = value
        elif tag == "button" and self.in_form and values.get("name") == "status":
            self.statuses.add(str(values.get("value", "")))

    def handle_endtag(self, tag: str) -> None:
        if tag == "select":
            self.in_inventory_select = False
            self.current_select_name = None
        elif tag == "form":
            self.in_form = False


def request(
    client: httpx.Client,
    method: str,
    path: str,
    *,
    payload: object | None = None,
    form_data: dict[str, str] | None = None,
    params: dict[str, object] | None = None,
    follow_redirects: bool = False,
) -> httpx.Response:
    response = client.request(
        method,
        path,
        json=payload,
        data=form_data,
        params=params,
        follow_redirects=follow_redirects,
    )
    if response.is_error:
        raise RuntimeError(f"{method} {path} 返回 HTTP {response.status_code}：{response.text[:500]}")
    return response


def run(base_url: str, room_code: str, found_id: str, missing_id: str, misplaced_id: str) -> None:
    headers = {"X-Actor": "room.inventory.smoke", "X-Role": "admin"}
    with httpx.Client(base_url=base_url.rstrip("/"), timeout=20, headers=headers) as client:
        request(client, "GET", "/api/health")
        rooms = request(client, "GET", "/api/rooms").json()
        room = next((item for item in rooms if item["room_code"] == room_code), None)
        if room is None:
            raise RuntimeError(f"找不到示例房间 {room_code}，请确认应用已启用示例数据。")
        room_id = int(room["id"])

        # 资产目录快照证明位置不符记录不会改变设备原归属。
        originals = {
            asset_id: request(client, "GET", f"/api/assets/{asset_id}").json()
            for asset_id in (found_id, missing_id, misplaced_id)
        }
        if originals[found_id]["assigned_room_id"] != room_id:
            raise RuntimeError(f"找到项 {found_id} 不属于示例房间 {room_code}。")
        if originals[missing_id]["assigned_room_id"] != room_id:
            raise RuntimeError(f"未找到项 {missing_id} 不属于示例房间 {room_code}。")
        if originals[misplaced_id]["assigned_room_id"] == room_id:
            raise RuntimeError(f"位置不符项 {misplaced_id} 应属于另一个房间。")

        created = request(
            client,
            "POST",
            "/api/room-inventories",
            payload={"room_id": room_id},
        ).json()
        inventory_id = int(created["id"])
        detail_path = f"/api/room-inventories/{inventory_id}"
        entries = {entry["asset_id"]: entry for entry in created["entries"]}
        for asset_id in (found_id, missing_id):
            if asset_id not in entries:
                raise RuntimeError(f"{room_code} 的盘点快照中缺少应有资产 {asset_id}。")

        # 首次确认后重新读取详情，模拟离开页面或刷新后恢复进度。
        first = entries[found_id]
        request(
            client,
            "PATCH",
            f"{detail_path}/entries/{first['id']}",
            payload={"status": "found", "observation": "烟测：已在现场找到。"},
        )
        refreshed = request(client, "GET", detail_path).json()
        refreshed_entries = {entry["asset_id"]: entry for entry in refreshed["entries"]}
        if refreshed_entries[found_id]["status"] != "found":
            raise RuntimeError("刷新后未能恢复已保存的找到记录。")

        missing = refreshed_entries[missing_id]
        request(
            client,
            "PATCH",
            f"{detail_path}/entries/{missing['id']}",
            payload={"status": "not_found", "observation": "烟测：现场未发现。"},
        )

        # 走二维码实际指向的资产详情地址，再触发该页面“加入当前盘点”所用的接口。
        asset_page = request(
            client,
            "GET",
            f"/assets/{misplaced_id}",
            params={"inventory_id": inventory_id},
        )
        if not asset_page.headers.get("content-type", "").startswith("text/html"):
            raise RuntimeError("资产详情链接没有返回 HTML 页面。")
        if misplaced_id not in asset_page.text or str(inventory_id) not in asset_page.text:
            raise RuntimeError("资产详情页没有识别当前盘点或资产编号。")
        if "加入当前盘点" not in asset_page.text:
            raise RuntimeError("资产详情页没有显示“加入当前盘点”操作。")
        page_controls = AssetInventoryPageParser()
        page_controls.feed(asset_page.text)
        page_inventory_id = page_controls.selected_inventory_id
        if page_inventory_id != str(inventory_id):
            raise RuntimeError("资产详情页没有预选本次进行中的盘点。")
        if (
            page_controls.form_method != "post"
            or page_controls.form_action != "/room-inventories/from-label"
            or page_controls.hidden_fields.get("asset_id") != misplaced_id
            or not {"inventory_id", "observed_room_id"}.issubset(page_controls.select_names)
            or str(room_id) not in page_controls.option_values.get("observed_room_id", set())
        ):
            raise RuntimeError("资产详情页的盘点表单地址或字段不正确。")
        if "location_mismatch" not in page_controls.statuses:
            raise RuntimeError("资产详情页没有提供“记录为位置不符”操作。")

        # 按页面实际表单的 action 和字段提交，跟随 303 跳转回资产详情页。
        page_action = request(
            client,
            "POST",
            page_controls.form_action,
            form_data={
                **page_controls.hidden_fields,
                "inventory_id": page_inventory_id,
                "observed_room_id": str(room_id),
                "status": "location_mismatch",
            },
            follow_redirects=True,
        )
        if not page_action.history or page_action.history[0].status_code != 303:
            raise RuntimeError("资产详情页的盘点表单没有重定向回设备详情。")
        if "saved=location_mismatch" not in str(page_action.url) or "位置不符" not in page_action.text:
            raise RuntimeError("资产详情页没有显示已保存的位置不符确认。")
        saved = request(client, "GET", detail_path).json()
        mismatch = next(
            (entry for entry in saved["entries"] if entry["asset_id"] == misplaced_id),
            None,
        )
        if mismatch is None or mismatch["status"] != "location_mismatch":
            raise RuntimeError("资产详情页的“记录为位置不符”操作没有保存预期结果。")

        completed = request(client, "POST", f"{detail_path}/complete").json()
        expected_counts = {
            "expected": 2,
            "found": 1,
            "not_found": 1,
            "pending": 0,
            "location_mismatch": 1,
        }
        if completed["counts"] != expected_counts:
            raise RuntimeError(f"盘点统计不符：期望 {expected_counts}，实际 {completed['counts']}。")
        if completed.get("status") != "completed":
            raise RuntimeError(f"盘点未完成：{completed.get('status')}。")

        # 服务端筛选应能找到相应状态；计数始终对应完整盘点。
        for status, asset_id in (("found", found_id), ("not_found", missing_id), ("location_mismatch", misplaced_id)):
            filtered = request(client, "GET", detail_path, params={"status": status}).json()
            if not any(entry["asset_id"] == asset_id for entry in filtered["entries"]):
                raise RuntimeError(f"按状态 {status} 筛选时未找到资产 {asset_id}。")
            if filtered["counts"] != expected_counts:
                raise RuntimeError(f"筛选状态 {status} 时统计不应改变：{filtered['counts']}。")

        export = request(client, "GET", f"{detail_path}/export.csv")
        csv_text = export.content.decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        csv_asset_ids = {row.get("资产编号", "") for row in rows}
        discrepancy_ids = {missing_id, misplaced_id}
        if len(rows) != 2 or csv_asset_ids != discrepancy_ids:
            raise RuntimeError(
                f"差异 CSV 应包含 {sorted(discrepancy_ids)} 两项、共 2 行，实际为 {sorted(csv_asset_ids)}。"
            )
        discrepancy_types = [row.get("差异类型", "") for row in rows]
        if discrepancy_types.count("未找到") != 1 or discrepancy_types.count("位置不符") != 1:
            raise RuntimeError(f"CSV 差异类型或计数不符：{discrepancy_types}。")
        mismatch_row = next(row for row in rows if row["资产编号"] == misplaced_id)
        if mismatch_row["应在位置"] != originals[misplaced_id]["assigned_room_code"]:
            raise RuntimeError(f"CSV 中 {misplaced_id} 的账面位置不符：{mismatch_row['应在位置']}。")
        if mismatch_row["实际位置"] != room_code:
            raise RuntimeError(f"CSV 中 {misplaced_id} 的实际位置不符：{mismatch_row['实际位置']}。")
        if found_id in csv_asset_ids:
            raise RuntimeError("差异 CSV 不应包含已找到的资产。")

        # 复查原始目录，保证盘点差异没有静默改写资产所属房间。
        for asset_id, original in originals.items():
            current = request(client, "GET", f"/api/assets/{asset_id}").json()
            if current["assigned_room_id"] != original["assigned_room_id"]:
                raise RuntimeError(f"盘点意外更改了 {asset_id} 的设备归属。")

        print(
            f"盘点烟测通过：{room_code} 找到 1 项、未找到 1 项、位置不符 1 项；"
            f"刷新后已恢复进度，CSV 含 2 条差异，资产归属未改变（盘点编号 {inventory_id}）。"
        )


def main() -> int:
    parser = ChineseArgumentParser(description=__doc__, add_help=False)
    parser._optionals.title = "可选参数"
    parser.add_argument("-h", "--help", action="help", help="显示此帮助并退出")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="正在运行的应用地址")
    parser.add_argument("--room-code", default="A105", help="作为盘点对象的示例房间编号")
    parser.add_argument("--found-id", default="EQ-A105-001", help="记录为已找到的应有资产编号")
    parser.add_argument("--missing-id", default="EQ-A105-002", help="记录为未找到的应有资产编号")
    parser.add_argument("--misplaced-id", default="EQ-A102-001", help="从另一房间详情页加入的资产编号")
    args = parser.parse_args()
    try:
        run(args.base_url, args.room_code, args.found_id, args.missing_id, args.misplaced_id)
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError, TypeError) as exc:
        print(f"盘点烟测失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
