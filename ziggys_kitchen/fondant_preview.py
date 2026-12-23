"""Fondant sidebar controls and live viewport preview.

The preview stays on once started (Preview Coverage) and replans itself, after a short
pause, when a setting changes or the target / source is edited; Clear Preview, Place
Parts, collapsing the panel, switching tools or opening a file end it.

It shows the parts whole and shaded (fondant_solid.py; user, 2026-12-22: the wireframe was too
confusing with complex objects), pink where the surface drops away under one, and uncovered surface
in orange. Nothing is added to the scene for it.

Background cost (overhead rule): nothing while the preview is off. While it is on: one
POST_VIEW draw handler drawing cached GPU buffers (built once per plan, not per frame; it also
checks core.is_open, a small dict scan, to end the preview when the panel is collapsed); two save
handlers; one depsgraph_update_post handler that only compares the update ids against the target and source (no
scene walk); a one-shot timer per burst of changes, after 0.25 s of quiet, or as long as the last
plan took if that was longer (at most 1 s). fondant_uv caches the target's analysis and samples,
so a settings change replans only the cells; the cache is dropped with the preview. The temporary
unwrap of a target with no usable UV map runs only from a click (Preview Coverage, Unwrap Target,
Place Parts), never from the replan timer (crash in the user's test, 2026-12-11).

Cell fitting (2026-12-22, fondant_surface.py) sizes every part itself. It replaced Arrangement,
Fill Poles, Auto Turn, Mixed Sizes, the float / sink report and the checked Scale with its own
timer.

Areas (2026-12-22): Pick Area (fondant_pick.py) makes a patch object per picked area and add_areas
puts them on the saved list. Every area keeps its own part and settings: choosing one in the list
loads them, and while its patch is the Target every change is stored with it. The floating Flip Side
button is a gizmo whose poll is one comparison while the preview is off; it only redraws with the
viewport.

Redo (2026-12-22): an area remembers what was placed for it (fondant_link.py). When its settings no
longer match its parts the panel, the list and a floating button say so; Update Parts replaces them
(a button, not automatic: user, 2026-12-22), Redo Spot (fondant_spot.py) only the picked ones, with
the rest as cover. While a preview shows what would replace them, the old parts are hidden. Parts
moved, added or deleted by hand: every update asks.

Whole meshes (user, 2026-12-23: the redo has to work on those too): a Target that is no picked area
goes on the saved list when parts are first placed on it, and from then on is one like the others.
Its patch is the user's own mesh (whole), so nothing here may change or delete that.
"""

from dataclasses import dataclass
from time import perf_counter
from uuid import uuid4

import bpy
import numpy as np
from bpy.app.handlers import persistent
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty,
                       PointerProperty, StringProperty)
from mathutils import Matrix, Vector

from . import core
from . import (fondant_link, fondant_mix, fondant_pick, fondant_solid, fondant_spot, fondant_surface,
               fondant_uv)

KEY = "fondant"
TITLE = "Fondant"
ICON = 'MOD_ARRAY'
REPLAN_DELAY = 0.25          # seconds of quiet before a live replan ...
REPLAN_DELAY_MOST = 1.0      # ... more after a slow plan, up to this
GAP_CELLS = 20000            # most orange gap cells drawn
GAP_LIFT = 0.015             # gap cells drawn this share of the part's smaller side higher
MORE_OPEN = 0.005            # a UV map that leaves this much more of the surface open is worse
UNEVEN = 0.5                 # warn when less of the part's outward side than this is one flat face
PART_COLOR = (0.52, 0.76, 0.73)          # teal: outer face close to the surface
PROUD_COLOR = (0.98, 0.36, 0.86)         # pink: the surface drops away under it (a crease, a fold)
_preview = None
_handle = None
_batches = None
_shape_cache = {}
_stats = {"plans": 0, "shapes": 0, "depsgraph_calls": 0, "scheduled": 0, "seconds": 0.0}


@dataclass
class Preview:
    scene_name: str
    anchors: tuple = ()          # with their height steps, as they are placed
    source_frame: Matrix = None  # the part's own axes, scaled, as (along, across, outward)
    face: Vector = None          # center of its outer face, in that frame
    plate: object = None         # the outer face (fondant_surface.Plate) at the current Scale
    parts: object = None         # fondant_solid.Drawing
    gaps: object = None          # numpy (6M, 3) float32, orange gap cells as triangles
    missing: float = 0.0         # share of the surface no part hides
    group_parts: int = 1
    error: str = ""
    warnings: tuple = ()
    info: dict = None            # the planner's report (fondant_surface.plan_cells)
    needs_unwrap: bool = False   # no usable UV map and no cached unwrap: offer Unwrap Target
    scale: float = 1.0
    area: str = ""               # the saved area it is for, when parts were placed for that
    record: object = None        # ... and its list (fondant_link.Record)
    found: object = None         # ... and those parts as they are now (fondant_link.Found)
    gone: tuple = ()             # names of the parts it would replace
    spot: object = None          # fondant_spot.Spot: only this spot is redone
    map: str = ""                # the UV map it is planned from (fondant_uv.target_maps)

    @property
    def scene(self):
        return bpy.data.scenes.get(self.scene_name)

    @property
    def part_count(self):
        return len(self.anchors) * self.group_parts

    @property
    def ready(self):
        """Is there anything to place or replace?"""
        return not self.error and bool(self.anchors or self.gone)


def _settings(scene):
    return scene.ziggys_kitchen.fondant


def clear_report(context=None):
    global _preview, _handle, _batches
    fondant_pick.stop(context)
    fondant_spot.stop(context)
    ended, _preview = _preview, None
    _batches = None
    _shape_cache.clear()
    fondant_uv.clear_cache()
    fondant_link.clear_cache()
    if ended is not None and ended.scene is not None:
        _show_hidden(ended.scene)
        if ended.spot is not None:                 # the panel had the spot's settings
            _load(_settings(ended.scene))
    if bpy.app.timers.is_registered(_replan):
        bpy.app.timers.unregister(_replan)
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
    bpy.app.timers.register(_replan, first_interval=max(
        REPLAN_DELAY, min(REPLAN_DELAY_MOST, _stats["seconds"])))


# What every area keeps of its own.
KEPT = ("source", "axis", "turn", "scale", "overlap", "fill", "overhang", "follow", "flip")
_loading = False             # True while an area's settings are being put in the panel


