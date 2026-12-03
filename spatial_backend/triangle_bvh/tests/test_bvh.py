import math
import struct
import unittest

from bvh_core import TriangleBVH


class TriangleBVHTests(unittest.TestCase):
    def test_nearest_and_ray_queries_preserve_source_ids_and_intervals(self):
        triangles = [
            ((0, 0, 0), (2, 0, 0), (0, 2, 0)),
            ((0, 0, 2), (2, 0, 2), (0, 2, 2)),
        ]
        tree = TriangleBVH(triangles, triangle_ids=(91, 7), leaf_size=1)

        nearest = tree.nearest_point((0.5, 0.5, 0.25))
        self.assertIsNotNone(nearest)
        self.assertEqual(nearest.triangle_id, 91)
        self.assertEqual(nearest.point, (0.5, 0.5, 0.0))
        self.assertAlmostEqual(nearest.distance, 0.25)
        self.assertIsNone(nearest.t)

        first_hit = tree.ray_hit((0.5, 0.5, 3), (0, 0, -1))
        self.assertIsNotNone(first_hit)
        self.assertEqual(first_hit.triangle_id, 7)
        self.assertAlmostEqual(first_hit.t, 1.0)
        interval_hit = tree.ray_hit((0.5, 0.5, 3), (0, 0, -1), 2.5, 3.5)
        self.assertIsNotNone(interval_hit)
        self.assertEqual(interval_hit.triangle_id, 91)
        self.assertAlmostEqual(interval_hit.t, 3.0)
        self.assertIsNone(tree.ray_hit((0.5, 0.5, 3), (0, 0, -1), 1.5, 2.5))

    def test_degenerate_triangles_have_finite_nearest_results(self):
        line = ((0, 0, 0), (2, 0, 0), (1, 0, 0))
        point = ((4, 2, 1), (4, 2, 1), (4, 2, 1))
        tree = TriangleBVH([line, point], triangle_ids=(300, 301))

        nearest_line = tree.nearest_point((1, 1, 0))
        self.assertEqual(nearest_line.triangle_id, 300)
        self.assertEqual(nearest_line.point, (1.0, 0.0, 0.0))
        self.assertAlmostEqual(nearest_line.distance, 1.0)

        nearest_point = tree.nearest_point((5, 2, 1))
        self.assertEqual(nearest_point.triangle_id, 301)
        self.assertEqual(nearest_point.point, (4.0, 2.0, 1.0))
        self.assertAlmostEqual(nearest_point.distance, 1.0)
        self.assertTrue(math.isfinite(nearest_point.distance))

    def test_validation_rejects_invalid_geometry_ids_and_query_values(self):
        with self.assertRaises(ValueError):
            TriangleBVH([((0, 0, 0), (1, 0, 0))])
        with self.assertRaises(ValueError):
            TriangleBVH([((0, 0, 0), (1, 0, 0), (0, float("nan"), 0))])
        with self.assertRaises(ValueError):
            TriangleBVH([((0, 0, 0), (1, 0, 0), (0, 1, 0))], triangle_ids=(1, 2))
        tree = TriangleBVH([])
        with self.assertRaises(ValueError):
            tree.nearest_point((0.0, math.inf, 0.0))

    def test_build_is_deterministic_and_respects_leaf_limit(self):
        triangles = [
            ((float(index), 0, 0), (float(index) + 0.25, 0, 0), (float(index), 0.25, 0))
            for index in range(19)
        ]
        first = TriangleBVH(triangles, leaf_size=2, bins=8)
        second = TriangleBVH(triangles, leaf_size=2, bins=8)
        self.assertEqual(first.to_bytes(), second.to_bytes())
        self.assertTrue(first.nodes)
        self.assertTrue(all(node.count <= 2 for node in first.nodes if node.count > 0))

    def test_serialization_roundtrip_is_read_only_and_rejects_corruption(self):
        tree = TriangleBVH(
            [((0, 0, 0), (1, 0, 0), (0, 1, 0))], triangle_ids=(2**40 + 3,)
        )
        loaded = TriangleBVH.from_bytes(tree.to_bytes())
        self.assertEqual(loaded.triangles, tree.triangles)
        self.assertEqual(loaded.triangle_ids, tree.triangle_ids)
        self.assertEqual(loaded.nodes, tree.nodes)
        self.assertEqual(loaded.nearest_point((0.2, 0.2, 2)), tree.nearest_point((0.2, 0.2, 2)))
        with self.assertRaises((AttributeError, TypeError)):
            loaded.nodes[0].count = 2
        malformed = bytearray(tree.to_bytes())
        malformed[0] ^= 0xFF
        with self.assertRaises((ValueError, TypeError)):
            TriangleBVH.from_bytes(malformed)

    def test_serialization_rejects_out_of_range_node_indices_and_nonfinite_bounds(self):
        triangles = [
            ((0, 0, 0), (1, 0, 0), (0, 1, 0)),
            ((2, 0, 0), (3, 0, 0), (2, 1, 0)),
        ]
        tree = TriangleBVH(triangles, leaf_size=1)
        payload = bytearray(tree.to_bytes())
        header_size = struct.calcsize(">4sHHQQQII")
        triangle_record_size = struct.calcsize(">9dq")
        index_record_size = struct.calcsize(">Q")
        node_record_size = struct.calcsize(">6dqqqq")
        root_offset = header_size + len(triangles) * triangle_record_size
        root_offset += len(triangles) * index_record_size

        bad_child = bytearray(payload)
        struct.pack_into(">q", bad_child, root_offset + 48, len(tree.nodes))
        with self.assertRaises(ValueError):
            TriangleBVH.from_bytes(bad_child)

        bad_bound = bytearray(payload)
        struct.pack_into(">d", bad_bound, root_offset + node_record_size, math.inf)
        with self.assertRaises(ValueError):
            TriangleBVH.from_bytes(bad_bound)


if __name__ == "__main__":
    unittest.main()
