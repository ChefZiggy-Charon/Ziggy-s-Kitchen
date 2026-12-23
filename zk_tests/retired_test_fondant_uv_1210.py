"""RETIRED 2026-12-22: tests the grid planner that cell fitting replaced (test_fondant_cellfit_1222.py).
Kept for reference; not collected (the name does not start with test_).

Fondant D2-2 (2026-12-10): planning from the target's UV map (fondant_uv.py), the
whole-count Overlap rule in both planners, Plan from, float / sink report and colors.

Headless. The planner tests need numpy only; the Blender tests skip without bpy.
Run in the container with ZK_ADDON pointing at a copy in a folder named ziggys_kitchen."""
import importlib
import os
import sys
import types
import unittest
from math import ceil, cos, pi, sin
from pathlib import Path

import numpy as np

ADDON = os.environ.get("ZK_ADDON") or str(Path(__file__).absolute().parents[1] / "ziggys_kitchen")
_pkg = types.ModuleType("_zk_fondant_uv")
_pkg.__path__ = [ADDON]
sys.modules[_pkg.__name__] = _pkg
F = importlib.import_module("_zk_fondant_uv.fondant")
S = importlib.import_module("_zk_fondant_uv.fondant_surface")
U = importlib.import_module("_zk_fondant_uv.fondant_uv")

try:
    import bpy
except ImportError:
    bpy = None


def gap_fraction(gap_fill):
    return 0.0 if gap_fill >= 100 else 0.5 * 0.02 ** (gap_fill / 100.0)


def param_mesh(P, UVf, nu, nv, wrap_u=False, pole=False):
    """Grid mesh from a parametric surface P(s, t) and its UV function (as the D2-1 prototype)."""
    verts, index = [], {}

    def vid(i, j):
        if wrap_u and i == nu:
            i = 0
        if pole and j == nv:
            i = 0
        if (i, j) not in index:
            index[i, j] = len(verts)
            verts.append(P(i / nu, j / nv))
        return index[i, j]
    T, UV = [], []
    for j in range(nv):
        for i in range(nu):
            q = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
            for tri in ((q[0], q[1], q[2]), (q[0], q[2], q[3])):
                ids = [vid(*c) for c in tri]
                if len(set(ids)) < 3:
                    continue
                T.append(ids)
                UV.append([UVf(c[0] / nu, c[1] / nv) for c in tri])
    return np.array(verts, float), np.array(T), np.array(UV, float)


def tube(R=2.0, H=4.0, nu=48, nv=8):
    C = 2 * pi * R
    return param_mesh(lambda s, t: (R * cos(2 * pi * s), R * sin(2 * pi * s), H * t),
                      lambda s, t: (s, t * H / C), nu, nv, wrap_u=True)


def bent(R=5.0, deg=60, L=6.0):
    arc = R * np.radians(deg)
    return param_mesh(lambda s, t: (R * sin(np.radians(deg) * (s - .5)), L * t, R * cos(np.radians(deg) * (s - .5))),
                      lambda s, t: (s * arc / max(arc, L), t * L / max(arc, L)), 24, 12)


def hull():
    return param_mesh(lambda s, t: (8 * s - 4, 6 * t - 3, (8 * s - 4) ** 2 / 24 + (6 * t - 3) ** 2 / 16),
                      lambda s, t: (s, t * 0.75), 24, 18)


def dome_latlong(R=3.0):
    return param_mesh(lambda s, t: (R * cos(t * pi / 2) * cos(2 * pi * s), R * cos(t * pi / 2) * sin(2 * pi * s),
                                    R * sin(t * pi / 2)), lambda s, t: (s, t * 0.25), 48, 12, wrap_u=True, pole=True)


def flat(w=6.0, h=4.0, mirror=False):
    return param_mesh(lambda s, t: (w * s, h * t, 0.0), lambda s, t: ((-s if mirror else s) * w / 10, t * h / 10), 12, 8)


def gap(result):
    return sum(sample.area for sample in result.uncovered) / result.total_area


def triangle_mask(size=1.0):
    """An asymmetric footprint (right triangle in the lower left), to catch mirrored islands."""
    return F.rasterize_mask([((-size / 2, -size / 2), (size / 2, -size / 2), (-size / 2, size / 2))], size, size)


