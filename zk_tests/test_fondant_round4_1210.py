"""Fondant round 4 (user feedback 2026-12-10) and the Draw Chain / Roll Pipe modifier-wheel zoom.
Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen).
- Overlap allowed up to 50%.
(Its enclosed-gap rule went with the grid planner: cell fitting, 2026-12-22, closes every gap.)"""

import os
from pathlib import Path
import sys
import types
import unittest

root = Path(__file__).absolute().parents[1]
ADDON = os.environ.get("ZK_ADDON")
sys.path[:0] = [os.path.dirname(ADDON) if ADDON else str(root)]

import bpy  # noqa: E402,F401

from ziggys_kitchen import cooking_twine as CT  # noqa: E402
from ziggys_kitchen import fondant_preview as FP  # noqa: E402

class Settings(unittest.TestCase):
    def test_overlap_up_to_50(self):
        prop = FP.PartSettings.__annotations__["overlap"]
        self.assertEqual(prop.keywords["max"], 50)


class WheelZoom(unittest.TestCase):
    def event(self, kind):
        return types.SimpleNamespace(type=kind)

    def context(self, invert):
        return types.SimpleNamespace(preferences=types.SimpleNamespace(
            inputs=types.SimpleNamespace(invert_zoom_wheel=invert)))

    def test_wheel_up_zooms_in_unless_inverted(self):
        self.assertEqual(CT.zoom_delta(self.context(False), self.event('WHEELUPMOUSE')), 1)
        self.assertEqual(CT.zoom_delta(self.context(False), self.event('WHEELDOWNMOUSE')), -1)
        self.assertEqual(CT.zoom_delta(self.context(True), self.event('WHEELUPMOUSE')), -1)

    def test_zoom_operator_takes_our_arguments(self):
        names = {p.identifier for p in bpy.ops.view3d.zoom.get_rna_type().properties}
        self.assertTrue({"delta", "mx", "my", "use_cursor_init"} <= names)

    def test_no_window_means_no_zoom_and_no_error(self):
        area = types.SimpleNamespace(regions=[])
        modal = types.SimpleNamespace(area=area)
        ctx = types.SimpleNamespace(window=None, preferences=None,
                                    temp_override=bpy.context.temp_override)
        ev = types.SimpleNamespace(type='WHEELUPMOUSE', mouse_x=0, mouse_y=0)
        self.assertFalse(CT.wheel_zoom(modal, ctx, ev))


if __name__ == "__main__":
    unittest.main()
