"""Shared pytest fixtures for SpatialAssetHub backend test suite."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "test_spatial_hub.db"
    app = create_app(db_path=db_file, seed=True)
    with TestClient(app) as tc:
        yield tc