class WholeCount(unittest.TestCase):
    def test_rule(self):
        self.assertEqual(F.whole_count(4.0, 1.0, 0.05), 4)           # 4.21 -> 4
        self.assertEqual(F.whole_count(12.566, 1.0, 0.05), 13)       # 13.2 -> 13 (meets: ceil 13)
        self.assertEqual(F.whole_count(4.0, 1.0, 0.35), 6)           # 6.15 -> 6
        self.assertEqual(F.whole_count(3.9, 1.0, 0.0), 4)            # never fewer than ceil
        self.assertEqual(F.whole_count(0.0, 1.0, 0.05), 1)

    def test_tube_overlap_5_percent_is_52(self):
        V, T, UV = tube()
        result = U.plan_uv(V, T, UV, 1, 1, arrangement="GRID", overlap=0.05,
                           min_gain_fraction=gap_fraction(50))
        self.assertEqual(len(result.anchors), 52)                    # 13 round x 4 (was 70)
        self.assertEqual(gap(result), 0.0)

    def test_flat_panel_uses_the_rule_too(self):
        corners = [(0, 0, 0), (6, 0, 0), (6, 4, 0), (0, 4, 0)]
        result = S.plan_panel(corners, [(0, 1, 2), (0, 2, 3)], 1, 1, overlap=0.05, arrangement="GRID")
        self.assertEqual(len(result.anchors), 24)                    # 6 x 4 (was 7 x 5 = 35)
        self.assertEqual(gap(result), 0.0)

    def test_flat_panel_measures_along_the_surface(self):
        """A bent panel's chord is shorter than its surface: parts must still meet."""
        V, T, _ = bent()
        result = S.plan_panel([tuple(v) for v in V.tolist()], [tuple(t) for t in T.tolist()], 1, 1,
                              overlap=0.05, arrangement="GRID", min_gain_fraction=0.1)
        self.assertEqual(gap(result), 0.0)


class SameAsFlatPanel(unittest.TestCase):
    """Where the flat-panel planner works, the UV planner gives the same layout."""

    def check(self, mesh, size, expected):
        V, T, UV = mesh
        uv = U.plan_uv(V, T, UV, size, size, arrangement="GRID", overlap=0.05, min_gain_fraction=0.1)
        old = S.plan_panel([tuple(v) for v in V.tolist()], [tuple(t) for t in T.tolist()], size, size,
                           overlap=0.05, arrangement="GRID", min_gain_fraction=0.1)
        self.assertEqual((len(uv.anchors), len(old.anchors)), (expected, expected))
        self.assertEqual(gap(uv), 0.0)
        self.assertEqual(uv.info["loops"], [])

    def test_bent_panel(self):        # D2-1: 42 / 12 before the whole-count rule
        self.check(bent(), 1.0, 36)
        self.check(bent(), 2.0, 9)

    def test_hull(self):              # D2-1: 63 / 20 before the whole-count rule (unchanged)
        self.check(hull(), 1.0, 63)
        self.check(hull(), 2.0, 20)


