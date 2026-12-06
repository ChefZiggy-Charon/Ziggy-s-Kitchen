"""The Cleaver (Ziggy's Kitchen tool): a three-axis cutaway of the viewport.

Each axis keeps a slab between two values (From / To), so a single deck, one
side of the ship or a box round a few parts can be looked at on its own.
Nothing is hidden: every part stays in the scene and is still pushed by The
Pass and exported as usual.

Heads-up first (user rule 2026-11-24):
- A slider plate (bottom center, drag it by its top bar; it steps aside for
  Order Up!, Sweep and the D-pad): a two-handle slider per axis (drag a
  handle, drag the band to move the slab, click the axis letter to turn the
  axis off), story steps on the Z row (also the mouse wheel over it), SNAP /
  RESET / Eye in the top bar, Eye + Stop on the X row, Save + Load on the Y
  row (0.11.25), and a readout above it. The Eye folds the tray down to its
  top bar while the mouse is away from it (Fold Tray Away).
- Arrow handles on the cut planes in the viewport (gizmos) and outlined
  planes, in the theme's axis colors.
The sidebar panel holds exact values, Cut to Selection and the options.

How the cut is made (Blender source checked 2026-11-24; the approach follows
Base Builder Extended's viewport cutaway, written separately):
- Solid / Wireframe: the view's clipping region. RegionView3D.clip_planes is
  writable; Blender also wants its own clip box (rv3d->clipbb), which only
  view3d.clip_border can make: run once with a zero-size rectangle (draws
  nothing). The view's own clipping is put back when the cut ends.
- Material Preview / Rendered ignore view clipping (RV3D_CLIPPING_ENABLED is
  Solid / Wireframe only; EEVEE and Cycles never read rv3d->clip). There a
  shared mask node sits in front of each Material Output, reading the slab
  from two scene properties (View Layer attributes), so moving a handle
  never edits a node tree. Only while such a view is open; parts without a
  material get a temporary plain one, linked materials a temporary copy.
- Everything is taken out for saves, F12 renders (unless Cut Final Renders),
  undo / redo and file loads, and put back afterwards; recover() also clears
  leftovers that undo or an autosave bring back.
- Input: key-map entries (mouse move / click / wheel, first in line) that let
  every event through unless it is over the plate, plus click-select through
  the see-through cut in Material Preview. Nothing runs between events, so
  nothing can get stuck across file loads. The entries are only there while a
  cut is on (2026-11-29).
- Overhead (2026-11-29): depsgraph updates only look at parts whose material
  slots may have changed (prepare() is incremental), the readout's counts are
  numpy and throttled, clicks start their ray at the cut, box-select
  corrections run in short slices. _stats counts the work.
- When Base Builder Extended's own slicer is cutting the same scene, The
  Cleaver stands back (both use the same clip planes and materials).
"""

import math
import time

import bpy
from bpy.props import (BoolProperty, BoolVectorProperty, CollectionProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, StringProperty)
from mathutils import Matrix, Vector

from . import core, dpad

KEY = "cleaver"
TITLE = "The Cleaver"
ICON = 'MOD_BOOLEAN'
HEADER_INFO = "object.zk_cleaver_info"   # "i" right after the title, like the Sieve's (user, 2026-11-30)
LOAD_INFO = "Adds to system load. May cause lag with Material Preview on."

AXES = "XYZ"
AXIS_COLOURS = ((0.93, 0.30, 0.32), (0.45, 0.78, 0.30), (0.27, 0.56, 1.0))   # fallback X / Y / Z
THEME_AXES = ("axis_x", "axis_y", "axis_z")


def axis_colour(i):
    """Axis i's color from the user's theme (Preferences > Themes > User
    Interface > Axis X/Y/Z, as Blender's own gizmos use), else the fallback."""
    try:
        c = getattr(bpy.context.preferences.themes[0].user_interface, THEME_AXES[i])
        return (c[0], c[1], c[2])
    except (AttributeError, IndexError, TypeError):
        return AXIS_COLOURS[i]
FAR = 1.0e5             # an axis that is off is cut this far out
STOREY_DROP = 0.2       # story slabs start this far below the story's floor (keeps the floor tiles)
RANGE_PAD = 0.05        # slider range = parts' bounds plus this
CUT_PAD = 3.0           # Cut to Selection keeps this much round the selected parts on every side (user, 2026-11-24)
GROW_STEP = 1.0         # + / - on the plate: every side of the cut out / in by this much
MIN_SLAB = 0.2          # - never closes an axis to less than this
TICK = 0.5              # seconds between view / shading checks while the cut is on
WARN = (1.0, 0.72, 0.25, 1.0)
TEXT = (0.92, 0.92, 0.94, 1.0)


# ---------------------------------------------------------------------------
# Geometry (no UI)
# ---------------------------------------------------------------------------

def slab_box(lo, hi, axes):
    """(lo, hi) of the kept box; an axis that is off reaches FAR both ways."""
    blo = tuple(min(lo[i], hi[i]) if axes[i] else -FAR for i in range(3))
    bhi = tuple(max(lo[i], hi[i]) if axes[i] else FAR for i in range(3))
    return blo, bhi


def clip_planes(lo, hi, axes):
    """The six view clip planes (n.p + d >= 0 is kept): From and To per axis;
    an axis that is off gets (0, 0, 0, 1), which keeps everything."""
    out = []
    for i in range(3):
        for side in (0, 1):
            p = [0.0, 0.0, 0.0, 1.0]
            if axes[i]:
                v = min(lo[i], hi[i]) if side == 0 else max(lo[i], hi[i])
                sign = 1.0 if side == 0 else -1.0
                p[i] = sign
                p[3] = -v * sign
            out.append(tuple(p))
    return out


def kept(planes, p):
    return all(a * p[0] + b * p[1] + c * p[2] + d >= -1e-6 for a, b, c, d in planes)


def world_aabb(obj):
    m = obj.matrix_world
    pts = [m @ Vector(c) for c in obj.bound_box]
    return (tuple(min(p[i] for p in pts) for i in range(3)), tuple(max(p[i] for p in pts) for i in range(3)))


def cuttable(obj):
    return obj is not None and obj.type == 'MESH' and obj.visible_get()


def bounds_of(objects):
    """(lo, hi) round the visible meshes among objects, or None."""
    boxes = [world_aabb(o) for o in objects if cuttable(o)]
    if not boxes:
        return None
    return (tuple(min(b[0][i] for b in boxes) for i in range(3)),
            tuple(max(b[1][i] for b in boxes) for i in range(3)))


def cut_counts(objects, blo, bhi):
    """(parts wholly outside the kept box, parts the cut slices through)."""
    away = sliced = 0
    for o in objects:
        if not cuttable(o):
            continue
        lo, hi = world_aabb(o)
        if any(hi[i] < blo[i] or lo[i] > bhi[i] for i in range(3)):
            away += 1
        elif any(lo[i] < blo[i] - 1e-4 or hi[i] > bhi[i] + 1e-4 for i in range(3)):
            sliced += 1
    return away, sliced


def snap_storey(v, h):
    """Nearest story line: story n runs from n*h - STOREY_DROP."""
    return round((v + STOREY_DROP) / h) * h - STOREY_DROP


def storey_of(lo, hi, h):
    """Story index n when [lo, hi] is exactly one story slab, else None."""
    n = round((lo + STOREY_DROP) / h)
    if abs(lo - (n * h - STOREY_DROP)) < 1e-3 and abs(hi - lo - h) < 1e-3:
        return n
    return None


def storey_step(lo, hi, rlo, rhi, h, direction):
    """(lo, hi) one story up (+1) or down (-1); from an uncut or odd slab,
    the story nearest the slab's bottom (so landing gear a meter below the
    floor doesn't count as a story of its own). Kept within the parts' range."""
    n = storey_of(lo, hi, h)
    if n is None:
        n = round((max(lo, rlo) + STOREY_DROP) / h)      # the story nearest the slab's bottom
    else:
        n += direction
    n_min = round((rlo + STOREY_DROP) / h)
    n_max = max(n_min, math.ceil((rhi + STOREY_DROP) / h - 1e-6) - 1)
    n = min(max(n, n_min), n_max)
    return n * h - STOREY_DROP, (n + 1) * h - STOREY_DROP


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def settings_of(context):
    return context.scene.ziggys_kitchen.cleaver


def redraw_all():
    """Redraw every 3D view in every window (the plate, planes and handles
    must vanish at once when the cut goes off, whichever view was used)."""
    wm = getattr(bpy.context, "window_manager", None)
    for window in getattr(wm, "windows", ()):
        for area in getattr(window.screen, "areas", ()):
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _on_toggle(self, context):
    if self.on and not self.ranged:
        reset(self, context.scene)
    _pad.hover = _pad.drag = None
    sync()
    if self.on:
        start()
    redraw_all()


def _on_change(self, context):
    if self.on:
        sync()
    redraw_all()


class ZK_PG_cleaver_cut(bpy.types.PropertyGroup):
    """A saved cutaway view (0.11.25): the slabs and the view angle, kept in the .blend."""
    name: StringProperty(name="Name", default="Cut")
    lo: FloatVectorProperty(size=3, subtype='XYZ_LENGTH', unit='LENGTH')
    hi: FloatVectorProperty(size=3, subtype='XYZ_LENGTH', unit='LENGTH')
    range_lo: FloatVectorProperty(size=3, subtype='XYZ_LENGTH', unit='LENGTH')
    range_hi: FloatVectorProperty(size=3, subtype='XYZ_LENGTH', unit='LENGTH')
    axes: BoolVectorProperty(size=3, default=(True, True, True))
    snap: BoolProperty(default=False)
    has_view: BoolProperty(default=False)
    view_location: FloatVectorProperty(size=3)
    view_rotation: FloatVectorProperty(size=4, default=(1.0, 0.0, 0.0, 0.0))
    view_distance: FloatProperty(default=10.0)
    view_perspective: StringProperty(default='PERSP')
    lens: FloatProperty(default=50.0)


def _on_fold(self, context):
    _pad.folded = False
    if self.auto_fold:
        schedule_fold()             # folds unless the mouse is over the tray
    redraw_all()


class ZK_PG_cleaver(bpy.types.PropertyGroup):
    on: BoolProperty(
        name="Cut", default=False, update=_on_toggle,
        description="Start or stop the cutaway: the green button starts it, the red stop sign stops it "
                    "(the slider positions are kept). "
                    "Nothing is hidden: every part is still exported")
    axes: BoolVectorProperty(
        name="Axes", size=3, default=(True, True, True), update=_on_change,
        description="Cut along this axis")
    lo: FloatVectorProperty(
        name="From", size=3, subtype='XYZ_LENGTH', unit='LENGTH', update=_on_change,
        description="Keep what is above this value")
    hi: FloatVectorProperty(
        name="To", size=3, subtype='XYZ_LENGTH', unit='LENGTH', update=_on_change,
        description="Keep what is below this value")
    range_lo: FloatVectorProperty(size=3, subtype='XYZ_LENGTH', unit='LENGTH', options={'HIDDEN'})
    range_hi: FloatVectorProperty(size=3, subtype='XYZ_LENGTH', unit='LENGTH', options={'HIDDEN'})
    ranged: BoolProperty(default=False, options={'HIDDEN'})
    snap: BoolProperty(
        name="Snap Z to Stories", default=False, update=_on_change,
        description="Z handles snap to story lines (just below each floor, so floor tiles stay)")
    storey_height: FloatProperty(       # (identifier kept: files store it under this name)
        name="Story Height", default=3.33, min=0.5, soft_max=10.0, subtype='DISTANCE', unit='LENGTH',
        update=_on_change, description="Height of one story for snapping and the story steps")
    show_planes: BoolProperty(
        name="Show Cut Planes", default=True, update=_on_change,
        description="Outline the cut planes in the axis colors")
    cut_renders: BoolProperty(          # unused since 2026-11-30: the option is in the add-on preferences
        name="Cut Final Renders", default=False, options={'HIDDEN'})
    plane_opacity: FloatProperty(
        name="Opacity", default=0.001, min=0.0, max=1.0, precision=3, subtype='FACTOR', update=_on_change,
        description="How solid the cut planes are drawn: 0 = outline only, 1 = solid")
    auto_fold: BoolProperty(
        name="Shy Mode", default=False, update=_on_fold,
        description="Fold the slider tray down to its top bar while the mouse is away from it; "
                    "moving the mouse onto it opens it again")
    snap_checked: BoolProperty(default=False, options={'HIDDEN'})     # see snap_off_once
    defaults_checked: BoolProperty(default=False, options={'HIDDEN'})  # see defaults_once
    cuts: CollectionProperty(type=ZK_PG_cleaver_cut)
    cut_index: IntProperty(name="Saved Cut", default=0, min=0, update=lambda self, context: _on_index(self, context))


def reset(s, scene):
    """Slider range = every visible part; nothing cut."""
    b = bounds_of(scene.objects) or ((-10.0,) * 3, (10.0,) * 3)
    lo = [v - RANGE_PAD for v in b[0]]
    hi = [v + RANGE_PAD for v in b[1]]
    for i in range(3):
        if hi[i] - lo[i] < 1.0:
            lo[i] -= 0.5
            hi[i] += 0.5
    s.range_lo, s.range_hi = lo, hi
    s.lo, s.hi = lo, hi
    s.axes = (True, True, True)
    s.ranged = True


def cut_to(s, objects, pad=CUT_PAD):
    """Cut to the box round these parts plus `pad` on every side (so one small
    part still shows what is round it). False when none are visible meshes."""
    b = bounds_of(objects)
    if b is None:
        return False
    s.range_lo = [min(s.range_lo[i], b[0][i] - pad) for i in range(3)]
    s.range_hi = [max(s.range_hi[i], b[1][i] + pad) for i in range(3)]
    s.lo = [v - pad for v in b[0]]
    s.hi = [v + pad for v in b[1]]
    s.axes = (True, True, True)
    return True


def grow(s, step):
    """Every side of the cut out (step > 0) or in (step < 0) from its center,
    on the axes that are cut; kept inside the slider range, never thinner
    than MIN_SLAB. Snap is ignored (it would undo small steps)."""
    for i in range(3):
        if not s.axes[i]:
            continue
        lo, hi = s.lo[i] - step, s.hi[i] + step
        lo, hi = max(lo, s.range_lo[i]), min(hi, s.range_hi[i])
        if hi - lo < MIN_SLAB:
            c = (s.lo[i] + s.hi[i]) / 2
            lo, hi = c - MIN_SLAB / 2, c + MIN_SLAB / 2
        s.lo[i], s.hi[i] = lo, hi


def frame_box(rv3d, lo, hi, lens=50.0):
    """Point the view at the middle of the box, close enough to see all of it."""
    centre = Vector([(a + b) / 2 for a, b in zip(lo, hi)])
    radius = max((Vector(hi) - Vector(lo)).length / 2, 0.5)
    half = math.atan(18.0 / max(lens, 1.0))          # half the view angle (36 mm sensor)
    rv3d.view_location = centre
    rv3d.view_distance = radius / math.sin(half) * 1.05


def set_value(s, axis, side, v):
    """Move one handle (side 0 = From, 1 = To), keeping From <= To, and turn
    the axis on. Z snaps to stories when Snap is on."""
    if not s.axes[axis]:            # an axis that was off starts from the whole range
        s.lo[axis], s.hi[axis] = s.range_lo[axis], s.range_hi[axis]
        s.axes[axis] = True
    if axis == 2 and s.snap:
        v = snap_storey(v, s.storey_height)
    if side == 0:
        v = min(v, s.hi[axis])
        if s.lo[axis] != v:
            s.lo[axis] = v
    else:
        v = max(v, s.lo[axis])
        if s.hi[axis] != v:
            s.hi[axis] = v


def effective(s, axis):
    """(From, To) as drawn: an axis that is off spans the whole range."""
    if s.axes[axis]:
        return s.lo[axis], s.hi[axis]
    return s.range_lo[axis], s.range_hi[axis]


def visible_box(s):
    """The kept box limited to the parts' range (for drawing)."""
    lo, hi = [], []
    for i in range(3):
        a, b = effective(s, i)
        lo.append(max(a, s.range_lo[i]))
        hi.append(max(min(b, s.range_hi[i]), lo[-1]))
    return lo, hi



# ---------------------------------------------------------------------------
# Applying the cut
# ---------------------------------------------------------------------------
# Solid / Wireframe views: the view's own clipping (rv3d clip planes).
# Material Preview / Rendered views: those shadings ignore view clipping, so
# the view's clip region is released and the materials show the cut instead:
# a mask node in front of each Material Output reads the slab from two scene
# properties, so moving a handle never touches a node tree. Materials are
# only wrapped while a view of the scene is in one of those shadings.
# Everything is taken out for saves, F12 renders (unless Cut Final Renders),
# undo / redo and file loads, and put back afterwards.

LOW, HIGH = "_zk_cleaver_lo", "_zk_cleaver_hi"     # scene properties: (x, y, z, on)
TAG = "_zk_cleaver"                                 # marks our group, nodes, temporary materials
GROUP = "ZK Cleaver Cut"
PLAIN = "ZK Cleaver plain surface"

_views = {}       # rv3d pointer -> [original on, original planes, own clip box, planes we set]
_state = {"suspended": False, "rendering": False, "shaded": set(), "dirty": True, "nav": None,
          "render_off": [], "after_render": False,
          # incremental prepare (2026-11-29): "dirty" = full rescan; otherwise only these
          "touched": {},          # object session_uid -> object whose material slots may have changed
          "touched_mats": {},     # material session_uid -> material not wrapped yet that changed
          "prepared": {},         # object session_uid -> its slot signature when last visited
          "scan_new": False,      # IDs were added / removed: visit objects not prepared yet
          "sig": None}            # (objects, materials, meshes, collections) counts at the last look
DEPSGRAPH_DELAY = 0.25  # s: syncs asked for by depsgraph updates wait this long (a drag = a few per second)
_wrapped = {}     # material session_uid -> material
_copies = {}      # linked material session_uid -> editable display copy
_values = {}      # scene session_uid -> bounds written
# Cheap counters (one int add each), kept in the shipped code so tests and a
# future overhead probe can see how much work the cut does (2026-11-29).
_stats = {"prepare_objects": 0, "prepare_calls": 0, "counts_calls": 0, "sync_calls": 0, "ray_casts": 0,
          "covered": 0}


def bbe_cutting(scene):
    """Base Builder Extended's own slicer is cutting this scene (it uses the
    same view clipping and material mask, so the two would fight)."""
    st = getattr(scene, "bbe_cutaway", None)
    if st is None:
        return False
    try:
        return bool(st.shown and st.slicing
                    and any(abs(h - f) > 1e-6 for h, f in zip(st.handles, (0.0, 1.0) * 3)))
    except (AttributeError, TypeError):
        return False


def _cleaver(scene):
    return getattr(getattr(scene, "ziggys_kitchen", None), "cleaver", None)


def cut_active(scene):
    s = _cleaver(scene)
    return s is not None and s.on and not bbe_cutting(scene)


def any_on():
    return any(_cleaver(sc) is not None and _cleaver(sc).on for sc in bpy.data.scenes)


def _override(window, area, region):
    return dict(window=window, area=area, region=region)


