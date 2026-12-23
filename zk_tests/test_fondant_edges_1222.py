"""Fondant Follow Edges (2026-12-22): courses of parts along the target's straight open edges
(fondant_edges.py, fondant_surface._along_edges), two UV maps per picked area, and Pick Area's
highlight showing through placed parts.

PANEL is the user's own panel from the screenshot of 2026-12-22, whose parts stepped along its edges.

Needs bpy. Run in the container with ZK_ADDON pointing at a copy in a folder named ziggys_kitchen."""
import sys
import types
import unittest
from math import cos, degrees, pi, radians, sin

import test_fondant_areas_1222 as areas
import test_fondant_cellfit_1222 as cellfit
from test_fondant_areas_1222 import split
from test_fondant_cellfit_1222 import Base, box, disc, flat, open_share, placed, sheet

try:
    import bpy
    import numpy as np
    from mathutils import Vector
    from mathutils.geometry import tessellate_polygon
except ImportError:
    bpy = None

PART = (0.80, 0.335, 0.10)
Viewport = areas.List.__bases__[0]                 # (test_fondant_areas_1222 deletes the name)


def polygon(points):
    """A flat target with this outline (counterclockwise), its UVs in meters."""
    V = np.array([(x, y, 0.0) for x, y in points])
    T = np.array(tessellate_polygon([[Vector(p) for p in V]]))
    up = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])[:, 2]
    T = np.where((up < 0)[:, None], T[:, ::-1], T)
    return V, T, V[T][:, :, :2]


def turned(points, angle):
    return [(x * cos(angle) - y * sin(angle), x * sin(angle) + y * cos(angle)) for x, y in points]


PANEL = [(0.0, 0.129), (4.309, 0.0), (5.734, 1.279), (5.263, 2.048), (0.18, 1.79)]
SHAPES = {
    "panel": PANEL,
    "triangle": [(0, 0), (5, 0), (1.2, 3.6)],
    "wing": [(0, 0), (6, 0.9), (6, 1.6), (3.5, 2.4), (0, 2.9)],
    "notch": turned([(0, 0), (4, 0), (4, 1.5), (1.8, 1.5), (1.8, 4), (0, 4)], -0.3),
    "chevron": [(0, 0), (2.5, 1.2), (5, 0), (5, 1.6), (2.5, 2.9), (0, 1.6)],
    "cut corners": [(0, 0), (3.6, 0), (4, 0.4), (4, 2.6), (3.4, 3.2), (0.3, 3.2), (0, 2.9)],
    "disc": [(1.8 * cos(2 * pi * k / 64), 1.8 * sin(2 * pi * k / 64)) for k in range(64)]}


def past_edge(target, result, plate):
    """Surface of the parts' footprints outside a flat target (m2)."""
    V, T = target[:2]
    g = (np.arange(24) + 0.5) / 24
    x, y = (a.ravel() for a in np.meshgrid(plate.low[0] + g * plate.size[0], plate.low[1] + g * plate.size[1]))
    total = 0.0
    for a in result.anchors:
        at = (np.array(a.position) + x[:, None] * a.size * np.array(a.tangent)
              + y[:, None] * a.size * np.array(a.bitangent))[:, :2]
        inside = np.zeros(len(at), bool)
        for t in V[T][:, :, :2]:
            side = [(q - p)[0] * (at - p)[:, 1] - (q - p)[1] * (at - p)[:, 0]
                    for p, q in zip(t, np.roll(t, -1, 0))]
            inside |= np.min(side, 0) >= -1e-9
        total += (~inside).mean() * a.size ** 2 * plate.size[0] * plate.size[1]
    return total