class UVAnalysis(unittest.TestCase):
    def test_tube_is_a_loop(self):
        V, T, UV = tube()
        result = U.plan_uv(V, T, UV, 1, 1, arrangement="GRID")
        self.assertEqual(result.info["islands"], 1)
        self.assertEqual(len(result.info["loops"]), 1)
        self.assertAlmostEqual(result.info["loops"][0], 2 * pi * 2.0, delta=0.05)

    def test_latlong_pole_is_not_a_seam(self):
        V, T, UV = dome_latlong()
        result = U.plan_uv(V, T, UV, 1, 1, arrangement="GRID")
        self.assertEqual(len(result.info["loops"]), 1)               # the U seam only
        self.assertFalse(any("clean loop" in w for w in result.info["warnings"]))
        self.assertTrue(any(w.startswith("UV map stretched") for w in result.info["warnings"]))
        self.assertGreater(result.info["stretch_max"], 2.0)

    def test_two_islands(self):
        """A tube cut into two UV islands (one per half) is planned per island."""
        V, T, UV = tube()
        UV = UV.copy()
        right = V[T].mean(axis=1)[:, 1] < 0
        UV[right, :, 0] += 2.0                                       # move one half away in UV
        result = U.plan_uv(V, T, UV, 1, 1, arrangement="GRID")
        self.assertEqual(result.info["islands"], 2)
        self.assertEqual(result.info["loops"], [])
        self.assertLess(gap(result), 0.01)
        self.assertEqual({anchor.region for anchor in result.anchors}, {0, 1})

    def test_no_uv_raises_no_uv_map(self):
        V, T, _ = tube()
        with self.assertRaises(U.NoUVMap) as caught:
            U.plan_uv(V, T, None, 1, 1)
        self.assertEqual(str(caught.exception), U.NO_UV)    # D2-4: no flat-panel fallback

    def test_mirrored_island_keeps_the_part_shape(self):
        """An asymmetric part covers the same on a mirrored UV island; the frame stays right-handed."""
        mask = triangle_mask()
        results = []
        for mirror in (False, True):
            V, T, UV = flat(mirror=mirror)
            result = U.plan_uv(V, T, UV, 1, 1, arrangement="GRID", mask=mask)
            results.append(result)
            for anchor in result.anchors:
                frame = np.array([anchor.tangent, anchor.bitangent, anchor.normal])
                self.assertGreater(np.linalg.det(frame), 0.99)
        self.assertEqual(len(results[0].anchors), len(results[1].anchors))
        self.assertAlmostEqual(gap(results[0]), gap(results[1]), places=6)


class FloatSink(unittest.TestCase):
    def test_float_on_a_tight_tube(self):
        V, T, UV = tube(R=1.0, H=3.0, nu=32, nv=6)
        result = U.plan_uv(V, T, UV, 1, 1, arrangement="GRID")
        info = result.info
        # at the part's edge: R (1 - cos(asin(0.5 / R))) = 0.134 m (about width^2 / 8R)
        self.assertAlmostEqual(info["worst_float"], 0.134, delta=0.015)
        self.assertEqual(info["float_count"], len(result.anchors))
        self.assertEqual(info["sink_count"], 0)
        self.assertAlmostEqual(U.suggested_scale(info, 1.0), 0.08 / info["worst_float"], places=6)

    def test_every_part_on_a_tube_gets_the_same_verdict(self):
        """Measured at the part's outline, not at the nearest sample (2026-12-10: on an R1.4 tube
        alternate columns came out pink and teal, the samples' alignment deciding)."""
        V, T, UV = tube(R=1.4, H=3.0, nu=48, nv=6)
        result = U.plan_uv(V, T, UV, 1, 1, arrangement="GRID")
        self.assertEqual(result.info["float_count"], len(result.anchors))     # true 0.092 > 0.08
        spread = result.standoff[:, 0].max() - result.standoff[:, 0].min()
        self.assertLess(spread, 0.015)

    def test_sink_inside_a_tube(self):
        V, T, UV = tube(R=1.0, H=3.0, nu=32, nv=6)
        result = U.plan_uv(V, T[:, ::-1].copy(), UV[:, ::-1].copy(), 1, 1, arrangement="GRID")
        self.assertGreater(result.info["sink_count"], 0)
        self.assertEqual(result.info["float_count"], 0)
        self.assertGreater(result.info["worst_sink"], 0.08)

    def test_gentle_tube_is_within_tolerance(self):
        V, T, UV = tube()
        result = U.plan_uv(V, T, UV, 1, 1, arrangement="GRID")
        self.assertEqual(result.info["float_count"] + result.info["sink_count"], 0)
        self.assertLess(result.standoff[:, 0].max(), 0.08)

    def test_rotation_off_the_loop_warns(self):
        V, T, UV = tube()
        turned = U.plan_uv(V, T, UV, 1, 1, arrangement="GRID", rotation=pi / 4)
        square = U.plan_uv(V, T, UV, 1, 1, arrangement="GRID", rotation=pi / 2)
        self.assertTrue(any("closed loop" in w for w in turned.info["warnings"]))
        self.assertFalse(square.info["warnings"])
        self.assertEqual(len(square.anchors), 52)                    # Rotation 90 keeps the loop fit


