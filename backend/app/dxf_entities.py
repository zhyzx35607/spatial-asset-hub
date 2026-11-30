"""Expand planar DXF primitives into polylines for the room parser."""

import math
import re

from .schemas import DxfFeature, Point2D


def expand_entities(pairs, scale):
    records = []
    for code, value in pairs:
        if code == 0:
            records.append((value.upper(), []))
        elif records:
            records[-1][1].append((code, value))

    blocks = {}
    entities = []
    layer_properties = {}
    hidden = set()
    section = "" if any(kind == "SECTION" for kind, _ in records) else "ENTITIES"
    for kind, fields in records:
        data = dict(fields)
        if kind == "SECTION":
            section = data.get(2, "").upper()
        elif kind == "ENDSEC":
            section = ""
        elif section == "BLOCKS":
            if kind == "BLOCK":
                name = data.get(2, "").upper()
                blocks[name] = (float(data.get(10, 0)), float(data.get(20, 0)), [])
            elif kind != "ENDBLK":
                blocks[name][2].append((kind, fields))
        elif section == "TABLES" and kind == "LAYER":
            layer_name = data.get(2, "").upper()
            layer_properties[layer_name] = data
            if int(data.get(62, 7)) < 0 or int(data.get(70, 0)) & 1:
                hidden.add(layer_name)
        elif section == "ENTITIES":
            entities.append((kind, fields))

    output = []
    features = []
    transformed_labels = []
    warnings = []

    def walk(sequence, transform, inherited="0", chain=()):
        index = 0
        while index < len(sequence):
            kind, fields = sequence[index]
            index += 1
            legacy_vertices = []
            if kind == "POLYLINE":
                while index < len(sequence) and sequence[index][0] == "VERTEX":
                    legacy_vertices.append(dict(sequence[index][1]))
                    index += 1
                if index < len(sequence) and sequence[index][0] == "SEQEND":
                    index += 1
            if len(output) + len(features) > 1_000_000:
                raise ValueError("Expanded DXF exceeds the geometry limit.")
            data = dict(fields)
            layer = data.get(8, "0")
            layer = inherited if layer == "0" else layer
            if layer.upper() in hidden:
                continue

            def number(code, default=0, entity_data=data):
                result = float(entity_data.get(code, default))
                if not math.isfinite(result):
                    raise ValueError("DXF coordinates must be finite.")
                return result

            if kind == "INSERT":
                name = data.get(2, "").upper()
                if name not in blocks or name in chain or len(chain) >= 32:
                    warnings.append(f"Skipped unresolved or recursive INSERT {name!r}.")
                    continue
                bx, by, children = blocks[name]
                angle = math.radians(number(50))
                cos, sin = math.cos(angle), math.sin(angle)
                sx, sy = number(41, 1), number(42, 1)
                cols, rows = int(number(70, 1)), int(number(71, 1))
                if cols * rows > 10000:
                    raise ValueError("DXF block array exceeds the geometry limit.")
                for row in range(rows):
                    for col in range(cols):
                        tx, ty = number(10), number(20)
                        dx, dy = col * number(44), row * number(45)

                        def nested(x, y, base_x=bx, base_y=by, scale_x=sx,
                                   scale_y=sy, offset_x=dx, offset_y=dy,
                                   insert_x=tx, insert_y=ty, rotation_cos=cos,
                                   rotation_sin=sin, parent=transform):
                            px = (x - base_x) * scale_x + offset_x
                            py = (y - base_y) * scale_y + offset_y
                            return parent(
                                insert_x + rotation_cos * px - rotation_sin * py,
                                insert_y + rotation_sin * px + rotation_cos * py,
                            )

                        walk(children, nested, layer, (*chain, name))
                continue

            vertices = []
            if chain and kind in {"TEXT", "MTEXT"}:
                label = "".join(value for code, value in fields if code in {1, 3})
                transformed_labels.append((layer, label, *transform(number(10), number(20))))
                continue
            if kind in {"CIRCLE", "ARC"}:
                x, y, radius = number(10), number(20), number(40)
                if radius <= 0:
                    continue
                start = number(50)
                sweep = 360 if kind == "CIRCLE" else (number(51) - start) % 360
                steps = max(2, math.ceil(sweep))
                for step in range(steps + (kind == "ARC")):
                    angle = math.radians(start + sweep * step / steps)
                    vertices.append(transform(x + radius * math.cos(angle), y + radius * math.sin(angle)))
            elif kind == "POLYLINE":
                vertices = [transform(number(10, entity_data=vertex), number(20, entity_data=vertex))
                            for vertex in legacy_vertices if 10 in vertex and 20 in vertex]
            elif kind in {"TEXT", "MTEXT"}:
                output.extend([(0, kind), (8, layer)])
                output.extend((code, value) for code, value in fields if code != 8)
                continue
            else:
                x = None
                for code, value in fields:
                    if code == 10:
                        try:
                            x = float(value)
                        except ValueError:
                            x = None
                    elif code == 20 and x is not None:
                        try:
                            y = float(value)
                        except ValueError:
                            continue
                        if not math.isfinite(x) or not math.isfinite(y):
                            raise ValueError("DXF coordinates must be finite.")
                        vertices.append(transform(x, y))
                        x = None
                if kind == "LINE":
                    vertices.append(transform(number(11), number(21)))

            layer_record = layer_properties.get(layer.upper(), {})
            layer_metadata = " ".join([layer, layer_record.get(6, ""), layer_record.get(1000, "")])
            category = re.search(r"fire|egress|escape|消防|door|window|门|窗", layer_metadata, re.I)
            if category and vertices:
                marker = category[0].lower()
                feature = "door" if marker in {"door", "门"} else "window" if marker in {"window", "窗"} else "egress"
                features.append(DxfFeature(
                    kind=feature, layer=layer,
                    vertices=[Point2D(x=x * scale, y=y * scale) for x, y in vertices],
                    label=data.get(1),
                ))
                continue
            elif kind in {"CIRCLE", "ARC", "POLYLINE"} or (chain and kind == "LWPOLYLINE"):
                output.extend([(0, "LWPOLYLINE"), (8, layer)])
                output.append((70, "1" if kind == "CIRCLE" else "0" if kind == "ARC" else data.get(70, "0")))
                for x, y in vertices:
                    output.extend([(10, str(x)), (20, str(y))])
            else:
                output.extend([(0, kind), (8, layer)])
                output.extend((code, value) for code, value in fields if code != 8)

    walk(entities, lambda x, y: (x, y))
    for layer, label, x, y in transformed_labels:
        output.extend([(0, "TEXT"), (8, layer), (10, str(x)), (20, str(y)), (1, label)])
    return output, features, warnings
