"""Mesh-to-curves tool (shown as "Piping Bag"): pipes clean curves out of a mesh.

The curves are separate objects with no link back to the mesh, meant as
paths for existing Duplicate Along Curve tools. The tool's display name is
set once, in TITLE below; nothing else depends on it, so a rename is a
one-line change. Internal names use the neutral key "mesh_curves".

Workflow: pick candidate edges (sharp edges, open borders), optionally
refine them by hand in Edit Mode, then extract. In Edit Mode, Extract uses
exactly the edges you have selected.

The geometry layer (MeshEdges, pick, paths_from_edges) has no UI so other
tools can reuse it, e.g. a future "place objects on a mesh" tool.

NMS meshes are split along every hard edge (each face keeps its own
vertices there), so the mesh is welded by position first; otherwise every
hard edge looks like an open border and nothing looks sharp.
"""

import math

import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Vector
from mathutils.kdtree import KDTree

from . import core

KEY = "mesh_curves"
TITLE = "Piping Bag"          # display name: change it here only
PANEL_LABEL = TITLE
ICON = 'CURVE_BEZCURVE'
COLLECTION = "Curves"         # where new curve objects go


# ---------------------------------------------------------------------------
# Geometry (no UI) - reusable
# ---------------------------------------------------------------------------

class MeshEdges:
    """A mesh welded by position (the mesh itself is untouched).

    points   : (P, 3) world positions of the welded vertices
    vert_rep : welded index of every original vertex
    keys     : (E, 2) welded edges, each pair sorted
    faces    : faces per welded edge
    dot      : cosine between the two faces' normals (1.0 when not 2 faces)
    selected : any original edge of it is selected
    marked   : any original edge is marked Sharp or Seam
    edge_map : welded edge index of every original edge (-1 if collapsed)
    """

    def __init__(self, obj, weld_distance):
        if obj.mode == 'EDIT':
            obj.update_from_editmode()
        me = obj.data
        mw = np.array(obj.matrix_world, dtype=np.float64)
        nv = len(me.vertices)
        co = np.empty(nv * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]

        # weld: snap to a grid of the weld distance (exact duplicates always meet)
        grid = max(weld_distance, 1e-6)
        cells = np.round(co / grid).astype(np.int64)
        _u, first, rep = np.unique(cells, axis=0, return_index=True, return_inverse=True)
        rep = rep.reshape(-1)
        self.points = co[first]
        self.vert_rep = rep

        # every face side: loop i runs from its vertex to the next loop's vertex
        nl, npoly = len(me.loops), len(me.polygons)
        lv = np.empty(nl, dtype=np.int64)
        me.loops.foreach_get("vertex_index", lv)
        start = np.empty(npoly, dtype=np.int64)
        total = np.empty(npoly, dtype=np.int64)
        me.polygons.foreach_get("loop_start", start)
        me.polygons.foreach_get("loop_total", total)
        poly_of = np.repeat(np.arange(npoly), total)
        nxt = np.arange(nl) + 1
        last = start + total - 1
        nxt[last] = start
        a, b = rep[lv], rep[lv[nxt]]

        normals = np.empty(npoly * 3, dtype=np.float64)
        me.polygons.foreach_get("normal", normals)
        nm = np.linalg.inv(mw[:3, :3]).T
        normals = normals.reshape(-1, 3) @ nm.T
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)

        # original edges (including loose ones)
        ne = len(me.edges)
        ev = np.empty(ne * 2, dtype=np.int64)
        me.edges.foreach_get("vertices", ev)
        ev = rep[ev.reshape(-1, 2)]
        sel = np.zeros(ne, dtype=bool)
        me.edges.foreach_get("select", sel)
        mark = np.zeros(ne, dtype=bool)
        if ne:
            sharp = np.zeros(ne, dtype=bool)
            seam = np.zeros(ne, dtype=bool)
            if "sharp_edge" in me.attributes:
                me.attributes["sharp_edge"].data.foreach_get("value", sharp)
            me.edges.foreach_get("use_seam", seam)
            mark = sharp | seam

        side_keys = np.sort(np.stack([a, b], axis=1), axis=1)
        side_ok = side_keys[:, 0] != side_keys[:, 1]
        edge_keys = np.sort(ev, axis=1)
        edge_ok = edge_keys[:, 0] != edge_keys[:, 1]
        all_keys = np.concatenate([side_keys[side_ok], edge_keys[edge_ok]])
        if len(all_keys):
            keys, inverse = np.unique(all_keys, axis=0, return_inverse=True)
            inverse = inverse.reshape(-1)
        else:
            keys, inverse = np.zeros((0, 2), dtype=np.int64), np.zeros(0, dtype=np.int64)
        self.keys = keys
        ns = int(side_ok.sum())
        side_edge = inverse[:ns]
        side_poly = poly_of[side_ok]

        E = len(keys)
        self.faces = np.bincount(side_edge, minlength=E)
        # cosine between faces: exact for 2 faces; for more, the sharpest pair
        # that isn't simply a back-to-back copy
        self.dot = np.ones(E)
        order = np.argsort(side_edge, kind='stable')
        se, sp = side_edge[order], side_poly[order]
        bounds = np.searchsorted(se, np.arange(E + 1))
        two = np.nonzero(self.faces == 2)[0]
        i0 = bounds[two]
        self.dot[two] = np.einsum('ij,ij->i', normals[sp[i0]], normals[sp[i0 + 1]])
        for e in np.nonzero(self.faces > 2)[0]:
            ns_ = normals[sp[bounds[e]:bounds[e + 1]]]
            d = ns_ @ ns_.T
            d = d[(d > -0.999)]
            self.dot[e] = d.min() if len(d) else -1.0

        self.edge_map = np.full(ne, -1, dtype=np.int64)
        self.edge_map[edge_ok] = inverse[ns:]
        self.selected = np.zeros(E, dtype=bool)
        self.marked = np.zeros(E, dtype=bool)
        good = self.edge_map >= 0
        np.logical_or.at(self.selected, self.edge_map[good], sel[good])
        np.logical_or.at(self.marked, self.edge_map[good], mark[good])

    def pick(self, mode, sharp_angle=math.radians(30.0), include_marked=True):
        """Boolean mask over the welded edges.
        SHARP: faces meet at more than sharp_angle (+ marked edges).
        BORDER: one face, a back-to-back pair (thin double-sided sheet) or
        a loose edge. ALL: every edge. SELECTED: the Edit Mode selection."""
        if mode == 'ALL':
            return np.ones(len(self.keys), dtype=bool)
        if mode == 'SELECTED':
            return self.selected.copy()
        if mode == 'BORDER':
            return (self.faces <= 1) | ((self.faces == 2) & (self.dot < -0.999))
        keep = (self.faces >= 2) & (self.dot < math.cos(sharp_angle))
        if include_marked:
            keep |= self.marked
        return keep

    def original_edges(self, mask):
        """Mask over the mesh's own edges for the welded edges in `mask`."""
        good = self.edge_map >= 0
        sel = np.zeros(len(self.edge_map), dtype=bool)
        sel[good] = mask[self.edge_map[good]]
        return sel


def chain(edges, points=None, through_angle=0.0):
    """Join edges into paths.

    A path runs on through every vertex with two edges (whatever the turn).
    Where three or more edges meet, edges that carry on within
    `through_angle` of straight are paired up (straightest first), so a line
    passes through a crossing or T-junction; unpaired edges end there.
    Returns a list of (vertex index list, closed?)."""
    links = {}
    for a, b in edges:
        links.setdefault(a, []).append(b)
        links.setdefault(b, []).append(a)

    partner = {}  # (vertex, came from) -> go to
    for v, ns in links.items():
        if len(ns) == 2:
            partner[(v, ns[0])] = ns[1]
            partner[(v, ns[1])] = ns[0]
        elif len(ns) > 2 and points is not None and through_angle > 0:
            dirs = [(Vector(points[n]) - Vector(points[v])).normalized() for n in ns]
            cands = []
            for i in range(len(ns)):
                for j in range(i + 1, len(ns)):
                    turn = math.acos(max(-1.0, min(1.0, -dirs[i].dot(dirs[j]))))
                    if turn <= through_angle:
                        cands.append((turn, ns[i], ns[j]))
            cands.sort()
            taken = set()
            for _t, a, b in cands:
                if a in taken or b in taken:
                    continue
                taken.update((a, b))
                partner[(v, a)] = b
                partner[(v, b)] = a

    used = set()

    def key(a, b):
        return (a, b) if a < b else (b, a)

    def walk(start, nxt):
        path = [start]
        prev, cur = start, nxt
        used.add(key(prev, cur))
        while True:
            path.append(cur)
            step = partner.get((cur, prev))
            if step is None or key(cur, step) in used:
                break
            used.add(key(cur, step))
            prev, cur = cur, step
        return path

    paths = []
    for v, ns in links.items():
        for n in ns:
            if (v, n) not in partner and key(v, n) not in used:
                paths.append((walk(v, n), False))
    for a, b in edges:  # what's left is closed loops
        if key(a, b) in used:
            continue
        path = walk(a, b)
        closed = len(path) > 2 and path[-1] == path[0]
        paths.append((path[:-1] if closed else path, closed))
    return paths


