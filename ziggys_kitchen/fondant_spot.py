"""Fondant: Redo Spot. Pick placed parts of a saved area, or open places in it, to replace just those
(user's interview, 2026-12-22: "replacing only that spot (the other parts stay put and count as
cover)").

Click or drag over the area in the viewport: the part under the mouse, and with a larger brush every
part whose middle lies under the brush. Where the surface is open, the whole open place is picked.
Then the preview shows the new parts; until they replace the old ones the panel's settings are the
spot's, not the area's.

Background cost (overhead rule): nothing unless picking. While it runs: one modal and two draw
handlers (removed when it ends, however it ends). A mouse move casts rays only while the button is
down: at the area's own parts and its patch. The highlight is rebuilt when the picked parts change.
"""

import math
from dataclasses import dataclass

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from . import core, fondant_link, fondant_pick, fondant_solid, fondant_surface, fondant_uv
from .mesh_curves import NAV_EVENTS, _view3d_under_mouse

PICKED = (0.98, 0.42, 0.34)  # red, as for removing: these go
OPEN_COLOR = (1.0, 0.42, 0.34, 0.75)
BRUSH = (4.0, 400.0)         # smallest and largest brush (pixels at UI scale 1)
BRUSH_STEP = 1.2
_picking = None              # Picking while Redo Spot runs
_stats = {"rays": 0, "highlights": 0}


@dataclass
class Spot:
    """What is redone: which parts go, the surface they cover, and the open places picked."""
    names: set
    faces: tuple             # fondant_surface.Faces of those parts
    points: object           # (n, 3) samples of the open places
    reach: float             # the surface within this of them belongs to the spot (m)
    text: str = ""
    size: float = 0.0        # half the smaller side of the area's parts (m)

    def fills(self, matrix):
        """Was the part that was deleted here in one of the open places?"""
        if not len(self.points):
            return False
        away = np.linalg.norm(self.points - np.array(matrix.translation), axis=1)
        return bool(away.min() <= self.size)


