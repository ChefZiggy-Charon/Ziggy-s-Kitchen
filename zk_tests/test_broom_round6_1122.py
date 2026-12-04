"""The Broom round 6 (2026-11-22 feedback): round-room corners filled the same way in all four
(a half tile tucked into the corner two whole tiles make, symmetric sampling), no gaps left in
L-shaped rooms (a last pass checks the tiles' exact outlines; gap rectangles snap to tile
edges), gap strips filled as whole bands, the curve ring flat at 1 cm, Paint Walls picks only
the first wall the view ray meets (nothing through other walls or parts), and wall / window /
doorway variants painted per slot.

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
    from mathutils import Vector
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
P = 5.3379


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class BroomRound6(unittest.TestCase):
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

    def outline(self, name, pts):
        me = bpy.data.meshes.new(name)
        me.from_pydata([(x, y, 0) for x, y in pts], [], [tuple(range(len(pts)))])
        ob = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        self.s.shape = 'OUTLINE'
        self.s.outline = ob
        return ob

    # --------------------------------------------------------------- floors
    def test_round6_corners_all_alike(self):
        self.s.family = 'C'
        self.s.shape, self.s.diameter = 'ROUND', 6
        self.s.ceiling = False
        places, info = self.plan()
        small = {(round(p.game.translation.x, 1), round(-p.game.translation.z, 1))
                 for p in places if p.level == 0 and p.pid == "C_FLOOR_Q"}
        self.assertEqual(len(small), 4)                                  # one per corner
        for x, y in small:                                               # mirrored in both axes
            self.assertIn((-x, y), small)
            self.assertIn((x, -y), small)
            self.assertAlmostEqual(abs(x), 1.75 * P, 1)                 # tucked into the corner
            self.assertAlmostEqual(abs(y), 1.75 * P, 1)
        ring = [p for p in places if p.level == 0 and p.tile in ('tri', 'tri_small')]
        main = self.br.floor_surface("C_TRIFLOOR_Q", bpy.context.scene, "main")
        tops = [p.game.translation.y + p.game.to_scale().x * main for p in ring]
        # 0.11.15: the ring's walking surface 1 cm above the squares' (C_FLOOR / C_FLOOR_Q), all alike
        floor_top = self.br.floor_surface("C_FLOOR", bpy.context.scene, "top")
        self.assertTrue(all(top >= floor_top + 0.01 - 1e-4 for top in tops))   # (over half tiles: see round 8/9)

    def _exact_holes(self, poly):
        """Floor points no tile covers (exact outlines), more than 0.12 m in from the walls."""
        import numpy as np
        br = self.br
        p = br.grid_pitch(self.s, bpy.context.scene)
        frame = br.best_frame(poly, p, [], None)
        sizes = [('tri', P), ('tri_small', P / 2)]
        tiles, info = br.fill_polygon(poly, p, True, sizes, (), [], frame)
        loc = [frame.ab(x, y, 1.0) for x, y in poly]
        loc_tiles = []
        for t in tiles:                                  # back into the grid frame
            a, b = frame.ab(t.x, t.y, 1.0)
            t.x, t.y, t.turn = a, b, t.turn - frame.turn
            loc_tiles.append(t)
        xs = [q[0] for q in loc]
        ys = [q[1] for q in loc]
        gx, gy = np.meshgrid(np.arange(min(xs), max(xs), 0.1), np.arange(min(ys), max(ys), 0.1))
        px, py = gx.ravel(), gy.ravel()
        keep = br.inside_mask(px, py, loc) & (br.edge_distance(px, py, loc) > 0.12)
        px, py = px[keep], py[keep]
        cov = br._covered(px, py, loc_tiles, p, dict(sizes))
        return int((~cov).sum()), tiles

    def test_l_shape_no_holes(self):
        # the user's L (2026-11-22 screenshot): 3.77 x 3.81 tiles, the leg 1.71 wide
        W, H, nx = 3.77, 3.81, 1.71
        poly = [(x * P, y * P) for x, y in [(0, 0), (nx, 0), (nx, H - 2.08), (W, H - 2.08), (W, H), (0, H)]]
        holes, _tiles = self._exact_holes(poly)
        self.assertEqual(holes, 0)
        self.s.family = 'C'
        self.outline("L", poly)
        _places, info = self.plan()
        self.assertEqual(info["gap"], 0.0)

    def test_tilted_bands_few_tiles(self):
        self.s.family = 'C'
        self.outline("tilted", [(0, 0), (14, 7), (7, 21), (-7, 14)])
        places, info = self.plan()
        fl = [p for p in places if p.level == 0 and p.role in ('floor', 'accent')]
        self.assertEqual(info["gap"], 0.0)
        self.assertLessEqual(len(fl), 12)                 # 4 whole tiles + one band per wall (was 27)

    # --------------------------------------------------------------- painting
    def _room(self):
        self.s.family = 'C'
        self.s.size_x = self.s.size_y = 3
        self.s.ceiling = False
        _places, info, anchor = self.br.current_plan(bpy.context)
        return info, anchor

    def test_paint_ray_hits_first_wall_only(self):
        info, _anchor = self._room()
        h = info["storey"]
        # from far south, level with mid-wall, straight north through the room
        origin, direction = Vector((0.0, -60.0, h / 2)), Vector((0.0, 1.0, 0.0))
        key = self.br.slot_hit(bpy.context, origin, direction)
        self.assertIsNotNone(key)
        quads = {k: m for k, m, _hw, _h in self.br.slot_quads(bpy.context)}
        y = (quads[key] @ Vector((0, h / 2, 0))).y
        self.assertLess(y, 0.0)                           # the near (south) wall, not the far one
        # from inside the room looking north: the north wall
        key2 = self.br.slot_hit(bpy.context, Vector((0.0, 0.0, h / 2)), direction)
        self.assertGreater((quads[key2] @ Vector((0, h / 2, 0))).y, 0.0)
        # a part in front blocks the pick
        block = self.helpers.make_part("C_WALL", "wall", where=(0, 0, 0))
        block.matrix_world = block.matrix_world.Translation((0.0, -30.0, 0.0)) @ self.br.RX90
        bpy.context.view_layer.update()
        self.assertIsNone(self.br.slot_hit(bpy.context, origin, direction))

    def test_variants_painted_per_slot(self):
        self.s.family = 'S'
        self.s.size_x = self.s.size_y = 2
        self.s.ceiling = False
        wins = [pid for pid, _n in self.br.wall_variants(self.s, 'WINDOW')]
        self.assertIn("S_WALL_WINDOW", wins)
        self.assertIn("S_WALLB_WIN2", wins)
        self.assertTrue(all(self.br.variant_role(v) == 'WINDOW' for v in wins))
        doors = [pid for pid, _n in self.br.wall_variants(self.s, 'DOOR')]
        self.assertIn("S_DOOR1", doors)
        self.assertNotIn("S_DOOR_H", doors)
        walls = [pid for pid, _n in self.br.wall_variants(self.s, 'WALL')]
        self.assertEqual(set(walls), {"S_WALL", "S_WALLB", "S_WALLM", "S_WALLT"})
        bpy.ops.object.zk_broom_paint_variant(role='WINDOW', part="S_WALL_WIN2")
        self.assertEqual((self.s.paint_role, self.s.paint_part_window), ('WINDOW', "S_WALL_WIN2"))
        _places, info = self.plan()
        key = self.br.slot_key(0, info["slots"][0])
        self.br.paint_slot(self.s, key, 'WINDOW', column=False)
        places, _info = self.plan()
        self.assertEqual([p.pid for p in places if p.key == key], ["S_WALL_WIN2"])
        # the same click again clears it; another variant replaces it
        self.br.paint_slot(self.s, key, 'WINDOW', column=False)
        self.assertEqual(len(self.s.painted), 0)
        self.br.paint_slot(self.s, key, 'DOOR', column=False, part="S_DOOR1")
        data = json.loads(self.br.dump_settings(self.s))
        self.assertEqual(data["painted"], [[key, 'DOOR', "S_DOOR1"]])
        self.s.painted.clear()
        self.br.load_settings(self.s, json.dumps(data))
        self.assertEqual([(i.key, i.role, i.part) for i in self.s.painted], [(key, 'DOOR', "S_DOOR1")])
        self.assertEqual(self.br.half_variant("S_DOORB0"), "S_DOORB0_H")


if __name__ == "__main__":
    unittest.main()
