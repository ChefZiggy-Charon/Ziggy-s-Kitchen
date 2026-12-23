"""Fondant: the target's mesh and UV map, read once and cached.

Every UV island is scaled back to meters (its own meters per UV unit along U and V) and sampled
on an even raster; the planner (fondant_surface.plan_cells) lays its rows out on that map and
measures everything else in 3D.

- Vertices are welded by position first: downloaded models often split them along every edge,
  which would make every triangle an island of its own (a hull patch went from 82 to 631 parts).
- An edge sharper than SHARP ends an island, as a UV seam does: parts meet at it, none spans it.
- An unwrap can lay two layers of the surface on one spot of the map (Smart UV on a ledge). Such
  an island is split into sheets that don't cover themselves (_split_folds).
- A target with no usable UV map is planned from a temporary Smart UV Project unwrap, cached by
  its local mesh. The unwrap runs only from a click, never from the replan timer; the timer
  reuses the cached unwrap or reports NEEDS_UNWRAP. While it runs, every add-on's depsgraph
  handlers are set aside (_quiet_handlers; crashes of 2026-12-11 and 2026-12-22).

Speed (overhead rule): the analysis and the samples are cached per target mesh (coordinates,
triangles and UVs hashed, plus the sample cell), so a settings change replans only the cells. No
handlers, timers or key maps: this runs inside the existing live replan only.
"""

from contextlib import contextmanager
from hashlib import blake2b
from math import cos, radians, sin

import numpy as np

MAX_SAMPLES = 500_000        # sample points on the target (about 150 per part)
MAX_PROBES = 4_000_000       # lattice points tested in one pass (memory guard)
SHARP = radians(35)          # an edge that turns more than this ends an island
WELD = 1e-5                  # m: vertices closer than this are one vertex
UNMAPPED = 0.01              # more surface than this with no area on the UV map: not a usable map
TOO_LARGE = "Surface too large for this part size: raise Scale or cover a smaller patch"
NO_UV = "No UV map, and a temporary unwrap could not be made: add a UV map to the target"
NEEDS_UNWRAP = "No usable UV map: click Unwrap Target to plan from a temporary unwrap"
UNWRAPPED = ("No UV map: planned from a temporary unwrap. Add your own UV map for fewer parts "
             "and clean rows.")
PARTLY_MAPPED = ("Part of the surface has no area on the UV map: planned from a temporary unwrap "
                 "instead")
UNWRAP_ANGLE = 66.0          # Smart UV Project angle limit (degrees) for a target with no UV map
FRESH = "Fondant unwrap"      # a patch's second UV map, made when it was picked
MAPS = 2                     # as many analyses and sample rasters are cached
_cache = {"mesh": None, "samples": None, "unwrap": None}
_stats = {"analyses": 0, "samplings": 0, "unwraps": 0}


class NoUVMap(ValueError):
    """The target has no UV map and no temporary unwrap could be made."""


class NeedsUnwrap(NoUVMap):
    """The target has no UV map and no cached temporary unwrap, and this call may not run the
    unwrap (it runs only from a click, 2026-12-11)."""


# ------------------------------------------------------------------ mesh analysis (cached)
def _frames(V, T, UV):
    """Per triangle: 3D direction of +U and +V (dP/du, dP/dv), unit normal, 3D area, UV area."""
    P = V[T]
    e1, e2 = P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]
    d1, d2 = UV[:, 1] - UV[:, 0], UV[:, 2] - UV[:, 0]
    det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    ok = np.abs(det) > 1e-14
    inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
    Pu = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * inv[:, None]
    Pv = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) * inv[:, None]
    n = np.cross(e1, e2)
    a3 = np.linalg.norm(n, axis=1)
    n = n / np.where(a3 > 0, a3, 1)[:, None]
    return Pu, Pv, n, a3 / 2, det / 2, ok & (a3 > 1e-14)


