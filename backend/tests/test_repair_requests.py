from __future__ import annotations

from urllib.parse import quote

from app.database import db_session, init_schema
from app.main import create_app
from app.seed import seed_demo_data
from fastapi.testclient import TestClient


def _asset_state(conn, asset_id):
    asset = tuple(
        conn.execute(
            "SELECT assigned_room_id, condition_status FROM room_assets WHERE asset_id = ?",
            (asset_id,),
        ).fetchone()
    )
    loans = [
        tuple(row)
        for row in conn.execute(
            "SELECT * FROM equipment_loans WHERE asset_id = ? ORDER BY id",
            (asset_id,),
        )
    ]
    reservations = [
        tuple(row)
        for row in conn.execute(
            "SELECT * FROM equipment_reservations WHERE asset_id = ? ORDER BY id",
            (asset_id,),
        )
    ]
    return asset, loans, reservations


def test_request_progress_and_submitter_history_survive_restart_without_asset_changes(
    tmp_path, authenticated_client_factory
):
    db_path = tmp_path / "repair-requests.db"
    asset_id = "EQ-A105-001"
    with db_session(db_path) as conn:
        init_schema(conn)
        seed_demo_data(conn)
        room_id = conn.execute(
            "SELECT assigned_room_id FROM room_assets WHERE asset_id = ?", (asset_id,)
        ).fetchone()["assigned_room_id"]
        conn.execute(
            """INSERT INTO equipment_loans
                   (asset_id, borrower, checked_out_at, due_date, handoff_note)
               VALUES (?, 'requester.test', '2026-12-01T09:00:00Z',
                       '2026-12-15', '原有借出记录')""",
            (asset_id,),
        )
        conn.execute(
            """INSERT INTO equipment_reservations
                   (asset_id, username, starts_at, ends_at, purpose, created_at)
               VALUES (?, 'requester.test', '2030-03-01T09:00:00+00:00',
                       '2030-03-01T10:00:00+00:00', '原有预约记录',
                       '2026-12-01T09:00:00+00:00')""",
            (asset_id,),
        )
        before = _asset_state(conn, asset_id)

    created_app = create_app(db_path, seed=False)
    with authenticated_client_factory(
        created_app, "requester.test", "synthetic-requester-pass"
    ) as requester:
        created_response = requester.post(
            "/api/repair-requests",
            json={"asset_id": asset_id, "description": "设备运行时有间歇性异响"},
        )
        assert created_response.status_code == 201
        created = created_response.json()
        assert created["status"] == "pending"
        assert created["submitted_by"] == "requester.test"
        assert created["room_id"] == room_id
        assert created["records"][0]["action"] == "提交报修"
        assert requester.get("/api/repair-requests").status_code == 403
        own_history = requester.get(f"/api/assets/{asset_id}/repair-requests")
        assert [item["id"] for item in own_history.json()] == [created["id"]]

    with authenticated_client_factory(created_app) as admin:
        other_response = admin.post(
            "/api/repair-requests",
            json={"asset_id": asset_id, "description": "管理员登记的同设备故障"},
        )
        assert other_response.status_code == 201
        other_request = other_response.json()
        all_history = admin.get(f"/api/assets/{asset_id}/repair-requests")
        assert {item["id"] for item in all_history.json()} == {
            created["id"],
            other_request["id"],
        }

    with authenticated_client_factory(
        created_app, "auditor.test", "synthetic-auditor-pass"
    ) as auditor:
        audit_history = auditor.get(f"/api/assets/{asset_id}/repair-requests")
        assert {item["id"] for item in audit_history.json()} == {
            created["id"],
            other_request["id"],
        }

    with authenticated_client_factory(created_app) as manager:
        pending = manager.get(
            f"/api/repair-requests?room_id={room_id}&status=pending"
        )
        assert pending.status_code == 200
        assert pending.json()[0]["room_code"] == "A105"
        assert pending.json()[0]["id"] == created["id"]

        progress = manager.patch(
            f"/api/repair-requests/{created['id']}",
            json={"status": "in_progress", "note": "已安排检查电源与风扇"},
        )
        assert progress.status_code == 200
        assert progress.json()["handled_by"] == "admin.test"

        completed = manager.patch(
            f"/api/repair-requests/{created['id']}",
            json={"status": "completed", "note": "更换风扇并完成运行测试"},
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == "completed"
        assert len(completed.json()["records"]) == 3
        pending_after_completion = manager.get(
            f"/api/repair-requests?room_id={room_id}&status=pending"
        ).json()
        assert [item["id"] for item in pending_after_completion] == [
            other_request["id"]
        ]

    restarted_app = create_app(db_path, seed=False)
    with authenticated_client_factory(
        restarted_app, "requester.test", "synthetic-requester-pass"
    ) as requester:
        history = requester.get(
            f"/api/assets/{asset_id}/repair-requests"
        ).json()
        assert len(history) == 1
        assert history[0]["description"] == "设备运行时有间歇性异响"
        assert history[0]["status"] == "completed"
        assert history[0]["handler_note"] == "更换风扇并完成运行测试"
        assert history[0]["handled_by"] == "admin.test"
        assert history[0]["records"][-1]["note"] == history[0]["handler_note"]

    with db_session(db_path) as conn:
        assert _asset_state(conn, asset_id) == before


def test_repair_request_authorization_validation_and_slash_asset_history(
    tmp_path, authenticated_client_factory
):
    db_path = tmp_path / "slash-asset.db"
    asset_id = "EQ/TEST/01"
    with db_session(db_path) as conn:
        init_schema(conn)
        seed_demo_data(conn)
        room_id = conn.execute(
            "SELECT id FROM rooms WHERE room_code = 'A105'"
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO room_assets (asset_id, name, asset_type, assigned_room_id) "
            "VALUES (?, '斜杠编号设备', '电脑设备', ?)",
            (asset_id, room_id),
        )

    app = create_app(db_path, seed=False)
    with TestClient(app) as anonymous:
        assert anonymous.get("/api/repair-requests").status_code == 401
        assert anonymous.post(
            "/api/repair-requests",
            json={"asset_id": asset_id, "description": "匿名提交"},
        ).status_code == 401

    with authenticated_client_factory(
        app, "requester.test", "synthetic-requester-pass"
    ) as requester:
        assert requester.post(
            "/api/repair-requests",
            json={"asset_id": asset_id, "description": "   "},
        ).status_code == 422
        created = requester.post(
            "/api/repair-requests",
            json={"asset_id": asset_id, "description": "网络端口无连接"},
        )
        assert created.status_code == 201
        history = requester.get(
            f"/api/assets/{quote(asset_id, safe='')}/repair-requests"
        )
        assert history.status_code == 200
        assert [item["id"] for item in history.json()] == [created.json()["id"]]
        assert requester.get("/api/repair-requests").status_code == 403
        request_id = created.json()["id"]
        assert requester.patch(
            f"/api/repair-requests/{request_id}",
            json={"status": "completed", "note": "提交人尝试处理"},
        ).status_code == 403

    with authenticated_client_factory(
        app, "auditor.test", "synthetic-auditor-pass"
    ) as auditor:
        assert auditor.post(
            "/api/repair-requests",
            json={"asset_id": asset_id, "description": "审计员尝试提交"},
        ).status_code == 403
        assert auditor.patch(
            f"/api/repair-requests/{request_id}",
            json={"status": "completed", "note": "审计员尝试处理"},
        ).status_code == 403

    with authenticated_client_factory(app) as manager:
        for update in (
            {"status": "unknown", "note": "状态不合法"},
            {"status": "completed", "note": "   "},
        ):
            assert manager.patch(
                f"/api/repair-requests/{request_id}", json=update
            ).status_code == 422
        unchanged = manager.get(
            f"/api/assets/{quote(asset_id, safe='')}/repair-requests"
        ).json()[0]
        assert unchanged == created.json()
