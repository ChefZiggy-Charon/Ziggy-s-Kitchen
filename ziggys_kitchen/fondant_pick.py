"""Fondant: Pick Area. Pick the faces to cover in the viewport and make each area a patch of its own.

The user's rules (interview, 2026-12-22): click and grow, stopping at sharp edges; paint; a new
material or the loose piece as the limit, only the piece that was clicked; the original stays
whole; what doesn't touch is an area of its own; the side is automatic. It works in Object Mode, on
whatever plain mesh is under the mouse; NMS parts and the patches themselves are looked through, so
an area can be picked again after its parts are placed.

The side: parts go on the side of the surface the user was looking at when picking it. A downloaded
mesh's own normals can't be trusted for that, the view can. (Flip Side in the preview changes it.)

Background cost (overhead rule): nothing unless picking. While it runs: one modal and two draw
handlers (removed when it ends, however it ends). A mouse move only moves the brush ring; the
plain meshes in view are listed once per click or stroke, and ray cast on a click and along a
stroke. The highlight is one GPU batch per object, rebuilt only when its picked faces change. No timer, app handler or key map.
"""

import math

import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import core, dpad, fondant_uv
from .fondant_area import Surface, sharp_enough
from .mesh_curves import NAV_EVENTS, _view3d_under_mouse

COLLECTION = "Fondant Areas"
MOST_AREAS = 50              # more separate areas than this in one go is a slip of the brush
FILL_COLOR = (0.20, 0.82, 0.75, 0.45)      # teal, as the preview's outlines
HIDDEN_COLOR = (0.20, 0.82, 0.75, 0.28)    # ... where something (placed parts) lies in front of it
LIT = (0.10, 0.52, 0.50, 0.95)
UNLIT = (0.16, 0.17, 0.20, 0.95)
PLATE = (0.07, 0.08, 0.09, 0.9)
ANGLE_STEP = 5               # degrees per step of Sharp Edges
BRUSH_STEP = 1.2             # times the brush size per step
BRUSH = (4.0, 400.0)         # smallest and largest brush (pixels at UI scale 1)
_picking = None              # Picking while Pick Area runs
_stats = {"surfaces": 0, "rays": 0, "batches": 0}


class NoSurface(Exception):
    """What a click can't pick; the message is shown at the mouse."""


def _settings(context):
    return context.scene.ziggys_kitchen.fondant


def limits(settings):
    """(angle, material) as Surface takes them."""
    return (sharp_enough(settings.pick_angle) if settings.pick_sharp else None), settings.pick_material


# ------------------------------------------------------------------ the picked faces
class Target:
    """One object being picked on: its faces as they are now, and which are picked."""

    def __init__(self, obj, depsgraph):
        _stats["surfaces"] += 1
        self.name = obj.name
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            mesh.calc_loop_triangles()

            def read(items, name, width=1):
                values = np.empty(len(items) * width, np.int32)
                items.foreach_get(name, values)
                return values
            co = np.empty(len(mesh.vertices) * 3, np.float64)
            mesh.vertices.foreach_get("co", co)
            V = fondant_uv._world(co.reshape(-1, 3), evaluated.matrix_world)
            materials = [slot.material.name if slot.material else "" for slot in obj.material_slots]
            number = np.array([materials.index(name) for name in materials] or [0])
            material = number[np.clip(read(mesh.polygons, "material_index"), 0, len(number) - 1)]
            loops = read(mesh.loops, "vertex_index")
            self.surface = Surface(V, read(mesh.polygons, "loop_start"),
                                   read(mesh.polygons, "loop_total"), loops, material)
            layer = mesh.uv_layers.active
            self.uv = None
            if layer is not None:
                uv = np.empty(len(loops) * 2, np.float32)
                layer.uv.foreach_get("vector", uv)
                self.uv = uv.reshape(-1, 2)
            self.corners = read(mesh.loop_triangles, "vertices", 3).reshape(-1, 3)
            self.corner_face = read(mesh.loop_triangles, "polygon_index")
        finally:
            evaluated.to_mesh_clear()
        self.points = V.astype(np.float32)
        self.picked = np.zeros(self.surface.count, bool)
        self.outward = np.ones(self.surface.count, np.int8)    # +1: the face's own normal is out
        self.batch = None
        self.changed = False

    def pieces(self):
        return self.surface.pieces(np.flatnonzero(self.picked))


