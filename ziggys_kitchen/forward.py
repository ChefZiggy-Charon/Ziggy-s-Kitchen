"""Forward indicator: draws a small rounded 3D starship in the viewport whose
nose points down -Y, the direction No Man's Sky treats as forward for a base.
The ship is a fighter built from a few smooth shapes (a lofted fuselage,
pillow-edged wings, capsule engines, a canopy bubble), smooth-shaded and
slightly see-through in the theme's active colour. Toggled by the eye icon in
the main panel header.

Placement: the world origin while the scene has no NMS parts. Once parts
exist, it sits on the Y axis 10 m in front (-Y) of the front-most part,
just above the ground, so it never overlaps the build.
"""

import math

import bpy
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

from . import core

GAP = 10.0       # metres in front of the front-most part
LIFT = 0.05      # metres above the ground plane
SHIP_LENGTH = 6  # the ship is about 6 m nose to tail

_UNSET = object()
_anchor_cache = _UNSET  # front-most part Y, None when there are no parts
_cache_scene = 0        # the scene (pointer) _anchor_cache was worked out for
_object_count = -1      # len(bpy.data.objects) when last looked: parts added / removed
_draw_handle = None
_stats = {"anchor_scans": 0}    # how often the parts were measured (tests, overhead probe)


def front_y(scene):
    """Lowest world Y of any NMS part's box (None without parts), in one numpy
    pass over scene.objects (matrix_world + bound_box through foreach_get;
    0.12.2: a Python loop over 8 corners per part before)."""
    import numpy as np
    objs = scene.objects
    n = len(objs)
    if not n:
        return None
    mask = np.fromiter(("ObjectID" in o for o in objs), dtype=bool, count=n)
    if not mask.any():
        return None
    mw = np.empty(n * 16, dtype=np.float32)
    objs.foreach_get("matrix_world", mw)
    bb = np.empty(n * 24, dtype=np.float32)
    objs.foreach_get("bound_box", bb)
    mw = mw.reshape(n, 4, 4)[mask].astype(np.float64)     # column-major: row k = column k
    bb = bb.reshape(n, 8, 3)[mask].astype(np.float64)
    y = np.einsum('nkj,nj->nk', bb, mw[:, :3, 1]) + mw[:, 3, None, 1]
    return float(y.min())


def anchor(scene):
    """World point for the ship's origin (its local 0, 0, 0)."""
    global _anchor_cache, _cache_scene, _object_count
    if _anchor_cache is _UNSET or _cache_scene != scene.as_pointer():
        _stats["anchor_scans"] += 1
        _anchor_cache = front_y(scene)
        _cache_scene = scene.as_pointer()
        _object_count = len(bpy.data.objects)
    if _anchor_cache is None:
        return Vector((0.0, 0.0, LIFT))
    # Tail of the ship sits GAP metres in front of the front-most part.
    return Vector((0.0, _anchor_cache - GAP - _ship_tail_y(), LIFT))


# ---------------------------------------------------------------------------
# Smooth shape builders (local space: nose towards -Y, Z up)
# ---------------------------------------------------------------------------

class _Mesh:
    def __init__(self):
        self.verts = []
        self.tris = []

    def vert(self, v):
        self.verts.append(Vector(v))
        return len(self.verts) - 1

    def tri(self, i, j, k, outward):
        """Add a triangle wound so it faces `outward` (skips degenerate ones)."""
        a, b, c = self.verts[i], self.verts[j], self.verts[k]
        n = (b - a).cross(c - a)
        if n.length < 1e-10:
            return
        if n.dot(outward) < 0:
            j, k = k, j
        self.tris.append((i, j, k))