def active_area(settings):
    """The saved area the panel is showing (its patch is the Target), or None."""
    if 0 <= settings.area_index < len(settings.areas):
        area = settings.areas[settings.area_index]
        if area.patch is not None and area.patch == settings.target:
            return area
    return None


def _store(settings, area):
    for name in KEPT:
        setattr(area, name, getattr(settings, name))


def _changed(group, _context):
    # The shape cache is keyed on source and axis; source edits clear it.
    if _loading or not hasattr(group, "areas"):    # (an area's own copy was written)
        return
    area = active_area(group)
    if area is not None and (_preview is None or _preview.spot is None):
        _store(group, area)                        # (while a spot is redone they are the spot's)
    _schedule()


def _answered(_settings, _context):
    """What to do with parts changed by hand: the preview shows it."""
    _schedule()


def _target_changed(settings, _context):
    """Another Target: the area it belongs to, or none."""
    if _loading:
        return
    _end_spot()
    index = next((k for k, area in enumerate(settings.areas)
                  if area.patch is not None and area.patch == settings.target), -1)
    if index != settings.area_index:
        settings.area_index = index
    if index < 0 and settings.flip:
        settings.flip = False                      # (it was the last target's)
    _schedule()


def _area_chosen(settings, _context):
    """An area was clicked in the list: its patch, part and settings."""
    if _loading or not 0 <= settings.area_index < len(settings.areas):
        return
    _end_spot()
    _load(settings)
    settings.redo_own, settings.redo_deleted = 'KEEP', 'LEAVE'
    _schedule()


def _end_spot():
    """Another area or target: the preview goes on for that, without the spot."""
    if _preview is not None:
        _preview.spot = None


def _load(settings):
    """The chosen area's patch, part and settings into the panel."""
    global _loading
    if not 0 <= settings.area_index < len(settings.areas):
        return
    area = settings.areas[settings.area_index]
    _loading = True
    try:
        settings.target = area.patch
        for name in KEPT:
            setattr(settings, name, getattr(area, name))
    finally:
        _loading = False


def _mesh(_settings, obj):
    return obj.type == 'MESH'


def _source(_settings, obj):
    return _mesh(_settings, obj) and bool(
        (obj.get("GroupID") and obj.get("child_cache"))
        if "GroupID" in obj else obj.get("ObjectID")
    )


class PartSettings:
    """The part and how it is laid: the panel's own, and a copy with every saved area."""
    source: PointerProperty(name="Source", type=bpy.types.Object, poll=_source, update=_changed)
    axis: EnumProperty(
        name="Outward Axis",
        description="The side of the part that faces out. Its flat face is laid flush with the target",
        items=tuple((sign + axis, sign + axis, "") for axis in "XYZ" for sign in "+-"),
        default="+Z",
        update=_changed,
    )
    turn: FloatProperty(
        name="Rotation", subtype='ANGLE', update=_changed,
        description="Turn the rows from the direction Fondant picks (0: the one that needs the "
        "fewest parts)")
    scale: FloatProperty(
        name="Scale", description="Scale of the largest parts. Fondant makes parts smaller where "
        "the surface bends or ends, always uniformly. (A part may be 2% larger to save a row, 3.5% in a redo)",
        min=0.05, max=20.0, soft_min=0.1, soft_max=5.0, default=1.0,
        step=10, precision=2, update=_changed)
    overlap: FloatProperty(
        name="Overlap", subtype='PERCENTAGE', min=0, max=50, default=5, update=_changed,
        description="How much neighboring parts overlap where the surface is flat enough. Higher "
        "uses more parts; gaps are closed at any Overlap")
    fill: FloatProperty(
        name="Gap Fill", subtype='PERCENTAGE', min=0, max=100, default=100, step=500,
        precision=0, update=_changed,
        description="100% covers everything. Lower leaves out parts that alone would only hide a "
        "sliver: under 5% of a full part at 50%, under 20% at 0%")
    overhang: FloatProperty(
        name="Overhang", subtype='PERCENTAGE', min=0, max=100, default=100, step=500,
        precision=0, update=_changed,
        description="Most of a part that may hang past the target's open edge. 100%: as much as it "
        "takes to cover everything. Lower: smaller parts along the edge, and slivers no part can "
        "reach stay open (orange). 0%: nothing past the edge")
    follow: BoolProperty(
        name="Follow Edges", default=True, update=_changed,
        description="Lay the parts next to the target's open edges along those edges, so they don't "
        "step along a slanted one. Off: one direction for all rows")
    flip: BoolProperty(
        name="Flip Side", default=False, update=_changed,
        description="Put the parts on the other side of the target")


def _renamed(area, _context):
    """Another name in the list: the patch and the collection of its parts take it too. A mesh of the
    user's own keeps its name."""
    global _loading
    patch = area.patch
    if _loading or patch is None:                  # (it is being put on the list)
        return
    collections = [area.collection] if area.collection is not None else (
        fondant_link.earlier(area, patch.name))
    name = area.name.strip() or patch.name
    if not area.whole:
        patch.name = name
        name = patch.data.name = patch.name        # (numbered if another object has it)
    for collection in collections:
        collection.name = f"Fondant {name}"
    _loading = True
    try:
        area.name = name
    finally:
        _loading = False


class ZK_PG_fondant_area(PartSettings, bpy.types.PropertyGroup):
    """One picked area: its patch, its part and its settings, and what was placed for it
    (fondant_link)."""
    name: StringProperty(
        name="Name", update=_renamed,
        description="Name in the list. The area's patch and the collection of its parts are renamed "
        "too; a whole mesh keeps its own name")
    listed: BoolProperty()                         # picked since areas keep a list of their parts
    patch: PointerProperty(type=bpy.types.Object)
    whole: BoolProperty()                          # the patch is the user's own mesh, a whole one
    collection: PointerProperty(type=bpy.types.Collection)
    placed: StringProperty()                       # the list of its parts
    placed_with: StringProperty()                  # the settings they were placed with ...
    placed_source: PointerProperty(type=bpy.types.Object)      # ... and that part
    placed_count: IntProperty()
    veiled: StringProperty()                       # its parts a preview has hidden