class Picking:
    """Everything Pick Area knows while it runs."""

    def __init__(self):
        self.targets = {}
        self.steps = []              # for Undo: dicts (target, faces, before, add, seed)
        self.region = None           # pointer of the viewport region the mouse was last in
        self.mouse = None            # in that region
        self.removing = False
        self.stroke = None           # dict while the brush is down
        self.alarm = ""
        self.meshes = []             # plain_meshes at the last click or stroke
        self.areas = self.faces = 0
        self.size = 0.0
        self.handles = []

    def target(self, obj, depsgraph):
        if obj.name not in self.targets:
            self.targets[obj.name] = Target(obj, depsgraph)
        return self.targets[obj.name]

    def _change(self, target, faces, add, outward):
        """Pick or unpick faces; returns (faces that changed, their sides before)."""
        faces = faces[target.picked[faces] != add]
        before = target.outward[faces]
        target.picked[faces] = add
        if add:
            target.outward[faces] = outward(faces)
        target.changed = target.changed or bool(len(faces))
        return faces, before

    def click(self, target, face, view, add, limits, keep=False):
        """Pick (or unpick) what grows from this face. keep: remember the step even if it changed
        nothing, so that another angle can still regrow it."""
        surface = target.surface
        faces, before = self._change(target, surface.grow(face, *limits), add,
                                     lambda new: surface.toward(face, new, view))
        if len(faces) or keep:
            self.steps.append({"target": target, "faces": [faces], "before": [before], "add": add,
                               "seed": (face, view)})
        self.recount()
        return len(faces)

    def begin_stroke(self, add):
        self.stroke = {"target": None, "faces": [], "before": [], "add": add, "seed": None,
                       "last": None}

    def dab(self, target, face, point, radius, view, limits, one_piece):
        """One touch of the brush. The first one sets the object the stroke stays on, and the
        material and the piece as far as its limits say so."""
        stroke, surface, (angle, material) = self.stroke, target.surface, limits
        if stroke["target"] is None:
            stroke.update(target=target, material=surface.material[face],
                          piece=surface.region()[face])
        if material and surface.material[face] != stroke["material"]:
            return 0
        if one_piece and surface.region()[face] != stroke["piece"]:
            return 0
        faces, before = self._change(
            target, surface.dab(face, point, radius, angle, material, view), stroke["add"],
            lambda new: surface.toward(face, new, view))
        if len(faces):
            stroke["faces"].append(faces)
            stroke["before"].append(before)
        return len(faces)

    def end_stroke(self):
        stroke, self.stroke = self.stroke, None
        if stroke is not None and stroke["faces"]:
            self.steps.append(stroke)
        self.recount()

    def undo(self):
        """Take the last click or stroke back; returns it."""
        if not self.steps:
            return None
        step = self.steps.pop()
        target = step["target"]
        for faces, before in zip(reversed(step["faces"]), reversed(step["before"])):
            target.picked[faces] = not step["add"]
            target.outward[faces] = before
        target.changed = True
        self.recount()
        return step

    def regrow(self, limits):
        """The last step again with other limits, if it was a click."""
        if self.steps and self.steps[-1]["seed"] is not None:
            step = self.undo()
            self.click(step["target"], *step["seed"], step["add"], limits, keep=True)

    def recount(self):
        self.areas, self.faces, self.size = 0, 0, 0.0
        for target in self.targets.values():
            picked = np.flatnonzero(target.picked)
            self.areas += len(target.surface.pieces(picked))
            self.faces += len(picked)
            self.size += float(target.surface.area[picked].sum())


# ------------------------------------------------------------------ what is under the mouse
def is_part(obj):
    return any(key in obj for key in ("ObjectID", "GroupID", "nms_id"))


