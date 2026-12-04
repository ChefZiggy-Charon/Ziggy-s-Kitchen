"""Z-Referee (Ziggy's Kitchen tool): find and resolve Z-fighting in a design.

Two parts Z-fight when faces of both lie on the same plane, face the same way
and overlap, so the renderer can't decide which one is in front. Z-Referee:

1. Broad phase: pairs of visible mesh objects whose world bounding boxes touch.
2. Duplicate check: same part (NMS ObjectID, or same mesh) at the same transform.
3. Face check: triangles of both parts that are coplanar (within the distance
   and angle tolerance) and overlap by more than the minimum area.
4. Fix: nudge one part of each pair a small step off the shared plane(s), or
   remove the extra copy of a duplicate. Every fix is one undo step.
"""

import math
import time

import bpy
import numpy as np
from mathutils import Vector
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

from . import core

MAX_LISTED = 50
BLOCK_A = 256   # triangles of part A box-tested per block
BLOCK_B = 4096  # triangles of part B box-tested per block (keeps memory small)


# ---------------------------------------------------------------------------
# Geometry (no UI) - easy to call from other scripts too
# ---------------------------------------------------------------------------

def part_id(obj):
    """NMS part id (set by the NMS Base Builder), or None."""
    value = obj.get("ObjectID")
    return str(value) if value else None


def world_aabb(obj):
    """World-space bounding box of an object as (min, max) arrays."""
    m = np.array(obj.matrix_world)
    corners = np.array([tuple(c) for c in obj.bound_box])
    pts = corners @ m[:3, :3].T + m[:3, 3]
    return pts.min(0), pts.max(0)


def candidate_pairs(objects, pad):
    """Pairs of objects whose world bounding boxes overlap (sweep on X)."""
    boxes = sorted(((o, *world_aabb(o)) for o in objects), key=lambda b: b[1][0])
    pairs, active = [], []
    for obj, lo, hi in boxes:
        active = [b for b in active if b[2][0] + pad >= lo[0]]
        for other, lo2, hi2 in active:
            if np.all(lo - pad <= hi2) and np.all(lo2 - pad <= hi):
                pairs.append((other, obj, np.maximum(lo, lo2), np.minimum(hi, hi2)))
        active.append((obj, lo, hi))
    return pairs


def world_triangles(obj, depsgraph, min_face_area=0.0):
    """Triangles of the evaluated mesh in world space, shape (n, 3, 3).

    Only triangles of faces (polygons) whose world-space area is at least
    min_face_area are kept, so small detail faces are skipped.
    """
    ev = obj.evaluated_get(depsgraph)
    mesh = ev.to_mesh()
    try:
        mesh.calc_loop_triangles()
        n_tris = len(mesh.loop_triangles)
        co = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
        mesh.vertices.foreach_get("co", co)
        idx = np.empty(n_tris * 3, dtype=np.int32)
        mesh.loop_triangles.foreach_get("vertices", idx)
        poly = np.empty(n_tris, dtype=np.int32)
        mesh.loop_triangles.foreach_get("polygon_index", poly)
        n_polys = len(mesh.polygons)
    finally:
        ev.to_mesh_clear()
    m = np.array(obj.matrix_world)
    co = co.reshape(-1, 3).astype(np.float64) @ m[:3, :3].T + m[:3, 3]
    tris = co[idx.reshape(-1, 3)]
    if min_face_area > 0.0 and n_tris:
        tri_area = 0.5 * np.linalg.norm(
            np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1)
        face_area = np.bincount(poly, weights=tri_area, minlength=n_polys)
        tris = tris[face_area[poly] >= min_face_area]
    return tris


def planes(tris):
    """Unit normals, plane offsets and a mask of non-degenerate triangles."""
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    length = np.linalg.norm(n, axis=1)
    ok = length > 1e-12
    n[ok] /= length[ok, None]
    return n, np.einsum("ij,ij->i", n, tris[:, 0]), ok


def tris_in_box(tris, lo, hi, pad):
    """Triangles whose bounding box touches the box [lo, hi] (padded)."""
    if not len(tris):
        return tris
    tmin, tmax = tris.min(1), tris.max(1)
    keep = np.all(tmin <= hi + pad, axis=1) & np.all(tmax >= lo - pad, axis=1)
    return tris[keep]


