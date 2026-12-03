"""Deterministic triangle BVH construction and geometry queries."""

from __future__ import annotations

from dataclasses import dataclass
import heapq
import math
from numbers import Real
from typing import Iterable, Sequence

Point3 = tuple[float, float, float]
Triangle = tuple[Point3, Point3, Point3]


@dataclass(frozen=True, slots=True)
class BVHNode:
    minimum: Point3
    maximum: Point3
    left: int
    right: int
    start: int
    count: int


@dataclass(frozen=True, slots=True)
class QueryHit:
    triangle_id: int
    point: Point3
    distance: float
    barycentric: tuple[float, float, float]
    t: float | None


@dataclass(slots=True)
class QueryStats:
    node_visits: int = 0
    triangle_evaluations: int = 0


@dataclass(frozen=True, slots=True, init=False)
class TriangleBVH:
    """Immutable flat-node BVH over validated 3D triangles.

    ``triangle_ids`` are caller identifiers and are preserved through query
    results and binary serialization. ``leaf_size`` is a hard upper bound on
    the number of triangles in each leaf.
    """

    triangles: tuple[Triangle, ...]
    triangle_ids: tuple[int, ...]
    ordered_indices: tuple[int, ...]
    nodes: tuple[BVHNode, ...]
    leaf_size: int
    bins: int

    def __init__(
        self,
        triangles: Iterable[Sequence[Sequence[Real]]],
        triangle_ids: Iterable[int] | None = None,
        leaf_size: int = 8,
        bins: int = 16,
    ) -> None:
        _validate_build_options(leaf_size, bins)
        triangle_data = tuple(_coerce_triangle(triangle) for triangle in triangles)
        if triangle_ids is None:
            identifiers = tuple(range(len(triangle_data)))
        else:
            identifiers = tuple(_coerce_identifier(identifier) for identifier in triangle_ids)
            if len(identifiers) != len(triangle_data):
                raise ValueError("triangle_ids must have one identifier per triangle")

        bounds = tuple(_triangle_bounds(triangle) for triangle in triangle_data)
        centroids = tuple(_bounds_center(bound) for bound in bounds)
        ordered, nodes = _build_tree(triangle_data, bounds, centroids, leaf_size, bins)
        object.__setattr__(self, "triangles", triangle_data)
        object.__setattr__(self, "triangle_ids", identifiers)
        object.__setattr__(self, "ordered_indices", ordered)
        object.__setattr__(self, "nodes", nodes)
        object.__setattr__(self, "leaf_size", leaf_size)
        object.__setattr__(self, "bins", bins)

    @classmethod
    def _from_serialized(
        cls,
        triangles: Sequence[Sequence[Sequence[Real]]],
        triangle_ids: Sequence[int],
        ordered_indices: Sequence[int],
        nodes: Sequence[BVHNode],
        leaf_size: int,
        bins: int,
    ) -> TriangleBVH:
        """Construct a read-only instance after validating serialized state."""
        _validate_build_options(leaf_size, bins)
        triangle_data = tuple(_coerce_triangle(triangle) for triangle in triangles)
        identifiers = tuple(_coerce_identifier(identifier) for identifier in triangle_ids)
        order = tuple(_coerce_index(index, "ordered triangle index") for index in ordered_indices)
        node_data = tuple(_coerce_node(node) for node in nodes)

        if len(identifiers) != len(triangle_data):
            raise ValueError("serialized triangle identifier count does not match geometry")
        if len(order) != len(triangle_data) or set(order) != set(range(len(triangle_data))):
            raise ValueError("serialized triangle order must be a complete permutation")
        if bool(triangle_data) != bool(node_data):
            raise ValueError("serialized root node presence does not match triangle count")

        if node_data:
            visited: set[int] = set()
            pending = [(0, None)]
            while pending:
                node_index, parent = pending.pop()
                if node_index < 0 or node_index >= len(node_data):
                    raise ValueError("serialized node child index is out of range")
                if node_index in visited:
                    raise ValueError("serialized nodes contain a cycle or shared child")
                visited.add(node_index)
                node = node_data[node_index]
                _validate_node_bounds(node)
                if parent is not None and not _bounds_enclose(parent, node):
                    raise ValueError("serialized parent bounds do not enclose child bounds")
                if node.count:
                    if node.left != -1 or node.right != -1 or node.start < 0:
                        raise ValueError("serialized leaf has invalid child or range fields")
                    if node.count > leaf_size or node.start + node.count > len(order):
                        raise ValueError("serialized leaf range is invalid")
                    for ordered_position in range(node.start, node.start + node.count):
                        triangle_index = order[ordered_position]
                        tri_min, tri_max = _triangle_bounds(triangle_data[triangle_index])
                        if any(
                            tri_min[axis] < node.minimum[axis]
                            or tri_max[axis] > node.maximum[axis]
                            for axis in range(3)
                        ):
                            raise ValueError("serialized leaf bounds do not enclose triangle")
                else:
                    if node.start != -1 or node.left < 0 or node.right < 0 or node.left == node.right:
                        raise ValueError("serialized internal node has invalid child fields")
                    pending.append((node.right, node))
                    pending.append((node.left, node))
            if len(visited) != len(node_data):
                raise ValueError("serialized nodes contain unreachable entries")

        instance = object.__new__(cls)
        object.__setattr__(instance, "triangles", triangle_data)
        object.__setattr__(instance, "triangle_ids", identifiers)
        object.__setattr__(instance, "ordered_indices", order)
        object.__setattr__(instance, "nodes", node_data)
        object.__setattr__(instance, "leaf_size", leaf_size)
        object.__setattr__(instance, "bins", bins)
        return instance

    def to_bytes(self) -> bytes:
        if __package__:
            from .serialization import serialize_bvh
        else:
            from serialization import serialize_bvh

        return serialize_bvh(self)

    @classmethod
    def from_bytes(cls, data: bytes | bytearray | memoryview) -> TriangleBVH:
        if __package__:
            from .serialization import deserialize_bvh
        else:
            from serialization import deserialize_bvh

        result = deserialize_bvh(data)
        if not isinstance(result, cls):
            raise ValueError("serialized data did not contain a triangle BVH")
        return result

    def nearest_point(
        self,
        point: Sequence[Real],
        max_distance: float = math.inf,
        stats: QueryStats | None = None,
    ) -> QueryHit | None:
        """Return the nearest point on any triangle within ``max_distance``."""
        query_point = _coerce_vec3(point, "query point")
        limit = float(max_distance)
        if math.isnan(limit) or limit < 0.0:
            raise ValueError("max_distance must be non-negative")
        _validate_stats(stats)
        if not self.nodes:
            return None

        best_squared = limit * limit
        best_index: int | None = None
        best_point: Point3 | None = None
        best_barycentric: tuple[float, float, float] | None = None
        queue: list[tuple[float, int]] = [(_point_bounds_distance_squared(query_point, self.nodes[0]), 0)]
        while queue:
            lower_bound, node_index = heapq.heappop(queue)
            if lower_bound > best_squared:
                break
            if stats is not None:
                stats.node_visits += 1
            node = self.nodes[node_index]
            if node.count:
                for position in range(node.start, node.start + node.count):
                    triangle_index = self.ordered_indices[position]
                    if stats is not None:
                        stats.triangle_evaluations += 1
                    closest, barycentric = _closest_point_on_triangle(
                        query_point, self.triangles[triangle_index]
                    )
                    distance_squared = _distance_squared(query_point, closest)
                    if distance_squared < best_squared or (
                        distance_squared == best_squared
                        and (
                            best_index is None
                            or (
                                self.triangle_ids[triangle_index], triangle_index
                            )
                            < (self.triangle_ids[best_index], best_index)
                        )
                    ):
                        best_squared = distance_squared
                        best_index = triangle_index
                        best_point = closest
                        best_barycentric = barycentric
            else:
                for child_index in (node.left, node.right):
                    child_bound = _point_bounds_distance_squared(query_point, self.nodes[child_index])
                    if child_bound <= best_squared:
                        heapq.heappush(queue, (child_bound, child_index))

        if best_index is None or best_point is None or best_barycentric is None:
            return None
        return QueryHit(
            triangle_id=self.triangle_ids[best_index],
            point=best_point,
            distance=math.sqrt(best_squared),
            barycentric=best_barycentric,
            t=None,
        )

    def ray_hit(
        self,
        origin: Sequence[Real],
        direction: Sequence[Real],
        t_min: float = 0.0,
        t_max: float = math.inf,
        stats: QueryStats | None = None,
    ) -> QueryHit | None:
        """Return the nearest ray hit whose parameter lies in ``[t_min,t_max]``."""
        ray_origin = _coerce_vec3(origin, "ray origin")
        ray_direction = _coerce_vec3(direction, "ray direction")
        if not any(ray_direction):
            raise ValueError("ray direction must be non-zero")
        lower = float(t_min)
        upper = float(t_max)
        if math.isnan(lower) or math.isnan(upper) or lower > upper:
            raise ValueError("ray interval must be ordered and cannot contain NaN")
        _validate_stats(stats)
        if not self.nodes:
            return None

        root_interval = _ray_bounds_interval(ray_origin, ray_direction, self.nodes[0], lower, upper)
        if root_interval is None:
            return None
        stack: list[tuple[int, float]] = [(0, root_interval[0])]
        best_t = upper
        best_index: int | None = None
        best_point: Point3 | None = None
        best_barycentric: tuple[float, float, float] | None = None
        direction_length = math.hypot(*ray_direction)

        while stack:
            node_index, entry = stack.pop()
            if entry > best_t:
                continue
            if stats is not None:
                stats.node_visits += 1
            node = self.nodes[node_index]
            if node.count:
                for position in range(node.start, node.start + node.count):
                    triangle_index = self.ordered_indices[position]
                    if stats is not None:
                        stats.triangle_evaluations += 1
                    hit = _ray_triangle(
                        ray_origin,
                        ray_direction,
                        self.triangles[triangle_index],
                        lower,
                        best_t,
                    )
                    if hit is None:
                        continue
                    ray_t, hit_point, barycentric = hit
                    if ray_t < best_t or (
                        ray_t == best_t
                        and (
                            best_index is None
                            or (
                                self.triangle_ids[triangle_index], triangle_index
                            )
                            < (self.triangle_ids[best_index], best_index)
                        )
                    ):
                        best_t = ray_t
                        best_index = triangle_index
                        best_point = hit_point
                        best_barycentric = barycentric
            else:
                child_intervals = []
                for child_index in (node.left, node.right):
                    interval = _ray_bounds_interval(
                        ray_origin,
                        ray_direction,
                        self.nodes[child_index],
                        lower,
                        best_t,
                    )
                    if interval is not None:
                        child_intervals.append((child_index, interval[0]))
                child_intervals.sort(key=lambda item: (item[1], item[0]), reverse=True)
                stack.extend(child_intervals)

        if best_index is None or best_point is None or best_barycentric is None:
            return None
        return QueryHit(
            triangle_id=self.triangle_ids[best_index],
            point=best_point,
            distance=abs(best_t) * direction_length,
            barycentric=best_barycentric,
            t=best_t,
        )