class Runs(Base):
    def runs(self, points, part=PART):
        from ziggys_kitchen import fondant_edges as E
        plate = cellfit.S.outer_plate(*box(*part))
        mesh = cellfit.U.analyze(*polygon(points))
        return E.straight_runs(mesh, mesh.islands, plate).get(0, [])

    def test_the_users_panel_has_five_straight_edges(self):
        runs = self.runs(PANEL)
        self.assertEqual(len(runs), 5)
        self.assertEqual([r.length for r in runs], sorted((r.length for r in runs), reverse=True))
        self.assertAlmostEqual(sum(r.length for r in runs), 13.87, delta=0.05)
        self.assertTrue(all(r.before > 0.5 and r.after > 0.5 for r in runs))       # no notches

    def test_a_notch_turns_the_other_way(self):
        runs = self.runs(SHAPES["notch"])
        self.assertEqual(len(runs), 6)
        self.assertEqual(sum(r.before < 0 for r in runs), 1)
        self.assertEqual(sum(r.after < 0 for r in runs), 1)

    def test_small_wobble_is_straight_and_a_ragged_edge_is_not(self):
        def edge(size):          # a saw along the lower side
            return [(k * 0.1, size * (k % 2)) for k in range(41)] + [(4, 3), (0, 3)]
        smooth, ragged = self.runs(edge(0.01)), self.runs(edge(0.15))
        self.assertEqual(len(smooth), 4)
        self.assertLessEqual(max(r.bulge for r in smooth), 0.0101)
        self.assertEqual(len(ragged), 3)

    def test_vertices_along_a_line_make_one_run(self):
        V, T, UV = sheet(lambda u, v: (u, v, 0.0), 12, 8, 6.0, 4.0)
        from ziggys_kitchen import fondant_edges as E
        mesh = cellfit.U.analyze(*split(V, T), UV)
        runs = E.straight_runs(mesh, mesh.islands, cellfit.S.outer_plate(*box(*PART)))[0]
        self.assertEqual(sorted(round(r.length, 3) for r in runs), [4.0, 4.0, 6.0, 6.0])


class Planned(Base):
    def plan(self, target, part=None, **settings):
        part = box(*PART) if part is None else part
        plate = cellfit.S.outer_plate(*part)
        result = cellfit.S.plan_cells(*target, plate, **settings)
        anchors, _raised, _most = cellfit.M.step_heights(result.anchors, plate)
        self.assertLessEqual(open_share(target, placed(result, part, plate, anchors),
                                        0.45 * plate.smaller), 0.001)
        self.assertLessEqual(result.info["missing"], 0.0005)
        return result, plate


