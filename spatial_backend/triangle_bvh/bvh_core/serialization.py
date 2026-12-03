"""Versioned binary serialization for triangle BVHs.

The format uses fixed-width, big-endian records so serialized trees are
portable across Python versions and machine architectures. Version 1 contains
the source triangles and identifiers, the primitive permutation, and a flat
array of nodes.
"""

from __future__ import annotations

import math
import struct
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import TriangleBVH


_MAGIC = b"TBVH"
_VERSION = 1
_HEADER = struct.Struct(">4sHHQQQII")
_TRIANGLE = struct.Struct(">9dq")
_INDEX = struct.Struct(">Q")
_NODE = struct.Struct(">6dqqqq")
_INT64_MIN = -(1 << 63)
_INT64_MAX = (1 << 63) - 1


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_float(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be a finite number")
    return result


def _check_int64(value: object, label: str) -> int:
    if not _is_integer(value) or value < _INT64_MIN or value > _INT64_MAX:
        raise ValueError(f"{label} must be a signed 64-bit integer")
    return value


def _validate_records(
    triangles: tuple,
    triangle_ids: tuple,
    ordered_indices: tuple,
    nodes: tuple,
    leaf_size: object,
    bins: object,
) -> None:
    triangle_count = len(triangles)
    if len(triangle_ids) != triangle_count or len(ordered_indices) != triangle_count:
        raise ValueError("triangle, identifier, and permutation counts must match")
    if not _is_integer(leaf_size) or leaf_size < 1 or leaf_size > 0xFFFFFFFF:
        raise ValueError("leaf_size must be a positive 32-bit integer")
    if not _is_integer(bins) or bins < 2 or bins > 0xFFFFFFFF:
        raise ValueError("bins must be a 32-bit integer of at least two")

    for triangle_index, triangle in enumerate(triangles):
        if len(triangle) != 3:
            raise ValueError(f"triangle {triangle_index} must have three vertices")
        for vertex_index, vertex in enumerate(triangle):
            if len(vertex) != 3:
                raise ValueError(
                    f"triangle {triangle_index} vertex {vertex_index} must have three coordinates"
                )
            for axis, coordinate in enumerate(vertex):
                _check_float(
                    coordinate,
                    f"triangle {triangle_index} vertex {vertex_index} coordinate {axis}",
                )

    for triangle_id in triangle_ids:
        _check_int64(triangle_id, "triangle identifier")

    for source_index in ordered_indices:
        if not _is_integer(source_index) or source_index < 0 or source_index >= triangle_count:
            raise ValueError("ordered_indices contains an out-of-range triangle index")
    if len(set(ordered_indices)) != triangle_count:
        raise ValueError("ordered_indices must be a permutation of all source triangles")

    if triangle_count == 0:
        if nodes:
            raise ValueError("an empty BVH cannot contain nodes")
        return
    if not nodes:
        raise ValueError("a non-empty BVH must contain a root node")
    if len(nodes) > 2 * triangle_count - 1:
        raise ValueError("node count exceeds the maximum for a binary tree")

    for node_index, node in enumerate(nodes):
        if len(node.minimum) != 3 or len(node.maximum) != 3:
            raise ValueError(f"node {node_index} bounds must have three coordinates")
        for axis, (minimum, maximum) in enumerate(zip(node.minimum, node.maximum)):
            lower = _check_float(minimum, f"node {node_index} minimum {axis}")
            upper = _check_float(maximum, f"node {node_index} maximum {axis}")
            if lower > upper:
                raise ValueError(f"node {node_index} has inverted bounds")
        for field in ("left", "right", "start", "count"):
            _check_int64(getattr(node, field), f"node {node_index} {field}")

    seen_nodes: set[int] = set()
    seen_triangles: set[int] = set()
    stack = [0]
    while stack:
        node_index = stack.pop()
        if node_index < 0 or node_index >= len(nodes):
            raise ValueError("node child index is out of range")
        if node_index in seen_nodes:
            raise ValueError("node graph contains a cycle or shared child")
        seen_nodes.add(node_index)
        node = nodes[node_index]

        if node.count > 0:
            if node.left != -1 or node.right != -1 or node.start < 0:
                raise ValueError(f"leaf node {node_index} has invalid child or range fields")
            end = node.start + node.count
            if node.count > leaf_size or end > triangle_count:
                raise ValueError(f"leaf node {node_index} has an invalid primitive range")
            for position in range(node.start, end):
                source_index = ordered_indices[position]
                if source_index in seen_triangles:
                    raise ValueError("leaf ranges contain a duplicate triangle")
                seen_triangles.add(source_index)
                triangle = triangles[source_index]
                for vertex in triangle:
                    for axis, coordinate in enumerate(vertex):
                        if coordinate < node.minimum[axis] or coordinate > node.maximum[axis]:
                            raise ValueError(
                                f"leaf node {node_index} bounds do not enclose its triangles"
                            )
        elif node.count == 0:
            if node.start != -1 or node.left < 0 or node.right < 0:
                raise ValueError(f"internal node {node_index} has invalid child or range fields")
            if node.left == node.right:
                raise ValueError(f"internal node {node_index} repeats a child")
            for child_index in (node.left, node.right):
                if child_index >= len(nodes):
                    raise ValueError("node child index is out of range")
                child = nodes[child_index]
                for axis in range(3):
                    if (
                        child.minimum[axis] < node.minimum[axis]
                        or child.maximum[axis] > node.maximum[axis]
                    ):
                        raise ValueError(
                            f"internal node {node_index} bounds do not enclose child {child_index}"
                        )
            stack.append(node.right)
            stack.append(node.left)
        else:
            raise ValueError(f"node {node_index} has a negative primitive count")

    if len(seen_nodes) != len(nodes):
        raise ValueError("node array contains unreachable nodes")
    if len(seen_triangles) != triangle_count:
        raise ValueError("leaf ranges must cover every source triangle exactly once")


def serialize_bvh(tree: TriangleBVH) -> bytes:
    """Return a validated version-1 binary representation of ``tree``."""
    triangles = tuple(tree.triangles)
    triangle_ids = tuple(tree.triangle_ids)
    ordered_indices = tuple(tree.ordered_indices)
    nodes = tuple(tree.nodes)
    leaf_size = tree.leaf_size
    bins = tree.bins
    _validate_records(triangles, triangle_ids, ordered_indices, nodes, leaf_size, bins)

    triangle_count = len(triangles)
    output = bytearray(
        _HEADER.pack(
            _MAGIC,
            _VERSION,
            0,
            triangle_count,
            len(nodes),
            len(ordered_indices),
            leaf_size,
            bins,
        )
    )
    for triangle, triangle_id in zip(triangles, triangle_ids):
        coordinates = tuple(float(value) for vertex in triangle for value in vertex)
        output.extend(_TRIANGLE.pack(*coordinates, triangle_id))
    for source_index in ordered_indices:
        output.extend(_INDEX.pack(source_index))
    for node in nodes:
        bounds = tuple(float(value) for value in (*node.minimum, *node.maximum))
        output.extend(
            _NODE.pack(
                *bounds,
                node.left,
                node.right,
                node.start,
                node.count,
            )
        )
    return bytes(output)


def deserialize_bvh(data: bytes | bytearray | memoryview) -> TriangleBVH:
    """Load a checked, immutable BVH from a versioned binary record."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("serialized BVH data must be bytes-like")
    payload = bytes(data)
    if len(payload) < _HEADER.size:
        raise ValueError("serialized BVH is shorter than its header")

    magic, version, flags, triangle_count, node_count, ordered_count, leaf_size, bins = (
        _HEADER.unpack_from(payload)
    )
    if magic != _MAGIC:
        raise ValueError("serialized BVH has an invalid magic value")
    if version != _VERSION:
        raise ValueError(f"unsupported serialized BVH version {version}")
    if flags != 0:
        raise ValueError("serialized BVH contains unsupported flags")
    if ordered_count != triangle_count:
        raise ValueError("serialized BVH permutation count does not match triangle count")
    if triangle_count == 0 and node_count != 0:
        raise ValueError("an empty BVH cannot contain nodes")
    if triangle_count > 0 and (node_count == 0 or node_count > 2 * triangle_count - 1):
        raise ValueError("serialized BVH has an invalid node count")

    expected_size = (
        _HEADER.size
        + triangle_count * _TRIANGLE.size
        + ordered_count * _INDEX.size
        + node_count * _NODE.size
    )
    if expected_size != len(payload):
        raise ValueError("serialized BVH has a truncated payload or trailing data")

    if __package__:
        from . import BVHNode, TriangleBVH
    else:
        from bvh_core import BVHNode, TriangleBVH

    offset = _HEADER.size
    triangles = []
    triangle_ids = []
    for _ in range(triangle_count):
        values = _TRIANGLE.unpack_from(payload, offset)
        offset += _TRIANGLE.size
        coordinates = values[:9]
        if any(not math.isfinite(value) for value in coordinates):
            raise ValueError("serialized triangle contains a non-finite coordinate")
        triangles.append(
            (
                tuple(coordinates[0:3]),
                tuple(coordinates[3:6]),
                tuple(coordinates[6:9]),
            )
        )
        triangle_ids.append(values[9])

    ordered_indices = []
    for _ in range(ordered_count):
        (source_index,) = _INDEX.unpack_from(payload, offset)
        offset += _INDEX.size
        ordered_indices.append(source_index)

    nodes = []
    for _ in range(node_count):
        values = _NODE.unpack_from(payload, offset)
        offset += _NODE.size
        bounds = values[:6]
        if any(not math.isfinite(value) for value in bounds):
            raise ValueError("serialized node contains a non-finite bound")
        nodes.append(
            BVHNode(
                tuple(bounds[:3]),
                tuple(bounds[3:]),
                values[6],
                values[7],
                values[8],
                values[9],
            )
        )

    triangles_tuple = tuple(triangles)
    triangle_ids_tuple = tuple(triangle_ids)
    ordered_indices_tuple = tuple(ordered_indices)
    nodes_tuple = tuple(nodes)
    _validate_records(
        triangles_tuple,
        triangle_ids_tuple,
        ordered_indices_tuple,
        nodes_tuple,
        leaf_size,
        bins,
    )
    return TriangleBVH._from_serialized(
        triangles_tuple,
        triangle_ids_tuple,
        ordered_indices_tuple,
        nodes_tuple,
        leaf_size,
        bins,
    )