def _validate_build_options(leaf_size: int, bins: int) -> None:
    if (
        isinstance(leaf_size, bool)
        or not isinstance(leaf_size, int)
        or leaf_size < 1
        or leaf_size > 0xFFFFFFFF
    ):
        raise ValueError("leaf_size must be a positive 32-bit integer")
    if (
        isinstance(bins, bool)
        or not isinstance(bins, int)
        or bins < 2
        or bins > 0xFFFFFFFF
    ):
        raise ValueError("bins must be a 32-bit integer of at least two")


def _coerce_identifier(identifier: int) -> int:
    if isinstance(identifier, bool) or not isinstance(identifier, int):
        raise ValueError("triangle identifiers must be integers")
    if identifier < -(1 << 63) or identifier >= (1 << 63):
        raise ValueError("triangle identifiers must fit signed 64-bit storage")
    return identifier


def _coerce_index(index: int, name: str) -> int:
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return index


def _coerce_vec3(values: Sequence[Real], name: str) -> Point3:
    try:
        if len(values) != 3:
            raise ValueError(f"{name} must have exactly three coordinates")
    except TypeError as exc:
        raise ValueError(f"{name} must have exactly three coordinates") from exc
    result: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, Real):
            raise ValueError(f"{name} coordinates must be real numbers")
        coordinate = float(value)
        if not math.isfinite(coordinate):
            raise ValueError(f"{name} coordinates must be finite")
        result.append(coordinate)
    return result[0], result[1], result[2]