class ZK_PG_fondant(PartSettings, bpy.types.PropertyGroup):
    target: PointerProperty(name="Target", type=bpy.types.Object, poll=_mesh, update=_target_changed)
    areas: CollectionProperty(type=ZK_PG_fondant_area)
    area_index: IntProperty(
        name="Area", default=-1, update=_area_chosen,
        description="Show this area's patch, part and settings")
    redo_own: EnumProperty(
        name="Parts changed by hand", update=_answered,
        items=(("KEEP", "Keep", "They stay as they are. The new parts are laid around them"),
               ("REPLACE", "Replace", "They are replaced like all the others")), default="KEEP")
    redo_deleted: EnumProperty(
        name="Parts deleted by hand", update=_answered,
        items=(("LEAVE", "Leave Open", "What only they covered stays open"),
               ("COVER", "Cover Again", "Their place gets parts again")), default="LEAVE")
    # Pick Area (shown in the viewport only, while it runs)
    pick_tool: EnumProperty(
        name="Pick With", items=(("GROW", "Grow", ""), ("PAINT", "Paint", "")), default="GROW")
    pick_sharp: BoolProperty(name="Stop at Sharp Edges", default=True)
    pick_angle: FloatProperty(name="Sharp Edge", min=0, max=180, default=35)
    pick_material: BoolProperty(name="Stop at a New Material", default=False)
    pick_piece: BoolProperty(name="Same Piece", default=True)
    pick_brush: FloatProperty(name="Brush Size", min=1, max=1000, default=30)
    spot_brush: FloatProperty(name="Spot Brush Size", min=1, max=1000, default=8)      # (Redo Spot)
    # No longer used or shown; kept so older files load. rotation and gap_fill got new names
    # (turn, fill) because their values mean something else now.
    plan_from: EnumProperty(
        name="Plan from", items=(("UV", "UV Map", ""), ("FLAT", "Flat Panel", "")), default="UV")
    fill_poles: BoolProperty(name="Fill Poles", default=False)
    auto_turn: BoolProperty(name="Auto Turn", default=True)
    mixed_sizes: BoolProperty(name="Mixed Sizes", default=False)
    arrangement: EnumProperty(
        name="Arrangement", items=(("GRID", "Grid", ""), ("ROWS", "Rows", ""), ("FREE", "Free", "")),
        default="ROWS")
    rotation: FloatProperty(name="Rotation (old)", subtype='ANGLE')
    gap_fill: FloatProperty(name="Gap Fill (old)", subtype='PERCENTAGE', min=0, max=100, default=50)


def _source_shape(source, axis, depsgraph):
    """The source at Scale 1: its outer face (Plate), its frame and its Shape for the preview.

    Local coordinates are (along, across, outward), with the center of the outer face, the point
    an Anchor places, at the origin."""
    key = (source.as_pointer(), axis)
    if key in _shape_cache:
        return _shape_cache[key]
    _stats["shapes"] += 1
    evaluated = source.evaluated_get(depsgraph)
    _, _, object_scale = evaluated.matrix_world.decompose()
    frame = fondant_link.axes_of(axis) @ Matrix.Diagonal(object_scale)
    mesh = evaluated.to_mesh()
    try:
        mesh.calc_loop_triangles()
        if not len(mesh.loop_triangles):
            raise ValueError("The source has no faces")
        co = np.empty(len(mesh.vertices) * 3, np.float64)
        mesh.vertices.foreach_get("co", co)
        points = co.reshape(-1, 3) @ np.array(frame, np.float64).T
        if min(np.ptp(points[:, 0]), np.ptp(points[:, 1])) <= 1e-6:
            raise ValueError("The source is flat across the chosen Outward Axis")
        triangles = np.empty(len(mesh.loop_triangles) * 3, np.int32)
        mesh.loop_triangles.foreach_get("vertices", triangles)
        plate = fondant_surface.outer_plate(points, triangles.reshape(-1, 3))
        shape = fondant_solid.shape_of(mesh, Matrix.Translation(-Vector(plate.center)) @ frame.to_4x4())
    finally:
        evaluated.to_mesh_clear()
    _shape_cache.clear()
    _shape_cache[key] = shape = (plate, frame, shape)
    return shape


def _drawing(anchors, before, proud, shape, scale):
    """The planned parts to draw. before: the anchors without their height steps."""
    if not anchors:
        return None
    frame = np.array([(a.tangent, a.bitangent, a.normal) for a in anchors]).transpose(0, 2, 1)
    size = np.array([a.size for a in anchors])[:, None, None] * scale
    position = np.array([a.position for a in anchors])
    raised = np.linalg.norm(position - np.array([a.position for a in before]), axis=1)
    colors = np.where(np.asarray(proud, bool)[:, None], fondant_solid.tones(PROUD_COLOR, len(anchors)),
                      fondant_solid.tones(PART_COLOR, len(anchors)))
    return fondant_solid.Drawing(shape, np.concatenate([frame * size, position[..., None]], 2), colors,
                                 np.round(raised / fondant_mix.STEP))