class Follow(Planned):
    def test_parts_stop_stepping_and_the_cover_stays_closed(self):
        for name, points in SHAPES.items():
            with self.subTest(name):
                target = polygon(points)
                stepped, plate = self.plan(target)
                followed, _plate = self.plan(target, follow=True)
                before, after = past_edge(target, stepped, plate), past_edge(target, followed, plate)
                self.assertLess(after, 0.5 * before)
                self.assertLess(len(followed.anchors), 1.25 * len(stepped.anchors))

    def test_the_users_panel(self):
        target = polygon(PANEL)
        result, plate = self.plan(target, follow=True)
        self.assertLess(past_edge(target, result, plate), 0.03)       # 0.6 to 0.7 without
        self.assertLessEqual(len(result.anchors), 47)                 # as many as his test build used
        ends = np.array(PANEL)
        edges = [degrees(np.arctan2(*(q - p)[::-1])) % 180 for p, q in zip(ends, np.roll(ends, -1, 0))]
        lies = np.array([degrees(np.arctan2(a.tangent[1], a.tangent[0])) % 180 for a in result.anchors])
        for angle in edges:                                           # every edge has parts along it
            apart = np.abs((lies - angle + 90) % 180 - 90)
            self.assertTrue((np.minimum(apart, 90 - apart) < 0.1).any(), angle)

    def test_other_parts_and_overlap(self):
        for kind, part in (("square", box(0.6, 0.6, 0.1)), ("disc", disc(0.35))):
            for name in ("panel", "notch", "wing"):
                with self.subTest(part=kind, target=name):
                    self.plan(polygon(SHAPES[name]), part, follow=True)
        for overlap in (0.0, 0.3):
            with self.subTest(overlap=overlap):
                self.plan(polygon(PANEL), follow=True, overlap=overlap)

    def test_rotation_turns_the_rows_not_the_edges(self):
        target = polygon(PANEL)
        for turn in (radians(2.3), 0.6):
            with self.subTest(turn=turn):
                result, plate = self.plan(target, follow=True, rotation=turn)
                self.assertLess(past_edge(target, result, plate), 0.06)

    def test_mirrored_maps_and_the_other_side(self):
        """Inward is another way round on a mirrored map, and seen from the back."""
        for name in ("panel", "notch"):
            V, T, UV = polygon(SHAPES[name])
            mirrored = UV * (-1, 1)
            for case, target in (("mirrored", (V, T, mirrored)), ("back", (V, T[:, ::-1], UV[:, ::-1])),
                                 ("both", (V, T[:, ::-1], mirrored[:, ::-1]))):
                with self.subTest(target=name, case=case):
                    result, plate = self.plan(target, follow=True)
                    self.assertLess(past_edge((V, T), result, plate), 0.04)

    def test_edges_the_rows_follow_change_nothing(self):
        for target in (flat(), cellfit.bend(1.2), cellfit.folds()):
            off, on = self.plan(target)[0], self.plan(target, follow=True)[0]
            self.assertEqual(len(off.anchors), len(on.anchors))
            self.assertFalse(any(a.edge for a in on.anchors))

    def test_on_a_curved_surface(self):
        """The panel's outline cut from a cylinder: the outline stays, the surface bends away."""
        V, T, UV = polygon(PANEL)
        for _again in range(5):                                       # fine enough to bend
            middle = (V[T] + V[np.roll(T, -1, 1)]) / 2
            corner = np.concatenate([V[T], middle], 1)
            V = corner[:, [0, 3, 5, 3, 1, 4, 5, 4, 2, 3, 4, 5]].reshape(-1, 3)
            T = np.arange(len(V)).reshape(-1, 3)
        UV = V[T][:, :, :2]
        V = np.stack([2.5 * np.sin(V[:, 0] / 2.5), V[:, 1], 2.5 * np.cos(V[:, 0] / 2.5)], 1)
        result, _plate = self.plan((V, T, UV), follow=True)
        self.assertGreater(sum(a.edge for a in result.anchors), 8)

    def test_a_strip_hardly_wider_than_a_part_is_left_alone(self):
        target = polygon([(0, 0), (4, 0.25), (4, 0.65), (0, 0.4)])
        off, on = self.plan(target)[0], self.plan(target, follow=True)[0]
        self.assertLessEqual(len(on.anchors), 1.5 * len(off.anchors) + 2)

    def test_courses_lie_over_the_ends_of_the_rows(self):
        result, plate = self.plan(polygon(PANEL), follow=True, overlap=0.1)
        anchors, _raised, highest = cellfit.M.step_heights(result.anchors, plate)
        edge = [a.edge for a in anchors]
        self.assertEqual(edge, sorted(edge))                          # listed last
        self.assertTrue(any(edge) and not all(edge))
        self.assertLess(highest, 0.015)
        g = (np.arange(12) + 0.5) / 12 * 0.98 + 0.01
        x, y = (a.ravel() for a in np.meshgrid(plate.low[0] + g * plate.size[0], plate.low[1] + g * plate.size[1]))
        for a in (a for a in anchors if a.edge):
            at = (np.array(a.position) + x[:, None] * a.size * np.array(a.tangent)
                  + y[:, None] * a.size * np.array(a.bitangent))
            for b in (b for b in anchors if not b.edge):
                off = (at - b.position) / b.size
                u, v = off @ b.tangent, off @ b.bitangent
                if ((np.abs(u) < 0.98 * plate.length / 2) & (np.abs(v) < 0.98 * plate.width / 2)).any():
                    self.assertGreater(a.position[2], b.position[2] + 0.0009)

    def test_with_overhang(self):
        target, plate = polygon(PANEL), cellfit.S.outer_plate(*box(*PART))
        off = cellfit.S.plan_cells(*target, plate, overhang=0.1)
        on = cellfit.S.plan_cells(*target, plate, overhang=0.1, follow=True)
        self.assertLess(len(on.anchors), len(off.anchors))            # few parts have to be cut
        self.assertLess(on.info["missing"], 0.005)

    def test_setting(self):
        s = self.settings
        self.assertTrue(s.follow)
        s.target, s.source = self.link("Panel", *polygon(PANEL)), self.part(*box(*PART))
        p = self.preview()
        self.assertTrue(any(a.edge for a in p.anchors))
        s.follow = False
        cellfit.tool.flush()
        self.assertFalse(any(a.edge for a in p.anchors))
        s.follow = True
        analyses, samplings = cellfit.U._stats["analyses"], cellfit.U._stats["samplings"]
        s.turn = 0.2
        cellfit.tool.flush()
        self.assertEqual((cellfit.U._stats["analyses"], cellfit.U._stats["samplings"]), (analyses, samplings))