def _coerce_triangle(values: Sequence[Sequence[Real]]) -> Triangle:
    try:
        if len(values) != 3:
            raise ValueError("each triangle must contain exactly three vertices")
    except TypeError as exc:
        raise ValueError("each triangle must contain exactly three vertices") from exc
    return (
        _coerce_vec3(values[0], "triangle vertex"),
        _coerce_vec3(values[1], "triangle vertex"),
        _coerce_vec3(values[2], "triangle vertex"),
    )


def _coerce_node(node: BVHNode) -> BVHNode:
    if not isinstance(node, BVHNode):
        raise ValueError("serialized node has an invalid record type")
    integer_fields = (node.left, node.right, node.start, node.count)
    if any(isinstance(value, bool) or not isinstance(value, int) for value in integer_fields):
        raise ValueError("serialized node indices and counts must be integers")
    return BVHNode(
        _coerce_vec3(node.minimum, "node minimum"),
        _coerce_vec3(node.maximum, "node maximum"),
        node.left,
        node.right,
        node.start,
        node.count,
    )


def _validate_node_bounds(node: BVHNode) -> None:
    if node.count < 0 or node.start < -1 or node.left < -1 or node.right < -1:
        raise ValueError("serialized node has negative index or count fields")
    if any(node.minimum[axis] > node.maximum[axis] for axis in range(3)):
        raise ValueError("serialized node has inverted bounds")


