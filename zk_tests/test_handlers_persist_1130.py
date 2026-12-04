"""2026-11-30: every app handler Ziggy's Kitchen adds must survive opening a
file (@bpy.app.handlers.persistent). 0.12.1 put snap_off_once between the
decorator and The Cleaver's _on_load_post, so that handler was dropped on the
first File > Open and the Snap migration (and the Cleaver's load clean-up)
never ran. Also: an older file with Snap stored on opens with Snap off.
Needs bpy. ZK_ADDON=<folder named ziggys_kitchen> tests another copy."""
import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import bpy  # noqa: F401
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
LISTS = ("load_pre", "load_post", "load_post_fail", "save_pre", "save_post", "save_post_fail", "undo_pre",
         "undo_post", "redo_pre", "redo_post", "depsgraph_update_post", "depsgraph_update_pre",
         "render_init", "render_complete", "render_cancel", "frame_change_post")


def ours(name):
    return [h for h in getattr(bpy.app.handlers, name)
            if (getattr(h, "__module__", "") or "").startswith(ADDON.name)]


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy==5.3.*)")
class HandlersPersist(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def test_all_marked_persistent(self):
        found = 0
        for name in LISTS:
            for h in ours(name):
                found += 1
                self.assertTrue(hasattr(h, "_bpy_persistent"),
                                f"{h.__module__}.{h.__name__} in {name} is not @persistent")
        self.assertGreater(found, 5)

    def test_survive_file_open_and_snap_goes_off(self):
        before = {name: [h.__name__ for h in ours(name)] for name in LISTS}
        path = os.path.join(tempfile.gettempdir(), "zk_old_snap_1130.blend")
        s = bpy.context.scene.ziggys_kitchen.cleaver
        s["snap"] = True                    # stored like a file saved before 0.11.26
        s["snap_checked"] = False
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        after = {name: [h.__name__ for h in ours(name)] for name in LISTS}
        self.assertEqual(after, before)
        s = bpy.context.scene.ziggys_kitchen.cleaver
        self.assertFalse(s.snap)            # switched off once on open
        self.assertTrue(s.snap_checked)


if __name__ == "__main__":
    unittest.main()
