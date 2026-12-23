"""Count OBJ vertices, polygon faces, and estimated triangles without rendering."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ObjFaceBudget:
    vertex_count: int
    face_count: int
    triangle_count: int


def scan_obj_face_budget(path: Path) -> ObjFaceBudget:
    """Count OBJ vertices, polygon faces, and estimated triangles using n - 2.

    File-system errors deliberately propagate so callers can report unreadable
    files instead of treating them as empty models.
    """
    if path.is_symlink():
        raise ValueError("符号链接不是可扫描的普通文件。")
    if not path.is_file():
        raise ValueError("路径不是普通文件。")

    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("OBJ 文件不是有效的 UTF-8 文本。") from exc

    vertex_count = 0
    face_count = 0
    triangle_count = 0
    for line in text.splitlines():
        fields = line.partition("#")[0].split()
        if not fields:
            continue
        if fields[0] == "v":
            if len(fields) < 4:
                raise ValueError("OBJ 顶点缺少坐标。")
            try:
                coordinates = tuple(float(value) for value in fields[1:4])
            except ValueError as exc:
                raise ValueError("OBJ 顶点坐标无效。") from exc
            if not all(math.isfinite(value) for value in coordinates):
                raise ValueError("模型包含非有限坐标。")
            vertex_count += 1
        elif fields[0] == "f":
            corner_count = len(fields) - 1
            if corner_count < 3:
                raise ValueError("OBJ 面至少需要三个顶点。")
            for entry in fields[1:]:
                try:
                    obj_index = int(entry.split("/", 1)[0])
                except ValueError as exc:
                    raise ValueError("OBJ 面包含无效的顶点索引。") from exc
                if obj_index == 0:
                    raise ValueError("OBJ 顶点索引不能为零。")
                index = obj_index - 1 if obj_index > 0 else vertex_count + obj_index
                if index < 0 or index >= vertex_count:
                    raise ValueError("OBJ 面引用了不存在的顶点。")
            face_count += 1
            triangle_count += corner_count - 2

    return ObjFaceBudget(vertex_count, face_count, triangle_count)
