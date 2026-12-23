from __future__ import annotations

import hashlib
from pathlib import Path

from app.database import db_session
from app.main import create_app
from fastapi.testclient import TestClient


OBJ_BYTES = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
STL_BYTES = b"""solid panel
facet normal 0 0 1
  outer loop
    vertex 0 0 0
    vertex 1 0 0
    vertex 0 1 0
  endloop
endfacet
endsolid panel
"""
PLY_BYTES = b"ply\nformat ascii 1.0\nelement vertex 0\nend_header\n"


def _insert_assets(db_path: Path, asset_ids: list[str]) -> None:
    with db_session(db_path) as conn:
        conn.executemany(
            "INSERT INTO room_assets (asset_id, name, asset_type) VALUES (?, ?, ?)",
            [(asset_id, asset_id, "Test model") for asset_id in asset_ids],
        )


def _upload_model(
    client: TestClient, asset_id: str, file_name: str, content: bytes
) -> None:
    response = client.put(
        f"/api/assets/{asset_id}/model",
        files={"file": (file_name, content, "application/octet-stream")},
    )
    assert response.status_code == 200, response.text


def test_spatial_model_duplicate_review_groups_exact_supported_model_bytes_read_only(
    tmp_path: Path, authenticated_client_factory
) -> None:
    db_path = tmp_path / "spatial-model-duplicates.db"
    app = create_app(db_path=db_path, seed=False)
    asset_ids = [
        "DUP-Z-OBJ",
        "DUP-A-OBJ",
        "DUP-Z-STL",
        "DUP-A-STL",
        "DUP-Z-PLY",
        "DUP-A-PLY",
        "DUP-UNSUPPORTED",
        "DUP-NEAR-A",
        "DUP-NEAR-B",
    ]

    with authenticated_client_factory(app) as client:
        _insert_assets(db_path, asset_ids)
        uploads = [
            ("DUP-Z-OBJ", "Zeta.obj", OBJ_BYTES),
            ("DUP-A-OBJ", "alpha.OBJ", OBJ_BYTES),
            ("DUP-Z-STL", "Zeta.stl", STL_BYTES),
            ("DUP-A-STL", "alpha.STL", STL_BYTES),
            ("DUP-Z-PLY", "Zeta.ply", PLY_BYTES),
            ("DUP-A-PLY", "alpha.PLY", PLY_BYTES),
            ("DUP-UNSUPPORTED", "copy.gltf", PLY_BYTES),
            ("DUP-NEAR-A", "near-a.obj", OBJ_BYTES + b"# first\n"),
            ("DUP-NEAR-B", "near-b.obj", OBJ_BYTES + b"# other\n"),
        ]
        for asset_id, file_name, content in uploads:
            _upload_model(client, asset_id, file_name, content)

        with db_session(db_path) as conn:
            stored_before = {
                int(row["id"]): bytes(row["original"])
                for row in conn.execute("SELECT id, original FROM asset_models")
            }
            model_ids = {
                str(row["asset_id"]): int(row["id"])
                for row in conn.execute("SELECT id, asset_id FROM asset_models")
            }

        response = client.get("/api/assets/spatial-model-duplicate-review")
        repeated_response = client.get("/api/assets/spatial-model-duplicate-review")

        assert response.status_code == 200
        assert repeated_response.status_code == 200
        assert repeated_response.json() == response.json()

        expected_groups = []
        for content, records in (
            (
                OBJ_BYTES,
                [
                    ("DUP-Z-OBJ", "Zeta.obj", "OBJ"),
                    ("DUP-A-OBJ", "alpha.OBJ", "OBJ"),
                ],
            ),
            (
                STL_BYTES,
                [
                    ("DUP-Z-STL", "Zeta.stl", "STL"),
                    ("DUP-A-STL", "alpha.STL", "STL"),
                ],
            ),
            (
                PLY_BYTES,
                [
                    ("DUP-Z-PLY", "Zeta.ply", "PLY"),
                    ("DUP-A-PLY", "alpha.PLY", "PLY"),
                ],
            ),
        ):
            files = []
            for asset_id, file_name, file_format in sorted(
                records, key=lambda record: (record[0].casefold(), record[0])
            ):
                model_id = model_ids[asset_id]
                files.append(
                    {
                        "model_id": model_id,
                        "asset_id": asset_id,
                        "file_name": file_name,
                        "format": file_format,
                        "size_bytes": len(content),
                        "path": f"/api/asset-models/{model_id}/download",
                        "recommendation": (
                            "keep" if not files else "cleanup_candidate"
                        ),
                    }
                )
            expected_groups.append(
                {
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "size_bytes": len(content),
                    "duplicate_count": len(files),
                    "files": files,
                }
            )
        expected_groups.sort(key=lambda group: (group["sha256"], group["size_bytes"]))

        assert response.json() == {
            "read_only": True,
            "algorithm": "sha256",
            "scope": "stored_spatial_models",
            "groups": expected_groups,
        }
        assert all(
            file["asset_id"] not in {"DUP-UNSUPPORTED", "DUP-NEAR-A", "DUP-NEAR-B"}
            for group in response.json()["groups"]
            for file in group["files"]
        )

        with db_session(db_path) as conn:
            stored_after = {
                int(row["id"]): bytes(row["original"])
                for row in conn.execute("SELECT id, original FROM asset_models")
            }
        assert stored_after == stored_before
        for group in response.json()["groups"]:
            for file in group["files"]:
                downloaded = client.get(file["path"])
                assert downloaded.status_code == 200
                assert downloaded.content == stored_before[file["model_id"]]