def _loft(mesh, s0, s1, profile, place, rx, rz, sections=20, ring=16, power=2.0):
    """A smooth body of revolution-like shape along an axis.

    profile(t) -> 0..1 gives the cross-section size along the axis (t = 0 at
    s0, 1 at s1); place(s, a, b) maps axis position s and cross-section
    offsets a, b to local space. power > 2 makes the cross-section boxier.
    """
    rings = []
    for k in range(sections + 1):
        t = k / sections
        s = s0 + (s1 - s0) * t
        f = max(profile(t), 0.0)
        verts = []
        for j in range(ring):
            phi = 2 * math.pi * j / ring
            c, sn = math.cos(phi), math.sin(phi)
            a = rx * f * math.copysign(abs(c) ** (2 / power), c)
            b = rz * f * math.copysign(abs(sn) ** (2 / power), sn)
            verts.append(mesh.vert(place(s, a, b)))
        rings.append((s, verts))
    for (s_a, r0), (s_b, r1) in zip(rings, rings[1:]):
        mid = place((s_a + s_b) / 2, 0.0, 0.0)
        for j in range(ring):
            j2 = (j + 1) % ring
            for tri in ((r0[j], r0[j2], r1[j2]), (r0[j], r1[j2], r1[j])):
                centre = sum((mesh.verts[i] for i in tri), Vector()) / 3
                mesh.tri(*tri, centre - mid)
    for (s, verts), sign in ((rings[0], -1), (rings[-1], 1)):  # close the ends
        centre = mesh.vert(place(s, 0.0, 0.0))
        axis = place(s + sign, 0.0, 0.0) - place(s, 0.0, 0.0)
        for j in range(ring):
            mesh.tri(centre, verts[j], verts[(j + 1) % ring], axis)


def _chaikin(poly, iterations=3):
    """Round the corners of a closed outline."""
    for _ in range(iterations):
        out = []
        for i in range(len(poly)):
            a, b = poly[i], poly[(i + 1) % len(poly)]
            out += [(0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]),
                    (0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1])]
        poly = out
    return poly


def _pillow(mesh, outline, thickness, z, steps=3):
    """A flat shape (wing) with rounded corners and rounded edges."""
    pts = _chaikin(outline)
    area = sum(pts[i - 1][0] * pts[i][1] - pts[i][0] * pts[i - 1][1] for i in range(len(pts)))
    if area < 0:
        pts = pts[::-1]  # counter-clockwise
    n = len(pts)
    normals = []
    for i in range(n):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
        e1 = Vector((b[1] - a[1], -(b[0] - a[0])))
        e2 = Vector((c[1] - b[1], -(c[0] - b[0])))
        normals.append((e1.normalized() + e2.normalized()).normalized())
    r = thickness / 2
    rings = []
    for k in range(2 * steps + 1):
        theta = -math.pi / 2 + math.pi * k / (2 * steps)
        inset, h = r * (1 - math.cos(theta)), r * math.sin(theta)
        rings.append((theta, [mesh.vert((pts[i][0] - normals[i].x * inset,
                                         pts[i][1] - normals[i].y * inset, z + h)) for i in range(n)]))
    for (t0, r0), (t1, r1) in zip(rings, rings[1:]):
        tm = (t0 + t1) / 2
        for i in range(n):
            i2 = (i + 1) % n
            nm = (normals[i] + normals[i2]).normalized()
            out = Vector((nm.x * math.cos(tm), nm.y * math.cos(tm), math.sin(tm)))
            mesh.tri(r0[i], r0[i2], r1[i2], out)
            mesh.tri(r0[i], r1[i2], r1[i], out)
    for (theta, ring), up in ((rings[-1], 1.0), (rings[0], -1.0)):  # flat top and bottom
        loop = [mesh.verts[i] for i in ring]
        for a, b, c in tessellate_polygon([loop]):
            mesh.tri(ring[a], ring[b], ring[c], Vector((0, 0, up)))


def _mirror(outline):
    return [(-x, y) for x, y in reversed(outline)]


def _along_y(x, z):
    return lambda s, a, b: Vector((x + a, s, z + b))


def _fuselage(nose_sharpness):
    """Profile: tapered nose at t = 0, rounded tail at t = 1."""
    return lambda t: math.sin(math.pi * min(1.0, (t ** nose_sharpness) * 0.55 + t * 0.45)) ** 0.5 \
        if t < 1.0 else 0.0


def _ellipsoid(t):
    return math.sqrt(max(0.0, 1.0 - (2 * t - 1) ** 2))


