"""RETIRED 2026-12-22: tests the grid planner that cell fitting replaced (test_fondant_cellfit_1222.py).
Kept for reference; not collected (the name does not start with test_).

Fondant phase C (2026-12-22): Auto Turn, Mixed Sizes (100 / 75 / 50%, quarter turns, coverage
judged in 3D) and height steps between overlapping parts (fondant_mix.py).

Needs bpy. Run in the container with ZK_ADDON pointing at a copy in a folder named ziggys_kitchen."""
import os
import sys
import unittest
from math import cos, pi, sin
from pathlib import Path

ADDON = os.environ.get("ZK_ADDON") or str(Path(__file__).absolute().parents[1] / "ziggys_kitchen")

try:
    import bpy
    import numpy as np
except ImportError:
    bpy = None


def surface(point, nu, nv, size_u, size_v):
    """Grid mesh of point(u, v) with UVs in meters."""
    V = np.array([point(size_u * i / nu, size_v * j / nv) for i in range(nu + 1) for j in range(nv + 1)])
    uv = np.array([(size_u * i / nu, size_v * j / nv) for i in range(nu + 1) for j in range(nv + 1)])
    quads = [(i * (nv + 1) + j, (i + 1) * (nv + 1) + j, (i + 1) * (nv + 1) + j + 1, i * (nv + 1) + j + 1)
             for i in range(nu) for j in range(nv)]
    T = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))])
    return V, T, uv[T]


def bend(radius):
    return lambda u, v: (radius * sin(u / radius), v, radius * cos(u / radius))


FLAT = (lambda u, v: (u, v, 0.0), 24, 16, 6.0, 4.0)


@unittest.skipIf(bpy is None, "needs bpy")
class Base(unittest.TestCase):
    def setUp(self):
        global zk, tool, M, U
        sys.path.insert(0, os.path.dirname(ADDON))
        import ziggys_kitchen as zk
        from ziggys_kitchen import fondant_mix as M
        from ziggys_kitchen import fondant_preview as tool
        from ziggys_kitchen import fondant_uv as U
        bpy.ops.wm.read_factory_settings(use_empty=False)
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj)
        zk.register()
        U.clear_cache()
        self.area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
        self.settings = bpy.context.scene.ziggys_kitchen.fondant

    def tearDown(self):
        tool.clear_report()
        zk.unregister()


class Planner(Base):
    def test_auto_turn_lays_long_parts_along_the_flat_direction(self):
        mesh = surface(bend(1.5), 48, 16, 3.0, 4.0)
        plain = M.plan(*mesh, 1.2, 0.5, arrangement="GRID")
        turned = M.plan(*mesh, 1.2, 0.5, arrangement="GRID", auto_turn=True)
        self.assertGreater(plain.info["float_count"], 0)
        self.assertEqual(turned.info["float_count"], 0)
        self.assertTrue(turned.info["turned"])
        self.assertAlmostEqual(turned.info["rotation"], pi / 2)

    def test_a_layout_that_fits_is_planned_once(self):
        plans = U._stats["plans"]
        result = M.plan(*surface(*FLAT), 1.2, 0.5, auto_turn=True)
        self.assertEqual(U._stats["plans"] - plans, 1)
        self.assertFalse(result.info["turned"])

    def test_options_off_is_the_released_planner(self):
        mesh = surface(bend(1.5), 48, 16, 3.0, 4.0)
        a, b = U.plan_uv(*mesh, 1.2, 0.5), M.plan(*mesh, 1.2, 0.5)
        self.assertEqual(a.anchors, b.anchors)
        self.assertEqual(len(a.uncovered), len(b.uncovered))

    def test_mixed_sizes_fit_a_curve_that_tightens(self):
        # radius falls from 6 m to 1 m along the panel
        turn, x, z, path = 0.0, 0.0, 0.0, [(0.0, 0.0)]
        for i in range(96):
            step = 6.0 / 96
            turn += step / (6.0 - 5.0 * i / 95)
            x, z = x + step * cos(turn), z - step * sin(turn)
            path.append((x, z))
        mesh = surface(lambda u, v: (path[round(u / 6.0 * 96)][0], v, path[round(u / 6.0 * 96)][1]),
                       96, 16, 6.0, 4.0)
        result = M.plan(*mesh, 1.0, 1.0, mixed=True)
        mix = result.info["mix"]
        self.assertGreater(mix["off_before"], 0)
        self.assertLess(result.info["float_count"] + result.info["sink_count"], mix["off_before"])
        self.assertLessEqual(mix["gap"], mix["gap_before"] + 0.02)
        self.assertLessEqual({a.size for a in result.anchors}, {1.0, 0.75, 0.5})
        self.assertGreater(len({a.size for a in result.anchors}), 1)
        self.assertEqual(len(result.info["floating"]), len(result.anchors))
        self.assertEqual(len(result.standoff), len(result.anchors))
        self.assertEqual(sum(n for _s, n in mix["sizes"]), len(result.anchors))

    def test_too_many_places_keeps_the_one_size_layout(self):
        saved, M.CANDIDATES = M.CANDIDATES, 1
        try:
            result = M.plan(*surface(lambda u, v: (u, v * (1 - u / 7), 0), 24, 16, 6.0, 4.0), 1.0,
                            0.7, mixed=True, min_gain_fraction=0.5)
        finally:
            M.CANDIDATES = saved
        self.assertIn(M.TOO_MANY, result.info["warnings"])
        self.assertTrue(result.anchors)


