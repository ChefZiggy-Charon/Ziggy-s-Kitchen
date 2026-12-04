"""2026-11-30 (after 0.12.3): The Pass target box reads ship + ship slot, account,
save slot number + name, with a jet symbol; tool tooltips have one line only
(no "About This Tool"). Needs bpy. ZK_ADDON=<folder> tests another copy."""
import base64
import importlib
import os
import sys
import tempfile
import types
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
                return self, None
            return self
        return f


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy==5.3.*)")
class PassHeader1130(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.tp = sys.modules[f"{ADDON.name}.the_pass"]
        cls.core = sys.modules[f"{ADDON.name}.core"]

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def test_target_lines(self):
        s = bpy.context.scene.ziggys_kitchen.the_pass
        s.base_type, s.base_name, s.user_data, s.slot = self.tp.CORVETTE, "MMU", 12, 1
        s.account, s.account_label, s.save_name = "st_76561190000000025", "chefziggy (…025)", "Taxi and Shipyard"
        s.files = "a|b"
        try:
            lay = StubLayout()
            self.tp.draw(lay, bpy.context)
            labels = [k.get("text") for n, a, k in lay.calls if n == "label"]
            self.assertEqual(labels[:3], ["MMU   Ship Slot 12", "Acct.: chefziggy (…025)",
                                          "Save Slot:  1. Taxi and Shipyard"])
            first = next(k for n, a, k in lay.calls if n == "label")
            self.assertNotEqual(first.get("icon"), 'HOME')
        finally:
            s.account = s.account_label = s.files = s.base_type = s.base_name = s.save_name = ""
            s.slot, s.user_data = 0, -1

    def test_ship_png(self):
        data = base64.b64decode(self.tp.SHIP_PNG)
        self.assertTrue(data.startswith(b"\x89PNG"))
        path = os.path.join(tempfile.gettempdir(), "zk_pass_ship_test.png")
        with open(path, "wb") as f:
            f.write(data)
        img = bpy.data.images.load(path)
        try:
            self.assertEqual(tuple(img.size), (32, 32))
            px = list(img.pixels)
            alpha = px[3::4]
            self.assertGreater(sum(1 for a in alpha if a > 0.5), 80)      # a solid shape
            self.assertEqual(alpha[0], 0.0)                               # see-through corners
        finally:
            bpy.data.images.remove(img)
        self.assertIsInstance(self.tp.ship_icon(), int)                   # 0 in background Blender

    def test_save_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.tp.save_title(tmp, 1), "")
            self.assertEqual(self.tp.account_label(tmp, "st_123"), "st_123")

    def test_tooltips_one_line(self):
        for key in self.core.TIP_OPERATORS:
            rna = getattr(bpy.ops.wm, f"zk_tool_tip_{key}").get_rna_type()
            self.assertEqual(rna.name, "")                       # Blender adds no header line
            self.assertEqual(rna.description, self.core.TOOLTIPS[key])   # never "(undocumented operator)"


if __name__ == "__main__":
    unittest.main()
