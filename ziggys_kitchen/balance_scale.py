"""Balance Scale (Ziggy's Kitchen tool): select objects whose scale factor is
above (or below) a threshold, flag non-uniform scale and normalize it, and flag
mirrored parts (negative scale) and replace them with a correctly mirrored part.

Negative scale (0.11.9): parts mirrored with Blender's own mirror instead of the
Base Builder's. The game has no negative scale, so each is replaced by the
part's mirror twin (the Base Builder's naming: _E<->_W, _N<->_S, _NE<->_NW ...,
wing parts _R) placed with positive scale, or by the same part reflected when
there is no twin. Signs are ignored for the threshold (the old Ignore Sign
option is gone).

Cables (0.11.11): line parts (power lines, teleport and bytebeat cables, pipes)
are scaled (1, 1, length) by design and are left out of every check.

Ported from the standalone Scale Filter add-on v2.3.0 (renamed Balance Scale); adds an Exact compare mode.
After the first click of "Find Scaled Objects" the filter goes live: any change
to the panel inputs immediately updates the selection and the results list.
"""

import json
import math
import os
import sys

import bpy
from mathutils import Matrix
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    StringProperty,
)

from . import core

MAX_LISTED = 50
# Words used in messages for each compare mode
COMPARE_WORDS = {'ABOVE': "over", 'BELOW': "below", 'EXACT': "at"}
AXES = "XYZ"

# The Base Builder's mirror rules (part.py get_mirror_part_id and
# resources/mirror_corrections.json, Base Builder 7.0.2). An installed Base
# Builder's own corrections file is used when one is found.
SUFFIX_PAIRS = (
    ("_NE", "_NW"), ("_NE1", "_NW1"), ("_NE2", "_NW2"), ("_NE3", "_NW3"),
    ("_NETB", "_NWTB"), ("_NETB1", "_NWTB1"), ("_NETB2", "_NWTB2"), ("_NETB3", "_NWTB3"),
    ("_E", "_W"), ("_N", "_S"), ("_0", "_1"),
)
DEFAULT_CORRECTIONS = {
    "local_y_180_rotation_parts": ["S_SAIL0", "S_SAIL1", "S_SAIL2", "S_SAIL3", "BASE_CAVE3",
                                   "S_CANISTER1", "S_SPARKPLUG", "S_ARCH_H", "S_SIGN_BAR1"],
    "local_y_90_rotation_parts": ["S_ROOF_IC"],
    "mirror_z_180_identifiers": ["TRIFLOOR"],
    "position_offsets": {"STORAGEPANEL": [0.05444555, 0.0, 0.0]},
}
FLIP_X = Matrix.Scale(-1.0, 4, (1.0, 0.0, 0.0))


def part_id(obj):
    value = obj.get("ObjectID") or obj.get("nms_id")
    return value if isinstance(value, str) else ""


# Cables (power lines, teleport / bytebeat cables, pipes) are stretched along
# their Z axis by design: scale (1, 1, length). Balance Scale leaves them out
# of every check (0.11.11); The Sieve's cable check covers their length.
CABLE_PROPS = ("start_control", "end_control")


def is_cable(obj):
    """A line part: its ID ends in LINE (U_POWERLINE, U_PORTALLINE, U_BYTEBEATLINE,
    U_PIPELINE...) or it carries the Base Builder's line end properties."""
    pid = part_id(obj).lstrip("^").upper()
    if pid.endswith("LINE"):
        return True
    try:
        return any(obj.get(k) is not None for k in CABLE_PROPS)
    except (AttributeError, TypeError):
        return False


def mirror_part_id(object_id):
    """The part's mirror twin by the Base Builder's naming, or None."""
    if not object_id:
        return None
    if object_id.startswith("B_WNG_"):
        if object_id in ("B_WNG_P_T", "B_WNG_P_B", "B_WNG_R_T", "B_WNG_R_B"):
            return None
        if object_id in ("B_WNG_R", "B_WNG_R_R"):
            return "B_WNG_R_R" if object_id == "B_WNG_R" else "B_WNG_R"
        return object_id[:-2] if object_id.endswith("_R") else object_id + "_R"
    for east, west in SUFFIX_PAIRS:
        if object_id.endswith(east):
            return object_id[:-len(east)] + west
        if object_id.endswith(west):
            return object_id[:-len(west)] + east
    return None


