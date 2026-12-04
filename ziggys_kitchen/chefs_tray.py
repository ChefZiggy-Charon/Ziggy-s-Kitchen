"""Sous Chefs' heads-up picker tray (user, 2026-12-01: mockup D, "plain click swaps").

A tray at the bottom center of the main 3D view, shown while the Sous Chefs panel is open in
Object Mode: the seven races side by side at their true relative heights on one floor line,
Seated / Standing in its header, and the Shy Mode eye. With the mouse on a figure:
- click: add it at the 3D cursor; with Sous Chefs selected, swap them for it instead
  (place, rotation, scale and tags kept); Shift-click always adds,
- drag it out of the tray and let go over the scene: the new figure stands where the mouse
  ray first meets a surface (another Sous Chef is looked through; with a Cleaver cut on, the
  cut-away parts are too), facing the way the view looks; nothing under the mouse = on the
  level of the 3D cursor. A see-through copy of the figure follows the mouse while dragging.
  Esc or right-click cancels.
The top bar drags the tray; it keeps clear of the other tools' heads-up widgets (stacked above
The Cleaver's tray when a cut is on). The readout above it gives the selected figure's sizes
(the panel no longer does, user 2026-12-01) and what a click will do.

Pilot (user, 2026-12-01, mockups B + D): while the first cockpit, its Pilot Rig or its pilot is the active
selected object, a pilot card beside the cockpit (head chips = seat / swap, eye = hide / show, Remove, Move
Pilot when the first cockpit changed). While a figure is dragged, a ring marks the first cockpit's seat; a figure
let go near it on screen (or a seated figure let go anywhere on that cockpit) becomes the pilot. A seated figure
over another cockpit: a tip says why not. New figures face along a selected object's Y axis, else toward you.

Overhead (rule of 2026-11-30): nothing exists while the panel is closed. The panel's draw installs
two draw handlers and the key-map items (mouse move, left press) through a one-shot timer; the
tray's own draw takes them out again (one-shot timer) once the panel is closed. While open: one
draw per viewport redraw (some rectangles, seven small textures made once from
sous_chefs_picker.npz), and a poll + hit test per mouse move over 3D views. Ray casts happen
only while a figure is being dragged, one per mouse move.
"""
import math
import os
import time

import bpy
from mathutils import Matrix, Vector

from . import cleaver, core, dpad
from . import sous_chefs as S

PICKER_FILE = "sous_chefs_picker.npz"       # made by zk_tools/sous_chef_figures/build_picker_pictures.py

# Layout, pixels at UI scale 1, from the tray's lower-left corner
W = 340.0
BAR = 22.0
BODY = 108.0
H = BAR + BODY
TILE_W, TILE_GAP, TILES_X0 = 44.0, 2.0, 10.0
TILE_Y0, TILE_Y1 = 5.0, BODY - 5.0          # tile background
FLOOR_Y = 20.0                              # the floor line the figures stand on (names below it)
FIG_MAX = 74.0                              # the tallest figure (Vy'keen standing) is drawn this tall
EYE_W, SEG_GAP = 24.0, 4.0
SEG = (('SEATED', "SEATED", 48.0), ('STANDING', "STANDING", 58.0))
DRAG_START = 6.0                            # px the mouse moves with the button down before a figure drags
TIP_DELAY = 0.5

COL_PLATE = dpad.COL_PLATE
COL_BAR = dpad.COL_BAR
COL_TILE = (0.17, 0.18, 0.2, 1.0)
COL_TILE_HI = (0.25, 0.26, 0.29, 1.0)
COL_LIT = (0.28, 0.45, 0.70, 1.0)
COL_BTN = dpad.COL_CROSS
COL_BTN_HI = dpad.COL_CROSS_HI
COL_FLOOR = (1.0, 1.0, 1.0, 0.16)
TEXT = (0.92, 0.92, 0.94, 1.0)
DIM = (0.70, 0.71, 0.75, 1.0)
GHOST = (0.55, 0.72, 0.95)

SHORT = {'ARMOURED': "Armoured"}            # names that don't fit a tile


def tallest():
    return max(r[3][2] for r in S.RACES)


def figure_height(race_id, pose):
    r = S.RACE_BY_ID[race_id]
    return (r[4] if pose == S.SEATED else r[3])[2]


def tile_x(i):
    return TILES_X0 + i * (TILE_W + TILE_GAP)


def header_buttons():
    """[(key, x0, x1)] in the top bar, right to left: Shy Mode eye, then Standing, Seated."""
    out, x1 = [], W - 6
    out.append((('EYE',), x1 - EYE_W, x1))
    x1 -= EYE_W + SEG_GAP
    for pose, _label, w in reversed(SEG):
        out.append((('POSE', pose), x1 - w, x1))
        x1 -= w
    return out


# ---------------------------------------------------------------------------
# The tray (position, hit test, drawing)
# ---------------------------------------------------------------------------

