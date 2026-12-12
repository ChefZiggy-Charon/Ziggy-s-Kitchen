"""Fondant sidebar controls and live viewport preview.

The preview stays on once started (Preview Coverage) and replans itself, after a short
pause, when a setting changes or the target / source is edited; Clear Preview, Place
Parts, collapsing the panel, switching tools or opening a file end it.

Background cost (overhead rule): nothing while the preview is off. While it is on: one
POST_VIEW draw handler drawing two cached GPU batches (built once per plan, not per
frame; it also checks core.is_open, a small dict scan, to end the preview when the
panel is collapsed); one depsgraph_update_post handler that only compares the update ids against
the target and source (no scene walk); a one-shot timer (0.25 s) per burst of changes. D2 (UV planning) adds no handler, timer or key
map: fondant_uv caches the target's UV analysis and samples, so a settings change replans only
the anchors, hit tests and solve; the cache is dropped with the preview. Fill Poles and the
temporary unwrap of a target with no UV map (2026-12-11) run inside the same replan (the unwrap
once per target mesh, cached).

D2-4 (2026-12-11): the temporary unwrap runs only from a click (Preview Coverage, Unwrap Target,
Place Parts), never from the replan timer (crash in the user's test); Flat Panel is no longer in
the panel (user: every target is planned from its UV map or a temporary unwrap; plan_from stays
as a hidden property so older files load); the suggested Scale is checked by replanning at it
(SCALE_TRIES plans at most, only while parts float or sink from the curve). That check is the
one background cost D2-4 adds: a one-shot timer that runs ONE trial plan per tick (0.05 s apart,
at most 5 per replan; on the 10k-face Serpentine Tube 50-130 ms each), only while the preview
shows parts off because of the curve; any replan or Clear Preview cancels it.
"""

from dataclasses import dataclass
from uuid import uuid4

from math import floor

import bpy
import numpy as np
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatProperty, PointerProperty
from mathutils import Matrix, Vector

from . import core
from .fondant import FootprintMask, rasterize_mask
from . import fondant_uv

KEY = "fondant"
TITLE = "Fondant"
ICON = 'MOD_ARRAY'
REPLAN_DELAY = 0.25          # seconds of quiet before a live replan
WIRE_POINTS = 250_000        # line points for all outlines together (sets the level of detail)
PART_EDGES = 200             # most edges drawn per part, however few parts there are
GAP_CELLS = 20000            # most orange gap cells drawn
SCALE_TRIES = 5              # most extra plans spent checking the suggested Scale
SCALE_STEP_DELAY = 0.05      # seconds between those plans (one per timer tick)
LINE_COLOR = (0.20, 0.82, 0.75, 0.85)    # teal: parts within the float / sink tolerance
FLOAT_COLOR = (1.00, 0.30, 0.90, 0.95)   # pink: part edges stand off the surface (convex)
SINK_COLOR = (1.00, 0.12, 0.12, 0.95)    # red: the surface pokes up through the part (concave)
_preview = None
_handle = None
_batches = None
_shape_cache = {}
_scale_search = {}           # the running Scale check (_start_scale_check), empty when none
_stats = {"plans": 0, "shapes": 0, "depsgraph_calls": 0, "scheduled": 0, "scale_checks": 0}


@dataclass
class Preview:
    scene_name: str
    anchors: tuple = ()
    source_frame: Matrix = None
    contact: Vector = None
    lines: object = None     # numpy (N, 3) float32, line pairs
    gaps: object = None      # numpy (6M, 3) float32, orange gap cells as triangles
    missing: float = 0.0
    group_parts: int = 1
    simplified: bool = False
    filled: int = 0          # parts that close gaps enclosed by parts
    error: str = ""
    lines_float: object = None   # outlines of parts that float beyond tolerance (pink)
    lines_sink: object = None    # outlines of parts that sink beyond tolerance (red)
    warnings: tuple = ()
    info: dict = None            # UV planner report (fondant_uv)
    needs_unwrap: bool = False   # no UV map and no cached unwrap: the panel offers Unwrap Target
    scale_hint: tuple = None     # (scale, checked: True / False / "limit" / None = checking, parts off)
    scale: float = 1.0

    @property
    def scene(self):
        return bpy.data.scenes.get(self.scene_name)

    @property
    def part_count(self):
        return len(self.anchors) * self.group_parts


def _settings(scene):
    return scene.ziggys_kitchen.fondant


