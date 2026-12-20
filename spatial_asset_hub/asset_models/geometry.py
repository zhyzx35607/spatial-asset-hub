"""Parse small OBJ/STL meshes and render deterministic shaded previews."""

from __future__ import annotations

import math
import base64
import json
import re
import struct
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePath
from typing import Callable
from urllib.parse import unquote_to_bytes, urlsplit

from PIL import Image, ImageDraw, ImageFilter

MAX_VERTICES = 250_000
MAX_TRIANGLES = 50_000
PREVIEW_SIZE = (720, 540)
THUMBNAIL_SIZE = (200, 150)
_SUPERSAMPLE = 2


@dataclass(frozen=True)
class ModelPreview:
    triangle_count: int
    thumbnail_png: bytes
    preview_png: bytes
    dimensions: tuple[float, float, float]
    box_corners: tuple[tuple[float, float], ...]
    material_count: int | None = None
    texture_count: int | None = None
    textured_material_count: int | None = None
    missing_texture_count: int | None = None


class _PreviewError(ValueError):
    pass


def _fail(message: str) -> None:
    raise _PreviewError(message)


def _parse_obj(data: bytes) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        _fail("OBJ 文件不是有效的 UTF-8 文本。")

    vertices: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    for line in text.splitlines():
        fields = line.partition("#")[0].split()
        if not fields:
            continue
        if fields[0] == "v":
            if len(fields) < 4:
                _fail("OBJ 顶点缺少坐标。")
            if len(vertices) >= MAX_VERTICES:
                _fail(f"模型顶点数超过上限（{MAX_VERTICES}）。")
            try:
                point = (float(fields[1]), float(fields[2]), float(fields[3]))
            except ValueError:
                _fail("OBJ 顶点坐标无效。")
            if not all(math.isfinite(value) for value in point):
                _fail("模型包含非有限坐标。")
            vertices.append(point)
        elif fields[0] == "f":
            if len(fields) < 4:
                _fail("OBJ 面至少需要三个顶点。")
            indices: list[int] = []
            for entry in fields[1:]:
                try:
                    obj_index = int(entry.split("/", 1)[0])
                except ValueError:
                    _fail("OBJ 面包含无效的顶点索引。")
                if obj_index == 0:
                    _fail("OBJ 顶点索引不能为零。")
                index = obj_index - 1 if obj_index > 0 else len(vertices) + obj_index
                if index < 0 or index >= len(vertices):
                    _fail("OBJ 面引用了不存在的顶点。")
                indices.append(index)
            if len(triangles) + len(indices) - 2 > MAX_TRIANGLES:
                _fail(f"模型三角面数超过上限（{MAX_TRIANGLES}）。")
            triangles.extend(
                (indices[0], indices[index], indices[index + 1])
                for index in range(1, len(indices) - 1)
            )

    return vertices, triangles


def _parse_binary_stl(data: bytes) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]] | None:
    if len(data) < 84:
        return None
    triangle_count = struct.unpack_from("<I", data, 80)[0]
    if len(data) != 84 + triangle_count * 50:
        return None
    if triangle_count > MAX_TRIANGLES:
        _fail(f"模型三角面数超过上限（{MAX_TRIANGLES}）。")

    vertices: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    offset = 84
    for _ in range(triangle_count):
        values = struct.unpack_from("<12fH", data, offset)
        offset += 50
        for start in (3, 6, 9):
            point = (values[start], values[start + 1], values[start + 2])
            if not all(math.isfinite(value) for value in point):
                _fail("模型包含非有限坐标。")
            vertices.append(point)
        first = len(vertices) - 3
        triangles.append((first, first + 1, first + 2))
    return vertices, triangles


def _parse_ascii_stl(data: bytes) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        _fail("STL 文件不是有效的 ASCII 或二进制 STL。")

    vertices: list[tuple[float, float, float]] = []
    for line in text.splitlines():
        fields = line.split()
        if not fields or fields[0].lower() != "vertex":
            continue
        if len(fields) != 4:
            _fail("STL 顶点必须包含三个坐标。")
        try:
            point = (float(fields[1]), float(fields[2]), float(fields[3]))
        except ValueError:
            _fail("STL 顶点坐标无效。")
        if not all(math.isfinite(value) for value in point):
            _fail("模型包含非有限坐标。")
        vertices.append(point)
        if len(vertices) > MAX_TRIANGLES * 3:
            _fail(f"模型三角面数超过上限（{MAX_TRIANGLES}）。")

    if not vertices or len(vertices) % 3:
        _fail("ASCII STL 必须包含完整的三角面顶点。")
    triangles = [(index, index + 1, index + 2) for index in range(0, len(vertices), 3)]
    return vertices, triangles


