"""The Broom round 8 (2026-11-22 feedback on 0.11.13): the ring's top face above every floor
tile it overlaps (whatever the parts' real thickness), L / tilted rooms with no gap at the inside
corner (a gap tile tucked into the corner of two others, wall-side gap edges snapped to the
wall), and the Picked room shape (walls round the outer edge of selected floor tiles).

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


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class BroomRound8(unittest.TestCase):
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

    # --------------------------------------------------------------- ring on top
    def test_ring_above_every_tile_it_overlaps(self):
        br = self.br
        self.helpers.make_part("C_FLOOR", "floor")
        self.helpers.make_part("C_FLOOR_Q", "floor")
        # a triangle part thinner than the floor: its top 5 cm up, the floor's 15
        side = P / 2
        r = side / math.sqrt(3)
        me = bpy.data.meshes.new("tri")
        vs = [(r * math.cos(math.radians(a)), y, r * math.sin(math.radians(a))) for y in (-0.05, 0.05)
              for a in (60, 180, 300)]
        me.from_pydata(vs, [], [(0, 1, 2), (3, 5, 4)])
        tri = bpy.data.objects.new("C_TRIFLOOR_Q", me)
        tri["ObjectID"] = "^C_TRIFLOOR_Q"
        bpy.context.scene.collection.objects.link(tri)
        tri.matrix_world = Matrix.Translation((900, 900, 0)) @ br.RX90
        self.s.family = 'C'
        self.s.shape, self.s.diameter = 'ROUND', 6
        self.s.ceiling = False
        places, _info = self.plan()
        fl = [p for p in places if p.level == 0]
        squares = []
        for p in fl:
            if p.tile != 'sq':
                continue
            lo, hi = br.local_box(br.example(p.pid))
            m = p.game
            cs = [m @ Vector((x, hi.y, z)) for x, z in ((lo.x, lo.z), (hi.x, lo.z), (hi.x, hi.z), (lo.x, hi.z))]
            squares.append(([(c.x, c.z) for c in cs], cs[0].y))
        checked = 0
        for p in fl:
            if p.tile not in ('tri', 'tri_small'):
                continue
            m = p.game
            pts = [m @ Vector((r * math.cos(math.radians(a)), 0.05, r * math.sin(math.radians(a))))
                   for a in (60, 180, 300)]
            top = pts[0].y
            t2 = [(v.x, v.z) for v in pts]
            for sq, stop in squares:
                if br._sat_overlap(t2, sq):
                    checked += 1
                    self.assertGreaterEqual(top, stop + 0.01 - 1e-4)
        self.assertGreater(checked, 10)

    # --------------------------------------------------------------- inside corners
    def _holes(self, poly):
        import numpy as np
        br = self.br
        _slots, wp, curves, st = br.loop_walls(poly, P, P / 2, 0.0, True)
        frame = br.best_frame(wp, P, st, None)
        sizes = [('tri', P), ('tri_small', P / 2)]
        tiles, _info = br.fill_polygon(wp, P, True, sizes, curves, st, frame)
        loc = [frame.ab(x, y, 1.0) for x, y in wp]
        for t in tiles:
            a, b = frame.ab(t.x, t.y, 1.0)
            t.x, t.y, t.turn = a, b, t.turn - frame.turn
        xs = [q[0] for q in loc]
        ys = [q[1] for q in loc]
        gx, gy = np.meshgrid(np.arange(min(xs), max(xs), 0.1), np.arange(min(ys), max(ys), 0.1))
        px, py = gx.ravel(), gy.ravel()
        keep = br.inside_mask(px, py, loc) & (br.edge_distance(px, py, loc) > 0.15)
        cov = br._covered(px[keep], py[keep], tiles, P, dict(sizes))
        return int((~cov).sum()), tiles

    def test_l_shapes_inside_corner_closed(self):
        for W, H, nx, ny in ((4.2, 4.1, 1.4, 1.3), (4.2, 4.1, 1.4, 1.8), (4.2, 4.1, 1.7, 1.8),
                             (4.2, 4.1, 2.2, 1.8), (3.77, 3.81, 1.71, 1.73)):
            pts = [(0, 0), (nx, 0), (nx, ny), (W, ny), (W, H), (0, H)]
            poly = self.br.ccw([(x * P, y * P) for x, y in pts])
            holes, tiles = self._holes(poly)
            self.assertEqual(holes, 0, (W, H, nx, ny))
            self.assertFalse([t for t in tiles if t.kind.startswith('tri')], (W, H, nx, ny))   # no triangles

    def test_tilted_inside_corner_closed(self):
        for ang in (10.0, 26.57, 40.0):
            c, s_ = math.cos(math.radians(ang)), math.sin(math.radians(ang))
            for W, H, nx, ny in ((4.2, 4.1, 1.4, 1.3), (3.77, 3.81, 1.71, 1.73)):
                pts = [(0, 0), (nx, 0), (nx, ny), (W, ny), (W, H), (0, H)]
                poly = self.br.ccw([((x * c - y * s_) * P, (x * s_ + y * c) * P) for x, y in pts])
                holes, _tiles = self._holes(poly)
                self.assertEqual(holes, 0, (ang, W, H))

    # --------------------------------------------------------------- picked
    def _lay_tiles(self, cells, turn_deg=0.0, at=(10.0, 5.0, 2.0)):
        src = self.helpers.make_part("W_FLOOR", "floor")
        rot = Matrix.Rotation(math.radians(turn_deg), 4, 'Z')
        objs = []
        for i, j in cells:
            o = src.copy()
            bpy.context.scene.collection.objects.link(o)
            o.matrix_world = Matrix.Translation(at) @ rot @ Matrix.Translation((i * P, j * P, 0)) @ self.br.RX90
            objs.append(o)
        bpy.context.view_layer.update()
        for o in bpy.context.view_layer.objects:
            o.select_set(o in objs)
        bpy.context.view_layer.objects.active = objs[0]
        return objs

    def test_picked_l_shape(self):
        cells = [(0, 0), (1, 0), (2, 0), (0, 1), (0, 2)]
        self._lay_tiles(cells)
        self.s.family = 'W'
        self.s.shape = 'PICKED'
        self.assertEqual(bpy.ops.object.zk_broom_pick_tiles(), {'FINISHED'})
        self.assertEqual(self.s.picked_count, 5)
        self.assertFalse(self.s.floor_ground)
        loop = self.br.picked_loops(self.s)[0]          # 0.11.15: a list of loops (one per building)
        self.assertEqual(len(loop), 6)                           # an L: six corners
        org = Vector(self.s.picked_origin)
        self.assertAlmostEqual(org.z, 2.0, 3)
        world = [(x + org.x, y + org.y) for x, y in loop]
        corners = {(round((x - 10.0) / P + 0.5, 1), round((y - 5.0) / P + 0.5, 1)) for x, y in world}
        self.assertEqual(corners, {(0.0, 0.0), (3.0, 0.0), (3.0, 1.0), (1.0, 1.0), (1.0, 3.0), (0.0, 3.0)})
        places, info = self.plan()
        walls = [p for p in places if p.role in ('wall', 'window', 'door')]
        self.assertEqual(len(walls), 12)                         # perimeter 12 tiles
        self.assertEqual(info["gap"], 0.0)
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        room = bpy.data.objects[self.s.room]
        self.assertAlmostEqual(room.matrix_world.translation.z, 2.0, 3)
        data = json.loads(room[self.br.ROOM_PROP])
        self.assertEqual(data["shape"], 'PICKED')
        self.assertEqual(len(data["picked_origin"]), 3)

    def test_picked_turned_tiles(self):
        self._lay_tiles([(0, 0), (1, 0), (0, 1), (1, 1)], turn_deg=30.0)
        self.s.family = 'W'
        self.assertEqual(bpy.ops.object.zk_broom_pick_tiles(), {'FINISHED'})
        loop = self.br.picked_loops(self.s)[0]          # 0.11.15: a list of loops (one per building)
        self.assertEqual(len(loop), 4)
        area = abs(self.br.signed_area(loop))
        self.assertAlmostEqual(area, 4 * P * P, delta=1.0)
        places, info = self.plan()
        self.assertEqual(len([p for p in places if p.role == 'wall']), 8)
        self.assertAlmostEqual(info["grid_turn"] % 90.0, 30.0, 1)

    def test_picked_nothing_selected(self):
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        self.s.shape = 'PICKED'
        self.assertEqual(bpy.ops.object.zk_broom_pick_tiles(), {'CANCELLED'})


if __name__ == "__main__":
    unittest.main()