def _area2d(poly):
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * (np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def tri_overlap_area(a, b, normal, min_width=0.0):
    """Area where triangle b overlaps triangle a, both projected on a's plane.

    Overlaps thinner than min_width (2 x area / perimeter, the width of a
    long strip) count as 0: those are hairline slivers along shared edges,
    not visible Z-fighting."""
    u = a[1] - a[0]
    u = u / np.linalg.norm(u)
    v = np.cross(normal, u)
    A = np.stack([a @ u, a @ v], axis=1)
    B = np.stack([b @ u, b @ v], axis=1)
    if _area2d(A) < 0:
        A = A[::-1]
    poly = list(B)
    for k in range(3):  # Sutherland-Hodgman: clip B by each edge of A
        p, q = A[k], A[(k + 1) % 3]
        edge = q - p
        side = lambda pt: edge[0] * (pt[1] - p[1]) - edge[1] * (pt[0] - p[0])
        out = []
        for i in range(len(poly)):
            cur, nxt = poly[i], poly[(i + 1) % len(poly)]
            sc, sn = side(cur), side(nxt)
            if sc >= 0:
                out.append(cur)
            if (sc >= 0) != (sn >= 0):
                t = sc / (sc - sn)
                out.append(cur + t * (nxt - cur))
        poly = out
        if len(poly) < 3:
            return 0.0
    poly = np.array(poly)
    area = abs(_area2d(poly))
    if min_width > 0.0 and area > 0.0:
        perimeter = np.linalg.norm(poly - np.roll(poly, -1, axis=0), axis=1).sum()
        if 2.0 * area / perimeter < min_width:
            return 0.0
    return area


def box_pairs(amin, amax, bmin, bmax, pad):
    """Index pairs (i, j) whose triangle bounding boxes overlap.

    Sweep and prune: both sets are sorted along the axis where the
    triangles are most spread out, so each block of A triangles only looks
    at the slice of B triangles inside its range on that axis. Then the full
    3-axis box test runs on that slice only.
    """
    spread = np.maximum(amax.max(0), bmax.max(0)) - np.minimum(amin.min(0), bmin.min(0))
    ax = int(np.argmax(spread))
    order_a = np.argsort(amin[:, ax], kind="stable")
    order_b = np.argsort(bmin[:, ax], kind="stable")
    b_lo = bmin[order_b, ax]
    longest_b = float((bmax[:, ax] - bmin[:, ax]).max())
    out_i, out_j = [], []
    for s in range(0, len(order_a), BLOCK_A):
        ia = order_a[s:s + BLOCK_A]
        lo = amin[ia].min(0) - pad
        hi = amax[ia].max(0) + pad
        # B triangles that can reach this block on the sweep axis.
        k0 = np.searchsorted(b_lo, lo[ax] - longest_b, side="left")
        k1 = np.searchsorted(b_lo, hi[ax], side="right")
        jb = order_b[k0:k1]
        if not len(jb):
            continue
        # Drop B triangles outside the block's box on any axis.
        jb = jb[np.all(bmin[jb] <= hi, axis=1) & np.all(bmax[jb] >= lo, axis=1)]
        for t in range(0, len(jb), BLOCK_B):
            js = jb[t:t + BLOCK_B]
            hit = (np.all(amin[ia, None] <= bmax[None, js] + pad, axis=2)
                   & np.all(bmin[None, js] <= amax[ia, None] + pad, axis=2))
            ii, jj = np.nonzero(hit)
            if len(ii):
                out_i.append(ia[ii])
                out_j.append(js[jj])
    if not out_i:
        return np.empty(0, dtype=np.int64), np.empty(0, dtype=np.int64)
    return np.concatenate(out_i), np.concatenate(out_j)


def face_conflict(ta, tb, dist_tol, cos_tol, opposite, stats=None, collect=None, min_width=0.0):
    """Overlap between coplanar triangles of two parts.

    Order of tests, cheapest first:
      1. bounding boxes of the triangles must overlap (box_pairs)
      2. normals must be parallel and the faces on the same plane
      3. only then is the exact overlap area clipped out

    Returns (area, plane_normals): total overlapping area and a list of
    [unit normal, signed area, area] for each plane direction that conflicts.
    collect: optional list that receives the overlapping triangles (for the
    viewport highlight).
    """
    if not len(ta) or not len(tb):
        return 0.0, []
    na, da, oka = planes(ta)
    nb, _db, okb = planes(tb)
    ta, na, da = ta[oka], na[oka], da[oka]
    tb, nb = tb[okb], nb[okb]
    if not len(ta) or not len(tb):
        return 0.0, []
    ii, jj = box_pairs(ta.min(1), ta.max(1), tb.min(1), tb.max(1), dist_tol)
    if stats is not None:
        stats["tri_pairs"] = stats.get("tri_pairs", 0) + len(ta) * len(tb)
        stats["box_pass"] = stats.get("box_pass", 0) + len(ii)
    if not len(ii):
        return 0.0, []
    dots = np.einsum("ij,ij->i", na[ii], nb[jj])
    facing = dots >= cos_tol
    if opposite:
        facing |= dots <= -cos_tol
    dist = np.abs(np.einsum("ij,ij->i", na[ii], tb[jj].mean(1)) - da[ii])
    keep = facing & (dist <= dist_tol)
    if stats is not None:
        stats["plane_pass"] = stats.get("plane_pass", 0) + int(keep.sum())
    by_normal = []
    for i, j in zip(ii[keep], jj[keep]):
        if _accumulate(ta[i], tb[j], na[i], cos_tol, by_normal, min_width) and collect is not None:
            collect += [ta[i], tb[j]]
    total = sum(entry[2] for entry in by_normal)
    return total, by_normal


def _accumulate(a, b, n, cos_tol, by_normal, min_width=0.0):
    """Add the overlap of triangles a and b to the per-plane totals.
    Returns the overlap area (0 when they don't overlap)."""
    area = tri_overlap_area(a, b, n, min_width)
    if area <= 0.0:
        return 0.0
    for entry in by_normal:  # group by plane direction (sign ignored)
        if abs(np.dot(entry[0], n)) >= cos_tol:
            entry[1] += area * (1 if np.dot(entry[0], n) > 0 else -1)
            entry[2] += area
            break
    else:
        by_normal.append([n.copy(), area, area])
    return area


def nudge_direction(by_normal):
    """Direction that moves a part off every conflicting plane at once."""
    v = np.zeros(3)
    for n, signed, _area in by_normal:
        v += n if signed >= 0 else -n
    length = np.linalg.norm(v)
    return v / length * math.sqrt(len(by_normal)) if length > 1e-9 else v


def is_duplicate(a, b, tol):
    """Same part at the same transform."""
    ida, idb = part_id(a), part_id(b)
    same_part = (ida == idb) if (ida or idb) else (a.data is not None and a.data == b.data)
    return same_part and np.allclose(np.array(a.matrix_world), np.array(b.matrix_world), atol=tol)


def size_of(obj):
    lo, hi = world_aabb(obj)
    return float(np.linalg.norm(hi - lo))


def scan(context, objects, settings):
    """Return a list of conflict dicts, worst first (runs to the end)."""
    steps = scan_steps(objects, settings)
    wm = context.window_manager
    wm.progress_begin(0, 1)
    try:
        while True:
            done, total = next(steps)
            wm.progress_update(done / max(total, 1))
    except StopIteration as stop:
        return stop.value
    finally:
        wm.progress_end()


def scan_steps(objects, settings):
    """The scan as a generator: yields (pairs done, pairs total) after each
    pair and returns the conflict list, worst first. Lets the Scan button
    work in small slices so Blender keeps responding on big models."""
    cos_tol = math.cos(settings.angle_tol)
    pairs = candidate_pairs(objects, settings.dist_tol)
    total = len(pairs)
    cache = {}

    def tris(obj):
        if obj.name not in cache:
            depsgraph = bpy.context.evaluated_depsgraph_get()
            cache[obj.name] = world_triangles(obj, depsgraph, settings.min_face_area)
        return cache[obj.name]

    allowed = allowed_pairs(settings)
    skipped = 0
    found = []
    yield 0, total
    for k, (a, b, lo, hi) in enumerate(pairs):
        if k:
            yield k, total
        try:
            if frozenset((a.name, b.name)) in allowed:
                skipped += 1
                continue
            if settings.check_duplicates and is_duplicate(a, b, settings.dist_tol):
                first, extra = sorted((a, b), key=lambda o: o.name)
                found.append({"a": first.name, "b": extra.name, "kind": 'DUP',
                              "area": 0.0, "nudge": (0.0, 0.0, 0.0), "mover": 'B'})
                continue
            ta = tris_in_box(tris(a), lo, hi, settings.dist_tol)
            tb = tris_in_box(tris(b), lo, hi, settings.dist_tol)
            area, by_normal = face_conflict(ta, tb, settings.dist_tol, cos_tol,
                                            settings.include_opposite,
                                            min_width=settings.min_width)
            if area < settings.min_area:
                continue
            found.append({"a": a.name, "b": b.name, "kind": 'FACE', "area": area,
                          "nudge": tuple(nudge_direction(by_normal)),
                          "mover": 'A' if size_of(a) < size_of(b) else 'B'})
        except ReferenceError:
            continue  # a part was deleted while the scan was running
    cache.clear()
    # Duplicates first, then the biggest overlaps.
    found.sort(key=lambda c: (c["kind"] != 'DUP', -c["area"]))
    settings.allowed_skipped = skipped
    return found


def allowed_pairs(settings):
    """Names of the object pairs the user marked OK. Drops entries whose
    objects were deleted."""
    for k in reversed(range(len(settings.exceptions))):
        e = settings.exceptions[k]
        if e.obj_a is None or e.obj_b is None:
            settings.exceptions.remove(k)
    return {frozenset((e.obj_a.name, e.obj_b.name)) for e in settings.exceptions}


def pair_overlap_triangles(context, a, b, settings):
    """The overlapping triangles of one pair, for the highlight."""
    depsgraph = context.evaluated_depsgraph_get()
    lo_a, hi_a = world_aabb(a)
    lo_b, hi_b = world_aabb(b)
    lo, hi = np.maximum(lo_a, lo_b), np.minimum(hi_a, hi_b)
    ta = tris_in_box(world_triangles(a, depsgraph, settings.min_face_area), lo, hi, settings.dist_tol)
    tb = tris_in_box(world_triangles(b, depsgraph, settings.min_face_area), lo, hi, settings.dist_tol)
    found = []
    face_conflict(ta, tb, settings.dist_tol, math.cos(settings.angle_tol),
                  settings.include_opposite, collect=found, min_width=settings.min_width)
    return found[:20000]  # plenty to see; keeps the overlay light


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

class ZK_PG_zref_item(bpy.types.PropertyGroup):
    obj_name: StringProperty()  # used for the scan scope
    obj_a: StringProperty()
    obj_b: StringProperty()
    kind: StringProperty(default='FACE')  # 'FACE' or 'DUP'
    area: FloatProperty()
    nudge: FloatVectorProperty(size=3)
    mover: EnumProperty(
        name="Move",
        items=[('A', "First", "Move (or remove) the first object"),
               ('B', "Second", "Move (or remove) the second object")],
        default='B',
    )
    selected: BoolProperty(name="Selected", default=False)  # row selection


class ZK_PG_zref_exception(bpy.types.PropertyGroup):
    """A pair the user marked OK; kept in the .blend file."""
    obj_a: PointerProperty(type=bpy.types.Object)
    obj_b: PointerProperty(type=bpy.types.Object)
    kind: StringProperty(default='FACE')


class ZK_PG_z_referee(bpy.types.PropertyGroup):
    dist_tol: FloatProperty(
        name="Distance", description="Faces closer than this to the same plane count as coplanar",
        default=0.001, min=0.0, soft_max=0.05, precision=4, step=0.01, unit='LENGTH')
    angle_tol: FloatProperty(
        name="Angle", description="Faces whose normals differ by less than this count as parallel",
        default=math.radians(1.0), min=0.0, max=math.radians(15.0), subtype='ANGLE')
    min_face_area: FloatProperty(
        name="Min Face Size",
        description="Skip faces smaller than this area. Raising it makes scans of detailed models much faster",
        default=1.0, min=0.0, soft_max=10.0, precision=3, step=10, unit='AREA')
    min_width: FloatProperty(
        name="Min Overlap Width",
        description="Ignore overlaps thinner than this: hairline slivers where two parts' edges meet",
        default=0.002, min=0.0, soft_max=0.05, precision=4, step=0.01, unit='LENGTH')
    min_area: FloatProperty(
        name="Min Overlap", description="Ignore overlaps smaller than this area",
        default=1e-4, min=0.0, precision=5, step=0.001)
    include_opposite: BoolProperty(
        name="Back-to-Back Faces",
        description="Also report coplanar faces that point in opposite directions",
        default=False)
    check_duplicates: BoolProperty(
        name="Find Duplicates", description="Report exact copies of a part at the same place",
        default=True)
    selected_only: BoolProperty(
        name="Selected Only", description="Only scan the objects selected when Scan is clicked",
        default=False)
    nudge_step: FloatProperty(
        name="Nudge Step", description="How far a part moves off the shared plane",
        default=0.01, min=1e-5, soft_max=0.1, precision=4, step=0.1, unit='LENGTH')
    spread_both_ways: BoolProperty(
        name="Spread Both Ways",
        description="Move stacked parts to alternate sides of the original surface (0, +1, -1, +2 ...) "
                    "instead of all one way. Roughly halves the largest move; parts moved inward sit "
                    "behind the surface, which can hide them against a hull",
        default=False)
    max_passes: IntProperty(
        name="Auto Passes",
        description="Resolve rescans and fixes again (up to this many times) if a fix leaves or causes conflicts",
        default=5, min=1, max=20)
    reverse: BoolProperty(
        name="Reverse Direction", description="Nudge into the shared face instead of out of it",
        default=False)
    scanned: BoolProperty(default=False)
    scope: CollectionProperty(type=ZK_PG_zref_item)
    results: CollectionProperty(type=ZK_PG_zref_item)
    exceptions: CollectionProperty(type=ZK_PG_zref_exception)
    allowed_skipped: IntProperty(default=0)
    active_index: IntProperty(default=-1)  # result shown in the highlight


def settings_of(context):
    return context.scene.ziggys_kitchen.z_referee


# ---------------------------------------------------------------------------
# Highlight of the pair picked in the results list
# ---------------------------------------------------------------------------

_highlight = None   # {"mover": name, "other": name, "tris": [...]} or None
_draw_handle = None


def set_highlight(context, item):
    global _highlight
    settings = settings_of(context)
    a = bpy.data.objects.get(item.obj_a)
    b = bpy.data.objects.get(item.obj_b)
    if a is None or b is None:
        _highlight = None
        return
    tris = [] if item.kind == 'DUP' else pair_overlap_triangles(context, a, b, settings)
    mover, other = (a, b) if item.mover == 'A' else (b, a)
    _highlight = {"mover": mover.name, "other": other.name,
                  "tris": [tuple(p) for t in tris for p in t]}
    core.tag_redraw(context)


def clear_highlight(context=None):
    global _highlight
    _highlight = None
    if context is not None:
        try:
            settings_of(context).active_index = -1
        except AttributeError:
            pass
        core.tag_redraw(context)


def draw_highlight():
    """Mover's box in the theme's active color, the other part's box in
    the theme's selected color, overlapping faces in red (seen through walls)."""
    if not _highlight or not core.is_open(KEY):
        return  # only while the Z-Referee panel is open
    mover = bpy.data.objects.get(_highlight["mover"])
    other = bpy.data.objects.get(_highlight["other"])
    if other is not None:
        core.draw_lines(core.box_edges(other), core.theme_color("object_selected", 1.0), 2.0, depth=False)
    if mover is not None:
        core.draw_lines(core.box_edges(mover), core.theme_color("object_active", 1.0), 3.0, depth=False)
    core.draw_tris(_highlight["tris"], (1.0, 0.15, 0.15, 0.45), depth=False)


def clear_report(context):
    """Drop the results and the highlight (another tool was opened)."""
    settings = settings_of(context)
    settings.results.clear()
    settings.scope.clear()
    settings.scanned = False
    clear_highlight(context)


def scan_objects(context):
    """The parts the scan covers: visible meshes, or the remembered selection."""
    settings = settings_of(context)
    view_layer = context.view_layer
    if settings.selected_only:
        pool = core.objects_from_names(view_layer, settings.scope)
    else:
        pool = list(view_layer.objects)
    return [o for o in pool if o.type == 'MESH' and o.visible_get()]


def run_scan(context):
    """Scan the current scope and refill the results. Returns the count."""
    settings = settings_of(context)
    clear_highlight(context)
    store_results(settings, scan(context, scan_objects(context), settings))
    return len(settings.results)


def store_results(settings, found):
    settings.results.clear()
    for c in found:
        item = settings.results.add()
        item.obj_a, item.obj_b, item.kind = c["a"], c["b"], c["kind"]
        item.area, item.nudge, item.mover = c["area"], c["nudge"], c["mover"]
    settings.scanned = True


def resolve(context, item, settings):
    """Apply the fix for one result. Returns True if something changed."""
    name = item.obj_a if item.mover == 'A' else item.obj_b
    obj = bpy.data.objects.get(name)
    if obj is None:
        return False
    if item.kind == 'DUP':
        bpy.data.objects.remove(obj, do_unlink=True)
        return True
    step = settings.nudge_step * (-1.0 if settings.reverse else 1.0)
    offset = [v * step for v in item.nudge]
    if not any(offset):
        return False
    if obj.parent is not None:  # move in world space
        mw = obj.matrix_world.copy()
        mw.translation += type(mw.translation)(offset)
        obj.matrix_world = mw
    else:
        obj.location = [l + d for l, d in zip(obj.location, offset)]
    return True


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class ZK_OT_zref_scan(bpy.types.Operator):
    """Find coplanar overlapping faces and duplicate parts"""
    bl_idname = "object.zk_zref_scan"
    bl_label = "Scan for Z-Fighting"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    _timer = None
    _steps = None
    SLICE = 0.04  # seconds of work between screen updates

    def execute(self, context):
        """Run straight through (scripts and tests)."""
        settings = settings_of(context)
        core.snapshot_names(settings.scope, context.selected_objects)
        run_scan(context)
        self._report_done(settings)
        return {'FINISHED'}

    def invoke(self, context, event):
        """From the button: work in slices so Blender keeps responding.
        Esc cancels."""
        global _scan_progress
        settings = settings_of(context)
        if _scan_progress is not None:
            return {'CANCELLED'}  # one scan at a time
        core.snapshot_names(settings.scope, context.selected_objects)
        clear_highlight(context)
        self._steps = scan_steps(scan_objects(context), settings)
        _scan_progress = 0.0
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.01, window=context.window)
        wm.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        global _scan_progress
        settings = settings_of(context)
        if _scan_progress is None:  # another file was loaded
            self._finish(context)
            return {'CANCELLED'}
        if event.type == 'ESC' and event.value == 'PRESS':
            self._finish(context)
            self.report({'WARNING'}, "Scan canceled")
            return {'CANCELLED'}
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        end = time.perf_counter() + self.SLICE
        try:
            while time.perf_counter() < end:
                done, total = next(self._steps)
                _scan_progress = done / total if total else 1.0
        except StopIteration as stop:
            self._finish(context)
            store_results(settings, stop.value)
            self._report_done(settings)
            return {'FINISHED'}
        except Exception:
            self._finish(context)
            raise
        context.workspace.status_text_set(
            f"Z-Referee: scanning {_scan_progress * 100:.0f}%  (Esc to cancel)")
        _redraw(context)
        return {'RUNNING_MODAL'}

    def _finish(self, context):
        global _scan_progress
        _scan_progress = None
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None
        self._steps = None
        context.workspace.status_text_set(None)
        _redraw(context)

    def _report_done(self, settings):
        count = len(settings.results)
        dups = sum(1 for i in settings.results if i.kind == 'DUP')
        if count:
            self.report({'INFO'}, f"Found {count} conflict(s), {dups} duplicate(s)")
        else:
            self.report({'INFO'}, "No Z-fighting found")