class Picking:
    """Everything Redo Spot knows while it runs."""

    def __init__(self, scene, area, record, found, flip):
        self.area, self.axes, self.axis = area.name, record.axes, area.axis
        self.patch = area.patch
        self.parts = {obj.name: (obj, obj.matrix_world.copy(), obj.matrix_world.inverted_safe())
                      for obj in found.parts}
        faces = fondant_link.faces_of(found.parts, self.axes, self.axis)
        self.middle = {}                           # name -> the middle of its outer face
        for each, objects in zip(faces, self._grouped(found.parts)):
            for obj, center in zip(objects, each.parts["center"]):
                self.middle[obj.name] = center
        sizes = np.concatenate([each.plate.smaller * each.parts["size"] for each in faces])
        self.size = float(np.median(sizes)) / 2
        self._open_places(record, faces, flip)
        self.names, self.places = set(), set()     # what is picked: parts, and open places by number
        self.steps = []                            # for Undo: (parts, places, added)
        self.stroke = None                         # the same while the brush is down
        self.region = self.mouse = None
        self.removing = False
        self.alarm = ""
        self.drawings, self.handles = None, []

    def _grouped(self, objects):
        """The parts by kind, in the order faces_of gives them (without those it can't measure)."""
        groups = {}
        for obj in objects:
            groups.setdefault(fondant_link.kind_of(obj), []).append(obj)
        return [members for kind, members in groups.items()
                if fondant_link.plate_of(members[0], self.axes.get(kind, self.axis), kind) is not None]

    def _open_places(self, record, faces, flip):
        """The surface no part hides, as places that don't touch each other."""
        depsgraph = bpy.context.evaluated_depsgraph_get()
        maps = fondant_uv.target_maps(self.patch, depsgraph, may_unwrap=True)
        _name, V, T, UV, _warnings = next((each for each in maps if each[0] == record.map), maps[0])
        self.surface, self.tree = (V, T), None
        if flip:
            T, UV = T[:, ::-1], UV[:, ::-1]
        mesh = fondant_uv.analyze(V, T, UV)
        samples = fondant_uv.sample(mesh, 2 * self.size / fondant_surface.SAMPLES)
        hidden = fondant_surface.hidden_by(samples.pos, samples.nrm, faces)
        at = np.flatnonzero(~hidden)
        number = np.full(len(hidden), -1)
        number[at] = np.arange(len(at))
        beside = fondant_surface.neighbors(samples)[at]
        other = np.where(beside >= 0, number[beside], -1)
        row, column = np.nonzero(other >= 0)
        self.cell = samples.cell
        self.open, self.open_axes = samples.pos[at], samples.axes[at]
        self.open_place = fondant_uv._components(len(at), np.stack([row, other[row, column]], 1))

    # ---------------------------------------------------------------- picking
    def _on_surface(self, origin, view):
        """Where this line of sight meets the area's surface, or None. A whole mesh may be deleted once
        its parts are placed: Blender can't ray cast that, so its triangles are searched here."""
        if self.tree is None:
            matrix = self.patch.matrix_world
            inverse = matrix.inverted_safe()
            try:
                hit, point, _normal, _face = self.patch.ray_cast(inverse @ origin, inverse.to_3x3() @ view)
                return matrix @ point if hit else None
            except RuntimeError:                   # (not in the scene, or in a collection that is off)
                V, T = self.surface
                self.tree = BVHTree.FromPolygons(V.tolist(), T.tolist(), all_triangles=True)
        return self.tree.ray_cast(origin, view)[0]

    def under(self, origin, view, radius_at):
        """(part names, open places) under the brush along this line of sight; ValueError with what
        to say when there is nothing to pick. radius_at: point -> the brush's radius there (m)."""
        _stats["rays"] += 1
        name, nearest, where = None, math.inf, None
        for key, (obj, matrix, inverse) in self.parts.items():
            hit, point, _normal, _face = obj.ray_cast(inverse @ origin, inverse.to_3x3() @ view)
            if hit:
                away = (matrix @ point - origin).dot(view)
                if away < nearest:
                    name, nearest, where = key, away, matrix @ point
        point = self._on_surface(origin, view)
        if point is not None:
            away = (point - origin).dot(view)
            if name is None or away < nearest - 2 * self.size:      # (the part is on the far side)
                name, where = None, point
        if where is None:
            raise ValueError("Pick on the area's parts")
        radius, spot = radius_at(where), np.array(where)
        names = {name} if name is not None else set()
        names |= {key for key, middle in self.middle.items() if np.linalg.norm(middle - spot) <= radius}
        places = set()
        if len(self.open):
            away = np.linalg.norm(self.open - spot, axis=1)
            near = away <= (radius if name is not None else max(radius, 1.5 * self.cell))
            places = set(np.unique(self.open_place[near]).tolist())
        if not names and not places:
            raise ValueError("Nothing open here")
        return names, places

    def pick(self, names, places, add):
        """Pick (or unpick) these; the ones that changed go on the step being made."""
        if add:
            names, places = names - self.names, places - self.places
            self.names |= names
            self.places |= places
        else:
            names, places = names & self.names, places & self.places
            self.names -= names
            self.places -= places
        if names or places:
            self.drawings = None
        if self.stroke is None:
            self.steps.append((names, places, add))
        else:
            self.stroke[0].update(names)
            self.stroke[1].update(places)

    def begin_stroke(self, add):
        self.stroke = (set(), set(), add)

    def end_stroke(self):
        stroke, self.stroke = self.stroke, None
        if stroke is not None and (stroke[0] or stroke[1]):
            self.steps.append(stroke)

    def undo(self):
        if self.steps:
            names, places, add = self.steps.pop()
            if add:
                self.names -= names
                self.places -= places
            else:
                self.names |= names
                self.places |= places
            self.drawings = None

    def text(self):
        parts, places = len(self.names), len(self.places)
        what = [f"{count} {word}{'s' * (count != 1)}" for count, word in (
            (parts, "part"), (places, "open place")) if count]
        return "Spot: " + " and ".join(what) if what else ""

    def _picked_open(self):
        return np.isin(self.open_place, sorted(self.places))

    def spot(self):
        objects = [self.parts[name][0] for name in sorted(self.names)]
        return Spot(set(self.names), fondant_link.faces_of(objects, self.axes, self.axis),
                    self.open[self._picked_open()], 0.75 * self.cell, self.text(), self.size)

    # ---------------------------------------------------------------- the highlight
    def highlight(self):
        """(drawings of the picked parts, triangles of the picked open places), made anew only when
        the pick has changed."""
        if self.drawings is None:
            _stats["highlights"] += 1
            groups = {}
            for name in sorted(self.names):
                obj = self.parts[name][0]
                groups.setdefault(fondant_link.kind_of(obj), []).append(obj)
            made = []
            for members in groups.values():
                shape = fondant_solid.shape_of(members[0].data, np.eye(3))
                made.append(fondant_solid.Drawing(shape, [obj.matrix_world for obj in members],
                                                  fondant_solid.tones(PICKED, len(members))))
            chosen = self._picked_open()
            middle, u, v = self.open[chosen], self.open_axes[chosen, 0] / 2, self.open_axes[chosen, 1] / 2
            corner = middle - u - v, middle + u - v, middle + u + v, middle - u + v
            quads = np.stack([corner[k] for k in (0, 1, 2, 0, 2, 3)], 1).reshape(-1, 3)
            self.drawings = [made, quads.astype(np.float32), None]
        return self.drawings