def looks_ours(planes):
    """Clip planes only The Cleaver makes: six planes, pair i facing +axis i and
    -axis i, or (0, 0, 0, 1) for an axis that is off. Blender's own Alt+B box
    is made from the view and never looks like this."""
    try:
        planes = [tuple(p) for p in planes]
    except TypeError:
        return False
    if len(planes) != 6:
        return False
    for k, p in enumerate(planes):
        if all(abs(a - b) < 1e-6 for a, b in zip(p, (0.0, 0.0, 0.0, 1.0))):
            continue
        i, sign = k // 2, (1.0 if k % 2 == 0 else -1.0)
        if abs(p[i] - sign) > 1e-6 or any(abs(p[j]) > 1e-6 for j in range(3) if j != i):
            return False
    return True


def _apply_view(window, area, region, planes):
    view = region.data
    rec = _views.get(view.as_pointer())
    if rec is None:
        stale = view.use_clip_planes and looks_ours(view.clip_planes)
        # a view still clipped by an earlier cut that was lost track of (0.11.25: "an odd,
        # previously undefined cut" stayed after Stop): its own state was unclipped
        rec = [False if stale else view.use_clip_planes,
               tuple((0.0, 0.0, 0.0, 1.0) for _p in range(6)) if stale else tuple(tuple(p) for p in view.clip_planes),
               stale, None]
        _views[view.as_pointer()] = rec
    if not view.use_clip_planes:
        # Blender clips only when the view also has its own clip box; Python
        # can't make one, clip_border can. A zero-size box draws nothing.
        if area.spaces.active.shading.type not in {'SOLID', 'WIREFRAME'}:
            return
        with bpy.context.temp_override(**_override(window, area, region)):
            bpy.ops.view3d.clip_border('EXEC_DEFAULT', xmin=0, ymin=0, xmax=0, ymax=0)
        rec[2] = True
        rec[3] = None
    if rec[3] != planes:
        view.clip_planes = planes
        view.use_clip_planes = True
        if rec[3] is not None:
            # Workbench keeps its anti-aliasing samples when only the planes change
            window.scene.update_tag(refresh={'TIME'})
        rec[3] = planes
        region.tag_redraw()


def _release_view(window, area, region):
    view = region.data
    rec = _views.pop(view.as_pointer(), None)
    if rec is None:
        return
    was_on, planes, own_box, _ = rec
    if own_box and view.use_clip_planes:
        try:            # INVOKE with clipping on frees the clip box again
            with bpy.context.temp_override(**_override(window, area, region)):
                bpy.ops.view3d.clip_border('INVOKE_DEFAULT')
        except RuntimeError:        # not Solid / Wireframe: just switch it off
            pass
    view.clip_planes = planes
    view.use_clip_planes = was_on
    region.tag_redraw()


def _release_stray(window, area, region):
    """No cut, yet the view is clipped with planes only The Cleaver makes and
    nothing records it: switch that clipping off."""
    view = region.data
    if view.as_pointer() in _views or view.use_box_clip or not view.use_clip_planes \
            or not looks_ours(view.clip_planes):
        return
    try:
        with bpy.context.temp_override(**_override(window, area, region)):
            bpy.ops.view3d.clip_border('INVOKE_DEFAULT')       # clipping on: this clears it
    except RuntimeError:
        pass
    view.use_clip_planes = False
    region.tag_redraw()


def _all_views():
    wm = getattr(bpy.context, "window_manager", None)
    for window in getattr(wm, "windows", ()):
        for area in getattr(window.screen, "areas", ()):
            if area.type != 'VIEW_3D':
                continue
            for region in area.regions:
                if region.type == 'WINDOW' and region.data is not None:
                    yield window, area, region


def sync():
    """Every 3D view and the materials in step with each window's scene."""
    _stats["sync_calls"] += 1
    if _state["suspended"] or _state["rendering"]:
        return None             # (a render is running: leave views and materials alone)
    want_keys = any_on()
    if want_keys != bool(_keys):
        queue_keymap()          # the mouse hooks only while a cut is on (2026-11-29)
    if bpy.app.background:
        return None
    shaded = set()
    need_nav = False
    for window, area, region in _all_views():
        scene = window.scene
        view = region.data
        try:
            if view.use_box_clip:           # locked quad view: Blender owns those planes
                _release_view(window, area, region)
                continue
            if not cut_active(scene):
                _release_view(window, area, region)
                _release_stray(window, area, region)
            elif area.spaces.active.shading.type in {'MATERIAL', 'RENDERED'}:
                shaded.add(scene)
                need_nav = True
                _release_view(window, area, region)
            else:
                s = _cleaver(scene)
                _apply_view(window, area, region, clip_planes(s.lo, s.hi, s.axes))
                if cut_renders():
                    shaded.add(scene)       # F12 will be cut: the materials must be ready before it starts
        except Exception as e:          # noqa: BLE001 never break the viewport
            print("Ziggy's Kitchen: The Cleaver could not set a view:", e)
    try:
        if shaded:
            if shaded != _state["shaded"]:
                _state["dirty"] = True
            for scene in _state["shaded"] - shaded:
                set_bounds(scene, None)
            prepare(shaded)
            for scene in shaded:
                s = _cleaver(scene)
                set_bounds(scene, slab_box(s.lo, s.hi, s.axes))
        elif _state["shaded"] or _wrapped or _copies:
            clear_materials()
    except Exception as e:              # noqa: BLE001
        print("Ziggy's Kitchen: The Cleaver could not set the materials:", e)
    _state["shaded"] = shaded
    if need_nav:
        navigation_off()
    else:
        navigation_restore()
    return None


# Blender's Auto Depth and Zoom to Mouse Position find the surface under the
# mouse from the parts' full shapes (they never see the material cut), so in
# Material Preview / Rendered the see-through hull makes panning and zooming
# act as if the view were inside it. While such a view is cut they are off;
# the user's own values come back when it isn't (and the preferences are not
# marked as changed, so an auto-save doesn't keep our values).
NAV_PREFS = ("use_mouse_depth_navigate", "use_zoom_to_mouse")


def navigation_off():
    if _state.get("nav") is not None:
        return
    try:
        prefs = bpy.context.preferences
        inputs = prefs.inputs
        dirty = prefs.is_dirty
        _state["nav"] = {k: getattr(inputs, k) for k in NAV_PREFS}
        for k in NAV_PREFS:
            setattr(inputs, k, False)
        prefs.is_dirty = dirty
    except (AttributeError, TypeError) as e:
        print("Ziggy's Kitchen: The Cleaver could not change navigation:", e)


def navigation_restore():
    kept = _state.get("nav")
    if kept is None:
        return
    _state["nav"] = None
    try:
        prefs = bpy.context.preferences
        dirty = prefs.is_dirty
        for k, v in kept.items():
            setattr(prefs.inputs, k, v)
        prefs.is_dirty = dirty
    except (AttributeError, TypeError) as e:
        print("Ziggy's Kitchen: The Cleaver could not restore navigation:", e)


def queue_sync(delay=0.0):
    """Run sync() soon. Depsgraph updates ask with DEPSGRAPH_DELAY (a drag gives a
    few syncs a second, not one per update); everything else asks for now."""
    if _state["suspended"] or bpy.app.background:
        return
    if bpy.app.timers.is_registered(sync):
        if delay > 0.0:
            return              # one is already on its way
        bpy.app.timers.unregister(sync)     # (a delayed one: bring it forward)
    bpy.app.timers.register(sync, first_interval=delay)


def _tick():
    try:
        if _state.get("after_render"):          # main thread: let the viewport see the numbers again
            _state["after_render"] = False
            for sc in bpy.data.scenes:
                if LOW in sc:
                    sc.update_tag(refresh={'TIME'})
            redraw_all()
        sync()
    except Exception as e:      # noqa: BLE001
        print("Ziggy's Kitchen: The Cleaver:", e)
    return TICK if any_on() else None


def start():
    if not bpy.app.background and not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=TICK)


# --- materials ----------------------------------------------------------------

def mask_group():
    """The shared shader group: kept inside the slab, Transparent outside.
    Reads the slab from the scene properties LOW / HIGH (View Layer attributes)."""
    for g in bpy.data.node_groups:
        if g.get(TAG) == 'shader' and g.bl_idname == 'ShaderNodeTree' and g.is_editable:
            return g
    g = bpy.data.node_groups.new(GROUP, 'ShaderNodeTree')
    g[TAG] = 'shader'
    g.interface.new_socket(name="Shader", in_out='INPUT', socket_type='NodeSocketShader')
    g.interface.new_socket(name="Surface", in_out='OUTPUT', socket_type='NodeSocketShader')
    g.interface.new_socket(name="Volume", in_out='OUTPUT', socket_type='NodeSocketShader')
    N, link = g.nodes, g.links.new
    gin, gout = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    pos = N.new('ShaderNodeNewGeometry').outputs["Position"]
    beyond = []
    for prop in (LOW, HIGH):
        attr = N.new('ShaderNodeAttribute')
        attr.attribute_type = 'VIEW_LAYER'
        attr.attribute_name = prop
        d = N.new('ShaderNodeVectorMath')
        d.operation = 'SUBTRACT'
        a, b = (attr.outputs["Vector"], pos) if prop == LOW else (pos, attr.outputs["Vector"])
        link(a, d.inputs[0])
        link(b, d.inputs[1])
        beyond.append((d.outputs["Vector"], attr))
    most = N.new('ShaderNodeVectorMath')
    most.operation = 'MAXIMUM'
    link(beyond[0][0], most.inputs[0])
    link(beyond[1][0], most.inputs[1])
    plus = N.new('ShaderNodeVectorMath')            # only the parts past a cut
    plus.operation = 'MAXIMUM'
    link(most.outputs[0], plus.inputs[0])
    plus.inputs[1].default_value = (0.0, 0.0, 0.0)
    total = N.new('ShaderNodeVectorMath')
    total.operation = 'DOT_PRODUCT'
    link(plus.outputs[0], total.inputs[0])
    total.inputs[1].default_value = (1.0, 1.0, 1.0)
    out = N.new('ShaderNodeMath')
    out.operation = 'GREATER_THAN'
    out.inputs[1].default_value = 0.0
    link(total.outputs["Value"], out.inputs[0])
    on = N.new('ShaderNodeMath')                    # 4th value of the property: cut on (missing = 0)
    on.operation = 'MULTIPLY'
    link(out.outputs[0], on.inputs[0])
    link(beyond[1][1].outputs["Alpha"], on.inputs[1])
    mix = N.new('ShaderNodeMixShader')
    link(on.outputs[0], mix.inputs[0])
    link(gin.outputs[0], mix.inputs[1])
    link(N.new('ShaderNodeBsdfTransparent').outputs[0], mix.inputs[2])
    link(mix.outputs[0], gout.inputs["Surface"])
    vol = N.new('ShaderNodeMixShader')              # volumes: none outside
    link(on.outputs[0], vol.inputs[0])
    link(gin.outputs[0], vol.inputs[1])
    link(vol.outputs[0], gout.inputs["Volume"])
    return g


def wrap(mat):
    """Put the mask in front of each Material Output's Surface and Volume."""
    if mat.session_uid in _wrapped:
        return
    tree = mat.node_tree
    if tree is None:
        return
    group = mask_group()
    active = tree.nodes.active
    for out in [n for n in tree.nodes if n.bl_idname == 'ShaderNodeOutputMaterial']:
        for name in ("Surface", "Volume"):
            sock = out.inputs.get(name)
            if sock is None or not sock.is_linked:
                continue
            src = sock.links[0].from_socket
            if src.node.get(TAG):
                continue
            node = tree.nodes.new('ShaderNodeGroup')
            node.node_tree = group
            node[TAG] = True
            node.label = "Cleaver cut (Ziggy's Kitchen)"
            node.hide = True
            node.select = False
            node.location = (out.location.x - 90, out.location.y + 90)
            tree.links.new(src, node.inputs[0])
            tree.links.new(node.outputs[name], sock)
    tree.nodes.active = active
    if getattr(mat, "use_transparent_shadow", True) is False:
        # EEVEE: without this the cut-away parts still cast their full shadow
        # (e.g. the hull shading the inside from a sun)
        mat[TAG + "_shadow"] = 0
        mat.use_transparent_shadow = True
    _wrapped[mat.session_uid] = mat


def plain_material():
    for m in bpy.data.materials:
        if m.get(TAG) == 'plain' and m.is_editable:
            wrap(m)
            return m
    m = bpy.data.materials.new(PLAIN)
    m[TAG] = 'plain'
    try:
        m.use_nodes = True              # (always true from Blender 5)
    except AttributeError:
        pass
    wrap(m)
    return m


def id_signature():
    """Counts that change when IDs are added or removed (cheap: four len() calls)."""
    d = bpy.data
    return (len(d.objects), len(d.materials), len(d.meshes), len(d.collections))


def slot_signature(obj):
    """What prepare() looks at on an object: its data, its slots and their
    materials, its instanced collection. Unchanged = nothing to do."""
    data = obj.data
    ic = obj.instance_collection if obj.instance_type == 'COLLECTION' else None
    return (obj.type, data.session_uid if data is not None else 0,
            tuple((sl.link, sl.material.session_uid if sl.material is not None else 0)
                  for sl in obj.material_slots),
            ic.session_uid if ic is not None else 0)


def _users_of(mats):
    """Objects that use any of mats, directly or through their data."""
    try:
        users = bpy.data.user_map(subset=set(mats))
    except (TypeError, ValueError, RuntimeError):
        return []
    objs, datas = set(), set()
    for found in users.values():
        for u in found:
            (objs if isinstance(u, bpy.types.Object) else datas).add(u)
    if datas:
        try:
            for found in bpy.data.user_map(subset=datas).values():
                objs.update(u for u in found if isinstance(u, bpy.types.Object))
        except (TypeError, ValueError, RuntimeError):
            pass
    return list(objs)


def prepare(scenes):
    """Wrap every material the shaded scenes' objects use. Parts with no
    material get a temporary plain one; linked (read-only) materials get a
    temporary editable copy in an object slot. All undone by recover().

    A full walk only when _state["dirty"] (cut / shading / undo / load / save /
    resume); otherwise only the objects depsgraph updates touched, objects not
    visited before (after IDs were added) and the users of a changed material
    that isn't wrapped yet (2026-11-29: every update used to walk every part)."""
    full = _state["dirty"]
    touched, mats = _state["touched"], _state["touched_mats"]
    if not full and not touched and not mats and not _state["scan_new"]:
        return
    _state["dirty"] = False
    _stats["prepare_calls"] += 1
    prepared = _state["prepared"]
    if full:
        prepared.clear()
    seen = set()

    def visit(obj, force=False):
        uid = obj.session_uid
        if uid in seen:
            return
        seen.add(uid)
        if obj.instance_type == 'COLLECTION' and obj.instance_collection:
            for child in obj.instance_collection.all_objects:
                visit(child)
        if not (full or force) and prepared.get(uid) == slot_signature(obj):
            return                  # visited before and nothing it uses changed
        _stats["prepare_objects"] += 1
        _visit(obj)
        prepared[uid] = slot_signature(obj)     # after our own slot changes

    try:
        if full or _state["scan_new"]:
            for scene in scenes:
                for obj in scene.objects:
                    if full or obj.session_uid not in prepared or obj.instance_type == 'COLLECTION':
                        visit(obj)
            if not full:            # removed objects: forget them
                alive = {o.session_uid for o in bpy.data.objects}
                for uid in [u for u in prepared if u not in alive]:
                    del prepared[uid]
        for obj in list(touched.values()):
            try:
                visit(obj)
            except ReferenceError:  # removed since the update
                pass
        live = []
        for m in mats.values():
            try:
                if m.session_uid not in _wrapped:
                    live.append(m)
            except ReferenceError:
                pass
        if live:
            for obj in _users_of(live):
                visit(obj, force=True)
    finally:
        touched.clear()
        mats.clear()
        _state["scan_new"] = False
        _state["sig"] = id_signature()


def _visit(obj):
    """prepare()'s work on one object (its instanced children are visited by the caller)."""
    if obj.type not in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'} or obj.data is None:
        return
    data = obj.data
    if not len(data.materials) and data.is_editable:
        data.materials.append(plain_material())
        data[TAG + "_added"] = True
    for idx, slot in enumerate(obj.material_slots):
        mat = slot.material
        if mat is not None and mat.is_editable and mat.node_tree is not None:
            wrap(mat)
            continue
        if not obj.is_editable:
            continue
        if mat is None:
            show = plain_material()
        else:
            show = _copies.get(mat.session_uid)
            if show is None:
                show = mat.copy()
                show[TAG] = 'copy'
                show[TAG + "_of"] = mat
                _copies[mat.session_uid] = show
                wrap(show)
        slots = dict(obj.get(TAG + "_slots", {}))
        slots[str(idx)] = slot.link
        obj[TAG + "_slots"] = slots
        slot.link = 'OBJECT'
        slot.material = show


def set_bounds(scene, box, on=1.0):
    """Write the slab for the mask (None = no cut in this scene). on = 0
    keeps the nodes but switches the cut off (final renders): no node tree
    changes, so no shader rebuilds."""
    if box is not None:
        box = (tuple(box[0]), tuple(box[1]), on)
    if _values.get(scene.session_uid) == box:
        return
    if box is not None and LOW in scene and HIGH in scene:
        want_lo, want_hi = [*box[0], box[2]], [*box[1], box[2]]
        if all(abs(a - b) < 1e-9 for a, b in zip(scene[LOW], want_lo)) and \
                all(abs(a - b) < 1e-9 for a, b in zip(scene[HIGH], want_hi)):
            _values[scene.session_uid] = box    # already there (e.g. after an undo): no scene update
            return
    if box is None:
        for key in (LOW, HIGH):
            if key in scene:
                del scene[key]
        _values.pop(scene.session_uid, None)
    else:
        scene[LOW] = [*box[0], on]
        scene[HIGH] = [*box[1], on]
        _values[scene.session_uid] = box
    scene.update_tag(refresh={'TIME'})


def _unwrap(tree):
    for node in [n for n in tree.nodes if n.get(TAG) and n.bl_idname == 'ShaderNodeGroup']:
        src = node.inputs[0].links[0].from_socket if node.inputs[0].links else None
        targets = [link.to_socket for out in node.outputs for link in out.links]
        tree.nodes.remove(node)
        if src is not None:
            for t in targets:
                tree.links.new(src, t)


def recover():
    """Take every trace of the cut out of the file: mask nodes, temporary
    materials and slots, the shared group, the scene properties. Also finds
    leftovers brought back by undo or an autosave."""
    temporary = [m for m in bpy.data.materials if m.get(TAG) in {'plain', 'copy'} and m.is_editable]
    for mat in bpy.data.materials:
        if mat.is_editable and mat.node_tree is not None:
            _unwrap(mat.node_tree)
        if mat.is_editable and (TAG + "_shadow") in mat:
            mat.use_transparent_shadow = bool(mat[TAG + "_shadow"])
            del mat[TAG + "_shadow"]
    for obj in bpy.data.objects:
        if not obj.is_editable:
            continue
        slots = obj.get(TAG + "_slots")
        if slots is not None:
            for k, link in dict(slots).items():
                i = int(k)
                if i < len(obj.material_slots):
                    slot = obj.material_slots[i]
                    if slot.material in temporary:
                        slot.material = slot.material.get(TAG + "_of") if slot.material.get(TAG) == 'copy' else None
                        slot.link = link
            del obj[TAG + "_slots"]
    for coll in (bpy.data.meshes, bpy.data.curves, bpy.data.metaballs):
        for data in coll:
            if not data.is_editable or not data.get(TAG + "_added"):
                continue
            if len(data.materials) and data.materials[0] in temporary:
                if len(data.materials) == 1:
                    data.materials.clear()
                else:
                    data.materials.pop(index=0)
            del data[TAG + "_added"]
    for mat in temporary:
        if not mat.users:
            bpy.data.materials.remove(mat)
    for g in [g for g in bpy.data.node_groups if g.get(TAG) == 'shader' and g.is_editable]:
        if not g.users:
            bpy.data.node_groups.remove(g)
    for scene in bpy.data.scenes:
        for key in (LOW, HIGH):
            if key in scene:
                del scene[key]