def _dist_to_segment(p, a, b):
    ab = b - a
    if ab.length_squared < 1e-20:
        return (p - a).length
    t = max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
    return (p - (a + ab * t)).length


def simplify(pts, tolerance):
    """Ramer-Douglas-Peucker: drop points within `tolerance` of the line
    between their kept neighbors. Ends are always kept."""
    if len(pts) < 3 or tolerance <= 0:
        return list(pts)
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    todo = [(0, len(pts) - 1)]
    while todo:
        i, j = todo.pop()
        far, far_d = -1, tolerance
        for k in range(i + 1, j):
            d = _dist_to_segment(pts[k], pts[i], pts[j])
            if d > far_d:
                far, far_d = k, d
        if far >= 0:
            keep[far] = True
            todo += [(i, far), (far, j)]
    return [p for p, k in zip(pts, keep) if k]


def simplify_loop(pts, tolerance):
    """Simplify a closed loop: split it at its two most distant points."""
    if len(pts) < 4:
        return list(pts)
    far = max(range(len(pts)), key=lambda k: (pts[k] - pts[0]).length)
    a = simplify(pts[:far + 1], tolerance)
    b = simplify(pts[far:] + [pts[0]], tolerance)
    return a[:-1] + b[:-1]


def path_length(pts, closed):
    total = sum((pts[i + 1] - pts[i]).length for i in range(len(pts) - 1))
    if closed and len(pts) > 2:
        total += (pts[0] - pts[-1]).length
    return total


def subdivide(pts, closed, pieces):
    """Split every segment into `pieces` equal parts (gives smoothing
    something to work with on low-poly meshes)."""
    if pieces <= 1 or len(pts) < 2:
        return list(pts), list(range(len(pts)))
    out, src = [], []
    n = len(pts)
    segs = n if closed else n - 1
    for i in range(segs):
        a, b = pts[i], pts[(i + 1) % n]
        out.append(a.copy())
        src.append(i)
        for k in range(1, pieces):
            out.append(a.lerp(b, k / pieces))
            src.append(-1)
    if not closed:
        out.append(pts[-1].copy())
        src.append(n - 1)
    return out, src


def smooth_points(pts, closed, passes, corner_angle=math.radians(35.0), keep_corners=True):
    """Taubin smoothing (shrink, then grow back) so curves lose the mesh's
    facets without shrinking. Ends of open paths never move; with
    keep_corners, nor do points where the path turns by more than
    corner_angle."""
    if passes <= 0 or len(pts) < 3:
        return list(pts)
    flags = corner_flags(pts, closed, corner_angle) if keep_corners else \
        [not closed and i in (0, len(pts) - 1) for i in range(len(pts))]
    pieces = max(1, min(4, math.ceil(32 / len(pts))))   # low-poly paths only
    pts, src = subdivide(pts, closed, pieces)
    fixed = [i >= 0 and flags[i] for i in src]
    n = len(pts)
    for _ in range(passes):
        for factor in (0.5, -0.53):
            new = []
            for i, p in enumerate(pts):
                if fixed[i] or (not closed and i in (0, n - 1)):
                    new.append(p)
                    continue
                mid = (pts[i - 1] + pts[(i + 1) % n]) * 0.5
                new.append(p + (mid - p) * factor)
            pts = new
    return pts


def paths_from_edges(points, keys, through_angle, tolerance, min_length,
                     smooth=0, corner_angle=math.radians(35.0), keep_corners=True):
    """Welded points + chosen edges -> smoothed, simplified paths
    [(points, closed)]."""
    edges = [(int(a), int(b)) for a, b in keys]
    out = []
    for idx, closed in chain(edges, points, through_angle):
        pts = [Vector(points[i]) for i in idx]
        pts = smooth_points(pts, closed, smooth, corner_angle, keep_corners)
        pts = simplify_loop(pts, tolerance) if closed else simplify(pts, tolerance)
        if len(pts) >= 2 and path_length(pts, closed) >= min_length:
            out.append((pts, closed))
    return out


def extract_paths(obj, settings, mode=None):
    """All simplified paths of one mesh: list of (points, closed)."""
    me = MeshEdges(obj, settings.weld_distance)
    mask = me.pick(mode or settings.mode, settings.sharp_angle, settings.include_marked)
    return paths_from_edges(me.points, me.keys[mask], settings.through_angle,
                            settings.tolerance, settings.min_length, **smoothing_args(settings))


def smoothing_args(settings):
    return dict(smooth=settings.smooth_passes, corner_angle=settings.corner_angle,
                keep_corners=settings.keep_corners)


def corner_flags(pts, closed, corner_angle):
    """True for each point where the path turns by more than corner_angle.
    Path ends of open paths count as corners."""
    n = len(pts)
    flags = []
    for i in range(n):
        if not closed and (i == 0 or i == n - 1):
            flags.append(True)
            continue
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
        u, v = b - a, c - b
        if u.length < 1e-9 or v.length < 1e-9:
            flags.append(True)
            continue
        flags.append(u.angle(v) > corner_angle)
    return flags


def build_curve(name, pts, closed, collection, curve_type='BEZIER',
                corner_angle=math.radians(35.0), roundness=1.0, order=3):
    """One curve object for one path. Its origin is the path's first point,
    so Duplicate Along Curve tools start from there.

    POLY   : straight segments through every point.
    BEZIER : passes through every point; smooth (Auto handles) where the
             path bends gently, sharp (Vector handles) at corners.
             `roundness` scales the smooth handles (1 = Blender's Auto).
    NURBS  : smooth (`order` 2-6, higher = smoother); corners are kept by
             doubling the point there, and open paths reach their end points.
    """
    data = bpy.data.curves.new(name, 'CURVE')
    data.dimensions = '3D'
    data.twist_mode = 'MINIMUM'
    origin = pts[0]
    local = [p - origin for p in pts]
    if curve_type == 'BEZIER':
        sharp = corner_flags(pts, closed, corner_angle)
        spline = data.splines.new('BEZIER')
        spline.bezier_points.add(len(local) - 1)
        for p, bp, corner in zip(local, spline.bezier_points, sharp):
            bp.co = p
            bp.handle_left_type = bp.handle_right_type = 'VECTOR' if corner else 'AUTO'
        spline.use_cyclic_u = closed
        data.splines.update()  # let Blender place the Auto/Vector handles
        if abs(roundness - 1.0) > 1e-6:
            for bp, corner in zip(spline.bezier_points, sharp):
                if corner:
                    continue
                hl, hr = bp.handle_left - bp.co, bp.handle_right - bp.co
                bp.handle_left_type = bp.handle_right_type = 'ALIGNED'
                bp.handle_left = bp.co + hl * roundness
                bp.handle_right = bp.co + hr * roundness
    else:
        if curve_type == 'NURBS':
            sharp = corner_flags(pts, closed, corner_angle)
            seq = []
            for p, corner in zip(local, sharp):
                seq.append(p)
                if corner and len(local) > 2:
                    for _ in range(max(1, order - 2)):   # enough copies to stay sharp at any order
                        seq.append(p.copy())
            local = seq if len(seq) >= 3 else local
        spline = data.splines.new(curve_type)
        spline.points.add(len(local) - 1)
        for p, sp in zip(local, spline.points):
            sp.co = (p.x, p.y, p.z, 1.0)
        spline.use_cyclic_u = closed
        if curve_type == 'NURBS':
            spline.order_u = max(2, min(order, len(local)))
            spline.use_endpoint_u = not closed
    obj = bpy.data.objects.new(name, data)
    obj.location = origin
    collection.objects.link(obj)
    return obj


def curves_collection(context):
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None:
        coll = bpy.data.collections.new(COLLECTION)
        context.scene.collection.children.link(coll)
    elif coll not in context.scene.collection.children_recursive:
        context.scene.collection.children.link(coll)
    return coll


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

def _redraw(self, context):
    core.tag_redraw(context)


