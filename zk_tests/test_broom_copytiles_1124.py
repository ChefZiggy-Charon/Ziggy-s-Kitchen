"""The Broom, Picked rooms copy the picked tiles (2026-11-24 feedback on 0.11.18): selected tiles
that include triangle floors gave a bad ceiling / floor (the outline was filled again with
overlapping squares). Now floors and ceilings are copies of the picked tiles, where they were
(Copy Picked Tiles, on by default; off = the old fill).

Needs bpy (pip install bpy==5.3.*). ZK_ADDON=<folder> tests another copy of the add-on.
"""
import importlib
import json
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
P = 5.3379
R = P / math.sqrt(3.0)                  # a triangle's corner distance from its centre


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class CopyPickedTiles(unittest.TestCase):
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
        self.s.family = 'W'
        self.s.storeys = 1

    # ---------------------------------------------------------------- helpers
    def _tile(self, pid, kind, x, y, turn_deg=0.0, z=2.0):
        src = self.helpers.make_part(pid, kind)
        src.matrix_world = (Matrix.Translation((x, y, z)) @ Matrix.Rotation(math.radians(turn_deg), 4, 'Z')
                            @ self.br.RX90)
        return src

    def _group(self, at=(10.0, 5.0)):
        """Two squares side by side and a triangle on the right, a vertical edge against the second square."""
        ax, ay = at
        return [self._tile("W_FLOOR", "floor", ax, ay),
                self._tile("W_FLOOR", "floor", ax + P, ay),
                self._tile("W_TRIFLOOR", "tri", ax + 1.5 * P + R / 2, ay, 180.0)]

    def _select(self, objs):
        bpy.context.view_layer.update()
        for o in bpy.context.view_layer.objects:
            o.select_set(o in objs)
        bpy.context.view_layer.objects.active = objs[0]

    def _pick(self, objs):
        self._select(objs)
        self.assertEqual(bpy.ops.object.zk_broom_pick_tiles(), {'FINISHED'})

    def _plan(self):
        return self.br.make_plan(self.s, self.br.anchor_of(bpy.context), bpy.context.scene)

    def _world(self, info, pl):
        return self.br.world_matrix(info["anchor"], pl.game)

    def _match(self, info, places, objs, dz):
        """Each place sits on a tile (same part, x / y / turn), raised by dz."""
        self.assertEqual(sorted(p.pid for p in places), sorted(self.br.part_type(o) for o in objs))
        for pl in places:
            m = self._world(info, pl)
            best = min((o for o in objs if self.br.part_type(o) == pl.pid),
                       key=lambda o: (o.matrix_world.translation.xy - m.translation.xy).length)
            t = best.matrix_world
            self.assertAlmostEqual((t.translation.xy - m.translation.xy).length, 0.0, 3)
            self.assertAlmostEqual(m.translation.z - t.translation.z, dz, 3)
            d = (t.to_3x3().inverted() @ m.to_3x3())
            for i in range(3):
                for j in range(3):
                    self.assertAlmostEqual(d[i][j], 1.0 if i == j else 0.0, 3)

    # ---------------------------------------------------------------- tests
    def test_ceiling_copies_the_tiles_triangles_included(self):
        objs = self._group()
        self._pick(objs)
        self.s.ceiling, self.s.floor_ground = True, False
        places, info = self._plan()
        ceil = [p for p in places if p.role == 'ceiling']
        self.assertEqual(len(ceil), 3)
        self.assertTrue(all(p.tile == 'copy' for p in ceil))
        self.assertIn("W_TRIFLOOR", [p.pid for p in ceil])
        self._match(info, ceil, objs, info["storey"])
        self.assertEqual(info["gap"], 0.0)
        self.assertFalse([p for p in places if p.role == 'floor'])      # Ground Floor stays off

    def test_ground_floor_copies_too(self):
        objs = self._group()
        self._pick(objs)
        self.s.ceiling, self.s.floor_ground = False, True
        places, info = self._plan()
        floors = [p for p in places if p.role == 'floor']
        self._match(info, floors, objs, 0.0)

    def test_two_storeys_and_floors_between(self):
        objs = self._group()
        self._pick(objs)
        self.s.storeys, self.s.floors_between, self.s.ceiling, self.s.floor_ground = 2, True, True, True
        places, info = self._plan()
        for level in (0, 1, 2):
            at = [p for p in places if p.role in ('floor', 'ceiling') and p.level == level]
            self._match(info, at, objs, level * info["storey"])
        self.assertEqual({p.role for p in places if p.level == 2 and p.role in ('floor', 'ceiling')}, {'ceiling'})

    def test_ceiling_part_replaces_the_floor_part_only(self):
        objs = self._group()
        self._pick(objs)
        self.s.ceiling, self.s.floor_ground = True, False
        self.s.floor_part, self.s.ceiling_part = "W_FLOOR", "W_FLOOR_Q"
        places, _info = self._plan()
        pids = sorted(p.pid for p in places if p.role == 'ceiling')
        self.assertEqual(pids, ["W_FLOOR_Q", "W_FLOOR_Q", "W_TRIFLOOR"])

    def test_copy_off_fills_the_outline_again(self):
        objs = self._group()
        self._pick(objs)
        self.s.ceiling, self.s.floor_ground = True, False
        self.s.copy_tiles = False
        places, _info = self._plan()
        ceil = [p for p in places if p.role == 'ceiling']
        self.assertTrue(ceil)
        self.assertFalse([p for p in ceil if p.tile == 'copy'])

    def test_pick_without_remembered_tiles_still_fills(self):
        objs = self._group()
        self._pick(objs)
        self.s.ceiling, self.s.floor_ground = True, False
        self.s.picked_tile_data = ""            # a pick made before the tiles were remembered
        places, _info = self._plan()
        ceil = [p for p in places if p.role == 'ceiling']
        self.assertTrue(ceil)
        self.assertFalse([p for p in ceil if p.tile == 'copy'])

    def test_separate_buildings_each_copy_their_own_tiles(self):
        a = self._group((10.0, 5.0))
        b = [self._tile("W_FLOOR", "floor", 60.0, 5.0), self._tile("W_TRIFLOOR", "tri", 60.0 + 0.5 * P + R / 2, 5.0,
                                                                  180.0)]
        self._pick(a + b)
        self.assertEqual(len(self.br.picked_loops(self.s)), 2)
        self.s.ceiling, self.s.floor_ground = True, False
        places, info = self._plan()
        ceil = [p for p in places if p.role == 'ceiling']
        self.assertEqual(len(ceil), 5)
        self._match(info, ceil, a + b, info["storey"])

    def test_walls_are_unchanged(self):
        objs = self._group()
        self._pick(objs)
        self.s.ceiling = True
        n = len([p for p in self._plan()[0] if p.role in ('wall', 'window', 'door')])
        self.s.copy_tiles = False
        self.assertEqual(len([p for p in self._plan()[0] if p.role in ('wall', 'window', 'door')]), n)
        self.assertGreater(n, 0)

    def test_build_and_sweep_again(self):
        objs = self._group()
        self._pick(objs)
        self.s.ceiling, self.s.floor_ground = True, False

        def count(pid):
            return len([o for o in bpy.data.objects if o.type == 'MESH' and self.br.part_type(o) == pid])

        self.assertEqual(count("W_TRIFLOOR"), 1)
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        self.assertEqual(count("W_TRIFLOOR"), 2)                     # your tile + one ceiling copy
        self.assertEqual(count("W_FLOOR"), 2 + 2)
        room = bpy.data.objects[self.s.room]
        data = json.loads(room[self.br.ROOM_PROP])
        self.assertTrue(data["copy_tiles"])
        self.assertEqual(len(json.loads(data["picked_tile_data"])), 3)
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})   # Sweep Again
        self.assertEqual(count("W_TRIFLOOR"), 2)
        self.assertEqual(count("W_FLOOR"), 4)
        ceil_tri = [o for o in bpy.data.objects if o.type == 'MESH' and self.br.part_type(o) == "W_TRIFLOOR"
                    and o is not objs[2]][0]
        self.assertAlmostEqual(ceil_tri.matrix_world.translation.z, 2.0 + 3.33, delta=0.02)
        self.assertAlmostEqual((ceil_tri.matrix_world.translation.xy - objs[2].matrix_world.translation.xy).length,
                               0.0, 3)

    def test_pick_again_while_editing_a_room(self):
        objs = self._group()
        self._pick(objs)
        self.s.ceiling, self.s.floor_ground = True, False
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        self.assertTrue(self.s.room)
        self._pick(objs)                          # picked again with the room being edited (relative to its empty)
        places, info = self._plan()
        ceil = [p for p in places if p.role == 'ceiling']
        self._match(info, ceil, objs, info["storey"])


if __name__ == "__main__":
    unittest.main()