class Tray:
    def __init__(self):
        self.pos = None          # dragged spot, None = bottom center
        self.last = None         # (x, y, scale) of the last draw
        self.hover = None
        self.hover_since = 0.0
        self.tip_rect = {}
        self.folded = False      # Shy Mode: only the top bar (and readout)
        self.drag = None         # ('TRAY', dx, dy) | ('BUTTON', key) | ('TILE', race, x, y, moving)
        self.drop = None         # (location, yaw) while a figure is dragged over the scene
        self.target = None       # ('SEAT', cockpit) / ('NOTFIRST', cockpit, first) while dragging a seated figure
        self.mouse = None        # region pixel of the mouse while dragging
        self.drag_first = None   # the first cockpit, found once when a figure's drag starts
        self.facing = None       # the yaw new figures get, found once per click / drag (facing_yaw)

    def height(self):
        return BAR if self.folded else H

    def origin(self, bounds, scale, avoid=(), extra=0.0):
        """The dragged spot or bottom center, inside bounds, moved up (else left) off `avoid`."""
        x0, y0, x1, y1 = bounds
        w, h = W * scale, self.height() * scale
        if self.pos is None:
            x, y = (x0 + x1 - w) / 2, y0 + 28 * scale
        else:
            x, y = self.pos
        clamp = lambda x, y: (min(max(x, x0), max(x1 - w, x0)), min(max(y, y0), max(y1 - h - extra, y0)))  # noqa: E731
        x, y = clamp(x, y)
        gap = 8 * scale
        for _ in range(8):
            hit = [r for r in avoid if x < r[2] + gap and r[0] - gap < x + w and y < r[3] + gap and r[1] - gap < y + h + extra]
            if not hit:
                break
            up = max(r[3] for r in hit) + gap
            if up + h + extra <= y1:
                x, y = clamp(x, up)
            else:
                x, y = clamp(min(r[0] for r in hit) - gap - w, y)
        return x, y

    def hit(self, mx, my):
        """('EYE',) / ('POSE', pose) / ('TILE', race) / ('BAR',) / ('TRAY',) under the mouse, or None."""
        if self.last is None:
            return None
        x, y, sc = self.last
        u, v = (mx - x) / sc, (my - y) / sc
        h = self.height()
        if not (0 <= u <= W and 0 <= v <= h):
            return None
        if v >= h - BAR:
            for key, p0, p1 in header_buttons():
                if p0 <= u <= p1 and v >= h - BAR + 4 and v <= h - 4:
                    return key
            return ('BAR',)
        for i, race in enumerate(S.RACES):
            if tile_x(i) <= u <= tile_x(i) + TILE_W and TILE_Y0 <= v <= TILE_Y1:
                return ('TILE', race[0])
        return ('TRAY',)

    def draw(self, s, bounds, sc, lines, avoid=(), selected_race=None):
        x, y = self.origin(bounds, sc, avoid, (16 * len(lines) + 8) * sc)
        self.last = (x, y, sc)
        h = self.height()
        X = lambda u: x + u * sc      # noqa: E731
        Y = lambda v: y + v * sc      # noqa: E731
        R, F, T = dpad._rrect, dpad._fill, dpad._text
        F(R(x - 2, y - 2, X(W) + 2, Y(h) + 2, 12 * sc), dpad.COL_EDGE)
        F(R(x, y, X(W), Y(h), 10 * sc), COL_PLATE)
        F(R(x, Y(h - BAR), X(W), Y(h), 8 * sc), COL_BAR)
        T(X(10), Y(h - BAR + 7), "SOUS CHEFS", TEXT, int(11 * sc))
        for i in range(3):
            for j in range(2):
                F(dpad._circle(X(92 + i * 5), Y(h - BAR + 8 + j * 6), 1.3 * sc, 8), dpad.COL_DIM)
        tips = self.tip_rect = {}
        seg = [b for b in header_buttons() if b[0][0] == 'POSE']       # one pill behind both poses
        F(R(X(min(b[1] for b in seg)), Y(h - BAR + 4), X(max(b[2] for b in seg)), Y(h - 4), 7 * sc), COL_BTN)
        for key, p0, p1 in header_buttons():
            r = (X(p0), Y(h - BAR + 4), X(p1), Y(h - 4))
            tips[key] = r
            if key == ('EYE',):
                col = COL_LIT if s.shy else (COL_BTN_HI if self.hover == key else COL_BTN)
                F(R(*r, 7 * sc), col)
                cleaver.draw_icon('EYE', (r[0] + r[2]) / 2, Y(h - BAR / 2), 0.85 * sc, col)
            else:
                pose = key[1]
                if s.pose == pose:
                    F(R(*r, 7 * sc), COL_LIT)
                elif self.hover == key:
                    F(R(*r, 7 * sc), COL_BTN_HI)
                T((r[0] + r[2]) / 2, Y(h - BAR / 2), dict((p, l) for p, l, _w in SEG)[pose], TEXT,
                  int(9 * sc), centre=True)
        if not self.folded:
            scale_px = FIG_MAX / tallest() * sc
            tiles = []
            for i, race in enumerate(S.RACES):        # tile backgrounds, then the floor line, then figures
                rid = race[0]
                t0, t1 = X(tile_x(i)), X(tile_x(i) + TILE_W)
                key = ('TILE', rid)
                busy = self.drag is not None and self.drag[0] == 'TILE' and self.drag[1] == rid
                F(R(t0, Y(TILE_Y0), t1, Y(TILE_Y1), 5 * sc), COL_TILE_HI if (self.hover == key or busy) else COL_TILE)
                if rid == selected_race:
                    F(cleaver._frame(t0, Y(TILE_Y0), t1, Y(TILE_Y1), 1.5 * sc), COL_LIT)
                tips[key] = (t0, Y(TILE_Y0), t1, Y(TILE_Y1))
                tiles.append((race, t0, t1, busy))
            F(dpad._rect(X(TILES_X0 + 2), Y(FLOOR_Y) - 0.5 * sc, X(W - TILES_X0 - 2), Y(FLOOR_Y) + 0.5 * sc), COL_FLOOR)
            for race, t0, t1, busy in tiles:
                fh = figure_height(race[0], s.pose) * scale_px
                draw_figure(race[0], s.pose, (t0 + t1) / 2, Y(FLOOR_Y), fh, sc, 0.45 if busy else 1.0)
                T((t0 + t1) / 2, Y(11), SHORT.get(race[0], race[1]), DIM, int(8.5 * sc), centre=True)
        self.draw_tip(s, bounds, sc)
        ty = Y(h) + 8 * sc
        for msg, col in reversed(lines):
            T(x + 1, ty - 1, msg, (0, 0, 0, 0.8), int(11 * sc))
            T(x, ty, msg, col, int(11 * sc))
            ty += 16 * sc

    def draw_tip(self, s, bounds, sc):
        key = self.hover            # header buttons only: a figure's text is in the readout instead
        if key is None or key[0] == 'TILE' or key not in self.tip_rect \
                or time.monotonic() - self.hover_since < TIP_DELAY:
            return
        msg = tip_text(key, s)
        if not msg:
            return
        size = int(11 * sc)
        w = cleaver.text_width(msg, size) + 14 * sc
        h = 20 * sc
        x0, y0, x1, y1 = self.tip_rect[key]
        bx = min(max((x0 + x1) / 2 - w / 2, bounds[0] + 4), max(bounds[2] - w - 4, bounds[0]))
        by = y1 + 6 * sc
        if by + h > bounds[3]:
            by = y0 - h - 6 * sc
        dpad._fill(dpad._rrect(bx - 1, by - 1, bx + w + 1, by + h + 1, 6 * sc), dpad.COL_EDGE)
        dpad._fill(dpad._rrect(bx, by, bx + w, by + h, 5 * sc), COL_PLATE)
        dpad._text(bx + 7 * sc, by + 6 * sc, msg, TEXT, size)


_tray = Tray()
_area = {"region": 0}


def tip_text(key, s, selected=0):
    """The short tooltip of a tray button or figure."""
    if key == ('EYE',):
        return "Shy Mode: fold the tray away while the mouse is off it"
    if key[0] == 'POSE':
        return f"{key[1].title()} figures"
    if key[0] == 'TILE':
        race = S.RACE_BY_ID[key[1]]
        what = f"{race[1]} {s.pose.lower()} ({figure_height(key[1], s.pose):.2f} m)"
        n = selected if selected else _selected_count()
        if n > 0:
            return f"Click: swap the selected for {what} · Shift-click adds"
        return f"Click: add {what} at the 3D cursor · or drag it in"
    return None


def _selected_count():
    ctx = bpy.context
    obj = getattr(ctx, "active_object", None)
    return 1 if (S.is_reference(obj) and obj.select_get()) else 0


def readout(context, s, hover=None):
    """[(text, color)] above the tray: the selected figure's sizes, then what a click does (for the
    figure under the mouse, if any: the figures' "tooltips" live here, so no box covers the tray)."""
    obj = context.active_object
    chosen = S.is_reference(obj) and obj.select_get()
    hint = None
    if hover is not None and hover[0] == 'TILE':
        hint = (tip_text(hover, s, selected=1 if chosen else -1), TEXT)
    if chosen:
        d = obj.dimensions
        race_id, _, pose = obj.get(S.TAG, "").partition("_")
        race = S.RACE_BY_ID.get(race_id)
        name = f"{race[1]} {pose.lower()}" if race else obj.name
        return [(f"{name} (selected): height {d.z:.2f} m · width {d.x:.2f} m · depth {d.y:.2f} m", TEXT),
                hint or ("Click a figure to swap it · Shift-click adds · drag to place", DIM)]
    return [hint or ("Click a figure to add it at the 3D cursor · drag to place", DIM)]


# ---------------------------------------------------------------------------
# Pictures (GPU textures, made once from sous_chefs_picker.npz)
# ---------------------------------------------------------------------------

_pictures = {"data": None, "loaded": False}
_textures = {}


def picker_path():
    return os.path.join(os.path.dirname(__file__), PICKER_FILE)


def pictures():
    """{"<RACE>_<POSE>": uint8 array (h, w, 4), bottom row first}, or {} without the file."""
    if not _pictures["loaded"]:
        _pictures["loaded"] = True
        data = {}
        try:
            import numpy as np
            with np.load(picker_path()) as z:
                for k in z.files:
                    if k not in ("px_per_m", "source"):
                        data[k] = z[k]
        except (OSError, ValueError, KeyError):
            data = {}
        _pictures["data"] = data
    return _pictures["data"]


def texture(key):
    tex = _textures.get(key)
    if tex is None and key not in _textures:
        arr = pictures().get(key)
        if arr is not None:
            try:
                import gpu
                h, w = arr.shape[:2]
                buf = gpu.types.Buffer('FLOAT', w * h * 4, (arr.reshape(-1) / 255.0).tolist())
                tex = gpu.types.GPUTexture((w, h), format='RGBA16F', data=buf)
            except Exception as e:      # noqa: BLE001 no GPU: the tile shows a plain figure shape
                print("Ziggy's Kitchen: Sous Chefs picture", key, e)
                tex = None
        _textures[key] = tex
    return tex


def _image(tex, x0, y0, x1, y1, alpha):
    import gpu
    from gpu_extras.batch import batch_for_shader
    shader = gpu.shader.from_builtin('IMAGE_COLOR')
    gpu.state.blend_set('ALPHA')
    shader.bind()
    shader.uniform_sampler("image", tex)
    shader.uniform_float("color", (1.0, 1.0, 1.0, alpha))
    batch_for_shader(shader, 'TRI_FAN', {"pos": ((x0, y0), (x1, y0), (x1, y1), (x0, y1)),
                                        "texCoord": ((0, 0), (1, 0), (1, 1), (0, 1))}).draw(shader)
    gpu.state.blend_set('NONE')