_corr_cache = []


def mirror_corrections():
    """The installed Base Builder's corrections file if found, else the copy above."""
    if _corr_cache:
        return _corr_cache[0]
    data = DEFAULT_CORRECTIONS
    try:
        import addon_utils
        for mod in addon_utils.modules(refresh=False):
            path = os.path.join(os.path.dirname(getattr(mod, "__file__", "") or ""),
                                "resources", "mirror_corrections.json")
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                break
    except Exception:                           # any trouble: keep the built-in copy
        data = DEFAULT_CORRECTIONS
    _corr_cache.append(data)
    return data


def correction_matrix(object_id):
    """The Base Builder's after-mirror correction for a part (identity if none)."""
    c = mirror_corrections()
    if not object_id:
        return Matrix.Identity(4)
    if any(i in object_id for i in c.get("mirror_z_180_identifiers", ())):
        return Matrix.Rotation(math.pi, 4, "Z")
    off = c.get("position_offsets", {}).get(object_id)
    if off:
        return Matrix.Translation(off)
    if object_id in c.get("local_y_180_rotation_parts", ()):
        return Matrix.Rotation(math.pi, 4, "Y")
    if object_id in c.get("local_y_90_rotation_parts", ()):
        return Matrix.Rotation(math.pi / 2, 4, "Y")
    return Matrix.Identity(4)


def known_part_ids():
    """ObjectIDs the game has (Sieve's catalog), or None when it can't be read."""
    try:
        from . import sieve
        return sieve.catalog()["objects"]
    except Exception:
        return None


def is_negative(obj):
    """True when the object is mirrored: a negative scale of its own, or a
    mirroring world matrix (e.g. from a parent)."""
    return any(v < 0 for v in obj.scale) or obj.matrix_world.to_3x3().determinant() < 0


def unmirror_plan(obj, known=None):
    """(new ObjectID, how) for a mirrored object. how: 'TWIN' (swap for the mirror
    twin), 'SAME' (no twin: the same part reflected), 'TURN' (two axes negative:
    only a half turn, nothing to swap), 'OBJECT' (not a part: reflected)."""
    pid = part_id(obj)
    if obj.matrix_world.to_3x3().determinant() > 0:
        return pid, 'TURN'
    if not pid:
        return "", 'OBJECT'
    twin = mirror_part_id(pid)
    if twin and (known is None or twin in known):
        return twin, 'TWIN'
    return pid, 'SAME'


def unmirror(obj, known=None, mesh_cache=None):
    """Replace a mirrored object by a positive-scale one that looks the same:
    the mirror twin part (or the same part) at M @ FlipX @ C, its Blender mesh
    reflected to match. Returns the plan's `how`, or None if nothing to do."""
    if not is_negative(obj):
        return None
    pid = part_id(obj)
    new_id, how = unmirror_plan(obj, known)
    M = obj.matrix_world.copy()
    if how == 'TURN':
        loc, rot, sc = M.decompose()
        obj.matrix_world = Matrix.LocRotScale(loc, rot, sc)
        return how
    C = correction_matrix(pid) if how in ('TWIN', 'SAME') else Matrix.Identity(4)
    N = M @ FLIP_X @ C
    loc, rot, sc = N.decompose()
    obj.matrix_world = Matrix.LocRotScale(loc, rot, sc)
    if obj.type == 'MESH' and obj.data is not None:
        cache = {} if mesh_cache is None else mesh_cache
        key = (obj.data.name, new_id, how)
        mesh = cache.get(key)
        if mesh is None:
            mesh = obj.data.copy()
            mesh.transform(C.inverted() @ FLIP_X)
            mesh.flip_normals()             # a reflection turns the faces inside out
            mesh.update()
            cache[key] = mesh
        obj.data = mesh
    if how == 'TWIN':
        key = "ObjectID" if "ObjectID" in obj else "nms_id"
        obj[key] = new_id
        if obj.name.startswith(pid):
            obj.name = new_id + obj.name[len(pid):]
    return how


# ---------------------------------------------------------------------------
# Core logic (no UI) - easy to call from other scripts too
# ---------------------------------------------------------------------------

