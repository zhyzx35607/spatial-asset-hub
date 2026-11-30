"""Compare room boundaries in drawing coordinates, including concave polygons."""

from html import escape

from .dxf_parser import parse_dxf_floorplan, shoelace_area


def intersection_area(first, second):
    """Integrate overlap by slabs where every nonvertical edge is linear."""
    def edges(polygon):
        for a, b in zip(polygon, polygon[1:] + polygon[:1]):
            (x1, y1), (x2, y2) = sorted((a, b))
            if x1 != x2:
                slope = (y2 - y1) / (x2 - x1)
                yield x1, x2, slope, y1 - slope * x1

    low = max(min(x for x, _ in first), min(x for x, _ in second))
    high = min(max(x for x, _ in first), max(x for x, _ in second))
    if low >= high:
        return 0.0
    left, right = list(edges(first)), list(edges(second))
    events = {low, high}
    events.update(x for polygon in (first, second) for x, _ in polygon if low < x < high)
    for lo1, hi1, m1, b1 in left:
        for lo2, hi2, m2, b2 in right:
            if m1 != m2:
                x = (b2 - b1) / (m1 - m2)
                if max(low, lo1, lo2) < x < min(high, hi1, hi2):
                    events.add(x)

    def intervals(lines, x):
        ys = sorted(m * x + b for lo, hi, m, b in lines if lo < x < hi)
        return zip(ys[::2], ys[1::2])

    area = 0.0
    breaks = sorted(events)
    for a, b in zip(breaks, breaks[1:]):
        midpoint = (a + b) / 2
        area += (b - a) * sum(
            max(0.0, min(top, upper) - max(bottom, lower))
            for bottom, top in intervals(left, midpoint)
            for lower, upper in intervals(right, midpoint)
        )
    return area


def compare_floorplans(old, new):
    rooms = (old.rooms if old else [], new.rooms if new else [])
    polygons = [[[(p.x, p.y) for p in room.vertices] for room in version] for version in rooms]
    areas = [[shoelace_area(poly) for poly in version] for version in polygons]
    graph = {(side, i): set() for side in range(2) for i in range(len(rooms[side]))}
    scores = {}
    for i, a in enumerate(polygons[0]):
        for j, b in enumerate(polygons[1]):
            overlap = intersection_area(a, b)
            union = areas[0][i] + areas[1][j] - overlap
            iou = min(1.0, overlap / union) if union > 0 else 0
            if iou >= 0.3 or overlap >= 0.60 * min(areas[0][i], areas[1][j]):
                graph[0, i].add((1, j))
                graph[1, j].add((0, i))
                scores[i, j] = iou

    palette = {"added": "#198754", "removed": "#c73539", "area_changed": "#d89614",
               "label_changed": "#6564ac", "merged": "#d89614", "split": "#d89614",
               "redesigned": "#d89614", "geometry_changed": "#d89614"}
    all_points = [point for version in polygons for poly in version for point in poly]
    min_x = min((p[0] for p in all_points), default=0)
    max_y = max((p[1] for p in all_points), default=0)
    width = max((p[0] - min_x for p in all_points), default=0)
    height = max((max_y - p[1] for p in all_points), default=0)
    pad = max(width, height, 1) * 0.04
    view_box = f"0 0 {width + 2 * pad:g} {height + 2 * pad:g}"

    changes = []
    layers = []
    visited = set()
    for start in graph:
        if start in visited:
            continue
        component = set()
        queue = [start]
        while queue:
            node = queue.pop()
            if node not in component:
                component.add(node)
                queue.extend(graph[node] - component)
        visited.update(component)
        before, after = ([i for s, i in sorted(component) if s == side] for side in range(2))
        old_labels = [rooms[0][i].room_code for i in before]
        new_labels = [rooms[1][j].room_code for j in after]
        delta = round(sum(areas[1][j] for j in after) - sum(areas[0][i] for i in before), 6)
        iou = scores.get((before[0], after[0])) if before and after else None
        labels_changed = (
            [rooms[0][i].room_name for i in before] != [rooms[1][j].room_name for j in after]
            or old_labels != new_labels
        )
        if not before:
            kind = "added"
        elif not after:
            kind = "removed"
        elif len(before) == 1 and len(after) == 1 and labels_changed:
            kind = "label_changed"
        elif len(before) > 1 and len(after) > 1:
            kind = "redesigned"
        elif len(before) > 1:
            kind = "merged"
        elif len(after) > 1:
            kind = "split"
        elif abs(delta) > 1e-4:
            kind = "area_changed"
        elif iou is not None and iou < 0.99999:
            kind = "geometry_changed"
        elif labels_changed:
            kind = "label_changed"
        else:
            continue
        changes.append(dict(kind=kind, old_rooms=old_labels, new_rooms=new_labels,
                            delta_sqm=delta, iou=iou, labels_changed=labels_changed))
        for side, i in sorted(component):
            points = " ".join(f"{x - min_x + pad:g},{max_y - y + pad:g}" for x, y in polygons[side][i])
            layers.append(dict(points=points, kind=kind, color=palette[kind],
                               version="old" if side == 0 else "new",
                               label=rooms[side][i].room_code))
    markup = []
    for layer in layers:
        dash = ' stroke-dasharray="0.25 0.15"' if layer["version"] == "old" else ""
        markup.append(
            f'<polygon points="{layer["points"]}" fill="{layer["color"]}" fill-opacity="0.23" '
            f'stroke="{layer["color"]}" stroke-width="{pad / 12:g}"{dash}>'
            f'<title>{escape(layer["label"])}</title></polygon>'
        )
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view_box}">{"".join(markup)}</svg>'
    return dict(changes=changes, view_box=view_box, layers=layers, svg=svg)


def compare_dxf(old, new, **options):
    def parse(source):
        try:
            return parse_dxf_floorplan(source, **options)
        except ValueError as exc:
            if str(exc) == "No valid closed room polygons found in DXF floorplan.":
                return None
            raise

    return compare_floorplans(parse(old), parse(new))