def draw_figure(race_id, pose, cx, floor_y, height, sc, alpha=1.0):
    """The figure's picture standing on floor_y, `height` px tall; a plain shape without the picture."""
    key = f"{race_id}_{pose}"
    tex = texture(key)
    if tex is not None:
        arr = pictures()[key]
        w = arr.shape[1] * height / arr.shape[0]
        _image(tex, cx - w / 2, floor_y, cx + w / 2, floor_y + height, alpha)
        return
    color = (*S.RACE_BY_ID[race_id][2], alpha)
    head = height * 0.13
    dpad._fill(dpad._rrect(cx - 7 * sc, floor_y, cx + 7 * sc, floor_y + height - head * 1.6, 4 * sc), color)
    dpad._fill(dpad._circle(cx, floor_y + height - head, head, 16), color)


# ---------------------------------------------------------------------------
# Dropping a figure into the scene
# ---------------------------------------------------------------------------

def _view_yaw(rv3d):
    """Turn about Z that makes a figure (front +Y) face the viewer (user, 2026-12-01: "face towards me")."""
    rot = rv3d.view_rotation
    f = rot @ Vector((0.0, 0.0, -1.0))
    if f.x * f.x + f.y * f.y < 1e-4:            # looking straight down / up: face down the screen
        f = rot @ Vector((0.0, 1.0, 0.0))
    return math.atan2(f.x, -f.y)


def axis_yaw(obj):
    """Turn about Z that makes a figure face along the object's Y axis; when that axis points (almost) straight
    up or down, its Z axis (Base Builder parts keep "up" on Y and their forward on Z). None if neither works."""
    m = obj.matrix_world.to_3x3()
    for col in (1, 2):
        a = m.col[col]
        if a.length_squared > 1e-12 and a.x * a.x + a.y * a.y > 0.25 * a.length_squared:
            return math.atan2(-a.x, a.y)
    return None


def facing_yaw(context, exclude=()):
    """Where a new figure faces (user, 2026-12-01): along the Y axis of a selected object (the active one
    first), else toward the viewer. One pass over the selection, once per click or drag."""
    active = context.active_object
    chosen = None
    if active is not None and active not in exclude and active.select_get():
        chosen = active
    else:
        chosen = next((o for o in context.selected_objects if o not in exclude), None)
    if chosen is not None:
        yaw = axis_yaw(chosen)
        if yaw is not None:
            return yaw
    rv3d = getattr(context, "region_data", None)
    return _view_yaw(rv3d) if rv3d is not None else 0.0


def _cut_box(scene):
    """(lo, hi) of The Cleaver's kept box while a cut is on, else None."""
    try:
        if cleaver.cut_active(scene):
            s = cleaver._cleaver(scene)
            return cleaver.slab_box(s.lo, s.hi, s.axes)
    except Exception:       # noqa: BLE001
        pass
    return None


def surface_hit(scene, depsgraph, origin, direction, box=None, tries=16):
    """(location, object) where the ray first meets something that isn't a Sous Chef (and, with a cut,
    isn't cut away), or (None, None)."""
    if box is not None:
        obj, loc = cleaver.pick_through_hit(scene, depsgraph, origin, direction, *box)
        if loc is None or not S.is_reference(obj):
            return loc, (obj if loc is not None else None)
        origin = loc + Vector(direction).normalized() * 1e-3
    o, d = Vector(origin), Vector(direction).normalized()
    for _ in range(tries):
        hit, loc, _n, _i, obj, _m = scene.ray_cast(depsgraph, o, d)
        if not hit:
            return None, None
        if not S.is_reference(obj) and (box is None or cleaver._inside(loc, *box)):
            return loc, obj
        o = loc + d * 1e-3
    return None, None


def surface_under(scene, depsgraph, origin, direction, box=None, tries=16):
    """Where the ray first meets something that isn't a Sous Chef (and, with a cut, isn't cut away)."""
    return surface_hit(scene, depsgraph, origin, direction, box, tries)[0]


_hit = {"obj": None}                 # what the last drop_point ray met (the pilot drag reads it)


def drop_point(context, mx, my):
    """(location, yaw) for a figure let go at region pixel (mx, my)."""
    from bpy_extras import view3d_utils
    region, rv3d = context.region, context.region_data
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my))
    scene = context.scene
    loc, obj = surface_hit(scene, context.evaluated_depsgraph_get(), origin, direction, _cut_box(scene))
    _hit["obj"] = obj
    if loc is None:                             # nothing there: on the level of the 3D cursor
        z = scene.cursor.location.z
        if abs(direction.z) > 1e-6 and (z - origin.z) / direction.z > 0:
            loc = origin + direction * ((z - origin.z) / direction.z)
        else:
            loc = origin + direction * (scene.cursor.location - origin).length
    yaw = _tray.facing if _tray.facing is not None else _view_yaw(rv3d)
    return Vector(loc), yaw


_ghost = {"key": None, "co": None, "tris": None, "bright": None}


def _ghost_mesh(race_id, pose):
    """(vertices, triangles, brightness) of the figure from the data file (cached), or None."""
    key = f"{race_id}_{pose}"
    if _ghost["key"] == key:
        return _ghost["co"], _ghost["tris"], _ghost["bright"]
    import numpy as np
    data = S.load_figures()
    if not data or key + "_v" not in data:
        return None
    co = np.asarray(data[key + "_v"], dtype=np.float32).reshape(-1, 3)
    tris = np.asarray(data[key + "_f"], dtype=np.int32).reshape(-1, 3)
    p0, p1, p2 = co[tris[:, 0]], co[tris[:, 1]], co[tris[:, 2]]
    fn = np.cross(p1 - p0, p2 - p0)
    vn = np.zeros_like(co)
    for k in range(3):
        np.add.at(vn, tris[:, k], fn)
    vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-9)
    light = np.array([-0.4, -0.7, 0.6], dtype=np.float32)
    light /= np.linalg.norm(light)
    bright = 0.45 + 0.55 * np.abs(vn @ light)
    _ghost.update(key=key, co=co, tris=tris.tolist(), bright=bright.tolist())
    return co, _ghost["tris"], _ghost["bright"]


def draw_ghost():
    """POST_VIEW: the dragged figure, see-through, where it would land, with a ring at its feet."""
    drag, drop = _tray.drag, _tray.drop
    if drag is None or drag[0] != 'TILE' or not drag[4] or drop is None:
        return
    context = bpy.context
    if context.region is None or context.region.as_pointer() != _area["region"]:
        return
    s = S.settings_of(context)
    target = _tray.target
    first = _tray.drag_first
    if first is not None:                     # where to drop for the pilot's seat: a ring on the first cockpit's seat
        try:
            c = S.seat_point(first)
            lit = target is not None and target[0] == 'SEAT'
            ring = []
            for i in range(24):
                for a in (i, i + 1):
                    t = 2 * math.pi * a / 24
                    ring.append(tuple(c + Vector((0.3 * math.cos(t), 0.3 * math.sin(t), 0.0))))
            core.draw_lines(ring, (*SEAT_HI, 1.0 if lit else 0.55), width=3.0 if lit else 2.0, depth=False)
        except ReferenceError:
            _tray.drag_first = None
    if target is not None:                    # over a cockpit: outline it; on the first one, the ghost on the seat
        try:
            core.draw_lines(_box_lines(target[1]), (*(SEAT_HI if target[0] == 'SEAT' else WARN[:3]), 0.9),
                            width=2.0, depth=False)
            if target[0] == 'SEAT':
                mesh = _ghost_mesh(drag[1], S.SEATED)
                if mesh is not None:
                    import numpy as np
                    co, tris, bright = mesh
                    mat = np.array(S.pilot_world(target[1], drag[1]), dtype=np.float32)
                    pts = co @ mat[:3, :3].T + mat[:3, 3]
                    core.draw_shaded_mesh(pts.tolist(), bright, tris, (*GHOST, 0.55), depth=False)
        except ReferenceError:
            _tray.target = None
        return
    loc, yaw = drop
    m = Matrix.Translation(loc) @ Matrix.Rotation(yaw, 4, 'Z')
    mesh = _ghost_mesh(drag[1], s.pose)
    if mesh is not None:
        import numpy as np
        co, tris, bright = mesh
        mat = np.array(m, dtype=np.float32)
        pts = co @ mat[:3, :3].T + mat[:3, 3]
        core.draw_shaded_mesh(pts.tolist(), bright, tris, (*GHOST, 0.55), depth=True)
    ring = []
    n = 32
    for i in range(n):
        for a in (i, i + 1):
            t = 2 * math.pi * a / n
            ring.append(tuple(loc + Vector((0.45 * math.cos(t), 0.45 * math.sin(t), 0.01))))
    core.draw_lines(ring, (*GHOST, 0.9), width=2.0, depth=False)