def _capsule(t):
    return max(0.0, 1.0 - abs(2 * t - 1) ** 4) ** 0.25


def _build():
    """The fighter: pointed nose, swept wings, twin engines, canopy."""
    m = _Mesh()
    _loft(m, -3.1, 1.9, _fuselage(1.6), _along_y(0, 0.0), 0.5, 0.42)
    wing = [(0.35, -0.5), (2.35, 0.75), (2.5, 1.2), (0.35, 1.1)]
    _pillow(m, wing, 0.16, 0.0)
    _pillow(m, _mirror(wing), 0.16, 0.0)
    for x in (-0.62, 0.62):
        _loft(m, 0.7, 2.2, _capsule, _along_y(x, 0.05), 0.26, 0.26)
    _loft(m, -1.9, -0.6, _ellipsoid, _along_y(0, 0.3), 0.28, 0.26)
    # sit on the ground: lowest point at z = 0
    low = min(v.z for v in m.verts)
    for v in m.verts:
        v.z -= low
    return m


LIGHT = Vector((0.35, -0.45, 0.82)).normalized()
_ship = None


def ship_mesh():
    """(local vertex positions, per-vertex brightness, triangle indices),
    built once. Brightness comes from smooth vertex normals."""
    global _ship
    if _ship is None:
        m = _build()
        normals = [Vector() for _ in m.verts]
        for i, j, k in m.tris:
            n = (m.verts[j] - m.verts[i]).cross(m.verts[k] - m.verts[i])  # area weighted
            for v in (i, j, k):
                normals[v] += n
        bright = []
        for n in normals:
            n = n.normalized() if n.length > 1e-12 else Vector((0, 0, 1))
            bright.append(0.5 + 0.5 * max(0.0, n.dot(LIGHT)))
        _ship = ([tuple(v) for v in m.verts], bright, m.tris)
    return _ship


def _ship_tail_y():
    return max(v[1] for v in ship_mesh()[0])


def draw_forward():
    scene = getattr(bpy.context, "scene", None)
    if scene is None or not hasattr(scene, "ziggys_kitchen"):
        return
    settings = scene.ziggys_kitchen
    if not settings.show_forward:
        return
    verts, bright, tris = ship_mesh()
    o = anchor(scene)
    pos = [(x + o.x, y + o.y, z + o.z) for x, y, z in verts]
    core.draw_shaded_mesh(pos, bright, tris, core.theme_color("object_active", 0.35))


@bpy.app.handlers.persistent       # (0.12.3: was dropped on the first File > Open, so the ship stopped following)
def _invalidate(scene, depsgraph):
    """Parts moved, added or removed: work out the placement again.
    Only then (0.12.2): a selection change or hide is a Scene-only update and
    moves nothing, and while the indicator is off nothing is looked at (turning
    it on measures afresh, on_toggle)."""
    global _anchor_cache, _object_count
    settings = getattr(scene, "ziggys_kitchen", None) if scene is not None else None
    if settings is None or not settings.show_forward or _anchor_cache is _UNSET:
        return
    count = len(bpy.data.objects)
    if count != _object_count:
        _object_count = count
        _anchor_cache = _UNSET
        return
    Object = bpy.types.Object
    for update in depsgraph.updates:
        if not (update.is_updated_transform or update.is_updated_geometry):
            continue
        idv = update.id
        if isinstance(idv, Object):
            if "ObjectID" in idv.original:
                _anchor_cache = _UNSET
                return
        elif isinstance(idv, (bpy.types.Mesh, bpy.types.Collection)):
            _anchor_cache = _UNSET          # a part's shape changed, or parts shown / hidden by collection
            return


def on_toggle(settings, context):
    global _anchor_cache
    _anchor_cache = _UNSET
    core.tag_redraw(context)


def register():
    global _draw_handle
    bpy.app.handlers.depsgraph_update_post.append(_invalidate)
    if not bpy.app.background:
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(draw_forward, (), 'WINDOW', 'POST_VIEW')


def unregister():
    global _draw_handle
    if _invalidate in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_invalidate)
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, 'WINDOW')
        _draw_handle = None