class ZK_PG_mesh_curves(bpy.types.PropertyGroup):
    show_preview: BoolProperty(
        name="Preview", default=False, update=_redraw,
        description="While picking, draw the picked lines as the curves they will become "
                    "(smoothing, simplify, curve type). Nothing that isn't picked is drawn")
    mode: EnumProperty(
        name="Pick",
        items=[('SHARP', "Sharp Edges", "Edges where faces meet at more than the sharp angle", 'EDGESEL', 0),
               ('BORDER', "Open Borders", "Edges with only one face: holes, open shells, windows", 'MOD_EDGESPLIT', 1),
               ('ALL', "All Edges", "Every edge: pick any run of edges (Straight Through decides where a run carries on at junctions)", 'MESH_GRID', 3)],
        default='SHARP')
    sharp_angle: FloatProperty(
        name="Sharp Angle", description="Faces meeting at more than this angle make a sharp edge",
        default=math.radians(30.0), min=math.radians(1.0), max=math.radians(179.0), subtype='ANGLE')
    include_marked: BoolProperty(
        name="Include Marked Edges", description="Also use edges marked Sharp or Seam",
        default=True)
    through_angle: FloatProperty(
        name="Straight Through", subtype='ANGLE',
        description="Where three or more edges meet, a path carries on along an edge "
                    "within this angle of straight (0 = always stop at junctions)",
        default=math.radians(45.0), min=0.0, max=math.radians(90.0))
    weld_distance: FloatProperty(
        name="Weld Distance", description="Points closer than this count as one, so split hard edges join up",
        default=0.001, min=0.00001, soft_max=0.05, precision=4, step=0.01, unit='LENGTH')
    tolerance: FloatProperty(
        update=_redraw,
        name="Simplify", description="Drop points that sit within this distance of a straight line",
        default=0.005, min=0.0, soft_max=0.1, precision=4, step=0.05, unit='LENGTH')
    through_surfaces: BoolProperty(
        name="Pick Through Surfaces",
        description="Let hidden edges be picked too: open borders are often tucked inside "
                    "or under other surfaces where they can't be seen",
        default=False)
    draw_style: EnumProperty(
        name="Draw Style",
        items=[('WAYPOINTS', "Waypoints", "Click points on the lines; the path follows the edges by the "
                "shortest route between clicks. Right-click or Space ends a path", 'CURVE_PATH', 0),
               ('STEER', "Steer", "Hover a line to light its straight-through path; steer at a junction by "
                "moving onto the next line; click to add", 'TRACKING', 2)],
        default='WAYPOINTS')
    curve_type: EnumProperty(
        update=_redraw,
        name="Curve Type",
        items=[('POLY', "Poly", "Straight segments through every point", 'IPO_LINEAR', 0),
               ('BEZIER', "Bezier", "Passes through every point; smooth on gentle bends, sharp at corners", 'IPO_BEZIER', 1),
               ('NURBS', "NURBS", "Smooth curve; points are control points, corners kept by doubling them", 'CURVE_NCURVE', 2)],
        default='BEZIER')
    corner_angle: FloatProperty(
        update=_redraw,
        name="Corner Angle", subtype='ANGLE',
        description="Bends sharper than this stay sharp corners (Bezier and NURBS, and Smooth with Keep Corners); "
                    "gentler bends are smoothed. Raise it to round off low-poly shapes",
        default=math.radians(35.0), min=0.0, max=math.radians(180.0))
    smooth_passes: IntProperty(
        update=_redraw,
        name="Smooth", min=0, max=50, soft_max=20, default=0,
        description="Passes of smoothing before the path is simplified, to iron out the mesh's facets "
                    "without shrinking the shape. 0 = follow the mesh exactly")
    keep_corners: BoolProperty(
        update=_redraw,
        name="Keep Corners", default=True,
        description="Smoothing leaves corners (bends sharper than Corner Angle) where they are")
    roundness: FloatProperty(
        update=_redraw,
        name="Roundness", min=0.0, max=3.0, soft_max=2.0, default=1.0,
        description="Bezier: how far the handles reach on smooth bends. "
                    "1 = Blender's Auto handles; higher is rounder, lower is tighter")
    nurbs_order: IntProperty(
        update=_redraw,
        name="Order", min=2, max=6, default=3,
        description="NURBS: higher is smoother and strays further from the points; 2 = straight segments")
    min_length: FloatProperty(
        update=_redraw,
        name="Minimum Length", description="Skip paths shorter than this",
        default=0.1, min=0.0, soft_max=2.0, precision=3, unit='LENGTH')


def settings_of(context):
    return getattr(context.scene.ziggys_kitchen, KEY)


def _meshes(context):
    return [o for o in context.selected_objects if o.type == 'MESH']


def _count_points(spline):
    return len(spline.bezier_points) if spline.type == 'BEZIER' else len(spline.points)


def make_curves(context, settings, jobs, min_length):
    """jobs: [(source object, welded points, chosen edge keys)]. Builds the
    curve objects, selects them and returns them."""
    coll = curves_collection(context)
    made = []
    for obj, points, keys in jobs:
        if not len(keys):
            continue
        paths = paths_from_edges(points, keys, settings.through_angle, settings.tolerance, min_length,
                                 **smoothing_args(settings))
        for n, (pts, closed) in enumerate(paths, start=1):
            made.append(build_curve(f"{obj.name}_curve{n:03d}", pts, closed, coll,
                                    settings.curve_type, settings.corner_angle,
                                    settings.roundness, settings.nurbs_order))
    if made:
        context.view_layer.update()
        core.deselect_all(context.view_layer)
        for c in made:
            c.select_set(True)
        context.view_layer.objects.active = made[0]
    return made


def _report_made(op, made):
    points = sum(_count_points(c.data.splines[0]) for c in made)
    closed = sum(1 for c in made if c.data.splines[0].use_cyclic_u)
    op.report({'INFO'}, f"{TITLE}: {len(made)} curve(s) ({closed} closed), {points} points, in '{COLLECTION}'")


# ---------------------------------------------------------------------------
# Interactive picking
# ---------------------------------------------------------------------------

HOVER_PIXELS = 12.0      # how close the cursor must be to a line to highlight it
JUNCTION_PIXELS = 40.0   # steering happens within this distance of a junction ...
DEAD_ZONE_PIXELS = 14.0  # ... but only once the cursor is this far out along the new line
STEER_CONE = math.radians(35.0)  # and heading along it (within this angle)
STICKY_PIXELS = 6.0      # a line already lit wins ties by this much
TURN_WEIGHT = 6.0        # Waypoints: how strongly routes avoid turning (beyond Straight Through)