def object_scale(obj, use_world):
    """Return the object's scale as a 3-tuple (local or world)."""
    if use_world:
        return tuple(obj.matrix_world.to_scale())
    return tuple(obj.scale)


def passes(scale, threshold, mode, use_abs=True, smaller=False, exact=False, tol=1e-3):
    """True if the scale passes the threshold test.
    exact=True matches values equal to the threshold within +/- tol."""
    values = [abs(v) if use_abs else v for v in scale]
    if exact:
        tests = [math.isclose(v, threshold, rel_tol=0.0, abs_tol=tol) for v in values]
    elif smaller:
        tests = [v < threshold for v in values]
    else:
        tests = [v > threshold for v in values]
    return all(tests) if mode == 'ALL' else any(tests)


def is_uniform(scale, use_abs=True, tol=1e-4):
    """True if X, Y and Z are equal (within a small tolerance)."""
    values = [abs(v) if use_abs else v for v in scale]
    return all(math.isclose(v, values[0], rel_tol=tol, abs_tol=tol) for v in values)


def normalize_plan(scale, tol=1e-4):
    """Work out how to make a non-uniform scale uniform.

    Compares magnitudes (signs/mirroring are kept). Returns (kind, axis, target):
      ('NONE', -1, 0.0)    already uniform
      ('ODD', i, target)   two axes match; axis i is the odd one -> set to target
      ('AVG', -1, target)  all three differ -> set all to their average
    """
    m = [abs(v) for v in scale]

    def eq(a, b):
        return math.isclose(a, b, rel_tol=tol, abs_tol=tol)

    if eq(m[0], m[1]) and eq(m[1], m[2]):
        return ('NONE', -1, 0.0)
    for odd in range(3):
        a, b = [m[i] for i in range(3) if i != odd]
        if eq(a, b):
            return ('ODD', odd, (a + b) / 2.0)
    return ('AVG', -1, sum(m) / 3.0)


def apply_normalize(obj, target=None, tol=1e-4):
    """Set all three axes of obj's local scale to `target` (signs/mirroring kept).
    If target is None, use the suggestion from normalize_plan.
    Returns True if anything changed."""
    if target is None:
        kind, _axis, target = normalize_plan(tuple(obj.scale), tol)
        if kind == 'NONE':
            return False
    target = abs(target)
    new = [math.copysign(target, v) if v != 0 else target for v in obj.scale]
    if all(math.isclose(a, b, abs_tol=1e-9) for a, b in zip(new, obj.scale)):
        return False
    obj.scale = new
    return True


def filter_objects(objects, threshold, mode='ANY', use_abs=True,
                   use_world=False, smaller=False, exact=False, tol=1e-3):
    """Return [(obj, scale), ...] that pass the test.
    Sorted largest first, smallest first when smaller=True, or closest
    to the threshold first when exact=True."""
    hits = []
    for obj in objects:
        if is_cable(obj):
            continue
        s = object_scale(obj, use_world)
        if passes(s, threshold, mode, use_abs, smaller, exact, tol):
            hits.append((obj, s))
    if exact:
        hits.sort(key=lambda h: max(abs(abs(v) - threshold) for v in h[1]))
    elif smaller:
        hits.sort(key=lambda h: min(abs(v) for v in h[1]))
    else:
        hits.sort(key=lambda h: max(abs(v) for v in h[1]), reverse=True)
    return hits


