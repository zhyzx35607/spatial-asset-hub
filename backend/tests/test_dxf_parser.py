"""Unit tests for pure-Python DXF spatial parser, Shoelace geometry, and SVG projection."""

from __future__ import annotations

import pytest

from app.dxf_parser import (
    clean_mtext,
    parse_dxf_floorplan,
    point_in_polygon,
    polygon_centroid,
    shoelace_area,
)
from app.seed import FLOOR_DXF_SPECS, build_ascii_dxf


def test_shoelace_area_rectangle():
    rect = [(0.0, 0.0), (12.0, 0.0), (12.0, 8.0), (0.0, 8.0)]
    assert shoelace_area(rect) == pytest.approx(96.0)


def test_shoelace_area_clockwise_and_counterclockwise_invariant():
    ccw = [(0.0, 0.0), (10.0, 0.0), (10.0, 6.0), (4.0, 6.0), (4.0, 10.0), (0.0, 10.0)]
    cw = list(reversed(ccw))
    # L-shape: 10*6 + 4*4 = 60 + 16 = 76
    assert shoelace_area(ccw) == pytest.approx(76.0)
    assert shoelace_area(cw) == pytest.approx(76.0)


def test_shoelace_area_closed_duplicate_endpoint():
    tri = [(0.0, 0.0), (6.0, 0.0), (0.0, 8.0), (0.0, 0.0)]
    assert shoelace_area(tri) == pytest.approx(24.0)


def test_shoelace_area_degenerate_under_three_points():
    assert shoelace_area([]) == 0.0
    assert shoelace_area([(1.0, 2.0), (3.0, 4.0)]) == 0.0


def test_polygon_centroid_rectangle():
    rect = [(2.0, 4.0), (10.0, 4.0), (10.0, 12.0), (2.0, 12.0)]
    cx, cy = polygon_centroid(rect)
    assert cx == pytest.approx(6.0)
    assert cy == pytest.approx(8.0)


def test_point_in_polygon_inside_outside_and_boundary():
    poly = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    assert point_in_polygon((5.0, 5.0), poly) is True
    assert point_in_polygon((10.0, 5.0), poly) is True  # on edge
    assert point_in_polygon((0.0, 0.0), poly) is True   # on vertex
    assert point_in_polygon((12.0, 5.0), poly) is False
    assert point_in_polygon((-0.5, 5.0), poly) is False


def test_point_in_concave_l_polygon():
    l_poly = [(0, 0), (10, 0), (10, 4), (4, 4), (4, 10), (0, 10)]
    assert point_in_polygon((2.0, 8.0), l_poly) is True
    assert point_in_polygon((8.0, 2.0), l_poly) is True
    assert point_in_polygon((7.0, 7.0), l_poly) is False


def test_clean_mtext_formatting_codes():
    raw = r"{\fArial|b1|i0;A201}\P\H0.8x;核心研发一部"
    assert clean_mtext(raw) == "A201 核心研发一部"


def test_parse_lwpolyline_with_text_matching():
    dxf = build_ascii_dxf(
        [
            ("ROOM", "R101 算法实验室", [(0, 0), (10, 0), (10, 8), (0, 8)]),
            ("ROOM", "R102 会议室", [(10, 0), (18, 0), (18, 8), (10, 8)]),
        ],
        outline=(0, 0, 18, 8),
    )
    res = parse_dxf_floorplan(dxf, scale_to_meter=1.0, usable_ratio=0.85)
    assert len(res.rooms) == 2
    by_code = {r.room_code: r for r in res.rooms}
    assert "R101" in by_code
    assert by_code["R101"].room_name == "算法实验室"
    assert by_code["R101"].gross_area_sqm == pytest.approx(80.0)
    assert by_code["R101"].usable_area_sqm == pytest.approx(68.0)
    assert by_code["R102"].gross_area_sqm == pytest.approx(64.0)
    assert by_code["R101"].svg_path.startswith("M ")
    assert by_code["R101"].svg_path.endswith(" Z")


def test_parse_legacy_polyline_vertex_seqend_and_mtext():
    dxf = "\n".join(
        [
            "0", "SECTION", "2", "ENTITIES",
            "0", "POLYLINE", "8", "LAB", "70", "1",
            "0", "VERTEX", "10", "0", "20", "0",
            "0", "VERTEX", "10", "15", "20", "0",
            "0", "VERTEX", "10", "15", "20", "10",
            "0", "VERTEX", "10", "0", "20", "10",
            "0", "SEQEND",
            "0", "MTEXT", "8", "TEXT", "10", "7.5", "20", "5.0",
            "1", r"{\fSimHei;L301}\P光学检测室",
            "0", "ENDSEC", "0", "EOF",
        ]
    )
    res = parse_dxf_floorplan(dxf)
    assert len(res.rooms) == 1
    rm = res.rooms[0]
    assert rm.room_code == "L301"
    assert rm.room_name == "光学检测室"
    assert rm.gross_area_sqm == pytest.approx(150.0)
    assert rm.label_matched is True


def test_parse_millimeter_unit_scaling():
    dxf = build_ascii_dxf(
        [("OFFICE", "M101 毫米制图纸房间", [(0, 0), (6000, 0), (6000, 5000), (0, 5000)])],
        outline=(0, 0, 6000, 5000),
    )
    res = parse_dxf_floorplan(dxf, scale_to_meter=0.001, usable_ratio=0.80)
    assert len(res.rooms) == 1
    assert res.rooms[0].gross_area_sqm == pytest.approx(30.0)
    assert res.rooms[0].usable_area_sqm == pytest.approx(24.0)