def banner(picking):
    what = picking.text()
    return [f"Redo {what}" if what else "Redo Spot: click the parts to replace",
            "Click or drag: a part, or an open place  |  Ctrl+click: remove",
            "[ ] or Shift+wheel: brush size  |  Backspace: undo  |  Enter or right-click: preview  |  "
            "Esc: cancel"]


BUTTONS = [("DONE", "Preview Spot", True), ("CANCEL", "Cancel", False)]


# ------------------------------------------------------------------ drawing
def _draw_plate():
    try:
        picking, context = _picking, bpy.context
        region = context.region
        if picking is None or region is None or region.as_pointer() != picking.region:
            return
        ui = max(context.preferences.system.ui_scale, 0.5)
        lines = fondant_pick.fitted(banner(picking), region.width, ui)
        fondant_pick.draw_heads_up(
            region, ui, lines,
            fondant_pick.placed_buttons(BUTTONS, region.width, region.height, ui, len(lines)),
            picking.mouse, context.scene.ziggys_kitchen.fondant.spot_brush * ui, picking.removing,
            picking.alarm)
    except (ReferenceError, AttributeError, TypeError):    # the region or scene went away mid-draw
        pass


def _draw_highlight():
    picking, rv3d = _picking, bpy.context.region_data
    if picking is None or rv3d is None or not (picking.names or picking.places):
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    try:
        drawings = picking.highlight()
    except ReferenceError:                         # a part went away
        return
    depth_mask = gpu.state.depth_mask_get()
    gpu.state.depth_test_set('LESS_EQUAL')
    gpu.state.depth_mask_set(True)
    try:
        for drawing in drawings[0]:
            drawing.draw(rv3d)
        shader = core._shader()
        if len(drawings[1]) and shader is not None:
            if drawings[2] is None:
                drawings[2] = batch_for_shader(shader, 'TRIS', {"pos": drawings[1]})
            gpu.state.depth_mask_set(False)
            gpu.state.blend_set('ALPHA')
            with gpu.matrix.push_pop():
                gpu.matrix.load_matrix(fondant_pick._nearer(rv3d))
                shader.bind()
                shader.uniform_float("color", OPEN_COLOR)
                drawings[2].draw(shader)
    finally:
        gpu.state.depth_mask_set(depth_mask)
        gpu.state.depth_test_set('NONE')
        gpu.state.blend_set('NONE')


