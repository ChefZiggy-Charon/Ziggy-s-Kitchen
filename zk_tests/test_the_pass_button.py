"""The Pass floating Order Up! button (held 2026-11-17): lower-right corner of the
clear viewport, shown with a target + heads-up on, hidden while the Kitchen
Window D-pad is up; opacity setting (75 % default).

Skipped without bpy. ZK_ADDON=<folder> tests another copy (default: the add-on).
"""
import importlib
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

try:
    import bpy  # noqa: F401
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class PassButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.tp = sys.modules[f"{ADDON.name}.the_pass"]
        cls.kw = sys.modules[f"{ADDON.name}.kitchen_window"]

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def _ctx(self, width=1200, height=800, overlap=True, sidebar=300, toolbar=50):
        prefs = NS(system=NS(ui_scale=1.0, use_region_overlap=overlap))
        region = NS(width=width, height=height, x=0, y=0, type='WINDOW')
        regions = [region,
                   NS(type='UI', x=width - sidebar, y=0, width=sidebar, height=height),
                   NS(type='TOOLS', x=0, y=0, width=toolbar, height=height)]
        return NS(preferences=prefs, area=NS(regions=regions)), region

    def test_registered(self):
        self.assertIs(bpy.types.GizmoGroup.bl_rna_get_subclass_py("ZK_GGT_order_up"), self.tp.ZK_GGT_order_up)
        self.assertIs(bpy.types.Gizmo.bl_rna_get_subclass_py("ZK_GT_order_up"), self.tp.ZK_GT_order_up)
        self.assertEqual(self.tp.ZK_GGT_order_up.bl_space_type, 'VIEW_3D')

    def test_opacity_default(self):
        s = bpy.context.scene.ziggys_kitchen.the_pass
        self.assertAlmostEqual(s.button_opacity, 0.75)

    def test_rect_follows_sidebar(self):
        tp = self.tp
        ctx, region = self._ctx(sidebar=300)
        x, y, w, h = tp.button_rect(ctx, region)
        self.assertEqual((w, h), (tp.BUTTON_W, tp.BUTTON_H))
        self.assertAlmostEqual(x + w, 1200 - 300 - tp.BUTTON_MARGIN)   # left of the N sidebar
        self.assertAlmostEqual(y, tp.BUTTON_MARGIN)                    # bottom
        ctx, region = self._ctx(sidebar=1)                             # sidebar closed (N)
        x, _y, w, _h = tp.button_rect(ctx, region)
        self.assertAlmostEqual(x + w, 1200 - tp.BUTTON_MARGIN)
        ctx, region = self._ctx(overlap=False, width=900)              # no overlap: region excludes it
        x, _y, w, _h = tp.button_rect(ctx, region)
        self.assertAlmostEqual(x + w, 900 - tp.BUTTON_MARGIN)
        ctx, region = self._ctx(sidebar=300)
        ctx.preferences.system.ui_scale = 2.0
        x, y, w, h = tp.button_rect(ctx, region)
        self.assertEqual((w, h), (2 * tp.BUTTON_W, 2 * tp.BUTTON_H))

    def test_show_rules(self):
        tp = self.tp
        s = bpy.context.scene.ziggys_kitchen.the_pass
        old = tp.has_target, tp._dpad_up
        try:
            tp.has_target = lambda s: True
            tp._dpad_up = lambda c: False
            s.show_hud = True
            self.assertTrue(tp.show_button(bpy.context))
            s.show_hud = False
            self.assertFalse(tp.show_button(bpy.context))              # follows the heads-up toggle
            s.show_hud = True
            tp._dpad_up = lambda c: True
            self.assertFalse(tp.show_button(bpy.context))              # D-pad's corner
            tp._dpad_up = lambda c: False
            tp.has_target = lambda s: False
            self.assertFalse(tp.show_button(bpy.context))              # nothing to push to
        finally:
            tp.has_target, tp._dpad_up = old

    def test_dpad_up_reads_kitchen_window(self):
        tp, kw = self.tp, self.kw
        old = kw.is_open
        try:
            kw.is_open = lambda c: False
            self.assertFalse(tp._dpad_up(bpy.context))
            kw.is_open = lambda c: True
            kw._settings(bpy.context).show_dpad = True
            self.assertTrue(tp._dpad_up(bpy.context))
            kw._settings(bpy.context).show_dpad = False
            self.assertFalse(tp._dpad_up(bpy.context))
        finally:
            kw.is_open = old

    def test_hit_test(self):
        tp = self.tp
        ctx, region = self._ctx()
        x, y, w, h = tp.button_rect(ctx, region)
        gz = NS(_rect=lambda c: (x, y, w, h))
        self.assertEqual(tp.ZK_GT_order_up.test_select(gz, ctx, (x + 5, y + 5)), 0)
        self.assertEqual(tp.ZK_GT_order_up.test_select(gz, ctx, (x - 5, y + 5)), -1)
        self.assertEqual(tp.ZK_GT_order_up.test_select(gz, ctx, (x + 5, y + h + 1)), -1)

    def test_draw_opacity_and_hover(self):
        """Draw with blf and the GPU stubbed (headless Blender has no GPU)."""
        import types
        tp = self.tp
        fake = types.ModuleType("blf")
        fake.size = fake.color = fake.position = fake.draw = lambda *a: None
        fake.dimensions = lambda f, t: (len(t) * 7.0, 10.0)
        saved = sys.modules.get("blf"), tp._draw_2d, tp.lz4_module, tp._hidden_soon
        calls = []
        sys.modules["blf"] = fake
        tp._draw_2d = lambda tris, colour: calls.append(colour)
        tp.lz4_module = lambda: object()
        tp._hidden_soon = lambda c: 3
        s = bpy.context.scene.ziggys_kitchen.the_pass
        s.include_hidden = False
        try:
            ctx = NS(preferences=NS(system=NS(ui_scale=1.0, use_region_overlap=False)),
                     region=NS(width=1000, height=700), area=None, scene=bpy.context.scene)
            for hl in (False, True):
                tp.ZK_GT_order_up.draw(NS(is_highlight=hl, _rect=lambda c: tp.button_rect(c, c.region)), ctx)
        finally:
            if saved[0] is None:
                sys.modules.pop("blf", None)
            else:
                sys.modules["blf"] = saved[0]
            tp._draw_2d, tp.lz4_module, tp._hidden_soon = saved[1:]
        self.assertEqual(len(calls), 6)                     # edge, button, red badge; twice
        self.assertAlmostEqual(calls[1][3], 0.75)           # 75 % at rest
        self.assertAlmostEqual(calls[4][3], 1.0)            # solid under the mouse
        self.assertGreater(calls[2][0], 0.8)                # red badge for hidden parts

    def test_click_waits_for_release(self):
        """The gizmo fires on press; Order Up! (and its rename dialog) must only
        run on release, inside the button, or the release confirms the dialog."""
        tp = self.tp
        self.assertEqual(tp.ZK_GGT_order_up.setup.__code__.co_names.count("ZK_OT_pass_button"), 1)
        ctx, region = self._ctx()
        x, y, w, h = tp.button_rect(ctx, region)
        ctx.region = region
        ctx.window_manager = NS(modal_handler_add=lambda op: None)
        pushed = []
        saved = tp._run_push
        tp._run_push = lambda: pushed.append(1)
        cls = tp.ZK_OT_pass_button
        me = NS()
        me._push = lambda c, e: cls._push(me, c, e)
        op = NS(invoke=lambda _s, c, e: cls.invoke(me, c, e), modal=lambda _s, c, e: cls.modal(me, c, e))
        ev = lambda t, v, mx=x + 5, my=y + 5: NS(type=t, value=v, mouse_region_x=mx, mouse_region_y=my)
        try:
            self.assertEqual(op.invoke(op, ctx, ev('LEFTMOUSE', 'PRESS')), {'RUNNING_MODAL'})
            self.assertEqual(pushed, [])                                 # nothing on press
            self.assertEqual(op.modal(op, ctx, ev('MOUSEMOVE', 'NOTHING')), {'RUNNING_MODAL'})
            self.assertEqual(op.modal(op, ctx, ev('LEFTMOUSE', 'RELEASE')), {'FINISHED'})
            self.assertEqual(pushed, [1])                                # pushed on release
            op.invoke(op, ctx, ev('LEFTMOUSE', 'PRESS'))
            self.assertEqual(op.modal(op, ctx, ev('LEFTMOUSE', 'RELEASE', x - 50, y + 5)), {'CANCELLED'})
            self.assertEqual(pushed, [1])                                # released off the button
            op.invoke(op, ctx, ev('LEFTMOUSE', 'PRESS'))
            self.assertEqual(op.modal(op, ctx, ev('ESC', 'PRESS')), {'CANCELLED'})
            self.assertEqual(pushed, [1])
        finally:
            tp._run_push = saved

    def test_pill_shape(self):
        tris = self.tp._pill(10, 20, 100, 30)
        self.assertEqual(len(tris) % 3, 0)
        xs, ys = [p[0] for p in tris], [p[1] for p in tris]
        self.assertAlmostEqual(min(xs), 10)
        self.assertAlmostEqual(max(xs), 110)
        self.assertAlmostEqual(min(ys), 20)
        self.assertAlmostEqual(max(ys), 50)


if __name__ == "__main__":
    unittest.main()