# ---------------------------------------------------------------------------
# Showing the tray
# ---------------------------------------------------------------------------

def visible(context):
    return core.is_open(S.KEY) and getattr(context, "mode", 'OBJECT') == 'OBJECT'


def obstacles(context, region):
    """The other tools' heads-up widgets here, The Cleaver's tray (and its readout) included."""
    out = list(cleaver.obstacles(context, region))
    try:
        cs = cleaver._cleaver(context.scene)
        if cs is not None and cs.on and cleaver._pad.last and cleaver._pad_area.get("region") == region.as_pointer():
            x, y, sc = cleaver._pad.last
            out.append((x, y, x + cleaver.W * sc, y + (cleaver._pad.height() + 44) * sc))
    except Exception:       # noqa: BLE001
        pass
    return out


def draw_hud():
    context = bpy.context
    if not core.is_open(S.KEY):
        queue_install(False)        # the panel was closed: take the tray's handlers out again
        return
    region, area = context.region, context.area
    if region is None or area is None:
        return
    if not visible(context):
        return
    main = cleaver._main_area(context.screen)
    if main is None or main.as_pointer() != area.as_pointer() or cleaver._plate_region(area) != region:
        return
    _area["region"] = region.as_pointer()
    s = S.settings_of(context)
    sc = max(context.preferences.system.ui_scale, 0.5)
    bounds = cleaver.clear_bounds(context, region)
    obj = context.active_object
    selected_race = None
    if S.is_reference(obj) and obj.select_get():
        selected_race = obj.get(S.TAG, "").partition("_")[0]
    avoid = obstacles(context, region)
    _tray.draw(s, bounds, sc, readout(context, s, _tray.hover), avoid, selected_race)
    info = card_info(context)
    if info is not None:
        _card.region = region.as_pointer()
        tx, ty, tsc = _tray.last
        tray_rect = (tx, ty, tx + W * tsc, ty + (_tray.height() + 44) * tsc)
        draw_card(context, info, bounds, sc, list(avoid) + [tray_rect])
    else:
        _card.last = _card.info = None
    draw_drag_tip(sc, bounds)


def redraw():
    core.tag_redraw()


def note_hover(hover):
    _tray.hover = hover
    _tray.hover_since = time.monotonic()
    if hover is not None and hover[0] in ('EYE', 'POSE', 'TILE'):
        def due():
            if _tray.hover == hover:
                redraw()
            return None
        bpy.app.timers.register(due, first_interval=TIP_DELAY + 0.05)


_fold = {"pending": False}


def _fold_now():
    if _fold["pending"]:
        _fold["pending"] = False
        s = S.settings_of(bpy.context) if getattr(bpy.context, "scene", None) else None
        if s is not None and s.shy and _tray.drag is None:
            _tray.folded = True
            _tray.hover = None
            redraw()
    return None


def track_fold(s, over):
    """Shy Mode: open while the mouse is on the tray, fold after the delay once it leaves
    (the delay is The Cleaver's Shy Mode Delay in the preferences)."""
    if not s.shy:
        if _tray.folded:
            _tray.folded = False
            redraw()
        _fold["pending"] = False
        return
    if over or _tray.drag is not None:
        _fold["pending"] = False
        if _tray.folded:
            _tray.folded = False
            redraw()
    elif not _tray.folded and not _fold["pending"]:
        _fold["pending"] = True
        if not bpy.app.timers.is_registered(_fold_now):
            bpy.app.timers.register(_fold_now, first_interval=cleaver.fold_delay())


def _over(context, event):
    if context.region is None or context.region.as_pointer() != _area["region"]:
        return None
    return _tray.hit(event.mouse_region_x, event.mouse_region_y)


def _over_card(context, event):
    if context.region is None or context.region.as_pointer() != _card.region or _card.last is None:
        return None
    return _card.hit(event.mouse_region_x, event.mouse_region_y)


def _over_any(context, event):
    return _over(context, event) or _over_card(context, event)


def selected_chefs(context):
    return [o for o in context.selected_objects if S.is_reference(o) and o.library is None]


def click_figure(context, race_id, add):
    """A click on a figure: swap the selected Sous Chefs for it, or add it at the 3D cursor."""
    s = S.settings_of(context)
    s.race = race_id
    chefs = [] if add else selected_chefs(context)
    if chefs:
        S.swap_references(chefs, race_id, s.pose)
        return 'SWAP', chefs
    yaw = facing_yaw(context)
    obj = S.add_reference(context, race_id, s.pose)
    if obj.data.get("zk_source") != "data":     # the simple figures face -Y
        yaw += math.pi
    obj.rotation_euler = (0.0, 0.0, yaw)
    return 'ADD', [obj]


def drop_figure(context, race_id, location, yaw):
    s = S.settings_of(context)
    s.race = race_id
    obj = S.add_reference(context, race_id, s.pose)
    obj.location = location
    if obj.data.get("zk_source") != "data":     # the simple figures face -Y
        yaw += math.pi
    obj.rotation_euler = (0.0, 0.0, yaw)
    return obj


class ZK_OT_chefs_tray(bpy.types.Operator):
    """Sous Chefs' picker tray: runs on mouse moves and left presses in a 3D view while the
    tray is up (key map, first in line) and lets everything through unless the mouse is on it."""
    bl_idname = "view3d.zk_chefs_tray"
    bl_label = "Sous Chefs Tray"
    bl_options = {'INTERNAL', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.area is not None and context.area.type == 'VIEW_3D' and context.region is not None
                and context.region.type == 'WINDOW' and visible(context))

    def invoke(self, context, event):
        s = S.settings_of(context)
        key = _over(context, event)
        if context.region.as_pointer() == _area["region"]:
            was = _tray.folded
            track_fold(s, key is not None)
            if was and not _tray.folded:
                key = _over(context, event)
        if key is None:
            key = _over_card(context, event)
        hover = key if key is not None and key[0] in ('EYE', 'POSE', 'TILE') else None
        if hover != _tray.hover:
            note_hover(hover)
            context.area.tag_redraw()
        chover = key if key is not None and key[0] == 'CARD' and key[1] != 'BODY' else None
        if chover != _card.hover:
            _card.hover = chover
            context.area.tag_redraw()
        if event.type != 'LEFTMOUSE' or key is None:
            return {'PASS_THROUGH'}
        mx, my = event.mouse_region_x, event.mouse_region_y
        if key[0] in ('BAR', 'TRAY'):
            x, y, _sc = _tray.last
            _tray.drag = ('TRAY', mx - x, my - y)
        elif key[0] == 'TILE':
            _tray.drag = ('TILE', key[1], mx, my, False)
            self.shift = event.shift
            _tray.drag_first = S.first_cockpit(context.scene)
            _tray.facing = facing_yaw(context)
        else:
            _tray.drag = ('BUTTON', key)          # acts on release over the same button
        context.window_manager.modal_handler_add(self)
        redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        drag = _tray.drag
        if drag is None or event.type in {'ESC', 'RIGHTMOUSE', 'WINDOW_DEACTIVATE'}:
            return self._end(context, cancelled=True)
        released = event.type == 'LEFTMOUSE' and event.value == 'RELEASE'
        mx, my = event.mouse_region_x, event.mouse_region_y
        if drag[0] == 'TRAY':
            if event.type == 'MOUSEMOVE':
                _tray.pos = (mx - drag[1], my - drag[2])
                redraw()
            elif released:
                return self._end(context)
            return {'RUNNING_MODAL'}
        if drag[0] == 'BUTTON':
            if released:
                if drag[1][0] == 'CARD':
                    if _over_card(context, event) == drag[1]:
                        msg = card_action(context, drag[1])
                        if msg:
                            self.report({'INFO'}, msg)
                    return self._end(context)
                if _over(context, event) == drag[1]:
                    s = S.settings_of(context)
                    if drag[1] == ('EYE',):
                        s.shy = not s.shy
                    else:
                        s.pose = drag[1][1]
                return self._end(context)
            return {'RUNNING_MODAL'}
        # a figure: a click, or a drag into the scene
        race_id, x0, y0, moving = drag[1], drag[2], drag[3], drag[4]
        if event.type == 'MOUSEMOVE':
            if not moving and math.hypot(mx - x0, my - y0) >= DRAG_START * _tray.last[2]:
                moving = True
                _tray.drag = ('TILE', race_id, x0, y0, True)
                context.window.cursor_modal_set('CROSSHAIR')
            if moving:
                region = context.region
                inside = 0 <= mx < region.width and 0 <= my < region.height
                _hit["obj"] = None
                _tray.drop = drop_point(context, mx, my) if inside and _over(context, event) is None else None
                _tray.target = drag_target(context, _hit["obj"], S.settings_of(context).pose, mx, my) \
                    if _tray.drop is not None else None
                _tray.mouse = (mx, my)
                redraw()
            return {'RUNNING_MODAL'}
        if released:
            if not moving:
                if _over(context, event) == ('TILE', race_id):
                    what, objs = click_figure(context, race_id, add=getattr(self, "shift", False))
                    self.report({'INFO'}, f"Swapped {len(objs)} Sous Chef{'s' if len(objs) != 1 else ''}"
                                if what == 'SWAP' else f"Added {objs[0].name}")
                return self._end(context)
            region = context.region
            inside = region is not None and 0 <= mx < region.width and 0 <= my < region.height
            if inside and _over(context, event) is None:
                _hit["obj"] = None
                loc, yaw = drop_point(context, mx, my)
                target = drag_target(context, _hit["obj"], S.settings_of(context).pose, mx, my)
                if target is not None and target[0] == 'SEAT':
                    try:
                        fig = S.seat_pilot(context, race_id)
                    except ValueError as exc:
                        self.report({'WARNING'}, str(exc))
                        return self._end(context, cancelled=True)
                    forget_first()
                    self.report({'INFO'}, f"{fig.name} seated in {target[1].name}")
                    return self._end(context)
                if target is not None:
                    first = target[2].name if target[2] is not None else "none"
                    self.report({'WARNING'}, f"Only the first cockpit gets a pilot ({first})")
                    return self._end(context, cancelled=True)
                obj = drop_figure(context, race_id, loc, yaw)
                self.report({'INFO'}, f"Placed {obj.name}")
                return self._end(context)
            return self._end(context, cancelled=True)       # let go over the tray: nothing
        return {'RUNNING_MODAL'}

    def _end(self, context, cancelled=False):
        _tray.drag = None
        _tray.drop = None
        _tray.target = _tray.mouse = _tray.drag_first = _tray.facing = None
        try:
            context.window.cursor_modal_restore()
        except (AttributeError, RuntimeError):
            pass
        redraw()
        return {'CANCELLED'} if cancelled else {'FINISHED'}

    def cancel(self, context):
        _tray.drag = None
        _tray.drop = None
        _tray.target = _tray.mouse = _tray.drag_first = _tray.facing = None


