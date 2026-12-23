"""Fondant round 3 (user test of the 2026-12-10 test zip): outline level of detail instead
of boxes, orange gap faces, end on panel collapse,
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
from ziggys_kitchen import core  # noqa: E402
from ziggys_kitchen import fondant_preview as tool  # noqa: E402
from test_fondant_live_1209 import _disc, _panel, _tapered  # noqa: E402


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
        self.assertGreater(len(p.anchors), 60)
        self.assertFalse(p.parts.simplified)       # the part itself, all of it
        mesh = s.source.data
        mesh.calc_loop_triangles()
        self.assertEqual(p.parts.shape.triangles, len(mesh.loop_triangles))
        # many more parts than a redraw can take: a coarser copy, never a box, within the budget
        from ziggys_kitchen import fondant_solid
        saved, fondant_solid.MOST_TRIANGLES = fondant_solid.MOST_TRIANGLES, 500_000
        try:
            s.scale = 0.35
            tool.flush()
        finally:
            fondant_solid.MOST_TRIANGLES = saved
        q = tool._preview
        self.assertTrue(q.parts.simplified)
        self.assertIn("Shown simplified, placed in full", [text for text, _alert in tool.report_lines(q)])
        self.assertGreater(q.parts.shape.triangles, 100, "part-shaped, not a 12-triangle box")
        self.assertLessEqual(q.parts.shape.triangles * len(q.anchors), 500_000)

    def test_gaps_are_faces_in_their_cells(self):
        s = self.settings
        s.target, s.source = _tapered(), _disc()
        s.fill = 0                 # (100% closes every gap)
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

    def test_spelling_and_button_order(self):
        self.assertEqual(tool.TITLE, "Fondant")
        src = Path(tool.__file__).read_text()
        draw = src[src.index("def draw(layout, context):"):]
        self.assertLess(draw.index("ZK_OT_fondant_clear"), draw.index("ZK_OT_fondant_commit"),
                        "Place Parts is the last button")
        old = "Fond" + "ont"   # the old misspelling (split so a search-and-replace can't flip it)
        for module in ("fondant.py", "fondant_surface.py", "fondant_uv.py", "fondant_mix.py", "fondant_preview.py",
                       "core.py", "__init__.py"):
            text = (Path(tool.__file__).parent / module).read_text()
            self.assertNotIn(old.lower(), text.lower(), module)


if __name__ == "__main__":
    unittest.main()
