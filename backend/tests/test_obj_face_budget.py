from pathlib import Path

import pytest

from spatial_asset_hub.asset_models.obj_face_budget import (
    ObjFaceBudget,
    scan_obj_face_budget,
)


def test_scan_counts_vertices_polygon_faces_and_fan_triangles(tmp_path):
    model = tmp_path / "mesh.obj"
    model.write_text(
        "v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n"
        "vt 0 0\nvn 0 0 1\nf 1/1/1 2/1/1 3/1/1 4/1/1 # quad\n"
        "f -4 -3 -2\n",
        encoding="utf-8",
    )

    assert scan_obj_face_budget(model) == ObjFaceBudget(
        vertex_count=4,
        face_count=2,
        triangle_count=3,
    )


def test_scan_surfaces_unreadable_file_instead_of_returning_zero(tmp_path, monkeypatch):
    model = tmp_path / "unreadable.obj"
    model.write_text("# fixture\n", encoding="utf-8")

    def fail_read(_path):
        raise PermissionError("fixture permission error")

    monkeypatch.setattr(Path, "read_bytes", fail_read)

    with pytest.raises(PermissionError, match="fixture permission error"):
        scan_obj_face_budget(model)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("v 0 0 0\nf 1 1\n", "至少需要三个顶点"),
        ("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 4\n", "不存在的顶点"),
    ],
)
def test_scan_rejects_invalid_faces(tmp_path, source, message):
    model = tmp_path / "invalid.obj"
    model.write_text(source, encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        scan_obj_face_budget(model)