def _bounds_enclose(parent: BVHNode, child: BVHNode) -> bool:
    return all(
        parent.minimum[axis] <= child.minimum[axis]
        and parent.maximum[axis] >= child.maximum[axis]
        for axis in range(3)
    )


def _triangle_bounds(triangle: Triangle) -> tuple[Point3, Point3]:
    return (
        tuple(min(vertex[axis] for vertex in triangle) for axis in range(3)),
        tuple(max(vertex[axis] for vertex in triangle) for axis in range(3)),
    )  # type: ignore[return-value]


def _bounds_center(bounds: tuple[Point3, Point3]) -> Point3:
    return tuple(bounds[0][axis] * 0.5 + bounds[1][axis] * 0.5 for axis in range(3))  # type: ignore[return-value]


def _surface_area(minimum: Point3, maximum: Point3) -> float:
    x = maximum[0] - minimum[0]
    y = maximum[1] - minimum[1]
    z = maximum[2] - minimum[2]
    return 2.0 * (x * y + y * z + z * x)


def _bounds_for_indices(
    indices: Sequence[int], triangle_bounds: Sequence[tuple[Point3, Point3]]
) -> tuple[Point3, Point3]:
    minimum = [math.inf, math.inf, math.inf]
    maximum = [-math.inf, -math.inf, -math.inf]
    for index in indices:
        tri_minimum, tri_maximum = triangle_bounds[index]
        for axis in range(3):
            minimum[axis] = min(minimum[axis], tri_minimum[axis])
            maximum[axis] = max(maximum[axis], tri_maximum[axis])
    return tuple(minimum), tuple(maximum)  # type: ignore[return-value]


def _bin_index(centroid: float, minimum: float, extent: float, bins: int) -> int:
    return min(bins - 1, int((centroid - minimum) / extent * bins))