def ellipse(length, width, thick=0.1, sides=32):
    """A round part longer one way: its outer face reaches past the largest rectangle on it."""
    V, T = disc(0.5, thick, sides)
    return V * (length, width, 1), T


class LongSide(Planned):
    """The Outward Axis decides which side of a part is its length, so the width can be the long side
    (STORAGEPANEL on -Y). Courses go by the long side all the same (user, 2026-12-22, the Bow skirt:
    "Follow edges only worked for part of this mesh"): laid the other way round they took nearly twice
    the parts and were left out as too costly."""

    def long_sides(self, result, plate):
        """The direction of every course part's long side (degrees)."""
        return np.array([degrees(np.arctan2(*(a.bitangent if plate.upright else a.tangent)[1::-1])) % 180
                         for a in result.anchors if a.edge])

    def test_as_good_as_the_same_part_lying_down(self):
        for name, points in SHAPES.items():
            with self.subTest(name):
                target = polygon(points)
                lying, plate = self.plan(target, box(0.80, 0.335, 0.10), follow=True)
                standing, upright = self.plan(target, box(0.335, 0.80, 0.10), follow=True)
                self.assertEqual((plate.upright, upright.upright), (False, True))
                self.assertAlmostEqual(len(standing.anchors), len(lying.anchors), delta=1)
                self.assertLess(past_edge(target, standing, upright),
                                1.1 * past_edge(target, lying, plate) + 0.001)
                self.assertNotIn("stepped", standing.info)

    def test_the_long_side_lies_along_every_edge(self):
        target = polygon(PANEL)
        result, plate = self.plan(target, box(0.335, 0.80, 0.10), follow=True)
        lies = self.long_sides(result, plate)
        ends = np.array(PANEL)
        edges = np.array([degrees(np.arctan2(*(q - p)[::-1])) % 180
                          for p, q in zip(ends, np.roll(ends, -1, 0))])
        apart = np.abs((lies[:, None] - edges + 90) % 180 - 90)
        self.assertLess(apart.min(1).max(), 0.1)

    def test_with_the_other_settings(self):
        target, part = polygon(PANEL), box(0.335, 0.80, 0.10)
        for settings in ({"rotation": 0.3}, {"overlap": 0.3}, {"rotation": radians(2.3), "overlap": 0.0}):
            with self.subTest(settings):
                result, plate = self.plan(target, part, follow=True, **settings)
                lying, flat_plate = self.plan(target, box(0.80, 0.335, 0.10), follow=True, **settings)
                self.assertLessEqual(len(result.anchors), 1.1 * len(lying.anchors))
                self.assertLess(past_edge(target, result, plate),       # (0.6 to 0.7 without courses)
                                past_edge(target, lying, flat_plate) + 0.1)
        plate = cellfit.S.outer_plate(*part)
        result = cellfit.S.plan_cells(*target, plate, follow=True, overhang=0.1)
        self.assertLess(result.info["missing"], 0.01)
        self.assertLess(past_edge(target, result, plate), 0.03)

    def test_round_parts(self):
        for name in ("panel", "notch"):
            for size in ((0.8, 0.4), (0.4, 0.8)):
                with self.subTest(name, size=size):
                    part = ellipse(*size)
                    self.assertIsNotNone(cellfit.S.outer_plate(*part).solid)
                    self.plan(polygon(SHAPES[name]), part, follow=True)

    def test_rows_are_not_touched(self):
        """Where there are no courses the plan is the same as without Follow Edges."""
        part = box(0.335, 0.80, 0.10)
        for target in (flat(), cellfit.bend(1.2)):
            off, on = self.plan(target, part)[0], self.plan(target, part, follow=True)[0]
            self.assertEqual(len(off.anchors), len(on.anchors))
            self.assertFalse(any(a.edge for a in on.anchors))