# ------------------------------------------------------------------ the operator
def start(scene):
    """Begin picking on the area shown in the panel. ValueError when its parts can't be found."""
    global _picking
    from . import fondant_preview
    stop()
    settings = scene.ziggys_kitchen.fondant
    area = fondant_preview.active_area(settings)
    if area is not None and not area.placed:
        fondant_link.adopt(scene, area)
    record = fondant_link.read(area)
    found = fondant_link.find(scene, area, record) if record is not None else None
    if found is None or not found.parts:
        raise ValueError("This area's parts were not found: place them first")
    _picking = Picking(scene, area, record, found, settings.flip)
    view = bpy.types.SpaceView3D
    _picking.handles = [view.draw_handler_add(_draw_highlight, (), 'WINDOW', 'POST_VIEW'),
                        view.draw_handler_add(_draw_plate, (), 'WINDOW', 'POST_PIXEL')]
    return _picking


def stop(context=None):
    """End picking without redoing anything: its modal notices at the next event."""
    global _picking
    if _picking is None:
        return
    for handle in _picking.handles:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(handle, 'WINDOW')
        except (ValueError, RuntimeError):
            pass
    _picking = None
    core.tag_redraw(context)


class ZK_OT_fondant_spot(bpy.types.Operator):
    bl_idname = "view3d.zk_fondant_spot"
    bl_label = "Redo Spot"
    bl_description = ("Pick placed parts of this area in the viewport, or open places, and replace only "
                      "those. The area's other parts stay and count as cover. The panel's settings are "
                      "the spot's until then")

    picking = None

    @classmethod
    def poll(cls, context):
        from . import fondant_preview
        settings = context.scene.ziggys_kitchen.fondant
        return (_picking is None and context.mode == 'OBJECT' and context.area is not None
                and context.area.type == 'VIEW_3D' and settings.source is not None
                and fondant_preview.is_placed(fondant_preview.active_area(settings)))

    def invoke(self, context, event):
        from . import fondant_preview
        fondant_preview.clear_report(context)      # (its parts are shown again)
        context.view_layer.update()
        try:
            self.picking = start(context.scene)
        except ValueError as reason:
            self.report({'WARNING'}, str(reason))
            return {'CANCELLED'}
        region = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        self.picking.region = region.as_pointer() if region is not None else None
        self._cursor(context, 'CROSSHAIR')
        context.window_manager.modal_handler_add(self)
        core.tag_redraw(context)
        return {'RUNNING_MODAL'}

    def _cursor(self, context, name=None):
        try:
            if name is None:
                context.window.cursor_modal_restore()
            else:
                context.window.cursor_modal_set(name)
        except (AttributeError, TypeError, RuntimeError):
            pass

    def _end(self, context):
        if _picking is self.picking:
            stop(context)
        self._cursor(context)

    def cancel(self, context):          # Blender ended the modal itself (file load, window closed)
        self._end(context)

    def _finish(self, context):
        from . import fondant_preview
        picking = self.picking
        if not picking.names and not picking.places:
            self._end(context)
            return {'CANCELLED'}
        spot = picking.spot()
        self._end(context)
        fondant_preview.start_preview(context, spot)
        return {'FINISHED'}

    def touch(self, context, area, region, xy):
        """The brush, from where it last was to here."""
        from bpy_extras import view3d_utils
        picking, rv3d = self.picking, fondant_pick._sight(region)
        ui = max(context.preferences.system.ui_scale, 0.5)
        pixels = context.scene.ziggys_kitchen.fondant.spot_brush * ui
        places = [xy]
        if self.last is not None:
            last, here = Vector(self.last), Vector(xy)
            count = min(40, max(1, math.ceil((here - last).length / max(4.0, 0.5 * pixels))))
            places = [tuple(last.lerp(here, (k + 1) / count)) for k in range(count)]
        self.last = xy
        picking.alarm = ""
        for place in places:
            view = view3d_utils.region_2d_to_vector_3d(region, rv3d, place).normalized()
            origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, place)
            try:
                names, open_places = picking.under(
                    origin, view,
                    lambda point: fondant_pick.brush_radius(region, rv3d, place, point, pixels))
            except ValueError as reason:
                picking.alarm = str(reason)
                continue
            picking.pick(names, open_places, picking.stroke[2])

    last = None                         # where the brush last was, while it is down

    def modal(self, context, event):
        picking = self.picking
        if picking is None or _picking is not picking:     # another tool, a new file, the add-on off
            self._end(context)
            return {'CANCELLED'}
        try:
            return self._event(context, event, picking)
        except ReferenceError:                             # the region or an object went away
            self._end(context)
            return {'CANCELLED'}
        except Exception:
            self._end(context)
            raise

    def _event(self, context, event, picking):
        kind, press = event.type, event.value == 'PRESS'
        if kind == 'ESC' and press:
            self._end(context)
            return {'CANCELLED'}
        if kind in ('RET', 'NUMPAD_ENTER') and press:
            return self._finish(context)
        area, region = _view3d_under_mouse(context, event)
        if picking.stroke is not None and kind == 'LEFTMOUSE' and event.value == 'RELEASE':
            picking.end_stroke()                           # (also outside the viewport)
            self.last = None
            core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        if region is None:
            if picking.mouse is not None:
                picking.mouse = None
                core.tag_redraw(context)
            return {'PASS_THROUGH'}                        # the sidebar, a header, another editor
        xy = event.mouse_x - region.x, event.mouse_y - region.y
        if picking.removing != bool(event.ctrl) and picking.stroke is None:
            picking.removing = bool(event.ctrl)
            area.tag_redraw()
        if kind in ('MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'):
            picking.mouse, picking.region = xy, region.as_pointer()
            if picking.stroke is not None:
                self.touch(context, area, region, xy)
                core.tag_redraw(context)
                return {'RUNNING_MODAL'}
            picking.alarm = ""
            area.tag_redraw()
            return {'PASS_THROUGH'}
        if kind == 'RIGHTMOUSE':       # on the release: Blender's own menu opens on what is left over
            return self._finish(context) if event.value == 'RELEASE' else {'RUNNING_MODAL'}
        settings = context.scene.ziggys_kitchen.fondant
        wheel = {'WHEELUPMOUSE': 1, 'WHEELDOWNMOUSE': -1}.get(kind) if event.shift else None
        step = wheel or {'RIGHT_BRACKET': 1, 'LEFT_BRACKET': -1}.get(kind)
        if step:
            if press:
                settings.spot_brush = min(max(settings.spot_brush * BRUSH_STEP ** step, BRUSH[0]), BRUSH[1])
                core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        if kind == 'BACK_SPACE' or (kind == 'Z' and event.ctrl):
            if press and picking.stroke is None:
                picking.undo()
                core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        if kind == 'LEFTMOUSE' and press:
            picking.mouse, picking.region = xy, region.as_pointer()
            ui = max(context.preferences.system.ui_scale, 0.5)
            lines = len(fondant_pick.fitted(banner(picking), region.width, ui))
            for key, _label, _lit, x0, y0, x1, y1 in fondant_pick.placed_buttons(
                    BUTTONS, region.width, region.height, ui, lines):
                if x0 <= xy[0] <= x1 and y0 <= xy[1] <= y1:
                    if key == 'DONE':
                        return self._finish(context)
                    self._end(context)
                    return {'CANCELLED'}
            picking.begin_stroke(not event.ctrl)
            self.last = None
            self.touch(context, area, region, xy)
            core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        if kind not in NAV_EVENTS and (kind in fondant_pick.BLOCKED or (
                len(kind) == 1 and kind not in fondant_pick.PASSED)):
            return {'RUNNING_MODAL'}                       # no edits of the scene while picking
        return {'PASS_THROUGH'}


def register():
    bpy.utils.register_class(ZK_OT_fondant_spot)


def unregister():
    stop()
    bpy.utils.unregister_class(ZK_OT_fondant_spot)
