"""Fondant 0.12.25 feedback round (2026-12-09): 3D part outlines, part-shaped coverage
(gaps reported), live preview, grid turned with Rotation, uniform Scale, overhead.
bpy, background; ZK_ADDON = the add-on folder (named ziggys_kitchen)."""

import os
from math import cos, pi, sin
from pathlib import Path
import sys
import unittest

root = Path(__file__).absolute().parents[1]
ADDON = os.environ.get("ZK_ADDON")
sys.path[:0] = [os.path.dirname(ADDON) if ADDON else str(root)]

import bpy  # noqa: E402
import numpy as np  # noqa: E402

import ziggys_kitchen as zk  # noqa: E402
from ziggys_kitchen import fondant, fondant_surface  # noqa: E402
from ziggys_kitchen import fondant_preview as tool  # noqa: E402


def _panel(name="Panel", w=6.0, h=4.0):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(0, 0, 0), (w, 0, 0), (w, h, 0), (0, h, 0)], [], [(0, 1, 2, 3)])
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _disc(name="Disc", radius=0.5, sides=32, thickness=0.1):
    verts = [(radius * cos(2 * pi * k / sides), radius * sin(2 * pi * k / sides), z)
             for z in (0, thickness) for k in range(sides)]
    faces = [tuple(range(sides)), tuple(range(2 * sides - 1, sides - 1, -1))]
    faces += [(k, (k + 1) % sides, sides + (k + 1) % sides, sides + k) for k in range(sides)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    obj = bpy.data.objects.new(name, mesh)
    obj["ObjectID"] = "DISC_TEST"
    obj.location = (10, 0, 0)
    bpy.context.scene.collection.objects.link(obj)
    return obj


class FondantLive(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=False)
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj)
        zk.register()
        self.area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
        self.settings = bpy.context.scene.ziggys_kitchen.fondant

    def tearDown(self):
        tool.clear_report()
        zk.unregister()

    def preview(self):
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_preview(), {'FINISHED'})
        return tool._preview

    def _cube(self, size=1.0):
        bpy.ops.mesh.primitive_cube_add(size=size, location=(10, 0, 0))
        cube = bpy.context.object
        cube["ObjectID"] = "CUBEROOM"
        return cube

    def test_outline_is_the_part_in_3d(self):
        s = self.settings
        s.target, s.source, s.axis = _panel(), self._cube(), "+Z"
        p = self.preview()
        z = p.lines[:, 2]
        self.assertGreater(z.max() - z.min(), 0.95, "outline must stand up off the surface")
        self.assertGreater(z.min(), -1e-3, "+Z outward: the part sits on the surface")
        s.axis = "-Z"
        tool.flush()
        self.assertGreater(tool._preview.lines[:, 2].min(), -1e-3)
        self.assertEqual(len(tool._preview.lines) % 2, 0)

    def test_non_rectangular_part_shows_gaps(self):
        s = self.settings
        s.target, s.source, s.axis = _panel(), _disc(), "+Z"
        # Grid: since D2-2's whole-count Overlap rule (6 / 0.95 rounds to 6 discs across), Free
        # and Rows close the corner gaps with extra parts; on the even grid they stay open.
        s.arrangement = "GRID"
        p = self.preview()
        self.assertGreater(p.missing, 0.001, "a disc cannot close every gap on the even grid")
        self.assertTrue(len(p.gaps) and len(p.gaps) % 6 == 0)
        # the outline is the disc, not its square: no point near a corner of the square
        local = p.lines - np.array(p.anchors[0].position, np.float32)
        r = np.hypot(local[:, 0], local[:, 1]).min()
        self.assertLess(r, 0.6)

    def test_rectangle_mask_closes_gaps(self):
        s = self.settings
        s.target, s.source = _panel(), self._cube()
        self.assertEqual(self.preview().missing, 0.0)

    def test_scale_is_uniform_and_reaches_the_parts(self):
        s = self.settings
        s.target, s.source = _panel(), self._cube()
        base = len(self.preview().anchors)
        s.scale = 2.0
        tool.flush()
        self.assertLess(len(tool._preview.anchors), base)
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_commit(), {'FINISHED'})
        for obj in bpy.data.collections["Fondant"].objects:
            sx, sy, sz = obj.matrix_world.to_scale()
            self.assertAlmostEqual(sx, 2.0, 4)
            self.assertAlmostEqual(sy, sx, 5)
            self.assertAlmostEqual(sz, sx, 5)

    def test_rotation_turns_the_grid(self):
        corners = [(0, 0, 0), (6, 0, 0), (6, 4, 0), (0, 4, 0)]
        tris = [(0, 1, 2), (0, 2, 3)]
        flat = fondant_surface.plan_panel(corners, tris, 1.0, 0.5)
        turned = fondant_surface.plan_panel(corners, tris, 1.0, 0.5, rotation=pi / 2)
        # D2-2 whole-count rule: 6 x 8 = 48 vs 4 x 13 = 52 (4 / 0.5 / 0.95 = 8.4 -> 8,
        # 6 / 0.5 / 0.95 = 12.6 -> 13); before it, 63 vs 65 (rounding up)
        self.assertLessEqual(abs(len(turned.anchors) - len(flat.anchors)), 0.1 * len(flat.anchors))
        self.assertFalse(turned.uncovered)

    def test_errors_keep_the_preview_live(self):
        s = self.settings
        s.target, s.source = _panel(), self._cube()
        self.preview()
        s.source = None
        tool.flush()
        self.assertIsNotNone(tool._preview)
        self.assertTrue(tool._preview.error and not tool._preview.anchors)
        s.source = bpy.data.objects["Cube"]
        tool.flush()
        self.assertTrue(tool._preview.anchors and not tool._preview.error)

    def test_clear_removes_every_handler(self):
        s = self.settings
        s.target, s.source = _panel(), self._cube()
        before = len(bpy.app.handlers.depsgraph_update_post)
        self.preview()
        self.assertEqual(len(bpy.app.handlers.depsgraph_update_post), before + 1)
        s.overlap = 10
        with bpy.context.temp_override(area=self.area):
            bpy.ops.zk.fondant_clear()
        self.assertEqual(len(bpy.app.handlers.depsgraph_update_post), before)
        self.assertFalse(bpy.app.timers.is_registered(tool._replan))
        self.assertIsNone(tool._handle)

    def test_overhead_other_objects_do_not_replan(self):
        s = self.settings
        s.target, s.source = _panel(), self._cube()
        self.preview()
        bpy.ops.mesh.primitive_uv_sphere_add(location=(0, 20, 0))
        other = bpy.context.object
        tool.flush()
        scheduled = tool._stats["scheduled"]
        plans, shapes = tool._stats["plans"], tool._stats["shapes"]
        for k in range(50):
            other.location.x = k
            bpy.context.view_layer.update()
        self.assertEqual(tool._stats["scheduled"], scheduled)
        tool.flush()
        self.assertEqual((tool._stats["plans"], tool._stats["shapes"]), (plans, shapes))
        # rotation changes replan but reuse the cached source shape
        s.rotation = 0.3
        tool.flush()
        self.assertEqual(tool._stats["shapes"], shapes)
        self.assertEqual(tool._stats["plans"], plans + 1)

    def test_gap_fill_trades_parts_for_gaps(self):
        s = self.settings
        s.target, s.source, s.axis = _panel(), _disc(), "+Z"
        self.assertEqual(s.gap_fill, 50)
        results = {}
        p = self.preview()
        for fill in (0, 25, 50, 75, 90, 100):
            s.gap_fill = fill
            tool.flush()
            p = tool._preview
            results[fill] = (len(p.anchors), p.missing)
        counts = [results[f][0] for f in sorted(results)]
        gaps = [results[f][1] for f in sorted(results)]
        self.assertEqual(counts, sorted(counts), results)
        self.assertEqual(gaps, sorted(gaps, reverse=True), results)
        self.assertLess(gaps[-1], 0.001, results)
        self.assertGreater(gaps[0], gaps[-1], results)
        self.assertAlmostEqual(tool.gap_fraction(0), 0.5)
        self.assertEqual(tool.gap_fraction(100), 0.0)

    def test_mask_raster(self):
        square = [((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5)), ((-0.5, -0.5), (0.5, 0.5), (-0.5, 0.5))]
        self.assertEqual(fondant.rasterize_mask(square, 1, 1).fill, 1.0)
        half = fondant.rasterize_mask(square[:1], 1, 1)
        self.assertAlmostEqual(half.fill, 0.5, delta=0.03)
        self.assertTrue(half.contains(0.4, -0.4) and not half.contains(-0.4, 0.4))


if __name__ == "__main__":
    unittest.main()