def run_filter(context):
    """Apply the current settings: update the selection and the results list.
    Returns the number of matches, or None if it couldn't run."""
    if context.mode != 'OBJECT':
        return None
    scene = context.scene
    settings = scene.ziggys_kitchen.balance_scale
    view_layer = context.view_layer

    if settings.selected_only:
        # Use the selection captured when Find was clicked, so that live
        # updates don't keep shrinking the pool to the previous results.
        pool = [view_layer.objects.get(i.obj_name) for i in settings.scope]
        pool = [o for o in pool if o is not None]
    else:
        pool = list(view_layer.objects)
    # Hidden objects can't be selected, so skip them; cables are stretched by design.
    candidates = [o for o in pool if o.visible_get() and not is_cable(o)]

    hits = filter_objects(
        candidates,
        settings.threshold,
        settings.mode,
        True,                       # signs ignored (mirroring is flagged on its own)
        settings.use_world,
        settings.compare == 'BELOW',
        settings.compare == 'EXACT',
        settings.tolerance,
    )
    # Mirrored and non-uniform objects are always reported, whatever the threshold says.
    found = {obj.name for obj, _s in hits}
    for obj in candidates:
        if obj.name not in found and (is_negative(obj) or normalize_plan(tuple(obj.scale))[0] != 'NONE'):
            hits.append((obj, object_scale(obj, settings.use_world)))
    known = known_part_ids() if any(is_negative(o) for o, _s in hits) else None

    # Keep row selection and hand-typed values across live refreshes.
    picked = {i.obj_name for i in settings.results if i.selected}
    typed = {i.obj_name: i.fix_target for i in settings.results if i.fix_edited}

    # Non-uniform objects first (grouped under the warning), then uniform ones.
    # Normalization/flagging is based on the object's own (local) scale.
    plans = {obj.name: normalize_plan(tuple(obj.scale)) for obj, _s in hits}
    neg = {obj.name for obj, _s in hits if is_negative(obj)}
    # The user's sort (2026-11-30) inside each group, then mirrored first, then
    # non-uniform, then the rest (stable sort).
    hits.sort(key=sort_key(settings.sort_by), reverse=settings.sort_reverse)
    hits.sort(key=lambda h: (h[0].name not in neg, plans[h[0].name][0] == 'NONE'))

    for o in view_layer.objects:
        o.select_set(False)
    settings.results.clear()
    for obj, s in hits:
        obj.select_set(True)
        item = settings.results.add()
        item.obj_name = obj.name
        kind, axis, target = plans[obj.name]
        item.fix_kind = kind
        item.fix_axis = max(axis, 0)
        item.flagged = kind != 'NONE'
        item.negative = obj.name in neg
        if item.negative:
            new_id, how = unmirror_plan(obj, known)
            item.mirror_how = how
            item.mirror_to = new_id
        # Write the ID property directly so the "user edited" callback doesn't fire.
        if item.flagged and obj.name in typed:
            item["fix_target"] = typed[obj.name]
            item["fix_edited"] = True
        else:
            item["fix_target"] = target
        item.selected = obj.name in picked
        if item.negative:
            item.scale_text = "{:.3g}, {:.3g}, {:.3g}".format(*s)
        elif is_uniform(s):
            # Uniform: one value is enough
            item.scale_text = "{:.3g}".format(abs(s[0]))
        else:
            item.scale_text = "{:.3g}, {:.3g}, {:.3g}".format(*s)

    view_layer.objects.active = hits[0][0] if hits else None
    if picked and any(i.selected for i in settings.results):
        core.sync_viewport_selection(context, sys.modules[__name__])
    return len(hits)


def sort_key(by):
    """Key for a (object, scale) hit."""
    if by == 'SCALE':
        return lambda h: (max(abs(v) for v in h[1]), h[0].name.lower())
    if by == 'SPREAD':
        return lambda h: (max(abs(v) for v in h[1]) - min(abs(v) for v in h[1]), h[0].name.lower())
    return lambda h: h[0].name.lower()


def on_sort_changed(self, context):
    """Re-order the results in place (no new search; row selection kept)."""
    if not self.results:
        return
    if self.live:
        run_filter(context)


def on_target_edited(self, context):
    """User typed a normalize value: remember it and select the row."""
    self["fix_edited"] = True
    self.selected = True


def snapshot_selection(settings, context):
    """Remember the current selection as the pool for "Selected Only"."""
    settings.scope.clear()
    for o in context.selected_objects:
        settings.scope.add().obj_name = o.name


def on_setting_changed(self, context):
    """Property update callback: re-run the filter while live."""
    if self.live:
        run_filter(context)


def on_selected_only_changed(self, context):
    # Turning it on narrows the search to whatever is selected right now.
    if self.selected_only:
        snapshot_selection(self, context)
    on_setting_changed(self, context)


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

