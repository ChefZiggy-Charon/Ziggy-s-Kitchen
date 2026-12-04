"""The Broom round 7 (2026-11-22 feedback on 0.11.12): Ring Scale for curved rooms, curved-room
edges filled with half tiles on the half grid (tucked against the whole tiles and each other,
no overlapping extras), and the Sweep Again crash when a newly picked door part was made by
the Base Builder into the room's own collection.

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
P = 5.3379


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class BroomRound7(unittest.TestCase):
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
        self.br.reset_settings(self.s)
        bpy.context.scene.cursor.location = (0, 0, 0)

    def plan(self):
        return self.br.make_plan(self.s, self.br.anchor_of(bpy.context), bpy.context.scene)

    def test_ring_scale(self):
        self.s.family = 'C'
        self.s.shape, self.s.diameter = 'ROUND', 6
        self.s.ceiling = False
        _places, info0 = self.plan()
        self.s.ring_scale = 1.3
        self.assertIn("ring_scale", self.br.SAVED)
        places, info = self.plan()
        ring = [p for p in places if p.level == 0 and p.tile in ('tri', 'tri_small')]
        self.assertEqual(len(ring), 2 * len(info["slots"]))
        main = self.br.floor_surface("C_TRIFLOOR_Q", bpy.context.scene, "main")
        for p in ring:
            sc = p.game.to_scale().x
            self.assertAlmostEqual(sc, 1.3, 4)
            top = p.game.translation.y + sc * main
            self.assertGreaterEqual(top, main + 0.01 - 1e-4)       # walking surface 1 cm up (or more)
        self.assertLessEqual(info["gap"], info0["gap"] + 1e-9)

    def test_round8_half_tiles_tucked(self):
        self.s.family = 'C'
        self.s.shape, self.s.diameter = 'ROUND', 8
        self.s.ceiling = False
        places, info = self.plan()
        half = [p for p in places if p.level == 0 and p.pid == "C_FLOOR_Q"]
        q = P / 2
        pts = [(p.game.translation.x, -p.game.translation.z) for p in half]
        on_grid = [(x, y) for x, y in pts
                   if abs((x / q - 0.5) - round(x / q - 0.5)) < 0.01 and abs((y / q - 0.5) - round(y / q - 0.5)) < 0.01]
        self.assertEqual(len(on_grid), len(pts))                   # every half tile on the half grid
        self.assertEqual(len(set((round(x, 2), round(y, 2)) for x, y in pts)), len(pts))
        cells = {(round(x / q - 0.5), round(y / q - 0.5)) for x, y in pts}
        for a, b in cells:                                          # mirrored all round
            self.assertIn((-a - 1, b), cells)
            self.assertIn((a, -b - 1), cells)
        self.assertLess(info["gap"], 0.002 * info["area"])

    def test_sweep_again_with_new_part_made_into_the_room(self):
        for pid, kind in (("W_FLOOR", "floor"), ("W_WALL", "wall"), ("W_DOOR", "wall")):
            self.helpers.make_part(pid, kind)
        self.s.family = 'W'
        self.s.ceiling = False
        self.s.size_x = self.s.size_y = 1
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        room = bpy.data.objects[self.s.room]
        coll = self.br.room_collection(room)
        made = []

        def fake_builder(context, pid):
            # the Base Builder puts a new part into the active collection: the room's
            obj = self.helpers.make_part(pid, "wall")
            for c in list(obj.users_collection):
                c.objects.unlink(obj)
            coll.objects.link(obj)
            made.append(obj)
            return obj

        orig = self.br._from_builder
        try:
            self.br._from_builder = fake_builder
            _places, info = self.plan()
            key = self.br.slot_key(0, info["slots"][0])
            self.br.paint_slot(self.s, key, 'DOOR', column=False, part="W_DOORWINDOW")
            self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        finally:
            self.br._from_builder = orig
        self.assertTrue(made)
        parts = [self.br.part_type(o) for o in coll.objects if o is not room]
        self.assertIn("W_DOORWINDOW", parts)


if __name__ == "__main__":
    unittest.main()
