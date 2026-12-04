"""UI layout: title bar (header-less main panel: title, Solo, forward eye, version;
Fighter only), The Pass as the first tool panel (in Solo Mode) with Order Up! in its header.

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


class FakeLayout:
    """Records what a draw function puts in a layout."""
    def __init__(self, log=None):
        self.log = [] if log is None else log
        self.alert = False
        self.enabled = True
        self.scale_x = self.scale_y = 1.0

    def row(self, **_kw):
        return FakeLayout(self.log)

    column = row

    def label(self, text="", icon='NONE'):
        self.log.append(("label", text, icon, self.alert))

    def operator(self, idname, text="", **_kw):
        self.log.append(("operator", idname, text, self.enabled))

    def prop(self, data, name, text=None, icon='NONE', **_kw):
        self.log.append(("prop", name, text, icon))

    def box(self):
        return FakeLayout(self.log)

    def panel(self, *_a, **_kw):
        return FakeLayout(self.log), None     # sub-panel closed

    def separator(self, **_kw):
        pass


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class UiHeaderPass(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.core = sys.modules[f"{ADDON.name}.core"]
        cls.forward = sys.modules[f"{ADDON.name}.forward"]
        cls.the_pass = sys.modules[f"{ADDON.name}.the_pass"]

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def test_fighter_only(self):
        s = bpy.context.scene.ziggys_kitchen
        self.assertFalse(hasattr(s, "forward_ship"))
        self.assertFalse(hasattr(self.forward, "SHIP_ITEMS"))
        verts, bright, tris = self.forward.ship_mesh()
        self.assertGreater(len(tris), 100)
        self.assertAlmostEqual(min(v[2] for v in verts), 0.0, places=6)   # sits on the ground
        self.assertLess(min(v[1] for v in verts), -2.5)                    # nose down -Y

    def test_panel_order(self):
        core = self.core
        self.assertEqual(core.ZK_PT_main.bl_order, 0)
        self.assertIn('HIDE_HEADER', core.ZK_PT_main.bl_options)      # no arrow, no drag, stays on top
        self.assertFalse(hasattr(core.ZK_PT_main, "draw_header"))
        self.assertEqual(list(core.TOOLS)[0], "the_pass")              # a tool now: Solo Mode includes it
        first = core.tool_panels[0]
        self.assertEqual(first.bl_idname, "ZK_PT_the_pass")
        self.assertEqual(first.bl_order, 1)
        self.assertIn("DEFAULT_CLOSED", first.bl_options)
        self.assertTrue(hasattr(first, "draw_header_preset"))         # Order Up! in its header
        # only The Pass (Order Up!) and The Broom (Sweep Room / Sweep Again, 0.11.10) have header buttons
        self.assertEqual([p.bl_idname for p in core.tool_panels if hasattr(p, "draw_header_preset")],
                         ["ZK_PT_the_pass", "ZK_PT_cleaver", "ZK_PT_broom"])   # default order 0.11.23
        self.assertEqual([p.bl_order for p in core.tool_panels], list(range(1, 1 + len(core.tool_panels))))
        self.assertFalse(hasattr(core, "fixed_panels") or hasattr(core, "_pin_fixed"))

    def test_title_first(self):
        head, _ver = self._main_header(400)
        self.assertEqual(head[0][:3], ("label", "Ziggy's Kitchen", "TOOL_SETTINGS"))

    def _main_header(self, width):
        """Props and labels the title bar draws at this sidebar width."""
        ctx = NS(scene=bpy.context.scene, preferences=bpy.context.preferences,
                 region=NS(width=width * max(bpy.context.preferences.system.ui_scale, 0.5)))
        holder = NS(layout=FakeLayout())
        self.core.ZK_PT_main.draw(holder, ctx)
        log = holder.layout.log
        version = [e for e in log if e[0] == "label" and e[1] == self.core.VERSION]
        return log, version

    def test_main_header(self):
        head, ver = self._main_header(400)
        props = [(e[1], e[3]) for e in head if e[0] == "prop"]
        self.assertEqual(props, [("solo_mode", "OUTLINER"), ("show_forward", "HIDE_OFF")])  # eye right of Solo
        self.assertTrue(ver)                                         # version shown
        head, ver = self._main_header(220)
        self.assertEqual([e[1] for e in head if e[0] == "prop"], ["solo_mode", "show_forward"])
        self.assertFalse(ver)                                        # version goes first
        head, ver = self._main_header(150)
        self.assertEqual([e[1] for e in head if e[0] == "prop"], ["solo_mode"])     # then the eye
        self.assertFalse(ver)

    def _header(self, include_hidden, hidden):
        tp = self.the_pass
        s = bpy.context.scene.ziggys_kitchen.the_pass
        s.include_hidden = include_hidden
        old = tp.hidden_count
        tp.hidden_count = lambda context: hidden
        try:
            lay = FakeLayout()
            tp.draw_header_buttons(lay, bpy.context)
            return lay.log
        finally:
            tp.hidden_count = old

    def test_order_up_in_header(self):
        log = self._header(False, 0)
        self.assertEqual([e[:3] for e in log if e[0] == "operator"],
                         [("operator", "object.zk_pass_push", "Order Up!")])
        self.assertFalse([e for e in log if e[0] == "label"])
        log = self._header(False, 3)
        self.assertIn(("label", "3", "ERROR", True), log)
        log = self._header(True, 3)
        self.assertFalse([e for e in log if e[0] == "label"])

    def test_order_up_not_in_body(self):
        lay = FakeLayout()
        self.the_pass.draw(lay, bpy.context)
        self.assertNotIn("object.zk_pass_push", [e[1] for e in lay.log if e[0] == "operator"])
        self.assertIn("include_hidden", [e[1] for e in lay.log if e[0] == "prop"])


if __name__ == "__main__":
    unittest.main()