def _gap_cells(result, lift):
    """Orange gap cells: one quad (two triangles) per uncovered sample, in its surface cell."""
    stride = max(1, (len(result.uncovered) + GAP_CELLS - 1) // GAP_CELLS)
    shown = result.uncovered[::stride]
    if not shown:
        return np.empty((0, 3), np.float32)
    center = np.array([s.position for s in shown]) + np.array([s.normal for s in shown]) * lift
    axes = np.asarray(result.gap_axes, np.float64)[::stride]      # the cell's U and V edges
    u, v = axes[:, 0] / 2, axes[:, 1] / 2
    corners = (center - u - v, center + u - v, center + u + v, center - u + v)
    return np.stack([corners[k] for k in (0, 1, 2, 0, 2, 3)], axis=1).reshape(-1, 3).astype(np.float32)


def skip_share(fill):
    """Gap Fill % -> the share of a full part below which a part that alone hides so little is
    left out: 100% (default) -> 0, 75% -> 1.25%, 50% -> 5%, 0% -> 20%."""
    return 0.2 * (1 - max(0.0, min(100.0, fill)) / 100) ** 2


def _plan(settings, maps, plate, **redo):
    """The plan from the map that needs the fewest parts: (Coverage, warnings, map name). maps: as
    fondant_uv.target_maps. A map that leaves clearly more of the surface open loses. redo: the parts
    that are there already (fondant_surface.plan_cells)."""
    best, error, counts = None, None, []
    for name, V, T, UV, warnings in maps:
        if settings.flip:
            T, UV = T[:, ::-1], UV[:, ::-1]
        try:
            result = fondant_surface.plan_cells(
                V, T, UV, plate, overlap=settings.overlap / 100, rotation=settings.turn,
                skip=skip_share(settings.fill), overhang=settings.overhang / 100,
                follow=settings.follow, **redo)
        except ValueError as reason:
            error = error or reason
            continue
        counts.append((name, len(result.anchors)))
        if best is not None:
            more_open = result.info["missing"] - best[1].info["missing"]
            if more_open > MORE_OPEN or (more_open > -MORE_OPEN
                                         and len(result.anchors) >= len(best[1].anchors)):
                continue
        best = name, result, warnings
    if best is None:
        raise error
    name, result, warnings = best
    if len(counts) > 1:
        result.info["maps"] = name, dict(counts)
    return result, warnings, name


def _redo(scene, settings, preview):
    """When parts were placed for this area: which of them a redo replaces (preview.gone) and what
    the plan has to know about the others (arguments for plan_cells)."""
    preview.area, preview.record, preview.found, preview.gone = "", None, None, ()
    area = active_area(settings)
    record = fondant_link.read(area)
    if record is None:
        preview.spot = None
        return {}
    found = fondant_link.find(scene, area, record)
    if not found.parts:                            # all deleted: place them as if for the first time
        preview.spot = None
        return {}
    preview.area, preview.record, preview.found = area.name, record, found
    axes, spot = record.axes, preview.spot
    if spot is not None:
        stay = [obj for obj in found.parts if obj.name not in spot.names]
        only = spot.faces, spot.points, spot.reach
        leave = ()
    else:
        stay = found.by_hand if settings.redo_own == 'KEEP' else []
        only = None
        leave = (fondant_link.places_of(record, found.deleted, found.parts)
                 if settings.redo_deleted == 'LEAVE' else ())
    names = {obj.name for obj in stay}
    preview.gone = tuple(obj.name for obj in found.parts if obj.name not in names)
    return {"cover": fondant_link.faces_of(stay, axes, settings.axis), "leave": leave, "only": only}


def _hide_replaced(scene, settings, preview):
    """While the preview shows what a redo would put there, the parts it replaces are out of the way."""
    view_layer = _view_layer(scene)
    for area in settings.areas:
        if preview.ready and preview.area and area == active_area(settings):
            fondant_link.veil(area, [scene.objects[name] for name in preview.gone], view_layer)
        else:
            fondant_link.unveil(area, view_layer)


def _show_hidden(scene):
    """Show every part a preview has hidden."""
    for area in _settings(scene).areas:
        fondant_link.unveil(area, _view_layer(scene))


def _view_layer(scene):
    view_layer = bpy.context.view_layer if bpy.context.scene == scene else None
    return view_layer or scene.view_layers[0]


def _build(scene, depsgraph, may_unwrap=False, preview=None):
    """(Re)plan the preview for the scene's current Fondant settings. may_unwrap: a click may run
    the temporary unwrap of a target with no usable UV map; the replan timer may not."""
    global _batches
    settings = _settings(scene)
    target, source = settings.target, settings.source
    preview = preview or _preview or Preview(scene.name)
    preview.scene_name = scene.name
    _batches = None
    preview.anchors, preview.error, preview.needs_unwrap = (), "", False
    preview.parts = preview.gaps = None
    preview.warnings, preview.info, preview.scale = (), None, settings.scale
    preview.area, preview.record, preview.found, preview.gone = "", None, None, ()
    if target is None or source is None:
        preview.error = "Pick a target and a source"
    elif source == target or not _source(settings, source):
        preview.error = "The source must be an NMS part or combined group, not the target"
    if preview.error:
        _hide_replaced(scene, settings, preview)
        return preview
    started = perf_counter()
    try:
        plate, frame, shape = _source_shape(source, settings.axis, depsgraph)
        plate = plate.scaled(settings.scale)
        redo = _redo(scene, settings, preview)
        maps = fondant_uv.target_maps(target, depsgraph, may_unwrap)
        if preview.spot is not None:               # a spot stays on the map its area was laid out by
            maps = [each for each in maps if each[0] == preview.record.map] or maps
        result, warnings, preview.map = _plan(settings, maps, plate, **redo)
    except fondant_uv.NeedsUnwrap as missing:
        preview.error, preview.needs_unwrap = str(missing), True
    except ValueError as error:
        preview.error = str(error)
    else:
        _stats["plans"] += 1
        if plate.flat < UNEVEN:
            warnings.append(f"Only {plate.flat:.0%} of this side of the part is flat: try another "
                            "Outward Axis")
        preview.info, preview.warnings = result.info, tuple(warnings)
        preview.anchors = fondant_mix.step_heights(result.anchors, plate, redo.get("cover", ()))[0]
        preview.source_frame, preview.plate = frame * settings.scale, plate
        preview.face = Vector(plate.center)
        preview.parts = _drawing(preview.anchors, result.anchors, result.info["proud"], shape,
                                 settings.scale)
        preview.gaps = _gap_cells(result, plate.smaller * GAP_LIFT)
        preview.missing = result.info["missing"]
        preview.group_parts = max(1, int(source.get("part_count", 1)))
    _hide_replaced(scene, settings, preview)
    _stats["seconds"] = perf_counter() - started
    return preview


def _replan(may_unwrap=False):
    if _preview is None:
        return None
    scene = _preview.scene
    if scene is None:
        clear_report()
        return None
    _build(scene, _view_layer(scene).depsgraph, may_unwrap)
    core.tag_redraw()
    return None


def flush(may_unwrap=False):
    """Run a pending live replan now (before Place Parts and in tests). may_unwrap: called from a
    click (Place Parts), so the temporary unwrap may run."""
    if bpy.app.timers.is_registered(_replan):
        bpy.app.timers.unregister(_replan)
        _replan(may_unwrap)


def _gap_batch(preview):
    from gpu_extras.batch import batch_for_shader
    shader = core._shader()
    if shader is None or preview.gaps is None or not len(preview.gaps):
        return shader, None
    return shader, batch_for_shader(shader, 'TRIS', {"pos": preview.gaps})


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
    if preview.parts is None and preview.gaps is None:
        return
    if _batches is None:
        _batches = _gap_batch(preview)
    import gpu
    depth_mask = gpu.state.depth_mask_get()
    gpu.state.depth_test_set('LESS_EQUAL')
    gpu.state.depth_mask_set(True)
    try:
        if preview.parts is not None:
            preview.parts.draw(context.region_data)
        gpu.state.depth_mask_set(False)
        shader, gaps = _batches
        if gaps is not None:
            gpu.state.blend_set('ALPHA')
            shader.bind()
            shader.uniform_float("color", (1.0, 0.42, 0.05, 0.65))
            gaps.draw(shader)
    finally:
        gpu.state.depth_mask_set(depth_mask)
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
def _before_save(*_args):
    """No file is saved with parts hidden by a preview."""
    if _preview is not None and _preview.scene is not None:
        _show_hidden(_preview.scene)


@persistent
def _after_save(*_args):
    if _preview is not None and _preview.scene is not None:
        _hide_replaced(_preview.scene, _settings(_preview.scene), _preview)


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
        (handlers.save_pre, _before_save),
        (handlers.save_post, _after_save),
    )


