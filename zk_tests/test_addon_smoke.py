"""Smoke test of the add-on source with Blender's Python module (pip install bpy).

Skipped when bpy isn't importable. Checks that the add-on in D:\\NMS_DEV\\ziggys_kitchen
registers, creates every tool's settings group, and unregisters cleanly.
Set ZK_ADDON to test another copy (e.g. a /tmp workspace before a release).

This is the seed of the permanent test suite: when a session writes a headless
test for a change, it adds it here as test_<tool>_*.py instead of leaving it in
its container.
"""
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
SETTINGS = ["balance_scale", "z_referee", "chopping_board", "mesh_curves",
            "corvette_camera", "sieve", "the_pass", "broom", "cleaver"]


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class AddonSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def test_settings_groups(self):
        s = bpy.context.scene.ziggys_kitchen
        for name in SETTINGS:
            self.assertTrue(hasattr(s, name), name)

    def test_main_panel_registered(self):
        self.assertTrue(any("ZK_PT_main" in (c.__name__, getattr(c, "bl_idname", ""))
                            for c in bpy.types.Panel.__subclasses__()))


if __name__ == "__main__":
    unittest.main()