def _find_sah_partition(
    indices: Sequence[int],
    triangle_bounds: Sequence[tuple[Point3, Point3]],
    centroids: Sequence[Point3],
    bins: int,
) -> tuple[list[int], list[int]] | None:
    best_axis = -1
    best_boundary = -1
    best_cost = math.inf
    for axis in range(3):
        centroid_minimum = min(centroids[index][axis] for index in indices)
        centroid_maximum = max(centroids[index][axis] for index in indices)
        extent = centroid_maximum - centroid_minimum
        if extent <= 0.0 or not math.isfinite(extent):
            continue

        bin_counts = [0] * bins
        bin_minimums = [[math.inf, math.inf, math.inf] for _ in range(bins)]
        bin_maximums = [[-math.inf, -math.inf, -math.inf] for _ in range(bins)]
        for index in indices:
            bin_number = _bin_index(centroids[index][axis], centroid_minimum, extent, bins)
            bin_counts[bin_number] += 1
            tri_minimum, tri_maximum = triangle_bounds[index]
            for bound_axis in range(3):
                bin_minimums[bin_number][bound_axis] = min(
                    bin_minimums[bin_number][bound_axis], tri_minimum[bound_axis]
                )
                bin_maximums[bin_number][bound_axis] = max(
                    bin_maximums[bin_number][bound_axis], tri_maximum[bound_axis]
                )

        left_counts = [0] * (bins - 1)
        right_counts = [0] * (bins - 1)
        left_bounds: list[tuple[Point3, Point3] | None] = [None] * (bins - 1)
        right_bounds: list[tuple[Point3, Point3] | None] = [None] * (bins - 1)
        running_count = 0
        running_minimum = [math.inf, math.inf, math.inf]
        running_maximum = [-math.inf, -math.inf, -math.inf]
        for boundary in range(bins - 1):
            current_bin = boundary
            running_count += bin_counts[current_bin]
            if bin_counts[current_bin]:
                for bound_axis in range(3):
                    running_minimum[bound_axis] = min(
                        running_minimum[bound_axis], bin_minimums[current_bin][bound_axis]
                    )
                    running_maximum[bound_axis] = max(
                        running_maximum[bound_axis], bin_maximums[current_bin][bound_axis]
                    )
            left_counts[boundary] = running_count
            if running_count:
                left_bounds[boundary] = (tuple(running_minimum), tuple(running_maximum))  # type: ignore[arg-type]

        running_count = 0
        running_minimum = [math.inf, math.inf, math.inf]
        running_maximum = [-math.inf, -math.inf, -math.inf]
        for boundary in range(bins - 2, -1, -1):
            current_bin = boundary + 1
            running_count += bin_counts[current_bin]
            if bin_counts[current_bin]:
                for bound_axis in range(3):
                    running_minimum[bound_axis] = min(
                        running_minimum[bound_axis], bin_minimums[current_bin][bound_axis]
                    )
                    running_maximum[bound_axis] = max(
                        running_maximum[bound_axis], bin_maximums[current_bin][bound_axis]
                    )
            right_counts[boundary] = running_count
            if running_count:
                right_bounds[boundary] = (tuple(running_minimum), tuple(running_maximum))  # type: ignore[arg-type]

        for boundary in range(bins - 1):
            left_bound = left_bounds[boundary]
            right_bound = right_bounds[boundary]
            if not left_counts[boundary] or not right_counts[boundary] or left_bound is None or right_bound is None:
                continue
            cost = (
                _surface_area(*left_bound) * left_counts[boundary]
                + _surface_area(*right_bound) * right_counts[boundary]
            )
            if best_axis == -1 or cost < best_cost:
                best_axis = axis
                best_boundary = boundary
                best_cost = cost

    if best_axis == -1:
        return None

    centroid_minimum = min(centroids[index][best_axis] for index in indices)
    centroid_maximum = max(centroids[index][best_axis] for index in indices)
    extent = centroid_maximum - centroid_minimum
    left = []
    right = []
    for index in indices:
        bin_number = _bin_index(centroids[index][best_axis], centroid_minimum, extent, bins)
        (left if bin_number <= best_boundary else right).append(index)
    if not left or not right:
        return None
    return left, right


def _median_partition(
    indices: Sequence[int],
    node_bounds: tuple[Point3, Point3],
    centroids: Sequence[Point3],
) -> tuple[list[int], list[int]]:
    ranges = [
        max(centroids[index][axis] for index in indices)
        - min(centroids[index][axis] for index in indices)
        for axis in range(3)
    ]
    axis = max(range(3), key=lambda candidate: (ranges[candidate], -candidate))
    if ranges[axis] <= 0.0:
        extents = [node_bounds[1][candidate] - node_bounds[0][candidate] for candidate in range(3)]
        axis = max(range(3), key=lambda candidate: (extents[candidate], -candidate))
    sorted_indices = sorted(indices, key=lambda index: (centroids[index][axis], index))
    middle = len(sorted_indices) // 2
    return sorted_indices[:middle], sorted_indices[middle:]


