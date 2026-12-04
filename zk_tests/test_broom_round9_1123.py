"""The Broom round 9 (2026-11-23 feedback on 0.11.14): the ring above the floor with the real
Timber / Metal / Concrete models (walking surfaces, not boxes), Picked with separate buildings,
quarter and triangle tiles, the family from the first pick, amber spots where full walls don't
fit, Add/Remove Tiles, power doors, Corners "In From Wall", painting's own undo / Sweep ending
painting.

Uses zk_tests/real_floor_meshes.json: the Base Builder's floor models (decoded from its .glb
files, in the Base Builder's local frame: x, -z, y).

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
HERE = Path(__file__).resolve().parent
P = 5.3379


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
@unittest.skipUnless((HERE / "real_floor_meshes.json").exists(),
                     "real_floor_meshes.json not in the repo (Base Builder models)")
class BroomRound9(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.br = importlib.import_module(ADDON.name + ".broom")
        sys.path.insert(0, str(HERE))
        cls.helpers = importlib.import_module("test_broom_room")
        cls.real = json.load(open(HERE / "real_floor_meshes.json"))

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

    def real_part(self, pid, where=(900, 900, 0)):
        d = self.real[pid]
        v = [tuple(d["v"][k:k + 3]) for k in range(0, len(d["v"]), 3)]
        f = [tuple(d["f"][k:k + 3]) for k in range(0, len(d["f"]), 3)]
        me = bpy.data.meshes.new(pid)
        me.from_pydata(v, [], f)
        me.update()
        o = bpy.data.objects.new(pid, me)
        o["ObjectID"] = "^" + pid
        bpy.context.scene.collection.objects.link(o)
        o.matrix_world = Matrix.Translation(where) @ self.br.RX90
        return o

    def real_family(self, fam):
        for k in ("FLOOR", "FLOOR_Q", "TRIFLOOR", "TRIFLOOR_Q"):
            self.real_part(f"{fam}_{k}")

    # --------------------------------------------------------------- ring on real models
    @staticmethod
    def surfaces(me):
        """Heights of the upward faces (local y) by area: {h: area}."""
        bins = {}
        for poly in me.polygons:
            if poly.normal.y > 0.9:
                h = round(poly.center.y, 2)
                bins[h] = bins.get(h, 0.0) + poly.area
        return bins

    def test_ring_above_floor_real_models(self):
        br = self.br
        for fam in ("T", "M", "C"):
            bpy.ops.wm.read_homefile(use_empty=True)
            self.s = bpy.context.scene.ziggys_kitchen.broom
            self.br.reset_settings(self.s)
            self.real_family(fam)
            self.s.family = fam
            self.s.shape, self.s.diameter = 'ROUND', 6
            self.s.ceiling = False
            places, _info = self.plan()
            fl = [p for p in places if p.level == 0]
            sq = []
            for p in fl:
                if p.tile != 'sq':
                    continue
                me = bpy.data.objects[p.pid].data
                bins = self.surfaces(me)
                big = max(bins.values())
                top = max(h for h, a in bins.items() if a >= 0.2 * big)
                lo, hi = br.local_box(bpy.data.objects[p.pid])
                m = p.game
                cs = [m @ Vector((x, 0, z)) for x, z in ((lo.x, lo.z), (hi.x, lo.z), (hi.x, hi.z), (lo.x, hi.z))]
                sq.append(([(c.x, c.z) for c in cs], (m @ Vector((0, top, 0))).y))
            checked = 0
            for p in fl:
                if p.tile not in ('tri', 'tri_small'):
                    continue
                me = bpy.data.objects[p.pid].data
                bins = self.surfaces(me)
                main = max(bins.items(), key=lambda kv: (kv[1], -kv[0]))[0]
                m = p.game
                r = br.tri_side(p.pid) / math.sqrt(3)
                t2 = [((m @ Vector((r * math.cos(math.radians(a)), 0, r * math.sin(math.radians(a))))).x,
                       (m @ Vector((r * math.cos(math.radians(a)), 0, r * math.sin(math.radians(a))))).z)
                      for a in (60, 180, 300)]
                here = (m @ Vector((0, main, 0))).y
                for quad, top in sq:
                    if br._sat_overlap(t2, quad):
                        checked += 1
                        self.assertGreaterEqual(here, top + 0.01 - 1e-3, fam)
            self.assertGreater(checked, 10, fam)

    def test_timber_gap_tiles_keep_the_walking_surface(self):
        self.real_family("T")
        self.s.family = 'T'
        self.s.shape = 'OUTLINE'
        me = bpy.data.meshes.new("R")
        W, D = 2.4 * P, 1.5 * P
        me.from_pydata([(0, 0, 0), (W, 0, 0), (W, D, 0), (0, D, 0)], [], [(0, 1, 2, 3)])
        ob = bpy.data.objects.new("R", me)
        bpy.context.scene.collection.objects.link(ob)
        self.s.outline = ob
        self.s.walls = False
        places, _info = self.plan()
        top = self.br.floor_surface("T_FLOOR_Q", bpy.context.scene, "top")
        for p in places:
            if p.pid == "T_FLOOR_Q" and p.level == 0:
                sc = p.game.to_scale().x
                surface = p.game.translation.y + sc * top
                self.assertGreaterEqual(surface, top - 1e-4)          # scaled tiles don't sink below the floor
                self.assertLessEqual(surface, top + 0.06)

    # --------------------------------------------------------------- picked
    def lay(self, pid, cells, at=(10.0, 5.0, 2.0), size=P, turn=0.0):
        objs = []
        for i, j in cells:
            o = self.real_part(pid)
            o.matrix_world = (Matrix.Translation(at) @ Matrix.Translation((i * size, j * size, 0))
                              @ Matrix.Rotation(math.radians(turn), 4, 'Z') @ self.br.RX90)
            objs.append(o)
        return objs

    def select(self, objs):
        bpy.context.view_layer.update()
        for o in bpy.context.view_layer.objects:
            o.select_set(o in objs)
        bpy.context.view_layer.objects.active = objs[0]

    def test_picked_two_buildings_family_and_odd_spots(self):
        a = self.lay("T_FLOOR", [(0, 0), (1, 0), (0, 1), (1, 1)])
        b = self.lay("T_FLOOR", [(5, 0), (6, 0)])
        # a quarter tile against building b's east end, in its upper half
        q = self.lay("T_FLOOR_Q", [(0, 0)], at=(10.0 + 6.5 * P + P / 4, 5.0 + P / 4, 2.0))
        self.real_family("W")                                         # parts of another family in the scene too
        self.select(a + b + q)
        self.assertEqual(self.s.family, 'NONE')
        self.assertEqual(bpy.ops.object.zk_broom_pick_tiles(), {'FINISHED'})
        self.assertEqual(self.s.family, 'T')                          # from the first tile
        self.assertFalse(self.s.floor_ground)
        loops = self.br.picked_loops(self.s)
        self.assertEqual(len(loops), 2)                              # two buildings
        self.assertEqual(self.s.picked_count, 7)
        places, info = self.plan()
        walls = [p for p in places if p.role == 'wall']
        self.assertGreaterEqual(len(walls), 8 + 6)
        self.assertTrue(info["odd_slots"])                           # the quarter tile's sides: no full wall
        self.assertTrue(any("full wall doesn't fit" in w for w in info["warnings"]))
        # the preview outlines those spots
        bpy.context.scene.ziggys_kitchen.broom.preview = True
        geo = self.br.preview_geometry(bpy.context)
        self.assertIn(self.br.AMBER, geo)

    def test_picked_triangle_tiles(self):
        sq = self.lay("T_FLOOR", [(0, 0)])
        tri = self.real_part("T_TRIFLOOR")
        # a triangle against the square's east edge (its flat side on the edge, pointing east)
        tri.matrix_world = (Matrix.Translation((10.0 + P / 2 + P / (2 * math.sqrt(3)), 5.0, 2.0))
                            @ Matrix.Rotation(math.radians(180), 4, 'Z') @ self.br.RX90)
        self.select(sq + [tri])
        self.assertEqual(bpy.ops.object.zk_broom_pick_tiles(), {'FINISHED'})
        loops = self.br.picked_loops(self.s)
        self.assertEqual(len(loops), 1)
        self.assertEqual(len(loops[0]), 5)                           # square + triangle: a pentagon
        self.assertEqual(self.s.picked_count, 2)

    def test_add_remove_tiles(self):
        tiles = self.lay("T_FLOOR", [(0, 0), (1, 0)])
        extra = self.lay("T_FLOOR", [(2, 0)])
        self.real_part("T_WALL_H") if "T_WALL_H" in self.real else None
        self.select(tiles)
        bpy.ops.object.zk_broom_pick_tiles()
        self.s.walls = False
        self.s.floor_ground = True
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        room = bpy.data.objects[self.s.room]
        coll = self.br.room_collection(room)
        parts = [o for o in coll.objects if o is not room]
        self.assertTrue(parts)
        self.assertEqual(bpy.ops.object.zk_broom_pick_edit(action='START'), {'FINISHED'})
        self.assertTrue(self.s.picking)
        self.assertFalse(self.s.preview)
        self.assertTrue(all(o.hide_get() for o in parts))
        self.assertEqual({o.name for o in bpy.context.selected_objects}, {o.name for o in tiles})
        self.assertFalse(bpy.ops.object.zk_broom_build.poll())       # finish first
        extra[0].select_set(True)
        self.assertEqual(bpy.ops.object.zk_broom_pick_edit(action='DONE'), {'FINISHED'})
        self.assertFalse(self.s.picking)
        self.assertTrue(self.s.preview)
        self.assertEqual(self.s.picked_count, 3)
        self.assertFalse(any(o.hide_get() for o in parts))
        loop = self.br.picked_loops(self.s)[0]
        xs = [x for x, _y in loop]
        self.assertAlmostEqual(max(xs) - min(xs), 3 * P, 1)
        # relative to the room being edited (its empty): the plan sits on the tiles
        places, info = self.plan()
        anchor = info["anchor"]
        floor = [p for p in places if p.role == 'floor']
        wx = sorted(round((anchor @ self.br.RX90 @ p.game.translation).x, 1) for p in floor)
        self.assertAlmostEqual(wx[0], 10.0, 0)
        self.assertAlmostEqual(wx[-1], 10.0 + 2 * P, 0)

    # --------------------------------------------------------------- power doors
    def test_power_doors(self):
        self.s.family = 'S'
        self.assertEqual(self.s.power_door_part, "S_GDOOR")
        self.s.size_x = self.s.size_y = 2
        self.s.ceiling = False
        _p, info = self.plan()
        key = self.br.slot_key(0, info["slots"][0])
        self.br.paint_slot(self.s, key, 'GDOOR', column=False)
        places, _i = self.plan()
        self.assertEqual([p.pid for p in places if p.key == key], ["S_GDOOR"])
        self.assertEqual([p.role for p in places if p.key == key], ["door"])
        gd = [pid for pid, _n in self.br.wall_variants(self.s, 'GDOOR')]
        self.assertEqual(set(gd), {"S_GDOOR", "S_GDOORB0", "S_GDOORM0", "S_GDOORT0"})
        self.s.family = 'W'
        self.assertEqual(self.s.power_door_part, "W_GDOOR")
        self.assertIn("W_GDOOR", [pid for pid, _n in self.br.wall_variants(self.s, 'GDOOR')])
        self.assertIn("W_WALL_WINDOW", [pid for pid, _n in self.br.wall_variants(self.s, 'WINDOW')])   # legacy

    # --------------------------------------------------------------- corners in from the wall
    def test_corner_in_from_wall(self):
        self.s.family = 'C'
        self.s.size_x = self.s.size_y = 2
        self.s.walls = self.s.ceiling = False
        bpy.ops.object.zk_broom_extra_add()
        ex = self.s.extras[0]
        ex.part = "C_WALL"
        ex.role = 'CORNERS'
        ex.corner_inset = 1.0
        places, info = self.plan()
        pts = [(round(p.game.translation.x, 2), round(-p.game.translation.z, 2)) for p in places if p.role == 'extra']
        self.assertEqual(len(pts), 4)
        # cells 0 and 1 (the plan's frame): walls at -P/2 and 1.5 P
        for x, y in pts:
            for v in (x, y):
                self.assertTrue(abs(v - (-P / 2 + 1.0)) < 0.01 or abs(v - (1.5 * P - 1.0)) < 0.01, v)
        # an outline corner (L): 1 m from both walls at the inside corner too
        poly = [(0, 0), (2, 0), (2, 1), (1, 1), (1, 2), (0, 2)]
        loop = [(x * P, y * P) for x, y in poly]
        o = self.br._corner_inward(loop, 3)              # the inside corner (1, 1): into the room = (-1, -1)
        self.assertAlmostEqual(o[0], -1.0, 4)
        self.assertAlmostEqual(o[1], -1.0, 4)
        o = self.br._corner_inward(loop, 0)              # an outside corner (0, 0): (+1, +1)
        self.assertAlmostEqual(o[0], 1.0, 4)
        self.assertAlmostEqual(o[1], 1.0, 4)

    # --------------------------------------------------------------- painting and Sweep
    def test_sweep_ends_painting(self):
        self.helpers.make_part("C_FLOOR", "floor")
        self.s.family = 'C'
        self.s.size_x = self.s.size_y = 1
        self.s.walls = self.s.ceiling = False
        self.br._paint["on"] = True
        try:
            self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
            self.assertTrue(self.br._paint["stop"])
        finally:
            self.br._paint.update(on=False, stop=False)


if __name__ == "__main__":
    unittest.main()
