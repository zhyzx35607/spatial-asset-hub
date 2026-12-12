import csv
import io
import sqlite3
from datetime import date, timedelta

from app.database import init_schema


def test_maintenance_calendar_create_filter_edit_and_complete(client):
    asset_id = "EQ-STK-101-005"
    asset = client.get(f"/api/maintenance-calendar/assets/{asset_id}").json()
    due = date.today() + timedelta(days=5)
    response = client.post(
        "/api/maintenance-calendar",
        json={
            "asset_id": asset_id,
            "due_date": due.isoformat(),
            "interval_days": 45,
            "last_maintained_on": (due - timedelta(days=45)).isoformat(),
            "maintenance_note": "每周期检查电源与连接",
            "task": "检查设备连接",
            "assignee": "设备管理员",
        },
    )
    assert response.status_code == 201
    schedule = response.json()
    assert schedule["room_id"] == asset["asset"]["room_id"]
    assert schedule["interval_days"] == 45
    assert schedule["last_maintained_on"] == (due - timedelta(days=45)).isoformat()
    assert schedule["maintenance_note"] == "每周期检查电源与连接"

    filtered = client.get(
        "/api/maintenance-calendar",
        params={
            "room_id": asset["asset"]["room_id"],
            "from_date": due.isoformat(),
            "to_date": due.isoformat(),
        },
    ).json()
    assert [item["id"] for item in filtered] == [schedule["id"]]

    updated_due = due + timedelta(days=1)
    edited = client.put(
        f"/api/maintenance-calendar/{schedule['id']}",
        json={
            "due_date": updated_due.isoformat(),
            "task": "清洁并检查设备连接",
            "assignee": "设备管理员",
        },
    )
    assert edited.status_code == 200
    next_due = updated_due + timedelta(days=30)
    completed = client.post(
        f"/api/maintenance-calendar/{schedule['id']}/complete",
        json={
            "next_schedule": {
                "due_date": next_due.isoformat(),
                "task": "再次检查设备连接",
                "assignee": "设备管理员",
            }
        },
    )
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    assert completed.json()["next_schedule"]["due_date"] == next_due.isoformat()
    assert completed.json()["interval_days"] == 45
    assert completed.json()["last_maintained_on"] == date.today().isoformat()
    assert completed.json()["maintenance_note"] == "每周期检查电源与连接"
    assert completed.json()["completion_note"] == ""

    upcoming = client.get(
        "/api/maintenance-calendar",
        params={"room_id": asset["asset"]["room_id"], "from_date": next_due.isoformat()},
    ).json()
    assert [(item["task"], item["status"]) for item in upcoming] == [
        ("再次检查设备连接", "scheduled")
    ]


