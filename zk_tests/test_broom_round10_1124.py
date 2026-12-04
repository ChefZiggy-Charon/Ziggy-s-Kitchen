"""The Broom round 10 (2026-11-24 feedback on 0.11.15): Add/Remove Tiles keeps the
previously picked tiles selected (they were hidden with the room when they were the room's
own tiles, or lost when a Sweep Again renamed them); Materials sub-panel before Room Shape.

Needs bpy (pip install bpy==5.3.*). ZK_ADDON=<folder> tests another copy of the add-on.
"""
import importlib
import os
import sys
import unittest
from pathlib import Path

try:
    import bpy
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
HERE = Path(__file__).resolve().parent


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class BroomRound10(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        sys.path.insert(0, str(HERE))
        cls.r9mod = importlib.import_module("test_broom_round9_1123")
        cls.r9mod.BroomRound9.setUpClass()          # registers the add-on, loads the real floor models
        cls.zk, cls.br, cls.real = cls.r9mod.BroomRound9.zk, cls.r9mod.BroomRound9.br, cls.r9mod.BroomRound9.real
        cls.helpers = cls.r9mod.BroomRound9.helpers

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    setUp = lambda self: self.r9mod.BroomRound9.setUp(self)              # noqa: E731
    real_part = lambda self, *a, **k: self.r9mod.BroomRound9.real_part(self, *a, **k)    # noqa: E731
    lay = lambda self, *a, **k: self.r9mod.BroomRound9.lay(self, *a, **k)                # noqa: E731
    select = lambda self, objs: self.r9mod.BroomRound9.select(self, objs)                # noqa: E731

    def _built_pick(self):
        tiles = self.lay("T_FLOOR", [(0, 0), (1, 0), (0, 1)])
        self.select(tiles)
        self.assertEqual(bpy.ops.object.zk_broom_pick_tiles(), {'FINISHED'})
        self.s.walls = False
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        room = bpy.data.objects[self.s.room]
        return tiles, room, self.br.room_collection(room)

    def test_picked_tiles_in_the_room_stay_selected(self):
        tiles, room, coll = self._built_pick()
        for t in tiles:                                   # the picked tiles are the room's own parts
            coll.objects.link(t)
        self.assertEqual(bpy.ops.object.zk_broom_pick_edit(action='START'), {'FINISHED'})
        sel = {o.name for o in bpy.context.selected_objects}
        self.assertEqual(sel, {t.name for t in tiles})
        self.assertFalse(any(t.hide_get() for t in tiles))
        extra = self.lay("T_FLOOR", [(1, 1)])
        extra[0].select_set(True)                         # add one: the old ones stay in the pick
        self.assertEqual(bpy.ops.object.zk_broom_pick_edit(action='DONE'), {'FINISHED'})
        self.assertEqual(self.s.picked_count, 4)

    def test_renamed_tiles_found_by_outline(self):
        tiles, room, coll = self._built_pick()
        for t in tiles:
            t.name = "renamed_" + t.name                  # e.g. rebuilt by a Sweep Again
        ceiling = self.lay("T_FLOOR", [(0, 0)], at=(10.0, 5.0, 2.0 + 3.3))   # same spot, a storey up
        far = self.lay("T_FLOOR", [(4, 0)])               # outside the outline
        self.assertEqual(bpy.ops.object.zk_broom_pick_edit(action='START'), {'FINISHED'})
        sel = {o.name for o in bpy.context.selected_objects}
        self.assertEqual(sel, {t.name for t in tiles})
        self.assertNotIn(ceiling[0].name, sel)
        self.assertNotIn(far[0].name, sel)
        bpy.ops.object.zk_broom_pick_edit(action='CANCEL')

    def test_materials_before_room_shape(self):
        self.assertEqual(self.br.SUB_PANELS, ("room", "materials", "shape", "options"))
        labels = []

        class Header:
            def label(self, text="", **k):
                labels.append(text)

        class L:
            def panel_prop(self, s, name):
                return Header(), None

        self.br.draw(L(), bpy.context)
        self.assertEqual(labels[:3], ["Room", "Materials", "Room Shape"])


if __name__ == "__main__":
    unittest.main()