class LeftOut(Base):
    """The panel says when Follow Edges was left out because it takes too many parts: rare, on areas
    hardly wider than a part with edges in many directions."""
    square = (0.5, 0.5, 0.1)
    octagon = [(0.67 * cos(pi * k / 4 + 0.2), 0.67 * sin(pi * k / 4 + 0.2)) for k in range(8)]

    def test_the_plan_says_so(self):
        plate = cellfit.S.outer_plate(*box(*self.square))

        def told(target, **settings):
            return cellfit.S.plan_cells(*target, plate, follow=True, **settings).info.get("stepped")
        self.assertEqual(told(polygon(self.octagon)), (1, 1))
        self.assertIsNone(told(polygon(PANEL)))
        self.assertIsNone(told(flat()))
        off = cellfit.S.plan_cells(*polygon(self.octagon), plate)
        self.assertNotIn("stepped", off.info)
        V, T, UV = polygon(self.octagon)                        # and the panel beside it, two islands
        V2, T2, UV2 = polygon(PANEL)
        both = (np.concatenate([V, V2 + (0, 5, 0)]), np.concatenate([T, T2 + len(V)]),
                np.concatenate([UV, UV2 + (0, 5)]))
        self.assertEqual(told(both), (1, 2))

    def test_the_panel_says_so(self):
        s = self.settings
        s.target = self.link("Octagon", *polygon(self.octagon))
        s.source = self.part(*box(*self.square))
        s.follow = True
        lines = dict(cellfit.tool.report_lines(self.preview()))
        self.assertEqual(lines.get("Follow Edges left out: over 1.5x the parts"), False)
        cellfit.tool._preview.info["stepped"] = 2, 3
        self.assertIn("Follow Edges left out on 2 of 3 UV islands: over 1.5x the parts",
                      dict(cellfit.tool.report_lines(cellfit.tool._preview)))
        s.follow = False
        cellfit.tool.flush()
        self.assertFalse(any("Follow Edges" in text for text, _alert in
                             cellfit.tool.report_lines(cellfit.tool._preview)))