class PickState:
    """Everything the Pick Segments tool knows while it runs.

    The candidate edges are cut into runs: stretches between junctions
    (or dead ends). Hovering a run lights up its default path: the run plus
    whatever carries on through junctions within Straight Through. Moving the
    cursor from the lit path, past a junction, onto another run steers the
    path that way, so the user effectively draws the line they want. A click
    adds the lit path (or removes it if it's all chosen already).
    """

    def __init__(self, objects):
        self.names = [o.name for o in objects]
        self.display = {o.name: o.show_wire for o in objects}
        self.signature = None
        self.meshes = []        # MeshEdges per object
        self.points = None      # (P, 3) welded points of every object
        self.offsets = []       # first index of each object's points in self.points
        self.runs = []          # [{"obj", "verts", "keys", "closed"}]
        self.seg_runs = []      # default paths: [([(run, forward)], closed)]
        self.run_seg = []       # default path index of each run
        self.edges = None       # (E, 2) candidate edges, global point indices
        self.edge_run = None    # run of each candidate edge
        self.trace = []         # lit path: [(run, forward)]
        self.last_run = -1      # run the cursor was last on
        self.chosen = set()     # {(object index, a, b)} welded edge keys
        self.history = []       # [(added keys, removed keys)] for undo
        self.request = None     # 'EXTRACT' / 'CANCEL' from the panel buttons
        self._xy = None         # screen positions of all points (last hover)
        self.adj = []           # per object: {vertex: [(neighbour, length)]} over candidate edges
        self.edge_obj = None    # object index of each candidate edge
        self.edge_local = None  # (E, 2) candidate edges as local welded indices
        # waypoint / trace drawing
        self.snap = None        # (object index, vertex) under the cursor
        self.pend_obj = -1      # object of the path being drawn
        self.pend = []          # its vertices so far
        self.marks = []         # len(pend) after each waypoint, for undo
        self.tree = None        # shortest-path tree from the last waypoint
        self.preview = []       # route from the last waypoint to the cursor
        self.dragging = False
        self.branches = []      # steer: faint previews of the ways on at a junction
        self.visible = None     # function(world point) -> bool, set by the operator per mouse move
        self.ref_len = []       # typical edge length per object (routing)
        self.through = math.radians(45.0)
        self.snap_dot = []
        self.lines_chosen = []
        self.lines_hover = []
        self.dots = []          # junctions where the path can be steered
        self.version = 0        # bumped whenever the chosen edges change (for the preview)

    def objects(self):
        return [bpy.data.objects.get(n) for n in self.names]

    # -- building ------------------------------------------------------------

    def rebuild(self, settings):
        """(Re)find runs and default paths from the current settings."""
        self.signature = _signature(settings)
        self.meshes, self.offsets, self.runs, self.seg_runs, self.run_seg = [], [], [], [], []
        self.adj, self.ref_len = [], []
        self.through = settings.through_angle
        pts, edges, edge_run = [], [], []
        offset = 0
        for oi, obj in enumerate(self.objects()):
            me = MeshEdges(obj, settings.weld_distance)
            self.meshes.append(me)
            self.offsets.append(offset)
            keys = [(int(a), int(b)) for a, b in
                    me.keys[me.pick(settings.mode, settings.sharp_angle, settings.include_marked)]]
            key_run = {}
            for verts, closed in chain(keys, me.points, 0.0):
                ri = len(self.runs)
                rk = _path_keys(verts, closed)
                self.runs.append({"obj": oi, "verts": verts, "keys": rk, "closed": closed})
                self.run_seg.append(-1)
                for k in rk:
                    key_run[k] = ri
                edges += [(x + offset, y + offset) for x, y in rk]
                edge_run += [ri] * len(rk)
            for verts, closed in chain(keys, me.points, settings.through_angle):
                si = len(self.seg_runs)
                order = []
                n = len(verts)
                steps = n if closed else n - 1
                for i in range(steps):
                    x, y = verts[i], verts[(i + 1) % n]
                    ri = key_run[(min(x, y), max(x, y))]
                    if order and order[-1][0] == ri:
                        continue
                    order.append((ri, self._forward(ri, x, y)))
                    self.run_seg[ri] = si
                if closed and len(order) > 1 and order[0][0] == order[-1][0]:
                    order.pop()
                self.seg_runs.append((order, closed))
            adj = {}
            for x, y in keys:
                w = float(np.linalg.norm(me.points[x] - me.points[y]))
                adj.setdefault(x, []).append((y, w))
                adj.setdefault(y, []).append((x, w))
            self.adj.append(adj)
            lens = [w for nb in adj.values() for _u, w in nb]
            self.ref_len.append(float(np.median(lens)) if lens else 1.0)
            pts.append(me.points)
            offset += len(me.points)
        self.points = np.concatenate(pts) if pts else np.zeros((0, 3))
        self.edges = np.array(edges, dtype=np.int64).reshape(-1, 2)
        self.edge_run = np.array(edge_run, dtype=np.int64)
        self.edge_obj = np.array([self.runs[r]["obj"] for r in edge_run], dtype=np.int64)
        offs = np.array(self.offsets, dtype=np.int64)
        self.edge_local = self.edges - offs[self.edge_obj][:, None] if len(self.edges) else self.edges
        self.trace, self.last_run = [], -1
        if hasattr(self, "_key_run"):
            del self._key_run
        self.reset_drawing()
        self._lines()

    def _forward(self, ri, x, y):
        """Does stepping x -> y follow run ri's vertex order?"""
        v = self.runs[ri]["verts"]
        n = len(v)
        i, j = v.index(x), v.index(y)
        return (j - i) % n == 1 if self.runs[ri]["closed"] else j > i

    def _ends(self, ri, fwd):
        v = self.runs[ri]["verts"]
        return (v[0], v[-1]) if fwd else (v[-1], v[0])

    # -- hovering --------------------------------------------------------------

    def run_at(self, region, rv3d, mx, my):
        """Run nearest the cursor (within HOVER_PIXELS), or -1."""
        k = self.edge_at(region, rv3d, mx, my, prefer_trace=True)
        return int(self.edge_run[k]) if k >= 0 else -1

    def edge_at(self, region, rv3d, mx, my, prefer_trace=False):
        """Candidate edge nearest the cursor (within HOVER_PIXELS), or -1."""
        if not len(self.edges):
            return -1
        pm = np.array(rv3d.perspective_matrix, dtype=np.float64)
        h = np.c_[self.points, np.ones(len(self.points))] @ pm.T
        w = h[:, 3]
        front = w > 1e-6
        xy = h[:, :2] / np.where(front, w, 1.0)[:, None]
        xy = (xy * 0.5 + 0.5) * (region.width, region.height)
        xy[~front] = np.inf
        self._xy = xy
        a, b = self.edges[:, 0], self.edges[:, 1]
        pa, pb = xy[a], xy[b]
        ok = front[a] & front[b]
        pa, pb = np.where(ok[:, None], pa, 0.0), np.where(ok[:, None], pb, 0.0)
        ab = pb - pa
        m = np.array((mx, my), dtype=np.float64)
        t = np.clip(np.einsum('ij,ij->i', m - pa, ab) / np.maximum(np.einsum('ij,ij->i', ab, ab), 1e-12), 0.0, 1.0)
        d = np.linalg.norm(pa + ab * t[:, None] - m, axis=1)
        d[~ok] = np.inf
        near = np.nonzero(d <= HOVER_PIXELS)[0]
        if not len(near):
            return -1
        near = near[np.argsort(d[near])][:12]
        # only lines the user can see: skip those hidden behind a surface
        seen = []
        for k in near:
            if self.visible is None:
                seen.append(int(k))
                continue
            p = self.points[a[k]] + (self.points[b[k]] - self.points[a[k]]) * t[k]
            if self.visible(Vector(p)):
                seen.append(int(k))
        if not seen:
            return -1
        k = seen[0]
        if prefer_trace and self.trace:  # near a tie, stay on the lit path
            lit = {r for r, _f in self.trace}
            for kt in seen:
                if int(self.edge_run[kt]) in lit and d[kt] <= d[k] + STICKY_PIXELS:
                    return kt
        return k

    def _screen_dist(self, ri, vert, mx, my):
        if self._xy is None:
            return np.inf
        g = self.offsets[self.runs[ri]["obj"]] + vert
        return float(np.hypot(*(self._xy[g] - (mx, my))))

    def hover(self, ri, mx=0.0, my=0.0):
        """Update the lit path for the run under the cursor. Returns True
        if it changed."""
        old, old_dots = list(self.trace), list(self.dots)
        if ri < 0:
            # slipping off the line near the lit path keeps it; far away clears it
            if not self._near_lit_path(mx, my):
                self.trace, self.last_run = [], -1
        elif ri != self.last_run and self._at_junction(ri, mx, my):
            pass  # right on a junction: wait until the cursor heads off along a line
        elif any(r == ri for r, _f in self.trace):
            self.last_run = ri
        elif self._steer(ri, mx, my):
            pass
        elif self._near_lit_junction(ri, mx, my):
            pass  # close to the lit path's junction but not clearly along ri yet
        else:
            self.trace = self._default_path(ri)
            self.last_run = ri
        self._update_dots(mx, my)
        if self.trace != old:
            self._hover_lines()
            return True
        return self.dots != old_dots

    def _at_junction(self, ri, mx, my):
        if not self.trace or self.last_run < 0:
            return False
        shared = set(self.runs[ri]["verts"][::max(1, len(self.runs[ri]["verts"]) - 1)]) & \
            set(self.runs[self.last_run]["verts"][::max(1, len(self.runs[self.last_run]["verts"]) - 1)])
        return any(self._screen_dist(ri, j, mx, my) < DEAD_ZONE_PIXELS for j in shared)

    def _near_lit_path(self, mx, my):
        if not self.trace or self._xy is None:
            return False
        idx = [self.offsets[self.runs[r]["obj"]] + v for r, _f in self.trace for v in self.runs[r]["verts"]]
        d = np.hypot(*(self._xy[idx] - (mx, my)).T)
        return bool(len(d)) and float(d.min()) <= JUNCTION_PIXELS

    def _near_lit_junction(self, ri, mx, my):
        """Cursor is near a junction ri shares with the lit path, but the
        steer test failed: keep the lit path rather than replace it."""
        if not self.trace or self.last_run < 0:
            return False
        if self.runs[ri]["obj"] != self.runs[self.last_run]["obj"]:
            return False
        lv = self.runs[self.last_run]["verts"]
        v = self.runs[ri]["verts"]
        shared = {v[0], v[-1]} & {lv[0], lv[-1]}
        return any(self._screen_dist(ri, j, mx, my) <= JUNCTION_PIXELS for j in shared)

    def _steer(self, ri, mx, my):
        """Cursor moved from the lit path onto run ri near a junction they
        share: keep the path up to that junction and turn onto ri."""
        if not self.trace or self.last_run < 0 or self.runs[ri]["closed"]:
            return False
        if self.runs[ri]["obj"] != self.runs[self.last_run]["obj"]:
            return False
        p = next(i for i, (r, _f) in enumerate(self.trace) if r == self.last_run)
        rl, fl = self.trace[p]
        start, end = self._ends(rl, fl)
        v = self.runs[ri]["verts"]
        for j in (v[0], v[-1]):
            dj = self._screen_dist(ri, j, mx, my)
            if dj > JUNCTION_PIXELS or dj < DEAD_ZONE_PIXELS:
                continue
            if not self._heading_along(ri, j, mx, my):
                continue
            if j == end:
                kept = self.trace[:p + 1]
            elif j == start:
                kept = [(r, not f) for r, f in reversed(self.trace[p:])]
            else:
                continue
            fwd = v[0] == j
            used = {r for r, _f in kept} | {ri}
            self.trace = kept + [(ri, fwd)] + self._continue(ri, fwd, used)
            self.last_run = ri
            return True
        return False

    def _heading_along(self, ri, j, mx, my):
        """Is the cursor out along run ri from junction j (not off to one side)?"""
        v = self.runs[ri]["verts"]
        nxt = v[1] if v[0] == j else v[-2]
        off = self.offsets[self.runs[ri]["obj"]]
        pj, pn = self._xy[off + j], self._xy[off + nxt]
        u, c = pn - pj, np.array((mx, my)) - pj
        nu, nc = np.linalg.norm(u), np.linalg.norm(c)
        if nu < 1e-6 or nc < 1e-6:
            return False
        return float(np.dot(u, c) / (nu * nc)) >= math.cos(STEER_CONE)

    def _default_path(self, ri):
        si = self.run_seg[ri]
        return list(self.seg_runs[si][0]) if si >= 0 else [(ri, True)]

    def _continue(self, ri, fwd, used):
        """The default path beyond the far end of run ri (traveled fwd)."""
        si = self.run_seg[ri]
        if si < 0:
            return []
        order, closed = self.seg_runs[si]
        i = next(k for k, (r, _f) in enumerate(order) if r == ri)
        same = order[i][1] == fwd
        n = len(order)
        out = []
        for step in range(1, n):
            k = i + step if same else i - step
            if closed:
                k %= n
            elif not 0 <= k < n:
                break
            r, f = order[k]
            if r in used:
                break
            out.append((r, f if same else not f))
            used.add(r)
        return out

    def _update_dots(self, mx, my):
        """Junctions of the run under the cursor where the path can turn,
        with a faint preview of each other way on from there."""
        self.dots, self.branches = [], []
        if self.last_run < 0 or self.runs[self.last_run]["closed"]:
            return
        oi = self.runs[self.last_run]["obj"]
        v = self.runs[self.last_run]["verts"]
        on_path = {r for r, _f in self.trace}
        pts = self.meshes[oi].points
        for j in {v[0], v[-1]}:
            if self._screen_dist(self.last_run, j, mx, my) > JUNCTION_PIXELS * 1.5:
                continue
            self.dots.append(tuple(pts[j]))
            for nb, _w in self.adj[oi].get(j, ()):
                k = (min(j, nb), max(j, nb))
                for ri in self._runs_with_key(oi, k):
                    if ri in on_path:
                        continue
                    self.branches += [tuple(pts[i]) for a, b in self.runs[ri]["keys"] for i in (a, b)]

    def _runs_with_key(self, oi, key):
        if not hasattr(self, "_key_run"):
            self._key_run = {}
            for ri, r in enumerate(self.runs):
                for kk in r["keys"]:
                    self._key_run[(r["obj"], kk)] = ri
        ri = self._key_run.get((oi, key))
        return [] if ri is None else [ri]

    # -- waypoints and trace ---------------------------------------------------

    def reset_drawing(self):
        self.pend_obj, self.pend, self.marks = -1, [], []
        self.tree, self.preview, self.dragging, self.snap = None, [], False, None
        self.snap_dot = []
        self.branches = []

    def snap_at(self, region, rv3d, mx, my):
        """The edge end nearest the cursor on the line under it: (object, vertex) or None."""
        k = self.edge_at(region, rv3d, mx, my)
        if k < 0:
            return None
        ga, gb = self.edges[k]
        da = np.hypot(*(self._xy[ga] - (mx, my)))
        db = np.hypot(*(self._xy[gb] - (mx, my)))
        oi = int(self.edge_obj[k])
        a, b = (int(x) for x in self.edge_local[k])
        pick = a if da <= db else b
        # hysteresis: keep the current snap unless the other end is clearly nearer
        if self.snap and self.snap[0] == oi and self.snap[1] in (a, b) and self.snap[1] != pick:
            keep_d = da if self.snap[1] == a else db
            if keep_d < 1.4 * min(da, db):
                return self.snap
        return (oi, pick)

    def _smooth_tree(self, oi, src, came_from=None, blocked=(), limit=300000, target=None):
        """Cheapest routes from src along candidate edges, where cost is
        length plus a penalty for turning (gentle within Straight Through,
        steep beyond it). Returns (best state per vertex, prev map)."""
        import heapq
        adj, pts, lref = self.adj[oi], self.meshes[oi].points, self.ref_len[oi]
        through = max(self.through, math.radians(1.0))
        start = (src, -1 if came_from is None else came_from)
        dist, prev, best, done = {start: 0.0}, {start: None}, {}, set()
        heap = [(0.0, src, start[1])]
        while heap and len(done) < limit:
            d, v, p = heapq.heappop(heap)
            if (v, p) in done:
                continue
            done.add((v, p))
            best.setdefault(v, (v, p))
            if v == target:
                break
            din = pts[v] - pts[p] if p >= 0 else None
            for u, w in adj.get(v, ()):
                if u == p or (min(v, u), max(v, u)) in blocked:
                    continue
                cost = w
                if din is not None:
                    dout = pts[u] - pts[v]
                    c = float(np.dot(din, dout) / max(np.linalg.norm(din) * np.linalg.norm(dout), 1e-12))
                    turn = math.acos(max(-1.0, min(1.0, c)))
                    if turn <= through:
                        cost += lref * 0.25 * (turn / through) ** 2
                    else:
                        cost += lref * (0.25 + TURN_WEIGHT * 4 * ((turn - through) / (math.pi / 2)) ** 2)
                ns, nd = (u, v), d + cost
                if nd < dist.get(ns, float("inf")):
                    dist[ns], prev[ns] = nd, (v, p)
                    heapq.heappush(heap, (nd, u, v))
        return best, prev

    def _smooth_route(self, v):
        """Vertices from the last waypoint to v along the cached tree."""
        if self.tree is None:
            return None
        best, prev = self.tree
        state = best.get(v)
        if state is None:
            return None
        out = []
        while state is not None:
            out.append(state[0])
            state = prev[state]
        return out[::-1]

    def _pend_keys(self):
        p = self.pend
        return {(min(a, b), max(a, b)) for a, b in zip(p, p[1:])}

    def _grow_tree(self):
        came = self.pend[-2] if len(self.pend) > 1 else None
        # nearby routes up front (for the live preview); far clicks search on demand
        self.tree = self._smooth_tree(self.pend_obj, self.pend[-1], came, blocked=self._pend_keys(),
                                      limit=40000)

    def wp_hover(self, snap):
        """Cursor moved: snap marker, and a preview route from the last waypoint."""
        self.snap = snap
        self.preview = []
        if snap and self.pend and snap[0] == self.pend_obj:
            self.preview = self._smooth_route(snap[1]) or []
        self._draw_pending()

    def wp_click(self):
        """Add a waypoint at the snapped point."""
        if self.snap is None:
            return False
        oi, v = self.snap
        if not self.pend or oi != self.pend_obj:
            self.commit_pending()
            self.pend_obj, self.pend, self.marks = oi, [v], [1]
        else:
            route = self._smooth_route(v)
            if route is None:  # beyond the preview's reach: search all the way
                came = self.pend[-2] if len(self.pend) > 1 else None
                self.tree = self._smooth_tree(oi, self.pend[-1], came, blocked=self._pend_keys(), target=v)
                route = self._smooth_route(v)
            if not route or len(route) < 2:
                return False
            self.pend += route[1:]
            self.marks.append(len(self.pend))
        self._grow_tree()
        self.preview = []
        self._draw_pending()
        return True

    def wp_back(self):
        """Remove the last waypoint (or undo the last added path)."""
        if not self.pend:
            return self.undo()
        self.marks.pop()
        if not self.marks:
            self.reset_drawing()
        else:
            self.pend = self.pend[:self.marks[-1]]
            self._grow_tree()
        self._draw_pending()
        return True

    def commit_pending(self):
        """Add the path being drawn to the chosen edges."""
        keys = {(self.pend_obj, a, b) for a, b in self._pend_keys()} if self.pend else set()
        self.pend_obj, self.pend, self.marks, self.tree, self.preview = -1, [], [], None, []
        added = keys - self.chosen
        if added:
            self.chosen |= added
            self.history.append((added, set()))
        self._lines()
        self._draw_pending()
        return bool(added)

    def remove_run_at(self, k):
        """Ctrl+click: take the chosen run under the cursor back out."""
        if k < 0:
            return False
        r = self.runs[int(self.edge_run[k])]
        keys = {(r["obj"], a, b) for a, b in r["keys"]} & self.chosen
        if not keys:
            return False
        self.chosen -= keys
        self.history.append((set(), keys))
        self._lines()
        return True

    def _draw_pending(self):
        if self.pend_obj >= 0 or self.snap:
            oi = self.pend_obj if self.pend_obj >= 0 else self.snap[0]
            pts = self.meshes[oi].points
            line = list(self.pend) + (self.preview[1:] if self.preview else [])
            self.lines_hover = [tuple(pts[i]) for a, b in zip(line, line[1:]) for i in (a, b)]
            marks = [self.pend[m - 1] for m in self.marks]
            self.dots = [tuple(pts[i]) for i in marks]
        else:
            self.lines_hover, self.dots = [], []
        self.snap_dot = [tuple(self.meshes[self.snap[0]].points[self.snap[1]])] if self.snap else []

    # -- choosing --------------------------------------------------------------

    def trace_keys(self):
        return {(self.runs[r]["obj"], a, b) for r, _f in self.trace for a, b in self.runs[r]["keys"]}

    def click(self):
        """Add the lit path, or remove it if it's all chosen already."""
        keys = self.trace_keys()
        if not keys:
            return False
        if keys <= self.chosen:
            self.chosen -= keys
            self.history.append((set(), keys))
        else:
            added = keys - self.chosen
            self.chosen |= added
            self.history.append((added, set()))
        self._lines()
        return True

    def undo(self):
        if not self.history:
            return False
        added, removed = self.history.pop()
        self.chosen -= added
        self.chosen |= removed
        self._lines()
        return True

    def chosen_count(self):
        """How many runs are fully chosen."""
        return sum(1 for r in self.runs if r["keys"] and
                   all((r["obj"], a, b) in self.chosen for a, b in r["keys"]))

    def _hover_lines(self):
        self.lines_hover = [tuple(self.meshes[self.runs[r]["obj"]].points[i])
                            for r, _f in self.trace for a, b in self.runs[r]["keys"] for i in (a, b)]

    def _lines(self):
        self.version += 1
        self.lines_chosen = [tuple(self.meshes[oi].points[i]) for oi, a, b in self.chosen for i in (a, b)]
        self._hover_lines()

    def jobs(self, with_pending=False):
        """[(object, welded points, chosen edge keys)]; with_pending adds the
        path still being drawn (for the preview)."""
        out = []
        pend = {(self.pend_obj, a, b) for a, b in self._pend_keys()} if with_pending and self.pend else set()
        for oi, obj in enumerate(self.objects()):
            keys = [(a, b) for o, a, b in self.chosen | pend if o == oi]
            if obj is not None and keys:
                out.append((obj, self.meshes[oi].points, np.array(keys, dtype=np.int64)))
        return out

    def restore_display(self):
        for name, show_wire in self.display.items():
            obj = bpy.data.objects.get(name)
            if obj is not None:
                obj.show_wire = show_wire


