from __future__ import annotations

from app.main import create_app


def test_asset_maintenance_history_create_order_edit_permissions_and_room_summary(
    tmp_path, authenticated_client_factory
):
    db_path = tmp_path / "maintenance-history.db"
    app = create_app(db_path=db_path, seed=True)
    asset_id = "EQ-A105-001"
    history_url = f"/api/assets/{asset_id}/maintenance-history"
    first = {
        "fault_description": "风扇间歇异响",
        "maintenance_type": "repair",
        "maintenance_date": "2026-01-12",
        "handled_by": "张师傅",
        "resolution": "更换风扇并完成运行检查",
        "cost": 128.50,
    }
    second = {
        "fault_description": "电源接口松动",
        "maintenance_type": "replacement",
        "maintenance_date": "2026-03-08",
        "handled_by": "李师傅",
        "resolution": "重新固定接口并复测供电",
        "cost": 36,
    }

    with authenticated_client_factory(app) as admin:
        room_id = admin.get(f"/api/equipment-checkout/assets/{asset_id}").json()["asset"]["assigned_room_id"]
        created_first = admin.post(history_url, json=first)
        created_second = admin.post(history_url, json=second)
        assert created_first.status_code == created_second.status_code == 201
        first_id, second_id = created_first.json()["id"], created_second.json()["id"]
        assert created_first.json()["handled_by"] == "张师傅"
        assert created_second.json()["maintenance_type"] == "replacement"

        history = admin.get(history_url)
        assert history.status_code == 200
        assert [row["id"] for row in history.json()] == [second_id, first_id]
        by_type = admin.get(history_url, params={"maintenance_type": "replacement"})
        assert [row["id"] for row in by_type.json()] == [second_id]
        by_date = admin.get(history_url, params={"start_date": "2026-01-13", "end_date": "2026-03-08"})
        assert [row["id"] for row in by_date.json()] == [second_id]

        edited = admin.patch(
            f"{history_url}/{first_id}",
            json={"resolution": "更换风扇并连续运行测试", "cost": 150.25},
        )
        assert edited.status_code == 200
        assert edited.json()["resolution"] == "更换风扇并连续运行测试"
        assert edited.json()["cost"] == 150.25
        assert admin.patch(f"{history_url}/{first_id}", json={"fault_description": None}).status_code == 422

        room_assets = admin.get(f"/api/rooms/{room_id}/inventory").json()["assets"]
        asset_summary = next(row for row in room_assets if row["asset_id"] == asset_id)
        assert asset_summary["repair_record_count"] == 2
        assert asset_summary["latest_repair_date"] == "2026-03-08"

    with authenticated_client_factory(app, "requester.test", "synthetic-requester-pass") as requester:
        assert requester.get(history_url).status_code == 200
        assert requester.post(history_url, json=first).status_code == 403
        assert requester.patch(f"{history_url}/{first_id}", json={"cost": 1}).status_code == 403

    restarted_app = create_app(db_path=db_path, seed=False)
    with authenticated_client_factory(restarted_app) as admin:
        persisted = admin.get(history_url)
        assert persisted.status_code == 200
        persisted_by_id = {row["id"]: row for row in persisted.json()}
        assert persisted_by_id[first_id]["resolution"] == "更换风扇并连续运行测试"
        assert persisted_by_id[first_id]["cost"] == 150.25
        assert persisted_by_id[second_id]["handled_by"] == "李师傅"