def _forget_prepared():
    for k in ("touched", "touched_mats", "prepared"):
        _state[k].clear()
    _state["scan_new"] = False


def clear_materials():
    recover()
    _wrapped.clear()
    _copies.clear()
    _values.clear()
    _state["shaded"] = set()
    _state["dirty"] = True
    _forget_prepared()


# --- pausing for saves, renders, undo and file loads ------------------------------

def release_all():
    for window, area, region in _all_views():
        _release_view(window, area, region)
    _views.clear()


@bpy.app.handlers.persistent
def suspend(*_):
    """Saves: views back and every trace of the cut out of the materials, so
    the saved file is clean (put back by _after_save)."""
    _state["suspended"] = True
    if bpy.app.timers.is_registered(sync):
        bpy.app.timers.unregister(sync)
    try:
        release_all()
    except Exception as e:      # noqa: BLE001
        print("Ziggy's Kitchen: The Cleaver:", e)
    clear_materials()
    _pad.hover = _pad.drag = None


@bpy.app.handlers.persistent
def resume(*_):
    if _state["rendering"]:
        return
    _state["suspended"] = False
    _state["dirty"] = True
    _cache["key"] = None
    queue_sync()
    if any_on():
        start()


def _forget():
    """Caches only (no data touched)."""
    _wrapped.clear()
    _copies.clear()
    _values.clear()
    _state["dirty"] = True
    _forget_prepared()
    _cache["key"] = None


@bpy.app.handlers.persistent
def _after_undo(*_):
    """Undo / redo: the materials are left as they are (taking the cut out and
    back in rebuilt every shader twice: slow in Material Preview). The state
    that came back is checked against the cut by tags: nothing changes when it
    already matches."""
    _forget()
    queue_sync()


@bpy.app.handlers.persistent
def _on_load_pre(*_):
    """The old file goes: only hand the views back (they may stay with Load UI off)."""
    _state["suspended"] = True
    if bpy.app.timers.is_registered(sync):
        bpy.app.timers.unregister(sync)
    try:
        release_all()
    except Exception as e:      # noqa: BLE001
        print("Ziggy's Kitchen: The Cleaver:", e)
    _forget()
    _state["shaded"] = set()
    _pad.hover = _pad.drag = None
    _job.clear()


def snap_off_once():
    """Snap to Stories is off by default (user, 2026-11-26 and again 2026-11-29),
    but a file saved before 0.11.26 keeps Snap on in its scene settings. Turn it
    off once per scene; after that the user's own choice is kept (written as
    ID properties: no update callbacks, nothing synced from a load handler)."""
    for sc in bpy.data.scenes:
        s = _cleaver(sc)
        if s is None or s.snap_checked or not sc.is_editable:
            continue
        s["snap"] = False
        s["snap_checked"] = True


def _prefs():
    try:
        return bpy.context.preferences.addons[__package__].preferences
    except (KeyError, AttributeError):
        return None


def read_prefs():
    """Keep the preferences the render thread needs (it must not read data)."""
    p = _prefs()
    if p is None:               # no preferences entry (tests): keep what is set
        _state.setdefault("cut_renders", False)
        return
    on = bool(getattr(p, "cleaver_cut_renders", False))
    if on != _state.get("cut_renders"):
        _state["cut_renders"] = on
        _state["dirty"] = True      # sync looks at the materials again


def cut_renders():
    """Cut Final Renders: an add-on preference since 2026-11-30 (was per scene)."""
    read_prefs()
    return _state.get("cut_renders", False)


# (scene setting, preference) pairs: the defaults the user sets in the add-on
# preferences (user, 2026-11-30)
DEFAULTS = (("axes", "cleaver_def_axes"), ("snap", "cleaver_def_snap"),
            ("storey_height", "cleaver_def_story_height"), ("show_planes", "cleaver_def_show_planes"),
            ("plane_opacity", "cleaver_def_opacity"), ("auto_fold", "cleaver_def_shy"))


def apply_defaults(s, prefs=None):
    """Put the preference defaults into scene settings `s` (ID properties: no
    update callbacks; the caller syncs). False when there are no preferences."""
    prefs = prefs or _prefs()
    if prefs is None:
        return False
    for name, pref in DEFAULTS:
        v = getattr(prefs, pref)
        s[name] = list(v) if name == "axes" else v
    s["snap_checked"] = True
    s["defaults_checked"] = True
    return True


def defaults_once():
    """A new file (never saved, nothing changed yet) takes the preference
    defaults; a saved file keeps its own values (Apply to This File in the
    preferences puts them in). Once per scene."""
    new = not bpy.data.filepath and not bpy.data.is_dirty
    prefs = _prefs()
    for sc in bpy.data.scenes:
        s = _cleaver(sc)
        if s is None or s.defaults_checked or not sc.is_editable:
            continue
        if new and prefs is not None:
            apply_defaults(s, prefs)
        else:
            s["defaults_checked"] = True


@bpy.app.handlers.persistent
def _on_load_post(*_):
    _views.clear()          # the old file's views are gone
    _pad.pos = None
    try:
        from . import core
        if core.auto_file_updates():
            snap_off_once()
            defaults_once()
    except Exception as e:  # noqa: BLE001
        print("Ziggy's Kitchen: The Cleaver:", e)
    try:
        recover()           # leftovers in the loaded file (an autosave, an old version)
    except Exception as e:  # noqa: BLE001
        print("Ziggy's Kitchen: The Cleaver:", e)
    resume()


@bpy.app.handlers.persistent
def _after_save(*_):
    _state["suspended"] = False
    _state["dirty"] = True
    sync()                  # straight away, before the next frame


@bpy.app.handlers.persistent
def _render_begin(*_):
    """F12. Blender calls this from the RENDER THREAD (RE_RenderFrame in the
    render job): touching data here crashed 0.11.18 (UI) and 0.11.19 (adding
    nodes). So nothing is made or tagged here. With Cut Final Renders the
    materials are already cut (sync keeps them ready while the option is on);
    without it the on numbers are set to 0 in place for the render."""
    _state["rendering"] = True
    try:
        keep = _state.get("cut_renders", False)     # read on the main thread (read_prefs)
        off = [sc.name for sc in bpy.data.scenes if not (cut_active(sc) and keep)]
        _state["render_off"] = []
        for sc in bpy.data.scenes:
            if sc.name in off and LOW in sc and HIGH in sc and len(sc[HIGH]) == 4 and sc[HIGH][3] != 0.0:
                sc[LOW][3] = 0.0
                sc[HIGH][3] = 0.0
                _state["render_off"].append(sc.name)
    except Exception as e:      # noqa: BLE001 never stop a render
        print("Ziggy's Kitchen: The Cleaver (render start):", e)


@bpy.app.handlers.persistent
def _render_end(*_):
    """Also the render thread: put the numbers back in place; the viewport
    is told on the main thread (_tick)."""
    try:
        for name in _state.get("render_off", []):
            sc = bpy.data.scenes.get(name)
            if sc is not None and LOW in sc and HIGH in sc:
                sc[LOW][3] = 1.0
                sc[HIGH][3] = 1.0
    except Exception as e:      # noqa: BLE001
        print("Ziggy's Kitchen: The Cleaver (render end):", e)
    _state["render_off"] = []
    _state["rendering"] = False
    _state["after_render"] = True


@bpy.app.handlers.persistent
def _on_depsgraph(scene=None, depsgraph=None):
    """Depsgraph updates (every transform step, selection change, ...). Flags
    found in bpy 5.3 (2026-11-29, test_cleaver_overhead_1129):
    transform = Object entry with is_updated_transform only; selection and
    hide / unhide (H) = a Scene entry only (OBJECT type flagged, no Object
    entry: the two can't be told apart); add object / assign a material /
    append a material / add a modifier / change a used material = Object entry
    with is_updated_geometry (new objects: all three flags); editing a node
    tree = a ShaderNodeTree entry only; our own set_bounds (scene TIME tag) =
    a Scene entry. So only Object geometry updates, unwrapped materials and
    added / removed IDs need prepare(); the counts only change with
    transforms / geometry / IDs, and maybe with a Scene-only update (hide)."""
    s = _cleaver(scene) if scene is not None else None
    if s is None or not s.on or depsgraph is None:
        _cache["gen"] += 1          # cut off: nothing else to do (one int add)
        return
    shaded = scene in _state["shaded"]
    if not any(depsgraph.id_type_updated(t) for t in ('OBJECT', 'MESH', 'MATERIAL', 'COLLECTION', 'CURVE')):
        return
    moved = need = False
    sig = id_signature()
    if sig != _state["sig"]:
        _state["sig"] = sig
        moved = True
        if shaded:
            _state["scan_new"] = True       # parts or materials added / removed
            need = True
    touched, mats = _state["touched"], _state["touched_mats"]
    Object, Material = bpy.types.Object, bpy.types.Material
    for u in depsgraph.updates:
        idv = u.id
        if isinstance(idv, Object):
            if u.is_updated_transform or u.is_updated_geometry:
                moved = True
            if shaded and u.is_updated_geometry:
                o = idv.original
                touched[o.session_uid] = o
                need = True
        elif isinstance(idv, Material):
            if shaded:
                m = idv.original
                if m.session_uid not in _wrapped and m.is_editable and m.users:
                    mats[m.session_uid] = m
                    need = True
        elif isinstance(idv, (bpy.types.Collection, bpy.types.Mesh, bpy.types.Curve)) and (
                u.is_updated_geometry or u.is_updated_transform):
            moved = True
    if moved:
        _cache["gen"] += 1
    else:
        _cache["soft"] = True       # selection or hide: the counts are looked at again within COUNTS_EVERY
    if need:
        queue_sync(DEPSGRAPH_DELAY)


# --- "N parts cut away, M sliced" ----------------------------------------------------
COUNTS_EVERY = 0.25     # s: the readout's counts are recomputed at most this often while parts change
_cache = {"key": None, "counts": (0, 0), "gen": 0, "seen_gen": -1, "soft": False, "t": -1.0e9,
          "boxes": None, "vis": None}
_clock = time.monotonic


def scene_boxes(scene):
    """(objects, mesh mask, lo, hi): every scene object's world AABB in one
    numpy pass (matrix_world and bound_box through foreach_get)."""
    import numpy as np
    objs = scene.objects
    n = len(objs)
    if not n:
        z = np.empty((0, 3))
        return [], np.zeros(0, dtype=bool), z, z
    mw = np.empty(n * 16, dtype=np.float32)
    objs.foreach_get("matrix_world", mw)
    bb = np.empty(n * 24, dtype=np.float32)
    objs.foreach_get("bound_box", bb)
    mw = mw.reshape(n, 4, 4).astype(np.float64)       # column-major: row k = column k of the matrix
    bb = bb.reshape(n, 8, 3).astype(np.float64)
    world = np.einsum('nkj,nji->nki', bb, mw[:, :3, :3]) + mw[:, 3, None, :3]
    items = list(objs)
    mesh = np.fromiter((o.type == 'MESH' for o in items), dtype=bool, count=n)
    return items, mesh, world.min(axis=1), world.max(axis=1)


def cut_counts_fast(scene, blo, bhi):
    """cut_counts(scene.objects, blo, bhi) with numpy; visibility is asked only
    of parts the cut reaches (and kept until the data changes)."""
    import numpy as np
    if _cache["boxes"] is None:
        _cache["boxes"] = scene_boxes(scene)
        _cache["vis"] = {}
    items, mesh, lo, hi = _cache["boxes"]
    if not len(items):
        return 0, 0
    blo, bhi = np.asarray(blo, dtype=np.float64), np.asarray(bhi, dtype=np.float64)
    away = np.any((hi < blo) | (lo > bhi), axis=1) & mesh
    sliced = ~away & np.any((lo < blo - 1e-4) | (hi > bhi + 1e-4), axis=1) & mesh
    vis = _cache["vis"]
    n_away = n_sliced = 0
    for idx in np.flatnonzero(away | sliced):
        v = vis.get(idx)
        if v is None:
            v = vis[idx] = items[idx].visible_get()
        if v:
            if away[idx]:
                n_away += 1
            else:
                n_sliced += 1
    return n_away, n_sliced


def _redraw_counts():
    redraw_all()
    return None


def counts(scene, s):
    """The readout's counts. A slab change recomputes at once (cheap: the
    boxes are kept); changed parts at most every COUNTS_EVERY seconds, with
    one more redraw queued so the readout catches up."""
    blo, bhi = slab_box(s.lo, s.hi, s.axes)
    key = (scene.as_pointer(), blo, bhi)
    changed = _cache["seen_gen"] != _cache["gen"] or _cache["soft"]
    if key == _cache["key"] and not changed:
        return _cache["counts"]
    now = _clock()
    if key == _cache["key"] and now - _cache["t"] < COUNTS_EVERY:
        if not bpy.app.background and not bpy.app.timers.is_registered(_redraw_counts):
            bpy.app.timers.register(_redraw_counts, first_interval=COUNTS_EVERY - (now - _cache["t"]) + 0.01)
        return _cache["counts"]
    if _cache["key"] is None or _cache["key"][0] != key[0] or _cache["seen_gen"] != _cache["gen"]:
        _cache["boxes"] = None                  # parts moved / added: new boxes
    elif _cache["soft"]:
        _cache["vis"] = {}                      # selection or hide: visibility asked again
    _cache["seen_gen"], _cache["soft"] = _cache["gen"], False
    _stats["counts_calls"] += 1
    try:
        _cache["counts"] = cut_counts_fast(scene, blo, bhi)
    except ReferenceError:                      # parts removed under the kept boxes
        _cache["boxes"] = None
        _cache["counts"] = cut_counts_fast(scene, blo, bhi)
    _cache["key"], _cache["t"] = key, now
    return _cache["counts"]


_EVENTS = (("depsgraph_update_post", _on_depsgraph),
           ("save_pre", suspend), ("save_post", _after_save), ("save_post_fail", _after_save),
           ("render_init", _render_begin), ("render_complete", _render_end), ("render_cancel", _render_end),
           ("undo_post", _after_undo), ("redo_post", _after_undo),
           ("load_pre", _on_load_pre), ("load_post", _on_load_post), ("load_post_fail", _on_load_post))


# ---------------------------------------------------------------------------
# Heads-up slider plate
# ---------------------------------------------------------------------------

W, BAR, ROW, PAD = 330.0, 22.0, 26.0, 8.0
H = BAR + 3 * ROW + PAD
AXIS_X0, AXIS_X1 = 8.0, 30.0           # axis letter button
TRACK_X0, TRACK_X1 = 36.0, W - 62.0    # slider track
TRACK_H = 18.0
STEP_W = 24.0                          # story buttons on the Z row: DOWN, UP
PILL_W, PILL_GAP = 46.0, 4.0
PILLS = ('EYE', 'RESET', 'SNAP', 'GROW', 'SHRINK')       # right to left (EYE took OFF's place, 0.11.25)
PILL_WIDTHS = {'GROW': 24.0, 'SHRINK': 24.0, 'EYE': 24.0}
ROW_BUTTONS = {0: ('EYE', 'STOP'), 1: ('SAVE', 'LOAD')}
STOP_STYLE = 'OCTAGON'                 # 'OCTAGON' (stop sign) or 'HAND' (0.11.26: the user picks)     # left, right: above the Z row's story steps
PILL_ICONS = {'EYE'}
PILL_LABELS = {'GROW': "+", 'SHRINK': "\u2212"}
HANDLE_GRAB = 8.0                      # px either side of a handle that grabs it

COL_PLATE = dpad.COL_PLATE
COL_BAR = dpad.COL_BAR
COL_TRACK = (0.20, 0.21, 0.23, 1.0)
COL_BTN = dpad.COL_CROSS
COL_BTN_HI = dpad.COL_CROSS_HI
COL_LIT = (0.28, 0.45, 0.70, 1.0)
COL_OFF_AXIS = (0.45, 0.46, 0.5, 1.0)


