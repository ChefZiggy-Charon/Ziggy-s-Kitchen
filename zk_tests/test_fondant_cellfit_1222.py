"""Fondant cell fitting (2026-12-22): one part per cell of the surface, outer faces flush with it,
every part its own uniform scale, full coverage by default (fondant_surface.py). Coverage is
checked with an independent ray test along the surface's own normals against the real part meshes.

Needs bpy. Run in the container with ZK_ADDON pointing at a copy in a folder named ziggys_kitchen."""
import os
import sys
import unittest
from math import cos, pi, sin
from pathlib import Path

ADDON = os.environ.get("ZK_ADDON") or str(Path(__file__).absolute().parents[1] / "ziggys_kitchen")

try:
    import bpy
    import numpy as np
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
except ImportError:
    bpy = None


def sheet(point, nu, nv, size_u, size_v):
    """Grid mesh of point(u, v) with UVs in meters: V, T, UV per triangle corner."""
    V = np.array([point(size_u * i / nu, size_v * j / nv) for i in range(nu + 1) for j in range(nv + 1)])
    uv = np.array([(size_u * i / nu, size_v * j / nv) for i in range(nu + 1) for j in range(nv + 1)])
    quads = [(i * (nv + 1) + j, (i + 1) * (nv + 1) + j, (i + 1) * (nv + 1) + j + 1, i * (nv + 1) + j + 1)
             for i in range(nu) for j in range(nv)]
    T = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))])
    return V, T, uv[T]


def flat(w=6.0, h=4.0):
    return sheet(lambda u, v: (u, v, 0.0), 12, 8, w, h)


def bend(radius, w=6.0, h=4.0):
    return sheet(lambda u, v: (radius * sin(u / radius), v, radius * cos(u / radius)), 72, 8, w, h)


def folds(w=8.0, h=3.0, turn=0.9, period=2.0, soft=0.12):
    """A zigzag with rounded folds, its length kept on the UV map."""
    steps, x, z, path = 320, 0.0, 0.0, []
    for i in range(steps + 1):
        path.append((x, z))
        at = (i + 0.5) * w / steps
        phase = (at / period) % 2
        away = min(phase, abs(phase - 1), 2 - phase) * period      # distance to the nearest fold
        slope = turn * (1 if phase < 1 else -1) * min(1.0, away / soft)
        x, z = x + cos(slope) * w / steps, z + sin(slope) * w / steps
    return sheet(lambda u, v: (path[round(u / w * steps)][0], v, path[round(u / w * steps)][1]),
                 steps, 6, w, h)


def saddle():
    return sheet(lambda u, v: (u - 4, v - 3, (u - 4) ** 2 / 14 - (v - 3) ** 2 / 10), 32, 24, 8.0, 6.0)


def box(length, width, thick):
    x, y, z = length / 2, width / 2, thick
    V = np.array([(a, b, c) for c in (0, z) for b in (-y, y) for a in (-x, x)], float)
    quads = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
    return V, np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))])


def disc(radius=0.5, thick=0.1, sides=32):
    ring = [(radius * cos(2 * pi * k / sides), radius * sin(2 * pi * k / sides)) for k in range(sides)]
    V = np.array([(x, y, z) for z in (0, thick) for x, y in ring] + [(0, 0, 0), (0, 0, thick)])
    T = []
    for k in range(sides):
        n = (k + 1) % sides
        T += [(2 * sides, n, k), (2 * sides + 1, sides + k, sides + n), (k, n, sides + n), (k, sides + n, sides + k)]
    return V, np.array(T)


def placed(result, part, plate, anchors=None):
    """World triangles of the real part meshes."""
    V, T = part
    local = V - np.array(plate.center)
    made, faces = [], []
    for k, a in enumerate(anchors or result.anchors):
        frame = np.array([a.tangent, a.bitangent, a.normal]) * a.size
        made.append(local @ frame + np.array(a.position))
        faces.append(T + k * len(V))
    return np.concatenate(made), np.concatenate(faces)