_scan_progress = None  # 0..1 while a Scan button scan is running


@bpy.app.handlers.persistent
def _on_load_pre(*_args):
    global _scan_progress
    _scan_progress = None


def _redraw(context):
    for area in context.screen.areas if context.screen else ():
        if area.type == 'VIEW_3D':
            area.tag_redraw()


def results_of(context):
    return settings_of(context).results


def row_objects(item):
    return [item.obj_a, item.obj_b]


def after_pick(context, index):
    """Highlight the pair that was just clicked."""
    settings = settings_of(context)
    item = settings.results[index]
    settings.active_index = index if item.selected else -1
    if item.selected:
        set_highlight(context, item)
    else:
        clear_highlight(context)


def draw_row_menu(layout, context, index):
    """Right-click menu for a results row (acts on all selected rows when
    the clicked row is one of them)."""
    settings = settings_of(context)
    rows = core.row_targets(settings.results, index)
    kinds = {settings.results[i].kind for i in rows}
    if 'FACE' in kinds:
        layout.operator(ZK_OT_zref_resolve.bl_idname, text="Nudge Apart", icon='TRANSFORM_ORIGINS').index = index
    if 'DUP' in kinds:
        layout.operator(ZK_OT_zref_resolve.bl_idname, text="Remove Extra Copy", icon='TRASH').index = index
    layout.operator(ZK_OT_zref_swap.bl_idname, text="Swap Which Part Moves", icon='ARROW_LEFTRIGHT').index = index
    layout.operator(ZK_OT_zref_allow.bl_idname, text="Allow (Don't Report Again)", icon='CHECKMARK').index = index
    if any(i.kind == 'DUP' for i in settings.results):
        layout.operator(ZK_OT_zref_delete_dups.bl_idname, icon='TRASH')