def _components(count, pairs):
    """Connected components of `count` nodes joined by `pairs` (min-label hooking plus pointer
    jumping; a few numpy passes instead of a Python union-find)."""
    label = np.arange(count)
    if not len(pairs):
        return label
    a, b = pairs[:, 0], pairs[:, 1]
    while True:
        la, lb = label[a], label[b]
        differ = la != lb
        if not differ.any():
            return label
        low, high = np.minimum(la, lb)[differ], np.maximum(la, lb)[differ]
        np.minimum.at(label, high, low)
        while True:
            jumped = label[label]
            if np.array_equal(jumped, label):
                break
            label = jumped


def _is_loop(offsets):
    """Do an island's seam offsets close it into a loop (a tube)? A real seam moves both ends of
    an edge by the same offset; an edge where only one end moves is a pinch (the pole of a
    lat-long sphere), not a seam: ignored."""
    if not len(offsets):
        return False
    a, b = offsets[:, 0], offsets[:, 1]
    same = np.all(np.abs(a - b) <= 1e-5, axis=1) & (np.abs(a).max(axis=1) > 1e-6)
    seams = np.abs(a[same])
    return bool(len(seams)) and any(
        np.all(seams[:, 1 - axis] < 1e-5) and np.ptp(seams[:, axis]) < 1e-5 for axis in (0, 1))


def _wmedian(values, weights):
    order = np.argsort(values)
    c = np.cumsum(weights[order])
    return float(values[order][np.searchsorted(c, c[-1] / 2)])


def _corner_normals(V, T, n, good, label):
    """Smooth normal at every triangle corner: the triangles of the same island round the vertex,
    weighted by their angle there (as Blender's own; area weights tilted every rim normal of an
    open tube toward one side, 2026-12-11). (m, 3, 3)."""
    P = V[T]
    total, corner = np.unique(label[:, None] * len(V) + T, return_inverse=True)
    corner = corner.reshape(T.shape)
    summed = np.zeros((len(total), 3))
    for c in range(3):
        e1 = P[:, (c + 1) % 3] - P[:, c]
        e2 = P[:, (c + 2) % 3] - P[:, c]
        cosine = np.einsum("ij,ij->i", e1, e2) / np.maximum(
            np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1), 1e-30)
        angle = np.where(good, np.arccos(np.clip(cosine, -1.0, 1.0)), 0.0)
        np.add.at(summed, corner[:, c], n * angle[:, None])
    summed /= np.maximum(np.linalg.norm(summed, axis=1), 1e-12)[:, None]
    return summed[corner]


def weld(V, T):
    """Vertices at one position joined into one (WELD apart, more on very large targets whose
    float32 coordinates are coarser)."""
    step = max(WELD, 4e-7 * float(np.abs(V).max(initial=0.0)))
    _, first, index = np.unique(np.round(V / step).astype(np.int64), axis=0, return_index=True,
                                return_inverse=True)
    return V[first], index.ravel()[T]