def open_share(target, triangles, reach, count=3000):
    """Share of area-even points on the target whose own normal meets no part within reach."""
    V, T = target[0], target[1]
    P = V[T]
    cross = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    size = np.linalg.norm(cross, axis=1)
    rng = np.random.default_rng(5)
    k = np.searchsorted(np.cumsum(size), (np.arange(count) + rng.random(count)) / count * size.sum())
    k = np.minimum(k, len(T) - 1)
    r = rng.random((count, 2))
    r = np.where(r.sum(1, keepdims=True) > 1, 1 - r, r)
    X = P[k, 0] + r[:, :1] * (P[k, 1] - P[k, 0]) + r[:, 1:] * (P[k, 2] - P[k, 0])
    N = cross[k] / size[k][:, None]
    tree = BVHTree.FromPolygons(triangles[0].tolist(), triangles[1].tolist(), all_triangles=True)
    missed = sum(tree.ray_cast(Vector(x + n * 5e-4), Vector(n), reach)[0] is None
                 for x, n in zip(X, N))
    return missed / count


class Layout:
    """Records what fondant_preview.draw puts in the panel (panel layout does not run headless)."""

    def __init__(self, log=None):
        self.log = [] if log is None else log
        self.alert = False

    def row(self, **_kw):
        return Layout(self.log)

    def prop(self, _data, name, **_kw):
        self.log.append(("prop", name))

    def label(self, text="", **_kw):
        self.log.append(("label", text))

    def operator(self, idname, **_kw):
        self.log.append(("operator", idname))


@unittest.skipIf(bpy is None, "needs bpy")
class Base(unittest.TestCase):
    def setUp(self):
        global zk, tool, M, S, U
        sys.path.insert(0, os.path.dirname(ADDON))
        import ziggys_kitchen as zk
        from ziggys_kitchen import fondant_mix as M
        from ziggys_kitchen import fondant_preview as tool
        from ziggys_kitchen import fondant_surface as S
        from ziggys_kitchen import fondant_uv as U
        bpy.ops.wm.read_factory_settings(use_empty=False)
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj)
        zk.register()
        U.clear_cache()
        self.area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
        self.settings = bpy.context.scene.ziggys_kitchen.fondant

    def tearDown(self):
        tool.clear_report()
        zk.unregister()

    def link(self, name, V, T, UV=None):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(np.asarray(V).tolist(), [], np.asarray(T).tolist())
        if UV is not None:
            mesh.uv_layers.new(name="UVMap").uv.foreach_set("vector", np.asarray(UV, np.float32).ravel())
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        return obj

    def part(self, V, T, location=(30, 0, 0)):
        obj = self.link("Part", V, T)
        obj["ObjectID"] = "PART_TEST"
        obj.location = location
        bpy.context.view_layer.update()
        return obj

    def preview(self):
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_preview(), {'FINISHED'})
        return tool._preview


class Plate(Base):
    def test_a_panel_is_its_own_outer_face(self):
        V, T = box(1.5, 0.6, 0.2)
        plate = S.outer_plate(V, T)
        self.assertAlmostEqual(plate.length, 1.5, delta=0.02)
        self.assertAlmostEqual(plate.width, 0.6, delta=0.01)
        self.assertAlmostEqual(plate.center[2], 0.2)
        self.assertIsNone(plate.solid)
        self.assertGreater(plate.flat, 0.95)

    def test_a_knob_on_the_face_does_not_count(self):
        V, T = box(1.5, 0.6, 0.2)
        knob, faces = box(0.1, 0.1, 0.1)
        V, T = np.concatenate([V, knob + (0.5, 0.2, 0.2)]), np.concatenate([T, faces + len(V)])
        plate = S.outer_plate(V, T)
        self.assertAlmostEqual(plate.center[2], 0.2, places=3)

    def test_a_disc_keeps_its_round_face(self):
        plate = S.outer_plate(*disc())
        self.assertAlmostEqual(plate.length, 2 ** -0.5, delta=0.06)     # the square inside it
        self.assertAlmostEqual(plate.flat, pi / 4, delta=0.08)
        x = np.array([0.0, 0.45, 0.36, 0.45])
        y = np.array([0.45, 0.0, 0.36, 0.45])
        self.assertEqual(plate.holds(x, y, 1.0).tolist(), [True, True, False, False])
        self.assertEqual(plate.holds(x * 2, y * 2, 2.0).tolist(), [True, True, False, False])


