"""Shared pytest fixtures for SpatialAssetHub backend test suite."""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def authenticated_client_factory(monkeypatch: pytest.MonkeyPatch):
    users = {
        "admin.test": {"password": "synthetic-admin-pass", "role": "admin"},
        "requester.test": {"password": "synthetic-requester-pass", "role": "requester"},
        "auditor.test": {"password": "synthetic-auditor-pass", "role": "auditor"},
    }
    monkeypatch.setenv("SPATIAL_HUB_SESSION_SECRET", "test-only-secret-with-at-least-32-bytes")
    monkeypatch.setenv("SPATIAL_HUB_AUTH_USERS_JSON", json.dumps(users))
    monkeypatch.setenv("SPATIAL_HUB_COOKIE_SECURE", "false")

    def factory(app, username: str = "admin.test", password: str = "synthetic-admin-pass"):
        @contextmanager
        def open_client() -> Iterator[TestClient]:
            with TestClient(app) as tc:
                response = tc.post(
                    "/auth/login",
                    data={"username": username, "password": password, "next": "/"},
                    follow_redirects=False,
                )
                assert response.status_code == 303
                yield tc

        return open_client()

    return factory


@pytest.fixture()
def client(tmp_path: Path, authenticated_client_factory) -> Iterator[TestClient]:
    app = create_app(db_path=tmp_path / "test_spatial_hub.db", seed=True)
    with authenticated_client_factory(app) as tc:
        yield tc