def _parse_model(filename: str, data: bytes) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    suffix = PurePath(filename).suffix.lower()
    if suffix == ".obj":
        return _parse_obj(data)
    if suffix == ".stl":
        parsed = _parse_binary_stl(data)
        return parsed if parsed is not None else _parse_ascii_stl(data)
    _fail("仅支持 glTF、OBJ 和 STL 模型。")


def _cross(
    first: tuple[float, float, float],
    second: tuple[float, float, float],
) -> tuple[float, float, float]:
    return (
        first[1] * second[2] - first[2] * second[1],
        first[2] * second[0] - first[0] * second[2],
        first[0] * second[1] - first[1] * second[0],
    )


def _dot(
    first: tuple[float, float, float],
    second: tuple[float, float, float],
) -> float:
    return first[0] * second[0] + first[1] * second[1] + first[2] * second[2]


def _normalize(vector: tuple[float, float, float]) -> tuple[float, float, float]:
    length = math.sqrt(_dot(vector, vector))
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _render(
    raw_vertices: list[tuple[float, float, float]],
    raw_triangles: list[tuple[int, int, int]],
) -> tuple[bytes, int, tuple[float, float, float], tuple[tuple[float, float], ...]]:
    if not raw_vertices or not raw_triangles:
        _fail("模型不包含可预览的三角面。")

    candidate_references = {index for triangle in raw_triangles for index in triangle}
    source_minimum = tuple(
        min(raw_vertices[index][axis] for index in candidate_references)
        for axis in range(3)
    )
    source_maximum = tuple(
        max(raw_vertices[index][axis] for index in candidate_references)
        for axis in range(3)
    )
    source_spans = tuple(source_maximum[axis] - source_minimum[axis] for axis in range(3))
    if not all(math.isfinite(span) for span in source_spans):
        _fail("模型坐标范围过大，无法生成预览。")
    source_extent = max(source_spans)
    if source_extent <= 0.0:
        _fail("模型没有有效的立体几何。")
    source_center = tuple(
        source_minimum[axis] + source_spans[axis] * 0.5 for axis in range(3)
    )
    filter_vertices = [
        tuple((point[axis] - source_center[axis]) / source_extent for axis in range(3))
        if index in candidate_references
        else (0.0, 0.0, 0.0)
        for index, point in enumerate(raw_vertices)
    ]
    valid_triangles: list[tuple[int, int, int]] = []
    referenced: set[int] = set()
    for indices in raw_triangles:
        first, second, third = (filter_vertices[index] for index in indices)
        edge_a = tuple(second[axis] - first[axis] for axis in range(3))
        edge_b = tuple(third[axis] - first[axis] for axis in range(3))
        normal = _cross(edge_a, edge_b)
        if _dot(normal, normal) <= 1e-24:
            continue
        valid_triangles.append(indices)
        referenced.update(indices)
    if not valid_triangles:
        _fail("模型三角面均已退化，无法生成预览。")

    minimum = tuple(min(raw_vertices[index][axis] for index in referenced) for axis in range(3))
    maximum = tuple(max(raw_vertices[index][axis] for index in referenced) for axis in range(3))
    spans = tuple(maximum[axis] - minimum[axis] for axis in range(3))
    if not all(math.isfinite(span) for span in spans):
        _fail("模型坐标范围过大，无法生成预览。")
    dimensions = (spans[0], spans[1], spans[2])
    render_extent = max(spans)
    center = tuple(minimum[axis] + spans[axis] * 0.5 for axis in range(3))
    vertices = [
        tuple((point[axis] - center[axis]) / render_extent for axis in range(3))
        if index in referenced else (0.0, 0.0, 0.0)
        for index, point in enumerate(raw_vertices)
    ]
    normalized_box_corners = [
        tuple(
            ((maximum[axis] if index & (1 << axis) else minimum[axis]) - center[axis])
            / render_extent
            for axis in range(3)
        )
        for index in range(8)
    ]

    azimuth = math.radians(45.0)
    elevation = math.radians(35.264)
    view = (
        math.sin(azimuth) * math.cos(elevation),
        math.sin(elevation),
        math.cos(azimuth) * math.cos(elevation),
    )
    right = (math.cos(azimuth), 0.0, -math.sin(azimuth))
    up = _cross(view, right)
    projected = [
        (_dot(point, right), _dot(point, up), _dot(point, view))
        for point in vertices + normalized_box_corners
    ]
    projected_box = projected[-8:]
    min_x = min(point[0] for point in projected_box)
    max_x = max(point[0] for point in projected_box)
    min_y = min(point[1] for point in projected_box)
    max_y = max(point[1] for point in projected_box)

    width, height = PREVIEW_SIZE
    render_width, render_height = width * _SUPERSAMPLE, height * _SUPERSAMPLE
    margin = 64 * _SUPERSAMPLE
    projected_width = max(max_x - min_x, 1e-9)
    projected_height = max(max_y - min_y, 1e-9)
    scale = min(
        (render_width - 2 * margin) / projected_width,
        (render_height - 2 * margin) / projected_height,
    )
    screen_x = [
        render_width * 0.5 + (point[0] - (min_x + max_x) * 0.5) * scale
        for point in projected
    ]
    screen_y = [
        render_height * 0.5 - (point[1] - (min_y + max_y) * 0.5) * scale
        for point in projected
    ]
    box_corners = tuple(
        (screen_x[index] / _SUPERSAMPLE, screen_y[index] / _SUPERSAMPLE)
        for index in range(len(vertices), len(projected))
    )

    background = Image.new("RGB", (render_width, render_height), (246, 248, 252))
    shadow = Image.new("RGBA", background.size, (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    model_width = max((max_x - min_x) * scale, 32 * _SUPERSAMPLE)
    base_y = render_height * 0.5 - (min_y - (min_y + max_y) * 0.5) * scale
    shadow_bounds = (
        render_width * 0.5 - model_width * 0.29,
        base_y + 5 * _SUPERSAMPLE,
        render_width * 0.5 + model_width * 0.29,
        base_y + 18 * _SUPERSAMPLE,
    )
    shadow_draw.ellipse(shadow_bounds, fill=(46, 61, 84, 80))
    shadow = shadow.filter(ImageFilter.GaussianBlur(10 * _SUPERSAMPLE))
    background = Image.alpha_composite(background.convert("RGBA"), shadow).convert("RGB")
    draw = ImageDraw.Draw(background)

    light = _normalize((-0.35, 0.85, 0.42))
    base_color = (83, 119, 174)
    render_triangles: list[tuple[float, tuple[int, int, int], tuple[int, int, int]]] = []
    for indices in valid_triangles:
        first, second, third = (vertices[index] for index in indices)
        edge_a = tuple(second[axis] - first[axis] for axis in range(3))
        edge_b = tuple(third[axis] - first[axis] for axis in range(3))
        normal = _normalize(_cross(edge_a, edge_b))
        if _dot(normal, view) < 0.0:
            normal = tuple(-value for value in normal)
        diffuse = max(0.0, _dot(normal, light))
        intensity = min(1.0, 0.37 + 0.62 * diffuse)
        color = tuple(round(channel * intensity) for channel in base_color)
        average_depth = sum(projected[index][2] for index in indices) / 3.0
        render_triangles.append((average_depth, indices, color))

    render_triangles.sort(key=lambda triangle: triangle[0])
    for _, indices, color in render_triangles:
        draw.polygon(
            [(screen_x[index], screen_y[index]) for index in indices],
            fill=color,
        )

    resampling = getattr(Image, "Resampling", Image).LANCZOS
    preview = background.resize(PREVIEW_SIZE, resampling)
    output = BytesIO()
    preview.save(output, format="PNG", optimize=True)
    return output.getvalue(), len(valid_triangles), dimensions, box_corners


def build_preview(filename: str, data: bytes) -> ModelPreview:
    """Build a shaded isometric preview; malformed models raise a Chinese ValueError."""
    try:
        if not isinstance(filename, str) or not isinstance(data, bytes):
            _fail("模型文件名或内容无效。")
        vertices, triangles = _parse_model(filename, data)
        preview_png, triangle_count, dimensions, box_corners = _render(vertices, triangles)
        preview = Image.open(BytesIO(preview_png)).convert("RGB")
        resampling = getattr(Image, "Resampling", Image).LANCZOS
        thumbnail = preview.resize(THUMBNAIL_SIZE, resampling)
        output = BytesIO()
        thumbnail.save(output, format="PNG", optimize=True)
        return ModelPreview(
            triangle_count=triangle_count,
            thumbnail_png=output.getvalue(),
            preview_png=preview_png,
            dimensions=dimensions,
            box_corners=box_corners,
        )
    except _PreviewError:
        raise
    except (ArithmeticError, IndexError, OSError, OverflowError, TypeError, ValueError, struct.error):
        raise _PreviewError("模型解析或预览生成失败，请检查文件格式和几何数据。") from None
