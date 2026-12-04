"""The Broom round 4 (2026-11-21 feedback on 0.11.10): rooms centred on the 3D cursor or the
active object, whole grid squares first and gaps filled with one size of square per gap (never
turned), Done / Edit another room, the floating Sweep button while editing, and Check Scene
looking only at covered floors next to walls, one row per room, with a Clear button.

Needs bpy (pip install bpy==5.3.*). ZK_ADDON=<folder> tests another copy of the add-on.
"""
import importlib
import math
import os
import sys
import unittest
from pathlib import Path

try:
    import bpy
    from mathutils import Matrix, Vector
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
GRID = 5.3379


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class BroomRound4(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.br = importlib.import_module(ADDON.name + ".broom")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        cls.helpers = importlib.import_module("test_broom_room")

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def setUp(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        self.s = bpy.context.scene.ziggys_kitchen.broom
        bpy.context.scene.cursor.location = (0, 0, 0)

    def plan(self):
        return self.br.make_plan(self.s, self.br.anchor_of(bpy.context), bpy.context.scene)

    # --------------------------------------------------------------- centring
    def test_rect_and_round_centred(self):
        self.s.family = 'C'
        self.s.walls = self.s.ceiling = False
        for nx, ny in ((3, 3), (4, 2)):
            self.s.size_x, self.s.size_y = nx, ny
            places, info = self.plan()
            pts = [info["anchor"] @ self.br.RX90 @ p.game.translation for p in places]
            self.assertAlmostEqual(sum(v.x for v in pts) / len(pts), 0.0, 4)
            self.assertAlmostEqual(sum(v.y for v in pts) / len(pts), 0.0, 4)
        self.s.shape, self.s.diameter = 'ROUND', 6
        self.s.walls = True
        _places, info = self.plan()
        xs = [q[0] for q in info["loop"]]
        self.assertAlmostEqual((max(xs) + min(xs)) / 2, 0.0, 2)

    def test_centre_on_active_object(self):
        target = bpy.data.objects.new("target", None)
        bpy.context.scene.collection.objects.link(target)
        target.location = (30, -12, 4)
        bpy.context.view_layer.objects.active = target
        bpy.context.view_layer.update()
        self.s.centre_on = 'ACTIVE'
        self.assertEqual(tuple(round(v, 4) for v in self.br.anchor_of(bpy.context).translation), (30, -12, 4))
        self.s.centre_on = 'CURSOR'
        self.assertEqual(tuple(self.br.anchor_of(bpy.context).translation), (0, 0, 0))

    # --------------------------------------------------------------- floors
    def test_round_full_squares_first_never_turned(self):
        self.s.family = 'C'
        self.s.shape, self.s.diameter = 'ROUND', 6
        self.s.ceiling = False
        places, info = self.plan()
        fl = [p for p in places if p.level == 0 and p.role == 'floor']
        full = [p for p in fl if p.pid == "C_FLOOR"]
        self.assertGreaterEqual(len(full), 21)          # was a cross of 5 plus rotated tiles
        for p in fl:
            if "TRI" not in p.pid:                      # every square on the grid's turn
                self.assertAlmostEqual(math.degrees(p.game.to_euler().y) % 90.0, 0.0, 3)
        self.assertLess(info["gap"], 0.002 * info["area"])

    def test_gap_tiles_one_size_per_gap(self):
        self.s.family = 'C'
        self.s.shape = 'OUTLINE'
        me = bpy.data.meshes.new("L")
        pts = [(0, 0), (16, 0), (16, 8), (8, 8), (8, 16), (0, 16)]
        me.from_pydata([(x, y, 0) for x, y in pts], [], [tuple(range(6))])
        ob = bpy.data.objects.new("L", me)
        bpy.context.scene.collection.objects.link(ob)
        self.s.outline = ob
        places, info = self.plan()
        fl = [p for p in places if p.level == 0 and p.role == 'floor']
        self.assertEqual(len([p for p in fl if p.pid == "C_FLOOR"]), 5)
        self.assertEqual(info["gap"], 0.0)
        small = [p for p in fl if p.pid == "C_FLOOR_Q"]
        self.assertTrue(small)
        for p in small:                                  # half tiles at most a little scaled
            self.assertGreaterEqual(p.game.to_scale().x, 0.99)
            self.assertLessEqual(p.game.to_scale().x, 1.2)

    # --------------------------------------------------------------- editing
    def test_done_and_edit_another_room(self):
        self.helpers.make_part("W_FLOOR", "floor")
        self.s.family = 'W'
        self.s.walls = self.s.ceiling = False
        self.s.size_x = self.s.size_y = 1
        bpy.ops.object.zk_broom_build()
        first = bpy.data.objects[self.s.room]
        bpy.ops.object.zk_broom_new_room()
        bpy.context.scene.cursor.location = (40, 0, 0)
        bpy.ops.object.zk_broom_build()
        second = bpy.data.objects[self.s.room]
        self.assertNotEqual(first, second)
        # while editing the second, select the first: it can be edited straight away
        bpy.context.view_layer.objects.active = first
        first.select_set(True)
        self.assertEqual(self.br.selected_other_room(bpy.context, second), first)
        self.assertEqual(bpy.ops.object.zk_broom_edit_room(), {'FINISHED'})
        self.assertEqual(self.s.room, first.name)
        self.assertTrue(self.br.show_button(bpy.context) or not hasattr(self.br, "_dpad_up"))
        # Done ends the cycle: nothing edited, no preview for a new room
        self.assertEqual(bpy.ops.object.zk_broom_done(), {'FINISHED'})
        self.assertEqual(self.s.room, "")
        self.assertFalse(self.s.preview)

    # --------------------------------------------------------------- Check Scene
    def _floor(self, x, y, z):
        return self.helpers.make_part("S_FLOOR", "floor", (x, y, z))

    def _wall(self, x, y, z):
        return self.helpers.make_part("S_WALL", "wall", (x, y, z))

    def test_check_scene_rooms_only(self):
        # a 3 x 3 room, ceiling 10 m up (three storeys, no floors between), walls round it
        for i in range(3):
            for j in range(3):
                self._floor(i * GRID, j * GRID, 0)
                self._floor(i * GRID, j * GRID, 9.99)
        self._wall(-GRID / 2, 0, 0)
        # an open platform beside it: nothing above
        for i in range(3):
            self._floor(30 + i * GRID, 0, 0)
        # a covered walkway with no walls anywhere near: ignored too
        self._floor(80, 0, 0)
        self._floor(80, 0, 9.99)
        bpy.context.view_layer.update()
        self.assertEqual(bpy.ops.object.zk_broom_check(scope='SCENE'), {'FINISHED'})
        self.assertEqual(len(self.s.tall), 1)                 # one room, not nine
        self.assertEqual(self.s.tall[0].count, 9)
        self.assertAlmostEqual(self.s.tall[0].height, 9.99 - 0.3, 2)
        self.assertEqual(len(self.br.row_objects(self.s.tall[0])), 9)
        self.assertEqual(bpy.ops.object.zk_broom_check_clear(), {'FINISHED'})
        self.assertEqual(len(self.s.tall), 0)
        self.assertFalse(self.s.checked)


if __name__ == "__main__":
    unittest.main()
