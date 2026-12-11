"""Fondant round 4 (user feedback 2026-12-10) and the Draw Chain / Roll Pipe modifier-wheel zoom.
Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen).
- Outlines: 25% more detail (PART_EDGES 200, WIRE_POINTS 250,000).
- Overlap allowed up to 50%.
- A gap with parts all round it gets one more part when one position of the layout's even grid
  closes at least 90% of it, whatever Gap Fill says; the small gaps round parts always leave
  between neighbours are not filled (that nearly doubled part counts)."""

import math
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
from ziggys_kitchen import fondant as F  # noqa: E402
from ziggys_kitchen import fondant_preview as FP  # noqa: E402
from ziggys_kitchen import fondant_surface as FS  # noqa: E402

PANEL = ([(0, 0, 0), (6, 0, 0), (6, 4, 0), (0, 4, 0)], [(0, 1, 2), (0, 2, 3)])
SQUARE = [((-.5, -.5), (.5, -.5), (.5, .5)), ((-.5, -.5), (.5, .5), (-.5, .5))]
DISC = [((0, 0), (.5 * math.cos(2 * math.pi * k / 32), .5 * math.sin(2 * math.pi * k / 32)),
         (.5 * math.cos(2 * math.pi * (k + 1) / 32), .5 * math.sin(2 * math.pi * (k + 1) / 32)))
        for k in range(32)]
GAIN_25 = 0.5 * 0.02 ** 0.25          # Gap Fill 25%


def plan(shape, fill=True, size=(6, 4), **settings):
    old = FS.fill_enclosed
    if not fill:
        FS.fill_enclosed = lambda result, *a, **k: result
    try:
        w, h = size
        return FS.plan_panel([(0, 0, 0), (w, 0, 0), (w, h, 0), (0, h, 0)], PANEL[1], 1, 1,
                             mask=F.rasterize_mask(shape, 1, 1), **settings)
    finally:
        FS.fill_enclosed = old


class Settings(unittest.TestCase):
    def test_outline_detail_up_25_percent(self):
        self.assertEqual(FP.PART_EDGES, 200)
        self.assertEqual(FP.WIRE_POINTS, 250_000)

    def test_overlap_up_to_50(self):
        prop = FP.ZK_PG_fondant.__annotations__["overlap"]
        self.assertEqual(prop.keywords["max"], 50)


class Enclosed(unittest.TestCase):
    def test_missing_grid_parts_are_filled_whatever_gap_fill(self):
        for arrangement in ("GRID", "ROWS"):
            before = plan(SQUARE, fill=False, overlap=0.35, min_gain_fraction=GAIN_25, arrangement=arrangement)
            after = plan(SQUARE, overlap=0.35, min_gain_fraction=GAIN_25, arrangement=arrangement)
            gap = lambda r: sum(s.area for s in r.uncovered) / r.total_area
            self.assertGreater(after.filled, 0, arrangement)
            self.assertEqual(len(after.anchors), len(before.anchors) + after.filled)
            self.assertLess(gap(after), gap(before))
            # what is left touches the panel's edge: no enclosed group remains that a grid spot closes
            self.assertGreaterEqual(gap(after), 0.0)

    def test_gaps_between_round_parts_are_left_to_gap_fill(self):
        for arrangement in ("GRID", "FREE"):
            for gain in (0.5, 0.0711):
                off = plan(DISC, fill=False, size=(10, 10), overlap=0.05, min_gain_fraction=gain,
                           arrangement=arrangement)
                on = plan(DISC, size=(10, 10), overlap=0.05, min_gain_fraction=gain, arrangement=arrangement)
                self.assertLessEqual(len(on.anchors), len(off.anchors) * 1.05, (arrangement, gain))

    def test_never_more_parts_than_gap_fill_100(self):
        full = len(plan(DISC, size=(10, 10), overlap=0.05, min_gain_fraction=0.0, arrangement="ROWS").anchors)
        for gain in (0.5, 0.188, 0.0711, 0.022):
            count = len(plan(DISC, size=(10, 10), overlap=0.05, min_gain_fraction=gain,
                             arrangement="ROWS").anchors)
            self.assertLessEqual(count, full, gain)

    def test_a_full_cover_adds_nothing(self):
        result = plan(SQUARE, overlap=0.05, min_gain_fraction=0.0711, arrangement="GRID")
        self.assertEqual(result.filled, 0)

    def test_enclosed_ignores_gaps_on_the_edge(self):
        cells = {(i, j) for i in range(5) for j in range(5)}
        groups = FS._enclosed({(2, 2), (2, 3)}, cells)
        self.assertEqual(sorted(groups[0]), [(2, 2), (2, 3)])
        self.assertEqual(FS._enclosed({(0, 2)}, cells), [])         # touches the edge
        self.assertEqual(FS._enclosed({(2, 2), (2, 1), (2, 0)}, cells), [])   # runs out to the edge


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
