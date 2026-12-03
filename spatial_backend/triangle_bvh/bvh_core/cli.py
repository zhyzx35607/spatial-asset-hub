"""Synthetic correctness and performance checks for the triangle BVH."""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from typing import Sequence

if __package__:
    from . import QueryStats, TriangleBVH
else:
    from bvh_core import QueryStats, TriangleBVH


NEAREST_TOLERANCE = 1e-8
RAY_TOLERANCE = 1e-8


def _sub(a: Sequence[float], b: Sequence[float]) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _add_scaled(
    a: Sequence[float], direction: Sequence[float], scale: float
) -> tuple[float, float, float]:
    return (
        a[0] + direction[0] * scale,
        a[1] + direction[1] * scale,
        a[2] + direction[2] * scale,
    )


def _closest_on_segment(
    point: Sequence[float],
    a: Sequence[float],
    b: Sequence[float],
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    edge = _sub(b, a)
    denominator = _dot(edge, edge)
    if denominator == 0.0:
        return (a[0], a[1], a[2]), (1.0, 0.0, 0.0)
    fraction = min(1.0, max(0.0, _dot(_sub(point, a), edge) / denominator))
    closest = _add_scaled(a, edge, fraction)
    return closest, (1.0 - fraction, fraction, 0.0)


def _closest_point_on_triangle(
    point: Sequence[float], triangle: Sequence[Sequence[float]]
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Independent reference implementation of the point/triangle regions."""
    a, b, c = triangle
    ab = _sub(b, a)
    ac = _sub(c, a)
    bc = _sub(c, b)
    cross = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    area_squared = _dot(cross, cross)
    edge_scale = max(_dot(ab, ab), _dot(ac, ac), _dot(bc, bc))
    if area_squared <= 1e-30 * edge_scale * edge_scale:
        candidates = []
        for start, end, start_weights, end_weights in (
            (a, b, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
            (b, c, (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
            (c, a, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        ):
            closest, segment_weights = _closest_on_segment(point, start, end)
            fraction = segment_weights[1]
            weights = tuple(
                start_weights[index] * (1.0 - fraction)
                + end_weights[index] * fraction
                for index in range(3)
            )
            distance_squared = _dot(_sub(point, closest), _sub(point, closest))
            candidates.append((distance_squared, closest, weights))
        _, closest, weights = min(candidates, key=lambda item: item[0])
        return closest, weights

    ap = _sub(point, a)
    d1 = _dot(ab, ap)
    d2 = _dot(ac, ap)
    if d1 <= 0.0 and d2 <= 0.0:
        return (a[0], a[1], a[2]), (1.0, 0.0, 0.0)

    bp = _sub(point, b)
    d3 = _dot(ab, bp)
    d4 = _dot(ac, bp)
    if d3 >= 0.0 and d4 <= d3:
        return (b[0], b[1], b[2]), (0.0, 1.0, 0.0)

    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        fraction = d1 / (d1 - d3)
        return _add_scaled(a, ab, fraction), (1.0 - fraction, fraction, 0.0)

    cp = _sub(point, c)
    d5 = _dot(ab, cp)
    d6 = _dot(ac, cp)
    if d6 >= 0.0 and d5 <= d6:
        return (c[0], c[1], c[2]), (0.0, 0.0, 1.0)

    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        fraction = d2 / (d2 - d6)
        return _add_scaled(a, ac, fraction), (1.0 - fraction, 0.0, fraction)

    va = d3 * d6 - d5 * d4
    if va <= 0.0 and d4 - d3 >= 0.0 and d5 - d6 >= 0.0:
        fraction = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        return _add_scaled(b, bc, fraction), (0.0, 1.0 - fraction, fraction)

    denominator = 1.0 / (va + vb + vc)
    v = vb * denominator
    w = vc * denominator
    return (
        a[0] + ab[0] * v + ac[0] * w,
        a[1] + ab[1] * v + ac[1] * w,
        a[2] + ab[2] * v + ac[2] * w,
    ), (1.0 - v - w, v, w)


def _brute_force_nearest(
    point: Sequence[float], triangles: Sequence[Sequence[Sequence[float]]], ids: Sequence[int]
) -> tuple[int, tuple[float, float, float], float]:
    best_id = -1
    best_point = (0.0, 0.0, 0.0)
    best_squared = math.inf
    for triangle, triangle_id in zip(triangles, ids):
        closest, _ = _closest_point_on_triangle(point, triangle)
        delta = _sub(point, closest)
        squared = _dot(delta, delta)
        if squared < best_squared or (squared == best_squared and triangle_id < best_id):
            best_id = triangle_id
            best_point = closest
            best_squared = squared
    return best_id, best_point, math.sqrt(best_squared)


def _ray_triangle(
    origin: Sequence[float], direction: Sequence[float], triangle: Sequence[Sequence[float]]
) -> float | None:
    a, b, c = triangle
    edge1 = _sub(b, a)
    edge2 = _sub(c, a)
    pvec = (
        direction[1] * edge2[2] - direction[2] * edge2[1],
        direction[2] * edge2[0] - direction[0] * edge2[2],
        direction[0] * edge2[1] - direction[1] * edge2[0],
    )
    determinant = _dot(edge1, pvec)
    if abs(determinant) <= 1e-14:
        return None
    inverse = 1.0 / determinant
    tvec = _sub(origin, a)
    u = _dot(tvec, pvec) * inverse
    if u < 0.0 or u > 1.0:
        return None
    qvec = (
        tvec[1] * edge1[2] - tvec[2] * edge1[1],
        tvec[2] * edge1[0] - tvec[0] * edge1[2],
        tvec[0] * edge1[1] - tvec[1] * edge1[0],
    )
    v = _dot(direction, qvec) * inverse
    if v < 0.0 or u + v > 1.0:
        return None
    parameter = _dot(edge2, qvec) * inverse
    return parameter if parameter >= 0.0 else None


def _brute_force_ray(
    origin: Sequence[float], direction: Sequence[float], triangles: Sequence[Sequence[Sequence[float]]], ids: Sequence[int]
) -> tuple[int, float] | None:
    best: tuple[int, float] | None = None
    for triangle, triangle_id in zip(triangles, ids):
        parameter = _ray_triangle(origin, direction, triangle)
        if parameter is not None and (
            best is None or parameter < best[1] or (parameter == best[1] and triangle_id < best[0])
        ):
            best = triangle_id, parameter
    return best


def _make_mesh(seed: int, triangle_count: int):
    generator = random.Random(seed)
    triangles = []
    for index in range(triangle_count):
        x = generator.uniform(-1000.0, 1000.0)
        y = generator.uniform(-1000.0, 1000.0)
        z = generator.uniform(-1000.0, 1000.0)
        size = generator.uniform(0.2, 1.2)
        skew = generator.uniform(-0.25, 0.25)
        triangles.append(
            (
                (x, y, z),
                (x + size, y + skew * size, z + generator.uniform(-0.08, 0.08)),
                (x + skew * size, y + size, z + generator.uniform(-0.08, 0.08)),
            )
        )
    return triangles


def _make_queries(seed: int, triangles):
    generator = random.Random(seed ^ 0x5EED5EED)
    points = []
    rays = []
    for triangle in triangles:
        if not triangle:
            break
        sample = generator.randrange(len(triangle))
        vertex = triangle[sample]
        points.append(
            (vertex[0] + 0.03, vertex[1] - 0.02, vertex[2] + 0.05)
        )
        rays.append(((vertex[0], vertex[1], vertex[2] + 4.0), (0.0, 0.0, -1.0)))
    return points, rays


def _separated_fixture(seed: int):
    del seed
    triangles = []
    for row in range(16):
        for column in range(16):
            x = column * 4.0
            y = row * 4.0
            triangles.append(((x, y, 0.0), (x + 0.8, y, 0.0), (x, y + 0.8, 0.0)))
    return triangles


def verify(seed: int, triangle_count: int, query_count: int) -> dict:
    if triangle_count < 0:
        raise ValueError("--triangles must be non-negative")
    if query_count < 0:
        raise ValueError("--queries must be non-negative")

    triangles = _make_mesh(seed, triangle_count)
    triangle_ids = [100_003 + 17 * index for index in range(triangle_count)]
    build_started = time.perf_counter()
    tree = TriangleBVH(triangles, triangle_ids=triangle_ids)
    build_seconds = time.perf_counter() - build_started

    points, rays = _make_queries(seed, triangles)
    if query_count and points:
        query_rng = random.Random(seed ^ 0xA11CE)
        selected = [query_rng.randrange(len(points)) for _ in range(query_count)]
        nearest_queries = [points[index] for index in selected]
        ray_queries = [rays[index] for index in selected]
    elif query_count:
        nearest_queries = [(float(index), 0.0, 0.0) for index in range(query_count)]
        ray_queries = [((float(index), 0.0, 1.0), (0.0, 0.0, -1.0)) for index in range(query_count)]
    else:
        nearest_queries = []
        ray_queries = []

    nearest_stats = QueryStats()
    nearest_started = time.perf_counter()
    nearest_results = [tree.nearest_point(point, stats=nearest_stats) for point in nearest_queries]
    nearest_query_seconds = time.perf_counter() - nearest_started

    ray_stats = QueryStats()
    ray_started = time.perf_counter()
    ray_results = [
        tree.ray_hit(origin, direction, stats=ray_stats) for origin, direction in ray_queries
    ]
    ray_query_seconds = time.perf_counter() - ray_started

    verify_indexes = range(min(query_count, 64))
    brute_nearest_started = time.perf_counter()
    for index in verify_indexes:
        point = nearest_queries[index]
        expected_id, expected_point, expected_distance = _brute_force_nearest(
            point, triangles, triangle_ids
        )
        actual = nearest_results[index]
        if expected_id < 0:
            if actual is not None:
                raise AssertionError("empty mesh nearest query returned a hit")
            continue
        if actual is None or actual.triangle_id != expected_id:
            raise AssertionError(
                f"nearest triangle mismatch at query {index}: expected {expected_id}, "
                f"got {None if actual is None else actual.triangle_id}"
            )
        if abs(actual.distance - expected_distance) > NEAREST_TOLERANCE:
            raise AssertionError(f"nearest distance mismatch at query {index}")
        if math.dist(actual.point, expected_point) > NEAREST_TOLERANCE:
            raise AssertionError(f"nearest point mismatch at query {index}")
    brute_nearest_seconds = time.perf_counter() - brute_nearest_started

    brute_ray_started = time.perf_counter()
    for index in verify_indexes:
        origin, direction = ray_queries[index]
        expected = _brute_force_ray(origin, direction, triangles, triangle_ids)
        actual = ray_results[index]
        if expected is None:
            if actual is not None:
                raise AssertionError(f"ray query {index} produced an unexpected hit")
        elif actual is None or actual.triangle_id != expected[0] or actual.t is None:
            raise AssertionError(f"ray hit mismatch at query {index}")
        elif abs(actual.t - expected[1]) > RAY_TOLERANCE:
            raise AssertionError(f"ray parameter mismatch at query {index}")
    brute_ray_seconds = time.perf_counter() - brute_ray_started

    roundtrip_started = time.perf_counter()
    restored = TriangleBVH.from_bytes(tree.to_bytes())
    if restored.to_bytes() != tree.to_bytes():
        raise AssertionError("serialization round-trip changed the flat BVH representation")
    roundtrip_seconds = time.perf_counter() - roundtrip_started
    for index in verify_indexes:
        original = nearest_results[index]
        loaded = restored.nearest_point(nearest_queries[index])
        if original != loaded:
            raise AssertionError(f"serialization round-trip changed nearest result {index}")
        original_ray = ray_results[index]
        loaded_ray = restored.ray_hit(*ray_queries[index])
        if original_ray != loaded_ray:
            raise AssertionError(f"serialization round-trip changed ray result {index}")

    fixture_triangles = _separated_fixture(seed)
    fixture_ids = [50_000 + index for index in range(len(fixture_triangles))]
    fixture_tree = TriangleBVH(fixture_triangles, triangle_ids=fixture_ids, leaf_size=2)
    fixture_queries = []
    for index in range(len(fixture_triangles)):
        x = (index % 16) * 4.0
        y = (index // 16) * 4.0
        fixture_queries.append((x + 0.2, y + 0.2, 0.3))
    fixture_stats = QueryStats()
    for point in fixture_queries:
        result = fixture_tree.nearest_point(point, stats=fixture_stats)
        if result is None:
            raise AssertionError("separated fixture query returned no result")
    fixture_brute_evaluations = len(fixture_triangles) * len(fixture_queries)
    if fixture_stats.triangle_evaluations >= fixture_brute_evaluations:
        raise AssertionError("separated fixture did not reduce triangle evaluations")

    return {
        "status": "ok",
        "seed": seed,
        "triangles": triangle_count,
        "queries": query_count,
        "tolerances": {"nearest_distance": NEAREST_TOLERANCE, "ray_parameter": RAY_TOLERANCE},
        "build_seconds": build_seconds,
        "nearest": {
            "query_seconds": nearest_query_seconds,
            "node_visits": nearest_stats.node_visits,
            "triangle_evaluations": nearest_stats.triangle_evaluations,
            "brute_force_validation_queries": len(verify_indexes),
            "brute_force_triangle_evaluations": len(verify_indexes) * triangle_count,
            "brute_force_seconds": brute_nearest_seconds,
        },
        "ray": {
            "query_seconds": ray_query_seconds,
            "node_visits": ray_stats.node_visits,
            "triangle_evaluations": ray_stats.triangle_evaluations,
            "brute_force_validation_queries": len(verify_indexes),
            "brute_force_triangle_evaluations": len(verify_indexes) * triangle_count,
            "brute_force_seconds": brute_ray_seconds,
        },
        "serialization": {"roundtrip_seconds": roundtrip_seconds, "equivalent": True},
        "separated_fixture": {
            "triangles": len(fixture_triangles),
            "queries": len(fixture_queries),
            "accelerated_triangle_evaluations": fixture_stats.triangle_evaluations,
            "brute_force_triangle_evaluations": fixture_brute_evaluations,
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="bvh_core")
    subparsers = parser.add_subparsers(dest="command", required=True)
    verify_parser = subparsers.add_parser("verify", help="run synthetic query verification")
    verify_parser.add_argument("--seed", type=int, default=55)
    verify_parser.add_argument("--triangles", type=int, default=20_000)
    verify_parser.add_argument("--queries", type=int, default=2_000)
    args = parser.parse_args(argv)
    if args.command == "verify":
        result = verify(args.seed, args.triangles, args.queries)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    parser.error("unsupported command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