class Coverage(Base):
    """The study's failure: gaps at bends that the panel's figure did not show."""
    PARTS = {"panel": lambda: box(0.9, 0.38, 0.12), "square": lambda: box(0.6, 0.6, 0.1),
             "disc": lambda: disc(0.35)}

    def check(self, target, part, scale_most=1.02, **settings):
        plate = S.outer_plate(*part)
        result = S.plan_cells(*target, plate, **settings)
        anchors, _raised, _most = M.step_heights(result.anchors, plate)
        measured = open_share(target, placed(result, part, plate, anchors), 0.45 * plate.smaller)
        self.assertLessEqual(measured, 0.001)
        self.assertAlmostEqual(result.info["missing"], measured, delta=0.001)
        for a in result.anchors:
            frame = np.array([a.tangent, a.bitangent, a.normal])
            self.assertTrue(np.allclose(frame @ frame.T, np.eye(3), atol=1e-6))
            self.assertAlmostEqual(np.linalg.det(frame), 1.0, places=6)
            self.assertTrue(0 < a.size <= scale_most, a.size)
        return result

    def test_every_shape_with_every_part(self):
        for name, target in (("flat", flat()), ("bend", bend(1.2)), ("folds", folds()), ("saddle", saddle())):
            for kind, make in self.PARTS.items():
                with self.subTest(target=name, part=kind):
                    self.check(target, make())

    def test_overlap_keeps_the_cover_closed(self):
        counts = []
        for overlap in (0.0, 0.05, 0.3, 0.5):
            counts.append(len(self.check(folds(), box(0.9, 0.38, 0.12), overlap=overlap).anchors))
        self.assertEqual(counts, sorted(counts))

    def test_rotation_keeps_the_cover_closed(self):
        for turn in (0.3, pi / 4, pi / 2):
            with self.subTest(turn=turn):
                self.check(bend(1.2), box(0.9, 0.38, 0.12), rotation=turn)

    def test_outer_faces_are_flush(self):
        part = box(0.9, 0.38, 0.12)
        result = self.check(flat(), part)
        for a in result.anchors:
            self.assertAlmostEqual(a.position[2], S.LIFT, places=6)
        self.assertAlmostEqual(float(result.standoff.max()), S.LIFT, places=6)

    def test_a_flat_panel_takes_whole_parts(self):
        result = self.check(flat(), box(1.0, 1.0, 0.2))
        self.assertEqual(len(result.anchors), 24)
        self.assertGreater(min(a.size for a in result.anchors), 0.95)

    def test_parts_overlap_by_the_chosen_share(self):
        """Not only more, smaller parts: on a flat panel each part grows over its neighbors."""
        result = self.check(flat(), box(1.0, 1.0, 0.2), overlap=0.3)
        self.assertGreater(min(a.size for a in result.anchors), 0.95)
        columns = sorted({round(a.position[0], 2) for a in result.anchors})
        self.assertLess(max(np.diff(columns)), 0.85)

    def test_tight_curves_get_smaller_parts(self):
        gentle = self.check(bend(6.0), box(0.6, 0.6, 0.1))
        tight = self.check(bend(0.5, w=1.5), box(0.6, 0.6, 0.1))
        self.assertGreater(min(a.size for a in gentle.anchors), 0.9)
        self.assertLess(max(a.size for a in tight.anchors), 0.9)
        self.assertEqual(tight.info["proud_count"], 0)

    def test_long_parts_lie_along_the_flat_direction(self):
        """What Auto Turn did, without a setting."""
        result = self.check(bend(1.0, w=3.0), box(1.2, 0.4, 0.1))
        along = np.array([abs(a.tangent[1]) for a in result.anchors])
        self.assertGreater(along.min(), 0.99)


