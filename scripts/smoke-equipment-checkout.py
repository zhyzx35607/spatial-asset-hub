#!/usr/bin/env python3
"""通过独立会话检查设备借出、二维码详情、筛选导出和归还。

先运行 ``--phase 借出``，使用相同数据库重启应用，再运行
``--phase 归还`` 并传入相同状态文件。
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener


class ApiSession:
    """轻量 HTTP 客户端，独立实例用于模拟不同会话。"""

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))

    def login(self) -> None:
        username = os.environ.get("SPATIAL_HUB_SMOKE_USERNAME", "demo-admin")
        password = os.environ.get(
            "SPATIAL_HUB_SMOKE_PASSWORD", "demo-admin-pass-local-only"
        )
        data = urlencode({"username": username, "password": password}).encode("utf-8")
        request = Request(
            f"{self.base_url}/auth/login",
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        try:
            with self.opener.open(request, timeout=15) as response:
                require(200 <= response.status < 300, "演示账号登录失败")
        except HTTPError as response:
            raise AssertionError(f"演示账号登录失败，HTTP {response.code}") from response
        status, body = self.json("GET", "/auth/me")
        require(
            status == 200 and isinstance(body, dict) and body.get("username") == username,
            "登录会话未生效",
        )

    def request(
        self, method: str, path: str, payload: dict | None = None
    ) -> tuple[int, str, str]:
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = Request(
            f"{self.base_url}{path}", data=data, headers=headers, method=method
        )
        try:
            with self.opener.open(request, timeout=15) as response:
                return (
                    response.status,
                    response.read().decode("utf-8"),
                    response.headers.get("Content-Type", ""),
                )
        except HTTPError as response:
            return (
                response.code,
                response.read().decode("utf-8"),
                response.headers.get("Content-Type", ""),
            )

    def json(
        self, method: str, path: str, payload: dict | None = None
    ) -> tuple[int, object]:
        status, body, _ = self.request(method, path, payload)
        try:
            return status, json.loads(body)
        except json.JSONDecodeError as exc:
            raise AssertionError(
                f"{method} {path} 返回非 JSON 响应，HTTP {status}：{body[:300]}"
            ) from exc

    def ok_json(self, method: str, path: str, payload: dict | None = None) -> object:
        status, body = self.json(method, path, payload)
        assert 200 <= status < 300, f"{method} {path} 返回 HTTP {status}：{body}"
        return body


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def checkout_phase(base_url: str, state_path: Path, asset_id: str) -> None:
    borrower = "借还冒烟借用人"
    handler = "借还冒烟经办人"
    due_date = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
    checkout_session = ApiSession(base_url)
    observer_session = ApiSession(base_url)
    checkout_session.login()
    observer_session.login()

    available = checkout_session.ok_json(
        "GET", "/api/equipment-checkout/assets?availability=available"
    )
    require(
        isinstance(available, list) and available,
        "没有找到可借用的现有资产",
    )
    asset = next((item for item in available if item["asset_id"] == asset_id), None)
    require(asset is not None, f"资产 {asset_id} 当前不可借用")
    asset_id = str(asset["asset_id"])
    encoded_asset_id = quote(asset_id, safe="")
    checkout = checkout_session.ok_json(
        "POST",
        f"/api/equipment-checkout/assets/{encoded_asset_id}/checkout",
        {
            "borrower": borrower,
            "handled_by": handler,
            "due_date": due_date,
            "handoff_note": "冒烟借出备注",
        },
    )
    loan_id = int(checkout["id"])
    require(checkout["borrower"] == borrower, "借出响应未保留借用人")
    require(checkout["handled_by"] == handler, "借出响应未保留经办人")
    require(checkout["due_date"] == due_date, "借出响应未保留预计归还日")
    require(
        checkout["handoff_note"] == "冒烟借出备注",
        "借出响应未保留备注",
    )

    # 使用独立会话读取借用记录，并验证重复登记会被拦截。
    detail = observer_session.ok_json(
        "GET", f"/api/equipment-checkout/assets/{encoded_asset_id}"
    )
    require(
        detail["current_loan"]["id"] == loan_id,
        "独立会话没有读取到当前借用",
    )
    require(detail["current_loan"]["handled_by"] == handler, "详情未显示借出经办人")
    require(detail["current_loan"]["due_date"] == due_date, "详情未显示预计归还日")
    require(
        detail["asset"]["current_holder"] == borrower,
        "资产详情未显示当前借用人",
    )
    qr_status, qr_page, qr_content_type = observer_session.request(
        "GET", f"/assets/{encoded_asset_id}"
    )
    require(
        qr_status == 200 and "text/html" in qr_content_type,
        f"资产二维码详情页未返回 HTML，HTTP {qr_status}",
    )
    require(
        borrower in qr_page and due_date in qr_page and "当前借用人" in qr_page,
        "资产二维码详情页未显示当前借用人与预计归还日",
    )
    require(
        handler in qr_page and "借还记录" in qr_page,
        "资产二维码详情页未显示经办人和借还记录",
    )
    status, conflict = observer_session.json(
        "POST",
        f"/api/equipment-checkout/assets/{encoded_asset_id}/checkout",
        {"borrower": "第二次借用尝试", "due_date": due_date},
    )
    require(
        status == 409,
        f"重复借出应返回 HTTP 409，实际为 {status}：{conflict}",
    )
    conflict_detail = conflict.get("detail", {}) if isinstance(conflict, dict) else {}
    require(
        conflict_detail.get("current_loan", {}).get("id") == loan_id,
        "重复借出响应未指出当前借用",
    )
    require(
        conflict_detail.get("receipt_url")
        == f"/api/equipment-checkout/loans/{loan_id}/receipt.html",
        "重复借出响应未提供当前借用凭据链接",
    )

    catalog = checkout_session.ok_json("GET", "/api/equipment-checkout/assets")
    catalog_asset = next(item for item in catalog if item["asset_id"] == asset_id)
    require(
        catalog_asset["availability"] == "checked_out",
        "资产清单未将设备标记为借出",
    )
    require(
        catalog_asset["current_holder"] == borrower,
        "资产清单未显示借用人",
    )
    overdue_assets = checkout_session.ok_json(
        "GET", "/api/equipment-checkout/assets?availability=overdue"
    )
    require(
        asset_id in {item["asset_id"] for item in overdue_assets},
        "逾期资产筛选未包含该借用",
    )
    overdue_loans = checkout_session.ok_json(
        "GET", "/api/equipment-checkout/due?view=overdue"
    )
    require(
        loan_id
        in {
            int(item["loan_id"] if item.get("loan_id") is not None else item["id"])
            for item in overdue_loans
        },
        "逾期看板未包含该借用",
    )
    loan_filter = urlencode(
        {
            "borrower": borrower,
            "due_from": due_date,
            "due_to": due_date,
            "status": "overdue",
        }
    )
    filtered_loans = checkout_session.ok_json(
        "GET", f"/api/equipment-checkout/loans?{loan_filter}"
    )
    require(
        any(
            int(item["loan_id"]) == loan_id
            and item["borrower"] == borrower
            and item["due_date"] == due_date
            and item["status"] == "overdue"
            for item in filtered_loans
        ),
        "借用人、到期日和逾期状态筛选未返回目标记录",
    )
    receipt_status, receipt, _ = observer_session.request(
        "GET", f"/api/equipment-checkout/loans/{loan_id}/receipt.html"
    )
    require(
        receipt_status == 200 and borrower in receipt,
        "借用凭据页面未能打开或未显示借用人",
    )
    csv_status, csv_body, _ = checkout_session.request(
        "GET", "/api/equipment-checkout/loans.csv"
    )
    require(csv_status == 200, f"当前借用 CSV 返回 HTTP {csv_status}")
    rows = list(csv.DictReader(io.StringIO(csv_body)))
    require(
        any(row["loan_id"] == str(loan_id) for row in rows),
        "当前借用 CSV 未包含活动借用",
    )
    filtered_csv_status, filtered_csv_body, _ = checkout_session.request(
        "GET", f"/api/equipment-checkout/loans.csv?{loan_filter}"
    )
    require(
        filtered_csv_status == 200,
        f"筛选后的 CSV 返回 HTTP {filtered_csv_status}",
    )
    filtered_rows = list(csv.DictReader(io.StringIO(filtered_csv_body)))
    filtered_row = next(
        (row for row in filtered_rows if row["loan_id"] == str(loan_id)), None
    )
    require(
        filtered_row is not None
        and filtered_row["borrower"] == borrower
        and filtered_row["due_date"] == due_date
        and filtered_row["status"] == "overdue",
        "逾期筛选 CSV 未包含借用人、到期日和逾期状态",
    )

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {
                "asset_id": asset_id,
                "loan_id": loan_id,
                "borrower": borrower,
                "due_date": due_date,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"通过 借出：资产 {asset_id}，借用记录 {loan_id}；已核对二维码详情、重复登记拦截、逾期筛选和 CSV"
    )
    print(
        f"请使用相同数据库重启应用，然后运行 --phase 归还 --state-file {state_path}"
    )


def return_phase(base_url: str, state_path: Path) -> None:
    require(state_path.is_file(), f"找不到借还状态文件：{state_path}")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    asset_id = str(state["asset_id"])
    loan_id = int(state["loan_id"])
    encoded_asset_id = quote(asset_id, safe="")
    observer_session = ApiSession(base_url)
    return_session = ApiSession(base_url)
    observer_session.login()
    return_session.login()

    detail = observer_session.ok_json(
        "GET", f"/api/equipment-checkout/assets/{encoded_asset_id}"
    )
    require(
        detail["current_loan"]["id"] == loan_id,
        "应用重启后未保留当前借用",
    )
    require(
        detail["current_loan"]["borrower"] == state["borrower"],
        "重启后的应用返回了错误的借用人",
    )
    require(
        detail["current_loan"]["due_date"] == state["due_date"],
        "重启后的应用未保留预计归还日",
    )
    handler = "借还冒烟归还经办人"
    returned = return_session.ok_json(
        "POST",
        f"/api/equipment-checkout/loans/{loan_id}/return",
        {"handled_by": handler, "return_note": "冒烟归还备注"},
    )
    require(bool(returned["returned_at"]), "归还响应未记录实际归还时间")
    require(returned["return_handled_by"] == handler, "归还响应未记录归还经办人")

    after_return = observer_session.ok_json(
        "GET", f"/api/equipment-checkout/assets/{encoded_asset_id}"
    )
    require(after_return["current_loan"] is None, "已归还记录仍显示为当前借用")
    require(
        after_return["asset"]["availability"] == "available",
        "归还后的设备未恢复为可借用",
    )
    require(
        after_return["history"][0]["borrower"] == state["borrower"],
        "归还后历史未保留借用人",
    )
    require(
        after_return["history"][0]["return_handled_by"] == handler,
        "归还后历史未保留归还经办人",
    )
    require(
        after_return["history"][0]["return_note"] == "冒烟归还备注",
        "归还后历史未保留归还备注",
    )
    qr_status, qr_page, _ = observer_session.request(
        "GET", f"/assets/{encoded_asset_id}"
    )
    require(qr_status == 200, f"归还后资产二维码详情页返回 HTTP {qr_status}")
    require(
        "借用状态</dt><dd>可借用</dd>" in qr_page
        and "借还记录" in qr_page
        and state["borrower"] in qr_page
        and "冒烟归还备注" in qr_page
        and handler in qr_page,
        "归还后二维码详情页未清除当前状态或未保留借还历史",
    )
    available = observer_session.ok_json(
        "GET", "/api/equipment-checkout/assets?availability=available"
    )
    require(
        asset_id in {item["asset_id"] for item in available},
        "可借用筛选未包含已归还设备",
    )
    overdue = observer_session.ok_json(
        "GET", "/api/equipment-checkout/assets?availability=overdue"
    )
    require(
        asset_id not in {item["asset_id"] for item in overdue},
        "已归还设备仍出现在逾期筛选中",
    )
    overdue_loans = observer_session.ok_json(
        "GET", "/api/equipment-checkout/due?view=overdue"
    )
    require(
        loan_id
        not in {
            int(item["loan_id"] if item.get("loan_id") is not None else item["id"])
            for item in overdue_loans
        },
        "已归还借用仍出现在逾期清单中",
    )
    returned_filter = urlencode(
        {
            "borrower": state["borrower"],
            "due_from": state["due_date"],
            "due_to": state["due_date"],
            "status": "returned",
        }
    )
    returned_loans = observer_session.ok_json(
        "GET", f"/api/equipment-checkout/loans?{returned_filter}"
    )
    require(
        any(
            int(item["loan_id"]) == loan_id and item["status"] == "returned"
            for item in returned_loans
        ),
        "已归还状态筛选未保留该历史记录",
    )
    csv_status, csv_body, _ = observer_session.request(
        "GET", "/api/equipment-checkout/loans.csv"
    )
    require(csv_status == 200, f"当前借用 CSV 返回 HTTP {csv_status}")
    rows = list(csv.DictReader(io.StringIO(csv_body)))
    require(
        all(row["loan_id"] != str(loan_id) for row in rows),
        "已归还借用仍出现在默认当前借用 CSV 中",
    )
    history_csv_status, history_csv_body, _ = observer_session.request(
        "GET", f"/api/equipment-checkout/loans.csv?{returned_filter}"
    )
    require(history_csv_status == 200, f"历史筛选 CSV 返回 HTTP {history_csv_status}")
    history_rows = list(csv.DictReader(io.StringIO(history_csv_body)))
    history_row = next(
        (row for row in history_rows if row["loan_id"] == str(loan_id)), None
    )
    require(
        history_row is not None
        and history_row["return_handled_by"] == handler
        and history_row["return_note"] == "冒烟归还备注"
        and history_row["status"] == "returned",
        "历史 CSV 未保留归还经办人、备注和状态",
    )
    print(
        f"通过 归还：借用记录 {loan_id} 经重启仍存在，归还后资产 {asset_id} 可借用且历史保留"
    )


class ChineseArgumentParser(argparse.ArgumentParser):
    def _format_usage(self, *args: object, **kwargs: object) -> str:
        return super()._format_usage(*args, **kwargs).replace("usage:", "用法：", 1)

    def format_help(self) -> str:
        return (
            super()
            .format_help()
            .replace("usage:", "用法：", 1)
            .replace("options:", "选项：", 1)
        )


def main() -> int:
    parser = ChineseArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("-h", "--help", action="help", help="显示此帮助信息并退出")
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        metavar="地址",
        help="正在运行的应用服务地址",
    )
    parser.add_argument(
        "--phase",
        choices=("借出", "归还"),
        default="借出",
        metavar="阶段",
        help="执行借出或归还核验，归还阶段需传入借出阶段生成的状态文件",
    )
    parser.add_argument(
        "--state-file",
        type=Path,
        default=Path(".tmp/equipment-checkout-smoke.json"),
        metavar="状态文件",
        help="借出阶段写入、归还阶段读取的状态文件",
    )
    parser.add_argument(
        "--asset-id",
        default="EQ-A105-002",
        metavar="资产编号",
        help="已有资产编号，默认使用演示相机 EQ-A105-002",
    )
    args = parser.parse_args()
    try:
        if args.phase == "借出":
            checkout_phase(args.base_url, args.state_file, args.asset_id)
        else:
            return_phase(args.base_url, args.state_file)
    except (AssertionError, KeyError, OSError, TypeError, ValueError, URLError) as exc:
        print(f"设备借还冒烟检查失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
