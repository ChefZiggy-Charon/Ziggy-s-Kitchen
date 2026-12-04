"""The Pass - Order Up! asks the rename question when the Base Builder's Name
differs from the ship in the save (user report 2026-11-25: no question asked).
Checks invoke with the normal Base Builder's Name field (scene.nms_base_tool.string_base).

Needs bpy (pip install bpy==5.3.*). ZK_ADDON=<folder> tests another copy of the add-on.
"""
import importlib
import os
import sys
import types
import unittest
from pathlib import Path

try:
    import bpy
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class PassRename(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.tp = sys.modules[f"{ADDON.name}.the_pass"]

        class FakeBaseTool(bpy.types.PropertyGroup):
            string_base: bpy.props.StringProperty()
        cls.Tool = FakeBaseTool
        bpy.utils.register_class(FakeBaseTool)
        bpy.types.Scene.nms_base_tool = bpy.props.PointerProperty(type=FakeBaseTool)

    @classmethod
    def tearDownClass(cls):
        del bpy.types.Scene.nms_base_tool
        bpy.utils.unregister_class(cls.Tool)
        cls.zk.unregister()

    def _invoke(self, builder, saved):
        sc = bpy.context.scene
        sc.nms_base_tool.string_base = builder
        sc.ziggys_kitchen.the_pass.base_name = saved
        calls = []
        wm = types.SimpleNamespace(invoke_props_dialog=lambda op, **k: calls.append(k) or {'RUNNING_MODAL'})
        ctx = types.SimpleNamespace(scene=sc, window_manager=wm)
        op = types.SimpleNamespace(new_name="", rename="KEEP", execute=lambda c: {'FINISHED'})
        return self.tp.ZK_OT_pass_push.invoke(op, ctx, None), op, calls

    def test_different_name_asks(self):
        r, op, calls = self._invoke("New Name", "Old Name")
        self.assertEqual(r, {'RUNNING_MODAL'})
        self.assertEqual(op.new_name, "New Name")
        self.assertEqual(op.rename, "RENAME")
        self.assertEqual(calls[0]["title"], "Rename the ship?")

    def test_same_name_pushes(self):
        r, op, calls = self._invoke("Old Name", "Old Name")
        self.assertEqual(r, {'FINISHED'})
        self.assertEqual(calls, [])

    def test_builder_name_trimmed(self):
        bpy.context.scene.nms_base_tool.string_base = "  Vesper  "
        self.assertEqual(self.tp.builder_name(bpy.context), "Vesper")


if __name__ == "__main__":
    unittest.main()