# ---------------------------------------------------------------------------
# Pilot card (user, 2026-12-01: mockup B) and seating by drag (mockup D)
# ---------------------------------------------------------------------------
# While the Sous Chefs panel is open (the tray's own handlers and key map, nothing more), a small card
# beside the FIRST cockpit when the active selected object is that cockpit, its Pilot Rig or its pilot:
# seven race chips (click = seat / swap), the eye (hide / show the pilot), Remove; "Move Pilot" when the
# first cockpit changed. The footer says what a click will do while the mouse is on a button.
# Per redraw: an O(1) check of the active object; only when it qualifies, the cached first cockpit, rig and
# pilot (found again, one scene walk, only when the active object changes or a pilot is seated / swapped /
# removed) and 8 projected box corners. (scene.objects.get and len() walk the list in C: 0.1 ms each at
# 3000 parts, so not per redraw.) An order edit or a new cockpit shows when the selection changes.

CHIP_W, CHIP_GAP, CHIP_X0 = 50.0, 4.0, 8.0      # head chips (user, 2026-12-01: heads only; 25% bigger again, 0.12.13)
CW = CHIP_X0 * 2 + 7 * CHIP_W + 6 * CHIP_GAP      # 390
CBAR = 23.0
CCHIPS = 62.5
CFOOT = 28.0
CH = CBAR + CCHIPS + CFOOT
HEADS_FILE = "sous_chefs_heads.npz"            # made by zk_tools/sous_chef_figures/build_head_pictures.py
COL_RED = (0.48, 0.20, 0.20, 1.0)
COL_RED_HI = (0.62, 0.26, 0.26, 1.0)
COL_AMBER = (0.54, 0.41, 0.14, 1.0)
COL_AMBER_HI = (0.66, 0.51, 0.18, 1.0)
WARN = (0.94, 0.78, 0.45, 1.0)
SEAT_HI = (0.35, 0.63, 0.90)


_heads = {"data": None}


def heads():
    """{race: uint8 RGBA (rows bottom first)} from sous_chefs_heads.npz, or {} without it."""
    if _heads["data"] is None:
        data = {}
        try:
            import numpy as np
            with np.load(os.path.join(os.path.dirname(__file__), HEADS_FILE)) as z:
                data = {k: z[k] for k in z.files if k != "source"}
        except (OSError, ValueError, KeyError):
            data = {}
        _heads["data"] = data
    return _heads["data"]


