"""Model Monkey as a Ziggy's Kitchen tool (0.11.23, user 2026-11-25): panel
"Model Monkey" in the Ziggy's Kitchen tab, new default tool order, its
preferences inside Ziggy's Kitchen's (kept across updates in preferences.json),
and it stands aside while the separate Model Monkey add-on is still on.

Skipped without bpy. ZK_ADDON=<folder> tests another copy.
"""
import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import bpy
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))

ORDER = ["the_pass", "model_monkey", "sieve", "balance_scale", "z_referee", "cleaver", "chopping_board",
         "mesh_curves", "broom", "corvette_camera", "sous_chefs", "cooking_twine", "fondant"]


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class ModelMonkeyInKitchen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        if not (ADDON / "model_monkey.py").exists():
            raise unittest.SkipTest("Model Monkey is part of Ziggy's Kitchen from 0.11.23")
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.mm = sys.modules[f"{ADDON.name}.model_monkey"]
        cls.core = sys.modules[f"{ADDON.name}.core"]

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def test_default_tool_order(self):
        self.assertEqual([m.KEY for m in self.zk.TOOLS], ORDER)
        self.assertEqual(list(self.core.TOOLS), ORDER)
        orders = {p.zk_title: p.bl_order for p in self.core.tool_panels}
        labels = [self.core.TOOLS[k].TITLE for k in ORDER]
        self.assertEqual(sorted(labels, key=lambda t: orders[t]), labels)

    def test_panel_header(self):
        panel = next(p for p in self.core.tool_panels if p.zk_title == "Model Monkey")
        self.assertEqual(panel.bl_category, "Ziggy's Kitchen")
        self.assertEqual(self.mm.TITLE, "Model Monkey")
        # the separate add-on's panel and tab are gone
        self.assertFalse(any(getattr(c, "bl_category", "") == "Zip Import" for c in bpy.types.Panel.__subclasses__()))

    def test_operators(self):
        self.assertTrue(hasattr(bpy.ops.import_scene, "zk_model_monkey"))
        self.assertTrue(hasattr(bpy.ops.object, "zk_mm_pick_models"))
        self.assertTrue(hasattr(bpy.ops.object, "zk_mm_copy_prefs"))

    def test_preferences_live_in_the_kitchen(self):
        ann = self.zk.ZK_AP_preferences.__annotations__
        self.assertIn("model_monkey", ann)
        for k in self.mm.KEPT:
            self.assertTrue(hasattr(self.mm._DefaultPrefs, k), k)
            self.assertIn(k, self.mm.ZK_PG_mm_prefs.__annotations__, k)

    def test_prefs_roundtrip(self):
        prefs = type("P", (), {})()
        for k in self.mm.KEPT:
            setattr(prefs, k, getattr(self.mm._DefaultPrefs, k))
        prefs.custom_dir = "/tmp/models"
        prefs.extract_location = 'CUSTOM'
        d = self.mm.prefs_dict(prefs)
        self.assertEqual(json.loads(json.dumps(d))["custom_dir"], "/tmp/models")
        target = self.mm._DefaultPrefs()
        self.mm.apply_prefs(target, d)
        self.assertEqual(target.extract_location, 'CUSTOM')
        self.mm.apply_prefs(target, {"ao_strength": "bad", "unknown": 1})     # ignored, no crash

    def test_saved_prefs_file_holds_model_monkey(self):
        """_save_prefs writes Model Monkey's settings beside show_the_pass (headless:
        the add-on has no preferences entry, so nothing is written and nothing breaks)."""
        self.zk._save_prefs()
        with tempfile.TemporaryDirectory() as tmp:
            old = self.zk._prefs_path
            path = os.path.join(tmp, "preferences.json")
            self.zk._prefs_path = lambda: path
            fake = type("AP", (), {"show_the_pass": True, "cleaver_fold_delay": 0.8,
                                   "model_monkey": self.mm._DefaultPrefs()})()
            addons = bpy.context.preferences.addons
            try:
                orig_get = type(addons).get
            except AttributeError:
                orig_get = None
            try:
                class Entry:
                    preferences = fake
                self.zk.bpy = type("B", (), {"context": type("C", (), {"preferences": type("Pr", (), {
                    "addons": {self.zk.__package__: Entry}})})})()
                self.zk._save_prefs()
                with open(path, encoding="utf-8") as f:
                    kept = json.load(f)
            finally:
                self.zk.bpy = bpy
                self.zk._prefs_path = old
        self.assertTrue(kept["show_the_pass"])
        self.assertAlmostEqual(kept["cleaver_fold_delay"], 0.8)          # The Cleaver's fold delay (0.11.25)
        self.assertEqual(set(kept["model_monkey"]), set(self.mm.KEPT))

    def test_stands_aside_for_the_separate_addon(self):
        class Layout:
            def __init__(self):
                self.ops = []

            def operator(self, idname, **_k):
                self.ops.append(idname)
        ctx_off = type("C", (), {"preferences": type("P", (), {"addons": {"ziggys_kitchen": 1}})})()
        ctx_on = type("C", (), {"preferences": type("P", (), {"addons": {"ziggys_kitchen": 1,
                                                                         "bl_ext.user_default.model_monkey": 1}})})()
        self.assertFalse(self.mm.standalone_on(ctx_off))
        self.assertTrue(self.mm.standalone_on(ctx_on))
        lay = type("S", (), {"layout": Layout()})()
        self.mm._menu_import(lay, ctx_on)
        self.assertEqual(lay.layout.ops, [])
        self.mm._menu_import(lay, ctx_off)
        self.assertEqual(lay.layout.ops, ["import_scene.zk_model_monkey"])

    def test_draw_panel(self):
        class L:
            def __getattr__(self, n):
                return lambda *a, **k: self
        self.mm.draw(L(), bpy.context)
        self.mm.clear_report(bpy.context)


if __name__ == "__main__":
    unittest.main()