class Steps(Base):
    def overlapping(self, anchors, width, height):
        """Pairs of axis-aligned coplanar parts that overlap at one height."""
        bad = 0
        for i, a in enumerate(anchors):
            for b in anchors[:i]:
                d = np.abs(np.subtract(a.position, b.position))
                bad += d[2] < 0.0009 and d[0] < width - 0.002 and d[1] < height - 0.002
        return bad

    def test_overlapping_parts_get_their_own_heights(self):
        plan = M.plan(*surface(*FLAT), 1.1, 0.9, arrangement="GRID")
        self.assertGreater(self.overlapping(plan.anchors, 1.1, 0.9), 0)
        stepped, raised, highest = M.step_heights(plan.anchors, 1.1, 0.9)
        self.assertEqual(self.overlapping(stepped, 1.1, 0.9), 0)
        self.assertGreater(raised, 0)
        self.assertLess(highest, 0.006)

    def test_parts_that_only_touch_stay_put(self):
        plan = M.plan(*surface(*FLAT), 1.0, 1.0, arrangement="GRID", overlap=0.0)
        self.assertEqual(M.step_heights(plan.anchors, 1.0, 1.0)[1], 0)


class InBlender(Base):
    def tapered(self):
        V, T, uv = surface(lambda u, v: (u, v * (1 - u / 7), 0), 24, 16, 6.0, 4.0)
        mesh = bpy.data.meshes.new("hull")
        mesh.from_pydata(V.tolist(), [], T.tolist())
        mesh.uv_layers.new().uv.foreach_set("vector", np.stack([V[T][..., 0], V[T][..., 1]], -1).ravel())
        hull = bpy.data.objects.new("hull", mesh)
        bpy.context.scene.collection.objects.link(hull)
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(20, 0, 0))
        part = bpy.context.object
        part.scale = (1.3, 0.8, 0.2)
        part["ObjectID"] = "CUBEROOM"
        bpy.context.view_layer.update()
        self.settings.target, self.settings.source = hull, part
        return part

    def preview(self):
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_preview(), {'FINISHED'})
        self.assertFalse(tool._preview.error)
        return tool._preview

    def test_defaults(self):
        self.assertTrue(self.settings.auto_turn)
        self.assertFalse(self.settings.mixed_sizes)

    def test_placed_parts_carry_their_size_uniformly(self):
        part = self.tapered()
        self.settings.mixed_sizes = True
        self.settings.gap_fill = 90
        preview = self.preview()
        sizes = sorted(a.size for a in preview.anchors)
        self.assertLess(sizes[0], 1.0)
        self.assertEqual(bpy.ops.zk.fondant_commit(), {'FINISHED'})
        bpy.context.view_layer.update()
        placed = bpy.data.collections["Fondant"].objects
        ratios = []
        for obj in placed:
            ratio = [s / p for s, p in zip(obj.matrix_world.to_scale(), part.scale)]
            self.assertAlmostEqual(min(ratio), max(ratio), places=4)
            self.assertGreater(obj.matrix_world.determinant(), 0)
            low = min((obj.matrix_world @ v.co).z for v in obj.data.vertices)
            self.assertTrue(-1e-4 < low < 0.012, low)      # sits on the surface, plus its step
            ratios.append(ratio[0])
        for a, b in zip(sizes, sorted(ratios)):
            self.assertAlmostEqual(a, b, places=4)

    def test_outlines_follow_the_size(self):
        self.tapered()
        self.settings.mixed_sizes, self.settings.gap_fill = True, 90
        preview = self.preview()
        small = next(a for a in preview.anchors if a.size == 0.5)
        box = np.array([(-1, -1, 0), (1, 1, 0)], np.float32)
        points = tool._place_points((small,), box, 0.0)
        self.assertAlmostEqual(float(np.linalg.norm(points[1] - points[0])), 2 ** 0.5, places=4)

    def test_no_scale_check_with_mixed_sizes_and_no_new_handlers(self):
        self.tapered()
        handlers = [len(h) for h in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.load_post)]
        self.settings.mixed_sizes = True
        preview = self.preview()
        self.assertIsNone(preview.scale_hint)
        self.assertFalse(tool._scale_search)
        tool.clear_report()
        self.assertEqual(handlers, [len(h) for h in (
            bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.load_post)])
        self.assertTrue(any("One size:" in text for text in tool.mix_lines(preview)))


if __name__ == "__main__":
    unittest.main()