class SlabPad:
    """The plate: three two-handle sliders. Coordinates are region pixels;
    layout values are pixels at UI scale 1 from the plate's lower-left."""

    def __init__(self):
        self.pos = None          # dragged spot, or None = default (bottom centre)
        self.last = None         # (x, y, scale) of the last draw
        self.hover = None
        self.hover_since = 0.0   # time.monotonic() when the hover last changed (tooltips wait on it)
        self.tip_rect = {}       # tooltip key -> (x0, y0, x1, y1) of that button in the last draw
        self.drag = None         # ('PLATE', dx, dy) | ('LO'|'HI'|'BAND', axis, grab)
        self.folded = False      # Fold Tray Away: only the top bar (and readout) drawn

    def height(self):
        return BAR if self.folded else H

    def origin(self, bounds, scale, avoid=(), extra=0.0):
        """Where the plate goes: the dragged spot or bottom center, inside
        bounds, and moved up (else left) off the other tools' heads-up
        widgets in `avoid` [(x0, y0, x1, y1)]. `extra` = readout height."""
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

    # layout ------------------------------------------------------------------
    @staticmethod
    def row_y(i):
        """Center of axis row i (0 = X, top) in plate units."""
        return H - BAR - ROW * (i + 0.5) - PAD / 2

    @staticmethod
    def pills():
        out, x1 = [], W - 6
        for key in PILLS:
            w = PILL_WIDTHS.get(key, PILL_W)
            out.append((key, x1 - w, x1))
            x1 -= w + PILL_GAP
        return out

    @staticmethod
    def row_buttons(i):
        """[(key, x0, x1)] of the icon buttons right of row i's track (X: Eye, Stop; Y: Save, Load)."""
        keys = ROW_BUTTONS.get(i)
        if not keys:
            return []
        x1 = W - 6
        return [(keys[0], x1 - 2 * STEP_W - 4, x1 - STEP_W - 4), (keys[1], x1 - STEP_W, x1)]

    @staticmethod
    def steps():
        """[(direction, x0, x1)] of the story buttons on the Z row."""
        x1 = W - 6
        return [(1, x1 - STEP_W, x1), (-1, x1 - 2 * STEP_W - 4, x1 - STEP_W - 4)]

    @staticmethod
    def frac_of(s, axis, v):
        a, b = s.range_lo[axis], s.range_hi[axis]
        return 0.0 if b - a <= 1e-9 else min(max((v - a) / (b - a), 0.0), 1.0)

    @staticmethod
    def value_at(s, axis, frac):
        a, b = s.range_lo[axis], s.range_hi[axis]
        return a + min(max(frac, 0.0), 1.0) * (b - a)

    def handle_px(self, s, axis):
        """Region x of the From and To handles on this axis's track."""
        x, _y, sc = self.last
        lo, hi = effective(s, axis)
        tx0, tx1 = x + TRACK_X0 * sc, x + TRACK_X1 * sc
        return tx0 + self.frac_of(s, axis, lo) * (tx1 - tx0), tx0 + self.frac_of(s, axis, hi) * (tx1 - tx0)

    def track_frac(self, mx):
        x, _y, sc = self.last
        return (mx - (x + TRACK_X0 * sc)) / max((TRACK_X1 - TRACK_X0) * sc, 1e-6)

    # hit testing -----------------------------------------------------------------
    def hit(self, mx, my):
        """('PILL', key) / ('AXIS', i) / ('TRACK', i) / ('STEP', dir) /
        ('BAR',) / ('PLATE',) under the mouse, or None outside the plate."""
        if self.last is None:
            return None
        x, y, sc = self.last
        u, v = (mx - x) / sc, (my - y) / sc
        h = self.height()
        if not (0 <= u <= W and 0 <= v <= h):
            return None
        if v >= h - BAR:
            v += H - h                    # folded: the bar sits at the bottom
            for key, p0, p1 in self.pills():
                if p0 <= u <= p1 and v >= H - BAR + 4:
                    return ('PILL', key)
            return ('BAR',)
        for i in range(3):
            cy = self.row_y(i)
            if abs(v - cy) > ROW / 2:
                continue
            if AXIS_X0 <= u <= AXIS_X1:
                return ('AXIS', i)
            if TRACK_X0 - HANDLE_GRAB <= u <= TRACK_X1 + HANDLE_GRAB and abs(v - cy) <= TRACK_H / 2 + 2:
                return ('TRACK', i)
            if i == 2:
                for d, s0, s1 in self.steps():
                    if s0 <= u <= s1 and abs(v - cy) <= TRACK_H / 2 + 2:
                        return ('STEP', d)
            for k, s0, s1 in self.row_buttons(i):
                if s0 <= u <= s1 and abs(v - cy) <= TRACK_H / 2 + 2:
                    return ('BTN', k)
        return ('PLATE',)

    def grab(self, s, axis, mx):
        """What a press on a track takes hold of: ('LO'|'HI'|'BAND', axis, grab)."""
        lo_px, hi_px = self.handle_px(s, axis)
        d_lo, d_hi = abs(mx - lo_px), abs(mx - hi_px)
        sc = self.last[2]
        if min(d_lo, d_hi) <= HANDLE_GRAB * sc:
            if abs(d_lo - d_hi) < 1e-6:          # handles together: pick by side
                return ('HI', axis, 0.0) if mx >= hi_px else ('LO', axis, 0.0)
            return ('LO', axis, 0.0) if d_lo < d_hi else ('HI', axis, 0.0)
        if lo_px < mx < hi_px and s.axes[axis]:
            return ('BAND', axis, self.track_frac(mx) - self.frac_of(s, axis, s.lo[axis]))
        return ('LO', axis, 0.0) if d_lo < d_hi else ('HI', axis, 0.0)

    def drag_to(self, s, mx):
        kind, axis, grab = self.drag
        if kind == 'BAND':
            width = s.hi[axis] - s.lo[axis]
            lo = self.value_at(s, axis, self.track_frac(mx) - grab)
            lo = min(max(lo, s.range_lo[axis]), s.range_hi[axis] - width)
            if axis == 2 and s.snap:
                lo = snap_storey(lo, s.storey_height)
            s.lo[axis], s.hi[axis] = lo, lo + width
        else:
            set_value(s, axis, 0 if kind == 'LO' else 1, self.value_at(s, axis, self.track_frac(mx)))

    # drawing ---------------------------------------------------------------------
    def draw_tip(self, s, bounds, sc):
        """The tooltip of the icon the mouse has rested on, drawn just above it."""
        key = tip_key(self.hover)
        if key is None or key not in self.tip_rect or time.monotonic() - self.hover_since < TIP_DELAY:
            return
        msg = TIPS[key]
        size = int(11 * sc)
        w = text_width(msg, size) + 14 * sc
        h = 20 * sc
        x0, y0, x1, y1 = self.tip_rect[key]
        bx = min(max((x0 + x1) / 2 - w / 2, bounds[0] + 4), max(bounds[2] - w - 4, bounds[0]))
        by = y1 + 6 * sc
        if by + h > bounds[3]:
            by = y0 - h - 6 * sc
        dpad._fill(dpad._rrect(bx - 1, by - 1, bx + w + 1, by + h + 1, 6 * sc), dpad.COL_EDGE)
        dpad._fill(dpad._rrect(bx, by, bx + w, by + h, 5 * sc), COL_PLATE)
        dpad._text(bx + 7 * sc, by + 6 * sc, msg, TEXT, size)

    def draw(self, s, bounds, scale, lines, avoid=()):
        x, y = self.origin(bounds, scale, avoid, (16 * len(lines) + 8) * scale)
        self.last = (x, y, scale)
        sc = scale
        h = self.height()
        X = lambda u: x + u * sc      # noqa: E731
        Y = lambda v: y + v * sc      # noqa: E731
        R = dpad._rrect
        F = dpad._fill
        T = dpad._text
        F(R(x - 2, y - 2, X(W) + 2, Y(h) + 2, 12 * sc), dpad.COL_EDGE)
        F(R(x, y, X(W), Y(h), 10 * sc), COL_PLATE)
        F(R(x, Y(h - BAR), X(W), Y(h), 8 * sc), COL_BAR)
        T(X(10), Y(h - BAR + 7), "THE CLEAVER", TEXT, int(11 * sc))
        tip_rects = self.tip_rect = {}
        for i in range(3):
            for j in range(2):
                F(dpad._circle(X(104 + i * 5), Y(h - BAR + 8 + j * 6), 1.3 * sc, 8), dpad.COL_DIM)
        for key, p0, p1 in self.pills():
            lit = (key == 'SNAP' and s.snap) or (key == 'EYE' and s.auto_fold)
            col = COL_LIT if lit else (COL_BTN_HI if self.hover == ('PILL', key) else COL_BTN)
            F(R(X(p0), Y(h - BAR + 4), X(p1), Y(h - 4), 7 * sc), col)
            if key in PILL_ICONS:
                tip_rects[key] = (X(p0), Y(h - BAR + 4), X(p1), Y(h - 4))
                draw_icon(key, X((p0 + p1) / 2), Y(h - BAR / 2), 0.85 * sc, col)
                continue
            big = key in PILL_LABELS
            T(X((p0 + p1) / 2), Y(h - BAR / 2), PILL_LABELS.get(key, key), TEXT, int((13 if big else 9) * sc),
              centre=True)

        for i in range(3 if not self.folded else 0):
            cy = Y(self.row_y(i))
            on = s.axes[i]
            colour = (*axis_colour(i), 1.0)
            # axis letter (click: on / off)
            hot = self.hover == ('AXIS', i)
            F(R(X(AXIS_X0), cy - 9 * sc, X(AXIS_X1), cy + 9 * sc, 4 * sc),
              colour if on else (COL_BTN_HI if hot else COL_BTN))
            T(X((AXIS_X0 + AXIS_X1) / 2), cy, AXES[i], TEXT if on else COL_OFF_AXIS, int(11 * sc), centre=True)
            # track, band, handles
            tx0, tx1 = X(TRACK_X0), X(TRACK_X1)
            F(R(tx0, cy - TRACK_H / 2 * sc, tx1, cy + TRACK_H / 2 * sc, 4 * sc), COL_TRACK)
            lo_px, hi_px = self.handle_px(s, i)
            if on:
                F(R(lo_px, cy - TRACK_H / 2 * sc, max(hi_px, lo_px + 1), cy + TRACK_H / 2 * sc, 3 * sc),
                  (*axis_colour(i), 0.45))
                for hx in (lo_px, hi_px):
                    F(R(hx - 3 * sc, cy - 10 * sc, hx + 3 * sc, cy + 10 * sc, 2 * sc), (1, 1, 1, 0.9))
                    F(R(hx - 2 * sc, cy - 9 * sc, hx + 2 * sc, cy + 9 * sc, 1.5 * sc), colour)
            lo, hi = effective(s, i)
            label = f"{_m(lo)} → {_m(hi)} m" if on else "not cut"
            if on and i == 2:
                n = storey_of(lo, hi, s.storey_height)
                if n is not None:
                    label = f"story {n + 1}  ({_m(lo + STOREY_DROP)} → {_m(hi + STOREY_DROP)} m)"
            T((tx0 + tx1) / 2, cy, label, TEXT if on else COL_OFF_AXIS, int(10 * sc), centre=True)
            if i == 2:
                for d, s0, s1 in self.steps():
                    hot = self.hover == ('STEP', d)
                    F(R(X(s0), cy - 9 * sc, X(s1), cy + 9 * sc, 4 * sc), COL_BTN_HI if hot else COL_BTN)
                    F(dpad._arrow(X((s0 + s1) / 2), cy, 'UP' if d > 0 else 'DOWN', 5 * sc), dpad.COL_ARROW)
            for k, s0, s1 in self.row_buttons(i):
                lit = k == 'EYE' and s.auto_fold
                col = COL_LIT if lit else (COL_BTN_HI if self.hover == ('BTN', k) else COL_BTN)
                F(R(X(s0), cy - 9 * sc, X(s1), cy + 9 * sc, 4 * sc), col)
                draw_icon(k, X((s0 + s1) / 2), cy, sc, col)
                tip_rects[k] = (X(s0), cy - 9 * sc, X(s1), cy + 9 * sc)
        self.draw_tip(s, bounds, sc)
        # readout just above the plate
        ty = Y(h) + 8 * sc
        for msg, col in reversed(lines):
            T(x + 1, ty - 1, msg, (0, 0, 0, 0.8), int(11 * sc))
            T(x, ty, msg, col, int(11 * sc))
            ty += 16 * sc


ICON_COL = (0.92, 0.92, 0.94, 1.0)

TIPS = {'EYE': "Shy Mode: fold the tray away while the mouse is off it",
        'STOP': "Stop: switch the cut off",
        'SAVE': "Save: keep this cut and view angle in the .blend",
        'LOAD': "Load: pick a saved cut"}
TIP_DELAY = 0.5                         # seconds the mouse rests on an icon before its tip shows


def tip_key(hover):
    """The TIPS key for a hover value, or None."""
    if hover == ('PILL', 'EYE'):
        return 'EYE'
    if hover is not None and hover[0] == 'BTN' and hover[1] in TIPS:
        return hover[1]
    return None


def note_hover(hover):
    """Remember when the hover changed, and redraw once the tip is due."""
    _pad.hover = hover
    _pad.hover_since = time.monotonic()
    if tip_key(hover) is not None:
        def due():
            if _pad.hover == hover:
                redraw_all()
            return None
        bpy.app.timers.register(due, first_interval=TIP_DELAY + 0.05)


def _frame(x0, y0, x1, y1, t):
    """Outline of a rectangle, t thick, as triangles."""
    R = dpad._rect
    return R(x0, y0, x1, y0 + t) + R(x0, y1 - t, x1, y1) + R(x0, y0, x0 + t, y1) + R(x1 - t, y0, x1, y1)


def _lens(cx, cy, rx, ry, n=16):
    """Eye shape: two arcs meeting at the corners, as a triangle fan."""
    pts = []
    for i in range(n + 1):
        a = math.pi * i / n
        pts.append((cx - rx * math.cos(a), cy + ry * math.sin(a)))
    for i in range(1, n):
        a = math.pi * i / n
        pts.append((cx + rx * math.cos(a), cy - ry * math.sin(a)))
    return [p for i in range(len(pts)) for p in ((cx, cy), pts[i], pts[(i + 1) % len(pts)])]


def icon_tris(key, cx, cy, sc, bg):
    """[(tris, color)] for a 24 x 18 icon button's symbol, centered on (cx, cy)."""
    t = 1.4 * sc
    R = dpad._rect
    if key == 'EYE':
        return [(_lens(cx, cy, 7.5 * sc, 4.6 * sc), ICON_COL), (_lens(cx, cy, 6.0 * sc, 3.2 * sc), bg),
                (dpad._circle(cx, cy, 2.3 * sc, 14), ICON_COL)]
    if key == 'STOP':
        return stop_tris(cx, cy, sc, bg, STOP_STYLE)
    if key == 'SAVE':                 # floppy disk
        x0, y0, x1, y1 = cx - 5.5 * sc, cy - 5.5 * sc, cx + 5.5 * sc, cy + 5.5 * sc
        return [(_frame(x0, y0, x1, y1, t), ICON_COL),
                (R(cx - 3 * sc, y1 - 4 * sc, cx + 2.5 * sc, y1), ICON_COL),          # shutter
                (R(cx - 3.5 * sc, y0 + t, cx + 3.5 * sc, cy - 0.5 * sc), (*ICON_COL[:3], 0.6))]   # label
    if key == 'LOAD':                 # folder with an arrow coming out
        x0, y0, x1, y1 = cx - 6.5 * sc, cy - 5 * sc, cx + 6.5 * sc, cy + 3 * sc
        return [(_frame(x0, y0, x1, y1, t), ICON_COL),
                (R(x0, y1, x0 + 5 * sc, y1 + 2 * sc), ICON_COL),                     # tab
                (dpad._arrow(cx, cy - 0.5 * sc, 'UP', 3.2 * sc), ICON_COL)]
    return []


COL_STOP = (0.85, 0.22, 0.2, 1.0)


def _octagon(cx, cy, r):
    pts = [(cx + r * math.cos(math.radians(22.5 + 45 * i)), cy + r * math.sin(math.radians(22.5 + 45 * i)))
           for i in range(8)]
    return [p for i in range(8) for p in ((cx, cy), pts[i], pts[(i + 1) % 8])]


def stop_tris(cx, cy, sc, bg, style):
    """The Stop button's symbol: a red stop-sign octagon with a white bar, or a raised hand."""
    R = dpad._rect
    if style == 'HAND':
        out = [(dpad._rrect(cx - 4.2 * sc, cy - 6.0 * sc, cx + 3.6 * sc, cy + 0.8 * sc, 2.2 * sc), ICON_COL)]  # palm
        for i, (dx, top) in enumerate(((-3.4, 4.6), (-1.4, 6.2), (0.6, 6.0), (2.6, 4.8))):       # fingers
            out.append((dpad._rrect(cx + (dx - 0.8) * sc, cy - 1.0 * sc, cx + (dx + 0.8) * sc, cy + top * sc,
                                    0.8 * sc), ICON_COL))
        out.append((dpad._rrect(cx + 2.8 * sc, cy - 4.6 * sc, cx + 6.0 * sc, cy - 1.8 * sc, 1.2 * sc), ICON_COL))  # thumb
        return out
    return [(_octagon(cx, cy, 7.4 * sc), (1.0, 1.0, 1.0, 1.0)), (_octagon(cx, cy, 6.4 * sc), COL_STOP),
            (R(cx - 3.8 * sc, cy - 1.1 * sc, cx + 3.8 * sc, cy + 1.1 * sc), (1.0, 1.0, 1.0, 1.0))]


def draw_icon(key, cx, cy, sc, bg):
    for tris, col in icon_tris(key, cx, cy, sc, bg):
        dpad._fill(tris, col)


def _m(v):
    """Metres with two decimals, never "-0.00"."""
    return f"{0.0 if abs(v) < 0.005 else v:.2f}"



_pad = SlabPad()
_pad_area = {"ptr": 0, "region": 0}


def readout(context, s):
    if bbe_cutting(context.scene):
        return [("Base Builder Extended's slicer is cutting: turn it off (Slice off) to use The Cleaver", WARN)]
    away, sliced = counts(context.scene, s)
    if away or sliced:
        return [(f"{away} part{'s' if away != 1 else ''} cut away, {sliced} sliced  (all still exported)", TEXT)]
    return [("Nothing cut yet: drag a handle or a slider", TEXT)]


def _main_area(screen):
    """The 3D view the plate lives in: the largest one."""
    areas = [a for a in getattr(screen, "areas", ()) if a.type == 'VIEW_3D']
    return max(areas, key=lambda a: a.width * a.height) if areas else None


def _plate_region(area):
    """The window region the plate is drawn in (quad view: the top-right one)."""
    wins = [r for r in area.regions if r.type == 'WINDOW']
    return wins[-1] if wins else None


def _view_out_of_step(context, s):
    """True when this view isn't cut the way sync() would cut it (a shading
    change, a new view, another add-on touching the clip planes)."""
    view = context.region_data
    if view is None or view.use_box_clip:
        return False
    shaded = context.space_data.shading.type in {'MATERIAL', 'RENDERED'}
    if not cut_active(context.scene):
        return view.as_pointer() in _views
    if shaded:
        return view.as_pointer() in _views or context.scene not in _state["shaded"]
    rec = _views.get(view.as_pointer())
    return rec is None or not view.use_clip_planes or rec[3] != clip_planes(s.lo, s.hi, s.axes)


def draw_hud():
    context = bpy.context
    scene = getattr(context, "scene", None)
    s = _cleaver(scene)
    region, area = context.region, context.area
    if s is None or region is None or area is None or _state["suspended"]:
        return
    if (s.on or _views) and _view_out_of_step(context, s):
        queue_sync()
    elif not s.on and context.region_data is not None and context.region_data.use_clip_planes \
            and not context.region_data.use_box_clip and looks_ours(context.region_data.clip_planes):
        queue_sync()            # a stray cut left in this view: sync clears it
    if not s.on and _popup["kind"] is None:
        return
    main = _main_area(context.screen)
    if main is None or main.as_pointer() != area.as_pointer() or _plate_region(area) != region:
        return
    _pad_area["ptr"], _pad_area["region"] = area.as_pointer(), region.as_pointer()
    _pad_area["origin"] = (region.x, region.y)
    ui = max(context.preferences.system.ui_scale, 0.5)
    bounds = clear_bounds(context, region)
    lines = readout(context, s) if s.on else []
    if s.on:
        _pad.draw(s, bounds, ui, lines, obstacles(context, region))
    if _popup["kind"] is not None:
        draw_popup(s, bounds, ui, len(lines) if s.on else 0)


_fold = {"pending": False}


def fold_delay():
    """Seconds before the tray folds away after the mouse leaves it (add-on preferences)."""
    try:
        return max(0.0, float(bpy.context.preferences.addons[__package__].preferences.cleaver_fold_delay))
    except (KeyError, AttributeError, TypeError, ValueError):
        return 0.5


def _fold_now():
    if _fold["pending"]:
        _fold["pending"] = False
        s = _cleaver(getattr(bpy.context, "scene", None))
        if s is not None and s.auto_fold and _pad.drag is None:
            _pad.folded = True
            _pad.hover = None
            redraw_all()
    return None


def schedule_fold():
    if not _fold["pending"]:
        _fold["pending"] = True
        if not bpy.app.timers.is_registered(_fold_now):
            bpy.app.timers.register(_fold_now, first_interval=fold_delay())


def track_fold(s, over):
    """The mouse moved: over the tray it opens (and stays open); away from it,
    the tray folds after the delay. Only while Fold Tray Away is on."""
    if not s.auto_fold:
        if _pad.folded:
            _pad.folded = False
            redraw_all()
        _fold["pending"] = False
        return
    if over or _pad.drag is not None or _popup["kind"] is not None:      # a popup open keeps the tray open
        _fold["pending"] = False
        if _pad.folded:
            _pad.folded = False
            redraw_all()
    elif not _pad.folded:
        schedule_fold()


