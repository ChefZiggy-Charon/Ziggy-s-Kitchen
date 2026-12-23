"""Fondant mesh selection, step 1 (2026-12-22): Pick Area (grow, paint, limits), patches, the saved
list of areas, the side parts go on, Flip Side and Overhang (fondant_area.py, fondant_pick.py,
fondant_surface._Edge, fondant_preview.py).

The viewport is a made-up camera: background Blender has no 3D view to give, but its ray casts and
view3d_utils work on the matrices. The modal is driven with made-up events. Drawing is not tested.

Needs bpy. Run in the container with ZK_ADDON pointing at a copy in a folder named ziggys_kitchen."""
import os
import tempfile
import unittest
from math import cos, pi, radians, sin
from types import SimpleNamespace

import test_fondant_cellfit_1222 as cellfit
from test_fondant_cellfit_1222 import Base, Layout, bend, box, disc, flat, sheet

try:
    import bpy
    import numpy as np
    from mathutils import Matrix, Vector
except ImportError:
    bpy = None


def polygons(T):
    """start, total, loops of triangles."""
    T = np.asarray(T)
    return np.arange(len(T)) * 3, np.full(len(T), 3), T.ravel()


def split(V, T):
    """The same triangles, each with vertices of its own (as many downloads come)."""
    V, T = np.asarray(V), np.asarray(T)
    return V[T].reshape(-1, 3), np.arange(3 * len(T)).reshape(-1, 3)


def cube(size=2.0, at=(0, 0, 0)):
    V, T = box(size, size, size)
    return V + np.array(at) - (0, 0, size / 2), T


def fan(radius, sides=48):
    """A flat disc as a target, with UVs."""
    ring = [(radius * cos(2 * pi * k / sides), radius * sin(2 * pi * k / sides), 0) for k in range(sides)]
    V = np.array(ring + [(0, 0, 0)])
    T = np.array([(k, (k + 1) % sides, sides) for k in range(sides)])
    return V, T, V[T][:, :, :2]