def _path_keys(verts, closed):
    n = len(verts)
    pairs = [(verts[i], verts[i + 1]) for i in range(n - 1)]
    if closed:
        pairs.append((verts[-1], verts[0]))
    return [(min(a, b), max(a, b)) for a, b in pairs]


def _signature(settings):
    return (settings.mode, round(settings.sharp_angle, 5), settings.include_marked,
            round(settings.through_angle, 5), round(settings.weld_distance, 7))


def make_visibility(context, rv3d):
    """function(world point) -> True when nothing in the scene hides that
    point from the viewport camera (the point's own surface doesn't count)."""
    depsgraph = context.evaluated_depsgraph_get()
    scene = context.scene
    view_inv = rv3d.view_matrix.inverted()
    eye = view_inv.translation
    forward = (view_inv.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
    perspective = rv3d.is_perspective

    def visible(p):
        origin = eye if perspective else p - forward * 10000.0
        ray = p - origin
        dist = ray.length
        if dist < 1e-6:
            return True
        eps = max(0.003, dist * 2e-4)
        hit, *_rest = scene.ray_cast(depsgraph, origin, ray / dist, distance=dist - eps)
        return not hit
    return visible


_pick = None          # PickState while Pick Segments runs
_pick_handle = None   # viewport draw handler


def _draw_polyline(points, color, width):
    if not points:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    try:
        shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    except (ValueError, SystemError):
        core.draw_lines(points, color, width, depth=False)
        return
    vp = gpu.state.viewport_get()
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    shader.bind()
    shader.uniform_float("viewportSize", (vp[2], vp[3]))
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", color)
    batch_for_shader(shader, 'LINES', {"pos": points}).draw(shader)
    gpu.state.blend_set('NONE')


# ---------------------------------------------------------------------------
# Preview: the curves as they will be made
# ---------------------------------------------------------------------------

PREVIEW_COLOUR = (1.0, 0.35, 0.9, 0.95)
RESOLUTION = 12            # samples per segment, as Blender's default curve resolution
_preview = {"key": None, "lines": [], "count": 0, "points": 0}
_mesh_cache = {}           # (object, transform, vertex count, weld) -> MeshEdges


def _bezier(p0, h0, h1, p1, n):
    out = []
    for k in range(1, n + 1):
        t = k / n
        u = 1.0 - t
        out.append(p0 * (u * u * u) + h0 * (3 * u * u * t) + h1 * (3 * u * t * t) + p1 * (t * t * t))
    return out


def bezier_handles(pts, closed, sharp, roundness):
    """Handles as Blender sets them: Vector handles (a third of the way to the
    neighbor) at corners, Auto handles elsewhere, the smooth ones scaled by
    roundness."""
    n = len(pts)
    out = []
    for i, p in enumerate(pts):
        if closed:
            prev, nxt = pts[i - 1], pts[(i + 1) % n]
        else:
            prev = pts[i - 1] if i > 0 else p * 2 - pts[1]
            nxt = pts[i + 1] if i < n - 1 else p * 2 - pts[i - 1]
        if sharp[i]:
            out.append((p + (prev - p) / 3.0, p + (nxt - p) / 3.0))
            continue
        da, db = p - prev, nxt - p
        la, lb = max(da.length, 1e-9), max(db.length, 1e-9)
        t = da / la + db / lb
        length = t.length * 2.5614
        if length < 1e-9:
            out.append((p.copy(), p.copy()))
            continue
        out.append((p - t * (la / length) * roundness, p + t * (lb / length) * roundness))
    return out


def _nurbs(ctrl, closed, order, n_samples):
    """Points along a uniform NURBS (all weights 1): end points reached on
    open paths, wrapped on closed ones, as Blender draws it."""
    k = max(2, min(order, len(ctrl)))
    if closed:
        P = list(ctrl) + list(ctrl[:k - 1])
        knots = list(range(len(P) + k))
        lo, hi = k - 1, len(P)
    else:
        P = list(ctrl)
        m = len(P)
        knots = [0] * k + list(range(1, m - k + 1)) + [m - k + 1] * k
        lo, hi = 0, m - k + 1
    out = []
    for s_i in range(n_samples + 1):
        u = lo + (hi - lo) * s_i / n_samples
        if not closed and s_i == n_samples:
            out.append(P[-1].copy())
            continue
        span = k - 1
        while span < len(P) - 1 and knots[span + 1] <= u:
            span += 1
        d = [P[j + span - k + 1].copy() for j in range(k)]
        for r in range(1, k):
            for j in range(k - 1, r - 1, -1):
                i = j + span - k + 1
                den = knots[i + k - r] - knots[i]
                a = (u - knots[i]) / den if den else 0.0
                d[j] = d[j - 1] * (1 - a) + d[j] * a
        out.append(d[k - 1])
    return out


def curve_samples(pts, closed, curve_type, corner_angle, roundness, order):
    """The curve build_curve would make from these points, as a polyline."""
    if len(pts) < 2:
        return list(pts)
    if curve_type == 'POLY':
        return list(pts) + ([pts[0]] if closed else [])
    sharp = corner_flags(pts, closed, corner_angle)
    if curve_type == 'BEZIER':
        h = bezier_handles(pts, closed, sharp, roundness)
        out = [pts[0]]
        n = len(pts)
        for i in range(n if closed else n - 1):
            j = (i + 1) % n
            out += _bezier(pts[i], h[i][1], h[j][0], pts[j], RESOLUTION)
        return out
    seq = []
    for p, corner in zip(pts, sharp):
        seq.append(p)
        if corner and len(pts) > 2:
            seq += [p.copy() for _ in range(max(1, order - 2))]
    seq = seq if len(seq) >= 3 else list(pts)
    return _nurbs(seq, closed, order, RESOLUTION * len(seq))


def _cached_mesh(obj, weld):
    key = (obj.name, tuple(round(v, 5) for row in obj.matrix_world for v in row),
           len(obj.data.vertices), len(obj.data.edges), round(weld, 7))
    me = _mesh_cache.get(key)
    if me is None:
        if len(_mesh_cache) > 16:
            _mesh_cache.clear()
        me = _mesh_cache[key] = MeshEdges(obj, weld)
    return me


def preview_sources(context, settings):
    """(jobs, minimum length, cache key) for the preview: only the lines
    already picked, and only while picking. Nothing un-picked is ever drawn."""
    if _pick is None or not _pick.chosen:
        _preview.update(key=None, lines=[], count=0, points=0)
        return None, 0.0, None
    shape = (settings.curve_type, round(settings.corner_angle, 5), settings.smooth_passes,
             settings.keep_corners, round(settings.roundness, 4), settings.nurbs_order,
             round(settings.tolerance, 6), round(settings.through_angle, 5))
    key = ("pick", _pick.version, shape)
    if key == _preview["key"]:
        return None, 0.0, key
    return _pick.jobs(), 0.0, key


def update_preview(context, settings):
    jobs, min_length, key = preview_sources(context, settings)
    if jobs is None or key is None:
        return
    lines, count, points = [], 0, 0
    for _obj, pts_all, keys in jobs:
        if not len(keys):
            continue
        for pts, closed in paths_from_edges(pts_all, keys, settings.through_angle, settings.tolerance,
                                            min_length, **smoothing_args(settings)):
            line = curve_samples(pts, closed, settings.curve_type, settings.corner_angle,
                                 settings.roundness, settings.nurbs_order)
            lines += [tuple(q) for a, b in zip(line, line[1:]) for q in (a, b)]
            count += 1
            points += len(pts)
    _preview.update(key=key, lines=lines, count=count, points=points)


def _draw_preview():
    context = bpy.context
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "ziggys_kitchen"):
        return
    settings = settings_of(context)
    if not settings.show_preview or not core.is_open(KEY) or context.mode != 'OBJECT':
        return
    try:
        update_preview(context, settings)
    except Exception:          # a mesh being edited elsewhere: try again next redraw
        _preview["key"] = None
        return
    _draw_polyline(_preview["lines"], PREVIEW_COLOUR, 3.0)


