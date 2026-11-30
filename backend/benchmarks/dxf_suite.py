"""Generate and exercise thirty deterministic, geometrically varied ASCII DXF floorplans."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from app.dxf_parser import parse_dxf_floorplan


def _poly(points, layer="ROOM"):
    result = ["0", "LWPOLYLINE", "8", layer, "70", "1"]
    for x, y in points:
        result.extend(["10", f"{x:.8f}", "20", f"{y:.8f}"])
    return result


def _label(code, name, x, y):
    return ["0", "TEXT", "8", "LABEL", "10", f"{x:.8f}", "20", f"{y:.8f}", "1", f"{code} {name}"]


def generate_case(index):
    angle = math.radians((index * 17) % 60 - 30)
    cosine, sine = math.cos(angle), math.sin(angle)
    names = ["研发室", "静音舱", "会议室", "消防前室"]
    points = []
    labels = []
    for number in range(6):
        x, y = number % 3 * 12, number // 3 * 10
        shapes = [
            [(0, 0), (8, 0), (8, 6), (0, 6)],
            [(0, 0), (8, 0), (8, 2), (3, 2), (3, 6), (0, 6)],
            [(0, 0), (8, 0), (8, 6), (6, 6), (6, 2), (2, 2), (2, 6), (0, 6)],
            [(0, 0), (8, 0), (8, 6), (0, 6), (0, 4), (4, 4), (4, 0)],
        ]
        shape = shapes[(index + number) % len(shapes)]
        origin_x, origin_y = 100 + x, 100 + y

        def rotate(px, py):
            return (origin_x + px * cosine - py * sine, origin_y + px * sine + py * cosine)

        vertices = [rotate(px, py) for px, py in shape]
        points.extend(_poly(vertices))
        points.extend(_poly([(origin_x + 2, origin_y + 2), (origin_x + 4, origin_y + 2),
                             (origin_x + 4, origin_y + 4), (origin_x + 2, origin_y + 4)], "GRID"))
        points.extend(_poly([(origin_x - 2, origin_y - 2), (origin_x - 1, origin_y - 2),
                             (origin_x - 1, origin_y - 1), (origin_x - 2, origin_y - 1)], "GRID"))
        points.extend(["0", "CIRCLE", "8", "NOISE", "10", str(origin_x + 1),
                       "20", str(origin_y + 1), "40", "0.3"])
        shape_type = (index + number) % 4
        label_points = {0: (1, 1), 1: (3, 3), 2: (1, 1), 3: (6, 2)}
        if shape_type == 3:
            label_points[3] = (6, 4) if (index + number) % 3 == 0 else (6, 2)
        label_x, label_y = rotate(*label_points[shape_type])
        labels.extend(_label(f"R{index:02d}{number:02d}", f"{names[(index + number) % len(names)]}{number}",
                             label_x, label_y))
        if shape_type == 0 and number == (4 - index % 4) % 4:
            points.extend(_poly([rotate(px, py) for px, py in [(4, 2), (6, 2), (6, 4), (4, 4)]]))
            labels.extend(_label(f"R{index:02d}S", "大厅内嵌静音舱", *rotate(5, 3)))
    if index % 2 == 0:
        angle_degrees = math.degrees(angle)
        points.extend(["0", "INSERT", "2", "MARKER", "8", "NOISE", "10", "500", "20", "500",
                       "41", "1", "42", "1", "50", str(angle_degrees)])
    block = ["0", "SECTION", "2", "BLOCKS", "0", "BLOCK", "2", "MARKER", "10", "0", "20", "0",
             *_poly([(0, 0), (2, 0), (2, 1), (0, 1)], "0"), "0", "ENDBLK", "0", "ENDSEC"]
    body = points + labels
    pairs = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "6", "0", "ENDSEC",
             *block, "0", "SECTION", "2", "ENTITIES", *body, "0", "ENDSEC", "0", "EOF"]
    return "\n".join(pairs) + "\n"


def validate_case(index, content):
    # Analytic areas: rectangle, L, U, and rectangle with a missing corner.
    names = ["研发室", "静音舱", "会议室", "消防前室"]
    expected = {f"R{index:02d}{n:02d}": (f"{names[(index+n)%4]}{n}", (48, 28, 32, 32)[(index+n)%4])
                for n in range(6)}
    expected[f"R{index:02d}S"] = ("大厅内嵌静音舱", 4)
    parsed = parse_dxf_floorplan(content, ignored_layers={"GRID", "NOISE"}, usable_ratio=1)
    actual = {room.room_code: room for room in parsed.rooms if room.label_matched}
    if len(parsed.rooms) != len(expected) or actual.keys() != expected.keys():
        raise AssertionError(f"Case {index + 1} room/tag mismatch: {list(actual)}")
    if any(actual[code].room_name != name for code, (name, _) in expected.items()):
        raise AssertionError(f"Case {index + 1} room name mismatch")
    area_error = max(abs(actual[code].gross_area_sqm - area) for code, (_, area) in expected.items())
    if area_error >= 1e-4 or parsed.units != "meters":
        raise AssertionError(f"Case {index + 1} area or drawing unit mismatch: {area_error}")
    return {"case": index + 1, "rooms": len(parsed.rooms), "labels_matched": len(actual),
            "area_error_sqm": round(area_error, 8), "units": parsed.units}


def run_suite(directory=None):
    root = Path(directory) if directory else Path(__file__).resolve().parent / "generated"
    root.mkdir(parents=True, exist_ok=True)
    results = []
    for index in range(30):
        content = generate_case(index)
        (root / f"complex_{index + 1:02d}.dxf").write_text(content, encoding="utf-8")
        results.append(validate_case(index, content))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    results = run_suite()
    rendered = json.dumps(results, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