class ZK_OT_fondant_preview(bpy.types.Operator):
    bl_idname = "zk.fondant_preview"
    bl_label = "Preview Coverage"
    bl_description = ("Show the parts on the target, and the gaps as orange patches. "
                      "The preview stays live: it follows every setting and edit until cleared. "
                      "Parts it would replace are hidden meanwhile")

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
        start_preview(context)
        if _preview.error and not _preview.anchors:
            self.report({'WARNING'}, _preview.error)
        return {'FINISHED'}


def start_preview(context, spot=None):
    """The live preview of the panel's settings; spot: of this spot (fondant_spot.Spot) of the area
    only. From a click only (it may unwrap the target)."""
    global _handle, _preview
    clear_report(context)
    settings = _settings(context.scene)
    settings.redo_own, settings.redo_deleted = 'KEEP', 'LEAVE'     # (asked every time)
    for area in settings.areas:                    # (areas picked before 2026-12-22 have one map)
        if area.patch is not None and not area.whole:
            fondant_pick.add_fresh_map(area.patch.data)
        if not area.placed:
            fondant_link.adopt(context.scene, area)
    preview = Preview(context.scene.name, spot=spot)
    _preview = _build(context.scene, context.evaluated_depsgraph_get(), may_unwrap=True, preview=preview)
    _handle = bpy.types.SpaceView3D.draw_handler_add(_draw_preview, (), 'WINDOW', 'POST_VIEW')
    for handlers, callback in _preview_handlers():
        if callback not in handlers:
            handlers.append(callback)
    core.tag_redraw(context)


def add_areas(context, patches):
    """Pick Area is done: its patches on the saved list, each starting with the panel's part and
    settings, and the first (largest) one shown and previewed."""
    if not patches:
        return
    settings = _settings(context.scene)
    first = len(settings.areas)
    for patch in patches:
        area = settings.areas.add()
        area.name, area.patch, area.listed = patch.name, patch, True
        _store(settings, area)
        area.flip = False                          # (the patch faces the side it was picked from)
    settings.area_index = first
    if settings.source is not None and settings.source != settings.target:
        start_preview(context)


class ZK_OT_fondant_clear(bpy.types.Operator):
    bl_idname = "zk.fondant_clear"
    bl_label = "Clear Preview"
    bl_description = "Stop the live preview"

    def execute(self, context):
        clear_report(context)
        return {'FINISHED'}


class ZK_OT_fondant_area_remove(bpy.types.Operator):
    bl_idname = "zk.fondant_area_remove"
    bl_label = "Remove Area"
    bl_description = "Remove this area and its patch from the file. Parts already placed stay"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def description(cls, context, _properties):
        settings = _settings(context.scene)
        if 0 <= settings.area_index < len(settings.areas) and settings.areas[settings.area_index].whole:
            return ("Take this mesh off the list. The mesh stays, and so do the parts placed on it, but "
                    "they can't be updated from here any more")
        return cls.bl_description

    @classmethod
    def poll(cls, context):
        settings = context.scene.ziggys_kitchen.fondant
        return 0 <= settings.area_index < len(settings.areas) and context.mode == 'OBJECT'

    def execute(self, context):
        settings = _settings(context.scene)
        index = settings.area_index
        area = settings.areas[index]
        patch = None if area.whole else area.patch         # (never the user's own mesh)
        shown = active_area(settings) is not None
        if shown:
            clear_report(context)
        settings.area_index = -1
        settings.areas.remove(index)
        if patch is not None:
            mesh = patch.data
            bpy.data.batch_remove(ids=(patch, mesh) if mesh.users <= 1 else (patch,))
        if settings.areas:
            settings.area_index = min(index, len(settings.areas) - 1)
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_UL_fondant_areas(bpy.types.UIList):
    """Name (double-click to rename) and part of every saved area or whole mesh, and whether its placed
    parts still match its settings."""
    bl_idname = "ZK_UL_fondant_areas"

    def draw_item(self, _context, layout, _data, item, _icon, _active, _property, _index=0, _flag=0):
        row = layout.split(factor=0.55)
        row.prop(item, "name", text="", emboss=False,
                 icon='ERROR' if item.patch is None else 'OUTLINER_OB_MESH' if item.whole else 'MESH_GRID')
        part = row.row()
        if item.patch is not None and out_of_date(item):
            part.alert = True
            part.label(text="Out of date", icon='FILE_REFRESH')
            return
        part.active = False
        part.label(text=("Mesh deleted" if item.whole else "Patch deleted") if item.patch is None
                   else item.source.name if item.source is not None else "No part yet")


# ------------------------------------------------------------------ placing and replacing
def out_of_date(area):
    """What of the area's settings its placed parts don't show (names; nothing placed: none)."""
    if area is None:
        return []
    return fondant_link.changes(area, KEPT) or (
        [fondant_link.EARLIER] if fondant_link.earlier(area) else [])


def is_placed(area):
    return area is not None and bool(area.placed or fondant_link.earlier(area))


def commit_label(context):
    """What the button that places the parts will do."""
    if _preview is not None:
        return "Replace Spot" if _preview.spot is not None else (
            "Update Parts" if _preview.area else "Place Parts")
    return "Update Parts" if is_placed(active_area(_settings(context.scene))) else "Place Parts"


