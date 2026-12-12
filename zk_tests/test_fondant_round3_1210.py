"""Fondant round 3 (user test of the 2026-12-10 test zip): outline level of detail instead
of boxes, orange gap faces, end on panel collapse, Arrangement (Grid / Rows / Free),
button order, Fondant spelling. bpy, background; ZK_ADDON = the add-on folder."""

import os
from pathlib import Path
import sys
import unittest

root = Path(__file__).absolute().parents[1]
ADDON = os.environ.get("ZK_ADDON")
sys.path[:0] = [os.path.dirname(ADDON) if ADDON else str(root), str(Path(__file__).parent)]

import bpy  # noqa: E402
import numpy as np  # noqa: E402

import ziggys_kitchen as zk  # noqa: E402
from ziggys_kitchen import core, fondant_surface  # noqa: E402
from ziggys_kitchen import fondant_preview as tool  # noqa: E402
from test_fondant_live_1209 import _disc, _panel  # noqa: E402


class FondantRound3(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=False)
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj)
        zk.register()
        self.area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
        self.settings = bpy.context.scene.ziggys_kitchen.fondant

    def tearDown(self):
        tool.clear_report()
        core._open.clear()
        zk.unregister()

    def preview(self):
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_preview(), {'FINISHED'})
        return tool._preview

    def _lamp(self, radius=0.5):
        """A detailed round part (~4,000 edges), like BUILDLABLAMP."""
        bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=radius,
                                             location=(30, 0, 0))
        obj = bpy.context.object
        obj["ObjectID"] = "LAMP_TEST"
        return obj

    def test_detailed_part_at_scale_1_is_not_a_box(self):
        s = self.settings
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=20, y_subdivisions=20, size=10)
        s.target, s.source = bpy.context.object, self._lamp()
        p = self.preview()
        per_part = len(p.lines) // 2 // len(p.anchors)
        self.assertGreater(len(p.anchors), 60)
        self.assertLessEqual(per_part, tool.PART_EDGES)
        self.assertGreater(per_part, tool.PART_EDGES // 2, "few parts: the finest level that fits")
        # many parts: detail drops with the count, never to a box, within the budget
        s.scale = 0.35
        tool.flush()
        q = tool._preview
        many = len(q.lines) // 2 // len(q.anchors)
        self.assertGreater(len(q.anchors), tool.WIRE_POINTS // (2 * tool.PART_EDGES))
        self.assertTrue(q.simplified)
        self.assertLess(many, per_part)
        lamp_levels = tool._wire_levels  # levels exist from coarse to the part's own edges
        self.assertGreater(many, 12, "outlines must stay part-shaped, not 12-edge boxes")
        self.assertLessEqual(len(q.lines), tool.WIRE_POINTS)

    def test_cluster_levels_are_low_poly_copies(self):
        local = np.random.default_rng(1).random((500, 3))
        edges = np.array([(i, i + 1) for i in range(499)])
        levels = tool._wire_levels(local, edges)
        counts = [count for count, _ in levels]
        self.assertEqual(counts, sorted(counts))
        self.assertEqual(counts[-1], 499, "finest level is the part itself")
        for count, points in levels:
            self.assertEqual(len(points), 2 * count)
            self.assertTrue((points.min(axis=0) >= -1e-6).all() and (points.max(axis=0) <= 1 + 1e-6).all())

    def test_gaps_are_faces_in_their_cells(self):
        s = self.settings
        s.target, s.source = _panel(), _disc()
        s.arrangement = "GRID"     # D2-2 whole-count rule: Rows / Free now close the disc gaps
        p = self.preview()
        self.assertGreater(len(p.gaps), 0)
        self.assertEqual(len(p.gaps) % 6, 0)
        tris = p.gaps.reshape(-1, 3, 3)
        sides = np.linalg.norm(tris[:, 1] - tris[:, 0], axis=1)
        self.assertLess(sides.max(), 0.2, "a gap cell is a sample cell, not a part")
        self.assertTrue(np.allclose(tris[:, :, 2], tris[0, 0, 2], atol=0.02), "on the panel")

    def test_collapsing_the_panel_ends_the_preview(self):
        s = self.settings
        s.target, s.source = _panel(), _disc()
        core._open[(1, tool.KEY)] = True
        self.preview()
        tool._end_if_collapsed()
        self.assertIsNotNone(tool._preview, "open panel keeps it")
        core._open[(1, tool.KEY)] = False
        tool._end_if_collapsed()
        self.assertIsNone(tool._preview)
        self.assertIsNone(tool._handle)

    def test_arrangements(self):
        corners = [(0, 0, 0), (6, 0, 0), (6, 4.3, 0), (0, 4.3, 0)]
        tris = [(0, 1, 2), (0, 2, 3)]
        size = (1.15, 0.85)
        grid = fondant_surface.plan_panel(corners, tris, *size, arrangement="GRID")
        rows = fondant_surface.plan_panel(corners, tris, *size, arrangement="ROWS")
        free = fondant_surface.plan_panel(corners, tris, *size, arrangement="FREE")
        grid_rows = {round(a.position[1], 4) for a in grid.anchors}
        self.assertTrue({round(a.position[1], 4) for a in rows.anchors} <= grid_rows,
                        "Rows keeps every part on a grid row")
        xs = sorted({round(a.position[0], 4) for a in grid.anchors})
        ys = sorted(grid_rows)
        self.assertEqual(len(grid.anchors), len(xs) * len(ys), "Grid is a full lattice")
        for layout in (grid, rows, free):
            self.assertIsNotNone(layout.tangent)
            self.assertEqual(len(layout.cell), 2)
        with self.assertRaises(ValueError):
            fondant_surface.plan_panel(corners, tris, *size, arrangement="DIAGONAL")
        self.assertEqual(self.settings.arrangement, "ROWS")

    def test_arrangement_setting_replans(self):
        s = self.settings
        s.target, s.source = _panel(), _disc()
        self.preview()
        plans = tool._stats["plans"]
        s.arrangement = "GRID"
        tool.flush()
        self.assertEqual(tool._stats["plans"], plans + 1)

    def test_spelling_and_button_order(self):
        self.assertEqual(tool.TITLE, "Fondant")
        src = Path(tool.__file__).read_text()
        draw = src[src.index("def draw(layout, context):"):]
        self.assertLess(draw.index("ZK_OT_fondant_clear"), draw.index("ZK_OT_fondant_commit"),
                        "Place Parts is the last button")
        old = "Fond" + "ont"   # the old misspelling (split so a search-and-replace can't flip it)
        for module in ("fondant.py", "fondant_surface.py", "fondant_preview.py", "core.py", "__init__.py"):
            text = (Path(tool.__file__).parent / module).read_text()
            self.assertNotIn(old.lower(), text.lower(), module)


if __name__ == "__main__":
    unittest.main()
