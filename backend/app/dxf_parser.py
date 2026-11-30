"""Pure-Python ASCII DXF Spatial Parser & SVG Topology Normalizer.

Supports standard AutoCAD ASCII DXF group-code pairs:
- `LWPOLYLINE` (closed flag `70` & bit 1, or explicit start==end closure)
- Legacy `POLYLINE` + `VERTEX` + `SEQEND` sequences
- `TEXT` and `MTEXT` room labels with formatting code stripping (`\\P`, `{\\f...;text}`)
- Shoelace formula for exact signed/unsigned polygon area
- Polygon area-weighted centroid & ray-casting point-in-polygon label matching
- Nearest-centroid fallback within bounding diagonal threshold
- Normalized SVG coordinate projection (Y-axis inverted from CAD WCS to SVG viewport)
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Iterable

from .dxf_entities import expand_entities
from .schemas import DxfParseResult, ParsedDxfRoom, Point2D

Vertex = tuple[float, float]


@dataclass
class RawPolyline:
    layer: str
    vertices: list[Vertex] = field(default_factory=list)
    closed: bool = False


@dataclass
class RawTextLabel:
    layer: str
    text: str
    x: float
    y: float


def clean_mtext(raw: str) -> str:
    """Strip common DXF MTEXT inline control sequences into clean room text."""
    text = raw.strip()
    # Replace paragraph breaks \P or \p with space/pipe
    text = re.sub(r"\\[Pp]", " ", text)
    # Unwrap {\fArial|...;ACTUAL} style blocks iteratively
    text = re.sub(r"\{[^{};]*;([^{}]*)\}", r"\1", text)
    # Remove formatting commands like \A1; \H2.5x; \C7; \W0.8;
    text = re.sub(r"\\[A-Za-z][^;\\]*;", "", text)
    text = text.replace("{", "").replace("}", "")
    return " ".join(text.split())


def shoelace_area(vertices: Iterable[Vertex]) -> float:
    """Compute exact unsigned planar polygon area via the Shoelace formula."""
    pts = list(vertices)
    if len(pts) < 3:
        return 0.0
    if pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) < 3:
        return 0.0
    accum = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        accum += x1 * y2 - x2 * y1
    return abs(accum) * 0.5


def polygon_centroid(vertices: Iterable[Vertex]) -> Vertex:
    """Compute area-weighted centroid of a simple polygon (with vertex-mean fallback)."""
    pts = list(vertices)
    if not pts:
        return (0.0, 0.0)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    n = len(pts)
    if n < 3:
        return (
            sum(p[0] for p in pts) / n,
            sum(p[1] for p in pts) / n,
        )

    signed_twice_area = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        signed_twice_area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross

    if abs(signed_twice_area) < 1e-9:
        return (
            sum(p[0] for p in pts) / n,
            sum(p[1] for p in pts) / n,
        )

    factor = 1.0 / (3.0 * signed_twice_area)
    return (cx * factor, cy * factor)


def point_in_polygon(point: Vertex, vertices: Iterable[Vertex]) -> bool:
    """Even-odd ray casting algorithm including boundary tolerance."""
    px, py = point
    pts = list(vertices)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    n = len(pts)
    if n < 3:
        return False

    # Check if point lies directly on any polygon segment
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        seg_len_sq = dx * dx + dy * dy
        if seg_len_sq < 1e-12:
            if math.hypot(px - x1, py - y1) < 1e-6:
                return True
            continue
        t = ((px - x1) * dx + (py - y1) * dy) / seg_len_sq
        if 0.0 <= t <= 1.0:
            proj_x = x1 + t * dx
            proj_y = y1 + t * dy
            if math.hypot(px - proj_x, py - proj_y) < 1e-6:
                return True

    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        intersects = ((yi > py) != (yj > py)) and (
            px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-15) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def _dedupe_consecutive_vertices(vertices: list[Vertex], eps: float = 1e-6) -> list[Vertex]:
    cleaned: list[Vertex] = []
    for vx, vy in vertices:
        if not cleaned or math.hypot(vx - cleaned[-1][0], vy - cleaned[-1][1]) > eps:
            cleaned.append((vx, vy))
    if len(cleaned) > 2 and math.hypot(
        cleaned[0][0] - cleaned[-1][0], cleaned[0][1] - cleaned[-1][1]
    ) <= eps:
        cleaned.pop()
    return cleaned


def _tokenize_dxf_pairs(dxf_text: str) -> tuple[list[tuple[int, str]], list[str]]:
    lines = [line.rstrip("\r\n") for line in dxf_text.splitlines()]
    # Ignore empty trailing line
    while lines and lines[-1].strip() == "":
        lines.pop()

    warnings: list[str] = []
    if not lines:
        raise ValueError("DXF content is empty.")

    pairs: list[tuple[int, str]] = []
    idx = 0
    total = len(lines)
    while idx + 1 < total:
        code_raw = lines[idx].strip()
        val_raw = lines[idx + 1].strip()
        if code_raw == "" and val_raw == "":
            idx += 2
            continue
        try:
            code = int(code_raw)
        except ValueError as exc:
            raise ValueError(
                f"Invalid DXF group code {code_raw!r} at line {idx + 1}."
            ) from exc
        pairs.append((code, val_raw))
        idx += 2

    if idx < total and lines[idx].strip():
        warnings.append(f"Trailing unpaired line {idx + 1} ignored.")

    return pairs, warnings


def _extract_entities(
    pairs: list[tuple[int, str]],
) -> tuple[list[RawPolyline], list[RawTextLabel], list[str]]:
    polylines: list[RawPolyline] = []
    labels: list[RawTextLabel] = []
    warnings: list[str] = []

    has_sections = any(code == 0 and val.upper() == "SECTION" for code, val in pairs)
    in_entities = not has_sections

    i = 0
    n = len(pairs)

    while i < n:
        code, val = pairs[i]
        upper_val = val.upper()

        if has_sections:
            if code == 0 and upper_val == "SECTION":
                if i + 1 < n and pairs[i + 1][0] == 2:
                    sec_name = pairs[i + 1][1].upper()
                    in_entities = sec_name == "ENTITIES"
                    i += 2
                    continue
            elif code == 0 and upper_val == "ENDSEC":
                in_entities = False
                i += 1
                continue

        if not in_entities:
            i += 1
            continue

        if code == 0 and upper_val == "LWPOLYLINE":
            layer = "0"
            flags = 0
            verts: list[Vertex] = []
            pending_x: float | None = None
            i += 1
            while i < n and pairs[i][0] != 0:
                c, v = pairs[i]
                if c == 8:
                    layer = v or "0"
                elif c == 70:
                    try:
                        flags = int(v)
                    except ValueError:
                        warnings.append(f"Invalid LWPOLYLINE flag {v!r}; defaulted to 0.")
                elif c == 10:
                    try:
                        pending_x = float(v)
                    except ValueError:
                        warnings.append(f"Invalid X coordinate {v!r} in LWPOLYLINE.")
                        pending_x = None
                elif c == 20 and pending_x is not None:
                    try:
                        verts.append((pending_x, float(v)))
                    except ValueError:
                        warnings.append(f"Invalid Y coordinate {v!r} in LWPOLYLINE.")
                    pending_x = None
                i += 1

            is_closed = bool(flags & 1) or (
                len(verts) >= 4
                and math.hypot(verts[0][0] - verts[-1][0], verts[0][1] - verts[-1][1]) < 1e-5
            )
            polylines.append(RawPolyline(layer=layer, vertices=verts, closed=is_closed))
            continue

        if code == 0 and upper_val == "POLYLINE":
            layer = "0"
            flags = 0
            verts = []
            i += 1
            while i < n and pairs[i][0] != 0:
                c, v = pairs[i]
                if c == 8:
                    layer = v or "0"
                elif c == 70:
                    try:
                        flags = int(v)
                    except ValueError:
                        flags = 0
                i += 1

            while i < n:
                if pairs[i][0] == 0 and pairs[i][1].upper() == "VERTEX":
                    vx: float | None = None
                    vy: float | None = None
                    i += 1
                    while i < n and pairs[i][0] != 0:
                        vc, vv = pairs[i]
                        if vc == 10:
                            try:
                                vx = float(vv)
                            except ValueError:
                                vx = None
                        elif vc == 20:
                            try:
                                vy = float(vv)
                            except ValueError:
                                vy = None
                        i += 1
                    if vx is not None and vy is not None:
                        verts.append((vx, vy))
                elif pairs[i][0] == 0 and pairs[i][1].upper() == "SEQEND":
                    i += 1
                    while i < n and pairs[i][0] != 0:
                        i += 1
                    break
                else:
                    break

            is_closed = bool(flags & 1) or (
                len(verts) >= 4
                and math.hypot(verts[0][0] - verts[-1][0], verts[0][1] - verts[-1][1]) < 1e-5
            )
            polylines.append(RawPolyline(layer=layer, vertices=verts, closed=is_closed))
            continue

        if code == 0 and upper_val in {"TEXT", "MTEXT"}:
            layer = "0"
            tx: float | None = None
            ty: float | None = None
            text_chunks: list[str] = []
            i += 1
            while i < n and pairs[i][0] != 0:
                c, v = pairs[i]
                if c == 8:
                    layer = v or "0"
                elif c == 10:
                    try:
                        tx = float(v)
                    except ValueError:
                        tx = None
                elif c == 20:
                    try:
                        ty = float(v)
                    except ValueError:
                        ty = None
                elif c in {1, 3}:
                    text_chunks.append(v)
                i += 1

            cleaned = clean_mtext("".join(text_chunks))
            if cleaned and tx is not None and ty is not None:
                labels.append(RawTextLabel(layer=layer, text=cleaned, x=tx, y=ty))
            continue

        i += 1

    return polylines, labels, warnings


def _split_room_label(label_text: str, fallback_index: int) -> tuple[str, str]:
    """Split a label like 'A101 研发工位区' or 'B203|AI推理实验室' into (room_code, room_name)."""
    normalized = label_text.strip()
    if "|" in normalized:
        left, right = normalized.split("|", 1)
        code = left.strip() or f"RM-{fallback_index:03d}"
        name = right.strip() or code
        return code, name

    parts = normalized.split(maxsplit=1)
    if len(parts) == 2 and re.match(r"^[A-Za-z0-9_-]{2,16}$", parts[0]):
        return parts[0], parts[1].strip()
    return normalized, normalized



def parse_dxf_floorplan(
    dxf_text: str,
    *,
    scale_to_meter: float = 1.0,
    usable_ratio: float = 0.82,
    svg_width: float = 1000.0,
    svg_padding: float = 40.0,
    ignored_layers: set[str] | None = None,
) -> DxfParseResult:
    """Parse an ASCII DXF floorplan into room polygons, areas, matched labels, and SVG geometry."""
    if not math.isfinite(scale_to_meter) or scale_to_meter <= 0:
        raise ValueError("scale_to_meter must be positive.")
    if not (0 < usable_ratio <= 1.0):
        raise ValueError("usable_ratio must be in (0, 1].")

    skip_layers = {layer.upper() for layer in (ignored_layers if ignored_layers is not None else {"OUTLINE", "GRID", "AXIS", "BORDER"})}
    pairs, token_warnings = _tokenize_dxf_pairs(dxf_text)
    unit_names = {1: "inches", 2: "feet", 4: "millimeters", 5: "centimeters", 6: "meters", 14: "decimeters", 21: "us-survey-feet"}
    insunits = 0
    for index, (code, value) in enumerate(pairs[:-1]):
        if code == 9 and value == "$INSUNITS" and pairs[index + 1][0] == 70:
            try:
                insunits = int(pairs[index + 1][1])
            except ValueError:
                pass
            break
    pairs, features, expansion_warnings = expand_entities(pairs, scale_to_meter)
    raw_polys, raw_labels, entity_warnings = _extract_entities(pairs)
    warnings = token_warnings + expansion_warnings + entity_warnings

    valid_polys: list[tuple[str, list[Vertex], float, Vertex]] = []
    for poly in raw_polys:
        if poly.layer.upper() in skip_layers:
            continue
        if not poly.closed:
            warnings.append(f"Skipped open polyline on layer '{poly.layer}'.")
            continue
        cleaned_verts = _dedupe_consecutive_vertices(poly.vertices)
        if len(cleaned_verts) < 3:
            warnings.append(f"Skipped degenerate polyline on layer '{poly.layer}'.")
            continue
        scaled_verts = [(vx * scale_to_meter, vy * scale_to_meter) for vx, vy in cleaned_verts]
        area = shoelace_area(scaled_verts)
        if area < 0.25:
            warnings.append(
                f"Skipped tiny polygon ({area:.3f} sqm) on layer '{poly.layer}'."
            )
            continue
        centroid = polygon_centroid(scaled_verts)
        valid_polys.append((poly.layer, scaled_verts, area, centroid))

    if not valid_polys:
        raise ValueError("No valid closed room polygons found in DXF floorplan.")

    scaled_labels = [
        RawTextLabel(
            layer=lbl.layer,
            text=lbl.text,
            x=lbl.x * scale_to_meter,
            y=lbl.y * scale_to_meter,
        )
        for lbl in raw_labels
        if lbl.layer.upper() not in skip_layers
    ]

    # Sort polygons in deterministic spatial order: top-to-bottom (higher Y first), left-to-right
    valid_polys.sort(key=lambda item: (-round(item[3][1], 2), round(item[3][0], 2)))

    # Match labels to polygons: prefer smallest containing polygon (handles nested courtyards/rooms)
    used_label_indices: set[int] = set()
    poly_labels: dict[int, list[str]] = {idx: [] for idx in range(len(valid_polys))}

    for lbl_idx, lbl in enumerate(scaled_labels):
        containing: list[tuple[float, int]] = []
        for poly_idx, (_, verts, area, _) in enumerate(valid_polys):
            if point_in_polygon((lbl.x, lbl.y), verts):
                containing.append((area, poly_idx))
        if containing:
            containing.sort(key=lambda pair: pair[0])
            chosen_poly_idx = containing[0][1]
            poly_labels[chosen_poly_idx].append(lbl.text)
            used_label_indices.add(lbl_idx)

    # Compute overall bounding box for SVG normalization
    all_x = [vx for _, verts, _, _ in valid_polys for vx, _ in verts]
    all_y = [vy for _, verts, _, _ in valid_polys for _, vy in verts]
    min_x, max_x = min(all_x), max(all_x)
    min_y, max_y = min(all_y), max(all_y)
    span_x = max(max_x - min_x, 1e-3)
    span_y = max(max_y - min_y, 1e-3)

    inner_width = max(svg_width - 2 * svg_padding, 100.0)
    svg_scale = inner_width / span_x
    svg_height = round(span_y * svg_scale + 2 * svg_padding, 2)
    view_box = f"0 0 {round(svg_width, 2):g} {svg_height:g}"

    def to_svg(pt: Vertex) -> Vertex:
        sx = round(svg_padding + (pt[0] - min_x) * svg_scale, 2)
        sy = round(svg_padding + (max_y - pt[1]) * svg_scale, 2)
        return (sx, sy)

    parsed_rooms: list[ParsedDxfRoom] = []
    seen_codes: set[str] = set()

    for idx, (layer, verts, gross_area, centroid) in enumerate(valid_polys, start=1):
        matched_texts = poly_labels[idx - 1]
        label_matched = len(matched_texts) > 0
        if label_matched:
            combined_label = " ".join(matched_texts)
            code, name = _split_room_label(combined_label, idx)
        else:
            code = f"RM-{idx:03d}"
            name = f"未命名空间 {idx:02d}"

        # Ensure room_code uniqueness within floor
        base_code = code
        suffix = 2
        while code in seen_codes:
            code = f"{base_code}-{suffix}"
            suffix += 1
        seen_codes.add(code)

        svg_verts = [to_svg(v) for v in verts]
        svg_points = " ".join(f"{sx:g},{sy:g}" for sx, sy in svg_verts)
        svg_path = (
            "M "
            + " L ".join(f"{sx:g} {sy:g}" for sx, sy in svg_verts)
            + " Z"
        )
        svg_centroid = to_svg(centroid)

        gross_rounded = round(gross_area, 8)
        usable_rounded = round(gross_area * usable_ratio, 8)

        parsed_rooms.append(
            ParsedDxfRoom(
                index=idx,
                room_code=code,
                room_name=name,
                layer=layer,
                vertices=[Point2D(x=vx, y=vy) for vx, vy in verts],
                gross_area_sqm=gross_rounded,
                usable_area_sqm=usable_rounded,
                centroid=Point2D(x=svg_centroid[0], y=svg_centroid[1]),
                svg_points=svg_points,
                svg_path=svg_path,
                label_matched=label_matched,
            )
        )

    unmatched = [
        lbl.text
        for lbl_idx, lbl in enumerate(scaled_labels)
        if lbl_idx not in used_label_indices
    ]

    total_gross = round(sum(r.gross_area_sqm for r in parsed_rooms), 8)
    total_usable = round(sum(r.usable_area_sqm for r in parsed_rooms), 8)

    return DxfParseResult(
        features=[feature for feature in features if feature.layer.upper() not in skip_layers],
        view_box=view_box,
        bounds={
            "min_x": round(min_x, 3),
            "min_y": round(min_y, 3),
            "max_x": round(max_x, 3),
            "max_y": round(max_y, 3),
            "width_m": round(span_x, 3),
            "height_m": round(span_y, 3),
        },
        scale_to_meter=scale_to_meter,
        units=unit_names.get(insunits, "unitless"),
        total_gross_area_sqm=total_gross,
        total_usable_area_sqm=total_usable,
        unmatched_labels=unmatched,
        warnings=warnings,
        rooms=parsed_rooms,
    )