def _draw_pick():
    _draw_preview()
    if _pick is None:
        return
    _draw_polyline(_pick.lines_chosen, core.theme_color("object_active", 1.0), 4.0)
    _draw_polyline(_pick.branches, (0.3, 1.0, 1.0, 0.35), 3.0)
    _draw_polyline(_pick.lines_hover, (1.0, 1.0, 0.25, 0.9), 5.0)
    _draw_dots(_pick.dots, (0.3, 1.0, 1.0, 1.0), 12.0)
    _draw_dots(_pick.snap_dot, (1.0, 1.0, 1.0, 1.0), 9.0)


def _draw_dots(points, color, size):
    if not points:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    try:
        shader = gpu.shader.from_builtin('POINT_UNIFORM_COLOR')
    except (ValueError, SystemError):
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    gpu.state.point_size_set(size)
    shader.bind()
    shader.uniform_float("color", color)
    batch_for_shader(shader, 'POINTS', {"pos": points}).draw(shader)
    gpu.state.point_size_set(1.0)
    gpu.state.blend_set('NONE')


def _view3d_under_mouse(context, event):
    """(area, region) of the 3D viewport main region under the mouse."""
    screen = context.window.screen if context.window else None
    for area in screen.areas if screen else ():
        if area.type != 'VIEW_3D':
            continue
        for region in area.regions:
            if (region.type == 'WINDOW'
                    and region.x <= event.mouse_x < region.x + region.width
                    and region.y <= event.mouse_y < region.y + region.height):
                # skip the overlapping sidebar / toolbar
                for other in area.regions:
                    if other.type in {'UI', 'TOOLS', 'HEADER', 'TOOL_HEADER'} and other.width > 1 and \
                            other.x <= event.mouse_x < other.x + other.width and \
                            other.y <= event.mouse_y < other.y + other.height:
                        return None, None
                return area, region
    return None, None