class ZK_OT_zref_swap(bpy.types.Operator):
    """Swap which part of the pair gets moved (or removed), for this row or
    every selected row when this row is selected"""
    bl_idname = "object.zk_zref_swap"
    bl_label = "Swap Mover"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(options={'HIDDEN'})

    def execute(self, context):
        settings = settings_of(context)
        for i in core.row_targets(settings.results, self.index):
            item = settings.results[i]
            item.mover = 'A' if item.mover == 'B' else 'B'
            if settings.active_index == i and _highlight:
                _highlight["mover"], _highlight["other"] = _highlight["other"], _highlight["mover"]
        core.tag_redraw(context)
        return {'FINISHED'}


def _move_world(obj, offset):
    """Move an object by a world-space offset (works for parented objects)."""
    mw = obj.matrix_world.copy()
    mw.translation += offset
    obj.matrix_world = mw


def _canonical(v):
    """Direction with a fixed sign, so parallel and opposite nudges group together."""
    for c in v:
        if abs(c) > 1e-6:
            return v if c > 0 else -v
    return v


def _layer_offset(k, spread):
    """Signed number of nudge steps for layer k.
    One way: 0, 1, 2, 3 ...   Both ways: 0, +1, -1, +2, -2 ..."""
    if not spread:
        return k
    return (k + 1) // 2 if k % 2 else -(k // 2)