def _over_plate(context, event):
    """The plate part under the mouse in this region, or None."""
    if context.region is None or context.region.as_pointer() != _pad_area["region"]:
        return None
    return _pad.hit(event.mouse_region_x, event.mouse_region_y)


def _over_sous_chefs(context, event):
    """True when the press is on the Sous Chefs picker tray or pilot card. Those widgets
    sit on top of the view: a press on them is theirs, never a click through the cut
    (0.12.14: with a cut on, this pick ran first, re-selected the part seen behind the
    card, the pilot card vanished with the selection and the swap click was lost)."""
    try:
        from . import chefs_tray
        return chefs_tray._over_any(context, event) is not None
    except Exception:       # noqa: BLE001 no tray: nothing to protect
        return False


class ZK_OT_cleaver_input(bpy.types.Operator):
    """The Cleaver's slider plate: runs on every mouse move / click / wheel in
    a 3D view (key map, first in line) and lets everything through unless the
    mouse is over the plate. Nothing keeps running between events."""
    bl_idname = "view3d.zk_cleaver_input"
    bl_label = "The Cleaver Sliders"
    bl_options = {'INTERNAL', 'UNDO'}         # a click or a drag on the plate is one undo step

    @classmethod
    def poll(cls, context):
        s = _cleaver(getattr(context, "scene", None))
        return (s is not None and s.on and context.area is not None and context.area.type == 'VIEW_3D'
                and context.region is not None and context.region.type == 'WINDOW')

    def invoke(self, context, event):
        s = settings_of(context)
        key = _over_plate(context, event)
        if context.region.as_pointer() == _pad_area["region"]:
            was = _pad.folded
            track_fold(s, key is not None)
            if was and not _pad.folded:
                key = _over_plate(context, event)       # opened: what is under the mouse now
        hover = key if key is not None and key[0] in ('PILL', 'AXIS', 'STEP', 'BTN') else None
        if hover != _pad.hover:
            note_hover(hover)
            context.area.tag_redraw()
        if event.type == 'MOUSEMOVE' or key is None:
            return {'PASS_THROUGH'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            if key[0] in ('BAR', 'PILL') and key != ('PILL', 'EYE'):          # wheel over the top bar: grow / shrink
                grow(s, GROW_STEP if event.type == 'WHEELUPMOUSE' else -GROW_STEP)
                redraw_all()
                return {'FINISHED'}
            if key == ('TRACK', 2):
                press(context, s, ('STEP', 1 if event.type == 'WHEELUPMOUSE' else -1), 0)
                redraw_all()
                return {'FINISHED'}
            return {'PASS_THROUGH'}
        if event.type != 'LEFTMOUSE':
            return {'PASS_THROUGH'}
        mx, my = event.mouse_region_x, event.mouse_region_y
        if key[0] in ('BAR', 'PLATE'):
            x, y, _sc = _pad.last
            _pad.drag = ('PLATE', mx - x, my - y)
        elif key[0] == 'BTN' or key == ('PILL', 'EYE'):
            # icon buttons act when the mouse is RELEASED over them (0.11.26): Save / Load
            # opened on the press and the release then answered the popup
            _pad.drag = ('BUTTON', key)
        elif not press(context, s, key, mx):
            redraw_all()
            return {'FINISHED'}
        context.window_manager.modal_handler_add(self)
        redraw_all()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        s = _cleaver(context.scene)
        if _pad.drag is None or s is None or not s.on or event.type in {'ESC', 'RIGHTMOUSE', 'WINDOW_DEACTIVATE'}:
            return self._end(context)
        if _pad.drag[0] == 'BUTTON':
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                key = _pad.drag[1]
                over = _over_plate(context, event) == key
                _pad.drag = None
                if over:
                    press(context, s, key, event.mouse_region_x)
                redraw_all()
                return {'FINISHED'}
            return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE':
            mx, my = event.mouse_region_x, event.mouse_region_y
            if _pad.drag[0] == 'PLATE':
                _pad.pos = (mx - _pad.drag[1], my - _pad.drag[2])
            else:
                _pad.drag_to(s, mx)
            redraw_all()
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            return self._end(context)
        return {'RUNNING_MODAL'}

    def _end(self, context):
        _pad.drag = None
        redraw_all()
        return {'FINISHED'}

    def cancel(self, context):
        _pad.drag = None


def ray(scene, depsgraph, origin, direction, distance=None):
    """scene.ray_cast, counted (_stats["ray_casts"])."""
    _stats["ray_casts"] += 1
    if distance is None:
        return scene.ray_cast(depsgraph, origin, direction)
    return scene.ray_cast(depsgraph, origin, direction, distance=distance)


def ray_box(origin, direction, lo, hi):
    """(t_in, t_out) where the ray is inside the box, or None."""
    t0, t1 = 0.0, 1.7e38
    for i in range(3):
        o, d = origin[i], direction[i]
        if abs(d) < 1e-12:
            if o < lo[i] or o > hi[i]:
                return None
            continue
        a, b = (lo[i] - o) / d, (hi[i] - o) / d
        if a > b:
            a, b = b, a
        t0, t1 = max(t0, a), min(t1, b)
        if t0 > t1:
            return None
    return t0, t1


def _culls(obj, depsgraph, index):
    """The material on face `index` of obj hides back faces (Backface Culling)."""
    try:
        ev = obj.evaluated_get(depsgraph)
        mi = ev.data.polygons[index].material_index
        mat = ev.material_slots[mi].material if mi < len(ev.material_slots) else None
        return bool(mat is not None and getattr(mat, "use_backface_culling", False))
    except (AttributeError, IndexError, ReferenceError):
        return False


def _inside(loc, blo, bhi):
    return all(blo[i] - 1e-4 <= loc[i] <= bhi[i] + 1e-4 for i in range(3))


def pick_through(scene, depsgraph, origin, direction, blo, bhi, steps=256):
    """pick_through_hit's object (None = nothing there)."""
    return pick_through_hit(scene, depsgraph, origin, direction, blo, bhi, steps)[0]


def pick_through_hit(scene, depsgraph, origin, direction, blo, bhi, steps=256):
    """(object, world hit) a click sees with the cut on in Material Preview / Rendered:
    the first hit inside the kept box, skipping anything cut away (see-through)
    and back faces whose material culls them. None = nothing there.
    The ray starts where it enters the kept box and stops where it leaves it
    (2026-11-29: it used to start at the eye and cast once per cut-away part
    in front), so only culled back faces inside the box need another cast."""
    o = Vector(origin)
    d = Vector(direction).normalized()
    span = ray_box(o, d, [b - 1e-4 for b in blo], [b + 1e-4 for b in bhi])
    if span is None:
        return None, None
    start = max(span[0] - 2e-4, 0.0)
    o = o + d * start
    left = (span[1] - start) + 2e-4
    for _ in range(steps):
        hit, loc, normal, index, obj, _m = ray(scene, depsgraph, o, d, distance=left)
        if not hit:
            return None, None
        if _inside(loc, blo, bhi) and not (normal.dot(d) > 0 and _culls(obj, depsgraph, index)):
            return obj, loc
        step = (loc - o).dot(d) + 1e-3
        left -= step
        if left <= 0.0:
            return None, None
        o = o + d * step
    return None, None


def click_targets(scene, depsgraph, origin, direction, blo, bhi):
    """(target, name of the part Blender's own click picks) for a click through
    the cut. When the first hit is already inside the cut (and not a culled back
    face) it is the target: one cast. Otherwise pick_through: two."""
    d = Vector(direction).normalized()
    hit, loc, normal, index, obj, _m = ray(scene, depsgraph, Vector(origin), d)
    through = obj.name if hit and obj is not None else ""
    if not hit:
        return None, ""
    if _inside(loc, blo, bhi) and not (normal.dot(d) > 0 and _culls(obj, depsgraph, index)):
        return obj, through
    return pick_through(scene, depsgraph, origin, d, blo, bhi), through


def apply_pick(view_layer, target, extend, target_was_on, through=""):
    """Selection after a click through the cut. Blender's own select has run by
    now and can't see the cut: it picked `through`, the see-through part in
    front. Plain click: only `target` selected (none = nothing). Shift-click:
    `target` toggled from how it was before the click, `through` left out."""
    if not extend:
        for o in view_layer.objects:
            if o.select_get() and o != target:
                o.select_set(False)
        if target is not None:
            target.select_set(True)
        view_layer.objects.active = target
        return
    t = view_layer.objects.get(through) if through else None
    if t is not None and t != target:
        t.select_set(False)
    if target is not None:
        on = not target_was_on
        target.select_set(on)
        if on:
            view_layer.objects.active = target
        elif view_layer.objects.active == target:
            view_layer.objects.active = None
    elif t is not None and view_layer.objects.active == t:
        view_layer.objects.active = None


def project(persp, size, p):
    """Region pixel of world point p, or None behind the view."""
    v = persp @ Vector((p[0], p[1], p[2], 1.0))
    if v.w <= 1e-6:
        return None
    return ((v.x / v.w + 1.0) * size[0] / 2.0, (v.y / v.w + 1.0) * size[1] / 2.0)


def seen_in_rect(obj, rect, persp, size, blo, bhi):
    """Could the kept (visible) part of obj lie inside the screen rectangle?
    Its box clipped to the cut, projected: False when it is all cut away or
    its visible slice is outside the rectangle."""
    lo, hi = world_aabb(obj)
    klo = [max(lo[i], blo[i]) for i in range(3)]
    khi = [min(hi[i], bhi[i]) for i in range(3)]
    if any(klo[i] > khi[i] for i in range(3)):
        return False                                    # wholly cut away
    pts = [project(persp, size, (x, y, z)) for x in (klo[0], khi[0]) for y in (klo[1], khi[1])
           for z in (klo[2], khi[2])]
    if any(p is None for p in pts):
        return True             # partly behind the view (zoomed in): the corners can't tell, keep
    x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
    x1, y1 = max(p[0] for p in pts), max(p[1] for p in pts)
    return not (x1 < rect[0] or x0 > rect[2] or y1 < rect[1] or y0 > rect[3])


VERTS_MOST = 4096       # vertices of one mesh looked at by the box select's tests (a stride above this)
FULL_READ_MOST = 200000  # above this many vertices only every stride-th vertex is read, one by one


def mesh_points(me, cache=None):
    """Local vertex positions of mesh `me` (numpy n x 3), at most VERTS_MOST of
    them spread evenly (2026-11-29). cache (dict) keeps them for one box select:
    parts sharing a mesh read it once."""
    import numpy as np
    key = me.session_uid
    if cache is not None and key in cache:
        return cache[key]
    n = len(me.vertices)
    stride = max(1, -(-n // VERTS_MOST))
    if n > FULL_READ_MOST:
        vs = me.vertices
        co = np.array([tuple(vs[i].co) for i in range(0, n, stride)], dtype=np.float64).reshape(-1, 3)
    else:
        co = np.empty(n * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)[::stride]
    if cache is not None:
        cache[key] = co
    return co


AIM_IN = 0.05          # visibility rays aim this fraction from a vertex towards the part's kept middle


def _kept_points(obj, rect, persp, size, blo, bhi, cache=None, aim=0.0, depth=False):
    """Region pixels of obj's vertices that are inside the cut and land inside
    the screen rectangle (numpy array n x 2, maybe empty). Huge meshes are
    sampled (mesh_points). aim > 0: the pixels of points that far from each
    such vertex towards the middle of the kept vertices (a ray exactly through
    a corner can graze past the part, 2026-11-29)."""
    import numpy as np
    me = obj.data if obj.type == 'MESH' else None
    if me is None or not len(me.vertices):
        return np.empty((0, 2))
    co = mesh_points(me, cache)
    m = np.array(obj.matrix_world, dtype=np.float64)
    w = co @ m[:3, :3].T + m[:3, 3]
    inside = np.all((w >= np.array(blo) - 1e-4) & (w <= np.array(bhi) + 1e-4), axis=1)
    if not inside.any():
        return np.empty((0, 2))
    w = w[inside]
    p = np.array(persp, dtype=np.float64)

    def pixels(pts):
        h = np.c_[pts, np.ones(len(pts))] @ p.T
        front = h[:, 3] > 1e-6
        wv = np.where(front, h[:, 3], 1.0)
        return (h[:, 0] / wv + 1.0) * size[0] / 2.0, (h[:, 1] / wv + 1.0) * size[1] / 2.0, front

    x, y, front = pixels(w)
    ok = front & (x >= rect[0]) & (x <= rect[2]) & (y >= rect[1]) & (y <= rect[3])
    if depth:                   # (x, y, depth): depth = normalised device z, smaller = nearer
        h = np.c_[w[ok], np.ones(int(ok.sum()))] @ p.T
        return np.c_[x[ok], y[ok], h[:, 2] / h[:, 3]] if len(h) else np.empty((0, 3))
    if aim and ok.any():
        x, y, front2 = pixels(w + (w.mean(axis=0) - w) * aim)
        ok &= front2
    return np.c_[x[ok], y[ok]]


def seen_vertices(obj, rect, persp, size, blo, bhi):
    """Has obj a vertex inside the cut that lands inside the screen rectangle?"""
    return len(_kept_points(obj, rect, persp, size, blo, bhi)) > 0


def pixel_ray(inv, size, px, py):
    """(origin, direction) of the view ray through region pixel (px, py);
    inv = the inverted perspective matrix. None when it can't be made."""
    x, y = 2.0 * px / size[0] - 1.0, 2.0 * py / size[1] - 1.0
    near = inv @ Vector((x, y, -1.0, 1.0))
    far = inv @ Vector((x, y, 1.0, 1.0))
    if abs(near.w) < 1e-12 or abs(far.w) < 1e-12:
        return None
    a, b = near.xyz / near.w, far.xyz / far.w
    return a, b - a


VISIBLE_TRIES = 8       # vertices tried per part in the box select's visibility test (16 until 2026-11-29)
SAMPLE_MOST = 600       # sample rays over a box select's rectangle, at most


def visible_steps(scene, depsgraph, obj, rect, persp, size, blo, bhi, inv, tries, cache, result):
    """Generator behind visible_in_rect: one ray per step; result[0] = True when seen."""
    pts = _kept_points(obj, rect, persp, size, blo, bhi, cache, aim=AIM_IN)
    n = len(pts)
    if not n:
        return
    inv = inv if inv is not None else persp.inverted_safe()
    picks = range(n) if n <= tries else (int(i * (n - 1) / (tries - 1)) for i in range(tries))
    for i in picks:
        ray_ = pixel_ray(inv, size, float(pts[i][0]), float(pts[i][1]))
        if ray_ is None:
            continue
        if pick_through(scene, depsgraph, ray_[0], ray_[1], blo, bhi, steps=64) == obj:
            result[0] = True
            return
        yield


def visible_in_rect(scene, depsgraph, obj, rect, persp, size, blo, bhi, inv=None, tries=VISIBLE_TRIES,
                    cache=None):
    """Can obj actually be seen inside the rectangle with the cut on? Rays are
    cast through the pixels of some of its kept vertices (aimed a little into
    the part, AIM_IN); it is visible when one of them meets obj first (not a
    part in front of it, behind / below the floor you look at, 2026-11-25)."""
    result = [False]
    for _ in visible_steps(scene, depsgraph, obj, rect, persp, size, blo, bhi, inv, tries, cache, result):
        pass
    return result[0]


def sample_grid(rect, step=8.0, most=48, total=SAMPLE_MOST):
    """(nx, ny) sample points over the rectangle: one every `step` px, at most
    `most` per axis and `total` in all (2026-11-29: up to 48 x 48 = 2304 before)."""
    nx = max(2, min(most, int((rect[2] - rect[0]) / step) + 1))
    ny = max(2, min(most, int((rect[3] - rect[1]) / step) + 1))
    if nx * ny > total:
        f = math.sqrt(total / (nx * ny))
        nx, ny = max(2, int(nx * f)), max(2, int(ny * f))
    return nx, ny


def ndc_depth(persp, p):
    v = persp @ Vector((p[0], p[1], p[2], 1.0))
    return v.z / v.w if abs(v.w) > 1e-12 else math.inf


def sample_rect_steps(scene, depsgraph, rect, persp, size, blo, bhi, seen, step=8.0, most=48, hits=None):
    """Generator behind sample_rect: adds names to `seen`, yields after each ray.
    hits (a list): gets (px, py, depth of what the ray met, inf = nothing)."""
    inv = persp.inverted_safe()
    nx, ny = sample_grid(rect, step, most)
    for i in range(nx):
        for j in range(ny):
            px = rect[0] + (rect[2] - rect[0]) * i / (nx - 1)
            py = rect[1] + (rect[3] - rect[1]) * j / (ny - 1)
            ray_ = pixel_ray(inv, size, px, py)
            if ray_ is not None:
                hit, loc = pick_through_hit(scene, depsgraph, ray_[0], ray_[1], blo, bhi, steps=64)
                if hit is not None:
                    seen.add(hit.name)
                if hits is not None:
                    hits.append((px, py, ndc_depth(persp, loc) if hit is not None else math.inf))
            yield


def sample_rect(scene, depsgraph, rect, persp, size, blo, bhi, step=8.0, most=48):
    """Names of the parts a click would see (pick_through) on a grid of
    points over the rectangle: what the box really shows with the cut.
    Rays come from the view's own matrix (perspective or orthographic)."""
    seen = set()
    for _ in sample_rect_steps(scene, depsgraph, rect, persp, size, blo, bhi, seen, step, most):
        pass
    return seen


HIDDEN_SAMPLES = 4      # sample rays over a part's footprint that must all meet something in front of it


def covered(pts, hits):
    """True when the sample rays say the part is hidden: at least
    HIDDEN_SAMPLES of them fall inside the screen box of its kept vertices
    (pts: x, y, depth) and every one of those met something nearer than its
    nearest kept vertex. A part seen only through gaps narrower than the
    sample spacing can be dropped this way; anything less certain is left to
    visible_steps' rays (2026-11-29: hidden parts cost 8 casts each before)."""
    import numpy as np
    if hits is None or not len(hits) or not len(pts):
        return False
    x0, y0 = pts[:, 0].min(), pts[:, 1].min()
    x1, y1 = pts[:, 0].max(), pts[:, 1].max()
    inside = (hits[:, 0] >= x0) & (hits[:, 0] <= x1) & (hits[:, 1] >= y0) & (hits[:, 1] <= y1)
    if int(inside.sum()) < HIDDEN_SAMPLES:
        return False
    return bool(np.all(hits[inside, 2] < pts[:, 2].min() - 1e-7))


def drop_steps(view_layer, before, rect, persp, size, blo, bhi, sampled, scene, out, hits=None):
    """Generator behind filter_selection: appends to `out` the newly selected
    parts that can't be seen in the rectangle; yields after each part.
    Changes nothing itself. hits: the sample rays (sample_rect_steps) as an
    n x 3 array, for the quick hidden test (covered)."""
    import numpy as np
    inv = persp.inverted_safe()
    depsgraph = view_layer.depsgraph if scene is not None else None
    cache = {}
    if hits is not None and not isinstance(hits, np.ndarray):
        hits = np.array(hits, dtype=np.float64).reshape(-1, 3)
    for o in list(view_layer.objects):
        if not (o.select_get() and o.name not in before and o.type == 'MESH' and o.name not in sampled):
            continue
        if not seen_in_rect(o, rect, persp, size, blo, bhi):
            keep = False
        elif scene is None:
            keep = len(_kept_points(o, rect, persp, size, blo, bhi, cache)) > 0
        elif covered(_kept_points(o, rect, persp, size, blo, bhi, cache, depth=True), hits):
            keep = False
            _stats["covered"] += 1
        else:
            result = [False]
            yield from visible_steps(scene, depsgraph, o, rect, persp, size, blo, bhi, inv, VISIBLE_TRIES,
                                     cache, result)
            keep = result[0]
        if not keep:
            out.append(o.name)
        yield


def apply_drops(view_layer, names):
    """Deselect the parts named; the active part moves to a selected one. True when any."""
    dropped = False
    by_name = {o.name: o for o in view_layer.objects} if names else {}    # (get() by name is a slow walk)
    for name in names:
        o = by_name.get(name)
        if o is not None and o.select_get():
            o.select_set(False)
            dropped = True
    if dropped and view_layer.objects.active is not None and not view_layer.objects.active.select_get():
        view_layer.objects.active = next((o for o in view_layer.objects if o.select_get()), None)
    return dropped


def filter_selection(view_layer, before, rect, persp, size, blo, bhi, sampled=None, scene=None):
    """After a box / lasso / circle select with the cut on in Material Preview:
    drop the newly selected parts that can't be seen in the rectangle. A part
    stays when a sample ray over the rectangle sees it (sampled), or when a ray
    through one of its kept vertices in the rectangle meets it first (small
    parts between the sample points). Parts hidden behind / below what you
    look at are dropped (0.11.23). Without a scene (no ray casts) a kept vertex
    in the rectangle is enough. Returns True when something was dropped."""
    out = []
    for _ in drop_steps(view_layer, before, rect, persp, size, blo, bhi, sampled or set(), scene, out):
        pass
    return apply_drops(view_layer, out)


SELECT_OPS = {"VIEW3D_OT_select", "VIEW3D_OT_select_box", "VIEW3D_OT_select_lasso", "VIEW3D_OT_select_circle"}
_press = {}         # the last press over a cut Material Preview view, until Blender's select has run


def _last_op(wm):
    ops = wm.operators
    return ops[-1] if len(ops) else None


def selected_rect(layer, p):
    """Screen rectangle round the parts a circle select added (Blender keeps
    only the last circle of a stroke, 2026-11-29): their boxes clipped to the
    cut, projected; the whole view when one reaches behind the eye."""
    w, h = p["size"]
    blo, bhi = p["slab"]
    xs, ys = [], []
    for o in layer.objects:
        if not (o.select_get() and o.name not in p["before"] and o.type == 'MESH'):
            continue
        lo, hi = world_aabb(o)
        klo = [max(lo[i], blo[i]) for i in range(3)]
        khi = [min(hi[i], bhi[i]) for i in range(3)]
        if any(klo[i] > khi[i] for i in range(3)):
            continue
        for x in (klo[0], khi[0]):
            for y in (klo[1], khi[1]):
                for z in (klo[2], khi[2]):
                    q = project(p["persp"], p["size"], (x, y, z))
                    if q is None:
                        return (0.0, 0.0, float(w), float(h))
                    xs.append(q[0])
                    ys.append(q[1])
    if not xs:
        return (0.0, 0.0, float(w), float(h))     # all cut away: every one is dropped
    return (max(0.0, min(xs)), max(0.0, min(ys)), min(float(w), max(xs)), min(float(h), max(ys)))


def select_rect(op):
    """(x0, y0, x1, y1) region rectangle of a finished box / lasso / circle select."""
    p = op.properties
    if op.bl_idname == "VIEW3D_OT_select_box":
        return (min(p.xmin, p.xmax), min(p.ymin, p.ymax), max(p.xmin, p.xmax), max(p.ymin, p.ymax))
    if op.bl_idname == "VIEW3D_OT_select_circle":
        return (p.x - p.radius, p.y - p.radius, p.x + p.radius, p.y + p.radius)
    pts = [tuple(item.loc) for item in getattr(p, "path", [])]
    if not pts:
        return None
    return (min(x for x, _y in pts), min(y for _x, y in pts), max(x for x, _y in pts), max(y for _x, y in pts))


def correct_selection_steps(scene, layer, p, op):
    """Generator: corrects the selection Blender's select operator `op` just
    made, from the press `p`. Yields between small pieces of work (box / lasso /
    circle: one sample ray or one part each) and changes the selection only at
    the end, all at once; its return value (StopIteration.value) is True when
    something changed (2026-11-29: one blocking call before)."""
    if op.bl_idname == "VIEW3D_OT_select":
        if p["target"] and p["target"] == p["through"]:
            return False                    # nothing cut in front: Blender's own select is right
        apply_pick(layer, layer.objects.get(p["target"]) if p["target"] else None, p["extend"],
                   p["target_was_on"], p["through"])
        return True
    rect = selected_rect(layer, p) if op.bl_idname == "VIEW3D_OT_select_circle" else select_rect(op)
    if rect is None:
        return False
    sampled, hits = set(), []
    try:
        yield from sample_rect_steps(scene, layer.depsgraph, rect, p["persp"], p["size"], *p["slab"], sampled,
                                     hits=hits)
    except Exception as e:                  # noqa: BLE001 fall back to the vertex test alone
        print("Ziggy's Kitchen: The Cleaver box sampling:", e)
    out = []
    yield from drop_steps(layer, p["before"], rect, p["persp"], p["size"], *p["slab"], sampled, scene, out,
                          hits=hits)
    return apply_drops(layer, out)


def run_steps(steps):
    """Run a correct_selection_steps generator to the end; its result."""
    while True:
        try:
            next(steps)
        except StopIteration as e:
            return bool(e.value)


def correct_selection(scene, layer, p, op):
    """Correct the selection Blender's select operator `op` just made, from the
    press `p`, in one go. True when something changed."""
    return run_steps(correct_selection_steps(scene, layer, p, op))


SLICE = 0.012           # s of selection correction per timer tick: the UI never freezes for long (8 ms until 0.12.2)
_job = {}               # the box select correction under way: steps, op pointer, scene name
_perf = time.perf_counter


def _job_alive(wm, scene, win):
    """False when the correction under way must stop without changing anything:
    a new press, another operator since, the scene / window gone or switched."""
    last = _last_op(wm)
    return (not _press and (last.as_pointer() if last is not None else 0) == _job["op"]
            and scene is not None and win is not None and win.scene == scene)


def run_job(wm=None):
    """One slice (about SLICE seconds) of the correction under way. Returns the
    timer interval: 0.0 = more to do, None = finished or given up."""
    wm = wm or bpy.context.window_manager
    scene = bpy.data.scenes.get(_job["scene"])
    win = next((w for w in wm.windows if w.scene == scene), None) if scene is not None else None
    if not _job_alive(wm, scene, win):
        _job.clear()
        return None
    t0 = _perf()
    try:
        while True:
            next(_job["steps"])
            if _perf() - t0 >= SLICE:
                _job["slices"] = _job.get("slices", 0) + 1
                return 0.0
    except StopIteration as e:
        changed = bool(e.value)
    except Exception as e:                  # noqa: BLE001 never break selecting
        print("Ziggy's Kitchen: The Cleaver could not correct the selection:", e)
        changed = False
    _job.clear()
    if changed:
        try:
            with bpy.context.temp_override(window=win):
                bpy.ops.ed.undo_push(message="Select (The Cleaver)")
        except (RuntimeError, TypeError):
            pass
        redraw_all()
    return None


def after_select():
    """Timer started by a press: waits (up to 10 s) for Blender's own select to
    finish (a new entry in the window manager's operator list), then corrects
    it: a click selects what is seen inside the cut; a box / lasso / circle
    select drops parts that are only there in their cut-away (see-through)
    part, worked through in slices of SLICE seconds (run_job). Anything else
    (a move, orbiting) is left alone."""
    wm = bpy.context.window_manager
    if _job:
        nxt = run_job(wm)
        if nxt is not None or not _press:
            return nxt
        # given up for a new press: wait for that one's select below
    p = dict(_press)
    if not p:
        return None
    last = _last_op(wm)
    if (last.as_pointer() if last is not None else 0) == p["last"]:
        if time.monotonic() - p["t"] > 10.0:
            _press.clear()
            return None
        return 0.05
    _press.clear()
    if last.bl_idname not in SELECT_OPS:
        return None
    scene = bpy.data.scenes.get(p["scene"])
    win = next((w for w in wm.windows if w.scene == scene), None)
    if scene is None or win is None:
        return None
    _job.update(steps=correct_selection_steps(scene, win.view_layer, p, last), op=last.as_pointer(),
                scene=scene.name)
    return run_job(wm)


class ZK_OT_cleaver_pick(bpy.types.Operator):
    """Select through the cut in Material Preview / Rendered: the parts cut
    away there are only see-through, and Blender's own select still lands on
    them. On the press it only notes what is under the mouse and lets the
    press go on (it never holds the mouse: 0.11.18 / 0.11.19 started a modal
    with RUNNING_MODAL | PASS_THROUGH, which Blender treats as 'handled', so
    no select worked at all); after_select corrects Blender's select."""
    bl_idname = "view3d.zk_cleaver_pick"
    bl_label = "Select Inside The Cleaver's Cut"
    bl_options = {'INTERNAL'}

    extend: BoolProperty(default=False, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        scene = getattr(context, "scene", None)
        space = getattr(context, "space_data", None)
        return (context.mode == 'OBJECT' and context.area is not None and context.area.type == 'VIEW_3D'
                and context.region is not None and context.region.type == 'WINDOW'
                and scene is not None and cut_active(scene)
                and getattr(getattr(space, "shading", None), "type", "") in {'MATERIAL', 'RENDERED'})

    def invoke(self, context, event):
        from bpy_extras import view3d_utils
        if _over_plate(context, event) is not None or _over_sous_chefs(context, event):
            return {'PASS_THROUGH'}
        region, view = context.region, context.region_data
        xy = (event.mouse_region_x, event.mouse_region_y)
        origin = view3d_utils.region_2d_to_origin_3d(region, view, xy)
        direction = view3d_utils.region_2d_to_vector_3d(region, view, xy)
        s = settings_of(context)
        blo, bhi = slab_box(s.lo, s.hi, s.axes)
        graph = context.evaluated_depsgraph_get()
        target, through = click_targets(context.scene, graph, origin, direction, blo, bhi)
        if target is not None and (target.hide_select or not target.visible_get(view_layer=context.view_layer)):
            target = None
        extend = self.extend or event.shift
        tool = context.workspace.tools.from_space_view3d_mode(context.mode)
        if tool is not None and tool.idname == "builtin.select":
            # Tweak selects on the press, before this runs: correct it now, so a drag
            # right away moves the part that is seen, not the see-through one in front
            if target is None or target.name != through:
                apply_pick(context.view_layer, target, extend,
                           bool(target is not None and target.select_get() and target.name != through), through)
            return {'PASS_THROUGH'}
        last = _last_op(context.window_manager)
        _press.clear()
        _press.update(
            t=time.monotonic(), last=last.as_pointer() if last is not None else 0, scene=context.scene.name,
            target=target.name if target is not None else "", through=through, extend=extend,
            target_was_on=bool(target is not None and target.select_get() and target.name != through),
            before={o.name for o in context.selected_objects}, persp=view.perspective_matrix.copy(),
            size=(region.width, region.height), slab=(blo, bhi))
        if not bpy.app.timers.is_registered(after_select):
            bpy.app.timers.register(after_select, first_interval=0.05)
        return {'PASS_THROUGH'}            # the press goes on to Blender's select / box select / tools


def clear_bounds(context, region, area=None):
    """(x0, y0, x1, y1) of the view not under the toolbar, sidebar or headers."""
    x0, y0, x1, y1 = 0.0, 0.0, float(region.width), float(region.height)
    area = area or getattr(context, "area", None)
    if area is None or not context.preferences.system.use_region_overlap:
        return x0, y0, x1, y1
    for r in area.regions:
        if r.width <= 1 or r.height <= 1:
            continue
        if r.type == 'TOOLS' and r.x <= region.x + 2:
            x0 = max(x0, r.x + r.width - region.x)
        elif r.type == 'UI' and r.x + r.width >= region.x + region.width - 2:
            x1 = min(x1, r.x - region.x)
        elif r.type in {'HEADER', 'TOOL_HEADER'} and r.y >= region.y + region.height / 2:
            y1 = min(y1, r.y - region.y)
        elif r.type in {'HEADER', 'TOOL_HEADER'}:
            y0 = max(y0, r.y + r.height - region.y)
    return x0, y0, x1, y1


def obstacles(context, region):
    """[(x0, y0, x1, y1)] of the other Ziggy's Kitchen heads-up widgets in
    this region right now: The Pass's Order Up!, The Broom's Sweep, the
    Kitchen Window D-pad. (Other add-ons' drawings can't be seen from
    Python; drag the plate off them.)"""
    out = []
    for name in ("the_pass", "broom"):
        try:
            mod = core.TOOLS.get(name)
            if mod is not None and mod.show_button(context):
                x, y, w, h = mod.button_rect(context, region)
                out.append((x, y, x + w, y + h))
        except Exception:       # noqa: BLE001 a tool that can't say just isn't avoided
            pass
    try:
        kw = core.TOOLS.get("corvette_camera")
        if kw is not None and kw.is_open(context) and kw._settings(context).show_dpad and kw._pad.last:
            x, y, sc = kw._pad.last
            out.append((x, y, x + dpad.W * sc, y + kw._pad.height * sc))
    except Exception:           # noqa: BLE001
        pass
    return out


def plane_alphas(opacity):
    """(fill, outline) alpha of the cut planes for the Plane Opacity slider:
    0 = outline only (faint), 1 = solid planes."""
    opacity = min(max(opacity, 0.0), 1.0)
    return opacity, min(1.0, 0.35 + opacity)


def draw_planes():
    context = bpy.context
    scene = getattr(context, "scene", None)
    s = getattr(getattr(scene, "ziggys_kitchen", None), "cleaver", None)
    if s is None or not s.on or not s.show_planes or not cut_active(scene):
        return
    lo, hi = visible_box(s)
    fill, edge = plane_alphas(s.plane_opacity)
    for i in range(3):
        if not s.axes[i]:
            continue
        j, k = (i + 1) % 3, (i + 2) % 3
        for v in (s.lo[i], s.hi[i]):
            if not (s.range_lo[i] + 1e-4 < v < s.range_hi[i] - 1e-4):
                continue          # not cutting anything on this side
            quad = []
            for a, b in ((lo[j], lo[k]), (hi[j], lo[k]), (hi[j], hi[k]), (lo[j], hi[k])):
                p = [0.0, 0.0, 0.0]
                p[i], p[j], p[k] = v, a, b
                quad.append(tuple(p))
            core.draw_tris([quad[0], quad[1], quad[2], quad[0], quad[2], quad[3]],
                           (*axis_colour(i), fill), depth=False)
            core.draw_lines([quad[0], quad[1], quad[1], quad[2], quad[2], quad[3], quad[3], quad[0]],
                            (*axis_colour(i), edge), width=2.0, depth=False)


def press(context, s, key, mx):
    """A click on the plate. Returns True when it starts a drag."""
    kind = key[0]
    if kind == 'BTN' or (kind == 'PILL' and key[1] == 'EYE'):
        if key[1] == 'EYE':
            s.auto_fold = not s.auto_fold
        elif key[1] == 'STOP':
            s.on = False
            sync()                      # at once, not on the next redraw
            redraw_all()
        elif key[1] == 'SAVE':
            open_popup(context, 'NAME', mode='SAVE')
        elif key[1] == 'LOAD':
            open_popup(context, 'LIST')
        return False
    if kind == 'PILL':
        if key[1] == 'RESET':
            reset(s, context.scene)
        elif key[1] == 'SNAP':
            s.snap = not s.snap
        elif key[1] in ('GROW', 'SHRINK'):
            grow(s, GROW_STEP if key[1] == 'GROW' else -GROW_STEP)
    elif kind == 'AXIS':
        s.axes[key[1]] = not s.axes[key[1]]
    elif kind == 'STEP':
        lo, hi = storey_step(*effective(s, 2), s.range_lo[2], s.range_hi[2], s.storey_height, key[1])
        s.lo[2], s.hi[2] = lo, hi
        s.axes[2] = True
    elif kind == 'TRACK':
        _pad.drag = _pad.grab(s, key[1], mx)
        _pad.drag_to(s, mx)
        return True
    return False


# ---------------------------------------------------------------------------
# Viewport handles (gizmos on the cut planes)
# ---------------------------------------------------------------------------

def _arrow_matrix(axis, side, centre):
    """Arrow along +axis (To) or -axis (From), based where the axis is 0."""
    rot = {(0, 1): Matrix.Rotation(math.pi / 2, 4, 'Y'), (0, 0): Matrix.Rotation(-math.pi / 2, 4, 'Y'),
           (1, 1): Matrix.Rotation(-math.pi / 2, 4, 'X'), (1, 0): Matrix.Rotation(math.pi / 2, 4, 'X'),
           (2, 1): Matrix.Identity(4), (2, 0): Matrix.Rotation(math.pi, 4, 'X')}[(axis, side)]
    base = list(centre)
    base[axis] = 0.0
    return Matrix.Translation(Vector(base)) @ rot


def gizmo_get(axis, side):
    s = settings_of(bpy.context)
    lo, hi = effective(s, axis)
    return hi if side == 1 else -lo


_gizmo_undo = {"pending": False}


def gizmo_set(axis, side, value):
    s = settings_of(bpy.context)
    set_value(s, axis, side, value if side == 1 else -value)
    _gizmo_undo["pending"] = True          # one undo step when the drag ends (draw_prepare)


def _push_undo(message="The Cleaver"):
    wm = bpy.context.window_manager
    win = wm.windows[0] if wm.windows else None
    if win is None:
        return None
    try:
        with bpy.context.temp_override(window=win):
            bpy.ops.ed.undo_push(message=message)
    except RuntimeError as e:
        print("Ziggy's Kitchen: The Cleaver undo step:", e)
    return None


class ZK_GGT_cleaver(bpy.types.GizmoGroup):
    bl_idname = "ZK_GGT_cleaver"
    bl_label = "The Cleaver Handles"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'3D', 'PERSISTENT', 'SHOW_MODAL_ALL'}

    @classmethod
    def poll(cls, context):
        return cut_active(context.scene)

    def setup(self, context):
        self.handles = []
        for axis in range(3):
            for side in (0, 1):
                gz = self.gizmos.new("GIZMO_GT_arrow_3d")
                gz.target_set_handler("offset", get=lambda a=axis, sd=side: gizmo_get(a, sd),
                                      set=lambda v, a=axis, sd=side: gizmo_set(a, sd, v))
                gz.draw_style = 'BOX'
                gz.length = 0.6
                gz.alpha = 0.75
                gz.alpha_highlight = 1.0
                gz.scale_basis = 1.2
                self.handles.append((gz, axis, side))

    def draw_prepare(self, context):
        if _gizmo_undo["pending"] and not any(gz.is_modal for gz, _a, _s in self.handles):
            _gizmo_undo["pending"] = False          # a handle drag just ended: make it one undo step
            bpy.app.timers.register(lambda: _push_undo("The Cleaver handle"), first_interval=0.0)
        s = settings_of(context)
        lo, hi = visible_box(s)
        centre = [(a + b) / 2 for a, b in zip(lo, hi)]
        for gz, axis, side in self.handles:
            gz.matrix_basis = _arrow_matrix(axis, side, centre)
            col = axis_colour(axis)           # theme colours, followed live
            gz.color = col
            gz.color_highlight = tuple(min(1.0, c * 1.25 + 0.1) for c in col)


# ---------------------------------------------------------------------------
# Operators and panel
# ---------------------------------------------------------------------------

class ZK_OT_cleaver_selection(bpy.types.Operator):
    """Cut to a box round the selected parts, 3 m bigger on every side, turn the cut on and zoom in to it"""
    bl_idname = "object.zk_cleaver_selection"
    bl_label = "Cut to Selection"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects)

    def execute(self, context):
        s = settings_of(context)
        if not s.ranged:
            reset(s, context.scene)
        if not cut_to(s, context.selected_objects):
            self.report({'WARNING'}, "No visible mesh parts selected")
            return {'CANCELLED'}
        s.on = True
        space = context.space_data if getattr(context.space_data, "type", "") == 'VIEW_3D' else None
        if space is not None and space.region_3d is not None:
            frame_box(space.region_3d, *visible_box(s), lens=space.lens)       # zoom in to the cut
        return {'FINISHED'}


class ZK_OT_cleaver_grow(bpy.types.Operator):
    """Make the cut bigger or smaller on every side, from its center"""
    bl_idname = "object.zk_cleaver_grow"
    bl_label = "Grow / Shrink Cut"
    bl_options = {'REGISTER', 'UNDO'}

    step: FloatProperty(name="Step", default=GROW_STEP, subtype='DISTANCE', unit='LENGTH')

    @classmethod
    def description(cls, context, props):
        return ("Make the cut bigger on every side" if props.step > 0 else "Make the cut smaller on every side") + \
            f" ({abs(props.step):g} m)"

    def execute(self, context):
        grow(settings_of(context), self.step)
        return {'FINISHED'}


class ZK_OT_cleaver_reset(bpy.types.Operator):
    """Nothing cut; the sliders span every visible part again"""
    bl_idname = "object.zk_cleaver_reset"
    bl_label = "Reset"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        reset(settings_of(context), context.scene)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Saved cuts (0.11.25)
# ---------------------------------------------------------------------------

def _view_of(context):
    """(space, region_3d) of the 3D view the operator runs in, else the window's largest."""
    space = context.space_data if getattr(context.space_data, "type", "") == 'VIEW_3D' else None
    if space is None:
        area = _main_area(getattr(context, "screen", None))
        space = area.spaces.active if area is not None else None
    rv3d = getattr(space, "region_3d", None) if space is not None else None
    return space, rv3d


def default_cut_name(s):
    """'Story 3' when Z is snapped to one story, else 'Cut N'; never a name already used."""
    base = None
    if s.axes[2] and s.snap:
        n = storey_of(s.lo[2], s.hi[2], s.storey_height)
        if n is not None:
            base = f"Story {n + 1}"
    used = {c.name for c in s.cuts}
    if base is None:
        n = len(s.cuts) + 1
        while f"Cut {n}" in used:
            n += 1
        return f"Cut {n}"
    name, k = base, 2
    while name in used:
        name, k = f"{base} ({k})", k + 1
    return name


def store_cut(cut, s, space=None, rv3d=None):
    cut.lo, cut.hi = tuple(s.lo), tuple(s.hi)
    cut.range_lo, cut.range_hi = tuple(s.range_lo), tuple(s.range_hi)
    cut.axes, cut.snap = tuple(s.axes), s.snap
    cut.has_view = rv3d is not None
    if rv3d is not None:
        cut.view_location = tuple(rv3d.view_location)
        cut.view_rotation = tuple(rv3d.view_rotation)
        cut.view_distance = rv3d.view_distance
        cut.view_perspective = rv3d.view_perspective
        cut.lens = getattr(space, "lens", 50.0)


def save_cut(s, name, space=None, rv3d=None):
    """Save the current cut (and view) as `name`; the same name is overwritten.
    Returns (index, replaced)."""
    for i, c in enumerate(s.cuts):
        if c.name == name:
            store_cut(c, s, space, rv3d)
            _click["skip"] = True
            s.cut_index = i
            return i, True
    c = s.cuts.add()
    c.name = name
    store_cut(c, s, space, rv3d)
    _click["skip"] = True
    s.cut_index = len(s.cuts) - 1
    return s.cut_index, False


def load_cut(s, cut, space=None, rv3d=None):
    """Put a saved cut back (the cut goes on) and, when it has one, its view."""
    s.ranged = True
    s.range_lo = [min(a, b) for a, b in zip(cut.range_lo, cut.lo)]
    s.range_hi = [max(a, b) for a, b in zip(cut.range_hi, cut.hi)]
    s.lo, s.hi = tuple(cut.lo), tuple(cut.hi)
    s.axes, s.snap = tuple(cut.axes), cut.snap
    if not s.on:
        s.on = True
    else:
        sync()
    if cut.has_view and rv3d is not None:
        if cut.view_perspective in {'PERSP', 'ORTHO', 'CAMERA'}:
            rv3d.view_perspective = 'PERSP' if cut.view_perspective == 'CAMERA' else cut.view_perspective
        rv3d.view_location = cut.view_location
        rv3d.view_rotation = cut.view_rotation
        rv3d.view_distance = cut.view_distance
        if space is not None and hasattr(space, "lens"):
            space.lens = cut.lens
    redraw_all()


# --- heads-up popups: name box and saved-cuts list (0.11.26) -------------------
# Drawn above the tray by draw_hud and worked by ZK_OT_cleaver_popup, a modal
# operator that takes the keyboard while the name box is open. Coordinates
# are region pixels of the plate's region (the window position of the mouse
# minus the region's origin, so it also works when opened from the sidebar).

_popup = {"kind": None, "mode": 'SAVE', "index": -1, "text": "", "caret": 0, "fresh": True,
          "sel": 0, "scroll": 0, "hover": None, "rects": {}, "rows": [], "box": None, "running": False}
_click = {"index": -1, "time": 0.0, "skip": False}
DOUBLE_CLICK = 0.45                 # seconds between two clicks on the same saved cut = load it
POP_W, POP_ROW, POP_ROWS = 240.0, 22.0, 8


def text_width(msg, size):
    import blf
    blf.size(0, size)
    return blf.dimensions(0, msg)[0]


def _on_index(s, context):
    """The panel's Saved Cuts list: clicking the same cut twice quickly loads it."""
    now = time.monotonic()
    if _click["skip"]:
        _click["skip"] = False
    elif _click["index"] == s.cut_index and now - _click["time"] < DOUBLE_CLICK and 0 <= s.cut_index < len(s.cuts):
        _click["index"], _click["time"] = -1, 0.0
        load_cut(s, s.cuts[s.cut_index], *_view_of(context))
        return
    _click["index"], _click["time"] = s.cut_index, now


def open_popup(context, kind, mode='SAVE', index=-1):
    """kind 'NAME' (mode SAVE / RENAME) or 'LIST'. Starts the modal that works it."""
    s = settings_of(context)
    _popup.update(kind=kind, mode=mode, index=index, hover=None, rects={}, rows=[], box=None, scroll=0, last=None)
    if kind == 'NAME':
        text = s.cuts[index].name if mode == 'RENAME' and 0 <= index < len(s.cuts) else default_cut_name(s)
        _popup.update(text=text, caret=len(text), fresh=True)
    else:
        _popup["sel"] = min(max(s.cut_index, 0), max(len(s.cuts) - 1, 0))
    if not _popup.get("running") and not bpy.app.background:
        try:
            bpy.ops.object.zk_cleaver_popup('INVOKE_DEFAULT')
        except RuntimeError as e:          # no window to run in: nothing to show it in either
            print("Ziggy's Kitchen: The Cleaver popup:", e)
            _popup["kind"] = None
    redraw_all()


def close_popup():
    _popup.update(kind=None, hover=None, rects={}, rows=[], box=None)
    redraw_all()


def draw_popup(s, bounds, scale, readout_lines):
    """The open popup, just above the tray and its readout (bottom center when the tray is off)."""
    sc = scale
    R, F, T = dpad._rrect, dpad._fill, dpad._text
    w = POP_W * sc
    if _pad.last is not None and s.on:
        x0, y0, _s = _pad.last
        right = x0 + W * sc
        bottom = y0 + (_pad.height() + 8 + 16 * readout_lines + 6) * sc
    else:
        right = (bounds[0] + bounds[2] + w) / 2
        bottom = bounds[1] + 28 * sc
    rects = {}
    if _popup["kind"] == 'NAME':
        h = 86 * sc
    else:
        n = min(len(s.cuts), POP_ROWS)
        h = (30 + max(n, 1) * POP_ROW + 46) * sc
    x0 = max(bounds[0], right - w)
    y0 = min(bottom, bounds[3] - h)
    x1, y1 = x0 + w, y0 + h
    _popup["box"] = (x0, y0, x1, y1)
    F(R(x0 - 2, y0 - 2, x1 + 2, y1 + 2, 10 * sc), dpad.COL_EDGE)
    F(R(x0, y0, x1, y1, 8 * sc), COL_PLATE)
    if _popup["kind"] == 'NAME':
        title = "Save Cut" if _popup["mode"] == 'SAVE' else "Rename Cut"
        T(x0 + 10 * sc, y1 - 18 * sc, title.upper(), TEXT, int(10 * sc))
        fx0, fy0, fx1, fy1 = x0 + 8 * sc, y1 - 52 * sc, x1 - 8 * sc, y1 - 28 * sc
        F(R(fx0, fy0, fx1, fy1, 4 * sc), (0.03, 0.035, 0.04, 1.0))
        F(R(fx0, fy0, fx1, fy0 + 1.5 * sc, 0), COL_LIT)
        msg = _popup["text"]
        if _popup["fresh"] and msg:          # all of it selected: typing replaces it
            F(R(fx0 + 5 * sc, fy0 + 4 * sc, fx0 + 7 * sc + text_width(msg, int(11 * sc)), fy1 - 4 * sc, 2 * sc),
              (0.28, 0.45, 0.70, 0.7))
        T(fx0 + 6 * sc, fy0 + 7 * sc, msg, TEXT, int(11 * sc))
        if not _popup["fresh"]:
            cx = fx0 + 6 * sc + text_width(msg[:_popup["caret"]], int(11 * sc))
            F(R(cx, fy0 + 4 * sc, cx + 1.5 * sc, fy1 - 4 * sc, 0), TEXT)
        exists = any(c.name == msg.strip() for i, c in enumerate(s.cuts)
                     if not (_popup["mode"] == 'RENAME' and i == _popup["index"]))
        if exists:
            T(x0 + 10 * sc, y0 + 12 * sc, "Replaces the cut with this name", WARN, int(9 * sc))
        for key, label, bx0 in (('OK', "Save" if _popup["mode"] == 'SAVE' else "Rename", x1 - 112 * sc),
                                ('CANCEL', "Cancel", x1 - 58 * sc)):
            r = (bx0, y0 + 6 * sc, bx0 + 50 * sc, y0 + 24 * sc)
            rects[key] = r
            hot = _popup["hover"] == key
            F(R(*r, 7 * sc), COL_LIT if key == 'OK' else (COL_BTN_HI if hot else COL_BTN))
            T((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, label, TEXT, int(10 * sc), centre=True)
    else:
        T(x0 + 10 * sc, y1 - 18 * sc, "SAVED CUTS (THIS .BLEND)", TEXT, int(10 * sc))
        rows = []
        if not len(s.cuts):
            T(x0 + 10 * sc, y1 - 44 * sc, "No saved cuts yet: Save one first", COL_OFF_AXIS, int(10 * sc))
        first = _popup["scroll"]
        for n, i in enumerate(range(first, min(len(s.cuts), first + POP_ROWS))):
            ry1 = y1 - (28 + n * POP_ROW) * sc
            ry0 = ry1 - (POP_ROW - 2) * sc
            row = (x0 + 4 * sc, ry0, x1 - 4 * sc, ry1)
            delete = (x1 - 26 * sc, ry0, x1 - 4 * sc, ry1)
            rows.append((i, row, delete))
            sel = i == _popup["sel"]
            hot = _popup["hover"] in (('ROW', i), ('DEL', i))
            F(R(*row, 4 * sc), COL_LIT if sel else (COL_BTN_HI if hot else (0.13, 0.14, 0.16, 1.0)))
            T(row[0] + 8 * sc, ry0 + 6 * sc, s.cuts[i].name, TEXT, int(11 * sc))
            dhot = _popup["hover"] == ('DEL', i)
            T((delete[0] + delete[2]) / 2, (ry0 + ry1) / 2, "\u00d7", WARN if dhot else dpad.COL_DIM, int(13 * sc), centre=True)
        _popup["rows"] = rows
        bx = x0 + 6 * sc
        for key, label, bw in (('LOAD', "Load", 64), ('RENAME', "Rename", 64), ('CLOSE', "Close", 56)):
            r = (bx, y0 + 6 * sc, bx + bw * sc, y0 + 24 * sc)
            rects[key] = r
            bx += (bw + 6) * sc
            off = key in ('LOAD', 'RENAME') and not len(s.cuts)
            hot = _popup["hover"] == key
            F(R(*r, 7 * sc), COL_BTN if off else (COL_LIT if key == 'LOAD' else (COL_BTN_HI if hot else COL_BTN)))
            T((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, label, COL_OFF_AXIS if off else TEXT, int(10 * sc), centre=True)
        T(x0 + 10 * sc, y0 + 30 * sc, "double-click a cut to load it", COL_OFF_AXIS, int(9 * sc))
    _popup["rects"] = rects


def popup_hit(mx, my):
    """What the region pixel is over: a button key, ('ROW', i), ('DEL', i), 'BOX' or None (outside)."""
    for key, r in _popup["rects"].items():
        if r[0] <= mx <= r[2] and r[1] <= my <= r[3]:
            return key
    for i, row, delete in _popup["rows"]:
        if delete[0] <= mx <= delete[2] and delete[1] <= my <= delete[3]:
            return ('DEL', i)
        if row[0] <= mx <= row[2] and row[1] <= my <= row[3]:
            return ('ROW', i)
    b = _popup["box"]
    if b and b[0] <= mx <= b[2] and b[1] <= my <= b[3]:
        return 'BOX'
    return None


def popup_commit(context):
    """Save / Rename from the name box. Returns a message for the status bar."""
    s = settings_of(context)
    name = _popup["text"].strip() or default_cut_name(s)
    if _popup["mode"] == 'RENAME' and 0 <= _popup["index"] < len(s.cuts):
        clash = next((i for i, c in enumerate(s.cuts) if c.name == name and i != _popup["index"]), None)
        if clash is not None:
            s.cuts.remove(clash)
            if clash < _popup["index"]:
                _popup["index"] -= 1
        s.cuts[_popup["index"]].name = name
        _click["skip"] = True
        s.cut_index = _popup["index"]
        return f"Renamed cut to \"{name}\""
    space, rv3d = _view_of(context)
    _i, replaced = save_cut(s, name, space, rv3d)
    return f"{'Updated' if replaced else 'Saved'} cut \"{name}\""


def popup_key(event):
    """Typing in the name box. Returns 'OK', 'CANCEL' or None."""
    t, txt, c = event.type, _popup["text"], _popup["caret"]
    if t in {'RET', 'NUMPAD_ENTER'}:
        return 'OK'
    if t == 'ESC':
        return 'CANCEL'
    if event.ctrl and t == 'A':
        _popup["fresh"] = True
        return None
    if event.ctrl and t == 'V':
        paste = bpy.context.window_manager.clipboard.replace("\n", " ").strip()
        txt = "" if _popup["fresh"] else txt
        c = 0 if _popup["fresh"] else c
        _popup.update(text=(txt[:c] + paste + txt[c:])[:63], caret=min(c + len(paste), 63), fresh=False)
        return None
    if t == 'BACK_SPACE':
        if _popup["fresh"]:
            txt, c = "", 0
        elif c > 0:
            txt, c = txt[:c - 1] + txt[c:], c - 1
    elif t == 'DEL':
        if _popup["fresh"]:
            txt, c = "", 0
        else:
            txt = txt[:c] + txt[c + 1:]
    elif t in {'LEFT_ARROW', 'RIGHT_ARROW', 'HOME', 'END'}:
        if _popup["fresh"]:
            c = 0 if t in {'LEFT_ARROW', 'HOME'} else len(txt)
        else:
            c = {'LEFT_ARROW': max(c - 1, 0), 'RIGHT_ARROW': min(c + 1, len(txt)), 'HOME': 0, 'END': len(txt)}[t]
    elif event.unicode and event.unicode.isprintable() and not event.ctrl and not event.alt:
        if _popup["fresh"]:
            txt, c = "", 0
        if len(txt) < 63:
            txt, c = txt[:c] + event.unicode + txt[c:], c + 1
    else:
        return None
    _popup.update(text=txt, caret=c, fresh=False)
    return None


class ZK_OT_cleaver_popup(bpy.types.Operator):
    """The Cleaver's heads-up name box / saved-cuts list (runs while one is open)"""
    bl_idname = "object.zk_cleaver_popup"
    bl_label = "Saved Cuts"
    bl_options = {'INTERNAL', 'UNDO'}       # saving, renaming, loading or deleting is one undo step

    def invoke(self, context, event):
        _popup["running"] = True
        self.changed = False
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _mouse(self, event):
        ox, oy = _pad_area.get("origin", (0, 0))
        return event.mouse_x - ox, event.mouse_y - oy

    def _end(self, result):
        _popup["running"] = False
        close_popup()
        return {result}

    def modal(self, context, event):
        if _popup["kind"] is None:
            return self._end('FINISHED' if self.changed else 'CANCELLED')
        s = settings_of(context)
        mx, my = self._mouse(event)
        hit = popup_hit(mx, my)
        if event.type == 'MOUSEMOVE':
            hover = hit if hit not in (None, 'BOX') else None
            if hover != _popup["hover"]:
                _popup["hover"] = hover
                redraw_all()
            return {'PASS_THROUGH'}
        if _popup["kind"] == 'NAME' and event.value in {'PRESS', 'NOTHING'} and event.type not in {
                'LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TIMER',
                'INBETWEEN_MOUSEMOVE', 'TRACKPADPAN', 'TRACKPADZOOM', 'MOUSEROTATE', 'WINDOW_DEACTIVATE'}:
            what = popup_key(event)
            redraw_all()
            if what == 'OK':
                self.report({'INFO'}, popup_commit(context))
                return self._end('FINISHED')
            if what == 'CANCEL':
                return self._end('CANCELLED')
            return {'RUNNING_MODAL'}
        if _popup["kind"] == 'LIST' and event.type == 'ESC' and event.value == 'PRESS':
            return self._end('FINISHED' if self.changed else 'CANCELLED')
        if _popup["kind"] == 'LIST' and event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and hit is not None:
            step = -1 if event.type == 'WHEELUPMOUSE' else 1
            _popup["scroll"] = min(max(_popup["scroll"] + step, 0), max(len(s.cuts) - POP_ROWS, 0))
            redraw_all()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE':
            if hit is None:                       # outside: close, the click goes on
                if event.value == 'PRESS':
                    _popup["kind"] = None                 # closes; the press still reaches Blender
                    redraw_all()
                return {'PASS_THROUGH'}
            if event.value == 'RELEASE':
                return self._click(context, s, hit)
            if event.value == 'DOUBLE_CLICK' and isinstance(hit, tuple) and hit[0] == 'ROW':
                return self._load(context, s, hit[1])
            return {'RUNNING_MODAL'}
        if event.type in {'RIGHTMOUSE'} and event.value == 'PRESS':
            return self._end('FINISHED' if self.changed else 'CANCELLED')
        return {'PASS_THROUGH'}

    def _load(self, context, s, i):
        if 0 <= i < len(s.cuts):
            _click["skip"] = True
            s.cut_index = i
            load_cut(s, s.cuts[i], *_view_of(context))
            self.report({'INFO'}, f"Loaded cut \"{s.cuts[i].name}\"")
            return self._end('FINISHED')
        return {'RUNNING_MODAL'}

    def _click(self, context, s, hit):
        if _popup["kind"] == 'NAME':
            if hit == 'OK':
                self.report({'INFO'}, popup_commit(context))
                return self._end('FINISHED')
            if hit == 'CANCEL':
                return self._end('CANCELLED')
            return {'RUNNING_MODAL'}
        if isinstance(hit, tuple) and hit[0] == 'ROW':
            # a second click on the same row within DOUBLE_CLICK seconds loads it (timed here: Blender's own
            # DOUBLE_CLICK event did not reach the modal in practice, 0.11.27)
            now = time.monotonic()
            last = _popup.get("last")
            _popup["sel"] = hit[1]
            if last and last[0] == hit[1] and now - last[1] < DOUBLE_CLICK:
                _popup["last"] = None
                return self._load(context, s, hit[1])
            _popup["last"] = (hit[1], now)
        elif isinstance(hit, tuple) and hit[0] == 'DEL':
            i = hit[1]
            if 0 <= i < len(s.cuts):
                s.cuts.remove(i)
                self.changed = True
                _click["skip"] = True
                s.cut_index = min(s.cut_index, max(len(s.cuts) - 1, 0))
                _popup["sel"] = min(_popup["sel"], max(len(s.cuts) - 1, 0))
                _popup["scroll"] = min(_popup["scroll"], max(len(s.cuts) - POP_ROWS, 0))
        elif hit == 'LOAD':
            return self._load(context, s, _popup["sel"])
        elif hit == 'RENAME' and 0 <= _popup["sel"] < len(s.cuts):
            _popup.update(kind='NAME', mode='RENAME', index=_popup["sel"], text=s.cuts[_popup["sel"]].name,
                          caret=len(s.cuts[_popup["sel"]].name), fresh=True, rects={}, rows=[], hover=None)
        elif hit == 'CLOSE':
            return self._end('FINISHED' if self.changed else 'CANCELLED')
        redraw_all()
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        _popup["running"] = False
        close_popup()


class ZK_OT_cleaver_save_cut(bpy.types.Operator):
    """Save the current cut and view angle in this .blend file"""
    bl_idname = "object.zk_cleaver_save_cut"
    bl_label = "Save Cut"
    bl_options = {'UNDO'}

    name: StringProperty(name="Name", default="")

    def invoke(self, context, event):
        open_popup(context, 'NAME', mode='SAVE')          # heads-up name box in the viewport (0.11.26)
        return {'FINISHED'}

    def execute(self, context):
        s = settings_of(context)
        name = self.name.strip() or default_cut_name(s)
        space, rv3d = _view_of(context)
        _i, replaced = save_cut(s, name, space, rv3d)
        self.report({'INFO'}, f"{'Updated' if replaced else 'Saved'} cut \"{name}\"")
        redraw_all()
        return {'FINISHED'}


class ZK_OT_cleaver_load_cut(bpy.types.Operator):
    """Load this saved cut and its view angle"""
    bl_idname = "object.zk_cleaver_load_cut"
    bl_label = "Load Cut"
    bl_options = {'UNDO'}

    index: IntProperty(default=-1, options={'SKIP_SAVE'})

    def execute(self, context):
        s = settings_of(context)
        i = self.index if self.index >= 0 else s.cut_index
        if not 0 <= i < len(s.cuts):
            self.report({'WARNING'}, "No saved cut to load")
            return {'CANCELLED'}
        _click["skip"] = True
        s.cut_index = i
        space, rv3d = _view_of(context)
        load_cut(s, s.cuts[i], space, rv3d)
        return {'FINISHED'}


class ZK_OT_cleaver_rename_cut(bpy.types.Operator):
    """Rename the selected saved cut (heads-up name box in the viewport)"""
    bl_idname = "object.zk_cleaver_rename_cut"
    bl_label = "Rename Saved Cut"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        s = settings_of(context)
        return 0 <= s.cut_index < len(s.cuts)

    def invoke(self, context, event):
        s = settings_of(context)
        open_popup(context, 'NAME', mode='RENAME', index=s.cut_index)
        return {'FINISHED'}

    def execute(self, context):
        return self.invoke(context, None)


class ZK_OT_cleaver_delete_cut(bpy.types.Operator):
    """Delete this saved cut"""
    bl_idname = "object.zk_cleaver_delete_cut"
    bl_label = "Delete Saved Cut"
    bl_options = {'UNDO'}

    index: IntProperty(default=-1, options={'SKIP_SAVE'})

    def execute(self, context):
        s = settings_of(context)
        i = self.index if self.index >= 0 else s.cut_index
        if not 0 <= i < len(s.cuts):
            return {'CANCELLED'}
        s.cuts.remove(i)
        _click["skip"] = True
        s.cut_index = min(s.cut_index, max(len(s.cuts) - 1, 0))
        redraw_all()
        return {'FINISHED'}


class ZK_OT_cleaver_update_cut(bpy.types.Operator):
    """Replace the selected saved cut with the current cut and view angle"""
    bl_idname = "object.zk_cleaver_update_cut"
    bl_label = "Update Saved Cut"
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        s = settings_of(context)
        return 0 <= s.cut_index < len(s.cuts)

    def execute(self, context):
        s = settings_of(context)
        space, rv3d = _view_of(context)
        store_cut(s.cuts[s.cut_index], s, space, rv3d)
        self.report({'INFO'}, f"Updated cut \"{s.cuts[s.cut_index].name}\"")
        return {'FINISHED'}


class ZK_UL_cleaver_cuts(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0):
        # a label, not the name field: a double-click loads the cut (user, 2026-11-26); Rename renames
        layout.label(text=item.name, icon='VIEW_CAMERA' if item.has_view else 'MOD_BOOLEAN')


_icons = {"coll": None}


def _icon_pixels(kind, n=32):
    """RGBA floats of a 'go' (green round button) or 'stop' (red octagon stop sign) icon, n x n, antialiased."""
    out = []
    c = (n - 1) / 2.0
    r = n * 0.44
    apothem = r * math.cos(math.pi / 8)
    for y in range(n):
        for x in range(n):
            dx, dy = x - c, y - c
            if kind == 'go':
                d = math.hypot(dx, dy)
                cover = min(max(r + 0.5 - d, 0.0), 1.0)
                rim = min(max(d - (r - 2.0), 0.0), 1.0)
                col = (0.16, 0.66, 0.24)
                shade = 1.0 - 0.25 * rim
            else:
                d = max(abs(dx * math.cos(a) + dy * math.sin(a)) for a in
                        [math.pi / 8 + k * math.pi / 4 for k in range(8)])
                cover = min(max(apothem + 0.5 - d, 0.0), 1.0)
                rim = min(max(d - (apothem - 2.0), 0.0), 1.0)
                col = (0.82, 0.12, 0.12)
                shade = 1.0 + 0.0 * rim
                if rim > 0.0:
                    col = (0.95, 0.95, 0.95) if rim > 0.5 else col     # thin white rim like a stop sign
            out.extend((col[0] * shade, col[1] * shade, col[2] * shade, cover))
    return out


def _png_bytes(pixels, n=32):
    """A small RGBA PNG (bytes) from the float pixel list."""
    import struct
    import zlib
    raw = bytearray()
    for y in range(n - 1, -1, -1):            # PNG rows run top to bottom, previews bottom to top
        raw.append(0)
        for x in range(n):
            i = (y * n + x) * 4
            raw.extend(min(max(int(v * 255 + 0.5), 0), 255) for v in pixels[i:i + 4])

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def header_icons():
    """{'go': icon_id, 'stop': icon_id} of the header button, or {} when icons can't be made.
    The icons are small PNG files written to the temp folder and loaded as previews (0.12.0: setting the
    preview pixels directly left the header button blank)."""
    coll = _icons["coll"]
    if coll is None:
        try:
            import os
            import tempfile
            import bpy.utils.previews as previews
            folder = os.path.join(tempfile.gettempdir(), "zk_cleaver_icons")
            os.makedirs(folder, exist_ok=True)
            coll = previews.new()
            for kind in ('go', 'stop'):
                path = os.path.join(folder, f"{kind}.png")
                with open(path, "wb") as f:
                    f.write(_png_bytes(_icon_pixels(kind)))
                coll.load(kind, path, 'IMAGE')
        except Exception as e:        # noqa: BLE001 (no previews or no temp folder)
            print("Ziggy's Kitchen: The Cleaver header icons not made:", e)
            coll = {}
        _icons["coll"] = coll
    try:
        ids = {k: coll[k].icon_id for k in ('go', 'stop')} if coll else {}
        return ids if ids and all(ids.values()) else {}          # id 0 = no icon (no GPU: background)
    except (KeyError, AttributeError):
        return {}


def draw_header_buttons(layout, context):
    s = settings_of(context)
    icons = header_icons()
    if icons:
        layout.prop(s, "on", text="", toggle=True, icon_value=icons['stop' if s.on else 'go'])
    else:
        layout.prop(s, "on", text="", toggle=True, icon='CANCEL' if s.on else 'PLAY')


class ZK_OT_cleaver_info(bpy.types.Operator):
    """Adds to system load. May cause lag with Material Preview on"""
    bl_idname = "object.zk_cleaver_info"
    bl_label = "The Cleaver and System Load"
    bl_options = {'INTERNAL'}

    @classmethod
    def description(cls, context, properties):
        return LOAD_INFO

    def execute(self, context):
        self.report({'INFO'}, LOAD_INFO)
        return {'FINISHED'}


class ZK_OT_cleaver_apply_defaults(bpy.types.Operator):
    """Put these defaults into every scene of the open file"""
    bl_idname = "wm.zk_cleaver_apply_defaults"
    bl_label = "Apply to This File"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = 0
        for sc in bpy.data.scenes:
            s = _cleaver(sc)
            if s is not None and sc.is_editable and apply_defaults(s):
                n += 1
        _state["dirty"] = True
        try:
            sync()
        except Exception as e:      # noqa: BLE001
            print("Ziggy's Kitchen: The Cleaver:", e)
        redraw_all()
        self.report({'INFO'}, f"The Cleaver's defaults put into {n} scene{'s' if n != 1 else ''}")
        return {'FINISHED'}


class ZK_OT_cleaver_take_defaults(bpy.types.Operator):
    """Use The Cleaver's settings in the current scene as the defaults"""
    bl_idname = "wm.zk_cleaver_take_defaults"
    bl_label = "Use This File's Settings"

    def execute(self, context):
        prefs = _prefs()
        s = _cleaver(context.scene)
        if prefs is None or s is None:
            self.report({'WARNING'}, "No preferences or no scene settings")
            return {'CANCELLED'}
        for name, pref in DEFAULTS:
            v = getattr(s, name)
            setattr(prefs, pref, tuple(v) if name == "axes" else v)
        self.report({'INFO'}, "The Cleaver's defaults taken from this scene")
        return {'FINISHED'}


def draw(layout, context):
    s = settings_of(context)
    col = layout.column()
    if not s.on:
        col.label(text="The green button in the header starts the cut.", icon='INFO')
    col.label(text="Saved Cuts")
    row = col.row()
    row.template_list("ZK_UL_cleaver_cuts", "", s, "cuts", s, "cut_index", rows=3)
    side = row.column(align=True)
    side.operator(ZK_OT_cleaver_save_cut.bl_idname, text="", icon='ADD')
    side.operator(ZK_OT_cleaver_delete_cut.bl_idname, text="", icon='REMOVE')
    side.separator()
    side.operator(ZK_OT_cleaver_rename_cut.bl_idname, text="", icon='GREASEPENCIL')
    row = col.row(align=True)
    row.enabled = len(s.cuts) > 0
    row.operator(ZK_OT_cleaver_load_cut.bl_idname, text="Load", icon='FILE_FOLDER')
    row.operator(ZK_OT_cleaver_update_cut.bl_idname, text="Update", icon='FILE_TICK')
    col.separator()
    col.operator(ZK_OT_cleaver_selection.bl_idname, icon='RESTRICT_SELECT_OFF')
    row = col.row(align=True)
    row.operator(ZK_OT_cleaver_grow.bl_idname, text="Shrink", icon='REMOVE').step = -GROW_STEP
    row.operator(ZK_OT_cleaver_grow.bl_idname, text="Grow", icon='ADD').step = GROW_STEP
    box = col.column(align=True)
    for i in range(3):
        row = box.row(align=True)
        row.prop(s, "axes", index=i, text=AXES[i], toggle=True)
        sub = row.row(align=True)
        sub.active = s.axes[i]
        sub.prop(s, "lo", index=i, text="From")
        sub.prop(s, "hi", index=i, text="To")
    col.separator()
    row = col.row(align=True)           # one line (user, 2026-11-30)
    row.prop(s, "snap", text="Snap Z to Stories")
    sub = row.row(align=True)
    sub.active = s.snap
    sub.prop(s, "storey_height", text="")
    # Cut Final Renders and the defaults are in the add-on preferences (user, 2026-11-30)
    row = col.row(align=True)
    row.prop(s, "show_planes")
    sub = row.row(align=True)
    sub.active = s.show_planes
    sub.prop(s, "plane_opacity", slider=True)
    # Shy Mode is only on the tray (its eye icons); its delay is in the add-on preferences (user, 2026-11-29)


def clear_report(context):
    """The Cleaver keeps no report; the cut stays while other tools work."""
    return None

property_classes = (ZK_PG_cleaver_cut, ZK_PG_cleaver)
classes = (ZK_OT_cleaver_input, ZK_OT_cleaver_pick, ZK_OT_cleaver_selection, ZK_OT_cleaver_grow,
           ZK_OT_cleaver_reset, ZK_OT_cleaver_save_cut, ZK_OT_cleaver_load_cut, ZK_OT_cleaver_delete_cut,
           ZK_OT_cleaver_update_cut, ZK_OT_cleaver_rename_cut, ZK_OT_cleaver_popup, ZK_UL_cleaver_cuts,
           ZK_GGT_cleaver, ZK_OT_cleaver_info, ZK_OT_cleaver_apply_defaults, ZK_OT_cleaver_take_defaults)

_handles = []
_keys = []


def register_properties():
    for cls in property_classes:
        bpy.utils.register_class(cls)


def unregister_properties():
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)


def set_keymap(on):
    """Add (on) or remove The Cleaver's key-map items: mouse move / click / wheel
    for the plate and the select press for clicking through the cut, first in
    line in "3D View". Only while a cut is on (2026-11-29): with them in, Blender
    calls the plate's poll on every mouse move in every 3D view. Idempotent."""
    if _keys:
        try:
            for _km, item in _keys:
                item.idname         # still there? (a key-config reset frees them)
        except ReferenceError:
            _keys.clear()
    if not on:
        for km, item in _keys:
            try:
                km.keymap_items.remove(item)
            except (ReferenceError, RuntimeError):
                pass
        _keys.clear()
        return
    if _keys:
        return
    wm = getattr(bpy.context, "window_manager", None)
    kc = wm.keyconfigs.addon if wm is not None else None
    if kc is None:
        return
    km = kc.keymaps.new(name="3D View", space_type='VIEW_3D', region_type='WINDOW')
    for event, value in (('MOUSEMOVE', 'ANY'), ('LEFTMOUSE', 'PRESS'),
                         ('WHEELUPMOUSE', 'PRESS'), ('WHEELDOWNMOUSE', 'PRESS')):
        _keys.append((km, km.keymap_items.new(ZK_OT_cleaver_input.bl_idname, event, value, head=True)))
    try:
        select = getattr(wm.keyconfigs.active.preferences, "select_mouse", 'LEFT')
    except AttributeError:
        select = 'LEFT'
    for shift in (False, True):
        item = km.keymap_items.new(ZK_OT_cleaver_pick.bl_idname, select + "MOUSE", 'PRESS', shift=shift, head=True)
        item.properties.extend = shift
        _keys.append((km, item))
    # The Select Circle tool starts on the PRESS in its own tool key map, which Blender
    # runs before "3D View": note the press there too (2026-11-29: circle selects were
    # never corrected). Box and lasso start on a drag, so the "3D View" items see them.
    km = kc.keymaps.new(name="3D View Tool: Select Circle", space_type='VIEW_3D', region_type='WINDOW')
    _keys.append((km, km.keymap_items.new(ZK_OT_cleaver_pick.bl_idname, 'LEFTMOUSE', 'PRESS', any=True,
                                          head=True)))


def _keymap_tick():
    """Timer: key-map items are changed here, never inside an event handler that
    may be walking that key map (sync() runs from Stop / Start presses too)."""
    if not _state["rendering"]:
        try:
            set_keymap(any_on())
        except Exception as e:      # noqa: BLE001
            print("Ziggy's Kitchen: The Cleaver could not set its keys:", e)
    return None


def queue_keymap():
    if bpy.app.background:
        _keymap_tick()          # no event loop (tests): at once
    elif not bpy.app.timers.is_registered(_keymap_tick):
        bpy.app.timers.register(_keymap_tick, first_interval=0.0)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    for name, fn in _EVENTS:
        lst = getattr(bpy.app.handlers, name)
        if fn not in lst:
            lst.append(fn)
    if not bpy.app.background:
        _handles.append(bpy.types.SpaceView3D.draw_handler_add(draw_planes, (), 'WINDOW', 'POST_VIEW'))
        _handles.append(bpy.types.SpaceView3D.draw_handler_add(draw_hud, (), 'WINDOW', 'POST_PIXEL'))
        # key-map items: added by sync() once a cut is on (also a file opened with one)
        bpy.app.timers.register(_on_load_post, first_interval=0.5)   # a file already open with the cut on


def unregister():
    set_keymap(False)
    for h in _handles:
        bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
    _handles.clear()
    for name, _fn in _EVENTS:
        lst = getattr(bpy.app.handlers, name)
        for h in list(lst):
            if getattr(h, "__module__", "") == __name__:
                lst.remove(h)
    _popup.update(kind=None, running=False)
    _job.clear()
    coll = _icons["coll"]
    if coll:
        try:
            import bpy.utils.previews as previews
            previews.remove(coll)
        except Exception:     # noqa: BLE001
            pass
    _icons["coll"] = None
    for t in (_tick, sync, _on_load_post, after_select, _fold_now, _keymap_tick, _redraw_counts):
        if bpy.app.timers.is_registered(t):
            bpy.app.timers.unregister(t)
    navigation_restore()
    try:
        suspend()               # views back, no cut nodes left without the add-on
    except Exception as e:      # noqa: BLE001 (restricted context while Blender quits)
        print("Ziggy's Kitchen: The Cleaver could not clean up:", e)
    _state["suspended"] = False
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