def _copies(preview, source, collection):
    """The planned parts as editable copies of the source."""
    copies, meshes = [], []
    try:
        for anchor in preview.anchors:
            target_frame = Matrix((anchor.tangent, anchor.bitangent, anchor.normal)).transposed()
            target_frame = target_frame * anchor.size      # (uniform only)
            matrix = (target_frame @ preview.source_frame).to_4x4()
            matrix.translation = Vector(anchor.position) - target_frame @ preview.face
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
        bpy.data.batch_remove(ids=(*copies, *meshes))
        raise
    return copies


def _whole_mesh(settings):
    """Parts were placed on a Target that is not on the saved list: put it there, as a whole mesh, so
    they can be updated and redone."""
    global _loading
    area = settings.areas.add()
    area.name, area.patch, area.whole, area.listed = settings.target.name, settings.target, True, True
    _store(settings, area)
    _loading = True                                # (the panel shows it already)
    try:
        settings.area_index = len(settings.areas) - 1
    finally:
        _loading = False
    return area


def _collection_for(scene, area, target):
    """Where the parts go: with the area's others, else a new collection. (collection, is it new)"""
    here = {scene.collection, *scene.collection.children_recursive}
    if area is not None and area.collection in here:
        return area.collection, False
    collection = bpy.data.collections.new(f"Fondant {(area or target).name}")
    scene.collection.children.link(collection)
    return collection, True


def _place(context, preview):
    """Put the planned parts in the scene, in place of those the preview would replace. Returns
    (collection, parts placed, parts replaced)."""
    scene, settings = context.scene, _settings(context.scene)
    area = active_area(settings)
    old = [scene.objects[name] for name in preview.gone]
    _show_hidden(scene)
    collection, new = _collection_for(scene, area, settings.target)
    try:
        copies = _copies(preview, settings.source, collection)
    except Exception:
        if new:
            bpy.data.collections.remove(collection)
        raise
    if area is None:
        area = _whole_mesh(settings)
    _remember(area, preview, settings, copies)
    area.collection = collection
    if old:
        meshes = {obj.data for obj in old if obj.data is not None and obj.data.users == 1}
        emptied = {each for obj in old for each in obj.users_collection} - {collection}
        count = len(old)
        bpy.data.batch_remove(ids=(*old, *meshes))
        for each in emptied:                       # (a second set of parts from before the list)
            if each.name.startswith("Fondant ") and not each.objects and not each.children:
                bpy.data.collections.remove(each)
        return collection, len(copies), count
    return collection, len(copies), 0


def _remember(area, preview, settings, copies):
    """The area's list after placing: the new parts, and what stays of the old list."""
    was, found, spot = preview.record, preview.found, preview.spot
    record = fondant_link.Record(preview.map, area.patch.matrix_world.copy())
    gone = set(preview.gone)
    if found is not None:
        record.kinds = [list(kind) for kind in was.kinds]
        stay = [obj for obj in found.parts if obj.name not in gone]
        if spot is not None:                       # the rest of the area is as it was
            record.map = was.map
            for obj in stay:
                part = found.marks.get(obj.name)
                if part is not None:
                    record.parts.append([obj.name, *part[1:]])
            record.parts += [part for part in found.deleted if not spot.fills(record.matrix(part))]
        else:
            for obj in stay:                       # (what the user chose to keep)
                part = found.marks.get(obj.name)
                kind, axis, color = was.kinds[part[1]] if part else (
                    None, was.axes.get(fondant_link.kind_of(obj), settings.axis), None)
                record.add(obj, axis, fondant_link.OWN, color)
            if settings.redo_deleted == 'LEAVE':
                record.parts += found.deleted
    for obj in copies:
        record.add(obj, settings.axis, fondant_link.OWN if spot is not None else fondant_link.PLANNED)
    record.write(area)
    if spot is None:
        area.placed_with, area.placed_source = fondant_link.signature(settings, KEPT), settings.source
    else:                                          # the settings were the spot's, not the area's
        for name, value in fondant_link.as_placed(area, KEPT).items():
            setattr(area, name, value)


def questions(preview):
    """What a redo has to ask: (text, property) lines about the parts changed by hand."""
    found = preview.found
    if found is None or preview.spot is not None:
        return []
    lines = []
    if found.by_hand:
        what = [f"{len(parts)} {text}" for parts, text in (
            (found.moved, "moved by hand"), (found.added, "added by hand"),
            (found.own, "kept or redone before")) if parts]
        lines.append(("Parts " + ", ".join(what), "redo_own"))
    if found.deleted:
        count = len(found.deleted)
        lines.append((f"{count} part{'s' * (count != 1)} deleted by hand", "redo_deleted"))
    return lines


def draw_questions(layout, settings, preview):
    for text, name in questions(preview):
        layout.label(text=text)
        layout.row().prop(settings, name, expand=True)
    count = preview.found.recolored if preview.found is not None and preview.gone else 0
    if count and preview.spot is None:
        layout.label(text=f"{count} recolored: new parts get the Source's color", icon='ERROR')