def plain_meshes(context, patches=()):
    """What can be picked on now: (object, its matrix, the inverse) of every mesh in view that is
    no NMS part and none of Fondant's patches. Listed once per click or stroke."""
    return [(obj, obj.matrix_world.copy(), obj.matrix_world.inverted_safe())
            for obj in context.visible_objects
            if obj.type == 'MESH' and not is_part(obj) and obj not in patches]


def surface_under(context, region, rv3d, xy, meshes):
    """(object, face, point, direction of sight) of the nearest of `meshes` under a region point,
    whatever lies in front of it (parts already placed, a patch on the same surface). NoSurface
    when there is none."""
    from bpy_extras import view3d_utils
    view = view3d_utils.region_2d_to_vector_3d(region, rv3d, xy).normalized()
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, xy)
    depsgraph = context.evaluated_depsgraph_get()
    _stats["rays"] += 1
    best, nearest = None, math.inf
    for obj, matrix, inverse in meshes:            # (ray_cast looks at the bounding box first)
        hit, point, _normal, face = obj.ray_cast(inverse @ origin, inverse.to_3x3() @ view,
                                                 depsgraph=depsgraph)
        if hit and face >= 0:
            point = matrix @ point
            away = (point - origin).dot(view)
            if away < nearest:
                best, nearest = (obj, face, point, view), away
    if best is None:
        hit, *_rest, obj, _matrix = context.scene.ray_cast(depsgraph, origin, view)
        raise NoSurface("" if not hit else "An NMS part: pick on a plain mesh" if is_part(obj)
                        else "Can't be picked: a plain mesh only")
    return best


def _sight(region):
    return region.data           # (its own function: background Blender has no view to give)


def brush_radius(region, rv3d, xy, point, pixels):
    """The brush's radius in meters where it touches the surface."""
    from bpy_extras import view3d_utils
    beside = view3d_utils.region_2d_to_location_3d(region, rv3d, (xy[0] + pixels, xy[1]), point)
    here = view3d_utils.region_2d_to_location_3d(region, rv3d, xy, point)
    return (beside - here).length


# ------------------------------------------------------------------ patches
def _patch_name(name):
    """"Hull 1", "Hull 2" ...: the first number not taken."""
    k = 1
    while f"{name[:55]} {k}" in bpy.data.objects:
        k += 1
    return f"{name[:55]} {k}"


def _patch_collection(scene):
    collection = next((c for c in scene.collection.children if c.name.startswith(COLLECTION)), None)
    if collection is None:
        collection = bpy.data.collections.new(COLLECTION)
        scene.collection.children.link(collection)
    return collection


def make_patch(scene, target, faces):
    """One area as an object of its own: shown as wires on the original, never rendered, its faces
    all facing the side it was picked from. It has the original's UV map when that maps the surface,
    and always one made here (Smart UV Project), so choosing the area later needs no unwrap."""
    surface = target.surface
    turned, keep = surface.turned_over(faces, target.outward[faces])
    V, start, loops, corner = surface.patch(faces[keep], turned[keep])
    middle = (V.min(0) + V.max(0)) / 2
    name = _patch_name(target.name)
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(V))
    mesh.vertices.foreach_set("co", (V - middle).astype(np.float32).ravel())
    mesh.loops.add(len(loops))
    mesh.loops.foreach_set("vertex_index", loops.astype(np.int32))
    mesh.polygons.add(len(start))
    mesh.polygons.foreach_set("loop_start", start.astype(np.int32))
    if target.uv is not None:
        mesh.uv_layers.new(name="UVMap").uv.foreach_set("vector", target.uv[corner].ravel())
    mesh.update(calc_edges=True)
    mesh.validate()
    if not fondant_uv.is_mapped(mesh):
        try:
            fondant_uv.unwrap_mesh(mesh)
        except fondant_uv.NoUVMap:
            pass                                   # (the preview says what is missing)
    else:
        add_fresh_map(mesh)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = middle
    obj.display_type = 'WIRE'
    obj.hide_render = True
    _patch_collection(scene).objects.link(obj)
    return obj