class EnclosedWrap(unittest.TestCase):
    def test_neighbors_wrap_across_the_seam(self):
        cells = {(0, i, j): 0 for i in range(10) for j in range(5)}
        hole = {(0, 0, 2), (0, 9, 2)}
        self.assertEqual(U._enclosed(hole, cells, {}), [])           # touches the island's edge
        groups = U._enclosed(hole, cells, {0: (0, 10)})              # round a loop: enclosed
        self.assertEqual(len(groups), 1)
        self.assertEqual(sorted(groups[0]), sorted(hole))

    def test_enclosed_gaps_get_a_part_on_a_tube(self):
        V, T, UV = tube()
        settings = dict(arrangement="GRID", overlap=0.35, min_gain_fraction=gap_fraction(0))
        result = U.plan_uv(V, T, UV, 1, 1, **settings)
        self.assertGreater(result.filled, 0)
        original = U._fill_enclosed
        try:
            U._fill_enclosed = lambda selected, covered, *a, **k: ([], covered)
            plain = U.plan_uv(V, T, UV, 1, 1, **settings)
        finally:
            U._fill_enclosed = original
        self.assertLess(gap(result), gap(plain))


class Speed(unittest.TestCase):
    def test_settings_change_reuses_the_cache(self):
        V, T, UV = flat(20.0, 20.0)
        U.clear_cache()
        before = dict(U._stats)
        U.plan_uv(V, T, UV, 1, 1, arrangement="FREE")
        U.plan_uv(V, T, UV, 1, 1, arrangement="GRID", overlap=0.2, rotation=0.3,
                  min_gain_fraction=0.02)
        self.assertEqual(U._stats["analyses"] - before["analyses"], 1)
        self.assertEqual(U._stats["samplings"] - before["samplings"], 1)
        U.plan_uv(V, T, UV, 2, 2, arrangement="GRID")                # new part size: new samples
        self.assertEqual(U._stats["analyses"] - before["analyses"], 1)
        self.assertEqual(U._stats["samplings"] - before["samplings"], 2)
        moved = V.copy()
        moved[0, 2] += 0.01                                          # an edit: new analysis
        U.plan_uv(moved, T, UV, 2, 2, arrangement="GRID")
        self.assertEqual(U._stats["analyses"] - before["analyses"], 2)


