"""The Broom UI rework (held 2026-11-20): four collapsing sub-panels (Room, Room Shape,
Materials, Room Tools), Sweep in the panel header and as a floating
gizmo button (stacked above Order Up!, hidden while the D-pad is up).

Skipped without bpy. ZK_ADDON=<folder> tests another copy (default: the add-on).
"""
import importlib
import math
import os
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

try:
    import bpy  # noqa: F401
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))


class FakeLayout:
    """Records what a draw function puts in a layout; panel() opens or closes per `open_panels`."""
    def __init__(self, log=None, panels=None, open_panels=True):
        self.log = [] if log is None else log
        self.panels = [] if panels is None else panels
        self.open_panels = open_panels
        self.alert = False
        self.enabled = True
        self.scale_x = self.scale_y = 1.0

    def _child(self):
        return FakeLayout(self.log, self.panels, self.open_panels)

    def row(self, **_kw):
        return self._child()

    column = box = grid_flow = row

    def label(self, text="", icon='NONE'):
        self.log.append(("label", text, icon))

    def operator(self, idname, text="", **_kw):
        self.log.append(("operator", idname, text))
        return NS()

    def prop(self, data, name, text=None, **_kw):
        self.log.append(("prop", name, text))

    def prop_enum(self, data, name, value, **_kw):
        self.log.append(("prop_enum", name, value))

    def separator(self, **_kw):
        pass

    def panel(self, idname, default_closed=False):
        self.panels.append((idname, default_closed))
        return self._child(), (self._child() if self.open_panels else None)

    def panel_prop(self, data, prop):
        # 0.11.11: sub-panels are solo, their open state is a setting
        self.panels.append((prop, not getattr(data, prop)))
        return self._child(), (self._child() if self.open_panels else None)


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class BroomUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.br = sys.modules[f"{ADDON.name}.broom"]
        cls.tp = sys.modules[f"{ADDON.name}.the_pass"]
        cls.core = sys.modules[f"{ADDON.name}.core"]

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def setUp(self):
        self.s = bpy.context.scene.ziggys_kitchen.broom
        self.br.reset_settings(self.s)
        self.s.room = ""

    def _ctx(self, width=1200, height=800, sidebar=300, ui=1.0):
        prefs = NS(system=NS(ui_scale=ui, use_region_overlap=True))
        region = NS(width=width, height=height, x=0, y=0, type='WINDOW')
        regions = [region, NS(type='UI', x=width - sidebar, y=0, width=sidebar, height=height),
                   NS(type='TOOLS', x=0, y=0, width=50, height=height)]
        return NS(preferences=prefs, area=NS(regions=regions), region=region, scene=bpy.context.scene), region

    def _draw(self, open_panels=True):
        lay = FakeLayout(open_panels=open_panels)
        self.br.draw(lay, bpy.context)
        return lay

    # ---- panels ----
    def test_four_sub_panels_in_order(self):
        lay = self._draw()
        self.assertEqual([p[0] for p in lay.panels],
                         ["open_room", "open_materials", "open_shape", "open_options"])

    def test_collapsed_draws_nothing_inside(self):
        lay = self._draw(open_panels=False)
        self.assertEqual(len(lay.panels), 4)
        names = [e[1] for e in lay.log if e[0] == "label"]
        self.assertEqual(names, ["Room", "Materials", "Room Shape", "Room Tools"])
        self.assertFalse([e for e in lay.log if e[0] in ("operator", "prop")])

    def test_sweep_is_not_in_the_body(self):
        lay = self._draw()
        ops = [e[1] for e in lay.log if e[0] == "operator"]
        self.assertNotIn("object.zk_broom_build", ops)       # header + floating button only

    def _ops_props(self, fn, *args):
        lay = FakeLayout()
        fn(lay, *args)
        return ([e[1] for e in lay.log if e[0] == "operator"],
                [e[1] for e in lay.log if e[0] in ("prop", "prop_enum")])

    def test_room_panel_holds_room_functions_preview_and_report(self):
        ops, props = self._ops_props(self.br._draw_room_functions, self.s, None, bpy.context)
        self.assertIn("object.zk_broom_reset", ops)
        self.assertNotIn("preview", props)                   # 0.11.11: the eye is in the header
        self.s.preview, self.s.show_hud = True, True
        ops, _ = self._ops_props(self.br._draw_room_functions, self.s, None, bpy.context)
        self.assertIn("view3d.zk_broom_hud", ops)

    def test_room_panel_editing_shows_new_and_delete(self):
        empty = bpy.data.objects.new("Broom Room Test", None)
        empty[self.br.ROOM_PROP] = "{}"
        bpy.context.scene.collection.objects.link(empty)
        try:
            self.s.room = empty.name
            ops, _ = self._ops_props(self.br._draw_room_functions, self.s, empty, bpy.context)
            for want in ("object.zk_broom_new_room", "object.zk_broom_delete_room", "object.zk_broom_reset"):
                self.assertIn(want, ops)
        finally:
            bpy.data.objects.remove(empty)

    def test_shape_materials_options_contents(self):
        ops, props = self._ops_props(self.br._draw_shape, self.s)
        for p in ("shape", "size_x", "size_y", "storeys", "floor_ground", "ceiling", "walls", "floors_between"):
            self.assertIn(p, props)
        self.assertEqual(ops, [])
        ops, props = self._ops_props(self.br._draw_materials, self.s)
        self.assertIn("family", props)
        self.assertIn("floor_part", props)
        self.assertIn("wall_part", props)
        self.assertNotIn("floor_pattern", props)
        ops, props = self._ops_props(self.br._draw_options, self.s)
        for o in ("view3d.zk_broom_paint", "object.zk_broom_extra_add", "object.zk_broom_check"):
            self.assertIn(o, ops)
        for p in ("floor_pattern", "wall_style", "flip_walls", "fewest_parts"):
            self.assertIn(p if p != "floor_pattern" else "floor_pattern", props)

    def test_walls_off_hides_wall_options(self):
        self.s.walls = False
        ops, props = self._ops_props(self.br._draw_options, self.s)
        self.assertNotIn("view3d.zk_broom_paint", ops)
        self.assertNotIn("wall_style", props)

    # ---- header button ----
    def test_header_button_label(self):
        lay = FakeLayout()
        self.br.draw_header_buttons(lay, bpy.context)
        self.assertEqual(lay.log, [("prop", "preview", ""), ("operator", "object.zk_broom_build", "Sweep")])
        empty = bpy.data.objects.new("Broom Room Hdr", None)
        empty[self.br.ROOM_PROP] = "{}"
        bpy.context.scene.collection.objects.link(empty)
        try:
            self.s.room = empty.name
            lay = FakeLayout()
            self.br.draw_header_buttons(lay, bpy.context)
            self.assertEqual(lay.log[1][2], "Sweep")          # same label while editing
        finally:
            bpy.data.objects.remove(empty)

    def test_panel_class_has_header_buttons(self):
        cls = bpy.types.Panel.bl_rna_get_subclass_py("ZK_PT_broom")
        self.assertIsNotNone(cls)
        self.assertTrue(hasattr(cls, "draw_header_preset"))

    # ---- floating button ----
    def test_registered(self):
        br = self.br
        self.assertIs(bpy.types.GizmoGroup.bl_rna_get_subclass_py("ZK_GGT_broom_sweep"), br.ZK_GGT_sweep)
        self.assertIs(bpy.types.Gizmo.bl_rna_get_subclass_py("ZK_GT_broom_sweep"), br.ZK_GT_sweep)
        self.assertEqual(br.ZK_GGT_sweep.bl_space_type, 'VIEW_3D')
        self.assertTrue(hasattr(bpy.ops.view3d, "zk_broom_button"))

    def test_rect_shares_the_pass_corner_and_stacks_above(self):
        br, tp = self.br, self.tp
        ctx, region = self._ctx()
        old = br._pass_button_showing
        try:
            br._pass_button_showing = lambda c: False
            x, y, w, h = br.button_rect(ctx, region)
            px, py, pw, ph = tp.button_rect(ctx, region)
            self.assertEqual((w, h), (br.BUTTON_W, br.BUTTON_H))
            self.assertAlmostEqual(x + w, px + pw)          # same right edge (left of the sidebar)
            self.assertAlmostEqual(y, py)                   # alone: the corner
            br._pass_button_showing = lambda c: True
            x2, y2, _w, _h = br.button_rect(ctx, region)
            self.assertAlmostEqual(y2, py + ph + br.BUTTON_GAP)   # above Order Up!
            self.assertAlmostEqual(x2, x)
            ctx.preferences.system.ui_scale = 2.0
            x3, y3, w3, h3 = br.button_rect(ctx, region)
            self.assertEqual((w3, h3), (2 * br.BUTTON_W, 2 * br.BUTTON_H))
        finally:
            br._pass_button_showing = old

    def test_show_rules(self):
        br, core = self.br, self.core
        old_open, old_dpad = core.is_open, br._dpad_up
        try:
            core.is_open = lambda key: key == br.KEY
            br._dpad_up = lambda c: False
            self.assertTrue(br.show_button(bpy.context))
            br._dpad_up = lambda c: True
            self.assertFalse(br.show_button(bpy.context))           # the D-pad's corner
            br._dpad_up = lambda c: False
            core.is_open = lambda key: False
            self.assertFalse(br.show_button(bpy.context))           # panel closed: header button only
        finally:
            core.is_open, br._dpad_up = old_open, old_dpad

    def test_hit_test_and_release(self):
        br = self.br
        ctx, region = self._ctx()
        old = br._pass_button_showing
        br._pass_button_showing = lambda c: False
        try:
            x, y, w, h = br.button_rect(ctx, region)
            self.assertEqual(br.ZK_GT_sweep.test_select(NS(), ctx, (x + 5, y + 5)), 0)
            self.assertEqual(br.ZK_GT_sweep.test_select(NS(), ctx, (x - 5, y + 5)), -1)
            self.assertTrue(br.released_on_button(ctx, region, x + 1, y + 1))
            self.assertFalse(br.released_on_button(ctx, region, x - 2, y + 1))
            ev = NS(mouse_region_x=x - 50, mouse_region_y=y)
            self.assertEqual(br.ZK_OT_broom_button._sweep(None, ctx, ev), {'CANCELLED'})   # released outside
        finally:
            br._pass_button_showing = old

    def test_glyph(self):
        tris = self.br.broom_glyph(100.0, 50.0, 20.0)
        self.assertEqual(len(tris) % 3, 0)
        self.assertEqual(len(tris), 18)
        for x, y in tris:
            self.assertLessEqual(math.hypot(x - 100, y - 50), 20.0 * 0.75)      # inside its square

    def test_draw_with_stubs(self):
        """Draw with blf and the GPU stubbed (headless Blender has no GPU)."""
        br, tp = self.br, self.tp
        fake = types.ModuleType("blf")
        fake.size = fake.color = fake.position = fake.draw = lambda *a: None
        fake.dimensions = lambda f, t: (len(t) * 7.0, 10.0)
        saved = sys.modules.get("blf"), tp._draw_2d, br.ZK_OT_broom_build.poll, br._pass_button_showing
        calls = []
        sys.modules["blf"] = fake
        tp._draw_2d = lambda tris, colour: calls.append((len(tris), colour))
        br._pass_button_showing = lambda c: False
        ctx, region = self._ctx()
        ctx.preferences.view = NS()
        try:
            for ready in (True, False):
                br.ZK_OT_broom_build.poll = classmethod(lambda cls, c, r=ready: r)
                for hl in (False, True):
                    br.ZK_GT_sweep.draw(NS(is_highlight=hl), ctx)
        finally:
            if saved[0] is None:
                sys.modules.pop("blf", None)
            else:
                sys.modules["blf"] = saved[0]
            tp._draw_2d, br.ZK_OT_broom_build.poll, br._pass_button_showing = saved[1:]
        self.assertEqual(len(calls), 12)             # edge, pill, glyph; four draws
        self.assertEqual(calls[2][0], 18)
        grey = calls[7][1][:3]                   # not-ready draw: grey pill
        self.assertEqual(grey, (0.35, 0.35, 0.35))
        self.assertEqual(calls[1][1][:3], br.BUTTON_COLOUR)


if __name__ == "__main__":
    unittest.main()