def add_fresh_map(mesh):
    """A second UV map beside the model's own, if it can be made: the preview uses the one that
    needs fewer parts."""
    if fondant_uv.FRESH in mesh.uv_layers or not mesh.uv_layers:
        return
    try:
        fondant_uv.add_fresh_map(mesh)
    except fondant_uv.NoUVMap:
        fresh = mesh.uv_layers.get(fondant_uv.FRESH)
        if fresh is not None:
            mesh.uv_layers.remove(fresh)


def make_patches(scene, picking):
    """A patch for every picked piece, the largest first."""
    made = [(target, faces) for target in picking.targets.values() for faces in target.pieces()]
    made.sort(key=lambda each: -each[0].surface.area[each[1]].sum())
    return [make_patch(scene, target, faces) for target, faces in made]


# ------------------------------------------------------------------ heads-up
def _either(names):
    return " or ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def banner(picking, settings):
    """The banner's lines: what is picked, what a click does now, the keys."""
    if picking.areas:
        title = "Pick Area: %d area%s, %s face%s, %.1f m\u00b2" % (
            picking.areas, "s" * (picking.areas != 1), f"{picking.faces:,}",
            "s" * (picking.faces != 1), picking.size)
    else:
        title = "Pick Area: click the surface to cover  |  Looks through placed parts"
    stops = []
    if settings.pick_sharp:
        stops.append("sharp edges")
    if settings.pick_material:
        stops.append("a new material")
    if settings.pick_tool == 'GROW':
        what = "Click: add up to " + _either(stops) if stops else "Click: add the whole loose piece"
        size = "[ ] or Shift+wheel: angle  |  " if settings.pick_sharp else ""
        return [title, what + "  |  Ctrl+click: remove",
                size + "Tab: Paint  |  Backspace: undo  |  Enter or right-click: make areas  |  Esc: cancel"]
    if settings.pick_piece:
        stops.append("the end of the piece")
    what = "Drag: paint" + (", stops at " + _either(stops) if stops else "")
    return [title, what + "  |  Ctrl+drag: remove",
            "[ ] or Shift+wheel: brush size  |  Tab: Grow  |  Backspace: undo  |  "
            "Enter or right-click: make areas  |  Esc: cancel"]


def _wide(text, size):
    return len(text) * size * 0.56


def wrapped(lines, width):
    """The banner's lines, broken at their | where the viewport is too narrow. width: characters."""
    made = []
    for line in lines:
        row = ""
        for piece in line.split("  |  "):
            if row and len(row) + 5 + len(piece) > width:
                made.append(row)
                row = piece
            else:
                row = f"{row}  |  {piece}" if row else piece
        made.append(row)
    return made


def shown_banner(picking, settings, width, ui):
    return fitted(banner(picking, settings), width, ui)


def fitted(lines, width, ui):
    return wrapped(lines, (width - 60 * ui) / (15.0 * ui * 0.56))


def buttons(width, height, ui, settings, lines):
    """The heads-up buttons under the banner: [(key, label, lit, x0, y0, x1, y1)] in region pixels,
    in as many rows as the viewport's width needs."""
    paint = settings.pick_tool == 'PAINT'
    shown = [("GROW", "Grow", not paint), ("PAINT", "Paint", paint), None,
             ("SHARP", f"Sharp Edges {settings.pick_angle:.0f}\u00b0" if settings.pick_sharp
              else "Sharp Edges", settings.pick_sharp),
             ("MATERIAL", "Material", settings.pick_material)]
    if paint:
        shown.append(("PIECE", "Same Piece", settings.pick_piece))
    shown += [None, ("DONE", "Make Areas", False), ("CANCEL", "Cancel", False)]
    return placed_buttons(shown, width, height, ui, lines)


