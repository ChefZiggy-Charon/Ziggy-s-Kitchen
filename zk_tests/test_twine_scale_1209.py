"""Cooking Twine Scale section and live Roll Pipe (user, 2026-12-09).
- Scale field: shows the active cable's own X scale until a value is typed for it; another active cable brings its
  own back; teleport cables / no cable never raise
- Scale Selected: X and Y set equal (also where they differed), Z (length) untouched, teleport cables left alone and
  reported, nothing to scale = cancelled
- thickness kept by Subdivide, Split, the Sieve's split, Repair, Update Cable Looks, a roll; a NEW cable made from a
  thick one is normal thickness
- panel offers Scale Selected
- Roll Pipe live: wheel steps by the Roll field, Esc puts every pipe back, Enter / click / right-click keeps, a
  modifier or the sidebar passes the wheel through, the execute path (scripts, redo) is unchanged
Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen)."""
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
    from ziggys_kitchen import cable_rig as CR  # noqa: E402
    from ziggys_kitchen import cooking_twine as CT  # noqa: E402
    from ziggys_kitchen import sieve as SV  # noqa: E402
    import test_twine_p5_1207 as P  # noqa: E402
except Exception:
    zk = None

if zk is None:
    raise unittest.SkipTest("add-on not importable")


def thick(line, v=2.0):
    CR.set_thickness(line, v)
    P.update()


def xy(line):
    P.update()
    return round(line.scale[0], 5), round(line.scale[1], 5)


class Ctx:
    """bpy.context with a 3D view area, as a panel button's invoke has."""
    def __init__(self):
        region = types.SimpleNamespace(type='WINDOW', x=0, y=0, width=1600, height=900)
        self.area = types.SimpleNamespace(type='VIEW_3D', regions=[region], tag_redraw=lambda: None)
        self.window_manager = types.SimpleNamespace(modal_handler_add=lambda op: True)

    def __getattr__(self, name):
        return getattr(bpy.context, name)


def fake_roll():
    ns = {}
    for cls in (CT._RunModal, CT.ZK_OT_twine_roll):
        ns.update({k: v for k, v in vars(cls).items() if not k.startswith("__") and k not in ("bl_rna", "poll")
                   and (callable(v) or k.startswith("_h") or k == "area")})
    f = type("Fake", (), ns)()
    f.said = []
    f.angle = 90.0
    f.report = lambda kind, msg: f.said.append(msg)
    return f


def ev(kind, value='PRESS', x=400, y=300, **k):
    return types.SimpleNamespace(type=kind, value=value, alt=k.get("alt", False), ctrl=k.get("ctrl", False),
                                 shift=k.get("shift", False), oskey=False, mouse_x=x, mouse_y=y)


