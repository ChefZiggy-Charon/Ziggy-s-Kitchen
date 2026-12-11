"""Cooking Twine feedback on 0.12.24 (user, 2026-12-09): the mouse wheel rolls Draw Chain's preview by Blender's
major Rotation Increment, Roll Pipe's angle follows that increment until typed, the alarm at the mouse (over 10 m, a
plan Draw Chain cannot build), Show Sockets / Snap Offer removed, Connect Selected chains with Teleport Chain on (the
separate button is gone), casings do not alternate with Staggered nodes, Use as Casing no longer asks for a closed
casing. Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen)."""
import inspect
import math
import os
import sys
import types
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import cooking_twine as CT  # noqa: E402
    from ziggys_kitchen import dpad  # noqa: E402
    from ziggys_kitchen import twine_casing as TC  # noqa: E402
    import test_twine_chain_1204 as T  # noqa: E402
    import test_twine_chain_draw_1204 as D  # noqa: E402
    import test_twine_casing_1207 as C  # noqa: E402
except Exception:
    zk = None

if zk is None:
    raise unittest.SkipTest("add-on not importable")


def wheel(kind, **k):
    return types.SimpleNamespace(type=kind, value='PRESS', alt=k.get("alt", False), ctrl=k.get("ctrl", False),
                                 shift=k.get("shift", False), oskey=False, mouse_x=k.get("x", 400),
                                 mouse_y=k.get("y", 300))


class Steps(T.Base):
    def test_snap_step_is_the_major_rotation_increment(self):
        ts = self.sc.tool_settings
        ts.snap_angle_increment_3d = math.radians(7.5)
        self.assertAlmostEqual(CT.snap_step(self.sc), 7.5, places=4)

    def test_roll_angle_follows_the_increment_until_typed(self):
        ts = self.sc.tool_settings
        ts.snap_angle_increment_3d = math.radians(5.0)
        self.assertAlmostEqual(self.s.roll_angle, 5.0, places=4)
        ts.snap_angle_increment_3d = math.radians(22.5)
        self.assertAlmostEqual(self.s.roll_angle, 22.5, places=4)
        self.s.roll_angle = 40.0
        ts.snap_angle_increment_3d = math.radians(5.0)
        self.assertAlmostEqual(self.s.roll_angle, 40.0, places=4)


class Wheel(D.Tool):
    def setUp(self):
        super().setUp()
        region = types.SimpleNamespace(type='WINDOW', x=0, y=0, width=1600, height=900)
        self.f.area = types.SimpleNamespace(regions=[region], tag_redraw=lambda: None)
        self.sc.tool_settings.snap_angle_increment_3d = math.radians(5.0)

    def test_the_wheel_rolls_aligned_nodes_by_the_increment(self):
        self.s.tele_align = True
        self.add((0, 0, 0), "T0")
        self.add((40, 0, 0))
        self.assertEqual(self.f.modal(bpy.context, wheel('WHEELUPMOUSE')), {'RUNNING_MODAL'})
        self.assertAlmostEqual(self.f.roll, 5.0, places=4)
        self.f.modal(bpy.context, wheel('WHEELDOWNMOUSE'))
        self.f.modal(bpy.context, wheel('WHEELDOWNMOUSE'))
        self.assertAlmostEqual(self.f.roll, -5.0, places=4)

    def test_a_modifier_upright_nodes_or_outside_the_view_still_zoom(self):
        # 2026-12-10: Blender zooms on the plain wheel only, so a modifier + wheel zooms here (wheel_zoom)
        zooms, old = [], CT.wheel_zoom
        CT.wheel_zoom = lambda modal, context, event: zooms.append((event.type, event.ctrl, event.shift, event.alt))
        try:
            self.s.tele_align = True
            for mods in ({"ctrl": True}, {"shift": True}, {"alt": True}):
                self.assertEqual(self.f.modal(bpy.context, wheel('WHEELUPMOUSE', **mods)), {'RUNNING_MODAL'})
            self.assertEqual(len(zooms), 3)
            self.assertEqual(self.f.modal(bpy.context, wheel('WHEELUPMOUSE', x=-50)), {'PASS_THROUGH'})
            self.s.tele_align = False                            # upright nodes: a modifier still zooms here
            self.assertEqual(self.f.modal(bpy.context, wheel('WHEELDOWNMOUSE', ctrl=True)), {'RUNNING_MODAL'})
            self.assertEqual(len(zooms), 4)
        finally:
            CT.wheel_zoom = old
        self.s.tele_align = False
        self.assertEqual(self.f.modal(bpy.context, wheel('WHEELUPMOUSE')), {'PASS_THROUGH'})
        self.assertEqual(self.f.roll, 0.0)