def _build_tree(
    triangles: Sequence[Triangle],
    triangle_bounds: Sequence[tuple[Point3, Point3]],
    centroids: Sequence[Point3],
    leaf_size: int,
    bins: int,
) -> tuple[tuple[int, ...], tuple[BVHNode, ...]]:
    if not triangles:
        return (), ()

    mutable_nodes: list[BVHNode | None] = [None]
    ordered_indices: list[int] = []
    pending: list[tuple[int, list[int]]] = [(0, list(range(len(triangles))))]
    while pending:
        node_index, indices = pending.pop()
        minimum, maximum = _bounds_for_indices(indices, triangle_bounds)
        if len(indices) <= leaf_size:
            start = len(ordered_indices)
            ordered_indices.extend(indices)
            mutable_nodes[node_index] = BVHNode(minimum, maximum, -1, -1, start, len(indices))
            continue

        partition = _find_sah_partition(
            indices, triangle_bounds, centroids, bins
        )
        if partition is None:
            partition = _median_partition(indices, (minimum, maximum), centroids)
        left_indices, right_indices = partition
        left_index = len(mutable_nodes)
        right_index = left_index + 1
        mutable_nodes.extend((None, None))
        mutable_nodes[node_index] = BVHNode(minimum, maximum, left_index, right_index, -1, 0)
        pending.append((right_index, right_indices))
        pending.append((left_index, left_indices))

    if any(node is None for node in mutable_nodes):
        raise RuntimeError("BVH construction left an uninitialized node")
    return tuple(ordered_indices), tuple(node for node in mutable_nodes if node is not None)


def _dot(first: Point3, second: Point3) -> float:
    return first[0] * second[0] + first[1] * second[1] + first[2] * second[2]


def _subtract(first: Point3, second: Point3) -> Point3:
    return first[0] - second[0], first[1] - second[1], first[2] - second[2]


def _add_scaled(first: Point3, second: Point3, scale: float) -> Point3:
    return (
        first[0] + second[0] * scale,
        first[1] + second[1] * scale,
        first[2] + second[2] * scale,
    )


def _distance_squared(first: Point3, second: Point3) -> float:
    return _dot(_subtract(first, second), _subtract(first, second))


def _segment_closest_point(
    point: Point3, start: Point3, end: Point3
) -> tuple[Point3, tuple[float, float, float]]:
    edge = _subtract(end, start)
    edge_squared = _dot(edge, edge)
    if edge_squared == 0.0:
        return start, (1.0, 0.0, 0.0)
    parameter = min(1.0, max(0.0, _dot(_subtract(point, start), edge) / edge_squared))
    return _add_scaled(start, edge, parameter), (1.0 - parameter, parameter, 0.0)


def _closest_point_on_triangle(
    point: Point3, triangle: Triangle
) -> tuple[Point3, tuple[float, float, float]]:
    first, second, third = triangle
    ab = _subtract(second, first)
    ac = _subtract(third, first)
    bc = _subtract(third, second)
    ab_squared = _dot(ab, ab)
    ac_squared = _dot(ac, ac)
    bc_squared = _dot(bc, bc)
    cross = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    largest_edge_squared = max(ab_squared, ac_squared, bc_squared)
    if _dot(cross, cross) <= largest_edge_squared * largest_edge_squared * 1e-28:
        candidates = [
            _segment_closest_point(point, first, second),
            (lambda value: (value[0], (0.0, value[1][0], value[1][1])))(
                _segment_closest_point(point, second, third)
            ),
            (lambda value: (value[0], (value[1][1], 0.0, value[1][0])))(
                _segment_closest_point(point, third, first)
            ),
        ]
        return min(candidates, key=lambda item: _distance_squared(point, item[0]))

    ap = _subtract(point, first)
    d1 = _dot(ab, ap)
    d2 = _dot(ac, ap)
    if d1 <= 0.0 and d2 <= 0.0:
        return first, (1.0, 0.0, 0.0)

    bp = _subtract(point, second)
    d3 = _dot(ab, bp)
    d4 = _dot(ac, bp)
    if d3 >= 0.0 and d4 <= d3:
        return second, (0.0, 1.0, 0.0)

    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        parameter = d1 / (d1 - d3)
        return _add_scaled(first, ab, parameter), (1.0 - parameter, parameter, 0.0)

    cp = _subtract(point, third)
    d5 = _dot(ab, cp)
    d6 = _dot(ac, cp)
    if d6 >= 0.0 and d5 <= d6:
        return third, (0.0, 0.0, 1.0)

    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        parameter = d2 / (d2 - d6)
        return _add_scaled(first, ac, parameter), (1.0 - parameter, 0.0, parameter)

    va = d3 * d6 - d5 * d4
    if va <= 0.0 and (d4 - d3) >= 0.0 and (d5 - d6) >= 0.0:
        parameter = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        return _add_scaled(second, bc, parameter), (0.0, 1.0 - parameter, parameter)

    denominator = 1.0 / (va + vb + vc)
    second_weight = vb * denominator
    third_weight = vc * denominator
    first_weight = 1.0 - second_weight - third_weight
    closest = (
        first[0] * first_weight + second[0] * second_weight + third[0] * third_weight,
        first[1] * first_weight + second[1] * second_weight + third[1] * third_weight,
        first[2] * first_weight + second[2] * second_weight + third[2] * third_weight,
    )
    return closest, (first_weight, second_weight, third_weight)