def placed_buttons(shown, width, height, ui, lines):
    """(key, label, lit) buttons (None: a wider gap) in rows under a banner of so many lines."""
    size, gap = 14.0 * ui, 4.0 * ui
    rows, x = [[]], 0.0
    for each in shown:
        if each is None:
            x += 3 * gap
            continue
        w = _wide(each[1], size) + 24.0 * ui
        if rows[-1] and x + w > width - 24.0 * ui:
            rows.append([])
            x = 0.0
        rows[-1].append((*each, x, x + w))
        x += w + gap
    top = height - 52.0 * ui - (lines + 0.5) * 15.0 * ui * 1.45 - 6.0 * ui
    made = []
    for row in rows:
        left = (width - row[-1][-1]) / 2
        made += [(key, label, lit, left + x0, top - 30.0 * ui, left + x1, top)
                 for key, label, lit, x0, x1 in row]
        top -= 34.0 * ui
    return made


def _ring(cx, cy, r, width, n=48):
    out = []
    for k in range(n):
        a, b = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
        p = [(cx + q * math.cos(t), cy + q * math.sin(t)) for q, t in (
            (r, a), (r, b), (r - width, b), (r - width, a))]
        out += [p[0], p[1], p[2], p[0], p[2], p[3]]
    return out


def draw_heads_up(region, ui, lines, shown, mouse, brush, removing, note):
    """The banner, the buttons under it (as placed_buttons gives them), the brush ring (px, None: none)
    and a note at the mouse."""
    size = 15.0 * ui
    w = max(_wide(text, size) for text in lines) + 36 * ui
    h = (len(lines) + 0.5) * size * 1.45
    x0, top = (region.width - w) / 2, region.height - 52.0 * ui
    dpad._fill(dpad._rrect(x0, top - h, x0 + w, top, 8 * ui), PLATE)
    dpad._fill(dpad._rrect(x0, top - h, x0 + 7 * ui, top, 3 * ui), (*FILL_COLOR[:3], 1.0))
    y = top - size * 1.55
    for n, text in enumerate(lines):
        dpad._text(x0 + 20 * ui, y, text, (1.0, 1.0, 1.0, 1.0) if n == 0
                   else (0.82, 0.84, 0.88, 1.0), size * (1.15 if n == 0 else 1.0))
        y -= size * 1.45
    for _key, label, lit, x0, y0, x1, y1 in shown:
        dpad._fill(dpad._rrect(x0, y0, x1, y1, 6 * ui), LIT if lit else UNLIT)
        dpad._text(x0 + 12 * ui, y0 + 9 * ui, label, (1.0, 1.0, 1.0, 1.0), 14.0 * ui)
    if mouse is None:
        return
    x, y = mouse
    if brush is not None:
        dpad._fill(_ring(x, y, brush, 2 * ui),
                   (1.0, 0.42, 0.36, 1.0) if removing else (1.0, 1.0, 1.0, 0.9))
    note = note or ("Remove" if removing else "")
    if note:
        size = 13.0 * ui
        dpad._fill(dpad._rrect(x + 14 * ui, y + 10 * ui, x + 26 * ui + _wide(note, size),
                               y + 10 * ui + size * 1.5, 4 * ui), PLATE)
        dpad._text(x + 20 * ui, y + 15 * ui, note, (1.0, 0.42, 0.36, 1.0), size)


def _draw_plate():
    try:
        picking, context = _picking, bpy.context
        region = context.region
        if picking is None or region is None or region.as_pointer() != picking.region:
            return
        settings, ui = _settings(context), max(context.preferences.system.ui_scale, 0.5)
        lines = shown_banner(picking, settings, region.width, ui)
        draw_heads_up(region, ui, lines,
                      buttons(region.width, region.height, ui, settings, len(lines)), picking.mouse,
                      settings.pick_brush * ui if settings.pick_tool == 'PAINT' else None,
                      picking.removing, picking.alarm)
    except (ReferenceError, AttributeError, TypeError):    # the region or scene went away mid-draw
        pass


def _nearer(rv3d):
    """The view matrix with everything a hair nearer to the eye, at the same place on the screen:
    keeps the highlight from flickering against the surface it lies on."""
    if rv3d.is_perspective:
        return Matrix.Scale(0.998, 4) @ rv3d.view_matrix
    return Matrix.Translation((0.0, 0.0, 0.002 * rv3d.view_distance)) @ rv3d.view_matrix