class Alarm(D.Tool):
    def test_over_10_m_and_plan_errors_show_at_the_mouse(self):
        self.f._hud = CT.ChainHud(None)
        self.s.segment_length = 20.0
        self.add((0, 0, 0), "T0")
        self.add((15, 0, 0))
        self.assertIn("over 10 m", self.f._hud.alarm)
        self.s.segment_length = 2.0                              # the points are too close for nodes of this length
        self.f.clicks = self.f.clicks[:1]
        self.add((3.0, 0, 0))
        if self.f.error:
            self.assertTrue(self.f._hud.alarm)
            self.assertLessEqual(len(self.f._hud.alarm), 46)

    def test_short_text(self):
        self.assertEqual(CT.alarm_short("A cable would be 12.0 m: move the points apart"), "A cable would be 12.0 m")
        self.assertTrue(CT.alarm_short("x" * 80).endswith("…"))

    def test_the_alarm_draws_beside_the_mouse(self):
        calls = []
        old = dpad._fill, dpad._text
        dpad._fill = lambda tris, c: calls.append(("fill", c))
        dpad._text = lambda *a, **k: calls.append(("text", a[2]))
        try:
            h = CT.Hud(None, 'TELEPORT')
            h.paint_alarm(1.0)
            self.assertEqual(calls, [])                         # no alarm: nothing drawn
            h.alarm, h.mouse = "12.0 m: over 10 m", (100, 100)
            h.paint_alarm(1.0)
            self.assertIn(("text", "!"), calls)
            self.assertIn(("text", "12.0 m: over 10 m"), calls)
            self.assertTrue(any(k == "fill" and c[0] > 0.9 and c[1] < 0.2 for k, c in calls))   # red
        finally:
            dpad._fill, dpad._text = old


class Panel(T.Base):
    def test_show_sockets_and_snap_offer_are_gone(self):
        self.assertFalse(hasattr(self.s, "show_sockets"))
        self.assertFalse(hasattr(bpy.ops.view3d, "zk_twine_snap_offer") and
                         bpy.ops.view3d.zk_twine_snap_offer.idname() in
                         {c.bl_idname for c in CT.classes})
        self.assertNotIn("twine_snap", CT.__dict__)
        src = inspect.getsource(CT.draw)
        self.assertNotIn("show_sockets", src)
        self.assertNotIn("ZK_OT_twine_tele_chain", src)          # Connect Selected chains instead

    def test_connect_selected_chains_with_the_option_on(self):
        a, b = T.portal(self.sc, "T0", (0, 0, 0)), T.portal(self.sc, "T1", (25, 0, 0))
        self.s.line_type, self.s.tele_chain, self.s.segment_length = 'TELEPORT', True, 9.5
        T.pick(self.sc, a, b)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        self.assertGreater(len(T.teles(self.sc)), 1)


class Casings(C.Base):
    def test_casings_keep_one_way_round_with_staggered_nodes(self):
        self.set_example()
        tm = self.template()
        node, _r, height, shortest = CT.aligned_maker((1, 1, 1), C.SOCK, 'STAGGERED', 0.0, CT.NODE_GAP, 5.442)
        pts = [Vector((0, 0, 3)), Vector((60, 0, 3))]
        nodes, pieces = TC.plan_cased_run(pts, 10.0, node, height, shortest, tm, C.SOCK, stagger=True)
        self.assertGreater(len(nodes), 2)
        xs = {}
        for p in pieces:
            if p.node:
                xs.setdefault(p.node, (p.m.to_3x3() @ Vector((1, 0, 0))).normalized())
        ref = xs[1]
        for n, x in xs.items():
            self.assertGreater(x.dot(ref), 0.999, n)
        self.assert_clear(pieces, nodes)
        flips = [(nd[2] - nd[3]).normalized() for nd in nodes]   # the nodes themselves still alternate
        self.assertLess(flips[0].dot(flips[1]), -0.999)

    def test_one_open_piece_is_a_valid_casing(self):
        e, a, b, f = C.make_node(self.sc)
        parts = C.casing_on(self.sc, f, at=(-1.6,))
        self.assertEqual(self.use(e, *parts), {'FINISHED'})


if __name__ == "__main__":
    unittest.main()