class _Mesh:
    """Everything that depends on the target mesh only (not on the part or the settings).

    Per triangle: Pu, Pv (3D step per unit of U and V), Nu, Nv (change of the smooth normal per
    unit of U and V: how the surface bends), n (its own normal), a3 (area), auv (UV area)."""

    def __init__(self, V, T, UV):
        _stats["analyses"] += 1
        V, T = weld(V, T)
        self.V, self.T, self.UV = V, T, UV
        self.Pu, self.Pv, self.n, self.a3, self.auv, good = _frames(V, T, UV)
        self.unmapped = float(self.a3[~good].sum())       # surface with no area on the UV map
        if not good.any():
            raise ValueError("The target needs faces with area in 3D and on its UV map")
        label, seams = self._connect(good)
        self.Nu, self.Nv = self._bend(_corner_normals(V, T, self.n, good, label))
        self.islands = []
        mapped = np.flatnonzero(good)
        order = mapped[np.argsort(label[mapped], kind="stable")]
        starts = np.flatnonzero(np.r_[True, np.diff(label[order]) != 0])
        for tris in np.split(order, starts[1:]):
            size = self.a3[tris]
            scale = (_wmedian(np.linalg.norm(self.Pu[tris], axis=1), size),
                     _wmedian(np.linalg.norm(self.Pv[tris], axis=1), size))
            low = UV[tris].reshape(-1, 2).min(0)
            self.islands.append({"tris": tris, "scale": scale, "xy": (UV[tris] - low) * scale,
                                 "loop": _is_loop(seams[1][seams[0] == label[tris[0]]])})

    def _bend(self, corner):
        d1, d2 = self.UV[:, 1] - self.UV[:, 0], self.UV[:, 2] - self.UV[:, 0]
        det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
        ok = np.abs(det) > 1e-14
        inverse = np.where(ok, 1 / np.where(ok, det, 1), 0)[:, None]
        e1, e2 = corner[:, 1] - corner[:, 0], corner[:, 2] - corner[:, 0]
        return ((e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * inverse,
                (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) * inverse)

    def _connect(self, good):
        """Island label per triangle (joined across edges whose UVs match, but not across a sharp
        edge: no part spans one, so the rows on both sides start from it), and the seams inside
        an island: (label, UV offsets at the edge's two ends)."""
        T, UV = self.T, self.UV
        tri = np.repeat(np.arange(len(T)), 3)
        corner = np.tile(np.arange(3), len(T))
        va, vb = T[tri, corner], T[tri, (corner + 1) % 3]
        ua, ub = UV[tri, corner], UV[tri, (corner + 1) % 3]
        swap = va > vb
        va, vb = np.where(swap, vb, va), np.where(swap, va, vb)
        ua, ub = np.where(swap[:, None], ub, ua), np.where(swap[:, None], ua, ub)
        keep = good[tri]
        tri, va, vb, ua, ub = tri[keep], va[keep], vb[keep], ua[keep], ub[keep]
        order = np.lexsort((vb, va))
        tri, va, vb, ua, ub = tri[order], va[order], vb[order], ua[order], ub[order]
        same_edge = (va[1:] == va[:-1]) & (vb[1:] == vb[:-1])
        same_uv = np.all(np.abs(ua[1:] - ua[:-1]) <= 1e-5, axis=1) & np.all(
            np.abs(ub[1:] - ub[:-1]) <= 1e-5, axis=1)
        smooth = np.einsum("ij,ij->i", self.n[tri[1:]], self.n[tri[:-1]]) > cos(SHARP)
        join = same_edge & same_uv & smooth
        label = _components(len(T), np.stack([tri[:-1][join], tri[1:][join]], axis=1))
        seam = same_edge & ~same_uv & (label[tri[:-1]] == label[tri[1:]])
        offsets = np.stack([ua[:-1][seam] - ua[1:][seam], ub[:-1][seam] - ub[1:][seam]], 1)
        return label, (label[tri[:-1][seam]], offsets)


# ------------------------------------------------------------------ rasters (vectorized)
def lattice_hits(tri2d, dx, dy, origin, limit=MAX_PROBES):
    """Lattice points (origin + ((i + .5) dx, (j + .5) dy)) inside 2D triangles, every triangle
    counted. Returns i, j, triangle index (into tri2d), s, t (barycentric)."""
    x, y = tri2d[:, :, 0], tri2d[:, :, 1]
    i0 = np.ceil((x.min(1) - origin[0]) / dx - 0.5).astype(np.int64)
    i1 = np.floor((x.max(1) - origin[0]) / dx - 0.5).astype(np.int64)
    j0 = np.ceil((y.min(1) - origin[1]) / dy - 0.5).astype(np.int64)
    j1 = np.floor((y.max(1) - origin[1]) / dy - 0.5).astype(np.int64)
    ni, nj = np.maximum(i1 - i0 + 1, 0), np.maximum(j1 - j0 + 1, 0)
    size = ni * nj
    total = int(size.sum())
    if total > limit:
        raise ValueError(TOO_LARGE)
    k = np.repeat(np.arange(len(tri2d)), size)
    local = np.arange(total) - np.repeat(np.cumsum(size) - size, size)
    nj_k = nj[k]
    i = i0[k] + local // np.maximum(nj_k, 1)
    j = j0[k] + local % np.maximum(nj_k, 1)
    ax, ay = x[k, 0], y[k, 0]
    ux, uy = x[k, 1] - ax, y[k, 1] - ay
    vx, vy = x[k, 2] - ax, y[k, 2] - ay
    det = ux * vy - uy * vx
    px = origin[0] + (i + 0.5) * dx - ax
    py = origin[1] + (j + 0.5) * dy - ay
    safe = np.where(np.abs(det) < 1e-14, 1.0, det)
    s = (px * vy - py * vx) / safe
    t = (ux * py - uy * px) / safe
    inside = (np.abs(det) >= 1e-14) & (s >= -1e-9) & (t >= -1e-9) & (1 - s - t >= -1e-9)
    return i[inside], j[inside], k[inside], s[inside], t[inside]


def turned(xy, angle):
    c, s = cos(angle), sin(angle)
    return np.stack([xy[..., 0] * c + xy[..., 1] * s, -xy[..., 0] * s + xy[..., 1] * c], -1)


def _split_folds(mesh, cell):
    """The mesh's islands, those that cover themselves on the UV map split into sheets that
    don't: each sheet grows over neighboring triangles from the largest one left."""
    result = []
    for island in mesh.islands:
        tris, xy = island["tris"], island["xy"]
        mapped = np.abs(mesh.auv[tris]).sum() * island["scale"][0] * island["scale"][1]
        clash = {}
        if len(tris) > 2 and mapped > 4 * cell * cell:
            i, j, k, s, t = lattice_hits(xy, cell, cell, (0.0, 0.0))
            inner = np.minimum(np.minimum(s, t), 1 - s - t) > 1e-3     # not on a shared edge
            order = np.lexsort((k[inner], j[inner], i[inner]))
            i, j, k = (v[inner][order] for v in (i, j, k))
            for apart in (1, 2, 3):                                    # up to four layers deep
                same = (i[apart:] == i[:-apart]) & (j[apart:] == j[:-apart])
                pairs = np.unique(np.stack([k[:-apart][same], k[apart:][same]], 1), axis=0)
                for a, b in pairs.tolist():
                    clash.setdefault(a, set()).add(b)
                    clash.setdefault(b, set()).add(a)
        if not clash:
            result.append(island)
            continue
        edges = np.sort(mesh.T[tris][:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
        owner = np.repeat(np.arange(len(tris)), 3)
        order = np.lexsort((edges[:, 1], edges[:, 0]))
        edges, owner = edges[order], owner[order]
        neighbors = [[] for _ in range(len(tris))]
        for g in np.flatnonzero((edges[1:] == edges[:-1]).all(1)).tolist():
            neighbors[owner[g]].append(owner[g + 1])
            neighbors[owner[g + 1]].append(owner[g])
        left, size = np.ones(len(tris), bool), mesh.a3[tris]
        while left.any():
            seed = int(np.argmax(np.where(left, size, -1.0)))
            left[seed] = False
            sheet, banned = [seed], set(clash.get(seed, ()))
            for member in sheet:                                       # (grows while it is read)
                for other in neighbors[member]:
                    if left[other] and other not in banned:
                        left[other] = False
                        sheet.append(other)
                        banned |= clash.get(other, set())
            sheet = np.sort(np.array(sheet))
            result.append(dict(island, tris=tris[sheet], xy=xy[sheet]))
    return result


class _Samples:
    """The sample raster of every island at one cell size, and the islands themselves with folds
    split at that size (cached with the mesh)."""

    def __init__(self, mesh, cell):
        _stats["samplings"] += 1
        V, T = mesh.V, mesh.T
        self.cell = cell
        self.islands = _split_folds(mesh, cell / 2)       # (finer: folds can be narrow)
        made = {name: [] for name in ("xy", "pos", "nrm", "area", "island", "axes", "tri")}
        count = 0
        for number, island in enumerate(self.islands):
            sx, sy = island["scale"]
            i, j, k, s, t = lattice_hits(island["xy"], cell, cell, (0.0, 0.0))
            if len(i):                         # a point on a shared edge: the first triangle's
                key = (i - i.min()) * (np.ptp(j) + 1) + (j - j.min())
                first = np.unique(key, return_index=True)[1]
                i, j, k, s, t = i[first], j[first], k[first], s[first], t[first]
            tri = island["tris"][k]
            P0, P1, P2 = V[T[tri, 0]], V[T[tri, 1]], V[T[tri, 2]]
            made["pos"].append(P0 + s[:, None] * (P1 - P0) + t[:, None] * (P2 - P0))
            made["area"].append(cell * cell * mesh.a3[tri] / (np.abs(mesh.auv[tri]) * sx * sy))
            made["xy"].append(np.stack([(i + 0.5) * cell, (j + 0.5) * cell], 1))
            made["nrm"].append(mesh.n[tri])
            made["island"].append(np.full(len(i), number))
            made["axes"].append(np.stack([mesh.Pu[tri] * (cell / sx), mesh.Pv[tri] * (cell / sy)], 1))
            made["tri"].append(tri)
            count += len(i)
            if count > MAX_SAMPLES:
                raise ValueError(TOO_LARGE)
        if not count:
            raise ValueError("The target is too small for this part size: lower Scale")
        for name, parts in made.items():
            setattr(self, name, np.concatenate(parts))


# ------------------------------------------------------------------ caches
def _key(V, T, UV):
    digest = blake2b(digest_size=16)
    for array in (V, T, UV):
        digest.update(np.ascontiguousarray(array).tobytes())
    return len(V), len(T), digest.hexdigest()


def analyze(V, T, UV):
    """The cached analysis of a mesh. V: (n, 3) world vertices; T: (m, 3) triangle vertex
    indices; UV: (m, 3, 2) the UVs at each triangle corner (None or empty: NoUVMap)."""
    if UV is None or not np.size(UV):
        raise NoUVMap(NO_UV)
    V = np.asarray(V, np.float64).reshape(-1, 3)
    T = np.asarray(T, np.int64).reshape(-1, 3)
    UV = np.asarray(UV, np.float64).reshape(-1, 3, 2)
    if not len(T):
        raise ValueError("The target needs faces (surface area)")
    key = _key(V, T, UV)
    mesh = _cached("mesh", key, lambda: _Mesh(V, T, UV))
    mesh.key = key
    return mesh


def _cached(name, key, make):
    """The last MAPS results under this name, newest first (a patch is planned from two maps)."""
    kept = _cache[name] or []
    found = next((each for each in kept if each[0] == key), None) or (key, make())
    _cache[name] = [found] + [each for each in kept if each[0] != key][:MAPS - 1]
    return found[1]


def sample(mesh, cell):
    return _cached("samples", (mesh.key, round(cell, 9)), lambda: _Samples(mesh, cell))


def clear_cache():
    _cache["mesh"] = _cache["samples"] = _cache["unwrap"] = None


# ------------------------------------------------------------------ Blender
def _world(local, matrix):
    matrix = np.array(matrix, np.float64)
    return local @ matrix[:3, :3].T + matrix[:3, 3]


def _arrays(mesh, matrix, local=False, layer=None):
    """World vertices, triangle vertex indices and per-corner UVs (None without a UV map); with
    local, the local vertices too (the temporary unwrap is cached by the local mesh, so moving
    the target does not need a new unwrap). layer: the name of a UV map, else the active one."""
    mesh.calc_loop_triangles()
    co = np.empty(len(mesh.vertices) * 3, np.float64)
    mesh.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    V = _world(co, matrix)
    count = len(mesh.loop_triangles)
    T = np.empty(count * 3, np.int32)
    mesh.loop_triangles.foreach_get("vertices", T)
    layer = mesh.uv_layers.active if layer is None else mesh.uv_layers.get(layer)
    UV = None
    if layer is not None and len(mesh.loops):
        loops = np.empty(count * 3, np.int32)
        mesh.loop_triangles.foreach_get("loops", loops)
        uv = np.empty(len(mesh.loops) * 2, np.float32)
        layer.uv.foreach_get("vector", uv)
        UV = uv.reshape(-1, 2)[loops].reshape(-1, 3, 2).astype(np.float64)
    T = T.reshape(-1, 3).astype(np.int64)
    if np.linalg.det(np.array(matrix, np.float64)[:3, :3]) < 0:   # mirrored object: keep the
        T = T[:, ::-1]                                            # triangles facing outward
        UV = None if UV is None else UV[:, ::-1]
    arrays = V, T, UV
    return (*arrays, co) if local else arrays


def mesh_arrays(obj, depsgraph, local=False, layer=None):
    """World vertices, triangle vertex indices and per-corner UVs (None without a UV map) of
    the evaluated object (and its local vertices with local)."""
    if obj.type != "MESH":
        raise ValueError("The target must be a mesh")
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        return _arrays(mesh, evaluated.matrix_world, local, layer)
    finally:
        evaluated.to_mesh_clear()


@contextmanager
def _quiet_handlers():
    """No add-on's depsgraph handlers while operators run in our temporary scene.

    bpy.ops updates the active view layer before and after every operator, which calls every
    depsgraph handler with OUR scene. One that runs an operator itself crashes Blender 5.3.1
    (user, 2026-12-22: access violation in deg_update_eval_copy_datablock; reproduced with
    outliner.show_active). One that looks its objects up in the scene it is given finds none:
    Base Builder Extended 18.2.48 takes its curves for deleted and removes their parts. Nothing
    of the user's changes in here, so no handler misses anything. The lists are emptied and
    refilled in place (Blender holds on to the list objects), also after an error."""
    import bpy
    lists = bpy.app.handlers.depsgraph_update_pre, bpy.app.handlers.depsgraph_update_post
    saved = [list(handlers) for handlers in lists]
    for handlers in lists:
        handlers.clear()
    try:
        yield
    finally:
        for handlers, before in zip(lists, saved):
            handlers[:] = before


def _temporary_unwrap(obj, depsgraph):
    """Local vertices, triangles and UVs of a temporary copy of the evaluated mesh, its split
    vertices joined, unwrapped with Smart UV Project (user, 2026-12-11: a target with no UV map
    is planned from a temporary unwrap). The copy lives in a
    temporary scene, so the operators only see its view layer: the user's mesh, UVs, mode,
    selection and active object are not touched (an Edit Mode object in the user's view layer
    would be unwrapped too). No window override (it crashes in 5.3; timers already run with the
    first window); area / region cleared so a local view can't hide the copy. Python operator
    calls push no undo step. Depsgraph handlers are set aside until the temporary scene is gone
    (_quiet_handlers). Everything temporary is removed. NoUVMap when it can't run here."""
    with _quiet_handlers():
        return _unwrap_in_scene(obj, depsgraph)


def unwrap_mesh(mesh):
    """Give a mesh of our own (a patch from Pick Area) a Smart UV Project map in place of its own,
    its split vertices joined. From a click only, like every unwrap."""
    with _quiet_handlers():
        _smart_project(mesh, 1.0)
    mesh.uv_layers[0].name = FRESH


def add_fresh_map(mesh):
    """Give a patch a second map, FRESH (Smart UV Project), next to the model's own, which stays the
    active one. The planner tries both (user, 2026-12-22). From a click only."""
    own = mesh.uv_layers.active.name
    with _quiet_handlers():
        _smart_project(mesh, 1.0, FRESH)
    maps = [np.empty(len(mesh.loops) * 2, np.float32) for _ in range(2)]
    for name, values in zip((own, FRESH), maps):
        mesh.uv_layers[name].uv.foreach_get("vector", values)
    if np.allclose(*maps, atol=1e-6):              # its one map was made this way already
        mesh.uv_layers.remove(mesh.uv_layers[own])
    else:
        mesh.uv_layers.active = mesh.uv_layers[own]


def target_maps(obj, depsgraph, may_unwrap=True):
    """What the target can be planned from: [(map name, V, T, UV, warnings)], a patch's fresh map
    after its own one."""
    found = [("", *target_mesh(obj, depsgraph, may_unwrap))]
    if FRESH in obj.data.uv_layers and obj.data.uv_layers.active.name != FRESH:
        found.append((FRESH, *mesh_arrays(obj, depsgraph, layer=FRESH), []))
    return found


def is_mapped(mesh):
    """Does the active UV map of a mesh cover its surface?"""
    V, T, UV = _arrays(mesh, np.eye(4))
    return UV is not None and _unmapped_share(V, T, UV) <= UNMAPPED


def _unwrap_in_scene(obj, depsgraph):
    import bpy
    evaluated = obj.evaluated_get(depsgraph)
    mesh = bpy.data.meshes.new_from_object(evaluated, preserve_all_data_layers=False,
                                           depsgraph=depsgraph)
    try:
        _smart_project(mesh, max(abs(k) for k in evaluated.matrix_world.to_scale()))
        _V, T, UV, co = _arrays(mesh, evaluated.matrix_world, local=True)
    finally:
        bpy.data.meshes.remove(mesh)
    if UV is None:
        raise NoUVMap(NO_UV)
    return co, T, UV


def _smart_project(mesh, stretch, extra=None):
    """Join the split vertices of a mesh and unwrap it in a temporary scene. stretch: the scale it
    is shown at. extra: the name of a map to add; without it the new map replaces all others."""
    import bmesh
    import bpy
    _stats["unwraps"] += 1
    temp = bpy.data.objects.new("ZK Fondant unwrap", mesh)
    scene = bpy.data.scenes.new("ZK Fondant unwrap")
    try:
        while mesh.uv_layers and extra is None:      # (a map that misses part of the surface)
            mesh.uv_layers.remove(mesh.uv_layers[0])
        joined = bmesh.new()
        joined.from_mesh(mesh)
        bmesh.ops.remove_doubles(joined, verts=joined.verts, dist=WELD / max(stretch, 1e-9))
        joined.to_mesh(mesh)
        joined.free()
        made = mesh.uv_layers.new(name=extra or "UVMap", do_init=False)
        mesh.uv_layers.active = made
        scene.collection.objects.link(temp)
        layer = scene.view_layers[0]
        layer.objects.active = temp
        temp.select_set(True, view_layer=layer)
        with bpy.context.temp_override(scene=scene, view_layer=layer, area=None, region=None,
                                       active_object=temp, object=temp, selected_objects=[temp],
                                       selected_editable_objects=[temp]):
            bpy.ops.object.editmode_toggle()
            try:
                if temp.mode != 'EDIT':
                    raise RuntimeError("could not enter Edit Mode")
                with bpy.context.temp_override(edit_object=temp):
                    bpy.ops.mesh.select_all(action='SELECT')
                    bpy.ops.uv.smart_project(angle_limit=radians(UNWRAP_ANGLE), island_margin=0.0,
                                             scale_to_bounds=False)
            finally:
                if temp.mode == 'EDIT':
                    bpy.ops.object.editmode_toggle()
    except (RuntimeError, TypeError, AttributeError) as error:
        raise NoUVMap(NO_UV) from error
    finally:
        bpy.data.batch_remove(ids=(scene, temp))


def _unmapped_share(V, T, UV):
    """Share of the surface whose triangles have no area on the UV map."""
    _pu, _pv, _n, area, _auv, good = _frames(V, T, UV)
    return float(area[~good].sum()) / max(float(area.sum()), 1e-30)


def target_mesh(obj, depsgraph, may_unwrap=True):
    """World vertices, triangles, per-corner UVs and warnings of the evaluated target.

    Without a usable UV map: those of a temporary Smart UV Project unwrap, cached by the local
    mesh (a settings change or moving the target does not unwrap again). may_unwrap=False (the
    replan timer): use a cached unwrap only, else NeedsUnwrap; the unwrap itself runs only from
    a click (Preview Coverage / Unwrap Target, Place Parts)."""
    V, T, UV, co = mesh_arrays(obj, depsgraph, local=True)
    if not len(T):
        raise ValueError("The target needs faces (surface area)")
    if UV is not None and _unmapped_share(V, T, UV) <= UNMAPPED:
        return V, T, UV, []
    warning = UNWRAPPED if UV is None else PARTLY_MAPPED
    key = _key(co, T, np.zeros(0))
    cached = _cache["unwrap"]
    if cached is None or cached[0] != key:
        if not may_unwrap:
            raise NeedsUnwrap(NEEDS_UNWRAP)
        _cache["unwrap"] = cached = (key, _temporary_unwrap(obj, depsgraph))
    local, T, UV = cached[1]
    return _world(local, obj.evaluated_get(depsgraph).matrix_world), T, UV, [warning]