class ZK_PG_balance_item(bpy.types.PropertyGroup):
    obj_name: StringProperty()
    scale_text: StringProperty()
    # True when the object's X/Y/Z scale is not uniform (shown in red)
    flagged: BoolProperty(default=False)
    # Normalization offer for non-uniform objects
    fix_kind: StringProperty(default='NONE')  # 'NONE', 'ODD' or 'AVG'
    fix_axis: bpy.props.IntProperty(default=0)
    fix_target: FloatProperty(
        name="Value",
        description="Scale to apply to all three axes (suggested value shown; type your own)",
        default=1.0,
        min=1e-6,
        soft_max=100.0,
        precision=3,
        update=on_target_edited,
    )
    fix_edited: BoolProperty(default=False)
    negative: BoolProperty(default=False)       # mirrored (negative scale)
    mirror_how: StringProperty()                # unmirror_plan's how
    mirror_to: StringProperty()                 # ObjectID after the fix
    selected: BoolProperty(name="Selected", default=False)  # row selection


class ZK_PG_balance_scale(bpy.types.PropertyGroup):
    threshold: FloatProperty(
        name="Threshold",
        description="Scale factor to compare against",
        default=2.0,
        min=0.0,
        soft_max=100.0,
        precision=3,
        update=on_setting_changed,
    )
    compare: EnumProperty(
        name="Compare",
        items=[
            ('ABOVE', "Larger", "Find objects scaled above the threshold", 'SORT_DESC', 0),
            ('BELOW', "Smaller", "Find objects scaled below the threshold", 'SORT_ASC', 1),
            ('EXACT', "Exact", "Find objects scaled exactly to the threshold (within the tolerance)", 'SNAP_ON', 2),
        ],
        default='ABOVE',
        update=on_setting_changed,
    )
    tolerance: FloatProperty(
        name="Tolerance",
        description="How far from the threshold still counts as an exact match",
        default=0.001,
        min=0.0,
        soft_max=0.1,
        precision=4,
        step=0.01,
        update=on_setting_changed,
    )
    mode: EnumProperty(
        name="Match",
        items=[
            ('ANY', "Any Axis", "At least one of X/Y/Z passes the threshold"),
            ('ALL', "All Axes", "X, Y and Z all pass the threshold"),
        ],
        default='ALL',
        update=on_setting_changed,
    )
    use_world: BoolProperty(
        name="Include Parent Scale",
        description="Use world-space scale (includes scaling inherited from parents)",
        default=False,
        update=on_setting_changed,
    )
    selected_only: BoolProperty(
        name="Selected Only",
        description="Only search the objects selected when this was turned on (or when Find was clicked)",
        default=False,
        update=on_selected_only_changed,
    )
    sort_by: EnumProperty(
        name="Sort",
        items=[('NAME', "Name", "Sort the results by object name"),
               ('SCALE', "Scale", "Sort the results by their largest scale value"),
               ('SPREAD', "Uneven", "Sort the results by how far apart their X / Y / Z scales are")],
        default='NAME', update=lambda self, context: on_sort_changed(self, context))
    sort_reverse: BoolProperty(
        name="Reverse", default=False, update=lambda self, context: on_sort_changed(self, context),
        description="Reverse the sort order")
    has_copied: BoolProperty(default=False)
    copied_scale: bpy.props.FloatVectorProperty(size=3, default=(1.0, 1.0, 1.0))
    copied_from: StringProperty()
    live: BoolProperty(
        name="Live",
        description="Update the selection whenever a setting changes",
        default=False,
    )
    scope: CollectionProperty(type=ZK_PG_balance_item)
    results: CollectionProperty(type=ZK_PG_balance_item)


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class ZK_OT_balance_find(bpy.types.Operator):
    """Select every object that passes the threshold, then keep updating live"""
    bl_idname = "object.zk_balance_find"
    bl_label = "Filter By Scale"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        settings = context.scene.ziggys_kitchen.balance_scale
        snapshot_selection(settings, context)
        count = run_filter(context)
        settings.live = True
        word = COMPARE_WORDS[settings.compare]
        if count:
            self.report({'INFO'}, f"Found {count} object(s) {word} {settings.threshold:g}")
        else:
            self.report({'INFO'}, f"No objects {word} the threshold")
        return {'FINISHED'}