def draw_head(race_id, x0, y0, x1, y1, sc, alpha=1.0):
    """The race's head picture filling the square inside (x0, y0, x1, y1); a race-colored disc without it."""
    key = "HEAD_" + race_id
    tex = _textures.get(key)
    if tex is None and key not in _textures:
        arr = heads().get(race_id)
        if arr is not None:
            try:
                import gpu
                h, w = arr.shape[:2]
                buf = gpu.types.Buffer('FLOAT', w * h * 4, (arr.reshape(-1) / 255.0).tolist())
                tex = gpu.types.GPUTexture((w, h), format='RGBA16F', data=buf)
            except Exception as e:      # noqa: BLE001
                print("Ziggy's Kitchen: Sous Chefs head picture", race_id, e)
                tex = None
        _textures[key] = tex
    side = min(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if tex is not None:
        _image(tex, cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2, alpha)
    else:
        dpad._fill(dpad._circle(cx, cy, side * 0.38, 20), (*S.RACE_BY_ID[race_id][2], alpha))


def chip_x(i):
    return CHIP_X0 + i * (CHIP_W + CHIP_GAP)


class Card:
    def __init__(self):
        self.last = None             # (x, y, sc) of the last draw
        self.region = 0
        self.info = None             # the state drawn last (card_info)
        self.hover = None
        self.first = {"key": None, "obj": None}

    def buttons(self, info):
        """[(key, x0, x1, label)] in the footer, right to left."""
        out, x1 = [], CW - 6
        if info["state"] in ('SEATED', 'STALE'):
            out.append((('CARD', 'REMOVE'), x1 - 22, x1, ""))
            x1 -= 26
            out.append((('CARD', 'EYE'), x1 - 24, x1, ""))
            x1 -= 28
        if info["state"] == 'STALE':
            out.append((('CARD', 'MOVE'), x1 - 86, x1, "Move Pilot"))
        return out

    def hit(self, mx, my):
        if self.last is None or self.info is None:
            return None
        x, y, sc = self.last
        u, v = (mx - x) / sc, (my - y) / sc
        if not (0 <= u <= CW and 0 <= v <= CH):
            return None
        if CFOOT <= v <= CFOOT + CCHIPS and self.info["state"] != 'BADSCALE':
            for i, race in enumerate(S.RACES):
                if chip_x(i) <= u <= chip_x(i) + CHIP_W:
                    return ('CARD', 'CHIP', race[0])
        if v < CFOOT:
            for key, p0, p1, _label in self.buttons(self.info):
                if p0 <= u <= p1 and 3 <= v <= CFOOT - 3:
                    return key
        return ('CARD', 'BODY')


_card = Card()


def _alive(obj):
    try:
        if obj is not None:
            obj.name
        return obj
    except ReferenceError:
        return False


def card_refs(scene, active):
    """(first cockpit, rig, pilot figure), found again only when the active object changes or a pilot was
    seated / swapped / removed (sous_chefs.pilot_rev)."""
    key = (scene.as_pointer(), active.as_pointer() if active is not None else 0, S.pilot_rev[0])
    if _card.first["key"] != key:
        rig = S.rig_quick(scene)
        _card.first.update(key=key, obj=(S.first_cockpit(scene), rig, S.pilot_figure(scene, rig)))
    refs = _card.first["obj"]
    out = tuple(_alive(o) for o in refs)
    if False in out:                  # something was deleted: look again
        _card.first.update(key=None, obj=None)
        return card_refs(scene, active)
    return out


def first_cockpit_cached(scene, active):
    return card_refs(scene, active)[0]


def forget_first():
    _card.first.update(key=None, obj=None)


def card_info(context):
    """What the card shows, or None (no card): {state, cockpit, rig, fig, race}.
    state: EMPTY (no pilot in the first cockpit), SEATED, STALE (the pilot is in a cockpit that is no
    longer first), BADSCALE (the first cockpit's scale isn't positive and uniform)."""
    obj = context.active_object
    if obj is None or not obj.select_get():
        return None
    is_pilot = S.PILOT_TAG in obj
    is_rig = S.RIG_TAG in obj
    if not (is_pilot or is_rig or ("ObjectID" in obj and S.is_cockpit(obj))):
        return None
    scene = context.scene
    first, rig, fig = card_refs(scene, obj)
    if first is None:
        return None
    held = rig.get(S.RIG_COCKPIT) if rig is not None else None
    ours = is_pilot or is_rig or (held is not None and obj == held)
    if not (obj == first or ours):
        return None                   # another cockpit: no card (only the first gets a pilot)
    race = None
    if fig is not None:
        race = fig.get(S.TAG, "").partition("_")[0] or None
    if rig is not None and held is not None and held != first:
        state = 'STALE'
    elif rig is not None and fig is not None:
        state = 'SEATED'
    elif not S.scale_ok(first):
        state = 'BADSCALE'
    else:
        state = 'EMPTY'
    return {"state": state, "cockpit": held if state == 'STALE' else first, "first": first,
            "rig": rig, "fig": fig, "race": race}


def card_text(info, hover):
    """(footer text, color): what a click on the hovered button does, else the pilot's state."""
    first = info["first"].name
    if hover is not None and hover[0] == 'CARD':
        what = hover[1]
        if what == 'CHIP':
            label = S.RACE_BY_ID[hover[2]][1]
            if info["state"] == 'SEATED':
                return (f"Click: swap the pilot to {label}", TEXT)
            return (f"Click: seat {label} in {first}", TEXT)
        if what == 'EYE':
            hidden = info["fig"] is not None and info["fig"].hide_get()
            return ("Show the pilot" if hidden else "Hide the pilot", TEXT)
        if what == 'REMOVE':
            return ("Remove the pilot and its empty", TEXT)
        if what == 'MOVE':
            return (f"Move the pilot to {first}", TEXT)
    if info["state"] == 'SEATED':
        label = S.RACE_BY_ID[info["race"]][1] if info["race"] in S.RACE_BY_ID else "Pilot"
        return (f"{label} in {info['cockpit'].name} · first cockpit", TEXT)
    if info["state"] == 'STALE':
        return (f"In {info['cockpit'].name}; first is now {first}", WARN)
    if info["state"] == 'BADSCALE':
        return (f"{first} needs a uniform scale", DIM)
    return (f"Click a race to seat it in {first}", DIM)


def _seg(x0, y0, x1, y1, w):
    """A line from (x0, y0) to (x1, y1), w px wide, as triangles."""
    dx, dy = x1 - x0, y1 - y0
    n = math.hypot(dx, dy) or 1.0
    ox, oy = -dy / n * w / 2, dx / n * w / 2
    a, b, c, d = (x0 + ox, y0 + oy), (x1 + ox, y1 + oy), (x1 - ox, y1 - oy), (x0 - ox, y0 - oy)
    return [a, b, c, a, c, d]


def cockpit_screen_box(context, cockpit):
    """(xmin, ymin, xmax, ymax, ax, ay) of the cockpit's box on screen (ax, ay = its origin), or None."""
    from bpy_extras import view3d_utils
    region, rv3d = context.region, context.region_data
    if rv3d is None:
        return None
    mw = cockpit.matrix_world
    pts = [view3d_utils.location_3d_to_region_2d(region, rv3d, mw @ Vector(c)) for c in cockpit.bound_box]
    origin = view3d_utils.location_3d_to_region_2d(region, rv3d, mw.translation)
    pts = [p for p in pts if p is not None]
    if not pts or origin is None:
        return None
    return (min(p.x for p in pts), min(p.y for p in pts), max(p.x for p in pts), max(p.y for p in pts),
            origin.x, origin.y)


def card_anchor(context, cockpit):
    """The card hangs off the SEAT (user, 2026-12-01: B_COK_E's card sat far from the seat): (sx, sy, sx, sy, sx, sy)
    with the seat point's region pixels, or None when the seat is behind the view."""
    p = seat_screen(context, cockpit)
    if p is None:
        return None
    return (p.x, p.y, p.x, p.y, p.x, p.y)


GIZMO_KEEP = 20        # px (x UI scale) the card keeps clear of The Cleaver's handle arrows (user, 2026-12-02)
GIZMO_HEAD = 10        # half the arrow's head box, so the 20 px is measured from its edge


def _cleaver_segments(context):
    """Screen segments (x0, y0, x1, y1, pad) of The Cleaver's six handle arrows, [] when no cut is on.
    A gizmo press / hover is taken before any key map, so the card must not sit over one (it activated while the
    mouse was on the card's first chip). The arrow runs from its face point outward, about
    gizmo size x 1.2 x 0.75 pixels long."""
    from bpy_extras import view3d_utils
    try:
        if not cleaver.cut_active(context.scene):
            return []
        region, rv3d = context.region, context.region_data
        if region is None or rv3d is None:
            return []
        s = cleaver.settings_of(context)
        lo, hi = cleaver.visible_box(s)
        centre = [(a + b) / 2 for a, b in zip(lo, hi)]
        ui = max(context.preferences.system.ui_scale, 0.5)
        ext = context.preferences.view.gizmo_size * 1.2 * 0.75 * ui
    except Exception:       # noqa: BLE001
        return []
    out = []
    for axis in range(3):
        elo, ehi = cleaver.effective(s, axis)
        for side in (0, 1):
            m = cleaver._arrow_matrix(axis, side, centre)
            d = m.to_3x3() @ Vector((0.0, 0.0, 1.0))
            P = m.translation + d * (ehi if side == 1 else -elo)
            p0 = view3d_utils.location_3d_to_region_2d(region, rv3d, P)
            if p0 is None:
                continue
            p1 = view3d_utils.location_3d_to_region_2d(region, rv3d, P + d * 0.01)
            v = (p1 - p0) if p1 is not None else None
            if v is not None and v.length > 1e-9:
                v = v.normalized() * ext
                out.append((p0.x, p0.y, p0.x + v.x, p0.y + v.y, 0.0))
            else:
                out.append((p0.x, p0.y, p0.x, p0.y, ext))       # pointing at the viewer: a disc
    return out


def _transform_disc(context):
    """The Move / Rotate / Scale gizmo around the active selected object as a disc (x, y, x, y, pad), or None.
    Its trackball ring hovers anywhere inside its circle (about gizmo size x 1.2 pixels), and a gizmo takes the
    hover before any key map, so it lit up while the mouse was still on the card (user, 2026-12-02)."""
    from bpy_extras import view3d_utils
    try:
        sd, region, rv3d = context.space_data, context.region, context.region_data
        ob = context.active_object
        if sd is None or region is None or rv3d is None or ob is None or not sd.show_gizmo or not ob.select_get():
            return None
        shown = (sd.show_gizmo_object_translate or sd.show_gizmo_object_rotate or sd.show_gizmo_object_scale)
        if not shown and sd.show_gizmo_tool:
            tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
            shown = tool is not None and tool.idname in ("builtin.move", "builtin.rotate", "builtin.scale",
                                                         "builtin.transform")
        if not shown:
            return None
        where = (context.scene.cursor.location if context.scene.tool_settings.transform_pivot_point == 'CURSOR'
                 else ob.matrix_world.translation)
        p = view3d_utils.location_3d_to_region_2d(region, rv3d, where)
        if p is None:
            return None
        ui = max(context.preferences.system.ui_scale, 0.5)
        r = context.preferences.view.gizmo_size * 1.2 * ui
    except Exception:       # noqa: BLE001
        return None
    return (p.x, p.y, p.x, p.y, max(r - GIZMO_HEAD * ui, 0.0))


def gizmo_segments(context):
    """Everything the card must keep GIZMO_KEEP px off: The Cleaver's arrows and the transform gizmo."""
    out = _cleaver_segments(context)
    d = _transform_disc(context)
    if d is not None:
        out.append(d)
    return out


def _seg_rect_gap(sg, r):
    """Distance from the segment (x0, y0, x1, y1) to the rectangle (xmin, ymin, xmax, ymax); 0 when they touch."""
    x0, y0, x1, y1 = sg[:4]
    rx0, ry0, rx1, ry1 = r

    def pt(px, py):
        dx = max(rx0 - px, 0.0, px - rx1)
        dy = max(ry0 - py, 0.0, py - ry1)
        return math.hypot(dx, dy)

    def corner(cx, cy):
        vx, vy = x1 - x0, y1 - y0
        L = vx * vx + vy * vy
        t = 0.0 if L == 0 else min(max(((cx - x0) * vx + (cy - y0) * vy) / L, 0.0), 1.0)
        return math.hypot(cx - (x0 + t * vx), cy - (y0 + t * vy))

    # a segment crossing the rectangle (and not just near a corner) is 0
    for (ax, ay), (bx, by) in (((rx0, ry0), (rx1, ry0)), ((rx1, ry0), (rx1, ry1)),
                               ((rx1, ry1), (rx0, ry1)), ((rx0, ry1), (rx0, ry0))):
        d1 = (bx - ax) * (y0 - ay) - (by - ay) * (x0 - ax)
        d2 = (bx - ax) * (y1 - ay) - (by - ay) * (x1 - ax)
        d3 = (x1 - x0) * (ay - y0) - (y1 - y0) * (ax - x0)
        d4 = (x1 - x0) * (by - y0) - (y1 - y0) * (bx - x0)
        if d1 * d2 < 0 and d3 * d4 < 0:
            return 0.0
    return min(pt(x0, y0), pt(x1, y1), corner(rx0, ry0), corner(rx1, ry0), corner(rx1, ry1), corner(rx0, ry1))


def clear_of_gizmos(x, y, w, h, gizmos, sc):
    """True when the card rect (x, y, w, h) is at least GIZMO_KEEP px (x sc) from every handle arrow."""
    r = (x, y, x + w, y + h)
    need = (GIZMO_KEEP + GIZMO_HEAD) * sc
    return all(_seg_rect_gap(g, r) - g[4] >= need for g in gizmos)


def card_origin(box, bounds, sc, avoid=(), gizmos=()):
    """Beside the anchor box (right, else left), centered on it vertically, inside bounds, off `avoid`, and
    (0.12.16) at least 20 px from The Cleaver's handle arrows (`gizmos`: gizmo_segments)."""
    x0, y0, x1, y1 = bounds
    w, h = CW * sc, CH * sc
    gap = 60 * sc          # 0.12.14: another 30 px clear of the seat
    bx0, by0, bx1, by1 = box[:4]
    x = bx1 + gap if bx1 + gap + w <= x1 else bx0 - gap - w
    y = (by0 + by1) / 2 - h / 2
    x = min(max(x, x0 + 4), max(x1 - w - 4, x0))
    y = min(max(y, y0 + 4), max(y1 - h - 4, y0))
    for r in avoid:
        if x < r[2] + 8 * sc and r[0] - 8 * sc < x + w and y < r[3] + 8 * sc and r[1] - 8 * sc < y + h:
            y = min(r[3] + 8 * sc, max(y1 - h - 4, y0))
    if gizmos and not clear_of_gizmos(x, y, w, h, gizmos, sc):
        x, y = _nudge_off_gizmos(x, y, w, h, bounds, sc, avoid, gizmos)
    return x, y


def _nudge_off_gizmos(x, y, w, h, bounds, sc, avoid, gizmos):
    """The nearest spot (search rings of 12 px around the wanted one) that is inside bounds, off `avoid` and clear of
    the arrows; the wanted spot when there is none."""
    x0, y0, x1, y1 = bounds
    xmax, ymax = max(x1 - w - 4, x0), max(y1 - h - 4, y0)
    step = 12 * sc

    def ok(cx, cy):
        if not (x0 + 4 <= cx <= xmax and y0 + 4 <= cy <= ymax):
            return False
        for r in avoid:
            if cx < r[2] + 8 * sc and r[0] - 8 * sc < cx + w and cy < r[3] + 8 * sc and r[1] - 8 * sc < cy + h:
                return False
        return clear_of_gizmos(cx, cy, w, h, gizmos, sc)

    for k in range(1, 80):
        for i in range(-k, k + 1):
            for cx, cy in ((x + i * step, y - k * step), (x + i * step, y + k * step),
                           (x - k * step, y + i * step), (x + k * step, y + i * step)):
                if ok(cx, cy):
                    return cx, cy
    return x, y


def draw_card(context, info, bounds, sc, avoid=()):
    """The pilot card. Returns its rect (for tests)."""
    box = card_anchor(context, info["first"])
    if box is None:
        _card.last = None
        return None
    x, y = card_origin(box, bounds, sc, avoid, gizmo_segments(context))
    _card.last = (x, y, sc)
    _card.info = info
    X = lambda u: x + u * sc      # noqa: E731
    Y = lambda v: y + v * sc      # noqa: E731
    R, F, T = dpad._rrect, dpad._fill, dpad._text
    # leader from the seat to the card's nearest side
    ax, ay = box[4], box[5]
    ex = x if ax < x else x + CW * sc
    ey = min(max(ay, y), y + CH * sc)
    F(_seg(ax, ay, ex, ey, 1.5 * sc), (*SEAT_HI, 0.8))
    F(dpad._circle(ax, ay, 3 * sc, 12), (*SEAT_HI, 1.0))
    F(R(x - 2, y - 2, X(CW) + 2, Y(CH) + 2, 11 * sc), dpad.COL_EDGE)
    F(R(x, y, X(CW), Y(CH), 9 * sc), COL_PLATE)
    F(R(x, Y(CH - CBAR), X(CW), Y(CH), 7 * sc), COL_BAR)
    T(X(10), Y(CH - CBAR + 7), "PILOT", TEXT, int(14 * sc))
    T(X(CW - 8) - cleaver.text_width("first cockpit", int(12 * sc)), Y(CH - CBAR + 7), "first cockpit",
      DIM, int(12 * sc))
    state = info["state"]
    for i, race in enumerate(S.RACES):
        rid = race[0]
        c0, c1 = X(chip_x(i)), X(chip_x(i) + CHIP_W)
        key = ('CARD', 'CHIP', rid)
        F(R(c0, Y(CFOOT + 3), c1, Y(CFOOT + CCHIPS - 3), 5 * sc), COL_TILE_HI if _card.hover == key else COL_TILE)
        if rid == info["race"] and state != 'STALE':
            F(cleaver._frame(c0, Y(CFOOT + 3), c1, Y(CFOOT + CCHIPS - 3), 1.5 * sc), COL_LIT)
        draw_head(rid, c0 + 2 * sc, Y(CFOOT + 5), c1 - 2 * sc, Y(CFOOT + CCHIPS - 5), sc,
                  0.35 if state == 'BADSCALE' else 1.0)
    F(dpad._rect(x + 6 * sc, Y(CFOOT) - 0.5 * sc, X(CW) - 6 * sc, Y(CFOOT) + 0.5 * sc), (1, 1, 1, 0.08))
    buttons = _card.buttons(info)
    msg, col = card_text(info, _card.hover)
    room = (min(b[1] for b in buttons) if buttons else CW - 6) - 10
    size = int(13 * sc)         # card text 30% bigger, 0.12.14
    while msg and cleaver.text_width(msg, size) > room * sc and len(msg) > 4:
        msg = msg[:-2].rstrip() + "…" if not msg.endswith("…") else msg[:-2] + "…"
    T(X(8), Y(9), msg, col, size)
    for key, p0, p1, label in buttons:
        hov = _card.hover == key
        r = (X(p0), Y(3), X(p1), Y(CFOOT - 3))
        what = key[1]
        if what == 'REMOVE':
            colr = COL_RED_HI if hov else COL_RED
        elif what == 'MOVE':
            colr = COL_AMBER_HI if hov else COL_AMBER
        elif what == 'EYE' and info["fig"] is not None and info["fig"].hide_get():
            colr = COL_LIT
        else:
            colr = COL_BTN_HI if hov else COL_BTN
        F(R(*r, 7 * sc), colr)
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        if what == 'EYE':
            cleaver.draw_icon('EYE', cx, cy, 0.8 * sc, colr)
        elif what == 'REMOVE':
            F(_seg(cx - 4 * sc, cy - 4 * sc, cx + 4 * sc, cy + 4 * sc, 1.6 * sc), TEXT)
            F(_seg(cx - 4 * sc, cy + 4 * sc, cx + 4 * sc, cy - 4 * sc, 1.6 * sc), TEXT)
        else:
            T(cx, cy, label, TEXT, int(12 * sc), centre=True)
    return (x, y, X(CW), Y(CH))


def card_action(context, key):
    """A released click on the card. Returns a report text, or None."""
    scene = context.scene
    what = key[1]
    try:
        if what == 'CHIP':
            fig = S.seat_pilot(context, key[2])
            msg = f"{fig.name} seated"
        elif what == 'MOVE':
            info = _card.info or {}
            fig = S.seat_pilot(context, info.get("race") or S.settings_of(context).race)
            msg = f"{fig.name} moved to the first cockpit"
        elif what == 'EYE':
            hidden = S.toggle_pilot_hidden(scene)
            msg = None if hidden is None else ("Pilot hidden" if hidden else "Pilot shown")
            rig = S.rig_quick(scene)
            if hidden and rig is not None:          # keep the card up: select the cockpit instead
                cockpit = rig.get(S.RIG_COCKPIT)
                if cockpit is not None:
                    _select_only(context, cockpit)
        elif what == 'REMOVE':
            rig = S.rig_quick(scene)
            cockpit = rig.get(S.RIG_COCKPIT) if rig is not None else None
            msg = "Pilot removed" if S.remove_pilot(scene) else None
            if cockpit is not None:
                _select_only(context, cockpit)     # the card stays, ready to seat another
        else:
            return None
    except ValueError as exc:
        msg = str(exc)
    forget_first()
    return msg


def _select_only(context, obj):
    for o in context.selected_objects:
        o.select_set(False)
    try:
        obj.select_set(True)
    except RuntimeError:
        pass
    context.view_layer.objects.active = obj


def draw_drag_tip(sc, bounds):
    """While a figure is dragged over a cockpit: what letting go will do, next to the mouse."""
    t = _tray.target
    if t is None or _tray.mouse is None:
        return
    if t[0] == 'SEAT':
        msg, col = f"Seat {S.RACE_BY_ID[_tray.drag[1]][1]} in {t[1].name} (first cockpit) · release", TEXT
    else:
        msg, col = f"Only the first cockpit gets a pilot ({t[2].name if t[2] else 'none'})", WARN
    size = int(10.5 * sc)
    w = cleaver.text_width(msg, size) + 14 * sc
    h = 20 * sc
    mx, my = _tray.mouse
    bx = min(max(mx + 16 * sc, bounds[0] + 4), max(bounds[2] - w - 4, bounds[0]))
    by = min(max(my + 16 * sc, bounds[1] + 4), max(bounds[3] - h - 4, bounds[1]))
    dpad._fill(dpad._rrect(bx - 1, by - 1, bx + w + 1, by + h + 1, 6 * sc), dpad.COL_EDGE)
    dpad._fill(dpad._rrect(bx, by, bx + w, by + h, 5 * sc), COL_PLATE)
    dpad._text(bx + 7 * sc, by + 6 * sc, msg, col, size)


SNAP_PX = 60.0                       # a figure dragged this close (screen px at UI scale 1) to the seat snaps to it


def cockpit_of(obj, depth=4):
    """The cockpit part this object is, or belongs to (a Base Builder Extended HD model or other child mesh
    under the part), or None."""
    while obj is not None and depth >= 0:
        if "ObjectID" in obj:
            return obj if S.is_cockpit(obj) else None
        obj, depth = obj.parent, depth - 1
    return None


def seat_screen(context, cockpit):
    """The first cockpit's seat point in region pixels, or None (behind the view, no view)."""
    from bpy_extras import view3d_utils
    region, rv3d = context.region, getattr(context, "region_data", None)
    if region is None or rv3d is None:
        return None
    try:
        return view3d_utils.location_3d_to_region_2d(region, rv3d, S.seat_point(cockpit))
    except (ReferenceError, KeyError):
        return None


def drag_target(context, obj, pose, mx=None, my=None):
    """('SEAT', first) when the dragged figure is near the first cockpit's seat on screen (any pose) or a seated
    figure is over the first cockpit; ('NOTFIRST', cockpit, first) when a seated figure is over another cockpit;
    else None. The first cockpit was found once when the drag started."""
    first = _tray.drag_first
    try:
        ok = first is not None and S.scale_ok(first)
    except ReferenceError:
        first, ok = None, False
    if ok and mx is not None:
        p = seat_screen(context, first)
        sc = _tray.last[2] if _tray.last else 1.0
        if p is not None and math.hypot(mx - p.x, my - p.y) <= SNAP_PX * sc:
            return ('SEAT', first)
    cockpit = cockpit_of(obj)
    if cockpit is None or pose != S.SEATED:
        return None
    if cockpit == first:
        return ('SEAT', first) if ok else None
    return ('NOTFIRST', cockpit, first)


def _box_lines(obj):
    mw = obj.matrix_world
    c = [mw @ Vector(p) for p in obj.bound_box]
    edges = ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7))
    return [tuple(c[i]) for e in edges for i in e]