class Scale(unittest.TestCase):
    setUpClass = classmethod(P.P5.setUpClass.__func__)
    tearDownClass = classmethod(P.P5.tearDownClass.__func__)
    setUp = P.P5.setUp
    assertVec = P.P5.assertVec
    loose = P.P5.loose
    repair = P.P5.repair

    def settings(self):
        return bpy.context.scene.ziggys_kitchen.cooking_twine

    # ---------------------------------------------------------------- the field
    def test_field_follows_the_active_cable_until_typed(self):
        a, _s, _e = P.cable((0, 0, 0), (4, 0, 0), "U_POWERLINE")
        b, _s2, _e2 = P.cable((0, 2, 0), (4, 2, 0), "U_POWERLINE")
        thick(a, 2.5)
        s = self.settings()
        P.pick(a)
        self.assertAlmostEqual(s.cable_scale, 2.5, places=4)
        P.pick(b)
        self.assertAlmostEqual(s.cable_scale, 1.0, places=4)
        s.cable_scale = 4.0                                   # typed for b
        self.assertAlmostEqual(s.cable_scale, 4.0, places=4)
        P.pick(a)                                             # another cable: its own thickness again
        self.assertAlmostEqual(s.cable_scale, 2.5, places=4)
        P.pick(b)
        self.assertAlmostEqual(s.cable_scale, 4.0, places=4)

    def test_field_without_a_cable_or_on_a_teleport_cable(self):
        s = self.settings()
        self.assertAlmostEqual(s.cable_scale, 1.0, places=4)  # nothing active
        t, _a, _b = P.cable((0, 0, 0), (4, 0, 0), "U_PORTALLINE")
        P.pick(t)
        self.assertAlmostEqual(s.cable_scale, 1.0, places=4)
        s.cable_scale = 3.0
        self.assertAlmostEqual(s.cable_scale, 3.0, places=4)

    # ---------------------------------------------------------------- Scale Selected
    def test_scale_selected_sets_x_and_y_equal_and_leaves_z(self):
        a, _s, _e = P.cable((0, 0, 0), (6, 0, 0), "U_POWERLINE")
        b, _s2, _e2 = P.cable((0, 2, 0), (3, 6, 0), "U_BYTEBEATLINE")
        c, _s3, _e3 = P.cable((0, 4, 0), (4, 4, 2), "U_PIPELINE")
        a.scale[0], a.scale[1] = 1.5, 0.5                     # differing X / Y
        P.update()
        before = {o.name: CR.line_length(o) for o in (a, b, c)}
        P.pick(a, b, c)
        self.assertEqual(bpy.ops.object.zk_twine_scale(value=2.25), {'FINISHED'})
        for o in (a, b, c):
            self.assertEqual(xy(o), (2.25, 2.25), o.name)
            self.assertAlmostEqual(CR.line_length(o), before[o.name], places=4)
        self.assertAlmostEqual(a.scale[2], before[a.name], places=4)

    def test_teleport_cables_are_left_alone_and_reported(self):
        a, _s, _e = P.cable((0, 0, 0), (6, 0, 0), "U_POWERLINE")
        t, _s2, _e2 = P.cable((0, 2, 0), (6, 2, 0), "U_PORTALLINE")
        P.pick(a, t)
        self.assertEqual(bpy.ops.object.zk_twine_scale(value=3.0), {'FINISHED'})
        self.assertEqual(xy(a), (3.0, 3.0))
        self.assertEqual(xy(t), (1.0, 1.0))
        P.pick(t)
        self.assertEqual(bpy.ops.object.zk_twine_scale(value=3.0), {'CANCELLED'})
        self.assertEqual(xy(t), (1.0, 1.0))

    def test_nothing_selected_is_cancelled(self):
        P.pick(P.device("D"))
        self.assertEqual(bpy.ops.object.zk_twine_scale(value=2.0), {'CANCELLED'})

    def test_a_selected_end_control_scales_its_cable(self):
        a, s, _e = P.cable((0, 0, 0), (6, 0, 0), "U_POWERLINE")
        P.pick(s)
        self.assertEqual(bpy.ops.object.zk_twine_scale(value=2.0), {'FINISHED'})
        self.assertEqual(xy(a), (2.0, 2.0))

    # ---------------------------------------------------------------- thickness survives
    def test_subdivide_split_keep_thickness(self):
        a, _s, _e = P.cable((0, 0, 0), (8, 0, 0), "U_POWERLINE")
        thick(a, 2.0)
        new, _m = CR.divide(bpy.context.scene, a)
        self.assertEqual(xy(new), (2.0, 2.0))
        self.assertEqual(xy(a), (2.0, 2.0))
        new2, _m1, _m2 = CR.split(bpy.context.scene, a)
        self.assertEqual(xy(new2), (2.0, 2.0))

    def test_subdivide_operator_keeps_thickness(self):
        a, _s, _e = P.cable((0, 0, 0), (8, 0, 0), "U_PIPELINE")
        thick(a, 1.8)
        P.pick(a)
        self.assertEqual(bpy.ops.object.zk_twine_subdivide(), {'FINISHED'})
        pipes = [o for o in bpy.context.scene.objects if o.get("ObjectID") == "U_PIPELINE"]
        self.assertEqual(len(pipes), 2)
        for o in pipes:
            self.assertEqual(xy(o), (1.8, 1.8))

    def test_sieve_split_keeps_thickness(self):
        a, _s, _e = P.cable((0, 0, 0), (9, 3, 1), "U_PIPELINE")
        thick(a, 2.0)
        L = CR.line_length(a)
        new = SV.split_line(bpy.context.scene, a, 3)
        for o in [a] + new:
            self.assertEqual(xy(o), (2.0, 2.0))
            self.assertAlmostEqual(CR.line_length(o), L / 3, places=3)

    def test_refresh_repair_and_roll_keep_thickness(self):
        a, b, line, s, e = self.loose()
        thick(line, 2.0)
        CR.refresh_all(force=True)
        self.assertEqual(xy(line), (2.0, 2.0))
        self.repair(line)
        self.assertEqual(xy(line), (2.0, 2.0))
        P.pick(line)
        bpy.ops.object.zk_twine_roll(angle=30)
        self.assertEqual(xy(line), (2.0, 2.0))
        bpy.ops.object.zk_twine_refresh()
        self.assertEqual(xy(line), (2.0, 2.0))

    def test_a_new_cable_is_normal_thickness_even_from_a_thick_one(self):
        a, _s, _e = P.cable((0, 0, 0), (4, 0, 0), "U_POWERLINE")
        thick(a, 3.0)
        new, _s2, _e2 = CR.connect(bpy.context.scene, "U_POWERLINE", Vector((0, 3, 0)), Vector((4, 3, 0)), like=a)
        self.assertEqual(xy(new), (1.0, 1.0))
        self.assertEqual(xy(a), (3.0, 3.0))
        lines, _c = CR.connect_segments(bpy.context.scene, "U_POWERLINE", Vector((0, 6, 0)), Vector((12, 6, 0)),
                                        5.0, like=a)
        self.assertEqual(len(lines), 3)
        for o in lines:
            self.assertEqual(xy(o), (1.0, 1.0))

    def test_thickness_does_not_change_exported_length(self):
        a, _s, _e = P.cable((0, 0, 0), (6, 0, 0), "U_POWERLINE")
        z0 = CR.exporter_vectors(a)[2]
        thick(a, 2.0)
        self.assertLess((CR.exporter_vectors(a)[2] - z0).length, 1e-4)

    # ---------------------------------------------------------------- the panel
    def test_the_panel_offers_scale_selected_and_warns_about_unequal_xy(self):
        a, _s, _e = P.cable((0, 0, 0), (4, 0, 0), "U_POWERLINE")
        a.scale[0], a.scale[1] = 1.0, 2.0
        P.pick(a)
        ops, labels, props = [], [], []

        class Layout:
            enabled = True

            def column(self, **k):
                return self
            row = column

            def prop(self, data, name, **k):
                props.append(name)

            def operator(self, name, **k):
                ops.append(name)
                return types.SimpleNamespace()

            def label(self, **k):
                labels.append(k.get("text", ""))
        CT.draw(Layout(), bpy.context)
        self.assertIn("object.zk_twine_scale", ops)
        self.assertIn("cable_scale", props)
        self.assertTrue(any("Scale Selected makes them equal" in t for t in labels), labels)

    # ---------------------------------------------------------------- Roll Pipe live
    def pipes(self, n=2, roll=0.0):
        out = []
        for i in range(n):
            line, _s, _e = P.cable((0, i * 2, 0), (6, i * 2 + 1, 1), "U_PIPELINE")
            if roll:
                CR.set_roll(line, roll)
            out.append(line)
        P.update()
        return out

    def start(self, *pipes, step=10.0):
        P.pick(*pipes)
        self.settings().roll_angle = step
        f = fake_roll()
        self.assertEqual(f.invoke(Ctx(), ev('LEFTMOUSE')), {'RUNNING_MODAL'})
        return f

    def test_wheel_rolls_by_the_roll_field_and_esc_puts_everything_back(self):
        pipes = self.pipes(2, 30.0)
        ends = [P.axes(p)[0] for p in pipes]
        f = self.start(*pipes, step=10.0)
        for kind in ('WHEELUPMOUSE', 'WHEELUPMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'):
            self.assertEqual(f.modal(Ctx(), ev(kind)), {'RUNNING_MODAL'})
        for p in pipes:
            self.assertAlmostEqual(CR.get_roll(p), 50.0, places=3)
        self.assertEqual(f.modal(Ctx(), ev('ESC')), {'CANCELLED'})
        for p, o in zip(pipes, ends):
            self.assertAlmostEqual(CR.get_roll(p), 30.0, places=3)
            self.assertLess((P.axes(p)[0] - o).length, 1e-5)
        self.assertIsNone(f._hud)

    def test_enter_keeps_and_sets_the_redo_angle(self):
        pipes = self.pipes(2)
        f = self.start(*pipes, step=15.0)
        for _ in range(4):
            f.modal(Ctx(), ev('WHEELUPMOUSE'))
        self.assertEqual(f.modal(Ctx(), ev('RET')), {'FINISHED'})
        for p in pipes:
            self.assertAlmostEqual(CR.get_roll(p), 60.0, places=3)
        self.assertAlmostEqual(f.angle, 60.0, places=4)
        self.assertIsNone(f._hud)

    def test_wheel_down_rolls_the_other_way_and_a_full_turn_is_no_change(self):
        pipes = self.pipes(1)
        f = self.start(*pipes, step=90.0)
        for _ in range(4):
            f.modal(Ctx(), ev('WHEELUPMOUSE'))
        self.assertEqual(f.modal(Ctx(), ev('RET')), {'CANCELLED'})          # 360: nothing changed
        self.assertAlmostEqual(CR.get_roll(pipes[0]), 0.0, places=3)
        f = self.start(*pipes, step=20.0)
        f.modal(Ctx(), ev('WHEELDOWNMOUSE'))
        f.modal(Ctx(), ev('RET'))
        self.assertAlmostEqual(CR.get_roll(pipes[0]), -20.0, places=3)

    def test_a_click_keeps_on_release_and_a_click_on_the_sidebar_is_not_ours(self):
        pipes = self.pipes(1)
        f = self.start(*pipes, step=10.0)
        f.modal(Ctx(), ev('WHEELUPMOUSE'))
        self.assertEqual(f.modal(Ctx(), ev('LEFTMOUSE', x=-50)), {'PASS_THROUGH'})
        self.assertEqual(f.modal(Ctx(), ev('LEFTMOUSE', 'PRESS')), {'RUNNING_MODAL'})
        self.assertIsNotNone(f._hud)                                        # still running until the release
        self.assertEqual(f.modal(Ctx(), ev('LEFTMOUSE', 'RELEASE')), {'FINISHED'})
        self.assertAlmostEqual(CR.get_roll(pipes[0]), 10.0, places=3)

    def test_right_click_keeps_on_release(self):
        pipes = self.pipes(1)
        f = self.start(*pipes, step=10.0)
        f.modal(Ctx(), ev('WHEELUPMOUSE'))
        self.assertEqual(f.modal(Ctx(), ev('RIGHTMOUSE', 'PRESS')), {'RUNNING_MODAL'})
        self.assertEqual(f.modal(Ctx(), ev('RIGHTMOUSE', 'RELEASE')), {'FINISHED'})
        self.assertAlmostEqual(CR.get_roll(pipes[0]), 10.0, places=3)

    def test_a_modifier_zooms_and_the_sidebar_passes_the_wheel_through(self):
        # 2026-12-10: Blender zooms on the plain wheel only, so a modifier + wheel zooms here (wheel_zoom)
        from ziggys_kitchen import cooking_twine as twine
        zooms, old = [], twine.wheel_zoom
        twine.wheel_zoom = lambda modal, context, event: zooms.append(event.type)
        pipes = self.pipes(1)
        f = self.start(*pipes, step=10.0)
        try:
            self.assertEqual(f.modal(Ctx(), ev('WHEELUPMOUSE', ctrl=True)), {'RUNNING_MODAL'})
            self.assertEqual(f.modal(Ctx(), ev('WHEELUPMOUSE', shift=True)), {'RUNNING_MODAL'})
            self.assertEqual(f.modal(Ctx(), ev('WHEELDOWNMOUSE', alt=True)), {'RUNNING_MODAL'})
            self.assertEqual(zooms, ['WHEELUPMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'])
        finally:
            twine.wheel_zoom = old
        self.assertEqual(f.modal(Ctx(), ev('WHEELUPMOUSE', x=-50)), {'PASS_THROUGH'})
        self.assertEqual(f.modal(Ctx(), ev('MOUSEMOVE')), {'PASS_THROUGH'})
        self.assertAlmostEqual(CR.get_roll(pipes[0]), 0.0, places=3)
        self.assertEqual(f.modal(Ctx(), ev('DEL')), {'RUNNING_MODAL'})      # no deleting under a running roll
        f.modal(Ctx(), ev('ESC'))

    def test_invoke_without_pipes_is_cancelled_and_leaves_no_handler(self):
        a, _s, _e = P.cable((0, 0, 0), (4, 0, 0), "U_POWERLINE")
        P.pick(a)
        f = fake_roll()
        self.assertEqual(f.invoke(Ctx(), ev('LEFTMOUSE')), {'CANCELLED'})
        self.assertIsNone(f._hud)

    def test_blender_ending_the_modal_removes_the_hud(self):
        pipes = self.pipes(1)
        f = self.start(*pipes)
        self.assertIsNotNone(f._hud)
        self.assertIsNotNone(f._hud.handle)
        f.cancel(Ctx())
        self.assertIsNone(f._hud)

    def test_a_pipe_without_the_wheel_keeps_the_old_execute_path(self):
        pipes = self.pipes(1)
        P.pick(*pipes)
        self.assertEqual(bpy.ops.object.zk_twine_roll(angle=45), {'FINISHED'})
        self.assertAlmostEqual(CR.get_roll(pipes[0]), 45.0, places=3)

    def test_roll_modal_is_the_only_new_modal_and_adds_no_handler_of_its_own(self):
        import inspect
        src = inspect.getsource(CT.ZK_OT_twine_roll)
        for word in ("depsgraph", "timer", "keymap", "draw_handler_add", "app.handlers"):
            self.assertNotIn(word, src, word)