class ZK_OT_balance_normalize(bpy.types.Operator):
    """Make the scale uniform (odd axis matched, or all averaged) for this row,
    or for every selected row when this row is selected"""
    bl_idname = "object.zk_balance_normalize"
    bl_label = "Normalize"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(default=-1, options={'HIDDEN'},
                       description="Row to normalize; -1 normalizes every selected row")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        settings = context.scene.ziggys_kitchen.balance_scale
        results = settings.results
        rows = (core.row_targets(results, self.index) if self.index >= 0
                else [i for i, item in enumerate(results) if item.selected])
        rows = [i for i in rows if results[i].flagged and not results[i].negative]
        if not rows:
            self.report({'WARNING'}, "No uneven-scale rows to normalize")
            return {'CANCELLED'}
        targets = {results[i].obj_name: results[i].fix_target for i in rows}
        changed = 0
        for name, value in targets.items():
            obj = context.view_layer.objects.get(name)
            if obj is not None and apply_normalize(obj, value):
                changed += 1
        context.view_layer.update()
        for i in results:
            i.selected = False
            i["fix_edited"] = False
        if settings.live:
            run_filter(context)
        self.report({'INFO'}, f"Normalized {changed} object(s)")
        return {'FINISHED'}


class ZK_OT_balance_unmirror(bpy.types.Operator):
    """Replace mirrored parts (negative scale) with the correctly mirrored part
    at positive scale, for this row or every selected row when this row is selected"""
    bl_idname = "object.zk_balance_unmirror"
    bl_label = "Fix Mirrored"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(default=-1, options={'HIDDEN'},
                       description="Row to fix; -1 fixes every selected mirrored row")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        settings = context.scene.ziggys_kitchen.balance_scale
        results = settings.results
        rows = (core.row_targets(results, self.index) if self.index >= 0
                else [i for i, item in enumerate(results) if item.selected])
        names = [results[i].obj_name for i in rows if results[i].negative]
        if not names:
            self.report({'WARNING'}, "No mirrored rows to fix")
            return {'CANCELLED'}
        known = known_part_ids()
        cache, done = {}, {}
        for name in names:
            obj = context.view_layer.objects.get(name)
            if obj is None:
                continue
            how = unmirror(obj, known, cache)
            if how:
                done[how] = done.get(how, 0) + 1
        context.view_layer.update()
        for i in results:
            i.selected = False
        if settings.live:
            run_filter(context)
        n = sum(done.values())
        parts = []
        if done.get('TWIN'):
            parts.append(f"{done['TWIN']} swapped for their mirror part")
        if done.get('SAME'):
            parts.append(f"{done['SAME']} have no mirror part: same part, check the look")
        if done.get('TURN'):
            parts.append(f"{done['TURN']} only needed a half turn")
        if done.get('OBJECT'):
            parts.append(f"{done['OBJECT']} not parts, reflected")
        self.report({'INFO'}, f"Fixed {n} mirrored object(s)" + (": " + "; ".join(parts) if parts else ""))
        return {'FINISHED'}


class ZK_OT_balance_clear(bpy.types.Operator):
    """Clear the results and stop live updating"""
    bl_idname = "object.zk_balance_clear"
    bl_label = "Clear Results"

    def execute(self, context):
        settings = context.scene.ziggys_kitchen.balance_scale
        settings.live = False
        settings.results.clear()
        settings.scope.clear()
        return {'FINISHED'}


class ZK_OT_balance_copy_scale(bpy.types.Operator):
    """Copy this object's scale (also placed on the clipboard as text)"""
    bl_idname = "object.zk_balance_copy_scale"
    bl_label = "Copy Scale"

    obj_name: StringProperty()

    def execute(self, context):
        obj = bpy.data.objects.get(self.obj_name)
        if obj is None:
            self.report({'WARNING'}, f"'{self.obj_name}' no longer exists")
            return {'CANCELLED'}
        settings = context.scene.ziggys_kitchen.balance_scale
        settings.copied_scale = obj.scale
        settings.copied_from = obj.name
        settings.has_copied = True
        context.window_manager.clipboard = "{:g}, {:g}, {:g}".format(*obj.scale)
        self.report({'INFO'}, "Copied scale {:.3g}, {:.3g}, {:.3g} from {}".format(*obj.scale, obj.name))
        return {'FINISHED'}


