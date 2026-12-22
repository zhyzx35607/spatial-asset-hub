from __future__ import annotations

from io import BytesIO
from urllib.parse import quote
from zipfile import ZipFile

from app.database import db_session
from PIL import Image


def _png_bytes(color: str) -> bytes:
    output = BytesIO()
    with Image.new("RGB", (12, 8), color=color) as image:
        image.save(output, format="PNG")
    return output.getvalue()


def _upload_original(client, asset_id: str, filename: str, content: bytes, content_type: str):
    response = client.put(
        f"/api/assets/{quote(asset_id, safe='')}/original-file",
        files={"file": (filename, content, content_type)},
    )
    assert response.status_code == 200, response.text


def test_selected_bundle_exports_safe_asset_folders_and_reports_missing_files_and_previews(
    client,
):
    asset_ids = [asset["asset_id"] for asset in client.get("/api/assets").json()]
    assert len(asset_ids) >= 2
    image_asset_id = asset_ids[0]
    no_original_asset_id = asset_ids[1]
    model_asset_id = "EQ-SELECTED-BUNDLE-MODEL"
    text_asset_id = "EQ, +预览"
    unknown_asset_id = "EQ-SELECTED-BUNDLE-NOT-FOUND"

    with db_session(client.app.state.db_path) as conn:
        conn.executemany(
            """INSERT INTO room_assets (asset_id, name, asset_type, assigned_room_id)
               SELECT ?, ?, asset_type, assigned_room_id
               FROM room_assets WHERE asset_id = ?""",
            [
                (model_asset_id, "Pump / ../ Unit", image_asset_id),
                (text_asset_id, "Pump / ../ Unit", image_asset_id),
            ],
        )

    image_original = _png_bytes("blue")
    text_original = b"synthetic text original without a preview\n"
    _upload_original(client, image_asset_id, "panel.png", image_original, "image/png")
    _upload_original(client, model_asset_id, "mesh.obj", b"synthetic model original", "text/plain")
    _upload_original(client, text_asset_id, "notes.txt", text_original, "text/plain")
    model_preview = b"synthetic model preview png"
    with db_session(client.app.state.db_path) as conn:
        conn.execute(
            """INSERT INTO asset_models (asset_id, filename, preview_png, original)
               VALUES (?, 'panel.obj', ?, ?)""",
            (model_asset_id, model_preview, b"synthetic model data"),
        )

    response = client.post(
        "/api/assets/selected-bundle",
        json={
            "asset_ids": [
                image_asset_id,
                model_asset_id,
                text_asset_id,
                no_original_asset_id,
                unknown_asset_id,
                image_asset_id,
                model_asset_id,
            ]
        },
        headers={"Origin": "http://localhost:5173"},
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
    exposed_headers = {
        header.strip().lower()
        for header in response.headers["Access-Control-Expose-Headers"].split(",")
    }
    assert "x-missing-preview-asset-ids" in exposed_headers
    assert response.headers["X-Exported-Count"] == "3"
    assert response.headers["X-Missing-Asset-Ids"] == ",".join(
        [no_original_asset_id, unknown_asset_id]
    )
    assert response.headers["X-Missing-Preview-Asset-Ids"] == quote(
        text_asset_id, safe="-._~"
    )
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "private, no-store"

    with ZipFile(BytesIO(response.content)) as archive:
        members = archive.namelist()
        assert len(members) == len(set(members))
        assert len(members) == 5
        assert all(
            part not in {".", ".."}
            for member in members
            for part in member.split("/")
        )

        image_original_path = next(
            member for member in members if member.endswith("/原文件/panel.png")
        )
        model_original_path = next(
            member for member in members if member.endswith("/原文件/mesh.obj")
        )
        text_original_path = next(
            member for member in members if member.endswith("/原文件/notes.txt")
        )
        image_preview_path = next(
            member
            for member in members
            if member.endswith("/预览图/预览.png") and image_asset_id in member
        )
        model_preview_path = next(
            member
            for member in members
            if member.endswith("/预览图/预览.png") and model_asset_id in member
        )
        assert image_preview_path.startswith("资源/")
        assert model_preview_path.startswith("资源/")
        assert "Pump" in text_original_path
        assert "/" not in text_original_path.removeprefix("资源/").split("/原文件/")[0]
        model_folder = model_original_path.split("/原文件/")[0]
        text_folder = text_original_path.split("/原文件/")[0]
        assert model_folder != text_folder
        assert model_asset_id in model_folder
        assert text_asset_id in text_folder
        assert archive.read(image_original_path) == image_original
        assert archive.read(model_original_path) == b"synthetic model original"
        assert archive.read(text_original_path) == text_original
        assert archive.read(image_preview_path) == client.get(
            f"/api/assets/{quote(image_asset_id, safe='')}/original-file/thumbnail"
        ).content
        assert archive.read(model_preview_path) == model_preview
        assert not any(no_original_asset_id in member for member in members)
        assert not any(unknown_asset_id in member for member in members)


def test_selected_bundle_rejects_empty_selection_like_existing_batch_download(client):
    response = client.post("/api/assets/selected-bundle", json={"asset_ids": []})

    assert response.status_code == 400
    assert "选择" in response.json()["detail"]
