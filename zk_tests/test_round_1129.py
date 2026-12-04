"""2026-11-29 user round: Sieve Max Piece 1-10 m in 0.1 m steps (default 9.5),
Clear Collision and Report button, "i" after the Sieve title; The Cleaver:
Snap to Storeys off (also once for files saved with it on), Shy Mode only on
the tray (not in the panel). Needs bpy. ZK_ADDON=<folder> tests another copy."""
import importlib
import os
import sys
import unittest
from pathlib import Path

try:
    import bpy  # noqa: F401
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))


class StubLayout:
    def __init__(self):
        self.calls = []
        self.active = self.enabled = self.alert = True
        self.scale_y = 1.0

    def __getattr__(self, name):
        def f(*a, **k):
            self.calls.append((name, a, k))
            if name == "panel":
                return self, self
            return self
        return f


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy==5.3.*)")
class Round1129(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.sieve = sys.modules[f"{ADDON.name}.sieve"]
        cls.c = sys.modules[f"{ADDON.name}.cleaver"]
        cls.core = sys.modules[f"{ADDON.name}.core"]

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def test_max_piece_range_and_steps(self):
        rna = self.sieve.ZK_PG_sieve.bl_rna.properties["split_max"]
        self.assertAlmostEqual(rna.default, 9.5)
        self.assertAlmostEqual(rna.hard_min, 1.0)
        self.assertAlmostEqual(rna.hard_max, 10.0)
        self.assertAlmostEqual(rna.step, 10)            # Blender steps are in 1/100: 10 = 0.1 m per arrow click
        s = bpy.context.scene.ziggys_kitchen.sieve
        s.split_max = 25.0
        self.assertAlmostEqual(s.split_max, 10.0)
        s.split_max = 0.2
        self.assertAlmostEqual(s.split_max, 1.0)
        s.split_max = 9.5

    def test_clear_removes_report(self):
        s = bpy.context.scene.ziggys_kitchen.sieve
        s.report_ready = True
        s.picked = "x"
        item = s.missing.add()
        item.kind = "cable"
        bpy.ops.object.zk_sieve_clear()
        self.assertFalse(s.report_ready)
        self.assertEqual(len(s.missing), 0)
        self.assertEqual(s.picked, "")
        self.assertIn("report", self.sieve.ZK_OT_sieve_clear.__doc__)

    def test_clear_button_in_panel(self):
        s = bpy.context.scene.ziggys_kitchen.sieve
        s.report_ready = True
        s.show_hud = True
        lay = StubLayout()
        self.sieve.draw(lay, bpy.context)
        ops = [a[0] for name, a, k in lay.calls if name == "operator"]
        self.assertIn("object.zk_sieve_clear", ops)      # no collision on screen: on the report row
        s.report_ready = False

    def test_info_after_title(self):
        panel = next(p for p in self.core.tool_panels if p.zk_title == "Sieve")
        self.assertEqual(panel.bl_label, "")              # the title is drawn by draw_header
        lay = StubLayout()
        panel.draw_header(type("P", (), {"layout": lay})(), bpy.context)
        calls = [(n, a, k) for n, a, k in lay.calls if n in ("label", "operator")]
        self.assertEqual(calls[0][1][0], "wm.zk_tool_tip_sieve")    # the icon carries the tool's tooltip (2026-11-30)
        self.assertEqual(calls[1][0], "label")
        self.assertEqual(calls[1][2].get("text"), "Sieve")
        self.assertEqual(calls[2][1][0], "object.zk_sieve_info")
        self.assertEqual(calls[2][2].get("icon"), 'INFO')
        tip = self.sieve.ZK_OT_sieve_info.description(bpy.context, None)
        self.assertIn("POTENTIAL", tip)
        self.assertIn("Cables are known issues", tip)
        other = next(p for p in self.core.tool_panels if p.zk_title == "Chopping Board")
        self.assertEqual(other.bl_label, "Chopping Board")   # tools without an "i" unchanged

    def test_snap_off(self):
        s = bpy.context.scene.ziggys_kitchen.cleaver
        self.assertFalse(self.c.ZK_PG_cleaver.bl_rna.properties["snap"].default)
        s["snap"] = True                                 # a file saved before 0.11.26
        s["snap_checked"] = False
        self.c.snap_off_once()
        self.assertFalse(s.snap)
        s.snap = True                                    # the user turns it on again: kept
        self.c.snap_off_once()
        self.assertTrue(s.snap)
        s["snap"] = False

    def test_shy_mode_not_in_panel(self):
        lay = StubLayout()
        self.c.draw(lay, bpy.context)
        props = [a[1] for n, a, k in lay.calls if n == "prop"]
        self.assertNotIn("auto_fold", props)
        self.assertNotIn("cleaver_fold_delay", props)
        self.assertIn("snap", props)
        self.assertIn('EYE', self.c.ROW_BUTTONS[0])               # still on the tray (its eye icons)
        self.assertIn('EYE', self.c.PILLS)


if __name__ == "__main__":
    unittest.main()