class ZK_OT_balance_paste_scale(bpy.types.Operator):
    """Paste the copied scale onto this row's object, or onto every selected
    row when this row is selected"""
    bl_idname = "object.zk_balance_paste_scale"
    bl_label = "Paste Scale"
    bl_options = {'REGISTER', 'UNDO'}

    obj_name: StringProperty(description="Target object; leave empty to use rows")
    index: IntProperty(default=-1, options={'HIDDEN'},
                       description="Row to paste onto; -1 pastes onto every selected row")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene.ziggys_kitchen.balance_scale.has_copied

    def execute(self, context):
        settings = context.scene.ziggys_kitchen.balance_scale
        results = settings.results
        if self.obj_name:
            names = [self.obj_name]
        elif self.index >= 0:
            names = [results[i].obj_name for i in core.row_targets(results, self.index)]
        else:
            names = [i.obj_name for i in results if i.selected]
        count = 0
        for name in names:
            obj = context.view_layer.objects.get(name)
            if obj is not None:
                obj.scale = settings.copied_scale
                count += 1
        if not count:
            self.report({'WARNING'}, "Nothing to paste onto")
            return {'CANCELLED'}
        context.view_layer.update()
        if not self.obj_name:
            for i in settings.results:
                i.selected = False
                i["fix_edited"] = False
        if settings.live:
            run_filter(context)
        self.report({'INFO'}, f"Pasted scale onto {count} object(s)")
        return {'FINISHED'}


def results_of(context):
    return context.scene.ziggys_kitchen.balance_scale.results


def row_objects(item):
    return [item.obj_name]


def draw_row_menu(layout, context, index):
    """Right-click menu for a results row (acts on all selected rows when
    the clicked row is one of them)."""
    settings = context.scene.ziggys_kitchen.balance_scale
    results = settings.results
    rows = core.row_targets(results, index)
    item = results[index]
    if any(results[i].negative for i in rows):
        layout.operator(ZK_OT_balance_unmirror.bl_idname, icon='MOD_MIRROR').index = index
    if any(results[i].flagged and not results[i].negative for i in rows):
        layout.operator(ZK_OT_balance_normalize.bl_idname, icon='CON_SIZELIKE').index = index
    layout.operator(ZK_OT_balance_copy_scale.bl_idname,
                    text=f"Copy Scale from {item.obj_name}", icon='COPYDOWN').obj_name = item.obj_name
    if settings.has_copied:
        op = layout.operator(ZK_OT_balance_paste_scale.bl_idname,
                             text="Paste Scale ({:.3g}, {:.3g}, {:.3g})".format(*settings.copied_scale),
                             icon='PASTEDOWN')
        op.index = index


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def clear_report(context):
    """Drop the results and stop live updating (another tool was opened)."""
    settings = context.scene.ziggys_kitchen.balance_scale
    settings.live = False
    settings.results.clear()
    settings.scope.clear()


KEY = "balance_scale"
TITLE = "Balance Scale"
ICON = 'FULLSCREEN_ENTER'