def clear_report(context=None):
    global _preview, _handle, _batches
    _preview = None
    _batches = None
    _shape_cache.clear()
    fondant_uv.clear_cache()
    if bpy.app.timers.is_registered(_replan):
        bpy.app.timers.unregister(_replan)
    _stop_scale_check()
    if _handle is None:
        return
    bpy.types.SpaceView3D.draw_handler_remove(_handle, 'WINDOW')
    _handle = None
    for handlers, callback in _preview_handlers():
        if callback in handlers:
            handlers.remove(callback)
    core.tag_redraw(context)


def _schedule():
    if _preview is None:
        return
    _stats["scheduled"] += 1
    if bpy.app.timers.is_registered(_replan):
        bpy.app.timers.unregister(_replan)
    bpy.app.timers.register(_replan, first_interval=REPLAN_DELAY)


def _changed(_settings_group, _context):
    # The shape cache is keyed on source, axis and scale; source edits clear it.
    _schedule()


def _mesh(_settings, obj):
    return obj.type == 'MESH'


def _source(_settings, obj):
    return _mesh(_settings, obj) and bool(
        (obj.get("GroupID") and obj.get("child_cache"))
        if "GroupID" in obj else obj.get("ObjectID")
    )


class ZK_PG_fondant(bpy.types.PropertyGroup):
    target: PointerProperty(name="Target", type=bpy.types.Object, poll=_mesh, update=_changed)
    # Not in the panel since D2-4 (user, 2026-12-11): every target is planned from its UV map or
    # a temporary unwrap. Kept so files saved with "Flat Panel" still load; it is ignored.
    plan_from: EnumProperty(
        name="Plan from",
        items=(("UV", "UV Map", "Lay the parts out along the target's UV map"),
               ("FLAT", "Flat Panel", "No longer used: planned from the UV map")),
        default="UV", update=_changed)
    fill_poles: BoolProperty(
        name="Fill Poles", default=False, update=_changed,
        description="Cover the open caps around the poles of a dome or sphere with flat-planned parts")
    source: PointerProperty(name="Source", type=bpy.types.Object, poll=_source, update=_changed)
    axis: EnumProperty(
        name="Outward Axis",
        items=tuple((sign + axis, sign + axis, "") for axis in "XYZ" for sign in "+-"),
        default="+Z",
        update=_changed,
    )
    rotation: FloatProperty(name="Rotation", subtype='ANGLE', update=_changed)
    scale: FloatProperty(
        name="Scale", description="Uniform scale of every placed copy (NMS parts can only be "
        "scaled uniformly)", min=0.05, max=20.0, soft_min=0.1, soft_max=5.0, default=1.0,
        step=10, precision=2, update=_changed)
    overlap: FloatProperty(name="Overlap", subtype='PERCENTAGE', min=0, max=50,
                           default=5, update=_changed)
    arrangement: EnumProperty(
        name="Arrangement",
        items=(("GRID", "Grid", "Parts only on an even grid (straight rows and columns)"),
               ("ROWS", "Rows", "Rows stay straight; parts may slide along a row to close gaps"),
               ("FREE", "Free", "Parts may go anywhere, staggered, to close gaps with fewer parts")),
        default="ROWS", update=_changed)
    gap_fill: FloatProperty(
        name="Gap Fill", subtype='PERCENTAGE', min=0, max=100, default=50, step=500,
        precision=0, update=_changed,
        description="How hard the planner works to close gaps: higher places more parts "
        "to leave fewer gaps (100% closes every gap it can)")


_BOX = ((0, 1), (1, 3), (3, 2), (2, 0), (4, 5), (5, 7), (7, 6), (6, 4),
        (0, 4), (1, 5), (2, 6), (3, 7))


def _box_wire(low, high):
    corners = np.array([(x, y, z) for z in (low[2], high[2]) for y in (low[1], high[1])
                        for x in (low[0], high[0])], np.float32)
    return corners[np.array(_BOX).ravel()]


LOD_STEPS = (2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 24, 32)


def _cluster_wire(local, edges, steps):
    """A coarser copy of the part's wire: vertices snapped to a steps^3 grid over the part
    and merged per cell (vertex clustering), edges kept between different cells."""
    low = local.min(axis=0)
    extent = np.maximum(local.max(axis=0) - low, 1e-9)
    cell = np.minimum((((local - low) / extent) * steps).astype(np.int64), steps - 1)
    key = (cell[:, 0] * steps + cell[:, 1]) * steps + cell[:, 2]
    keys, group = np.unique(key, return_inverse=True)
    centers = np.zeros((len(keys), 3))
    np.add.at(centers, group, local)
    centers /= np.bincount(group, minlength=len(keys))[:, None]
    pairs = np.sort(group[edges], axis=1)
    pairs = np.unique(pairs[pairs[:, 0] != pairs[:, 1]], axis=0)
    return centers[pairs].reshape(-1, 3).astype(np.float32)


