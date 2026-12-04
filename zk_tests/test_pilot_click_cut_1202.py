"""A press on the Sous Chefs tray / pilot card belongs to them, also with a cut on (2026-12-02, user on 0.12.14:
the pilot swap click got lost with a cut on). The Cleaver's pick runs first in line; it used to re-select the part
seen behind the card (the card shows only while the cockpit / rig / pilot is selected, so it vanished) and the
tray never saw the press."""
import os
import sys
import unittest
from types import SimpleNamespace as NS

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402

try:
    from ziggys_kitchen import chefs_tray as T  # noqa: E402
    from ziggys_kitchen import cleaver as C  # noqa: E402
except Exception:
    T = None


@unittest.skipIf(T is None, "add-on not importable")
class PilotClickWithCut(unittest.TestCase):
    def setUp(self):
        self.saved = T._over_any
        C._press.clear()
        C._pad_area["region"] = -5
        self.ctx = NS(region=NS(as_pointer=lambda: 7))      # no depsgraph / view: a ray cast would raise
        self.ev = NS(mouse_region_x=10, mouse_region_y=10, shift=False)

    def tearDown(self):
        T._over_any = self.saved

    def invoke(self):
        return C.ZK_OT_cleaver_pick.invoke(NS(extend=False), self.ctx, self.ev)

    def test_press_on_the_card_is_left_alone(self):
        T._over_any = lambda context, event: ('CARD', 'CHIP', 'ANOMALY')
        self.assertEqual(self.invoke(), {'PASS_THROUGH'})
        self.assertFalse(C._press)                          # nothing noted, no timer, no re-select

    def test_press_on_the_tray_is_left_alone(self):
        T._over_any = lambda context, event: ('TILE', 'GEK')
        self.assertEqual(self.invoke(), {'PASS_THROUGH'})
        self.assertFalse(C._press)

    def test_press_elsewhere_still_goes_through_the_cut(self):
        T._over_any = lambda context, event: None
        with self.assertRaises(Exception):                  # got past the guard into the ray cast
            self.invoke()

    def test_a_missing_tray_never_breaks_the_pick(self):
        def boom(context, event):
            raise RuntimeError("no tray")
        T._over_any = boom
        self.assertFalse(C._over_sous_chefs(self.ctx, self.ev))


if __name__ == "__main__":
    unittest.main()