def draw(layout, context):
    """Body of this tool's section in the Ziggy's Kitchen panel."""
    settings = context.scene.ziggys_kitchen.balance_scale

    col = layout.column(align=True)
    col.prop(settings, "threshold")
    col.row(align=True).prop(settings, "compare", expand=True)
    if settings.compare == 'EXACT':
        col.prop(settings, "tolerance")
    col.prop(settings, "mode", text="")
    col = layout.column(align=True)
    col.prop(settings, "use_world")
    col.prop(settings, "selected_only")

    layout.operator(ZK_OT_balance_find.bl_idname, text="Filter By Scale", icon='VIEWZOOM')

    if not settings.live:
        return

    box = layout.box()
    row = box.row()
    word = COMPARE_WORDS[settings.compare]
    row.label(text=f"Live: {len(settings.results)} {word} {settings.threshold:g}",
              icon='REC')
    row.operator(ZK_OT_balance_clear.bl_idname, text="", icon='X')

    results = settings.results
    # select all and the sort just below the clear button (user, 2026-11-30)
    row = box.row(align=True)
    core.draw_select_toggle(row, KEY, results)
    row.label(text=f"{core.selected_count(results)} of {len(results)} selected")
    sub = row.row(align=True)
    sub.prop(settings, "sort_by", text="")
    sub.prop(settings, "sort_reverse", text="", icon='SORT_DESC' if settings.sort_reverse else 'SORT_ASC')

    listed = list(enumerate(results))[:MAX_LISTED]
    mirrored = [(i, item) for i, item in listed if item.negative]
    flagged = [(i, item) for i, item in listed if item.flagged and not item.negative]
    uniform = [(i, item) for i, item in listed if not item.flagged and not item.negative]

    # --- Mirrored group (negative scale; always first, in red) ---
    if mirrored:
        n_neg = sum(1 for i in results if i.negative)
        warn = box.box()
        warn.alert = True
        warn.label(text=f"Mirrored: negative scale ({n_neg})", icon='MOD_MIRROR')
        for index, item in mirrored:
            _draw_item(warn, item, index, settings)
            sub = warn.row(align=True)
            sub.alert = False
            sub.separator(factor=2.0)
            if item.mirror_how == 'TWIN':
                sub.label(text=f"Fix: place {item.mirror_to}")
            elif item.mirror_how == 'SAME':
                sub.label(text="Fix: no mirror part, same part reflected")
            elif item.mirror_how == 'TURN':
                sub.label(text="Fix: two axes flipped = a half turn")
            else:
                sub.label(text="Fix: not a part, reflected")
        n = sum(1 for i in results if i.negative and i.selected)
        row = warn.row(align=True)
        row.alert = False
        row.operator(ZK_OT_balance_unmirror.bl_idname,
                     text=f"Fix Selected ({n})", icon='MOD_MIRROR').index = -1

    # --- Non-uniform group (always on top, in red) ---
    if flagged:
        n_flag = sum(1 for i in results if i.flagged and not i.negative)
        warn = box.box()
        warn.alert = True
        warn.label(text=f"Red = X/Y/Z not equal ({n_flag})", icon='ERROR')
        for index, item in flagged:
            _draw_item(warn, item, index, settings)
            sub = warn.row(align=True)
            sub.alert = False
            sub.separator(factor=2.0)
            if item.fix_kind == 'ODD':
                label = f"{AXES[item.fix_axis]} is odd, set all to"
            else:
                label = "All differ, set all to"
            sub.label(text=label)
            sub.prop(item, "fix_target", text="")
        n = sum(1 for i in results if i.flagged and not i.negative and i.selected)
        row = warn.row(align=True)
        row.alert = False
        row.operator(ZK_OT_balance_normalize.bl_idname,
                     text=f"Normalize Selected ({n})", icon='CON_SIZELIKE').index = -1

    if settings.has_copied:
        row = box.row(align=True)
        row.label(text="Copied: {:.3g}, {:.3g}, {:.3g} ({})".format(
            *settings.copied_scale, settings.copied_from), icon='COPYDOWN')
        if core.selected_count(results):
            row.operator(ZK_OT_balance_paste_scale.bl_idname,
                         text="", icon='PASTEDOWN').index = -1

    # --- Uniform group ---
    for index, item in uniform:
        _draw_item(box, item, index, settings)
    if len(results) > MAX_LISTED:
        box.label(text=f"...and {len(results) - MAX_LISTED} more (all selected)")


def _draw_item(layout, item, index, settings):
    r = layout.row(align=True)
    r.alert = item.flagged or item.negative
    core.draw_pick(r, KEY, index, item, item.obj_name)
    r.label(text=item.scale_text)
    r.operator(ZK_OT_balance_copy_scale.bl_idname, text="", icon='COPYDOWN').obj_name = item.obj_name
    if settings.has_copied:
        r.operator(ZK_OT_balance_paste_scale.bl_idname, text="", icon='PASTEDOWN').index = index
    if item.negative:
        r.operator(ZK_OT_balance_unmirror.bl_idname, text="", icon='MOD_MIRROR').index = index
    elif item.flagged:
        r.operator(ZK_OT_balance_normalize.bl_idname, text="", icon='CON_SIZELIKE').index = index


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

property_classes = (
    ZK_PG_balance_item,
    ZK_PG_balance_scale,
)

classes = (
    ZK_OT_balance_find,
    ZK_OT_balance_normalize,
    ZK_OT_balance_unmirror,
    ZK_OT_balance_copy_scale,
    ZK_OT_balance_paste_scale,
    ZK_OT_balance_clear,
)


def register_properties():
    for cls in property_classes:
        bpy.utils.register_class(cls)


def unregister_properties():
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
