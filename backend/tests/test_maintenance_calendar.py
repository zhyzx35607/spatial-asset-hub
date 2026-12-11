from datetime import date, timedelta


def test_maintenance_calendar_create_filter_edit_and_complete(client):
    asset_id = "EQ-STK-101-005"
    asset = client.get(f"/api/maintenance-calendar/assets/{asset_id}").json()
    due = date.today() + timedelta(days=5)
    response = client.post(
        "/api/maintenance-calendar",
        json={
            "asset_id": asset_id,
            "due_date": due.isoformat(),
            "task": "检查设备连接",
            "assignee": "设备管理员",
        },
    )
    assert response.status_code == 201
    schedule = response.json()
    assert schedule["room_id"] == asset["asset"]["room_id"]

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

    upcoming = client.get(
        "/api/maintenance-calendar",
        params={"room_id": asset["asset"]["room_id"], "from_date": next_due.isoformat()},
    ).json()
    assert [(item["task"], item["status"]) for item in upcoming] == [
        ("再次检查设备连接", "scheduled")
    ]