def plan_moves(settings, rows):
    """Work out the fix for the given result rows without changing anything.

    Returns (offsets, deleted): offsets maps part name -> world-space move
    (Vector); deleted is the set of duplicate copies that would be removed.

    1. Duplicates: delete the extra copy of each pair (never both copies).
    2. Overlaps: pairs that need nudging the same way are grouped. Within a
       group, connected parts form a stack. A single pair moves its chosen
       part one step. In a bigger stack the largest part stays at layer 0,
       and every other part takes the lowest layer not used by a part it
       overlaps (parts that don't touch can share a layer). Layers become
       steps one way (0, 1, 2 ...) or, with Spread Both Ways, alternate
       sides of the original surface (0, +1, -1, +2 ...). A part in several
       groups adds up its moves, so every part moves once.
    """
    results = settings.results
    items = [results[i] for i in rows if 0 <= i < len(results)]
    step = settings.nudge_step * (-1.0 if settings.reverse else 1.0)
    spread = settings.spread_both_ways

    deleted = set()
    for it in items:
        if it.kind != 'DUP':
            continue
        extra = it.obj_a if it.mover == 'A' else it.obj_b
        keep = it.obj_b if it.mover == 'A' else it.obj_a
        if extra in deleted or keep in deleted:
            continue  # one copy of this pair is already going
        if bpy.data.objects.get(extra) is not None:
            deleted.add(extra)

    groups = []  # [canonical direction vector, list of items]
    for it in items:
        if it.kind != 'FACE' or it.obj_a in deleted or it.obj_b in deleted:
            continue
        v = Vector(it.nudge)
        if v.length < 1e-9:
            continue
        v = _canonical(v)
        u = v.normalized()
        for g in groups:
            if abs(g[0].normalized().dot(u)) > 0.999:
                g[1].append(it)
                break
        else:
            groups.append([v, [it]])

    sizes = {}

    def size(name):
        if name not in sizes:
            obj = bpy.data.objects.get(name)
            sizes[name] = size_of(obj) if obj else 0.0
        return sizes[name]

    offsets = {}
    for direction, group_items in groups:
        links = {}
        for it in group_items:
            links.setdefault(it.obj_a, set()).add(it.obj_b)
            links.setdefault(it.obj_b, set()).add(it.obj_a)
        seen = set()
        for start in links:
            if start in seen:
                continue
            stack, todo = [], [start]
            seen.add(start)
            while todo:
                n = todo.pop()
                stack.append(n)
                for m in links[n]:
                    if m not in seen:
                        seen.add(m)
                        todo.append(m)
            if len(stack) == 2:
                # a single pair: honour the user's choice of which part moves
                it = next(i for i in group_items if {i.obj_a, i.obj_b} == set(stack))
                layer = {it.obj_a: 0, it.obj_b: 1} if it.mover == 'B' else {it.obj_a: 1, it.obj_b: 0}
            else:
                layer = {}
                for n in sorted(stack, key=lambda n: (-size(n), n)):
                    used = {layer[m] for m in links[n] if m in layer}
                    k = 0
                    while k in used:
                        k += 1
                    layer[n] = k
            for n, k in layer.items():
                steps = _layer_offset(k, spread)
                if steps:
                    offsets[n] = offsets.get(n, Vector()) + direction * (steps * step)
    return offsets, deleted