def _wire_levels(local, edges):
    """Outline levels of detail, coarse to fine: (edge count, line points). The finest is
    the part's own edges; the coarser ones are low-poly copies (_cluster_wire)."""
    levels = {}
    for steps in LOD_STEPS:
        wire = _cluster_wire(local, edges, steps)
        if len(wire):
            levels.setdefault(len(wire) // 2, wire)
    if len(edges):
        levels[len(edges)] = local[edges.ravel()].astype(np.float32)
    return sorted(levels.items())


def _source_shape(source, axis, scale, depsgraph):
    """Footprint size, frame, contact point, footprint mask and local wire of the source.

    Local coordinates are (along width, along height, outward), with the contact point
    (centre of the footprint, on the side that touches the surface) at the origin."""
    key = (source.as_pointer(), axis, round(scale, 6))
    if key in _shape_cache:
        return _shape_cache[key]
    _stats["shapes"] += 1
    evaluated = source.evaluated_get(depsgraph)
    _, _, object_scale = evaluated.matrix_world.decompose()
    normal_index = "XYZ".index(axis[1])
    tangent_index = (normal_index + 1) % 3
    axes = Matrix.Identity(3)
    normal = axes[normal_index] * (1 if axis[0] == '+' else -1)
    tangent = axes[tangent_index]
    bitangent = normal.cross(tangent)
    frame = Matrix((tangent, bitangent, normal)) @ Matrix.Diagonal(object_scale) * scale
    mesh = evaluated.to_mesh()
    try:
        count = len(mesh.vertices)
        if count:
            co = np.empty(count * 3, np.float64)
            mesh.vertices.foreach_get("co", co)
            points = co.reshape(-1, 3) @ np.array(frame, np.float64).T
        else:
            points = np.array([frame @ Vector(c) for c in evaluated.bound_box], np.float64)
        low, high = points.min(axis=0), points.max(axis=0)
        contact = np.array(((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]))
        local = points - contact
        width, height = float(high[0] - low[0]), float(high[1] - low[1])
        mask = None
        wire = [(12, _box_wire(low - contact, high - contact))]
        if count and width > 1e-6 and height > 1e-6:
            mesh.calc_loop_triangles()
            triangles = np.empty(len(mesh.loop_triangles) * 3, np.int32)
            mesh.loop_triangles.foreach_get("vertices", triangles)
            if len(triangles):
                flat = local[triangles.reshape(-1, 3)][:, :, :2]
                mask = rasterize_mask(flat.tolist(), width, height)
            edges = np.empty(len(mesh.edges) * 2, np.int32)
            mesh.edges.foreach_get("vertices", edges)
            levels = _wire_levels(local, edges.reshape(-1, 2))
            if levels:
                wire = levels
    finally:
        evaluated.to_mesh_clear()
    shape = (width, height, frame, Vector(contact), mask, wire, low - contact, high - contact)
    _shape_cache.clear()
    _shape_cache[key] = shape
    return shape


def _place_points(anchors, local, lift):
    """World points of a local (along, across, outward) point list at every anchor."""
    pos = np.array([a.position for a in anchors], np.float32)
    t = np.array([a.tangent for a in anchors], np.float32)
    b = np.array([a.bitangent for a in anchors], np.float32)
    n = np.array([a.normal for a in anchors], np.float32)
    local = local.astype(np.float32)
    world = (pos[:, None, :] + local[None, :, 0:1] * t[:, None, :]
             + local[None, :, 1:2] * b[:, None, :]
             + (local[None, :, 2:3] + lift) * n[:, None, :])
    return world.reshape(-1, 3)


def _gap_cells(result, lift):
    """Orange gap cells: one quad (two triangles) per uncovered sample, in its surface cell."""
    stride = max(1, (len(result.uncovered) + GAP_CELLS - 1) // GAP_CELLS)
    shown = result.uncovered[::stride]
    if not shown:
        return np.empty((0, 3), np.float32)
    pos = np.array([s.position for s in shown], np.float64)
    n = np.array([s.normal for s in shown], np.float64)
    if result.gap_axes is not None:   # UV planner: the cell's own U and V edges on the surface
        axes = np.asarray(result.gap_axes, np.float64)[::stride]
        c = pos + n * lift
        u, v = axes[:, 0] / 2, axes[:, 1] / 2
        corners = (c - u - v, c + u - v, c + u + v, c - u + v)
        tris = np.stack((corners[0], corners[1], corners[2], corners[0], corners[2], corners[3]), axis=1)
        return tris.reshape(-1, 3).astype(np.float32)
    if result.cell is not None:
        half_u, half_v = result.cell[0] / 2, result.cell[1] / 2
        ref = np.array(result.tangent, np.float64)
    else:
        side = np.sqrt([s.area for s in shown]) / 2
        half_u = half_v = side[:, None]
        ref = np.array((1.0, 0.0, 0.0))
    t = ref - (n @ ref)[:, None] * n
    bad = np.linalg.norm(t, axis=1) < 1e-6
    t[bad] = np.cross(n[bad], (0.0, 1.0, 0.0))
    t /= np.linalg.norm(t, axis=1)[:, None]
    b = np.cross(n, t)
    c = pos + n * lift
    u, v = t * half_u, b * half_v
    corners = (c - u - v, c + u - v, c + u + v, c - u + v)
    tris = np.stack((corners[0], corners[1], corners[2], corners[0], corners[2], corners[3]), axis=1)
    return tris.reshape(-1, 3).astype(np.float32)


def _geometry(result, width, height, wire, low, high):
    """Outline line points (parts within tolerance, floating parts, sinking parts) and gap
    cells. wire is the source's levels of detail (coarse to fine); each part gets the finest
    level within PART_EDGES and the shared WIRE_POINTS."""
    lift = min(width, height) * 0.002
    simplified = False
    empty = np.empty((0, 3), np.float32)
    lines = lines_float = lines_sink = empty
    if result.anchors:
        budget = min(PART_EDGES, max(12, WIRE_POINTS // (2 * len(result.anchors))))
        fitting = [points for count, points in wire if count <= budget] or [wire[0][1]]
        chosen = fitting[-1]
        simplified = chosen is not wire[-1][1]
        info = result.info or {}
        floating = info.get("floating")
        sinking = info.get("sinking")
        if floating is None:
            lines = _place_points(result.anchors, chosen, lift)
        else:
            ok = ~(floating | sinking)
            parts = [_place_points(tuple(a for a, keep in zip(result.anchors, which.tolist()) if keep),
                                   chosen, lift) if which.any() else empty
                     for which in (ok, floating, sinking)]
            lines, lines_float, lines_sink = parts
    return lines, lines_float, lines_sink, _gap_cells(result, min(width, height) * 0.006), simplified


def gap_fraction(gap_fill):
    """Gap Fill % -> the share of a part's area a new placement must newly cover.
    Logarithmic, so the useful middle (2-10% of a part) gets most of the slider:
    0% -> 0.5, 50% (default) -> 0.071, 80% -> 0.022, 100% -> 0 (close every gap)."""
    gap_fill = max(0.0, min(100.0, gap_fill))
    return 0.0 if gap_fill >= 100.0 else 0.5 * 0.02 ** (gap_fill / 100.0)


def _start_scale_check(target, source, plan, shape, info, scale, fill_poles):
    """Start checking the suggested Scale (2026-12-11: the one-shot estimate scale x tolerance /
    worst left floaters on the user's Serpentine Tube, because a new Scale moves the parts).
    One trial plan per timer tick (_scale_step), at most SCALE_TRIES; started only when parts
    float or sink because of the curve, and a trial passes only when NO part floats or sinks
    (D2-5, 2026-12-11); a replan or Clear Preview cancels it. Trial scales are whole
    hundredths, so the Scale shown is the Scale checked."""
    hint = fondant_uv.suggested_scale(info, scale)
    if hint is None:
        return None
    _scale_search.clear()
    _scale_search.update(target=target, source=source, plan=plan, shape=shape, base=scale,
                         scale=scale, hint=hint, tries=0, fill_poles=fill_poles,
                         left=info["float_curved"] + info["sink_curved"])
    if bpy.app.timers.is_registered(_scale_step):
        bpy.app.timers.unregister(_scale_step)
    bpy.app.timers.register(_scale_step, first_interval=SCALE_STEP_DELAY)
    return (floor(hint * 100) / 100, None, _scale_search["left"])


def _scale_trial():
    """One trial plan of the Scale search; returns the hint to show, or None to go on."""
    search = _scale_search
    width, height, mask = search["shape"]
    trial = floor(min(search["hint"], search["scale"] - 0.01) * 100 + 1e-6) / 100
    if trial <= search.get("low", 0.0):      # between a failing Scale and one past the limit
        trial = floor((search["scale"] + search["low"]) * 50 + 1e-6) / 100
        if trial <= search["low"] or trial >= search["scale"]:
            return (search["scale"], "limit", search["left"])
    if trial < 0.05 or search["tries"] >= SCALE_TRIES:
        return (search["scale"], "limit" if "low" in search else False, search["left"])
    search["tries"] += 1
    _stats["scale_checks"] += 1
    k = trial / search["base"]
    plan = dict(search["plan"], mask=None if mask is None else FootprintMask(
        mask.cells, mask.width * k, mask.height * k))
    scene = _preview.scene
    if scene is None:
        return (search["scale"], False, search["left"])
    saved = fondant_uv._cache["samples"]
    view_layer = bpy.context.view_layer if bpy.context.scene == scene else None
    depsgraph = (view_layer or scene.view_layers[0]).depsgraph
    try:
        result = fondant_uv.plan_mesh(search["target"], depsgraph, width * k, height * k,
                                      unwrap=True, may_unwrap=False,
                                      fill_poles=search["fill_poles"], **plan)
    except fondant_uv.NeedsUnwrap:   # the cached unwrap is gone (the replan restarts the check)
        return (search["scale"], False, search["left"])
    except ValueError:      # past the planner's part limit: try between this and the last Scale
        search["low"] = trial
        return None
    except ReferenceError:  # the target or source was deleted meanwhile
        return (search["scale"], False, search["left"])
    finally:
        fondant_uv._cache["samples"] = saved     # the user's own replan keeps its samples
    info = result.info
    left = info["float_count"] + info["sink_count"]     # every pink or red part, not only the
    if not left:                                         # curve's (D2-5: 2 parts at 0.50 on the
        return (trial, True, 0)                          # Serpentine Tube floated at a facet edge)
    if info["float_curved"] + info["sink_curved"]:
        hint = min(fondant_uv.suggested_scale(info, trial) or trial, trial * 0.95)
    else:   # only edge-tilted parts left, usually just over tolerance: step down gently
        worst = max(info["worst_float"], info["worst_sink"])
        hint = trial * info["tolerance"] / worst if worst > 0 else trial
    search.update(scale=trial, left=left, hint=hint)
    return None


def _scale_step():
    if _preview is None or not _scale_search or _preview.scale_hint is None:
        return None
    hint = _scale_trial()
    if hint is None:
        if _scale_search["tries"] < SCALE_TRIES:
            return SCALE_STEP_DELAY
        hint = _scale_trial()               # out of tries: the final answer
    _preview.scale_hint = hint
    _scale_search.clear()
    core.tag_redraw()
    return None


def finish_scale_check():
    """Run the whole Scale search now (tests; timers do not run headless)."""
    if bpy.app.timers.is_registered(_scale_step):
        bpy.app.timers.unregister(_scale_step)
    while _scale_search and _preview is not None and _preview.scale_hint is not None:
        if _scale_step() is None:
            break


def _stop_scale_check():
    _scale_search.clear()
    if bpy.app.timers.is_registered(_scale_step):
        bpy.app.timers.unregister(_scale_step)


def _build(scene, depsgraph, may_unwrap=False):
    """(Re)plan the preview for the scene's current Fondant settings. may_unwrap: a click may run
    the temporary unwrap of a target with no UV map; the replan timer may not."""
    global _batches
    settings = _settings(scene)
    target, source = settings.target, settings.source
    preview = _preview if _preview is not None else Preview(scene.name)
    preview.scene_name = scene.name
    _batches = None
    preview.anchors, preview.error = (), ""
    preview.filled = 0
    preview.lines = preview.gaps = preview.lines_float = preview.lines_sink = None
    preview.warnings, preview.info, preview.scale = (), None, settings.scale
    preview.needs_unwrap, preview.scale_hint = False, None
    _stop_scale_check()
    if target is None or source is None:
        preview.error = "Pick a target and a source"
    elif source == target or not _source(settings, source):
        preview.error = "The source must be an NMS part or combined group, not the target"
    else:
        try:
            width, height, frame, contact, mask, wire, low, high = _source_shape(
                source, settings.axis, settings.scale, depsgraph)
            if width <= 1e-6 or height <= 1e-6:
                raise ValueError("The source is flat across the chosen Outward Axis")
            plan = dict(mask=mask, overlap=settings.overlap / 100, rotation=settings.rotation,
                        min_gain_fraction=gap_fraction(settings.gap_fill),
                        arrangement=settings.arrangement)
            warnings = []
            result = fondant_uv.plan_mesh(target, depsgraph, width, height, unwrap=True,
                                          may_unwrap=may_unwrap, fill_poles=settings.fill_poles,
                                          **plan)
        except fondant_uv.NeedsUnwrap as missing:
            preview.error, preview.needs_unwrap = str(missing), True
        except ValueError as error:
            preview.error = str(error)
        else:
            _stats["plans"] += 1
            preview.anchors = result.anchors
            preview.filled = result.filled
            preview.info = result.info
            preview.warnings = tuple(warnings + list((result.info or {}).get("warnings", ())))
            preview.source_frame, preview.contact = frame, contact
            (preview.lines, preview.lines_float, preview.lines_sink, preview.gaps,
             preview.simplified) = _geometry(result, width, height, wire, low, high)
            uncovered = sum(sample.area for sample in result.uncovered)
            preview.missing = uncovered / result.total_area if result.total_area else 0.0
            preview.group_parts = max(1, int(source.get("part_count", 1)))
            if result.info and result.info["float_curved"] + result.info["sink_curved"]:
                preview.scale_hint = _start_scale_check(
                    target, source, plan, (width, height, mask), result.info, settings.scale,
                    settings.fill_poles)
    return preview


def _replan(may_unwrap=False):
    if _preview is None:
        return None
    scene = _preview.scene
    if scene is None:
        clear_report()
        return None
    view_layer = bpy.context.view_layer if bpy.context.scene == scene else None
    view_layer = view_layer or scene.view_layers[0]
    _build(scene, view_layer.depsgraph, may_unwrap)
    core.tag_redraw()
    return None


def flush(may_unwrap=False):
    """Run a pending live replan now (before Place Parts and in tests). may_unwrap: called from a
    click (Place Parts), so the temporary unwrap may run."""
    if bpy.app.timers.is_registered(_replan):
        bpy.app.timers.unregister(_replan)
        _replan(may_unwrap)


def _batches_for(preview):
    from gpu_extras.batch import batch_for_shader
    shader = core._shader()
    if shader is None:
        return None
    made = {}
    for name, kind in (("gaps", 'TRIS'), ("lines", 'LINES'), ("lines_float", 'LINES'),
                       ("lines_sink", 'LINES')):
        data = getattr(preview, name)
        if data is not None and len(data):
            made[name] = batch_for_shader(shader, kind, {"pos": data})
    return shader, made


def _end_if_collapsed():
    if _preview is not None and not core.is_open(KEY):
        clear_report()
    return None


def _draw_preview():
    global _batches
    preview = _preview
    context = bpy.context
    if preview is None:
        return
    if not core.is_open(KEY):   # panel collapsed: end the preview (not from inside a draw)
        if not bpy.app.timers.is_registered(_end_if_collapsed):
            bpy.app.timers.register(_end_if_collapsed, first_interval=0.0)
        return
    if context.scene.name != preview.scene_name or not context.space_data.overlay.show_overlays:
        return
    if _batches is None:
        _batches = _batches_for(preview) or (None, {})
    shader, made = _batches
    if shader is None or not made:
        return
    import gpu
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('LESS_EQUAL')
    shader.bind()
    gaps = made.get("gaps")
    if gaps is not None:
        shader.uniform_float("color", (1.0, 0.42, 0.05, 0.55))
        gaps.draw(shader)
    gpu.state.line_width_set(1.5)
    for name, color in (("lines", LINE_COLOR), ("lines_float", FLOAT_COLOR), ("lines_sink", SINK_COLOR)):
        lines = made.get(name)
        if lines is not None:
            shader.uniform_float("color", color)
            lines.draw(shader)
    gpu.state.line_width_set(1.0)
    gpu.state.depth_test_set('NONE')
    gpu.state.blend_set('NONE')


@persistent
def _invalidate(*_args):
    clear_report()


@persistent
def _after_undo(*_args):
    _shape_cache.clear()
    _schedule()


@persistent
def _depsgraph_changed(scene, depsgraph):
    _stats["depsgraph_calls"] += 1
    if _preview is None or scene.name != _preview.scene_name:
        return
    settings = _settings(scene)
    watched = set()
    for obj in (settings.target, settings.source):
        if obj is not None:
            watched.add(obj)
            if obj.data is not None:
                watched.add(obj.data)
    if not watched:
        return
    for update in depsgraph.updates:
        if update.id.original in watched:
            if settings.source is not None and update.id.original in (
                    settings.source, settings.source.data):
                _shape_cache.clear()
            _schedule()
            return


def _preview_handlers():
    handlers = bpy.app.handlers
    return (
        (handlers.depsgraph_update_post, _depsgraph_changed),
        (handlers.undo_post, _after_undo),
        (handlers.redo_post, _after_undo),
        (handlers.load_pre, _invalidate),
    )


class ZK_OT_fondant_preview(bpy.types.Operator):
    bl_idname = "zk.fondant_preview"
    bl_label = "Preview Coverage"
    bl_description = ("Show the parts as 3D outlines and the gaps as orange patches on the target. "
                      "The preview stays live: it follows every setting and edit until cleared")

    @classmethod
    def poll(cls, context):
        settings = context.scene.ziggys_kitchen.fondant
        return (
            context.mode == 'OBJECT' and context.area is not None
            and context.area.type == 'VIEW_3D' and settings.target is not None
            and settings.source is not None and settings.source != settings.target
            and _source(settings, settings.source)
        )

    def execute(self, context):
        global _handle, _preview
        clear_report(context)
        _preview = _build(context.scene, context.evaluated_depsgraph_get(), may_unwrap=True)
        if _preview.error and not _preview.anchors:
            self.report({'WARNING'}, _preview.error)
        _handle = bpy.types.SpaceView3D.draw_handler_add(_draw_preview, (), 'WINDOW', 'POST_VIEW')
        for handlers, callback in _preview_handlers():
            handlers.append(callback)
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_fondant_clear(bpy.types.Operator):
    bl_idname = "zk.fondant_clear"
    bl_label = "Clear Preview"
    bl_description = "Stop the live preview"

    def execute(self, context):
        clear_report(context)
        return {'FINISHED'}


def _place(context, preview):
    source = _settings(context.scene).source
    collection = bpy.data.collections.new("Fondant")
    copies = []
    meshes = []
    try:
        context.scene.collection.children.link(collection)
        for anchor in preview.anchors:
            target_frame = Matrix((anchor.tangent, anchor.bitangent, anchor.normal)).transposed()
            matrix = (target_frame @ preview.source_frame).to_4x4()
            matrix.translation = Vector(anchor.position) - target_frame @ preview.contact
            copy = source.copy()
            copies.append(copy)
            copy.data = source.data.copy()
            meshes.append(copy.data)
            copy.animation_data_clear()
            copy.parent = None
            copy.constraints.clear()
            for prop in ("curve_parent", "base_scale", "curve_factor", "radius", "belongs_to_preset"):
                copy.pop(prop, None)
            if "GroupID" in copy:
                copy["GroupID"] = str(uuid4())
            copy.hide_select = copy.hide_viewport = copy.hide_render = False
            copy.lock_location = copy.lock_rotation = copy.lock_scale = (False, False, False)
            copy.matrix_world = matrix
            collection.objects.link(copy)
    except Exception:
        bpy.data.batch_remove(ids=(*copies, *meshes, collection))
        raise
    return collection


class ZK_OT_fondant_commit(bpy.types.Operator):
    bl_idname = "zk.fondant_commit"
    bl_label = "Place Parts"
    bl_description = "Create editable NMS parts in a new Fondant collection"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (
            _preview is not None and _preview.scene_name == context.scene.name
            and bool(_preview.anchors) and context.mode == 'OBJECT'
        )

    def invoke(self, context, event):
        flush(may_unwrap=True)
        if not self.poll(context):
            return {'CANCELLED'}
        if _preview.part_count >= 300:
            return context.window_manager.invoke_props_dialog(self, confirm_text="Place Parts")
        return self.execute(context)

    def draw(self, context):
        if self.poll(context):
            self.layout.label(text=f"Place {_preview.part_count} NMS parts?")

    def execute(self, context):
        flush(may_unwrap=True)
        if not self.poll(context):
            return {'CANCELLED'}
        preview = _preview
        try:
            collection = _place(context, preview)
        except (RuntimeError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        clear_report(context)
        self.report({'INFO'}, f"Placed {len(preview.anchors)} copies in {collection.name}")
        return {'FINISHED'}



def float_sink_lines(preview):
    """The panel's Float or Sink report (D2-1 decision 3), as (text, alert) lines."""
    info = preview.info
    if not info:
        return []
    lines = []
    for kind, color, edge, curve in (
            ("float", "pink", "edges up to {:.3f} m off the surface",
             "Why: the curve is too tight for the part (convex)"),
            ("sink", "red", "surface up to {:.3f} m through the part",
             "Why: the surface curves up into the part (concave)")):
        count = info[f"{kind}_count"]
        if not count:
            continue
        lines.append((f"{count} parts {kind} ({color}): " + edge.format(info[f"worst_{kind}"]), True))
        curved = info.get(f"{kind}_curved", count)
        if curved:
            lines.append((curve, False))
        if curved < count:     # 2026-12-11: only blame the curve where the curve is the cause
            some = f" ({count - curved} of them)" if curved else ""
            lines.append((f"Why{some}: tilted on uneven surface (an edge or a crease), not the curve",
                          False))
    hint = preview.scale_hint if lines else None
    if hint is not None:
        scale, checked, left = hint
        if checked is None:
            lines.append(("Checking a Scale that keeps the parts on the curve...", False))
        elif checked is True:
            lines.append((f"Scale {scale:.2f}: no part floats or sinks (checked)",
                          False))
        elif checked == "limit":
            lines.append((f"Checked down to Scale {scale:.2f}: smaller needs more parts than "
                          "Fondant can plan", False))
        else:
            lines.append((f"Checked down to Scale {scale:.2f}: parts still float or sink from "
                          "the curve", False))
    loops = info.get("loops") or []
    text = f"UV map: {info['islands']} island{'s' * (info['islands'] != 1)}"
    if loops:
        text += f", {len(loops)} closed loop{'s' * (len(loops) != 1)}"
    lines.append((text, False))
    return lines


def pole_line(preview):
    """The panel's Fill Poles line ("" when Fill Poles is off or did nothing to say); a cap too
    curved for flat parts is a warning (preview.warnings) instead."""
    info = preview.info or {}
    if not info.get("fill_poles"):
        return ""
    if info["pole_parts"]:
        caps = info["pole_caps"]
        return f"{info['pole_parts']} of them fill {caps} pole cap{'s' * (caps != 1)} (Fill Poles)"
    return "" if info["pole_error"] else "Fill Poles: no open pole caps"


def _draw_float_sink(layout, preview):
    for text, alert in float_sink_lines(preview):
        row = layout.row()
        row.alert = alert
        row.label(text=text, icon='ERROR' if alert else 'BLANK1')


def draw(layout, context):
    settings = context.scene.ziggys_kitchen.fondant
    layout.prop(settings, "target")
    layout.prop(settings, "fill_poles")
    layout.prop(settings, "source")
    layout.prop(settings, "axis")
    layout.prop(settings, "rotation")
    layout.prop(settings, "scale")
    layout.prop(settings, "overlap")
    layout.prop(settings, "arrangement")
    layout.prop(settings, "gap_fill")
    preview = _preview
    if preview is None or preview.scene_name != context.scene.name:
        layout.operator(ZK_OT_fondant_preview.bl_idname)
        return
    for warning in preview.warnings:
        layout.label(text=warning, icon='ERROR')
    if preview.error:
        layout.label(text=preview.error, icon='ERROR')
        if preview.needs_unwrap:
            layout.operator(ZK_OT_fondant_preview.bl_idname, text="Unwrap Target", icon='UV')
    else:
        layout.label(text=f"{len(preview.anchors)} placements, {preview.part_count} NMS parts")
        if preview.filled:
            layout.label(text=f"{preview.filled} of them close gaps enclosed by parts", icon='INFO')
        poles = pole_line(preview)
        if poles:
            layout.label(text=poles, icon='INFO')
        gaps = layout.row()
        gaps.alert = preview.missing > 0.0005
        gaps.label(text=f"{preview.missing:.1%} estimated uncovered (orange)")
        _draw_float_sink(layout, preview)
        if preview.simplified:
            layout.label(text="Many parts: outlines simplified", icon='INFO')
    layout.operator(ZK_OT_fondant_clear.bl_idname)
    layout.operator(ZK_OT_fondant_commit.bl_idname)


def register_properties():
    bpy.utils.register_class(ZK_PG_fondant)


def unregister_properties():
    bpy.utils.unregister_class(ZK_PG_fondant)


def register():
    bpy.utils.register_class(ZK_OT_fondant_preview)
    bpy.utils.register_class(ZK_OT_fondant_clear)
    bpy.utils.register_class(ZK_OT_fondant_commit)


def unregister():
    clear_report()
    bpy.utils.unregister_class(ZK_OT_fondant_commit)
    bpy.utils.unregister_class(ZK_OT_fondant_clear)
    bpy.utils.unregister_class(ZK_OT_fondant_preview)


