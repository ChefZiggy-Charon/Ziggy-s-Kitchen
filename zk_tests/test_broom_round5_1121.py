"""The Broom round 5 (2026-11-21) and Balance Scale cables: sub-panels always solo, the
preview eye in the panel header, border ring accuracy and Match Walls on curves, Fewest
Parts gap tiles up to 1.5x, wall previews drawn over built rooms, Balance Scale skipping
cables.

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
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class BroomRound5(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.br = importlib.import_module(ADDON.name + ".broom")
        cls.bs = importlib.import_module(ADDON.name + ".balance_scale")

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

    # --------------------------------------------------------------- panels
    def test_sub_panels_solo(self):
        keys = self.br.SUB_PANELS
        for k in keys:
            setattr(self.s, f"open_{k}", True)
            self.assertEqual([getattr(self.s, f"open_{o}") for o in keys], [o == k for o in keys])
        self.s.open_options = False                       # closing the open one leaves none open
        self.assertFalse(any(getattr(self.s, f"open_{o}") for o in keys))

    # --------------------------------------------------------------- ring
    def _ring(self, place):
        return [p for p in place if p.level == 0 and p.role == 'floor' and "TRI" in p.pid]

    def test_ring_accuracy_sets_piece_count(self):
        self.s.family = 'C'
        self.s.shape, self.s.diameter = 'ROUND', 6
        self.s.ceiling = False
        run = [(math.cos(a / 64 * 2 * math.pi) * 10, math.sin(a / 64 * 2 * math.pi) * 10) for a in range(65)]
        n1 = len(self.br._strip(run, True, 2.669, 1.0))
        n2 = len(self.br._strip(run, True, 2.669, 2.0))
        n05 = len(self.br._strip(run, True, 2.669, 0.5))
        self.assertGreater(n2, n1)
        self.assertLess(n05, n1)
        # the whole plan still covers the floor at every accuracy
        for acc in (0.5, 1.0, 2.0):
            self.s.ring_accuracy = acc
            _places, info = self.plan()
            self.assertLess(info["gap"], (0.015 if acc < 1 else 0.01) * info["area"], acc)

    def test_match_walls_one_triangle_per_wall_piece(self):
        self.s.family = 'C'
        self.s.shape, self.s.diameter = 'ROUND', 6
        self.s.ceiling = False
        self.s.ring_match_walls = True
        for overlap in (0.0, 0.8):
            self.s.wall_overlap = overlap
            p = self.br.grid_pitch(self.s, bpy.context.scene)
            half_w = self.br.part_width(self.s.half_wall_part, bpy.context.scene)
            loop = self.br.circle_loop(0, 0, self.s.diameter * p / 2)
            slots, _poly, curves, _st = self.br.loop_walls(loop, p, half_w, overlap, True)
            run, closed, pts = curves[0]
            strip = self.br._strip(run, closed, 2.669, 1.0, pts)
            # one up-triangle per wall chord (+ one point-out triangle per joint on a closed loop)
            self.assertEqual(len(strip), 2 * len(slots))
            for (cx, cy, _a), sl in zip(strip[:len(slots)], slots):
                self.assertLess(math.hypot(cx - sl.x, cy - sl.y), 1.0)
            _places, info = self.plan()
            self.assertLess(info["gap"], 0.01 * info["area"])

    def test_round_full_ring_sits_above_squares(self):
        self.s.ring_scale = 1.0          # 0.11.13: Ring Scale defaults to 1.2; these check the plain ring
        # follow-up 2026-11-21: the whole border of alternating triangles, 1 cm above the squares
        self.s.family = 'C'
        self.s.shape = 'ROUND'
        self.s.ceiling = False
        for dia in (4, 6, 8):
            self.s.diameter = dia
            places, info = self.plan()
            fl = [p for p in places if p.level == 0]
            ring = [p for p in fl if p.tile in ('tri', 'tri_small')]
            self.assertEqual(len(ring), 2 * len(info["slots"]), dia)        # nothing skipped
            self.assertTrue(all(p.game.translation.y >= 0.01 - 1e-6 for p in ring))
            self.assertGreater(sum(abs(p.game.translation.y - 0.01) < 1e-6 for p in ring), len(ring) // 4)
            self.assertLess(info["gap"], 0.01 * info["area"])

    # --------------------------------------------------------------- fewest parts
    def test_fewest_parts_tiles_up_to_one_and_a_half(self):
        P = 5.3379
        sc = bpy.context.scene
        self.s.family = 'C'
        self.s.shape = 'OUTLINE'
        self.s.walls = self.s.ceiling = False
        for w, d, most in ((2.5, 1.5, 5), (1.5, 1.5, 1), (3.5, 2.5, 11)):
            me = bpy.data.meshes.new("R")
            me.from_pydata([(0, 0, 0), (w * P, 0, 0), (w * P, d * P, 0), (0, d * P, 0)], [], [(0, 1, 2, 3)])
            ob = bpy.data.objects.new("R", me)
            sc.collection.objects.link(ob)
            self.s.outline = ob
            self.s.fewest_parts = False
            plain = [p for p in self.plan()[0] if p.level == 0]
            self.assertLessEqual(max(p.game.to_scale().x * self.br.part_width(p.pid, sc) for p in plain),
                                 P * 1.001)
            self.s.fewest_parts = True
            places, info = self.plan()
            fl = [p for p in places if p.level == 0]
            self.assertLessEqual(len(fl), most, (w, d))
            self.assertLess(len(fl), len(plain))
            sizes = [p.game.to_scale().x * self.br.part_width(p.pid, sc) / P for p in fl]
            self.assertTrue(any(abs(v - 1.5) < 1e-3 for v in sizes), sizes)     # a tile grown to 1.5x
            for v in sizes:                                  # merges are whole tiles; others at most 1.5x
                self.assertTrue(v <= 1.5 + 1e-3 or abs(v - round(v)) < 1e-3, v)
            self.assertEqual(info["gap"], 0.0)

    # --------------------------------------------------------------- previews
    def test_wall_previews_drawn_on_top_while_editing(self):
        calls = []
        core = self.br.core
        orig = core.draw_tris, core.draw_lines, self.br._active, self.br.target_room
        try:
            core.draw_tris = lambda pts, colour, depth=True: calls.append(("t", colour[:3], depth))
            core.draw_lines = lambda pts, colour, width=2.0, depth=True: calls.append(("l", colour[:3], depth))
            self.br._active = lambda ctx: self.s
            self.s.family = 'C'
            self.br.target_room = lambda ctx: None
            self.br.draw_preview()
            wall = self.br.ROLE_COLOURS['wall']
            self.assertTrue(all(c[2] for c in calls if c[1] == wall))       # new room: depth on
            calls.clear()
            room = bpy.data.objects.new("room", None)
            self.br.target_room = lambda ctx: room
            self.br.draw_preview()
            self.assertTrue([c for c in calls if c[1] == wall])
            self.assertFalse(any(c[2] for c in calls if c[1] == wall))      # editing: on top
            floor = self.br.ROLE_COLOURS['floor']
            self.assertTrue(all(c[2] for c in calls if c[1] == floor))      # floors keep depth
        finally:
            core.draw_tris, core.draw_lines, self.br._active, self.br.target_room = orig

    # --------------------------------------------------------------- balance scale
    def test_balance_scale_ignores_cables(self):
        objs = []
        for name, pid, scale, props in (("cable", "U_POWERLINE", (1, 1, 12), {}),
                                        ("pipe", "^U_PIPELINE", (1, 1, 3), {}),
                                        ("unnamed line", "", (1, 1, 9), {"start_control": "a",
                                                                         "end_control": "b"}),
                                        ("wall", "W_WALL", (1, 1, 3), {})):
            ob = bpy.data.objects.new(name, None)
            bpy.context.scene.collection.objects.link(ob)
            if pid:
                ob["ObjectID"] = pid
            for k, v in props.items():
                ob[k] = v
            ob.scale = scale
            objs.append(ob)
        self.assertEqual([self.bs.is_cable(o) for o in objs], [True, True, True, False])
        hits = self.bs.filter_objects(objs, 1.5)
        self.assertEqual([o.name for o, _s in hits], ["wall"])
        st = bpy.context.scene.ziggys_kitchen.balance_scale
        st.selected_only = False
        st.threshold = 1.5
        self.bs.run_filter(bpy.context)
        self.assertEqual([i.obj_name for i in st.results], ["wall"])


if __name__ == "__main__":
    unittest.main()