def test_maintenance_calendar_due_filters_history_and_csv_export(client):
    asset_id = "EQ-STK-101-005"
    asset = client.get(f"/api/maintenance-calendar/assets/{asset_id}").json()["asset"]
    today = date.today()
    overdue_date = today - timedelta(days=1)
    upcoming_date = today + timedelta(days=10)
    far_date = today + timedelta(days=31)

    def create_plan(due_date: date, interval_days: int, maintenance_note: str) -> dict:
        response = client.post(
            "/api/maintenance-calendar",
            json={
                "asset_id": asset_id,
                "due_date": due_date.isoformat(),
                "interval_days": interval_days,
                "last_maintained_on": (today - timedelta(days=40)).isoformat(),
                "maintenance_note": maintenance_note,
                "task": "检查设备运行状态",
                "assignee": "设备管理员",
            },
        )
        assert response.status_code == 201
        return response.json()

    overdue = create_plan(overdue_date, 17, "逾期计划说明")
    upcoming = create_plan(upcoming_date, 29, "即将到期计划说明")
    far = create_plan(far_date, 45, "远期计划说明")

    def filtered(due_status: str) -> list[dict]:
        response = client.get(
            "/api/maintenance-calendar",
            params={
                "room_id": asset["room_id"],
                "asset_type": asset["asset_type"],
                "due_status": due_status,
            },
        )
        assert response.status_code == 200
        return response.json()

    overdue_rows = filtered("overdue")
    assert [row["id"] for row in overdue_rows] == [overdue["id"]]
    assert overdue_rows[0]["due_status"] == "overdue"

    upcoming_rows = filtered("upcoming")
    assert [row["id"] for row in upcoming_rows] == [upcoming["id"]]
    assert upcoming_rows[0]["due_status"] == "upcoming"
    assert far["due_status"] is None

    completion_note = "已完成清洁并检查电源线"
    completed = client.post(
        f"/api/maintenance-calendar/{overdue['id']}/complete",
        json={"completion_note": completion_note},
    )
    assert completed.status_code == 200
    completed_schedule = completed.json()
    assert completed_schedule["status"] == "completed"
    assert completed_schedule["completion_note"] == completion_note
    assert completed_schedule["last_maintained_on"] == today.isoformat()
    assert completed_schedule["next_schedule"]["due_date"] == (
        today + timedelta(days=17)
    ).isoformat()

    history = client.get(
        f"/api/maintenance-calendar/assets/{asset_id}"
    ).json()["schedules"]
    history_by_id = {row["id"]: row for row in history}
    assert history_by_id[overdue["id"]]["completion_note"] == completion_note
    next_schedule = history_by_id[completed_schedule["next_schedule"]["id"]]
    assert next_schedule["interval_days"] == 17
    assert next_schedule["last_maintained_on"] == today.isoformat()

    export = client.get(
        "/api/maintenance-calendar/export.csv",
        params={
            "room_id": asset["room_id"],
            "asset_type": asset["asset_type"],
            "from_date": upcoming_date.isoformat(),
            "to_date": upcoming_date.isoformat(),
            "due_status": "upcoming",
        },
    )
    assert export.status_code == 200
    assert "text/csv" in export.headers["content-type"]
    rows = list(csv.DictReader(io.StringIO(export.text.lstrip("\ufeff"))))
    assert len(rows) == 1
    assert rows[0]["设备编号"] == asset_id
    assert rows[0]["维护备注"] == "即将到期计划说明"
    assert rows[0]["周期(天)"] == "29"


def test_maintenance_calendar_defaults_and_partial_update_preserve_fields(client):
    asset_id = "EQ-STK-101-005"
    due = date.today() + timedelta(days=10)
    created = client.post(
        "/api/maintenance-calendar",
        json={"asset_id": asset_id, "due_date": due.isoformat()},
    )
    assert created.status_code == 201
    schedule = created.json()
    assert schedule["interval_days"] == 30
    assert schedule["task"] == "周期保养"
    assert schedule["assignee"] == "未指定"
    assert schedule["maintenance_note"] == ""

    updated_due = due + timedelta(days=1)
    updated = client.put(
        f"/api/maintenance-calendar/{schedule['id']}",
        json={"due_date": updated_due.isoformat()},
    )
    assert updated.status_code == 200
    assert updated.json()["due_date"] == updated_due.isoformat()
    assert updated.json()["interval_days"] == 30
    assert updated.json()["task"] == "周期保养"
    assert updated.json()["assignee"] == "未指定"
    assert updated.json()["maintenance_note"] == ""

    null_interval = client.put(
        f"/api/maintenance-calendar/{schedule['id']}",
        json={"due_date": updated_due.isoformat(), "interval_days": None},
    )
    null_note = client.put(
        f"/api/maintenance-calendar/{schedule['id']}",
        json={"due_date": updated_due.isoformat(), "maintenance_note": None},
    )
    assert null_interval.status_code == 422
    assert null_note.status_code == 422


