"""The Broom round 3 (2026-11-20 feedback on 0.11.9): part sizes in patterns, squares-first floors
(outline grid lined up with a wall, last row flush and overlapping), gaps filled with squares
not triangles, last straight wall flush at the corner, Other Parts rotation on X/Y/Z, the
viewport part picker, and the Paint Walls / picker modal letting sidebar clicks through.

Needs bpy (pip install bpy==5.3.*). ZK_ADDON=<folder> tests another copy of the add-on.
"""
import importlib
import json
import math
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

try:
    import bpy
    from mathutils import Euler, Matrix, Vector
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
GRID = 5.3379


def _outline(name, pts):
    me = bpy.data.meshes.new(name)
    me.from_pydata([(x, y, 0) for x, y in pts], [], [tuple(range(len(pts)))])
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class BroomRound3(unittest.TestCase):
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
        return self.br.make_plan(self.s, self.br.cursor_anchor(bpy.context), bpy.context.scene)

    def floors(self, places):
        return [p for p in places if p.level == 0 and p.role in ('floor', 'accent')]

    # --------------------------------------------------- sizes in patterns
    def test_inlay_with_small_tiles(self):
        self.s.family = 'F'
        self.s.size_x, self.s.size_y = 4, 4
        self.s.walls = self.s.ceiling = False
        self.s.floor_pattern = 'INLAY'
        self.s.accent_part = "B_FLOOR_Q"              # half size: each inner cell gets 2 x 2
        places, info = self.plan()
        acc = [p for p in places if p.role == 'accent']
        self.assertEqual(len(acc), 4 * 4)
        self.assertEqual(info["fits"]["B_FLOOR_Q"], (2, 1.0))
        centres = sorted((round(p.game.translation.x, 3), round(-p.game.translation.z, 3)) for p in acc)
        q = GRID / 4
        self.assertIn((round(GRID - q, 3), round(GRID - q, 3)), centres)        # quarter offsets: no gaps
        self.assertTrue(any("fills each tile as 2 x 2" in t for t, _c in self.br.report_lines(bpy.context)))
        # a part that is no whole fraction of the tile is scaled to fit
        self.s.accent_part = "CUBEFLOOR"              # 4 m on a 5.34 m grid
        places, info = self.plan()
        acc = [p for p in places if p.role == 'accent']
        self.assertEqual(len(acc), 4)
        self.assertAlmostEqual(acc[0].game.to_scale().x, GRID / 4.0, 3)

    # --------------------------------------------------- walls on straight runs
    def test_last_wall_flush_at_the_corner(self):
        self.s.family = 'C'
        self.s.shape = 'OUTLINE'
        self.s.outline = _outline("L", [(0, 0), (16, 0), (16, 8), (8, 8), (8, 16), (0, 16)])
        places, info = self.plan()
        loop = info["loop"]
        for sl in info["slots"]:
            w = GRID if sl.kind == 'full' else GRID / 2
            t = math.radians(sl.turn)
            ends = [(sl.x - math.cos(t) * w / 2, sl.y - math.sin(t) * w / 2),
                    (sl.x + math.cos(t) * w / 2, sl.y + math.sin(t) * w / 2)]
            for x, y in ends:                         # no piece reaches past a corner
                self.assertGreaterEqual(x, -0.01)
                self.assertGreaterEqual(y, -0.01)
                self.assertLessEqual(x, 16.01)
                self.assertLessEqual(y, 16.01)
        self.assertEqual(len(loop), 6)

    # --------------------------------------------------- floors: squares first
    def test_rectilinear_outline_squares_only(self):
        self.s.family = 'C'
        self.s.shape = 'OUTLINE'
        for name, pts, turn in (("L", [(0, 0), (16, 0), (16, 8), (8, 8), (8, 16), (0, 16)], 0.0),
                                ("tilted", [(0, 0), (14, 7), (7, 21), (-7, 14)], math.degrees(math.atan2(7, 14)))):
            self.s.outline = _outline(name, pts)
            places, info = self.plan()
            fl = self.floors(places)
            self.assertEqual(info["gap"], 0.0, name)
            self.assertFalse(any("TRI" in p.pid for p in fl), name)     # no triangles needed
            self.assertAlmostEqual(info["grid_turn"] % 90.0, turn % 90.0, 3)
            for p in fl:                                               # all squares turned with the walls
                self.assertAlmostEqual(math.degrees(p.game.to_euler().y) % 90.0, turn % 90.0, 2)
            lifted = [p for p in fl if p.game.translation.y > 0.001]
            self.assertTrue(all(p.game.translation.y <= 0.035 for p in lifted))

    def test_round_gaps_filled_with_squares(self):
        self.s.ring_scale = 1.0          # 0.11.13: Ring Scale defaults to 1.2; these check the plain ring
        self.s.family = 'C'
        self.s.shape, self.s.diameter = 'ROUND', 8
        self.s.ceiling = False
        places, info = self.plan()
        fl = self.floors(places)
        tris = [p for p in fl if "TRI" in p.pid]
        # every triangle is in the ring along the wall: a corner on the circle
        r = 4 * GRID
        c = Vector((0.0, 0.0))
        for p in tris:
            x, z = p.game.translation.x, p.game.translation.z
            side = self.br.tri_side(p.pid)
            vs = self.br.tri_vertices(x, -z, side, math.degrees(p.game.to_euler().y))
            self.assertTrue(any(abs((Vector(v) - c).length - r) < 0.3 for v in vs))
        self.assertLess(info["gap"], 0.005 * info["area"])
        self.assertGreater(len([p for p in fl if p.pid == "C_FLOOR"]), 30)

    # --------------------------------------------------- other parts rotation
    def test_other_part_rotation_any_axis(self):
        self.s.family = 'W'
        self.s.size_x = self.s.size_y = 1
        e = self.s.extras.add()
        e.part, e.role = "BLD_LIGHT", 'CELLS'
        e.rotation = (math.radians(90), 0.0, math.radians(30))
        places, _info = self.plan()
        ex = [p for p in places if p.role == 'extra'][0]
        m = self.br.world_matrix(self.br.cursor_anchor(bpy.context), ex.game)
        want = Euler(e.rotation, 'XYZ').to_matrix() @ self.br.RX90.to_3x3()
        for a, b in zip(m.to_3x3(), want):
            for u, v in zip(a, b):
                self.assertAlmostEqual(u, v, 5)
        # rooms saved before (turn in degrees about Z) still load
        data = json.loads(self.br.dump_settings(self.s))
        data["extras"][0].pop("rotation")
        data["extras"][0]["turn"] = 45.0
        self.br.load_settings(self.s, json.dumps(data))
        self.assertAlmostEqual(self.s.extras[0].rotation[2], math.radians(45.0), 5)

    # --------------------------------------------------- picker
    def test_pick_checks_parts(self):
        part = self.helpers.make_part("W_WALL", "wall")
        plain = bpy.data.objects.new("plain", bpy.data.meshes.new("plain"))
        bpy.context.scene.collection.objects.link(plain)
        group = bpy.data.objects.new("grp", None)
        group["GroupID"] = "x"
        bpy.context.scene.collection.objects.link(group)
        self.assertEqual(self.br.pick_check(part), ("W_WALL", ""))
        self.assertIsNone(self.br.pick_check(plain)[0])
        self.assertIn("group", self.br.pick_check(group)[1])
        self.assertIsNone(self.br.pick_check(None)[0])
        odd = self.helpers.make_part("ZZ_CUSTOM", "prop")
        pid, why = self.br.pick_check(odd)
        self.assertEqual(pid, "ZZ_CUSTOM")
        self.assertIn("isn't in the parts list", why)
        # the operator's exec path (what a click ends in)
        op = self.br.ZK_OT_broom_pick
        self.assertEqual(self._pick(op, "W_WALL", "wall_part"), {'FINISHED'})
        self.assertEqual(self.s.wall_part, "W_WALL")
        self.assertEqual(self._pick(op, "plain", "floor_part"), {'CANCELLED'})
        self.assertEqual(self.s.floor_part, "")

    def _pick(self, op, name, slot):
        inst = NS(obj_name=name, slot=slot, index=-1, report=lambda *a: None)
        inst._set = lambda context, pid: op._set(inst, context, pid)
        return op.execute(inst, bpy.context)

    # --------------------------------------------------- modal clicks pass through the sidebar
    def test_view_region_at_skips_sidebar(self):
        window = NS(type='WINDOW', x=0, y=0, width=1000, height=800, data="rv3d")
        sidebar = NS(type='UI', x=760, y=0, width=240, height=800)
        header = NS(type='HEADER', x=0, y=770, width=1000, height=30)
        ctx = NS(area=NS(type='VIEW_3D', regions=[header, window, sidebar]), space_data=NS(region_3d="rv3d"))
        self.assertIsNone(self.br.view_region_at(ctx, NS(mouse_x=800, mouse_y=300)))   # sidebar
        self.assertIsNone(self.br.view_region_at(ctx, NS(mouse_x=300, mouse_y=780)))   # header
        r, rv3d, mx, my = self.br.view_region_at(ctx, NS(mouse_x=300, mouse_y=300))
        self.assertIs(r, window)
        self.assertEqual((mx, my), (300, 300))


if __name__ == "__main__":
    unittest.main()