def estimate(settings, rows):
    """(largest move in meters, parts moved, parts deleted) for these rows."""
    offsets, deleted = plan_moves(settings, rows)
    lengths = [v.length for v in offsets.values() if v.length > 0]
    return (max(lengths) if lengths else 0.0), len(lengths), len(deleted)


def plan_and_apply(context, settings, rows):
    """Fix the given result rows in one go (see plan_moves).
    Returns (parts moved, parts deleted)."""
    offsets, deleted = plan_moves(settings, rows)
    for name in deleted:
        obj = bpy.data.objects.get(name)
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
    moved = 0
    for name, off in offsets.items():
        obj = bpy.data.objects.get(name)
        if obj is not None and off.length > 0:
            _move_world(obj, off)
            moved += 1
    context.view_layer.update()
    return moved, len(deleted)


def resolve_until_clean(context, settings, rows):
    """Plan and apply, rescan, and repeat on whatever still involves the same
    parts, up to settings.max_passes. Returns (moved, deleted, passes, left)."""
    results = settings.results
    involved = {n for i in rows for n in (results[i].obj_a, results[i].obj_b)}
    moved = deleted = passes = 0
    while rows and passes < max(1, settings.max_passes):
        passes += 1
        m, d = plan_and_apply(context, settings, rows)
        moved += m
        deleted += d
        run_scan(context)
        rows = [i for i, r in enumerate(settings.results)
                if r.obj_a in involved or r.obj_b in involved]
    return moved, deleted, passes, len(settings.results)