class Settings(Base):
    def test_gap_fill_mapping(self):
        self.assertEqual(tool.skip_share(100), 0.0)
        self.assertAlmostEqual(tool.skip_share(75), 0.0125)
        self.assertAlmostEqual(tool.skip_share(50), 0.05)
        self.assertAlmostEqual(tool.skip_share(0), 0.2)

    def test_skipping_slivers_is_reported(self):
        """A panel 2.04 parts wide needs a third column that hides almost nothing."""
        target = sheet(lambda u, v: (u, v * (1 + 0.15 * u / 6), 0.0), 24, 8, 6.0, 1.0)
        plate = S.outer_plate(*box(1.0, 1.0, 0.1))
        full = S.plan_cells(*target, plate)
        less = S.plan_cells(*target, plate, skip=0.2)
        self.assertEqual(full.info["missing"], 0.0)
        self.assertLess(len(less.anchors), len(full.anchors))
        self.assertGreater(less.info["missing"], 0.0)
        self.assertAlmostEqual(sum(s.area for s in less.uncovered) / less.total_area,
                               less.info["missing"], places=9)

    def test_too_many_parts_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            S.plan_cells(*flat(60, 40), S.outer_plate(*box(0.3, 0.3, 0.1)))
        self.assertEqual(str(caught.exception), U.TOO_LARGE)

    def test_defaults_and_old_files(self):
        """Full coverage by default. Older files keep their old values under the old names; the two
        settings whose meaning changed have new ones, so an old value can't reach the planner."""
        s = self.settings
        self.assertEqual((s.fill, s.overlap, s.scale, s.turn), (100, 5, 1, 0))
        for name in ("plan_from", "fill_poles", "auto_turn", "mixed_sizes", "arrangement", "rotation",
                     "gap_fill"):
            self.assertTrue(hasattr(s, name), name)
        log = Layout()
        tool.draw(log, bpy.context)
        self.assertEqual([name for kind, name in log.log if kind == "prop"],
                         ["target", "flip", "source", "axis", "turn", "scale", "overlap", "fill",
                          "overhang", "follow"])    # (flip, overhang, follow: mesh selection, 2026-12-22)
        s.target, s.source = self.link("Flat", *flat()), self.part(*box(1.0, 1.0, 0.2))
        s.gap_fill, s.rotation, s.arrangement, s.mixed_sizes = 0, 0.7, "GRID", True
        p = self.preview()
        self.assertEqual((len(p.anchors), p.missing), (24, 0.0))