def test_maintenance_calendar_automatic_completion_keeps_notes_separate(client):
    asset_id = "EQ-STK-101-005"
    due = date.today() - timedelta(days=3)
    created = client.post(
        "/api/maintenance-calendar",
        json={
            "asset_id": asset_id,
            "due_date": due.isoformat(),
            "interval_days": 12,
            "maintenance_note": "维护前检查电缆外观",
            "task": "检查电缆",
            "assignee": "电工",
        },
    )
    assert created.status_code == 201

    completed = client.post(
        f"/api/maintenance-calendar/{created.json()['id']}/complete",
        json={"completion_note": "已更换磨损电缆"},
    )
    assert completed.status_code == 200
    plan = completed.json()
    assert plan["completion_note"] == "已更换磨损电缆"
    assert plan["maintenance_note"] == "维护前检查电缆外观"
    assert plan["last_maintained_on"] == date.today().isoformat()
    assert plan["next_schedule"]["due_date"] == (
        date.today() + timedelta(days=12)
    ).isoformat()

    next_plan = client.get(
        f"/api/maintenance-calendar/assets/{asset_id}"
    ).json()["schedules"][0]
    assert next_plan["interval_days"] == 12
    assert next_plan["last_maintained_on"] == date.today().isoformat()
    assert next_plan["maintenance_note"] == "维护前检查电缆外观"
    assert next_plan["completion_note"] is None


def test_maintenance_calendar_due_status_filters_and_csv_match(client):
    asset_id = "EQ-STK-101-005"
    asset_type = client.get(
        f"/api/maintenance-calendar/assets/{asset_id}"
    ).json()["asset"]["asset_type"]

    def create(due_date: date) -> int:
        response = client.post(
            "/api/maintenance-calendar",
            json={"asset_id": asset_id, "due_date": due_date.isoformat()},
        )
        assert response.status_code == 201
        return response.json()["id"]

    overdue_id = create(date.today() - timedelta(days=1))
    due_today_id = create(date.today())
    due_in_30_days_id = create(date.today() + timedelta(days=30))
    due_in_31_days_id = create(date.today() + timedelta(days=31))
    completed_overdue_id = create(date.today() - timedelta(days=2))
    completed = client.post(
        f"/api/maintenance-calendar/{completed_overdue_id}/complete",
        json={
            "next_schedule": {
                "due_date": (date.today() + timedelta(days=40)).isoformat(),
                "task": "后续维护",
                "assignee": "设备管理员",
            }
        },
    )
    assert completed.status_code == 200

    overdue = client.get(
        "/api/maintenance-calendar",
        params={"status": "all", "category": asset_type, "due_status": "overdue"},
    ).json()
    assert [item["id"] for item in overdue] == [overdue_id]

    upcoming_params = {
        "status": "all",
        "category": asset_type,
        "due_status": "upcoming",
    }
    upcoming = client.get("/api/maintenance-calendar", params=upcoming_params).json()
    assert {item["id"] for item in upcoming} == {due_today_id, due_in_30_days_id}
    assert {item["due_status"] for item in upcoming} == {"upcoming"}
    assert due_in_31_days_id not in {item["id"] for item in upcoming}

    no_completed = client.get(
        "/api/maintenance-calendar",
        params={**upcoming_params, "status": "completed"},
    ).json()
    assert no_completed == []

    exported = client.get(
        "/api/maintenance-calendar/export.csv", params=upcoming_params
    )
    assert exported.status_code == 200
    assert exported.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(exported.content.decode("utf-8-sig"))))
    assert [int(row[0]) for row in rows[1:]] == [item["id"] for item in upcoming]


def test_maintenance_schedule_schema_migration_adds_period_and_note_columns(tmp_path):
    conn = sqlite3.connect(tmp_path / "legacy.db")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE maintenance_schedules (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               asset_id TEXT NOT NULL,
               due_date TEXT NOT NULL,
               task TEXT NOT NULL,
               assignee TEXT NOT NULL,
               status TEXT NOT NULL DEFAULT 'scheduled',
               created_by TEXT NOT NULL,
               created_at TEXT NOT NULL,
               completed_at TEXT,
               completed_by TEXT,
               next_schedule_id INTEGER
           )"""
    )
    conn.execute(
        """INSERT INTO maintenance_schedules
               (asset_id, due_date, task, assignee, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        ("legacy-asset", "2025-01-01", "检查", "管理员", "admin", "2024-12-01"),
    )
    conn.commit()

    init_schema(conn)
    init_schema(conn)

    row = conn.execute(
        """SELECT interval_days, last_maintained_on, maintenance_note, completion_note
           FROM maintenance_schedules WHERE id = 1"""
    ).fetchone()
    assert tuple(row) == (30, None, "", "")
    conn.close()
