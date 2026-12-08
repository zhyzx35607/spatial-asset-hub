from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_repair_flow_survives_restart_and_keeps_asset_and_checkout_data(
    tmp_path, authenticated_client_factory
):
    db_path = tmp_path / "maintenance.db"
    asset_id = "EQ-A105-001"
    second_asset_id = "EQ-A102-001"
    actor_headers = {"X-Actor": "maintainer.li", "X-Role": "requester"}

    with authenticated_client_factory(create_app(db_path=db_path, seed=True)) as client:
        before = client.get(f"/api/equipment-checkout/assets/{asset_id}").json()
        room_id = before["asset"]["assigned_room_id"]
        room_status = client.get(f"/api/rooms/{room_id}").json()["status"]
        second_before = client.get(f"/api/equipment-checkout/assets/{second_asset_id}").json()
        second_room_id = second_before["asset"]["assigned_room_id"]
        second_room_status = client.get(f"/api/rooms/{second_room_id}").json()["status"]
        created = client.post(
            "/api/maintenance-orders",
            data={
                "asset_id": asset_id,
                "description": "机箱风扇运转时有间歇性异响",
                "discovered_at": "2026-12-08T09:30:00",
                "assignee": "maintainer.li",
            },
            files={"photo": ("pump.jpg", b"sample-repair-photo", "image/jpeg")},
            headers={"X-Actor": "requester.chen"},
        )
        assert created.status_code == 201
        order = created.json()
        assert order["status"] == "pending"
        assert client.get(order["photos"][0]["url"]).content == b"sample-repair-photo"
        assert client.post(f"/api/maintenance-orders/{order['id']}/accept").status_code == 403

        accepted = client.post(
            f"/api/maintenance-orders/{order['id']}/accept", headers=actor_headers
        )
        assert accepted.status_code == 200
        assert accepted.json()["status"] == "in_progress"
        recorded = client.post(
            f"/api/maintenance-orders/{order['id']}/records",
            json={"note": "更换机箱风扇并完成连续运行测试"},
            headers=actor_headers,
        )
        assert recorded.status_code == 200
        completed = client.post(
            f"/api/maintenance-orders/{order['id']}/complete",
            json={
                "actual_cost_cents": 16850,
                "asset_status": "observing",
                "note": "建议连续观察三天",
            },
            headers=actor_headers,
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == "completed"
        assert completed.json()["asset_status_label"] == "观察使用"

        second_created = client.post(
            "/api/maintenance-orders",
            data={
                "asset_id": second_asset_id,
                "description": "触控笔划线时偶发偏移",
                "discovered_at": "2026-12-08T10:15:00",
                "assignee": "maintainer.wang",
            },
            headers={"X-Actor": "requester.chen"},
        )
        assert second_created.status_code == 201
        second_order = second_created.json()
        second_headers = {"X-Actor": "maintainer.wang", "X-Role": "requester"}
        assert client.post(
            f"/api/maintenance-orders/{second_order['id']}/accept", headers=second_headers
        ).json()["status"] == "in_progress"
        assert client.post(
            f"/api/maintenance-orders/{second_order['id']}/records",
            json={"note": "校准触控面板并完成连续书写测试"},
            headers=second_headers,
        ).status_code == 200
        second_completed = client.post(
            f"/api/maintenance-orders/{second_order['id']}/complete",
            json={
                "actual_cost_cents": 4250,
                "asset_status": "unavailable",
                "note": "等待更换触控组件后复测",
            },
            headers=second_headers,
        )
        assert second_completed.status_code == 200
        assert second_completed.json()["asset_status_label"] == "暂不可用"

    with authenticated_client_factory(create_app(db_path=db_path, seed=True)) as restarted:
        room_orders = restarted.get(
            "/api/maintenance-orders", params={"room_id": room_id}
        ).json()
        assert len(room_orders) == 1
        assert room_orders[0]["actual_cost_cents"] == 16850
        assert room_orders[0]["status"] == "completed"
        assert restarted.get(
            "/api/maintenance-orders", params={"room_id": room_id, "assignee": "maintainer.li"}
        ).json()[0]["order_no"] == order["order_no"]
        assert restarted.get(
            "/api/maintenance-orders",
            params={"room_id": second_room_id, "assignee": "maintainer.wang", "status": "completed"},
        ).json()[0]["order_no"] == second_order["order_no"]
        assert len(restarted.get("/api/maintenance-orders", params={"status": "completed"}).json()) == 2

        csv_response = restarted.get(
            "/api/maintenance-orders.csv",
            params={"room_id": room_id, "assignee": "maintainer.li", "status": "completed"},
        )
        assert csv_response.status_code == 200
        assert "168.50" in csv_response.text
        assert "已完成" in csv_response.text
        assert order["order_no"] in csv_response.text
        assert second_order["order_no"] not in csv_response.text
        second_csv = restarted.get(
            "/api/maintenance-orders.csv",
            params={"room_id": second_room_id, "assignee": "maintainer.wang", "status": "completed"},
        )
        assert "42.50" in second_csv.text
        assert "暂不可用" in second_csv.text

        after = restarted.get(f"/api/equipment-checkout/assets/{asset_id}").json()
        assert after["asset"]["assigned_room_id"] == before["asset"]["assigned_room_id"]
        assert after["current_loan"] == before["current_loan"]
        assert restarted.get(f"/api/rooms/{room_id}").json()["status"] == room_status
        second_after = restarted.get(f"/api/equipment-checkout/assets/{second_asset_id}").json()
        assert second_after["asset"]["assigned_room_id"] == second_before["asset"]["assigned_room_id"]
        assert second_after["current_loan"] == second_before["current_loan"]
        assert restarted.get(f"/api/rooms/{second_room_id}").json()["status"] == second_room_status
        detail_page = restarted.get(f"/assets/{asset_id}").text
        assert order["order_no"] in detail_page
        assert "机箱风扇运转时有间歇性异响" in detail_page
        assert "观察使用" in detail_page
        second_detail_page = restarted.get(f"/assets/{second_asset_id}").text
        assert "暂不可用" in second_detail_page
        assert second_order["order_no"] in second_detail_page