def test_unlabeled_room_fallback_and_unmatched_outside_label():
    dxf = "\n".join(
        [
            "0", "SECTION", "2", "ENTITIES",
            "0", "LWPOLYLINE", "8", "ROOM", "70", "1",
            "10", "0", "20", "0",
            "10", "8", "20", "0",
            "10", "8", "20", "6",
            "10", "0", "20", "6",
            "0", "TEXT", "8", "NOTE", "10", "50", "20", "50", "1", "图框外部说明文字",
            "0", "ENDSEC", "0", "EOF",
        ]
    )
    res = parse_dxf_floorplan(dxf)
    assert len(res.rooms) == 1
    assert res.rooms[0].room_code == "RM-001"
    assert res.rooms[0].label_matched is False
    assert "图框外部说明文字" in res.unmatched_labels


def test_open_polyline_and_tiny_noise_polygon_skipped_with_warnings():
    dxf = "\n".join(
        [
            "0", "SECTION", "2", "ENTITIES",
            # Open wall line (flag 0)
            "0", "LWPOLYLINE", "8", "WALL", "70", "0",
            "10", "0", "20", "0", "10", "20", "20", "0", "10", "20", "20", "10",
            # Tiny column pillar 0.2m x 0.2m = 0.04 sqm (< 0.25 sqm threshold)
            "0", "LWPOLYLINE", "8", "COLUMN", "70", "1",
            "10", "1", "20", "1", "10", "1.2", "20", "1", "10", "1.2", "20", "1.2", "10", "1", "20", "1.2",
            # Valid room
            "0", "LWPOLYLINE", "8", "ROOM", "70", "1",
            "10", "0", "20", "0", "10", "10", "20", "0", "10", "10", "20", "8", "10", "0", "20", "8",
            "0", "ENDSEC", "0", "EOF",
        ]
    )
    res = parse_dxf_floorplan(dxf)
    assert len(res.rooms) == 1
    assert len(res.warnings) >= 2


def test_nested_polygon_matches_innermost_room():
    dxf = "\n".join(
        [
            "0", "SECTION", "2", "ENTITIES",
            # Outer hall 20x20 = 400
            "0", "LWPOLYLINE", "8", "HALL", "70", "1",
            "10", "0", "20", "0", "10", "20", "20", "0", "10", "20", "20", "20", "10", "0", "20", "20",
            # Inner booth 4x4 = 16 inside (8..12, 8..12)
            "0", "LWPOLYLINE", "8", "BOOTH", "70", "1",
            "10", "8", "20", "8", "10", "12", "20", "8", "10", "12", "20", "12", "10", "8", "20", "12",
            "0", "TEXT", "8", "LBL", "10", "10", "20", "10", "1", "B01 静音舱",
            "0", "TEXT", "8", "LBL", "10", "3", "20", "3", "1", "H01 开放大厅",
            "0", "ENDSEC", "0", "EOF",
        ]
    )
    res = parse_dxf_floorplan(dxf)
    by_code = {r.room_code: r for r in res.rooms}
    assert by_code["B01"].gross_area_sqm == pytest.approx(16.0)
    assert by_code["H01"].gross_area_sqm == pytest.approx(400.0)


@pytest.mark.parametrize(
    "bad_dxf,match_msg",
    [
        ("", "empty"),
        ("NOT_AN_INT\nSECTION\n0\nEOF", "Invalid DXF group code"),
        ("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF", "No valid closed room polygons"),
    ],
)
def test_malformed_or_empty_dxf_raises_value_error(bad_dxf: str, match_msg: str):
    with pytest.raises(ValueError, match=match_msg):
        parse_dxf_floorplan(bad_dxf)


def test_invalid_scale_or_usable_ratio_rejected():
    dxf = build_ascii_dxf([("ROOM", "A101 办公室", [(0, 0), (5, 0), (5, 5), (0, 5)])])
    with pytest.raises(ValueError, match="scale_to_meter"):
        parse_dxf_floorplan(dxf, scale_to_meter=0)
    with pytest.raises(ValueError, match="usable_ratio"):
        parse_dxf_floorplan(dxf, usable_ratio=1.5)


def test_all_five_synthetic_campus_dxf_files_parse_cleanly():
    for name, spec in FLOOR_DXF_SPECS.items():
        raw = build_ascii_dxf(spec["rooms"])
        parsed = parse_dxf_floorplan(raw)
        assert len(parsed.rooms) == len(spec["rooms"]), f"Mismatch in {name}"
        assert all(r.label_matched for r in parsed.rooms)
        assert parsed.total_gross_area_sqm == pytest.approx(1152.0)


def test_dxf_insert_transform_rotates_nested_room_geometry():
    source = """0
SECTION
2
BLOCKS
0
BLOCK
2
UNIT
10
0
20
0
0
LWPOLYLINE
8
0
70
1
10
0
20
0
10
4
20
0
10
4
20
2
10
0
20
2
0
ENDBLK
0
ENDSEC
0
SECTION
2
ENTITIES
0
INSERT
2
UNIT
8
ROOM
10
10
20
20
41
2
42
1
50
90
0
TEXT
8
LABEL
10
8
20
24
1
ROTATED-01
0
ENDSEC
0
EOF"""
    parsed = parse_dxf_floorplan(source, usable_ratio=1)
    room = next(room for room in parsed.rooms if room.label_matched)
    assert room.room_code == "ROTATED-01"
    assert room.gross_area_sqm == pytest.approx(16, abs=1e-6)
    assert min(point.x for point in room.vertices) == pytest.approx(8)
    assert max(point.y for point in room.vertices) == pytest.approx(28)