def _point_bounds_distance_squared(point: Point3, node: BVHNode) -> float:
    deltas = tuple(
        node.minimum[axis] - point[axis]
        if point[axis] < node.minimum[axis]
        else point[axis] - node.maximum[axis]
        if point[axis] > node.maximum[axis]
        else 0.0
        for axis in range(3)
    )
    return deltas[0] * deltas[0] + deltas[1] * deltas[1] + deltas[2] * deltas[2]


def _ray_bounds_interval(
    origin: Point3,
    direction: Point3,
    node: BVHNode,
    t_min: float,
    t_max: float,
) -> tuple[float, float] | None:
    entry = t_min
    exit = t_max
    for axis in range(3):
        if direction[axis] == 0.0:
            if origin[axis] < node.minimum[axis] or origin[axis] > node.maximum[axis]:
                return None
            continue
        first = (node.minimum[axis] - origin[axis]) / direction[axis]
        second = (node.maximum[axis] - origin[axis]) / direction[axis]
        if first > second:
            first, second = second, first
        entry = max(entry, first)
        exit = min(exit, second)
        if entry > exit:
            return None
    return entry, exit


def _ray_triangle(
    origin: Point3,
    direction: Point3,
    triangle: Triangle,
    t_min: float,
    t_max: float,
) -> tuple[float, Point3, tuple[float, float, float]] | None:
    first, second, third = triangle
    edge1 = _subtract(second, first)
    edge2 = _subtract(third, first)
    p_vector = (
        direction[1] * edge2[2] - direction[2] * edge2[1],
        direction[2] * edge2[0] - direction[0] * edge2[2],
        direction[0] * edge2[1] - direction[1] * edge2[0],
    )
    determinant = _dot(edge1, p_vector)
    scale = math.sqrt(max(0.0, _dot(edge1, edge1) * _dot(edge2, edge2) * _dot(direction, direction)))
    if scale == 0.0 or abs(determinant) <= scale * 1e-14:
        return None
    inverse_determinant = 1.0 / determinant
    from_first = _subtract(origin, first)
    second_weight = _dot(from_first, p_vector) * inverse_determinant
    epsilon = 1e-12
    if second_weight < -epsilon or second_weight > 1.0 + epsilon:
        return None
    q_vector = (
        from_first[1] * edge1[2] - from_first[2] * edge1[1],
        from_first[2] * edge1[0] - from_first[0] * edge1[2],
        from_first[0] * edge1[1] - from_first[1] * edge1[0],
    )
    third_weight = _dot(direction, q_vector) * inverse_determinant
    if third_weight < -epsilon or second_weight + third_weight > 1.0 + epsilon:
        return None
    ray_t = _dot(edge2, q_vector) * inverse_determinant
    if ray_t < t_min or ray_t > t_max:
        return None
    second_weight = min(1.0, max(0.0, second_weight))
    third_weight = min(1.0, max(0.0, third_weight))
    total = second_weight + third_weight
    if total > 1.0:
        second_weight /= total
        third_weight /= total
    first_weight = 1.0 - second_weight - third_weight
    hit_point = (
        first[0] * first_weight + second[0] * second_weight + third[0] * third_weight,
        first[1] * first_weight + second[1] * second_weight + third[1] * third_weight,
        first[2] * first_weight + second[2] * second_weight + third[2] * third_weight,
    )
    return ray_t, hit_point, (first_weight, second_weight, third_weight)


def _validate_stats(stats: QueryStats | None) -> None:
    if stats is not None and not isinstance(stats, QueryStats):
        raise TypeError("stats must be a QueryStats instance")


if __name__ == "__main__":
    from .cli import main

    raise SystemExit(main())