class Meshes(Base):
    PART = staticmethod(lambda: box(0.9, 0.38, 0.12))

    def test_split_vertices_are_joined(self):
        V, T, UV = saddle()
        plate = S.outer_plate(*self.PART())
        whole = S.plan_cells(V, T, UV, plate)
        loose = S.plan_cells(V[T].reshape(-1, 3), np.arange(3 * len(T)).reshape(-1, 3), UV, plate)
        self.assertEqual(len(whole.anchors), len(loose.anchors))
        self.assertEqual(loose.info["islands"], 1)

    def test_parts_meet_at_a_sharp_edge(self):
        """An L of two flat faces: no part spans the edge, and neither face is taken for a curve."""
        target = sheet(lambda u, v: (min(u, 3.0), v, -max(u - 3.0, 0.0)), 2, 1, 6.0, 4.0)
        plate = S.outer_plate(*box(1.0, 1.0, 0.1))
        result = S.plan_cells(*target, plate)
        self.assertEqual(result.info["islands"], 2)
        self.assertEqual(len(result.anchors), 24)
        for a in result.anchors:
            self.assertGreater(max(np.abs(a.normal)), 0.9999)

    def test_islands_that_fold_over_themselves_are_split(self):
        V, T, UV = sheet(lambda u, v: (u, v, 0.8 * abs(u - 3)), 24, 8, 6.0, 4.0)
        UV = UV.copy()
        UV[..., 0] = np.minimum(UV[..., 0], 6.0 - UV[..., 0])          # both halves on one spot
        original, U.SHARP = U.SHARP, pi
        try:
            U.clear_cache()
            mesh = U.analyze(V, T, UV)
            self.assertEqual(len(mesh.islands), 1)
            self.assertEqual(len(U.sample(mesh, 0.05).islands), 2)
            part = self.PART()
            plate = S.outer_plate(*part)
            result = S.plan_cells(V, T, UV, plate)
        finally:
            U.SHARP = original
        self.assertLessEqual(open_share((V, T), placed(result, part, plate), 0.17), 0.001)

    def test_mirrored_target_faces_outward(self):
        V, T, UV = bend(2.0)
        target = self.link("Mirrored", V, T, UV)
        target.scale = (1, -1, 1)
        s = self.settings
        s.target, s.source = target, self.part(*self.PART())
        bpy.context.view_layer.update()
        p = self.preview()
        self.assertFalse(p.error)
        outward = [a.position[0] * a.normal[0] + a.position[2] * a.normal[2] for a in p.anchors]
        self.assertGreater(min(outward), 0)
        self.assertEqual(p.missing, 0.0)

    def test_loose_triangles_without_a_uv_map(self):
        """A downloaded model with every edge split: welded before the temporary unwrap."""
        V, T, _UV = bend(2.0)
        s = self.settings
        s.target = self.link("Loose", V[T].reshape(-1, 3), np.arange(3 * len(T)).reshape(-1, 3))
        s.source = self.part(*self.PART())
        p = self.preview()
        self.assertFalse(p.error)
        self.assertIn(U.UNWRAPPED, p.warnings)
        self.assertEqual(p.missing, 0.0)
        self.assertLess(p.info["islands"], 10)
        self.assertLess(len(p.anchors), 200)

    def test_a_uv_map_that_misses_the_surface_is_not_used(self):
        V, T, UV = flat()
        UV = UV.copy()
        UV[: len(UV) // 4] = 0.0
        s = self.settings
        s.target, s.source = self.link("Partly", V, T, UV), self.part(*box(1.0, 1.0, 0.2))
        p = self.preview()
        self.assertIn(U.PARTLY_MAPPED, p.warnings)
        self.assertEqual((len(p.anchors), p.missing), (24, 0.0))
        self.assertEqual(len(s.target.data.uv_layers), 1)

    def test_a_few_unmapped_faces_count_as_uncovered(self):
        V, T, UV = sheet(lambda u, v: (u, v, 0.0), 20, 20, 6.0, 4.0)
        UV = UV.copy()
        UV[0] = 0.0
        result = S.plan_cells(V, T, UV, S.outer_plate(*box(1.0, 1.0, 0.2)))
        self.assertAlmostEqual(result.total_area, 24.0, places=6)
        self.assertGreaterEqual(result.info["missing"], 0.9 / len(T))


class UnwrapHandlers(Base):
    """User crash 2026-12-22 (and 2026-12-11): Outliner Pro's depsgraph handler ran
    outliner.show_active while the temporary unwrap toggled Edit Mode; Blender 5.3.1 segfaults.
    No add-on's depsgraph handler may be called with the temporary scene."""
    LISTS = "depsgraph_update_pre", "depsgraph_update_post"

    def setUp(self):
        super().setUp()
        self.seen = []
        self.mine = [lambda scene, *_: self.seen.append(scene.name) for _name in self.LISTS]
        for name, handler in zip(self.LISTS, self.mine):
            getattr(bpy.app.handlers, name).insert(0, handler)
        self.before = [list(getattr(bpy.app.handlers, name)) for name in self.LISTS]

    def tearDown(self):
        for name, handler in zip(self.LISTS, self.mine):
            getattr(bpy.app.handlers, name).remove(handler)
        super().tearDown()

    def handlers(self):
        return [list(getattr(bpy.app.handlers, name)) for name in self.LISTS]

    def test_no_handler_sees_the_temporary_scene(self):
        V, T, _UV = bend(2.0)
        target = self.link("NoUV", V, T)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        self.seen.clear()
        unwraps = U._stats["unwraps"]
        _V, _T, UV, warnings = U.target_mesh(target, depsgraph)
        self.assertEqual(U._stats["unwraps"], unwraps + 1)
        self.assertIsNotNone(UV)
        self.assertIn(U.UNWRAPPED, warnings)
        self.assertEqual(self.seen, [])
        self.assertEqual(self.handlers(), self.before)       # all back, in the same order
        target.location.x += 1
        bpy.context.view_layer.update()
        self.assertEqual(self.seen, [bpy.context.scene.name] * 2)      # and called again

    def test_handlers_come_back_after_an_error(self):
        real = U._unwrap_in_scene

        def fails(_obj, _depsgraph):
            self.assertEqual(self.handlers(), [[], []])
            raise U.NoUVMap(U.NO_UV)
        U._unwrap_in_scene = fails
        try:
            with self.assertRaises(U.NoUVMap):
                U._temporary_unwrap(None, None)
        finally:
            U._unwrap_in_scene = real
        self.assertEqual(self.handlers(), self.before)


class Place(Base):
    def test_placed_parts_are_uniform_flush_and_cover(self):
        target, part = folds(), box(0.9, 0.38, 0.12)
        s = self.settings
        s.target, s.source = self.link("Folds", *target), self.part(*part)
        s.source.rotation_euler = (0.4, 0.2, 1.0)            # the source's own turn does not matter
        s.source.scale = (0.8, 0.8, 0.8)
        bpy.context.view_layer.update()
        s.scale = 1.25
        p = self.preview()
        sizes = [a.size for a in p.anchors]
        self.assertGreater(max(sizes) - min(sizes), 0.05)
        self.assertEqual(bpy.ops.zk.fondant_commit(), {'FINISHED'})
        bpy.context.view_layer.update()
        V, T, scales = [], [], []
        for k, obj in enumerate(bpy.data.collections["Fondant Folds"].objects):
            scale = obj.matrix_world.to_scale()
            self.assertAlmostEqual(min(scale), max(scale), places=4)
            self.assertGreater(obj.matrix_world.determinant(), 0)
            scales.append(scale[0])
            V.append(np.array([obj.matrix_world @ v.co for v in obj.data.vertices]))
            T.append(part[1] + k * len(part[0]))
        self.assertTrue(np.allclose(sorted(scales), sorted(sizes), atol=1e-4))
        self.assertLessEqual(open_share(target, (np.concatenate(V), np.concatenate(T)), 0.17), 0.001)

    def test_overlapping_parts_get_their_own_heights(self):
        plate = S.outer_plate(*box(1.1, 0.9, 0.1))
        result = S.plan_cells(*flat(), plate, overlap=0.2)

        def flickering(anchors):
            bad = 0
            for i, a in enumerate(anchors):
                for b in anchors[:i]:
                    d = np.abs(np.subtract(a.position, b.position))
                    span = (a.size + b.size) / 2
                    along = abs(a.tangent[0])
                    size = (1.1, 0.9) if along > 0.5 else (0.9, 1.1)
                    bad += d[2] < 0.0009 and d[0] < size[0] * span - 0.002 and d[1] < size[1] * span - 0.002
            return bad
        self.assertGreater(flickering(result.anchors), 0)
        stepped, raised, highest = M.step_heights(result.anchors, plate)
        self.assertEqual(flickering(stepped), 0)
        self.assertGreater(raised, 0)
        self.assertLess(highest, 0.01)

    def test_parts_that_only_touch_stay_put(self):
        from ziggys_kitchen.fondant import Anchor
        plate = S.outer_plate(*box(1.0, 1.0, 0.1))
        row = tuple(Anchor((k, 0.0, 0.0), (1, 0, 0), (0, 1, 0), (0, 0, 1)) for k in range(4))
        self.assertEqual(M.step_heights(row, plate)[1], 0)


def pink(preview):
    """The parts drawn pink."""
    colors = preview.parts.places[:preview.parts.count, 3, :3]
    return colors[colors[:, 0] > 1.5 * colors[:, 1]]


class Report(Base):
    def test_report_matches_the_plan(self):
        s = self.settings
        s.target, s.source = self.link("Flat", *flat()), self.part(*box(1.0, 1.0, 0.2))
        p = self.preview()
        text = [line for line, _alert in tool.report_lines(p)]
        self.assertIn(f"{len(p.anchors)} placements, {p.part_count} NMS parts", text)
        self.assertIn("0.00% of the surface uncovered (orange)", text)
        self.assertFalse(any(alert for _line, alert in tool.report_lines(p)))
        self.assertEqual(len(pink(p)), 0)
        self.assertEqual(len(p.gaps), 0)

    def test_parts_that_stand_off_are_pink(self):
        saved, S.STANDOFF_MOST, S.ROUNDS = (S.STANDOFF_MOST, S.ROUNDS), 0.3, 0
        try:                                                 # a strict limit, and no second cut
            s = self.settings
            s.target, s.source = self.link("Bend", *bend(1.2)), self.part(*box(0.9, 0.38, 0.12))
            p = self.preview()
        finally:
            S.STANDOFF_MOST, S.ROUNDS = saved
        self.assertGreater(p.info["proud_count"], 0)
        self.assertEqual(len(pink(p)), p.info["proud_count"])
        line, alert = next((t, a) for t, a in tool.report_lines(p) if "(pink)" in t)
        self.assertTrue(alert)
        self.assertIn(f"{p.info['worst_standoff']:.2f} m off the surface", line)

    def test_no_background_cost_when_cleared(self):
        names = ("depsgraph_update_post", "undo_post", "redo_post", "load_pre", "load_post", "save_pre",
                 "save_post")
        before = [len(getattr(bpy.app.handlers, name)) for name in names]
        s = self.settings
        s.target, s.source = self.link("Folds", *folds()), self.part(*box(0.9, 0.38, 0.12))
        self.preview()
        added = [len(getattr(bpy.app.handlers, name)) - count for name, count in zip(names, before)]
        self.assertEqual(added, [1, 1, 1, 1, 0, 1, 1])       # (saving: 2026-12-22, for the redo)
        analyses, samplings = U._stats["analyses"], U._stats["samplings"]
        shapes = tool._stats["shapes"]
        for name, value in (("overlap", 20), ("fill", 60), ("turn", 0.4)):
            setattr(s, name, value)
            tool.flush()
        self.assertEqual((U._stats["analyses"], U._stats["samplings"]), (analyses, samplings))
        s.scale = 0.9                                        # new samples, the same outer face
        tool.flush()
        self.assertEqual((U._stats["analyses"], U._stats["samplings"]), (analyses, samplings + 1))
        self.assertEqual(tool._stats["shapes"], shapes)
        tool.clear_report()
        self.assertEqual([len(getattr(bpy.app.handlers, name)) for name in names], before)
        self.assertFalse(bpy.app.timers.is_registered(tool._replan))
        self.assertIsNone(U._cache["mesh"])

    def test_a_slow_plan_waits_longer(self):
        s = self.settings
        s.target, s.source = self.link("Flat", *flat()), self.part(*box(1.0, 1.0, 0.2))
        self.preview()
        waits = []

        class Timers:
            register = staticmethod(lambda _f, first_interval=0.0: waits.append(first_interval))
            is_registered = staticmethod(lambda _f: False)
        real, tool.bpy = tool.bpy, type("bpy", (), {"app": type("app", (), {"timers": Timers})})
        try:
            for seconds in (0.05, 0.6, 5.0):
                tool._stats["seconds"] = seconds
                tool._schedule()
        finally:
            tool.bpy = real
        self.assertEqual(waits, [tool.REPLAN_DELAY, 0.6, tool.REPLAN_DELAY_MOST])


if __name__ == "__main__":
    unittest.main()