def _end_pick(context):
    global _pick
    if _pick is not None:
        _pick.restore_display()
    _pick = None
    try:
        context.workspace.status_text_set(None)
    except AttributeError:
        pass
    core.tag_redraw(context)


NAV_EVENTS = {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'WHEELINMOUSE', 'WHEELOUTMOUSE',
              'TRACKPADPAN', 'TRACKPADZOOM', 'MOUSEROTATE', 'NDOF_MOTION',
              'NUMPAD_0', 'NUMPAD_1', 'NUMPAD_2', 'NUMPAD_3', 'NUMPAD_4', 'NUMPAD_5', 'NUMPAD_6',
              'NUMPAD_7', 'NUMPAD_8', 'NUMPAD_9', 'NUMPAD_PERIOD', 'NUMPAD_PLUS', 'NUMPAD_MINUS',
              'HOME', 'ACCENT_GRAVE'}


# ---------------------------------------------------------------------------
# Heavy-work warning
# ---------------------------------------------------------------------------
# Picking and extracting walk every candidate edge in Python. On a complex
# model, All Edges (every edge is a candidate) or Extract All can keep
# Blender busy long enough to look frozen, so both ask first above these.

HEAVY_EDGES_ALL = 20000      # All Edges: candidate edges = every edge
HEAVY_EDGES = 150000         # Sharp Edges / Open Borders: total edges scanned


def workload(context, settings):
    """(total edges of the selected meshes, True when the job is heavy)."""
    edges = sum(len(o.data.edges) for o in _meshes(context))
    limit = HEAVY_EDGES_ALL if settings.mode == 'ALL' else HEAVY_EDGES
    return edges, edges > limit


def draw_heavy_warning(layout, context, settings, what):
    edges, _heavy = workload(context, settings)
    col = layout.column(align=True)
    col.label(text=f"{what} on {edges:,} edges", icon='ERROR')
    if settings.mode == 'ALL':
        col.label(text="with All Edges can keep Blender busy for a long time,")
    else:
        col.label(text="can keep Blender busy for a long time,")
    col.label(text="and it may look frozen until it finishes.")
    col.label(text="Save first. Sharp Edges or Open Borders are much lighter.")


class ZK_OT_curves_pick(bpy.types.Operator):
    """Turn on the wireframe overlay of the selected meshes and draw the
    lines you want: hover a line, steer through junctions by moving onto the
    next line, click to add or remove, Enter to make curves, Esc to cancel"""
    bl_idname = "object.zk_curves_pick"
    bl_label = "Pick Segments"
    bl_options = {'REGISTER', 'UNDO'}

    _timer = None
    _style = None

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and _pick is None and bool(_meshes(context))

    def invoke(self, context, event):
        if workload(context, settings_of(context))[1]:
            return context.window_manager.invoke_props_dialog(self, width=380, confirm_text="Pick Anyway")
        return self._start(context)

    def draw(self, context):
        draw_heavy_warning(self.layout, context, settings_of(context), "Picking")

    def execute(self, context):
        return self._start(context)

    def _start(self, context):
        global _pick
        self._style = settings_of(context).draw_style
        objects = _meshes(context)
        _pick = PickState(objects)
        try:
            _pick.rebuild(settings_of(context))
        except Exception:
            _pick = None
            raise
        for obj in objects:
            obj.show_wire = True  # Object > Viewport Display > Wireframe
        self._timer = context.window_manager.event_timer_add(0.1, window=context.window)
        context.window_manager.modal_handler_add(self)
        self._status(context)
        core.tag_redraw(context)
        return {'RUNNING_MODAL'}

    HELP = {
        'WAYPOINTS': "click points on the lines (path follows the edges)  |  right-click / Space: end path  |  "
                     "Backspace: remove last point",
        'STEER': "hover a line, steer at a junction (blue dot) onto the next line, click to add  |  "
                 "Backspace: undo",
    }

    def _status(self, context):
        n = _pick.chosen_count() if _pick else 0
        style = settings_of(context).draw_style
        context.workspace.status_text_set(
            f"{TITLE} ({n} chosen): {self.HELP[style]}  |  Ctrl+click: remove a line  |  "
            "Enter: make curves  |  Esc: cancel  |  middle mouse: navigate")

    def _stop(self, context):
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None
        _end_pick(context)

    def modal(self, context, event):
        if _pick is None:  # file loaded or add-on disabled
            self._stop(context)
            return {'CANCELLED'}
        settings = settings_of(context)

        if event.type == 'TIMER':
            if _pick.request == 'CANCEL':
                self._stop(context)
                return {'CANCELLED'}
            if _pick.request == 'EXTRACT':
                return self._extract(context, settings)
            if _signature(settings) != _pick.signature:
                _pick.rebuild(settings)
                core.tag_redraw(context)
            return {'PASS_THROUGH'}

        style = settings.draw_style
        if style != self._style:  # style changed in the panel
            self._style = style
            _pick.trace, _pick.last_run = [], -1
            _pick.commit_pending()
            _pick.reset_drawing()
            self._status(context)
            core.tag_redraw(context)

        if event.type == 'ESC' and event.value == 'PRESS':
            self._stop(context)
            self.report({'INFO'}, "Pick canceled")
            return {'CANCELLED'}
        if event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            return self._extract(context, settings)
        if event.value == 'PRESS' and (event.type == 'BACK_SPACE' or (event.type == 'Z' and event.ctrl)):
            changed = _pick.wp_back() if style == 'WAYPOINTS' else _pick.undo()
            if changed:
                self._status(context)
                core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        if event.type == 'SPACE' and event.value == 'PRESS':
            if style == 'WAYPOINTS' and _pick.pend:
                _pick.commit_pending()
                self._status(context)
                core.tag_redraw(context)
                return {'RUNNING_MODAL'}
            return self._extract(context, settings)

        area, region = _view3d_under_mouse(context, event)
        if region is None:
            return {'PASS_THROUGH'}  # sidebar, other editors: work as normal
        if event.type in NAV_EVENTS:
            return {'PASS_THROUGH'}
        mx, my = event.mouse_x - region.x, event.mouse_y - region.y
        rv3d = region.data
        _pick.visible = None if settings.through_surfaces else make_visibility(context, rv3d)

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS' and event.ctrl:
            if _pick.remove_run_at(_pick.edge_at(region, rv3d, mx, my)):
                self._status(context)
                core.tag_redraw(context)
            return {'RUNNING_MODAL'}

        if style == 'STEER':
            if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
                if _pick.hover(_pick.run_at(region, rv3d, mx, my), mx, my):
                    area.tag_redraw()
                return {'PASS_THROUGH'}
            if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
                if not _pick.trace:
                    _pick.hover(_pick.run_at(region, rv3d, mx, my), mx, my)
                if _pick.click():
                    self._status(context)
                    core.tag_redraw(context)
                return {'RUNNING_MODAL'}
        elif style == 'WAYPOINTS':
            if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
                _pick.wp_hover(_pick.snap_at(region, rv3d, mx, my))
                area.tag_redraw()
                return {'PASS_THROUGH'}
            if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
                _pick.wp_hover(_pick.snap_at(region, rv3d, mx, my))
                if _pick.wp_click():
                    core.tag_redraw(context)
                return {'RUNNING_MODAL'}
            if event.type == 'RIGHTMOUSE' and event.value == 'PRESS':
                if _pick.commit_pending():
                    self._status(context)
                core.tag_redraw(context)
                return {'RUNNING_MODAL'}
        if event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'TAB', 'X', 'DEL', 'G', 'R', 'S'}:
            return {'RUNNING_MODAL'}  # keep clicks and edits off the scene while picking
        return {'PASS_THROUGH'}

    def _extract(self, context, settings):
        _pick.commit_pending()
        jobs = _pick.jobs()
        self._stop(context)  # puts the wireframe display back first
        if not jobs:
            self.report({'WARNING'}, "Nothing chosen: no curves made")
            return {'CANCELLED'}
        made = make_curves(context, settings, jobs, min_length=0.0)
        if not made:
            self.report({'WARNING'}, "No curves made")
            return {'CANCELLED'}
        _report_made(self, made)
        return {'FINISHED'}