def highlight_points(target):
    """Corners of the picked faces' triangles, (3 x triangles, 3) float32."""
    return target.points[target.corners[target.picked[target.corner_face]]].reshape(-1, 3)


def _draw_highlight():
    picking, rv3d = _picking, bpy.context.region_data
    if picking is None or rv3d is None:
        return
    shader = core._shader()
    if shader is None:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    for target in picking.targets.values():
        if target.changed or target.batch is None:
            points = highlight_points(target)
            target.batch = batch_for_shader(shader, 'TRIS', {"pos": points}) if len(points) else False
            target.changed = False
            _stats["batches"] += 1
    gpu.state.blend_set('ALPHA')
    try:
        with gpu.matrix.push_pop():
            gpu.matrix.load_matrix(_nearer(rv3d))
            shader.bind()
            for depth, color in (('GREATER', HIDDEN_COLOR), ('LESS_EQUAL', FILL_COLOR)):
                gpu.state.depth_test_set(depth)
                shader.uniform_float("color", color)
                for target in picking.targets.values():
                    if target.batch:
                        target.batch.draw(shader)
    finally:
        gpu.state.depth_test_set('NONE')
        gpu.state.blend_set('NONE')


# ------------------------------------------------------------------ the operator
def start():
    global _picking
    stop()
    _picking = Picking()
    view = bpy.types.SpaceView3D
    _picking.handles = [view.draw_handler_add(_draw_highlight, (), 'WINDOW', 'POST_VIEW'),
                        view.draw_handler_add(_draw_plate, (), 'WINDOW', 'POST_PIXEL')]
    return _picking


def stop(context=None):
    """End picking without making anything: its modal notices at the next event."""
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


BLOCKED = {'TAB', 'DEL', 'BACK_SPACE', 'SPACE', 'LEFTMOUSE', 'RIGHTMOUSE'}
PASSED = {'N', 'T', 'Z'}     # sidebar, toolbar, shading


