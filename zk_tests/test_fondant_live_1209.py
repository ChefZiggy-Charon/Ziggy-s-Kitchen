"""Fondant 0.12.25 feedback round (2026-12-09): whole parts shown in 3D, part-shaped coverage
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
from ziggys_kitchen import fondant_preview as tool  # noqa: E402


def _panel(name="Panel", w=6.0, h=4.0):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(0, 0, 0), (w, 0, 0), (w, h, 0), (0, h, 0)], [], [(0, 1, 2, 3)])
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _tapered():
    """A panel that runs out to a sharp corner: slivers no whole part fits."""
    obj = _panel("Tapered", 6.0, 4.0)
    obj.data.vertices[3].co.y = 0.05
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


def shown(preview):
    """World corners of every triangle the preview draws."""
    drawing = preview.parts
    places = drawing.places[:drawing.count, :3]
    return (np.einsum("nij,cj->nci", places[:, :, :3], drawing.shape.corners)
            + places[:, None, :, 3]).reshape(-1, 3)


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

    def test_what_is_shown_is_the_part_in_3d(self):
        s = self.settings
        s.target, s.source, s.axis = _panel(), self._cube(), "+Z"
        p = self.preview()
        z = shown(p)[:, 2]
        self.assertGreater(z.max() - z.min(), 0.9, "the whole part, not its face only")
        for axis in ("+Z", "-Z"):    # cell fitting: the outer face is flush, just over the target
            s.axis = axis
            tool.flush()
            self.assertTrue(0 < shown(tool._preview)[:, 2].max() < 0.05)

    def test_non_rectangular_part_shows_gaps(self):
        s = self.settings
        s.target, s.source, s.axis = _tapered(), _disc(), "+Z"
        s.fill = 0                   # discs that alone hide only a sliver are left out
        p = self.preview()
        self.assertGreater(p.missing, 0.001)
        self.assertTrue(len(p.gaps) and len(p.gaps) % 6 == 0)
        # what is drawn is the disc, not its square: no point near a corner of the square
        local = shown(p) - np.array(p.anchors[0].position, np.float32)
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
        for obj in bpy.data.collections["Fondant Panel"].objects:
            sx, sy, sz = obj.matrix_world.to_scale()
            self.assertTrue(1.0 < sx <= 2.04, sx)
            self.assertAlmostEqual(sy, sx, 5)
            self.assertAlmostEqual(sz, sx, 5)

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
        s.turn = 0.3
        tool.flush()
        self.assertEqual(tool._stats["shapes"], shapes)
        self.assertEqual(tool._stats["plans"], plans + 1)

    def test_gap_fill_trades_parts_for_gaps(self):
        s = self.settings
        s.target, s.source, s.axis = _tapered(), _disc(), "+Z"
        self.assertEqual(s.fill, 100)
        results = {}
        p = self.preview()
        for fill in (0, 25, 50, 75, 90, 100):
            s.fill = fill
            tool.flush()
            p = tool._preview
            results[fill] = (len(p.anchors), p.missing)
        counts = [results[f][0] for f in sorted(results)]
        gaps = [results[f][1] for f in sorted(results)]
        self.assertEqual(counts, sorted(counts), results)
        self.assertEqual(gaps, sorted(gaps, reverse=True), results)
        self.assertLess(gaps[-1], 0.001, results)
        self.assertGreater(gaps[0], gaps[-1], results)


if __name__ == "__main__":
    unittest.main()
