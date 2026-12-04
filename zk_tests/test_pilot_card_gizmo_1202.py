"""The pilot card keeps 20 px clear of The Cleaver's handle arrows (2026-12-02, user on 0.12.15: the arrow behind the
card went active while the mouse was over the first chip; gizmos take hover and press before any key map)."""
import math
import os
import sys
import unittest
from types import SimpleNamespace as NS

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

try:
    from ziggys_kitchen import chefs_tray as T  # noqa: E402
    from ziggys_kitchen import cleaver as C  # noqa: E402
    from bpy_extras import view3d_utils as VU  # noqa: E402
except Exception:
    T = None


def seg_rect_dist(sg, r, n=400):
    """Brute force: smallest distance from sampled segment points to the rect."""
    best = 1e9
    for i in range(n + 1):
        t = i / n
        px, py = sg[0] + (sg[2] - sg[0]) * t, sg[1] + (sg[3] - sg[1]) * t
        dx = max(r[0] - px, 0, px - r[2])
        dy = max(r[1] - py, 0, py - r[3])
        best = min(best, math.hypot(dx, dy))
    return best


@unittest.skipIf(T is None, "add-on not importable")
class CardKeepsOffGizmos(unittest.TestCase):
    def test_gap_function_matches_brute_force(self):
        import random
        rnd = random.Random(5)
        for _ in range(200):
            r = (100, 100, 100 + rnd.uniform(20, 200), 100 + rnd.uniform(20, 100))
            sg = tuple(rnd.uniform(-100, 500) for _ in range(4))
            a = T._seg_rect_gap(sg, r)
            b = seg_rect_dist(sg, r)
            self.assertAlmostEqual(a, b, delta=1.5, msg=str((sg, r)))

    def test_card_moves_off_an_arrow_that_crosses_its_spot(self):
        box = (600, 400, 600, 400, 600, 400)
        bounds = (0, 0, 1600, 900)
        sc = 1.0
        x0, y0 = T.card_origin(box, bounds, sc)
        w, h = T.CW * sc, T.CH * sc
        # an arrow shaft that runs over the card's first chip
        g = [(x0 - 40, y0 + h / 2, x0 + 40, y0 + h / 2, 0.0)]
        self.assertFalse(T.clear_of_gizmos(x0, y0, w, h, g, sc))
        x, y = T.card_origin(box, bounds, sc, (), g)
        self.assertTrue(T.clear_of_gizmos(x, y, w, h, g, sc))
        self.assertGreaterEqual(seg_rect_dist(g[0], (x, y, x + w, y + h)), 20.0)
        self.assertTrue(0 <= x <= 1600 - w and 0 <= y <= 900 - h)

    def test_untouched_when_clear(self):
        box = (600, 400, 600, 400, 600, 400)
        a = T.card_origin(box, (0, 0, 1600, 900), 1.0)
        far = [(10, 10, 60, 10, 0.0)]
        self.assertEqual(T.card_origin(box, (0, 0, 1600, 900), 1.0, (), far), a)

    def test_scales_with_ui_scale(self):
        box = (600, 600, 600, 600, 600, 600)
        sc = 2.0
        x0, y0 = T.card_origin(box, (0, 0, 2400, 1400), sc)
        w, h = T.CW * sc, T.CH * sc
        g = [(x0 + 100, y0 - 30, x0 + 100, y0 + 30, 0.0)]
        x, y = T.card_origin(box, (0, 0, 2400, 1400), sc, (), g)
        self.assertGreaterEqual(seg_rect_dist(g[0], (x, y, x + w, y + h)), 20.0 * sc)

    def test_pointing_at_viewer_is_a_disc(self):
        box = (600, 400, 600, 400, 600, 400)
        x0, y0 = T.card_origin(box, (0, 0, 1600, 900), 1.0)
        g = [(x0 + 200, y0 + 80, x0 + 200, y0 + 80, 60.0)]
        x, y = T.card_origin(box, (0, 0, 1600, 900), 1.0, (), g)
        w, h = T.CW, T.CH
        d = seg_rect_dist(g[0], (x, y, x + w, y + h))
        self.assertGreaterEqual(d - 60.0, 20.0)

    def test_segments_from_the_cut_box(self):
        proj = lambda region, rv3d, v: Vector((800 + v.x * 20, 450 + v.y * 20))     # noqa: E731
        saved = (VU.location_3d_to_region_2d, C.cut_active, C.settings_of, C.visible_box, C.effective)
        try:
            VU.location_3d_to_region_2d = proj
            C.cut_active = lambda scene: True
            C.settings_of = lambda context: object()
            C.visible_box = lambda s: ([-5, -5, -5], [5, 5, 5])
            C.effective = lambda s, axis: (-5.0, 5.0)
            ctx = NS(scene=None, region=object(), region_data=object(),
                     preferences=NS(system=NS(ui_scale=1.0), view=NS(gizmo_size=75)))
            segs = T.gizmo_segments(ctx)
            self.assertEqual(len(segs), 6)
            ext = 75 * 1.2 * 0.75
            xs = sorted((round(s[0]), round(s[1]), round(s[2]), round(s[3])) for s in segs if s[4] == 0.0)
            # the +X arrow starts at x = 5 (900) and runs outward along +x
            self.assertIn((900, 450, round(900 + ext), 450), xs)
            self.assertIn((700, 450, round(700 - ext), 450), xs)
            # the Z arrows point at the viewer in this projection: discs with the arrow length as padding
            discs = [s for s in segs if s[4] > 0]
            self.assertEqual(len(discs), 2)
            self.assertAlmostEqual(discs[0][4], ext, places=3)
            C.cut_active = lambda scene: False
            self.assertEqual(T.gizmo_segments(ctx), [])
        finally:
            (VU.location_3d_to_region_2d, C.cut_active, C.settings_of, C.visible_box, C.effective) = saved

    def test_transform_gizmo_disc(self):
        proj = lambda region, rv3d, v: Vector((500 + v.x * 10, 400 + v.y * 10))     # noqa: E731
        saved = VU.location_3d_to_region_2d
        try:
            VU.location_3d_to_region_2d = proj
            sd = NS(show_gizmo=True, show_gizmo_object_translate=False, show_gizmo_object_rotate=False,
                    show_gizmo_object_scale=False, show_gizmo_tool=True)
            ob = NS(select_get=lambda: True, matrix_world=NS(translation=Vector((0, 0, 0))))
            tools = NS(from_space_view3d_mode=lambda mode, create=False: NS(idname="builtin.transform"))
            ctx = NS(scene=NS(cursor=NS(location=Vector((9, 9, 9))), tool_settings=NS(transform_pivot_point='MEDIAN_POINT')),
                     space_data=sd, region=object(), region_data=object(), active_object=ob, mode='OBJECT',
                     workspace=NS(tools=tools),
                     preferences=NS(system=NS(ui_scale=1.0), view=NS(gizmo_size=75)))
            d = T._transform_disc(ctx)
            self.assertEqual((round(d[0]), round(d[1])), (500, 400))
            self.assertAlmostEqual(d[4], 75 * 1.2 - 10, places=3)
            # the card keeps 20 px off the circle itself
            box = (560, 400, 560, 400, 560, 400)
            x0, y0 = T.card_origin(box, (0, 0, 1600, 900), 1.0)
            x, y = T.card_origin(box, (0, 0, 1600, 900), 1.0, (), [d])
            w, h = T.CW, T.CH
            ring = seg_rect_dist(d, (x, y, x + w, y + h)) - 75 * 1.2
            self.assertGreaterEqual(ring, 20.0 - 0.5)
            # other tool, no header toggles: nothing to avoid
            ctx.workspace.tools = NS(from_space_view3d_mode=lambda mode, create=False: NS(idname="builtin.select_box"))
            self.assertIsNone(T._transform_disc(ctx))
            ctx.active_object = NS(select_get=lambda: False, matrix_world=ob.matrix_world)
            self.assertIsNone(T._transform_disc(ctx))
        finally:
            VU.location_3d_to_region_2d = saved


if __name__ == "__main__":
    unittest.main()