class ZK_OT_zref_resolve(bpy.types.Operator):
    """Fix this row's pair, or every selected row when this row is selected
    (the Resolve button: selected rows, or all rows if none are selected):
    plans all moves at once (stacked parts get separate layers), then rescans
    and repeats if needed"""
    bl_idname = "object.zk_zref_resolve"
    bl_label = "Resolve"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(default=-1, options={'HIDDEN'},
                       description="Row to fix; -1 fixes every selected row")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        settings = settings_of(context)
        results = settings.results
        if self.index >= 0:
            rows = core.row_targets(results, self.index)
        else:  # the Resolve button: selected rows, or all rows when none are selected
            rows = [i for i, item in enumerate(results) if item.selected] or list(range(len(results)))
        if not rows:
            self.report({'WARNING'}, "No rows selected")
            return {'CANCELLED'}
        moved, deleted, passes, remaining = resolve_until_clean(context, settings, rows)
        parts = f"moved {moved} part(s)" + (f", deleted {deleted} duplicate(s)" if deleted else "")
        self.report({'INFO'}, f"{parts} in {passes} pass(es); {remaining} conflict(s) left")
        return {'FINISHED'}


def _resolve_rows(context, settings, rows):
    """Fix the given rows (duplicates first). Returns how many changed."""
    items = sorted((settings.results[i] for i in rows), key=lambda it: it.kind != 'DUP')
    moved, changed = set(), 0
    for item in items:
        name = item.obj_a if item.mover == 'A' else item.obj_b
        if name in moved:  # don't nudge or remove the same part twice in one go
            continue
        if resolve(context, item, settings):
            moved.add(name)
            changed += 1
    context.view_layer.update()
    return changed


class ZK_OT_zref_delete_dups(bpy.types.Operator):
    """Remove the extra copy of every duplicate in the results (one undo step),
    then scan again"""
    bl_idname = "object.zk_zref_delete_dups"
    bl_label = "Delete All Duplicates"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(i.kind == 'DUP' for i in settings_of(context).results)

    def execute(self, context):
        settings = settings_of(context)
        rows = [i for i, item in enumerate(settings.results) if item.kind == 'DUP']
        _moved, changed = plan_and_apply(context, settings, rows)
        remaining = run_scan(context)
        self.report({'INFO'}, f"Deleted {changed} duplicate(s), {remaining} conflict(s) left")
        return {'FINISHED'}


class ZK_OT_zref_clear(bpy.types.Operator):
    """Clear the scan results"""
    bl_idname = "object.zk_zref_clear"
    bl_label = "Clear Results"

    def execute(self, context):
        clear_report(context)
        return {'FINISHED'}


class ZK_OT_zref_allow(bpy.types.Operator):
    """Mark this conflict OK (e.g. a wall snapped to a hab module, or parts
    stacked on purpose), or every selected row when this row is selected.
    Saved with the file and not reported again"""
    bl_idname = "object.zk_zref_allow"
    bl_label = "Allow Conflict"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(options={'HIDDEN'})

    def execute(self, context):
        settings = settings_of(context)
        rows = core.row_targets(settings.results, self.index)
        allowed = 0
        for i in sorted(rows, reverse=True):  # remove from the end so indices stay valid
            item = settings.results[i]
            a = bpy.data.objects.get(item.obj_a)
            b = bpy.data.objects.get(item.obj_b)
            if a is None or b is None:
                continue
            e = settings.exceptions.add()
            e.obj_a, e.obj_b, e.kind = a, b, item.kind
            settings.results.remove(i)
            allowed += 1
        clear_highlight(context)
        self.report({'INFO'}, f"Allowed {allowed} conflict(s)")
        return {'FINISHED'}


class ZK_OT_zref_unallow(bpy.types.Operator):
    """Stop allowing this pair; it will be reported again on the next scan"""
    bl_idname = "object.zk_zref_unallow"
    bl_label = "Remove from Allowed"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty()

    def execute(self, context):
        settings = settings_of(context)
        if 0 <= self.index < len(settings.exceptions):
            settings.exceptions.remove(self.index)
        return {'FINISHED'}


class ZK_OT_zref_select_allowed(bpy.types.Operator):
    """Select both parts of this allowed pair and frame them"""
    bl_idname = "object.zk_zref_select_allowed"
    bl_label = "Select Allowed Pair"

    index: IntProperty()

    def execute(self, context):
        e = settings_of(context).exceptions[self.index]
        objs = [o for o in (e.obj_a, e.obj_b) if o is not None and o.name in context.view_layer.objects]
        if not objs:
            return {'CANCELLED'}
        core.deselect_all(context.view_layer)
        for o in objs:
            o.select_set(True)
        context.view_layer.objects.active = objs[0]
        if context.area and context.area.type == 'VIEW_3D':
            bpy.ops.view3d.view_selected()
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

KEY = "z_referee"
TITLE = "Z-Referee"
ICON = 'MOD_PHYSICS'