# ---------------------------------------------------------------------------
# Installing / removing (only while the panel is open)
# ---------------------------------------------------------------------------

_handles = []
_keys = []
_want = {"on": False}


def installed():
    return bool(_handles)


def set_installed(on):
    """Add (on) or remove the draw handlers and key-map items. Idempotent."""
    if _keys:
        try:
            for _km, item in _keys:
                item.idname
        except ReferenceError:
            _keys.clear()
    if not on:
        for km, item in _keys:
            try:
                km.keymap_items.remove(item)
            except (ReferenceError, RuntimeError):
                pass
        _keys.clear()
        for h, kind in _handles:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
            except (ValueError, RuntimeError):
                pass
        _handles.clear()
        _tray.drag = _tray.drop = _tray.hover = None
        _card.__init__()
        return
    if not _handles:
        _handles.append((bpy.types.SpaceView3D.draw_handler_add(draw_hud, (), 'WINDOW', 'POST_PIXEL'), 'PIXEL'))
        _handles.append((bpy.types.SpaceView3D.draw_handler_add(draw_ghost, (), 'WINDOW', 'POST_VIEW'), 'VIEW'))
    if _keys:
        return
    wm = getattr(bpy.context, "window_manager", None)
    kc = wm.keyconfigs.addon if wm is not None else None
    if kc is None:
        return
    km = kc.keymaps.new(name="3D View", space_type='VIEW_3D', region_type='WINDOW')
    for event, value in (('MOUSEMOVE', 'ANY'), ('LEFTMOUSE', 'PRESS')):
        _keys.append((km, km.keymap_items.new(ZK_OT_chefs_tray.bl_idname, event, value, any=True, head=True)))


def _install_tick():
    try:
        set_installed(_want["on"])
    except Exception as e:      # noqa: BLE001
        print("Ziggy's Kitchen: Sous Chefs could not set up its tray:", e)
    if _want["on"]:
        redraw()
    return None


def queue_install(on):
    """Ask for the tray on / off; done from a one-shot timer, never inside a draw or an event."""
    if on == installed() and _want["on"] == on:
        return
    _want["on"] = on
    if bpy.app.background:
        _install_tick()
    elif not bpy.app.timers.is_registered(_install_tick):
        bpy.app.timers.register(_install_tick, first_interval=0.0)


def panel_drawn(context):
    """Called from the panel's draw: the panel is open, so the tray should be up."""
    if not installed() or not _want["on"]:
        queue_install(True)


classes = (ZK_OT_chefs_tray,)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    _want["on"] = False
    set_installed(False)
    for t in (_install_tick, _fold_now):
        if bpy.app.timers.is_registered(t):
            bpy.app.timers.unregister(t)
    _textures.clear()
    _pictures.update(data=None, loaded=False)
    _heads["data"] = None
    _ghost.update(key=None, co=None, tris=None, bright=None)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