class ZK_OT_fondant_pick(bpy.types.Operator):
    bl_idname = "view3d.zk_fondant_pick"
    bl_label = "Pick Area"
    bl_description = ("Pick the faces to cover in the viewport: click to grow up to sharp edges, or "
                      "paint. Each area becomes a patch with its own part and settings; the original "
                      "mesh stays whole")
    bl_options = {'UNDO'}

    picking = None

    @classmethod
    def poll(cls, context):
        return (_picking is None and context.mode == 'OBJECT' and context.area is not None
                and context.area.type == 'VIEW_3D')

    def invoke(self, context, event):
        from . import fondant_preview
        fondant_preview.clear_report(context)
        self.picking = start()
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
        if not picking.areas:
            self._end(context)
            return {'CANCELLED'}
        if picking.areas > MOST_AREAS:
            self.report({'WARNING'}, f"{picking.areas} separate areas, at most {MOST_AREAS} at a time: "
                        "turn on Same Piece, or undo some strokes")
            return {'RUNNING_MODAL'}
        self._cursor(context, 'WAIT')
        try:
            made = make_patches(context.scene, picking)
        finally:
            self._end(context)
        fondant_preview.add_areas(context, made)
        self.report({'INFO'}, f"Made {len(made)} area{'s' * (len(made) != 1)}")
        return {'FINISHED'}

    def adjust(self, context, direction):
        """One step up or down: the brush size, or the angle of Sharp Edges (the last click grows
        again with it)."""
        settings = _settings(context)
        if settings.pick_tool == 'PAINT':
            settings.pick_brush = min(max(settings.pick_brush * BRUSH_STEP ** direction, BRUSH[0]), BRUSH[1])
        elif settings.pick_sharp:
            settings.pick_angle = min(max(settings.pick_angle + ANGLE_STEP * direction, 0), 180)
            self.picking.regrow(limits(settings))

    def press(self, context, key):
        """A heads-up button."""
        settings = _settings(context)
        if key == 'DONE':
            return self._finish(context)
        if key == 'CANCEL':
            self._end(context)
            return {'CANCELLED'}
        if key in ('GROW', 'PAINT'):
            settings.pick_tool = key
        else:
            name = {'SHARP': "pick_sharp", 'MATERIAL': "pick_material", 'PIECE': "pick_piece"}[key]
            setattr(settings, name, not getattr(settings, name))
            if settings.pick_tool == 'GROW':
                self.picking.regrow(limits(settings))
        return {'RUNNING_MODAL'}

    def touch(self, context, area, region, xy):
        """A click (Grow), or the brush from where it last was to here (Paint)."""
        settings, picking, rv3d = _settings(context), self.picking, _sight(region)
        stroke = picking.stroke
        ui = max(context.preferences.system.ui_scale, 0.5)
        pixels = settings.pick_brush * ui
        places = [xy]
        if stroke is not None and stroke["last"] is not None:
            last, here = Vector(stroke["last"]), Vector(xy)
            count = min(40, max(1, math.ceil((here - last).length / max(2.0, 0.35 * pixels))))
            places = [tuple(last.lerp(here, (k + 1) / count)) for k in range(count)]
        picking.alarm = ""
        with context.temp_override(area=area, region=region):
            if stroke is None or stroke["last"] is None:
                patches = {each.patch for each in settings.areas
                           if each.patch is not None and not each.whole}
                picking.meshes = plain_meshes(bpy.context, patches)
            for place in places:
                try:
                    obj, face, point, view = surface_under(bpy.context, region, rv3d, place,
                                                           picking.meshes)
                except NoSurface as reason:
                    picking.alarm = str(reason)
                    continue
                if stroke is not None and stroke["target"] not in (None, picking.targets.get(obj.name)):
                    continue                               # a stroke stays on its object
                if obj.name not in picking.targets:
                    self._cursor(context, 'WAIT')
                    target = picking.target(obj, context.evaluated_depsgraph_get())
                    self._cursor(context, 'CROSSHAIR')
                target = picking.targets[obj.name]
                if stroke is None:
                    picking.click(target, face, view, not picking.removing, limits(settings))
                else:
                    radius = brush_radius(region, rv3d, place, point, pixels)
                    picking.dab(target, face, point, radius, view, limits(settings), settings.pick_piece)
        if stroke is not None:
            stroke["last"] = xy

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
        settings = _settings(context)
        if kind == 'RIGHTMOUSE':       # on the release: Blender's own menu opens on what is left over
            return self._finish(context) if event.value == 'RELEASE' else {'RUNNING_MODAL'}
        wheel = {'WHEELUPMOUSE': 1, 'WHEELDOWNMOUSE': -1}.get(kind) if event.shift else None
        step = wheel or {'RIGHT_BRACKET': 1, 'LEFT_BRACKET': -1}.get(kind)
        if step:
            if press:
                self.adjust(context, step)
                core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        if kind == 'BACK_SPACE' or (kind == 'Z' and event.ctrl):
            if press and picking.stroke is None:
                picking.undo()
                core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        if kind == 'TAB' and press and picking.stroke is None:
            settings.pick_tool = 'GROW' if settings.pick_tool == 'PAINT' else 'PAINT'
            area.tag_redraw()
        if kind == 'LEFTMOUSE' and press:
            picking.mouse, picking.region = xy, region.as_pointer()
            ui = max(context.preferences.system.ui_scale, 0.5)
            lines = len(shown_banner(picking, settings, region.width, ui))
            for key, _label, _lit, x0, y0, x1, y1 in buttons(region.width, region.height, ui, settings,
                                                             lines):
                if x0 <= xy[0] <= x1 and y0 <= xy[1] <= y1:
                    core.tag_redraw(context)
                    return self.press(context, key)
            if settings.pick_tool == 'PAINT':
                picking.begin_stroke(not event.ctrl)
            self.touch(context, area, region, xy)
            core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        if kind not in NAV_EVENTS and (kind in BLOCKED or (len(kind) == 1 and kind not in PASSED)):
            return {'RUNNING_MODAL'}                       # no edits of the scene while picking
        return {'PASS_THROUGH'}


def register():
    bpy.utils.register_class(ZK_OT_fondant_pick)


def unregister():
    stop()
    bpy.utils.unregister_class(ZK_OT_fondant_pick)