class TwoMaps(Viewport):
    """A picked area is planned from the model's own UV map and from a fresh unwrap."""

    def pick_panel(self, UV):
        V, T, _UV = flat()
        self.link("Panel", *split(V, T), UV)
        self.settings.source = self.part(*box(*PART))
        self.settings.axis = '+Z'
        self.begin()
        self.click((1, 1, 0))
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(self.event('RET'), {'FINISHED'})
        return self.settings.areas[0].patch, cellfit.tool._preview

    def scattered(self):
        """Every quad an island of its own, as a texture atlas may be."""
        _V, _T, UV = flat()
        return UV + np.repeat(np.arange(len(UV) // 2), 2)[:, None, None] * 3.0

    def test_a_scattered_map_loses_to_a_fresh_unwrap(self):
        patch, p = self.pick_panel(self.scattered())
        name, counts = p.info["maps"]
        self.assertEqual(name, cellfit.U.FRESH)
        self.assertLess(counts[name], counts[""])
        self.assertEqual((len(p.anchors), p.missing), (counts[name], 0.0))
        self.assertIn(f"Laid out by a fresh unwrap ({counts['']} parts with the model's UV map)",
                      [line for line, _alert in cellfit.tool.report_lines(p)])
        self.assertEqual([m.name for m in patch.data.uv_layers], ["UVMap", cellfit.U.FRESH])
        self.assertEqual(patch.data.uv_layers.active.name, "UVMap")

    def test_a_good_map_is_kept(self):
        """Also when both take as many; a map that leaves surface open loses."""
        V, T, UV = flat()
        plate = cellfit.S.outer_plate(*box(*PART))
        own, fresh = ("", V, T, UV, ["own"]), (cellfit.U.FRESH, V, T, self.scattered(), ["fresh"])
        for maps in ((own, fresh), (own, (cellfit.U.FRESH, *own[1:]))):
            result, warnings, _name = cellfit.tool._plan(self.settings, maps, plate)
            self.assertEqual((result.info["maps"][0], warnings), ("", ["own"]))
        holed = UV.copy()
        holed[: len(UV) // 4] = 0.0
        result, _warnings, _name = cellfit.tool._plan(self.settings, (
            ("", V, T, holed, []), fresh), plate)
        self.assertEqual((result.info["maps"][0], result.info["missing"]), (cellfit.U.FRESH, 0.0))

    def test_changes_need_no_new_unwrap(self):
        _patch, _p = self.pick_panel(self.scattered())
        before = cellfit.U._stats["unwraps"], cellfit.U._stats["analyses"]
        for name, value in (("turn", 0.3), ("overlap", 20), ("scale", 0.8), ("flip", True)):
            setattr(self.settings, name, value)
            cellfit.tool.flush()
            self.assertTrue(cellfit.tool._preview.anchors)
        self.assertEqual(cellfit.U._stats["unwraps"], before[0])
        self.assertEqual(cellfit.U._stats["analyses"], before[1] + 2)     # the flipped maps

    def test_areas_of_the_last_test_build_get_the_second_map(self):
        patch, _p = self.pick_panel(self.scattered())
        patch.data.uv_layers.remove(patch.data.uv_layers[cellfit.U.FRESH])
        p = self.preview()
        self.assertEqual(p.info["maps"][0], cellfit.U.FRESH)
        unwraps = cellfit.U._stats["unwraps"]
        self.preview()
        self.assertEqual(cellfit.U._stats["unwraps"], unwraps)

    def test_one_map_when_both_would_be_the_same(self):
        patch, p = self.pick_panel(None)                               # (no map: a fresh one only)
        self.assertEqual([m.name for m in patch.data.uv_layers], [cellfit.U.FRESH])
        self.assertNotIn("maps", p.info)
        patch.data.uv_layers[0].name = "UVMap"                         # (as the last test build named it)
        p = self.preview()
        self.assertEqual([m.name for m in patch.data.uv_layers], [cellfit.U.FRESH])
        self.assertNotIn("maps", p.info)

    def test_plain_targets_keep_their_own_map(self):
        s = self.settings
        V, T, _UV = flat()
        s.target, s.source = self.link("Plain", V, T, self.scattered()), self.part(*box(*PART))
        unwraps = cellfit.U._stats["unwraps"]
        p = self.preview()
        self.assertNotIn("maps", p.info)
        self.assertEqual((len(s.target.data.uv_layers), cellfit.U._stats["unwraps"]), (1, unwraps))


class CoveredSurface(Viewport):
    """The user could not tell that a click on a covered surface had worked: the highlight was
    hidden behind the parts."""

    def test_the_highlight_shows_through(self):
        V, T, UV = flat()
        self.link("Panel", V, T, UV)
        cover = self.part(*box(5.0, 3.0, 0.3), location=(3, 2, 0.05))
        self.begin()
        self.click((2, 2, 0.35))
        self.assertEqual((self.op.picking.areas, list(self.op.picking.targets)), (1, ["Panel"]))
        self.assertIsNotNone(cover)
        drawn, now = [], {}

        class State:
            def __getattr__(self, name):
                return lambda value: now.__setitem__(name, value)

        class Matrices:
            def push_pop(self):
                import contextlib
                return contextlib.nullcontext()

            def load_matrix(self, _matrix):
                pass
        shader = types.SimpleNamespace(bind=lambda: None,
                                       uniform_float=lambda _n, color: now.__setitem__("color", color))
        batch = types.SimpleNamespace(draw=lambda _s: drawn.append((now["depth_test_set"], now["color"])))
        fakes = {"gpu": types.SimpleNamespace(state=State(), matrix=Matrices()),
                 "gpu_extras.batch": types.SimpleNamespace(batch_for_shader=lambda *_a: batch)}
        real = {name: sys.modules.get(name) for name in fakes}
        pick = areas.pick
        shown, pick.core._shader = pick.core._shader, lambda: shader
        context, pick.bpy = pick.bpy, types.SimpleNamespace(context=types.SimpleNamespace(
            region_data=types.SimpleNamespace(is_perspective=True, view_matrix=areas.Matrix.Identity(4))))
        sys.modules.update(fakes)
        try:
            pick._draw_highlight()
        finally:
            pick.bpy, pick.core._shader = context, shown
            for name, module in real.items():
                sys.modules.pop(name) if module is None else sys.modules.__setitem__(name, module)
        self.assertEqual(drawn, [('GREATER', pick.HIDDEN_COLOR), ('LESS_EQUAL', pick.FILL_COLOR)])

    def test_the_banner_says_so(self):
        self.begin()
        self.assertIn("Looks through placed parts", areas.pick.banner(self.op.picking, self.settings)[0])


del Base, Viewport          # (not to be collected here as tests of their own)

if __name__ == "__main__":
    unittest.main()