def draw(layout, context):
    """Body of this tool's section in the Ziggy's Kitchen panel."""
    settings = settings_of(context)

    header, body = layout.panel("ZK_zref_tolerance", default_closed=True)
    header.label(text="Tolerance", icon='SETTINGS')
    if body:
        col = body.column(align=True)
        col.prop(settings, "dist_tol")
        col.prop(settings, "angle_tol")
        col.prop(settings, "min_face_area")
        col.prop(settings, "min_area")
        col.prop(settings, "min_width")
    col = layout.column(align=True)
    col.prop(settings, "check_duplicates")
    col.prop(settings, "include_opposite")
    col.prop(settings, "selected_only")
    if _scan_progress is not None:
        layout.progress(factor=_scan_progress, type='BAR',
                        text=f"Scanning {_scan_progress * 100:.0f}%  (Esc to cancel)")
        return
    layout.operator(ZK_OT_zref_scan.bl_idname, icon='VIEWZOOM')

    # resolve preview, right under Scan
    col = layout.column(align=True)
    col.prop(settings, "spread_both_ways")
    info = col.box().column(align=True)
    if settings.scanned and settings.results:
        rows = [i for i, r in enumerate(settings.results) if r.selected]
        scope = "selected rows" if rows else "all rows"
        rows = rows or list(range(len(settings.results)))
        big, n_moved, n_deleted = estimate(settings, rows)
        info.label(text=f"Largest move: {big * 100:.1f} cm ({scope})", icon='DRIVER_DISTANCE')
        extra = f", {n_deleted} deleted" if n_deleted else ""
        info.label(text=f"{n_moved} part(s) moved{extra}, first pass estimate")
    else:
        info.label(text="Largest move: scan first", icon='DRIVER_DISTANCE')

    if settings.exceptions:
        header, body = layout.panel("ZK_zref_allowed", default_closed=True)
        header.label(text=f"Allowed Conflicts ({len(settings.exceptions)})", icon='CHECKMARK')
        if body:
            for k, e in enumerate(settings.exceptions):
                a = e.obj_a.name if e.obj_a else "(deleted)"
                b = e.obj_b.name if e.obj_b else "(deleted)"
                r = body.row(align=True)
                r.operator(ZK_OT_zref_select_allowed.bl_idname, text=f"{a} / {b}",
                           emboss=False, icon='LINKED').index = k
                r.operator(ZK_OT_zref_unallow.bl_idname, text="", icon='X').index = k

    if not settings.scanned:
        return

    box = layout.box()
    row = box.row()
    label = f"{len(settings.results)} conflict(s)"
    if settings.allowed_skipped:
        label += f", {settings.allowed_skipped} allowed"
    row.label(text=label, icon='ERROR' if settings.results else 'CHECKMARK')
    row.operator(ZK_OT_zref_clear.bl_idname, text="", icon='X')
    if not settings.results:
        return

    col = box.column(align=True)
    col.prop(settings, "nudge_step")
    col.prop(settings, "max_passes")
    col.prop(settings, "reverse")

    for index, item in enumerate(settings.results[:MAX_LISTED]):
        _draw_item(box, item, index)
    if len(settings.results) > MAX_LISTED:
        box.label(text=f"...and {len(settings.results) - MAX_LISTED} more")

    n = core.selected_count(settings.results)
    row = box.row(align=True)
    text = f"Resolve Selected ({n})" if n else f"Resolve All ({len(settings.results)})"
    row.operator(ZK_OT_zref_resolve.bl_idname, text=text, icon='TOOL_SETTINGS').index = -1
    core.draw_select_toggle(row, KEY, settings.results)
    dups = sum(1 for i in settings.results if i.kind == 'DUP')
    if dups:
        r = box.row()
        r.alert = True
        r.operator(ZK_OT_zref_delete_dups.bl_idname, text=f"Delete All Duplicates ({dups})", icon='TRASH')


def _draw_item(layout, item, index):
    row = layout.row(align=True)
    row.alert = item.kind == 'DUP'
    mover = item.obj_a if item.mover == 'A' else item.obj_b
    other = item.obj_b if item.mover == 'A' else item.obj_a
    if item.kind == 'DUP':
        text = f"{mover} duplicates {other}"
        fix_icon = 'TRASH'
    else:
        text = f"{mover} vs {other}  ({item.area:.3g} m²)"
        fix_icon = 'TRANSFORM_ORIGINS'
    core.draw_pick(row, KEY, index, item, text)
    row.operator(ZK_OT_zref_swap.bl_idname, text="", icon='ARROW_LEFTRIGHT').index = index
    row.operator(ZK_OT_zref_allow.bl_idname, text="", icon='CHECKMARK').index = index
    row.operator(ZK_OT_zref_resolve.bl_idname, text="", icon=fix_icon).index = index


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

property_classes = (ZK_PG_zref_item, ZK_PG_zref_exception, ZK_PG_z_referee)

classes = (
    ZK_OT_zref_scan,
    ZK_OT_zref_swap,
    ZK_OT_zref_resolve,
    ZK_OT_zref_delete_dups,
    ZK_OT_zref_clear,
    ZK_OT_zref_allow,
    ZK_OT_zref_unallow,
    ZK_OT_zref_select_allowed,
)


def register_properties():
    for cls in property_classes:
        bpy.utils.register_class(cls)


def unregister_properties():
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)


def register():
    global _draw_handle
    for cls in classes:
        bpy.utils.register_class(cls)
    if _on_load_pre not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_on_load_pre)
    if not bpy.app.background:
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(draw_highlight, (), 'WINDOW', 'POST_VIEW')


def unregister():
    global _draw_handle, _highlight, _scan_progress
    _highlight = None
    _scan_progress = None
    if _on_load_pre in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load_pre)
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, 'WINDOW')
        _draw_handle = None
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