class Areas(Base):
    """Which faces belong together (numpy only)."""

    def surface(self, V, T, material=None):
        from ziggys_kitchen.fondant_area import Surface
        return Surface(V, *polygons(T), material)

    def test_grows_over_split_vertices(self):
        V, T, _UV = bend(4.0)
        whole, loose = self.surface(V, T), self.surface(*split(V, T))
        self.assertEqual(len(whole.grow(0, radians(35))), len(T))
        self.assertEqual(len(loose.grow(0, radians(35))), len(T))

    def test_stops_at_sharp_edges(self):
        s = self.surface(*split(*cube()))
        self.assertEqual(len(s.grow(0, radians(35))), 2)              # one side
        self.assertEqual(len(s.grow(0, radians(95))), 12)
        self.assertEqual(len(s.grow(0)), 12)                          # the loose piece

    def test_faces_wound_the_wrong_way(self):
        V, T, _UV = bend(4.0)
        T = T.copy()
        wrong = np.random.default_rng(3).random(len(T)) < 0.4
        T[wrong] = T[wrong][:, ::-1]
        s = self.surface(*split(V, T))
        faces = s.grow(5, radians(35))
        self.assertEqual(len(faces), len(T))
        for look, up in (((0, 0, -1), 1), ((0, 0, 1), -1)):           # seen from above, from below
            turned, keep = s.turned_over(faces, s.toward(5, faces, look))
            self.assertTrue(keep.all())
            normal = s.normal[faces] * np.where(turned, -1, 1)[:, None]
            self.assertTrue((normal[:, 2] * up > 0).all())

    def test_a_sheet_modeled_from_both_sides(self):
        """The back lies on the same corners: neither growing nor the brush may take it too."""
        V, T, _UV = flat()
        s = self.surface(*split(np.concatenate([V, V]), np.concatenate([T, T[:, ::-1] + len(V)])))
        for faces in (s.grow(0, radians(35)), s.grow(0), s.dab(0, s.center[0], 99.0)):
            self.assertEqual(faces.tolist(), list(range(len(T))))

    def test_material_and_loose_piece(self):
        V, T, _UV = flat()
        W, Q = cube(at=(20, 0, 0))
        material = np.r_[(V[T].mean(1)[:, 0] > 3).astype(int), np.zeros(len(Q), int)]
        s = self.surface(np.concatenate([V, W]), np.concatenate([T, Q + len(V)]), material)
        self.assertEqual(len(s.grow(0, radians(35), True)), len(T) // 2)
        self.assertEqual(len(s.grow(0, None, True)), len(T) // 2)
        self.assertEqual(len(s.grow(0)), len(T))
        self.assertEqual(len(s.grow(len(T))), len(Q))

    def test_passes_slivers_but_not_an_edge(self):
        """A triangle without area between two faces: through it on a flat sheet, not round a corner."""
        for lift, reached in ((0.0, 3), (2.0, 1)):
            V = np.array([(0, 0, 0), (1, 0, 0), (2, 0, 0), (1, 2, 0), (1, -0.0 if lift else -2, -lift)], float)
            s = self.surface(V, [(0, 2, 3), (0, 1, 2), (1, 0, 4)])
            self.assertFalse(s.solid[1])
            self.assertEqual(len(s.grow(0, radians(35))), 2 if lift else reached)
            self.assertNotIn(1, np.concatenate(s.pieces(s.grow(0, radians(35)))))

    def test_brush(self):
        V, T, _UV = sheet(lambda u, v: (u, v, 0.0), 40, 40, 4.0, 4.0)
        s = self.surface(*split(V, T))
        seed = int(np.argmin(((s.center - (2, 2, 0)) ** 2).sum(1)))
        faces = s.dab(seed, (2, 2, 0), 0.5)
        away = np.linalg.norm(s.center - (2, 2, 0), axis=1)
        self.assertEqual(faces.tolist(), np.flatnonzero(away <= 0.5).tolist())
        self.assertEqual(s.dab(seed, (2, 2, 0), 1e-6).tolist(), [seed])       # a tiny brush: the face hit

    def test_brush_stays_on_its_side_of_a_thin_plate(self):
        V, T = box(2.0, 2.0, 0.01)
        s = self.surface(*split(V, T))
        top = int(np.argmax(s.center[:, 2]))
        faces = s.dab(top, (0, 0, 0.01), 9.0, None, False, (0, 0, -1))
        self.assertTrue((s.normal[faces][:, 2] > -0.5).all())

    def test_pieces(self):
        V, T, _UV = flat()                                            # quads of 0.5 x 0.5 m
        s = self.surface(*split(V, T))
        at = s.center
        left, right = np.flatnonzero(at[:, 0] < 2), np.flatnonzero(at[:, 0] > 3)
        parts = s.pieces(np.concatenate([left, right]))
        self.assertEqual([len(p) for p in parts], [len(right), len(left)])    # the larger first
        corner = np.flatnonzero(((at[:, 0] < 1) & (at[:, 1] < 1)) | (
            (at[:, 0] > 1) & (at[:, 0] < 2) & (at[:, 1] > 1) & (at[:, 1] < 2)))
        self.assertEqual(len(s.pieces(corner)), 1)                    # they touch at one corner


class Overhang(Base):
    """Overhang below 100% is a limit, measured on the footprint of every part."""

    def worst(self, result, plate, inside):
        most = 0.0
        g = (np.arange(40) + 0.5) / 40
        x, y = (a.ravel() for a in np.meshgrid(plate.low[0] + g * plate.size[0], plate.low[1] + g * plate.size[1]))
        for a in result.anchors:
            at = (np.array(a.position) + x[:, None] * a.size * np.array(a.tangent)
                  + y[:, None] * a.size * np.array(a.bitangent))
            most = max(most, 1 - inside(at).mean())
        return most

    def test_limits(self):
        plate = cellfit.S.outer_plate(*box(1.4, 0.7, 0.1))
        shapes = {"disc": (fan(4.0), lambda p: np.hypot(p[:, 0], p[:, 1]) < 4 * cos(pi / 48)),
                  "corner": ((lambda V, T: (V, T, V[T][:, :, :2]))(
                      np.array([(0, 0, 0), (8, 0, 0), (0, 5, 0.0)]), np.array([(0, 1, 2)])),
                      lambda p: (p[:, 0] > 0) & (p[:, 1] > 0) & (p[:, 0] / 8 + p[:, 1] / 5 < 1))}
        for name, (target, inside) in shapes.items():
            free = cellfit.S.plan_cells(*target, plate)
            self.assertLess(free.info["missing"], 0.001)
            self.assertGreater(self.worst(free, plate, inside), 0.36, name)
            before = 0.0
            for limit in (0.35, 0.1, 0.0):
                with self.subTest(name, limit=limit):
                    result = cellfit.S.plan_cells(*target, plate, overhang=limit)
                    self.assertLess(self.worst(result, plate, inside), limit + 0.04)
                    self.assertGreaterEqual(result.info["missing"], before - 0.0005)
                    self.assertLess(result.info["missing"], 0.05)
                    before = result.info["missing"]

    def test_full_overhang_changes_nothing(self):
        plate = cellfit.S.outer_plate(*box(0.9, 0.38, 0.12))
        for target in (bend(3.0), cellfit.folds(), cellfit.saddle()):
            a, b = cellfit.S.plan_cells(*target, plate), cellfit.S.plan_cells(*target, plate, overhang=1.0)
            self.assertEqual(a.anchors, b.anchors)

    def test_a_closed_target_has_no_edge(self):
        """Creases are not the area's edge: a closed box plans the same at any Overhang."""
        V, T = cube(3.0)
        UV = np.array([[(0, 0), (1, 0), (1, 1)] if k % 2 == 0 else [(0, 0), (1, 1), (0, 1)] for k in range(12)], float)
        UV += np.repeat(np.arange(6), 2)[:, None, None] * 2
        plate = cellfit.S.outer_plate(*box(0.9, 0.38, 0.12))
        a = cellfit.S.plan_cells(V, T, UV, plate)
        b = cellfit.S.plan_cells(V, T, UV, plate, overhang=0.0)
        self.assertEqual(a.anchors, b.anchors)

    def test_no_room_says_so(self):
        plate = cellfit.S.outer_plate(*box(1.0, 1.0, 0.1))
        V, T, UV = flat(3.0, 0.1)
        self.assertTrue(cellfit.S.plan_cells(V, T, UV, plate).anchors)
        with self.assertRaises(ValueError) as caught:
            cellfit.S.plan_cells(V, T, UV, plate, overhang=0.0)
        self.assertIn("Overhang", str(caught.exception))


def camera(eye, at, width, height, perspective=True):
    """What view3d_utils needs of a RegionView3D."""
    eye, at = Vector(eye), Vector(at)
    turn = (at - eye).to_track_quat('-Z', 'Y')
    view = (Matrix.Translation(eye) @ turn.to_matrix().to_4x4()).inverted()
    near, far, half = 0.1, 1000.0, 0.4
    if perspective:
        window = Matrix(((1 / half, 0, 0, 0), (0, width / height / half, 0, 0),
                         (0, 0, -(far + near) / (far - near), -2 * far * near / (far - near)), (0, 0, -1, 0)))
    else:
        window = Matrix(((0.2, 0, 0, 0), (0, 0.2 * width / height, 0, 0), (0, 0, -2 / (far - near), 0), (0, 0, 0, 1)))
    return SimpleNamespace(view_matrix=view, window_matrix=window, perspective_matrix=window @ view,
                           is_perspective=perspective, view_distance=(at - eye).length,
                           view_perspective='PERSP' if perspective else 'ORTHO')


class Viewport(Base):
    """Pick Area driven like the modal is."""

    def setUp(self):
        super().setUp()
        global pick
        from ziggys_kitchen import fondant_pick as pick
        self.region = next(r for r in self.area.regions if r.type == 'WINDOW')
        self.real_sight = pick._sight
        self.look((0, 0, 20), (0, 0, 0))
        self.messages = []

    def tearDown(self):
        pick._sight = self.real_sight
        super().tearDown()

    def look(self, eye, at, perspective=True):
        rv3d = camera(eye, at, self.region.width, self.region.height, perspective)
        pick._sight = lambda region: rv3d
        self.rv3d = rv3d

    def begin(self):
        cls = pick.ZK_OT_fondant_pick
        op = SimpleNamespace(report=lambda kind, text: self.messages.append(text))
        for name in ("_event", "_finish", "_end", "_cursor", "adjust", "press", "touch", "modal", "cancel"):
            setattr(op, name, getattr(cls, name).__get__(op))
        bpy.context.view_layer.update()
        op.picking = pick.start()
        op.picking.region = self.region.as_pointer()
        self.op = op
        return op

    def event(self, kind, value='PRESS', at=None, pixel=None, **keys):
        """Send one event; at: a world point, seen where the camera shows it."""
        from bpy_extras import view3d_utils
        if at is not None:
            pixel = view3d_utils.location_3d_to_region_2d(self.region, self.rv3d, Vector(at))
        x, y = pixel if pixel is not None else (self.region.width / 2, 200)
        state = dict(ctrl=False, shift=False, alt=False)
        state.update(keys)
        return self.op.modal(bpy.context, SimpleNamespace(
            type=kind, value=value, mouse_x=self.region.x + x, mouse_y=self.region.y + y, **state))

    def click(self, at, **keys):
        self.assertEqual(self.event('LEFTMOUSE', at=at, **keys), {'RUNNING_MODAL'})
        self.event('LEFTMOUSE', 'RELEASE', at=at, **keys)

    def drag(self, *points, **keys):
        self.event('LEFTMOUSE', at=points[0], **keys)
        for point in points[1:]:
            self.event('MOUSEMOVE', 'NOTHING', at=point, **keys)
        self.event('LEFTMOUSE', 'RELEASE', at=points[-1], **keys)

    def normals_up(self, patch, direction=(0, 0, 1)):
        return min(Vector(direction).dot(patch.matrix_world.to_3x3() @ f.normal) for f in patch.data.polygons)


class Picking(Viewport):
    def test_click_grow_makes_an_area_and_leaves_the_original_whole(self):
        hull = self.link("Hull", *split(*cube(4.0)))
        before = [tuple(v.co) for v in hull.data.vertices]
        self.settings.source = self.part(*box(0.9, 0.38, 0.12))
        self.settings.axis, self.settings.scale = '+Z', 1.0
        self.begin()
        self.click((0.5, 0.5, 2))
        p = self.op.picking
        self.assertEqual((p.areas, p.faces, round(p.size, 3)), (1, 2, 16.0))
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(self.event('RET'), {'FINISHED'})
        self.assertEqual([tuple(v.co) for v in hull.data.vertices], before)
        self.assertEqual(len(self.settings.areas), 1)
        area = self.settings.areas[0]
        self.assertEqual((area.name, self.settings.area_index, self.settings.target), ("Hull 1", 0, area.patch))
        self.assertEqual((area.patch.display_type, area.patch.hide_render), ('WIRE', True))
        self.assertEqual(area.patch.users_collection[0].name, pick.COLLECTION)
        self.assertGreater(self.normals_up(area.patch), 0.99)
        self.assertIsNone(pick._picking)
        self.assertTrue(tool_preview().anchors)                       # the preview starts by itself
        self.assertEqual(tool_preview().missing, 0.0)
        self.assertTrue(all(a.normal[2] > 0.99 for a in tool_preview().anchors))

    def test_parts_go_on_the_side_it_was_picked_from(self):
        """Whatever the mesh's own normals say; also on a mirrored, turned and stretched object."""
        for flipped in (False, True):
            for matrix in (Matrix.Identity(4), Matrix.Diagonal((-1, 1, 1, 1)),
                           Matrix.Rotation(0.4, 4, 'X') @ Matrix.Diagonal((2, 0.5, 1, 1))):
                for eye in ((0, 0, 20), (0, 0, -20)):
                    V, T, UV = flat()
                    panel = self.link("Panel", V - (3, 2, 0), T[:, ::-1] if flipped else T, UV)
                    panel.matrix_world = matrix
                    self.look(eye, (0, 0, 0))
                    self.begin()
                    self.click((0.1, 0.1 * cos(0.4) if matrix[1][2] else 0.1, 0.02))
                    self.assertEqual(self.event('RET'), {'FINISHED'})
                    patch = self.settings.areas[-1].patch
                    with self.subTest(flipped=flipped, matrix=matrix, eye=eye):
                        self.assertGreater(self.normals_up(patch, (0, 0, eye[2] / 20)), 0.5)
                        V2, T2, _UV2 = cellfit.U.mesh_arrays(patch, bpy.context.evaluated_depsgraph_get())
                        n = np.cross(V2[T2[:, 1]] - V2[T2[:, 0]], V2[T2[:, 2]] - V2[T2[:, 0]])
                        self.assertTrue((n[:, 2] * eye[2] > 0).all())  # as the planner sees it
                        size = np.linalg.norm(n, axis=1).sum() / 2
                        self.assertAlmostEqual(size, 24.0 * abs(matrix.determinant() or 1), delta=1.5)
                    bpy.data.objects.remove(panel)

    def test_patch_keeps_the_original_uv_map(self):
        V, T, UV = flat()
        self.link("Panel", V, T[:, ::-1], UV[:, ::-1])                # wound away from the view
        self.begin()
        self.click((1, 1, 0))
        self.event('RET')
        patch = self.settings.areas[0].patch
        bpy.context.view_layer.update()
        for loop in patch.data.loops:                                 # flat(): UV = place in meters
            at = patch.matrix_world @ patch.data.vertices[loop.vertex_index].co
            self.assertLess((Vector(patch.data.uv_layers.active.uv[loop.index].vector) - at.xy).length, 1e-4)

    def test_patch_without_a_uv_map_gets_one(self):
        self.link("Hull", *split(*cube(4.0)))
        self.begin()
        self.settings.pick_sharp = False
        self.click((0.5, 0.5, 2))
        self.event('RET')
        patch = self.settings.areas[0].patch
        self.assertEqual((len(patch.data.uv_layers), len(patch.data.vertices)), (1, 8))
        self.assertTrue(cellfit.U.is_mapped(patch.data))
        self.assertEqual([s.name for s in bpy.data.scenes], [bpy.context.scene.name])

    def test_what_does_not_touch_is_an_area_of_its_own(self):
        self.link("Hull", *cube(4.0))
        self.link("Wing", *cube(2.0, at=(5, 0, 0)))
        self.begin()
        self.click((0.5, 0.5, 2))
        self.click((5.2, 0.1, 1))
        self.assertEqual(self.op.picking.areas, 2)
        self.event('RIGHTMOUSE', at=(0, 0, 2))
        self.assertEqual(self.event('RIGHTMOUSE', 'RELEASE', at=(0, 0, 2)), {'FINISHED'})
        self.assertEqual([a.name for a in self.settings.areas], ["Hull 1", "Wing 1"])
        self.assertEqual(self.settings.area_index, 0)

    def test_remove_undo_and_another_angle(self):
        self.link("Hull", *cube(4.0))
        self.look((8, 7, 12), (0, 0, 0))
        self.begin()
        p = self.op.picking
        self.click((0.5, 0.5, 2))
        self.click((2, 0.5, 0.5))
        self.assertEqual((p.areas, p.faces), (1, 4))
        self.click((0.5, 0.5, 2), ctrl=True)
        self.assertEqual(p.faces, 2)
        self.event('BACK_SPACE')
        self.assertEqual(p.faces, 4)
        self.event('Z', ctrl=True)
        self.assertEqual(p.faces, 2)
        for _step in range(12):                                       # 35 -> 95 degrees: the whole box
            self.event('RIGHT_BRACKET', at=(0.5, 0.5, 2))
        self.assertEqual((self.settings.pick_angle, p.faces), (95, 12))
        self.event('WHEELDOWNMOUSE', at=(0.5, 0.5, 2), shift=True)
        self.assertEqual(p.faces, 12)
        self.event('WHEELDOWNMOUSE', at=(0.5, 0.5, 2), shift=True)
        self.assertEqual((self.settings.pick_angle, p.faces), (85, 2))
        self.assertEqual(self.event('WHEELDOWNMOUSE', at=(0.5, 0.5, 2)), {'PASS_THROUGH'})    # zooms

    def test_paint_and_unpaint(self):
        V, T, UV = sheet(lambda u, v: (u - 4, v - 4, 0.0), 80, 80, 8.0, 8.0)
        self.link("Panel", V, T, UV)
        self.begin()
        self.event('TAB', at=(0, 0, 0))
        self.assertEqual(self.settings.pick_tool, 'PAINT')
        p = self.op.picking
        self.drag((-2, 0, 0), (2, 0, 0))                              # one jump of the mouse: no holes
        self.assertEqual(p.areas, 1)
        self.assertEqual(len(p.steps), 1)
        target = p.targets["Panel"]
        across = target.surface.center[target.picked]
        self.assertLess(across[:, 0].min(), -1.9)
        self.assertGreater(across[:, 0].max(), 1.9)
        size = p.size
        self.drag((0, -2, 0), (0, 2, 0), ctrl=True)                   # cut it in two
        self.assertEqual(p.areas, 2)
        self.assertLess(p.size, size)
        self.event('BACK_SPACE')
        self.assertEqual((p.areas, round(p.size, 6)), (1, round(size, 6)))
        self.event('RIGHT_BRACKET', at=(0, 0, 0))
        self.assertAlmostEqual(self.settings.pick_brush, 36, places=4)

    def test_brush_limits(self):
        """Same Piece: a stroke stays on the piece it began on. Material: on its first material."""
        V, T, UV = sheet(lambda u, v: (u - 4, v - 4, 0.0), 80, 80, 8.0, 8.0)
        panel = self.link("Panel", V, T, UV)
        for name in ("A", "B"):
            panel.data.materials.append(bpy.data.materials.new(name))
        for face in panel.data.polygons:
            face.material_index = int(face.center.x > 1)
        W, Q = cube(0.5, at=(-1, 0, 0.5))
        panel2 = self.link("Panel2", np.concatenate([V, W]) + (0, 0, 5), np.concatenate([T, Q + len(V)]))
        panel2.hide_set(True)
        self.settings.pick_tool, self.settings.pick_material = 'PAINT', True
        self.begin()
        self.drag((-2, 0, 0), (3, 0, 0))
        target = self.op.picking.targets["Panel"]
        self.assertLess(target.surface.center[target.picked][:, 0].max(), 1.0)
        self.assertEqual(self.event('ESC'), {'CANCELLED'})
        panel2.hide_set(False)
        self.settings.pick_material = False
        for one_piece in (True, False):
            self.settings.pick_piece = one_piece
            self.begin()
            self.drag((-3, 0, 5), (-1, 0, 5.75), (2, 0, 5))
            target = self.op.picking.targets["Panel2"]
            on_box = target.picked[len(T):].any()
            self.assertEqual(on_box, not one_piece)
            self.event('ESC')

    def test_looks_through_parts_and_patches(self):
        self.link("Hull", *cube(4.0))
        cover = self.part(*box(9.0, 9.0, 0.2), location=(0, 0, 4))
        self.begin()
        self.click((0.5, 0.5, 2))
        self.assertEqual(list(self.op.picking.targets), ["Hull"])
        self.event('RET')
        for shown in ('WIRE', 'TEXTURED'):                            # the patch lies on the same surface
            self.settings.areas[0].patch.display_type = shown
            self.begin()
            self.click((0.5, 0.5, 2))
            self.assertEqual(list(self.op.picking.targets), ["Hull"])
            self.assertEqual(self.op.picking.faces, 2)
            self.event('ESC')
        bpy.data.objects.remove(bpy.data.objects["Hull"])
        self.settings.areas.clear()
        for obj in list(bpy.data.objects):
            if obj != cover:
                bpy.data.objects.remove(obj)
        self.begin()
        self.click((0.5, 0.5, 4))
        self.assertIn("NMS part", self.op.picking.alarm)
        self.assertEqual(self.op.picking.areas, 0)

    def test_orthographic_view(self):
        self.link("Hull", *cube(4.0))
        self.look((0, 0, 20), (0, 0, 0), perspective=False)
        self.begin()
        self.click((1.5, 1.5, 2))
        self.assertEqual(self.op.picking.faces, 2)

    def test_modifiers_count(self):
        """Picks on what is shown: the mesh with its modifiers."""
        V, T, _UV = flat()
        panel = self.link("Panel", V, T)
        panel.modifiers.new("Mirror", 'MIRROR')
        self.begin()
        self.settings.pick_tool = 'GROW'
        self.click((-2, 1, 0))
        self.assertGreaterEqual(self.op.picking.faces, len(T))

    def test_too_many_areas(self):
        V, T, _UV = flat()
        many = [np.asarray(V) * 0.02 + (0.3 * (k % 10) - 1.5, 0.3 * (k // 10) - 1.5, 0) for k in range(60)]
        self.link("Dots", np.concatenate(many), np.concatenate([T + k * len(V) for k in range(60)]))
        self.begin()
        for k in range(60):
            self.click(tuple(many[k].mean(0)))
        self.assertEqual(self.op.picking.areas, 60)
        self.assertEqual(self.event('RET'), {'RUNNING_MODAL'})
        self.assertIn("60 separate areas", self.messages[-1])
        self.assertEqual(len(self.settings.areas), 0)
        self.assertIsNotNone(pick._picking)

    def test_buttons(self):
        hull = self.link("Hull", *cube(4.0))
        self.begin()
        p = self.op.picking

        def push(key):
            ui = max(bpy.context.preferences.system.ui_scale, 0.5)
            lines = len(pick.shown_banner(p, self.settings, self.region.width, ui))
            found = {b[0]: b for b in pick.buttons(self.region.width, self.region.height, ui, self.settings, lines)}
            _key, _label, lit, x0, y0, x1, y1 = found[key]
            return self.event('LEFTMOUSE', pixel=((x0 + x1) / 2, (y0 + y1) / 2)), lit
        self.click((0.5, 0.5, 2))
        self.assertEqual(push('SHARP'), ({'RUNNING_MODAL'}, True))
        self.assertEqual(p.faces, 12)                                 # the last click grows again
        push('SHARP')
        self.assertEqual(p.faces, 2)
        push('MATERIAL')
        self.assertTrue(self.settings.pick_material)
        push('PAINT')
        self.assertEqual(self.settings.pick_tool, 'PAINT')
        push('PIECE')
        self.assertFalse(self.settings.pick_piece)
        self.assertEqual(push('DONE')[0], {'FINISHED'})
        self.assertEqual(len(self.settings.areas), 1)
        self.assertTrue(hull.name in bpy.data.objects)
        self.begin()
        p = self.op.picking
        self.assertEqual(push('CANCEL')[0], {'CANCELLED'})
        for width in (300, 500, 900, 2000):                           # they wrap and never overlap
            made = pick.buttons(width, 800, 1.0, self.settings, 3)
            for k, a in enumerate(made):
                self.assertGreaterEqual(a[3], 0)
                self.assertLessEqual(a[5], width)
                for b in made[k + 1:]:
                    self.assertTrue(a[5] <= b[3] or b[5] <= a[3] or a[6] <= b[4] or b[6] <= a[4])

    def test_banner_says_what_a_click_does(self):
        self.link("Hull", *cube(4.0))
        self.begin()
        p, s = self.op.picking, self.settings
        self.assertIn("sharp edges", pick.banner(p, s)[1])
        s.pick_sharp = False
        self.assertIn("whole loose piece", pick.banner(p, s)[1])
        for width in (400, 700, 1600):
            lines = pick.shown_banner(p, s, width, 1.0)
            self.assertLessEqual(max(map(len, lines)) * 15 * 0.56, width)
            self.assertEqual("  |  ".join(lines), "  |  ".join(pick.banner(p, s)))
        self.click((0.5, 0.5, 2))
        self.assertIn("1 area, 12 faces, 96.0 m\u00b2", pick.banner(p, s)[0])

    def test_nothing_runs_after_it_ends_and_moves_are_free(self):
        self.link("Hull", *cube(4.0))
        handlers = [len(h) for h in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.load_pre)]
        self.begin()
        self.assertEqual([len(h) for h in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.load_pre)], handlers)
        rays = pick._stats["rays"]
        for k in range(20):
            self.assertEqual(self.event('MOUSEMOVE', 'NOTHING', at=(k / 20, 0, 2)), {'PASS_THROUGH'})
        self.assertEqual(pick._stats["rays"], rays)                   # moving the mouse casts no ray
        self.click((0.5, 0.5, 2))
        made = pick._stats["surfaces"]
        self.click((0.4, 0.4, 2))
        self.assertEqual(pick._stats["surfaces"], made)               # read once per object
        tool_module().clear_report(bpy.context)                       # another tool was opened
        self.assertIsNone(pick._picking)
        self.assertEqual(self.event('MOUSEMOVE', 'NOTHING', at=(0, 0, 2)), {'CANCELLED'})

    def test_keys_do_not_reach_the_scene(self):
        self.link("Hull", *cube(4.0))
        self.begin()
        for kind in ('G', 'X', 'DEL', 'TAB', 'A', 'H'):
            self.assertEqual(self.event(kind, at=(0, 0, 2)), {'RUNNING_MODAL'}, kind)
        for kind in ('MIDDLEMOUSE', 'WHEELUPMOUSE', 'NUMPAD_1', 'N', 'Z'):
            self.assertEqual(self.event(kind, at=(0, 0, 2)), {'PASS_THROUGH'}, kind)

    def test_starting_ends_the_preview(self):
        """invoke, with a window manager that only counts (background Blender runs no modals)."""
        self.settings.target, self.settings.source = self.link("Panel", *flat()), self.part(*box(1, 1, 0.1))
        self.preview()
        waiting = []

        class Context:
            window_manager = SimpleNamespace(modal_handler_add=waiting.append)

            def __getattr__(self, name):
                return getattr(bpy.context, name)
        op = SimpleNamespace(picking=None, _cursor=lambda *_a: None)
        with bpy.context.temp_override(area=self.area, region=self.region):
            self.assertTrue(bpy.ops.view3d.zk_fondant_pick.poll())
            self.assertEqual(pick.ZK_OT_fondant_pick.invoke(op, Context(), None), {'RUNNING_MODAL'})
            self.assertFalse(bpy.ops.view3d.zk_fondant_pick.poll())
        self.assertEqual(waiting, [op])
        self.assertIsNone(tool_preview())
        self.assertIs(pick._picking, op.picking)


def tool_module():
    from ziggys_kitchen import fondant_preview
    return fondant_preview


def tool_preview():
    return tool_module()._preview


class List(Viewport):
    """The saved areas: each keeps its own part and settings."""

    def two(self):
        self.link("Hull", *cube(4.0))
        self.link("Wing", *cube(2.0, at=(5, 0, 0)))
        self.square, self.long = self.part(*box(1, 1, 0.1)), self.part(*box(1.2, 0.4, 0.1), location=(30, 9, 0))
        self.settings.source = self.square
        self.begin()
        self.click((0.5, 0.5, 2))
        self.click((5.2, 0.1, 1))
        with bpy.context.temp_override(area=self.area):
            self.event('RET')
        return self.settings, self.settings.areas

    def test_each_area_keeps_its_part_and_settings(self):
        s, areas = self.two()
        self.assertEqual([a.source for a in areas], [self.square, self.square])
        s.scale, s.overlap, s.overhang, s.flip = 0.5, 20, 40, True    # (area 1 is the one shown)
        s.area_index = 1
        self.assertEqual((s.target, s.scale, s.overlap, s.overhang, s.flip), (areas[1].patch, 1, 5, 100, False))
        s.source, s.scale = self.long, 0.8
        s.area_index = 0
        self.assertEqual((s.target, s.source, s.flip), (areas[0].patch, self.square, True))
        self.assertAlmostEqual(s.scale, 0.5)
        self.assertEqual(areas[1].source, self.long)
        self.assertAlmostEqual(areas[1].scale, 0.8, places=5)

    def test_the_preview_follows_the_list_without_an_unwrap(self):
        s, areas = self.two()
        tool = tool_module()
        self.assertTrue(tool._preview.anchors)
        first = {a.position[0] > 3 for a in tool._preview.anchors}
        s.area_index = 1
        tool.flush()                                                  # (what the replan timer does)
        self.assertFalse(tool._preview.needs_unwrap)
        self.assertNotEqual({a.position[0] > 3 for a in tool._preview.anchors}, first)

    def test_a_target_that_is_no_area(self):
        s, areas = self.two()
        hull = bpy.data.objects["Hull"]
        s.flip = True
        s.target = hull
        self.assertEqual((s.area_index, s.flip, areas[0].flip), (-1, False, True))
        s.scale = 0.3
        self.assertEqual([a.scale for a in areas], [1, 1])            # nothing written to an area
        s.target = areas[1].patch
        self.assertEqual((s.area_index, s.scale), (1, 1))

    def test_place_remove_and_reload(self):
        s, areas = self.two()
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_commit('EXEC_DEFAULT'), {'FINISHED'})
        self.assertIn("Fondant Hull 1", bpy.data.collections)
        path = os.path.join(tempfile.mkdtemp(), "areas.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        s = bpy.context.scene.ziggys_kitchen.fondant
        self.assertEqual([(a.name, a.patch.name) for a in s.areas], [("Hull 1", "Hull 1"), ("Wing 1", "Wing 1")])
        count = len(bpy.data.collections["Fondant Hull 1"].objects)
        self.assertEqual(bpy.ops.zk.fondant_area_remove(), {'FINISHED'})
        self.assertEqual(([a.name for a in s.areas], s.area_index, s.target.name), (["Wing 1"], 0, "Wing 1"))
        self.assertNotIn("Hull 1", bpy.data.objects)
        self.assertNotIn("Hull 1", bpy.data.meshes)
        self.assertEqual(len(bpy.data.collections["Fondant Hull 1"].objects), count)
        bpy.ops.zk.fondant_area_remove()
        self.assertEqual((len(s.areas), s.area_index, s.target), (0, -1, None))
        self.assertFalse(bpy.ops.zk.fondant_area_remove.poll())

    def test_update_without_a_restart(self):
        """Blender reloads only __init__.py of an updated add-on; it has to reload Fondant's modules."""
        import importlib
        from ziggys_kitchen import fondant_area, fondant_mix, fondant_pick, fondant_surface, fondant_uv
        cellfit.zk.unregister()
        old = [(fondant_uv, "is_mapped"), (fondant_area, "Surface"), (fondant_surface, "plan_cells"),
               (fondant_mix, "step_heights"), (fondant_pick, "make_patch")]
        for module, name in old:
            setattr(module, name, None)
        try:
            importlib.reload(cellfit.zk)
        finally:
            cellfit.zk.register()
        for module, name in old:
            self.assertIsNotNone(getattr(module, name), module.__name__)

    def test_a_deleted_patch_does_no_harm(self):
        s, areas = self.two()
        bpy.data.objects.remove(areas[1].patch)
        s.area_index = 1
        tool_module().flush()
        self.assertEqual(tool_preview().error, "Pick a target and a source")
        self.assertEqual(bpy.ops.zk.fondant_area_remove(), {'FINISHED'})

    def test_hidden_patches_still_plan(self):
        s, areas = self.two()
        bpy.data.collections[pick.COLLECTION].hide_viewport = True
        bpy.context.view_layer.update()
        p = self.preview()
        self.assertTrue(p.anchors, p.error)
        self.assertEqual(p.missing, 0.0)

    def test_flip_side(self):
        s, areas = self.two()
        up = tool_preview().anchors
        self.assertTrue(all(a.normal[2] > 0.99 for a in up))
        self.assertEqual(bpy.ops.view3d.zk_fondant_flip('EXEC_DEFAULT'), {'FINISHED'})
        self.assertTrue(s.flip and areas[0].flip)
        tool_module().flush()
        p = tool_preview()
        self.assertTrue(all(a.normal[2] < -0.99 for a in p.anchors))
        self.assertTrue(all(a.position[2] < 2 for a in p.anchors))
        self.assertEqual((len(p.anchors), p.missing), (len(up), 0.0))

    def test_flip_button_place(self):
        tool = tool_module()
        ctx = bpy.context
        self.assertFalse(tool.show_flip(ctx))
        x, y, w, h = tool.flip_rect(ctx, self.region)
        self.assertGreater(x, self.region.width / 2)
        self.assertLessEqual(x + w, self.region.width)

    def test_panel(self):
        class Panel(Layout):
            def row(self, **_kw):
                return Panel(self.log)

            def template_list(self, name, *_a, **_kw):
                self.log.append(("list", name))
        log = Panel()
        tool_module().draw(log, bpy.context)
        self.assertEqual(log.log[0], ("operator", "view3d.zk_fondant_pick"))
        self.assertNotIn(("list", "ZK_UL_fondant_areas"), log.log)    # nothing to show yet
        self.two()
        log = Panel()
        tool_module().draw(log, bpy.context)
        self.assertIn(("list", "ZK_UL_fondant_areas"), log.log)
        self.assertIn(("operator", "zk.fondant_area_remove"), log.log)


del Base, Viewport          # (not to be collected here as tests of their own)

if __name__ == "__main__":
    unittest.main()