class ZK_OT_curves_pick_finish(bpy.types.Operator):
    """Finish picking"""
    bl_idname = "object.zk_curves_pick_finish"
    bl_label = "Finish Picking"
    bl_options = {'INTERNAL'}

    action: EnumProperty(items=[('EXTRACT', "Make Curves", "Make curves from the chosen segments"),
                                ('CANCEL', "Cancel", "Stop picking and put the display back")])

    @classmethod
    def description(cls, context, properties):
        return ("Make curves from the chosen segments" if properties.action == 'EXTRACT'
                else "Stop picking and put the display back")

    def execute(self, context):
        if _pick is not None:
            _pick.request = self.action
        return {'FINISHED'}


class ZK_OT_curves_preview(bpy.types.Operator):
    """Show or hide, while picking, the picked lines as the curves they will
    become (smoothing, simplify and curve type). Changes show at once"""
    bl_idname = "view3d.zk_curves_preview"
    bl_label = "Preview Curves"

    def execute(self, context):
        settings = settings_of(context)
        settings.show_preview = not settings.show_preview
        _preview["key"] = None
        return {'FINISHED'}


class ZK_OT_curves_extract(bpy.types.Operator):
    """Make a curve for every segment the Pick mode finds on the selected
    meshes, without picking"""
    bl_idname = "object.zk_curves_extract"
    bl_label = "Extract All"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and _pick is None and bool(_meshes(context))

    def invoke(self, context, event):
        if workload(context, settings_of(context))[1]:
            return context.window_manager.invoke_props_dialog(self, width=380, confirm_text="Extract Anyway")
        return self.execute(context)

    def draw(self, context):
        draw_heavy_warning(self.layout, context, settings_of(context), "Extract All")

    def execute(self, context):
        settings = settings_of(context)
        jobs = []
        for obj in _meshes(context):
            me = MeshEdges(obj, settings.weld_distance)
            mask = me.pick(settings.mode, settings.sharp_angle, settings.include_marked)
            jobs.append((obj, me.points, me.keys[mask]))
        made = make_curves(context, settings, jobs, settings.min_length)
        if not made:
            self.report({'WARNING'}, "No paths found (try another Pick mode or a lower Minimum Length)")
            return {'CANCELLED'}
        _report_made(self, made)
        return {'FINISHED'}


def clear_report(context):
    """Switching to another tool stops picking."""
    if _pick is not None:
        _pick.request = 'CANCEL'


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

DRAW_HELP = {
    'WAYPOINTS': ("Click points on the lines; the path", "follows the edges between clicks.",
                  "Right-click or Space ends a path.", "Backspace removes the last point."),
    'STEER': ("Hover a line; at a junction (blue dot)", "move onto the next line to steer.",
              "Click adds/removes; Backspace undoes."),
}


def draw(layout, context):
    """Body of this tool's panel."""
    settings = settings_of(context)
    layout.prop(settings, "mode", text="")
    if _meshes(context) and workload(context, settings)[1]:
        r = layout.row()
        r.alert = True
        r.label(text=f"Heavy: {workload(context, settings)[0]:,} edges"
                     + (" with All Edges" if settings.mode == 'ALL' else ""), icon='ERROR')
    col = layout.column(align=True)
    if settings.mode == 'SHARP':
        col.prop(settings, "sharp_angle")
        col.prop(settings, "include_marked")
    col.prop(settings, "through_angle")
    col.prop(settings, "weld_distance")
    col.prop(settings, "tolerance")
    col = layout.column(align=True)
    col.row(align=True).prop(settings, "curve_type", expand=True)
    col.prop(settings, "corner_angle")
    row = col.row(align=True)
    row.prop(settings, "smooth_passes")
    sub = row.row(align=True)
    sub.active = settings.smooth_passes > 0
    sub.prop(settings, "keep_corners", text="", icon='MOD_SMOOTH' if not settings.keep_corners else 'SHARPCURVE')
    if settings.curve_type == 'BEZIER':
        col.prop(settings, "roundness", slider=True)
    elif settings.curve_type == 'NURBS':
        col.prop(settings, "nurbs_order")

    row = layout.row(align=True)
    row.operator(ZK_OT_curves_preview.bl_idname, icon='HIDE_ON' if settings.show_preview else 'HIDE_OFF',
                 text="Hide Curve Preview" if settings.show_preview else "Preview Curves")
    if settings.show_preview and (_pick is None or not _pick.chosen):
        layout.label(text="Shows your picked lines while picking", icon='INFO')
    elif settings.show_preview and _preview["key"] is not None:
        layout.label(text=f"Preview: {_preview['count']} curve(s), {_preview['points']} points", icon='CURVE_BEZCURVE')

    layout.label(text="Draw Style")
    layout.row(align=True).prop(settings, "draw_style", expand=True)
    layout.prop(settings, "through_surfaces")

    if _pick is not None:
        box = layout.box()
        box.label(text=f"Picking: {_pick.chosen_count()} piece(s) chosen", icon='RESTRICT_SELECT_OFF')
        col = box.column(align=True)
        for line in DRAW_HELP[settings.draw_style]:
            col.label(text=line)
        col.label(text="Ctrl+click removes a chosen line")
        row = box.row(align=True)
        row.operator(ZK_OT_curves_pick_finish.bl_idname, text="Make Curves", icon=ICON).action = 'EXTRACT'
        row.operator(ZK_OT_curves_pick_finish.bl_idname, text="Cancel", icon='X').action = 'CANCEL'
        return

    has_mesh = bool(_meshes(context))
    col = layout.column(align=True)
    col.enabled = has_mesh and context.mode == 'OBJECT'
    col.scale_y = 1.3
    col.operator(ZK_OT_curves_pick.bl_idname, icon='RESTRICT_SELECT_OFF')
    row = layout.row(align=True)
    row.enabled = has_mesh and context.mode == 'OBJECT'
    row.operator(ZK_OT_curves_extract.bl_idname, icon=ICON)
    row.prop(settings, "min_length", text="Min")
    if not has_mesh:
        layout.label(text="Select a mesh first", icon='INFO')


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

property_classes = (ZK_PG_mesh_curves,)
classes = (ZK_OT_curves_pick, ZK_OT_curves_pick_finish, ZK_OT_curves_preview, ZK_OT_curves_extract)


@bpy.app.handlers.persistent
def _on_load_pre(*_args):
    global _pick
    _pick = None  # the old file's objects are gone; the modal stops itself
    _mesh_cache.clear()
    _preview["key"] = None


def register_properties():
    for cls in property_classes:
        bpy.utils.register_class(cls)


def unregister_properties():
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)


def register():
    global _pick_handle
    for cls in classes:
        bpy.utils.register_class(cls)
    if _on_load_pre not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_on_load_pre)
    if not bpy.app.background:
        _pick_handle = bpy.types.SpaceView3D.draw_handler_add(_draw_pick, (), 'WINDOW', 'POST_VIEW')


def unregister():
    global _pick, _pick_handle
    if _pick is not None:
        _pick.restore_display()
        _pick = None
    if _on_load_pre in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load_pre)
    if _pick_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_pick_handle, 'WINDOW')
        _pick_handle = None
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