@unittest.skipIf(bpy is None, "needs bpy")
class Blender(unittest.TestCase):
    def setUp(self):
        global zk, tool, ZU
        sys.path.insert(0, os.path.dirname(ADDON))
        import ziggys_kitchen as zk
        from ziggys_kitchen import fondant_preview as tool
        from ziggys_kitchen import fondant_uv as ZU
        bpy.ops.wm.read_factory_settings(use_empty=False)
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj)
        zk.register()
        self.area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
        self.settings = bpy.context.scene.ziggys_kitchen.fondant

    def tearDown(self):
        tool.clear_report()
        zk.unregister()

    def preview(self):
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_preview(), {'FINISHED'})
        return tool._preview

    def part(self):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(20, 0, 0))
        cube = bpy.context.object
        cube["ObjectID"] = "CUBEROOM"
        return cube

    def cylinder(self, radius=2.0, depth=4.0):
        bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=radius, depth=depth, end_fill_type='NOTHING',
                                            location=(0, 0, 0))
        return bpy.context.object

    def test_default_is_uv_map(self):
        self.assertEqual(self.settings.plan_from, "UV")

    def test_reads_the_uv_map_of_a_cylinder(self):
        cylinder = self.cylinder()
        V, T, UV = ZU.mesh_arrays(cylinder, bpy.context.evaluated_depsgraph_get())
        self.assertEqual(UV.shape, (len(T), 3, 2))
        s = self.settings
        s.target, s.source, s.arrangement = cylinder, self.part(), "GRID"
        p = self.preview()
        self.assertFalse(p.error)
        self.assertEqual(p.info["planner"], "UV")
        self.assertEqual(len(p.info["loops"]), 1)
        self.assertEqual(len(p.anchors), 52)
        self.assertEqual(p.missing, 0.0)
        self.assertFalse(any("No UV map" in w for w in p.warnings))

    def test_saved_flat_panel_choice_is_ignored(self):
        """D2-4 (user, 2026-12-11): Flat Panel is no longer offered; a file saved with it plans
        from the UV map."""
        s = self.settings
        s.target, s.source, s.plan_from = self.cylinder(), self.part(), "FLAT"
        p = self.preview()
        self.assertFalse(p.error)
        self.assertEqual(p.info["planner"], "UV")

    def test_no_uv_map_falls_back_with_a_warning(self):
        mesh = bpy.data.meshes.new("NoUV")
        mesh.from_pydata([(0, 0, 0), (6, 0, 0), (6, 4, 0), (0, 4, 0)], [], [(0, 1, 2, 3)])
        obj = bpy.data.objects.new("NoUV", mesh)
        bpy.context.scene.collection.objects.link(obj)
        self.assertEqual(len(mesh.uv_layers), 0)
        s = self.settings
        s.target, s.source = obj, self.part()
        p = self.preview()
        # 2026-12-11 (user): planned from a temporary Smart UV Project unwrap, no longer as one flat
        # panel (test_fondant_uv_1211.py has the details; D2-4: no flat-panel fallback)
        self.assertIn(ZU.UNWRAPPED, p.warnings)
        self.assertGreater(len(p.anchors), 0)
        self.assertTrue(p.info["unwrapped"])
        self.assertEqual(len(mesh.uv_layers), 0)

    def test_floating_parts_are_drawn_apart_and_reported(self):
        s = self.settings
        s.target, s.source, s.arrangement = self.cylinder(radius=1.0, depth=3.0), self.part(), "GRID"
        p = self.preview()
        self.assertGreater(p.info["float_count"], 0)
        self.assertEqual(len(p.lines_float), len(p.lines_float) // 2 * 2)
        self.assertGreater(len(p.lines_float), 0)
        self.assertEqual(len(p.lines), 0)                            # every part floats on R1
        tool.finish_scale_check()                                    # D2-4: the Scale line is checked first
        text = [line for line, _alert in tool.float_sink_lines(p)]
        self.assertTrue(text[0].startswith(f"{p.info['float_count']} parts float (pink)"))
        self.assertIn("Why: the curve is too tight for the part (convex)", text)
        self.assertTrue(any(line.startswith("Scale ") for line in text))
        self.assertEqual(tool.FLOAT_COLOR[:3], (1.0, 0.3, 0.9))
        self.assertEqual(tool.SINK_COLOR[:3], (1.0, 0.12, 0.12))

    def test_gap_cells_lie_on_the_tube(self):
        s = self.settings
        s.target, s.source, s.arrangement = self.cylinder(), self.part(), "GRID"
        s.overlap, s.gap_fill = 0, 0
        bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.5, depth=0.1, location=(20, 5, 0))
        disc = bpy.context.object
        disc["ObjectID"] = "DISC_TEST"
        s.source = disc
        p = self.preview()
        self.assertGreater(len(p.gaps), 0)
        radius = np.hypot(p.gaps[:, 0], p.gaps[:, 1])
        self.assertLess(np.abs(radius - 2.0).max(), 0.1)

    def test_settings_replan_without_a_new_analysis_and_no_new_handlers(self):
        s = self.settings
        s.target, s.source = self.cylinder(), self.part()
        handlers = {name: len(getattr(bpy.app.handlers, name)) for name in (
            "depsgraph_update_post", "undo_post", "redo_post", "load_pre", "load_post", "save_pre")}
        self.preview()
        added = {name: len(getattr(bpy.app.handlers, name)) - count for name, count in handlers.items()}
        self.assertEqual(added, {"depsgraph_update_post": 1, "undo_post": 1, "redo_post": 1,
                                 "load_pre": 1, "load_post": 0, "save_pre": 0})   # as before D2
        analyses = ZU._stats["analyses"]
        for overlap in (10, 20, 30):
            s.overlap = overlap
            tool.flush()
        s.rotation = pi / 2
        tool.flush()
        self.assertEqual(ZU._stats["analyses"], analyses)
        tool.clear_report()
        self.assertIsNone(ZU._cache["mesh"])                          # memory dropped with the preview


if __name__ == "__main__":
    unittest.main()