class ZK_OT_fondant_commit(bpy.types.Operator):
    bl_idname = "zk.fondant_commit"
    bl_label = "Place Parts"
    bl_description = "Create editable NMS parts in a new Fondant collection"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def description(cls, context, _properties):
        label = commit_label(context)
        if label == "Update Parts":
            return ("Replace this area's placed parts with new ones that match its settings. Asks about "
                    "parts changed by hand")
        if label == "Replace Spot":
            return "Replace the picked parts with the ones shown. The area's other parts stay"
        return cls.bl_description

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT':
            return False
        if _preview is not None:
            return _preview.scene_name == context.scene.name and _preview.ready
        settings = _settings(context.scene)
        return is_placed(active_area(settings)) and settings.source is not None

    asked = False                       # invoke has planned it (and asked) already

    def _planned(self, context):
        """The preview, up to date; started first when it is not on. The parts already there may have
        been changed since it was planned: nothing watches those."""
        if _preview is None:
            start_preview(context)
        elif _preview.area and not self.asked:
            _schedule()
        flush(may_unwrap=True)
        if self.poll(context):
            return True
        self.report({'WARNING'}, _preview.error if _preview is not None and _preview.error
                    else "Nothing to place")
        return False

    def invoke(self, context, event):
        if not self._planned(context):
            return {'CANCELLED'}
        recolored = _preview.found.recolored if _preview.found is not None and not _preview.spot else 0
        self.asked = True
        if questions(_preview) or recolored or _preview.part_count >= 300:
            return context.window_manager.invoke_props_dialog(self, width=360, title=commit_label(context),
                                                              confirm_text=commit_label(context))
        return self.execute(context)

    def draw(self, context):
        if self.poll(context) and _preview is not None:
            draw_questions(self.layout, _settings(context.scene), _preview)
            text = f"Place {_preview.part_count} NMS parts"
            if _preview.gone:
                text += f" in place of {len(_preview.gone)} placements"
            self.layout.label(text=text)

    def execute(self, context):
        if not self._planned(context):
            return {'CANCELLED'}
        try:
            collection, placed, replaced = _place(context, _preview)
        except (RuntimeError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        clear_report(context)
        self.report({'INFO'}, f"Replaced {replaced} copies with {placed} in {collection.name}" if replaced
                    else f"Placed {placed} copies in {collection.name}")
        return {'FINISHED'}


def report_lines(preview):
    """The panel's report on the planned parts, as (text, alert) lines."""
    info = preview.info
    lines = [(f"{len(preview.anchors)} placements, {preview.part_count} NMS parts", False),
             (f"{preview.missing:.2%} of the {'spot' if preview.spot is not None else 'surface'} "
              "uncovered (orange)", preview.missing > 0.0005)]
    if preview.gone:
        lines.insert(1, (f"In place of {len(preview.gone)} (hidden for now)", False))
    small, large = info["smallest"] * preview.scale, info["largest"] * preview.scale
    if preview.anchors:
        lines.append((f"Part scale {small:.2f} to {large:.2f}" if f"{small:.2f}" != f"{large:.2f}"
                      else f"Part scale {small:.2f}", False))
    if "maps" in info:
        used, counts = info["maps"]
        own, fresh = counts[""], counts[fondant_uv.FRESH]
        lines.append((f"Laid out by a fresh unwrap ({own} parts with the model's UV map)" if used
                      else f"Laid out by the model's UV map ({fresh} parts with a fresh unwrap)", False))
    if "stepped" in info:                          # (user, 2026-12-22: it worked only for part of a mesh)
        out, edged = info["stepped"]
        lines.append(("Follow Edges left out" + (f" on {out} of {edged} UV islands" if edged > 1 else "")
                      + f": over {fondant_surface.COSTLY:g}x the parts", False))
    count = info["proud_count"]
    if count:
        lines.append((f"{count} part{'s' * (count != 1)} (pink) up to {info['worst_standoff']:.2f} m "
                      "off the surface, at creases or folds", True))
    if preview.parts is not None and preview.parts.simplified:
        lines.append(("Shown simplified, placed in full", False))
    if fondant_solid.broken():
        lines.append(("This graphics card can't show the parts", True))
    return lines


# ------------------------------------------------------------------ floating buttons
# Like The Broom's Sweep: a gizmo fires on the mouse PRESS, so a button's operator waits for the
# release. They sit in the lower-right corner, above Order Up! and Sweep when those are showing, and
# step aside for the Kitchen Window D-pad: Flip Side while the preview is on (the arrows next to Target
# do the same), and over it the button that places or updates the parts, also without the preview
# when the area's parts are out of date.
BUTTON_W, BUTTON_H, BUTTON_GAP = 152, 36, 8        # px at UI scale 1


def _room(context):
    from . import broom
    return core.is_open(KEY) and not broom._dpad_up(context)


def show_flip(context):
    if _preview is None or context.scene.name != _preview.scene_name:
        return False
    return _room(context)


def show_commit(context):
    if _preview is not None:
        return context.scene.name == _preview.scene_name and _preview.ready and _room(context)
    return (_room(context) and context.mode == 'OBJECT' and fondant_pick._picking is None
            and fondant_spot._picking is None and bool(out_of_date(active_area(_settings(context.scene))))
            and ZK_OT_fondant_commit.poll(context))


def button_rect(context, region, place):
    """(x, y, w, h) in region pixels of the first (0) or second (1) button from below."""
    from . import broom, the_pass
    ui = max(context.preferences.system.ui_scale, 0.5)
    x, y, w, h = the_pass.button_rect(context, region)
    right = x + w
    if broom.show_button(context):
        x, y, w, h = broom.button_rect(context, region)
        y += h + BUTTON_GAP * ui
    elif broom._pass_button_showing(context):
        y += h + BUTTON_GAP * ui
    y += place * (BUTTON_H + BUTTON_GAP) * ui
    return right - BUTTON_W * ui, y, BUTTON_W * ui, BUTTON_H * ui


def flip_rect(context, region):
    return button_rect(context, region, 0)


def commit_rect(context, region):
    return button_rect(context, region, 1 if show_flip(context) else 0)


class _OnRelease:
    """An operator behind a floating button: it acts when the mouse is released on the button."""

    def invoke(self, context, event):
        if event.value == 'RELEASE':
            return self._released(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            return self._released(context, event)
        return {'RUNNING_MODAL'}

    def _released(self, context, event):
        x, y, w, h = self.rect(context, context.region)
        if not (x <= event.mouse_region_x <= x + w and y <= event.mouse_region_y <= y + h):
            return {'CANCELLED'}
        return self.execute(context)


class ZK_OT_fondant_flip(_OnRelease, bpy.types.Operator):
    bl_idname = "view3d.zk_fondant_flip"
    bl_label = "Flip Side"
    bl_description = "Put the parts on the other side of the target"
    bl_options = {'UNDO', 'INTERNAL'}

    @staticmethod
    def rect(context, region):
        return flip_rect(context, region)

    def execute(self, context):
        settings = _settings(context.scene)
        settings.flip = not settings.flip
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_fondant_commit_button(_OnRelease, bpy.types.Operator):
    bl_idname = "view3d.zk_fondant_commit"
    bl_label = "Place Parts"
    bl_options = {'INTERNAL'}                      # (the operator it calls makes the undo step)

    @classmethod
    def description(cls, context, properties):
        return ZK_OT_fondant_commit.description(context, properties)

    @staticmethod
    def rect(context, region):
        return commit_rect(context, region)

    def execute(self, context):
        if ZK_OT_fondant_commit.poll(context):
            bpy.ops.zk.fondant_commit('INVOKE_DEFAULT')
        return {'FINISHED'}


class _Button:
    """A floating button (gizmo): a pill with a label."""

    def setup(self):
        self.use_draw_modal = False

    def test_select(self, context, location):
        if not self.shown(context):
            return -1
        x, y, w, h = self.rect(context, context.region)
        return 0 if x <= location[0] <= x + w and y <= location[1] <= y + h else -1

    def draw(self, context):
        if not self.shown(context):
            return
        from . import dpad, the_pass
        ui = max(context.preferences.system.ui_scale, 0.5)
        x, y, w, h = self.rect(context, context.region)
        alpha = 1.0 if self.is_highlight else 0.85
        label, dark, bright = self.look(context)
        the_pass._draw_2d(the_pass._pill(x - 1, y - 1, w + 2, h + 2), (0.0, 0.0, 0.0, 0.5 * alpha))
        the_pass._draw_2d(the_pass._pill(x, y, w, h), (*(bright if self.is_highlight else dark), alpha))
        dpad._text(x + w / 2, y + h / 2, label, (1.0, 1.0, 1.0, alpha), 14 * ui, centre=True)


TEAL = (0.10, 0.52, 0.50), (0.17, 0.58, 0.55)
AMBER = (0.72, 0.38, 0.05), (0.82, 0.46, 0.10)     # the placed parts are out of date


class ZK_GT_fondant_flip(_Button, bpy.types.Gizmo):
    bl_idname = "ZK_GT_fondant_flip"
    shown, rect = staticmethod(show_flip), staticmethod(flip_rect)

    def look(self, _context):
        return ("Flip Side", *TEAL)


class ZK_GT_fondant_commit(_Button, bpy.types.Gizmo):
    bl_idname = "ZK_GT_fondant_commit"
    shown, rect = staticmethod(show_commit), staticmethod(commit_rect)

    def look(self, context):
        stale = out_of_date(active_area(_settings(context.scene)))
        return (commit_label(context), *(AMBER if stale else TEAL))


class ZK_GGT_fondant_flip(bpy.types.GizmoGroup):
    bl_idname = "ZK_GGT_fondant_flip"
    bl_label = "Fondant: Buttons"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'PERSISTENT', 'SHOW_MODAL_ALL'}

    @classmethod
    def poll(cls, context):
        try:
            if _preview is None and not core.is_open(KEY):
                return False
            _look_for_strays(context)
            return show_flip(context) or show_commit(context)
        except Exception:
            return False

    def setup(self, context):
        for gizmo, operator in ((ZK_GT_fondant_flip, ZK_OT_fondant_flip),
                                (ZK_GT_fondant_commit, ZK_OT_fondant_commit_button)):
            self.gizmos.new(gizmo.bl_idname).target_set_operator(operator.bl_idname)


# ------------------------------------------------------------------ the panel
def _look_for_strays(context):
    """Undo can bring back a moment when a preview had parts hidden: show them again."""
    if _preview is None and any(area.veiled for area in _settings(context.scene).areas) and (
            not bpy.app.timers.is_registered(_show_strays)):
        bpy.app.timers.register(_show_strays, first_interval=0.0)


def _show_strays():
    if _preview is None:
        _show_hidden(bpy.context.scene)
        core.tag_redraw()
    return None


def draw(layout, context):
    settings = context.scene.ziggys_kitchen.fondant
    preview = _preview if _preview is not None and _preview.scene_name == context.scene.name else None
    spot = preview.spot if preview is not None else None
    _look_for_strays(context)
    if fondant_pick._picking is not None or fondant_spot._picking is not None:
        layout.label(text="Picking in the viewport", icon='RESTRICT_SELECT_OFF')
    else:
        layout.operator(fondant_pick.ZK_OT_fondant_pick.bl_idname, icon='RESTRICT_SELECT_OFF')
    if settings.areas:
        row = layout.row()
        row.template_list(ZK_UL_fondant_areas.bl_idname, "", settings, "areas", settings, "area_index",
                          rows=3)
        row.operator(ZK_OT_fondant_area_remove.bl_idname, text="", icon='REMOVE')
        if 0 <= settings.area_index < len(settings.areas):
            layout.prop(settings.areas[settings.area_index], "name")
    area = active_area(settings)
    placed = is_placed(area)
    if spot is not None:
        layout.label(text=spot.text, icon='BRUSH_DATA')
        layout.label(text="These settings are for the spot only")
    elif placed:
        stale = out_of_date(area)
        row = layout.row()
        row.alert = bool(stale)
        row.label(text="Out of date: " + ", ".join(stale) if stale
                  else f"{area.placed_count} placements, up to date",
                  icon='ERROR' if stale else 'CHECKMARK')
    row = layout.row(align=True)
    row.prop(settings, "target")
    row.prop(settings, "flip", text="", icon='ARROW_LEFTRIGHT')
    for name in ("source", "axis", "turn", "scale", "overlap", "fill", "overhang", "follow"):
        layout.prop(settings, name)
    if preview is None:
        layout.operator(ZK_OT_fondant_preview.bl_idname)
    else:
        for warning in preview.warnings:
            layout.label(text=warning, icon='ERROR')
        if preview.error:
            layout.label(text=preview.error, icon='ERROR')
            if preview.needs_unwrap:
                layout.operator(ZK_OT_fondant_preview.bl_idname, text="Unwrap Target", icon='UV')
        else:
            for text, alert in report_lines(preview):
                row = layout.row()
                row.alert = alert
                row.label(text=text)
            draw_questions(layout, settings, preview)
        layout.operator(ZK_OT_fondant_clear.bl_idname,
                        text="Clear Preview" if spot is None else "Cancel Spot")
    if preview is not None or placed:
        layout.operator(ZK_OT_fondant_commit.bl_idname, text=commit_label(context))
    if placed and spot is None:
        layout.operator(fondant_spot.ZK_OT_fondant_spot.bl_idname, icon='BRUSH_DATA')


property_classes = (ZK_PG_fondant_area, ZK_PG_fondant)
classes = (ZK_OT_fondant_preview, ZK_OT_fondant_clear, ZK_OT_fondant_commit, ZK_OT_fondant_area_remove,
           ZK_UL_fondant_areas, ZK_OT_fondant_flip, ZK_OT_fondant_commit_button, ZK_GT_fondant_flip,
           ZK_GT_fondant_commit, ZK_GGT_fondant_flip)


def register_properties():
    for cls in property_classes:
        bpy.utils.register_class(cls)


def unregister_properties():
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    fondant_pick.register()
    fondant_spot.register()


def unregister():
    clear_report()
    fondant_spot.unregister()
    fondant_pick.unregister()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
