from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.main import create_app


def test_reservations_reject_overlap_allow_adjacency_and_persist(
    tmp_path, authenticated_client_factory
):
    db_path = tmp_path / "equipment-reservations.db"
    app = create_app(db_path=db_path, seed=True)
    asset_id = "EQ-STK-101-005"
    starts_at = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(days=2)
    ends_at = starts_at + timedelta(hours=1)
    next_ends_at = ends_at + timedelta(hours=1)
    first_interval = {
        "starts_at": starts_at.isoformat(),
        "ends_at": ends_at.isoformat(),
        "purpose": "设备演示",
    }
    adjacent_interval = {
        "starts_at": ends_at.isoformat(),
        "ends_at": next_ends_at.isoformat(),
        "purpose": "用户培训",
    }

    with authenticated_client_factory(app, "admin.test") as admin:
        enabled = admin.put(
            f"/api/equipment-reservations/assets/{asset_id}/settings",
            json={"enabled": True},
        )
        assert enabled.status_code == 200

        first = admin.post(
            f"/api/equipment-reservations/assets/{asset_id}/reservations",
            json=first_interval,
        )
        assert first.status_code == 201

        with authenticated_client_factory(
            app, "requester.test", "synthetic-requester-pass"
        ) as requester:
            assert requester.get("/auth/me").json() == {
                "username": "requester.test",
                "role": "requester",
            }
            schedule = requester.get(
                f"/api/equipment-reservations/assets/{asset_id}/schedule"
            ).json()
            assert schedule["asset"]["checkout"]["status"] == "available"
            assert [item["id"] for item in schedule["reservations"]] == [
                first.json()["id"]
            ]

            overlap = requester.post(
                f"/api/equipment-reservations/assets/{asset_id}/reservations",
                json={
                    "starts_at": (starts_at + timedelta(minutes=30)).isoformat(),
                    "ends_at": (ends_at + timedelta(minutes=30)).isoformat(),
                    "purpose": "重复占用",
                },
            )
            assert overlap.status_code == 409
            assert overlap.json()["detail"]["conflicts"][0]["id"] == first.json()["id"]
            assert overlap.json()["detail"]["conflicts"][0]["username"] == "admin.test"

            adjacent = requester.post(
                f"/api/equipment-reservations/assets/{asset_id}/reservations",
                json=adjacent_interval,
            )
            assert adjacent.status_code == 201
            my_reservations = requester.get("/api/equipment-reservations/my").json()
            assert [item["id"] for item in my_reservations] == [adjacent.json()["id"]]

            cancelled = requester.delete(
                f"/api/equipment-reservations/{adjacent.json()['id']}"
            )
            assert cancelled.status_code == 200

        rebooked = admin.post(
            f"/api/equipment-reservations/assets/{asset_id}/reservations",
            json=adjacent_interval,
        )
        assert rebooked.status_code == 201
        active_reservations = admin.get(
            f"/api/equipment-reservations/admin/reservations?asset_id={asset_id}"
        ).json()
        assert len(active_reservations) == 2

    restarted_app = create_app(db_path=db_path, seed=True)
    with authenticated_client_factory(restarted_app, "admin.test") as admin:
        saved = admin.get("/api/equipment-reservations/my").json()
        assert {item["id"] for item in saved} == {
            first.json()["id"],
            rebooked.json()["id"],
        }
    with authenticated_client_factory(
        restarted_app, "requester.test", "synthetic-requester-pass"
    ) as requester:
        cancelled = requester.get(
            "/api/equipment-reservations/my?status=cancelled"
        ).json()
        assert len(cancelled) == 1
        assert cancelled[0]["id"] == adjacent.json()["id"]
