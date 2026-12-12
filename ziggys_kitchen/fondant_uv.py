"""Fondant D2: plan coverage in the target's UV space (cylinders, tubes, bent hulls).

Ported from the D2-1 prototype (Claude outputs/work_fondant_d2_2026-12-10/fondant_uv_proto.py,
design_fondant.md "D2-1 prototype"). Every UV island is scaled back to meters (its own meters
per UV unit along U and V), sampled on a raster of part size / 10, and planned on its own; on a
closed loop (a tube) the parts are spaced so a whole number goes round and coverage wraps across
the seam. Each part faces the interpolated vertex normal at its spot; its row direction is the
UV U direction (turned by Rotation) carried into 3D.

Speed (overhead rule): the island analysis and the samples are cached per target mesh (key:
coordinates, triangles and UVs hashed, plus the sample cell), so a settings change (Overlap,
Rotation, Arrangement, Gap Fill, part) replans only the anchors, the hit tests and the solve.
No handlers, timers or key maps: this runs inside the existing live replan only.

2026-12-11 (D2-3): corner-angle vertex normals (open rims tilted parts), float / sink measured on
the surface under the part's outline and the curve's share of it, Fill Poles (open pole caps
planned by fondant_surface.plan_panel), and a target with no UV map planned from a temporary
Smart UV Project unwrap (cached like the analysis: one unwrap per mesh, 10-30 ms).

2026-12-11 (D2-4): the unwrap runs only from a click, never from the replan timer (a crash in the
user's test: a depsgraph handler ran an operator inside our timer's Edit Mode toggle); the
replan timer reuses the cached unwrap, keyed by the local mesh, or reports NEEDS_UNWRAP. The
flat-panel fallback for a target with no UV map is gone (Flat Panel removed from the panel,
user 2026-12-11): an unwrap that cannot be made is an error.
"""

from hashlib import blake2b
from math import ceil, cos, floor, hypot, radians, sin

import numpy as np

from dataclasses import replace

from .fondant import Anchor, Coverage, SurfaceSample, _hit_arrays, greedy_select, whole_count
from .fondant_surface import plan_panel

ARRANGEMENTS = ("GRID", "ROWS", "FREE")
TOLERANCE = 0.08             # float / sink tolerance: 8% of the part's smaller side
STRETCH_P95 = 1.3            # warn when the 95th-percentile UV stretch is above this
STRETCH_MAX = 2.0            # ... or the worst stretch is above this
MAX_SAMPLES = 100_000
MAX_CANDIDATES = 20_000
MAX_PROBES = 4_000_000       # lattice points tested in one pass (memory guard)
NO_UV = "No UV map, and a temporary unwrap could not be made: add a UV map to the target"
NEEDS_UNWRAP = "No UV map: click Unwrap Target to plan from a temporary unwrap"
POLE_REFUSED = "Fill Poles: a pole cap is too curved for flat parts: left open"
UNWRAPPED = ("No UV map: planned from a temporary unwrap. Add your own UV map for fewer parts "
             "and clean loops.")
UNWRAP_ANGLE = 66.0          # Smart UV Project angle limit (degrees) for a target with no UV map
_cache = {"mesh": None, "samples": None, "unwrap": None}
_stats = {"analyses": 0, "samplings": 0, "plans": 0, "unwraps": 0}


class NoUVMap(ValueError):
    """The target has no UV map and no temporary unwrap could be made."""


class NeedsUnwrap(NoUVMap):
    """The target has no UV map and no cached temporary unwrap, and this call may not run the
    unwrap (2026-12-11 crash: Smart UV Project run from the replan timer crashed Blender when a
    depsgraph handler ran an operator inside it; the unwrap now runs only from a click)."""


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


def _wrap_of(offsets):
    """Seam offsets of one island -> (axis, period in UV units), None, or "messy".
    A real seam moves both ends of an edge by the same offset; an edge where only one end
    moves is a pinch (the pole of a lat-long sphere), not a seam: ignored."""
    if not len(offsets):
        return None
    off_a, off_b = offsets[:, 0], offsets[:, 1]
    same = np.all(np.abs(off_a - off_b) <= 1e-5, axis=1) & (np.abs(off_a).max(axis=1) > 1e-6)
    o = np.abs(off_a[same])
    if not len(o):
        return None
    for axis in (0, 1):
        if np.all(o[:, 1 - axis] < 1e-5) and np.ptp(o[:, axis]) < 1e-5 and o[0, axis] > 1e-6:
            return axis, float(o[0, axis])
    return "messy"


def _wmedian(values, weights):
    order = np.argsort(values)
    c = np.cumsum(weights[order])
    return float(values[order][np.searchsorted(c, c[-1] / 2)])


def _wpercentile(values, weights, share):
    order = np.argsort(values)
    c = np.cumsum(weights[order])
    return float(values[order][min(len(c) - 1, np.searchsorted(c, share * c[-1]))])


def _vertex_normals(V, T, n, good):
    """Corner-angle weighted vertex normals, as Blender's own (the part faces the interpolated
    normal at its spot). Not area weighted: at an open rim a vertex touches two triangles of one
    quad and one of the next, so area weights tilted every rim normal toward one side (open tube
    R1.25 m, 32 sides: 1.25 degrees) and the rim rows' parts floated more than the curve makes
    them (2026-12-11, user's open cylinder: pink parts at the rims at Scale 0.9)."""
    P = V[T[good]]
    vn = np.zeros_like(V)
    for c in range(3):
        e1 = P[:, (c + 1) % 3] - P[:, c]
        e2 = P[:, (c + 2) % 3] - P[:, c]
        cosine = np.einsum("ij,ij->i", e1, e2) / np.maximum(
            np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1), 1e-30)
        np.add.at(vn, T[good, c], n[good] * np.arccos(np.clip(cosine, -1.0, 1.0))[:, None])
    return vn / np.maximum(np.linalg.norm(vn, axis=1), 1e-12)[:, None]


class _Mesh:
    """Everything that depends on the target mesh only (not on the part or the settings)."""

    def __init__(self, V, T, UV):
        _stats["analyses"] += 1
        self.V, self.T, self.UV = V, T, UV
        Pu, Pv, n, a3, auv, good = _frames(V, T, UV)
        self.Pu, self.Pv, self.n, self.a3, self.auv = Pu, Pv, n, a3, auv
        if not good.any():
            raise ValueError("The target needs faces with area in 3D and on its UV map")
        # Edges: (lower vertex, higher vertex) with the UVs at those two ends.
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
        join = same_edge & same_uv
        label = _components(len(T), np.stack([tri[:-1][join], tri[1:][join]], axis=1))
        seam = same_edge & ~same_uv & (label[tri[:-1]] == label[tri[1:]])
        seam_label = label[tri[:-1][seam]]
        seam_offsets = np.stack([ua[:-1][seam] - ua[1:][seam], ub[:-1][seam] - ub[1:][seam]], 1)
        # Pinch edges (one end keeps its UV, the other moves): the moving end is a pole, the point
        # where a UV loop collapses (lat-long sphere). _wrap_of ignores them as seams.
        moved = np.abs(seam_offsets).max(axis=2) > 1e-6
        pinch = moved[:, 0] ^ moved[:, 1]
        pole_vertex = np.where(moved[:, 0], va[:-1][seam], vb[:-1][seam])[pinch]
        pole_label = seam_label[pinch]
        self.vn = _vertex_normals(V, T, n, good)
        self.islands = []
        ratios, weights = [], []
        self.messy = 0
        for rid, island in enumerate(np.unique(label[good])):
            tris = np.flatnonzero((label == island) & good)
            lu, lv = np.linalg.norm(Pu[tris], axis=1), np.linalg.norm(Pv[tris], axis=1)
            sx, sy = _wmedian(lu, a3[tris]), _wmedian(lv, a3[tris])
            ratios.append(np.maximum.reduce([lu / sx, sx / lu, lv / sy, sy / lv]))
            weights.append(a3[tris])
            low = UV[tris].reshape(-1, 2).min(0)
            wrap = _wrap_of(seam_offsets[seam_label == island])
            if wrap == "messy":
                self.messy += 1
                wrap = None
            period = None
            if wrap:
                period = np.zeros(2)
                period[wrap[0]] = wrap[1] * (sx, sy)[wrap[0]]
            # Mirrored UV island: +V in UV runs against normal x tangent in 3D.
            facing = float(np.einsum("ij,ij->i", np.cross(Pu[tris], Pv[tris]), n[tris]) @ a3[tris])
            self.islands.append({"tris": tris, "scale": (sx, sy), "low": low, "period": period,
                                 "mirror": facing < 0,
                                 "poles": np.unique(pole_vertex[pole_label == island]),
                                 "xy": (UV[tris] - low) * (sx, sy)})
        ratio, weight = np.concatenate(ratios), np.concatenate(weights)
        self.stretch_max = float(ratio.max())
        self.stretch_p95 = _wpercentile(ratio, weight, 0.95)

    @property
    def loops(self):
        return [float(np.linalg.norm(island["period"])) for island in self.islands
                if island["period"] is not None]


# ------------------------------------------------------------------ lattices (vectorized)
def _lattice(tri2d, dx, dy, origin, limit=MAX_PROBES):
    """Lattice points (origin + ((i + .5) dx, (j + .5) dy)) inside 2D triangles.
    Returns i, j, triangle index (into tri2d), s, t (barycentric); first triangle wins."""
    x, y = tri2d[:, :, 0], tri2d[:, :, 1]
    i0 = np.ceil((x.min(1) - origin[0]) / dx - 0.5).astype(np.int64)
    i1 = np.floor((x.max(1) - origin[0]) / dx - 0.5).astype(np.int64)
    j0 = np.ceil((y.min(1) - origin[1]) / dy - 0.5).astype(np.int64)
    j1 = np.floor((y.max(1) - origin[1]) / dy - 0.5).astype(np.int64)
    ni, nj = np.maximum(i1 - i0 + 1, 0), np.maximum(j1 - j0 + 1, 0)
    size = ni * nj
    total = int(size.sum())
    if total > limit:
        raise ValueError("Surface too large for this part size: raise Scale or cover a smaller patch")
    empty = np.zeros(0, np.int64)
    if not total:
        return empty, empty, empty, np.zeros(0), np.zeros(0)
    k = np.repeat(np.arange(len(tri2d)), size)
    local = np.arange(total) - np.repeat(np.cumsum(size) - size, size)
    nj_k = nj[k]
    i = i0[k] + local // nj_k
    j = j0[k] + local % nj_k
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
    i, j, k, s, t = i[inside], j[inside], k[inside], s[inside], t[inside]
    if not len(i):
        return empty, empty, empty, np.zeros(0), np.zeros(0)
    jspan = int(j.max() - j.min() + 1)
    key = (i - i.min()) * jspan + (j - j.min())
    _, first = np.unique(key, return_index=True)    # k ascending within equal keys: first wins
    return i[first], j[first], k[first], s[first], t[first]


def _rot(xy, r):
    c, s = cos(r), sin(r)
    return np.stack([xy[..., 0] * c + xy[..., 1] * s, -xy[..., 0] * s + xy[..., 1] * c], -1)


class _Samples:
    """The sample raster of every island at one cell size (cached with the mesh)."""

    def __init__(self, mesh, cell):
        _stats["samplings"] += 1
        V, T = mesh.V, mesh.T
        xy, pos, nrm, area, rid, ij, axes, tri = [], [], [], [], [], [], [], []
        self.grids = []
        offset = 0
        for number, island in enumerate(mesh.islands):
            tris = island["tris"]
            sx, sy = island["scale"]
            i, j, k, s, t = _lattice(island["xy"], cell, cell, (0.0, 0.0))
            tk = tris[k]
            tri.append(tk)
            P0, P1, P2 = V[T[tk, 0]], V[T[tk, 1]], V[T[tk, 2]]
            pos.append(P0 + s[:, None] * (P1 - P0) + t[:, None] * (P2 - P0))
            area.append(cell * cell * mesh.a3[tk] / (np.abs(mesh.auv[tk]) * sx * sy))
            xy.append(np.stack([(i + 0.5) * cell, (j + 0.5) * cell], 1))
            nrm.append(mesh.n[tk])
            rid.append(np.full(len(i), number))
            ij.append(np.stack([i, j], 1))
            axes.append(np.stack([mesh.Pu[tk] * (cell / sx), mesh.Pv[tk] * (cell / sy)], 1))
            # dense raster: (i, j) -> sample index, -1 where the island has no surface
            grid = np.full((int(i.max()) + 1, int(j.max()) + 1) if len(i) else (0, 0), -1, np.int64)
            grid[i, j] = offset + np.arange(len(i))
            columns = None
            if island["period"] is not None:
                axis = int(np.argmax(np.abs(island["period"])))
                columns = (axis, max(1, ceil(float(np.abs(island["period"]).max()) / cell - 1e-6)))
            self.grids.append((grid, columns))
            offset += len(i)
            if offset > MAX_SAMPLES:
                raise ValueError("Surface too large for this part size: raise Scale or cover a smaller patch")
        if not offset:
            raise ValueError("Could not sample this target at the current part size")
        self.cell = cell
        self.xy, self.pos, self.nrm = np.concatenate(xy), np.concatenate(pos), np.concatenate(nrm)
        self.area, self.rid = np.concatenate(area), np.concatenate(rid)
        self.ij, self.axes = np.concatenate(ij), np.concatenate(axes)
        self.tri = np.concatenate(tri)


# ------------------------------------------------------------------ anchors and hits
def _anchors(mesh, rotation, overlap, width, height, arrangement):
    """Candidate anchors of every island: the even grid (whole counts per span, fitted round a
    closed loop) plus the Arrangement's sliding positions. Returns arrays and the grid flag."""
    V, T = mesh.V, mesh.T
    out = {"xy": [], "pos": [], "nrm": [], "tan": [], "rid": [], "grid": [], "fit": []}
    looped_turn = False
    for number, island in enumerate(mesh.islands):
        tris, (sx, sy), period = island["tris"], island["scale"], island["period"]
        turned = _rot(island["xy"], rotation)
        flat = turned.reshape(-1, 2)
        origin = flat.min(0)
        span = np.ptp(flat, 0)
        fitted = [False, False]
        if period is not None:
            d = _rot(period, rotation)
            length = float(np.linalg.norm(d))
            for axis in (0, 1):
                if abs(abs(d[axis]) - length) < 1e-6 * length:
                    span[axis] = length        # one period round the loop: whole parts fit it
                    fitted[axis] = True
            looped_turn |= not any(fitted)
        columns = whole_count(span[0], width, overlap)
        rows = whole_count(span[1], height, overlap)
        spacings = [(span[0] / columns, span[1] / rows, True)]
        if arrangement == "ROWS":
            spacings.append((span[0] / max(1, ceil(span[0] / (width / 3) - 1e-9)), span[1] / rows, False))
        elif arrangement == "FREE":
            spacings.append((span[0] / max(1, ceil(span[0] / (width / 3) - 1e-9)),
                             span[1] / max(1, ceil(span[1] / (height / 3) - 1e-9)), False))
        for dx, dy, is_grid in spacings:
            i, j, k, s, t = _lattice(turned, dx, dy, origin, MAX_PROBES)
            tk = tris[k]
            P0, P1, P2 = V[T[tk, 0]], V[T[tk, 1]], V[T[tk, 2]]
            out["pos"].append(P0 + s[:, None] * (P1 - P0) + t[:, None] * (P2 - P0))
            vn = mesh.vn
            N = (vn[T[tk, 0]] * (1 - s - t)[:, None] + vn[T[tk, 1]] * s[:, None]
                 + vn[T[tk, 2]] * t[:, None])
            N /= np.maximum(np.linalg.norm(N, axis=1), 1e-12)[:, None]
            tan = cos(rotation) * mesh.Pu[tk] / sx + sin(rotation) * mesh.Pv[tk] / sy
            tan -= np.einsum("ij,ij->i", tan, N)[:, None] * N
            tan /= np.maximum(np.linalg.norm(tan, axis=1), 1e-12)[:, None]
            fxy = np.stack([origin[0] + (i + 0.5) * dx, origin[1] + (j + 0.5) * dy], 1)
            out["xy"].append(_rot(fxy, -rotation))
            out["nrm"].append(N)
            out["tan"].append(tan)
            out["rid"].append(np.full(len(i), number))
            out["grid"].append(np.full(len(i), is_grid))
    anchors = {key: np.concatenate(value) if value else np.zeros(0) for key, value in out.items()
               if key != "fit"}
    if len(anchors["rid"]) > MAX_CANDIDATES:
        raise ValueError("candidate limit exceeded: raise Scale or cover a smaller patch")
    return anchors, looped_turn


def _hits(mesh, samples, anchors, width, height, rotation, mask, chunk=2_000_000):
    """Sample indices inside each anchor's footprint, judged in the island's meter-UV space
    (wrapping across the seam of a closed loop). Vectorized over anchors: each anchor tests the
    raster cells within its reach (one dense raster per island)."""
    cell = samples.cell
    reach = hypot(width, height) / 2
    R = int(ceil(reach / cell)) + 1
    di, dj = np.meshgrid(np.arange(-R, R + 1), np.arange(-R, R + 1), indexing="ij")
    di, dj = di.ravel(), dj.ravel()
    # an anchor sits anywhere in its cell, and the raster may be a part-cell off across a
    # loop's seam: keep every offset whose nearest point could be within reach
    keep_offsets = (np.maximum(np.abs(di) - 2, 0) * cell) ** 2 + (
        np.maximum(np.abs(dj) - 2, 0) * cell) ** 2 <= reach * reach
    di, dj = di[keep_offsets], dj[keep_offsets]
    c, s = cos(rotation), sin(rotation)
    shape = None if mask is None else np.array(mask.cells, bool)
    result = [None] * len(anchors["rid"])
    empty = np.zeros(0, np.int64)
    for number, island in enumerate(mesh.islands):
        grid, columns = samples.grids[number]
        members = np.flatnonzero(anchors["rid"] == number)
        if not len(members):
            continue
        if not grid.size:
            for member in members.tolist():
                result[member] = empty
            continue
        flip = -1.0 if island["mirror"] else 1.0
        period = island["period"]
        step = max(1, chunk // max(1, len(di)))
        for start in range(0, len(members), step):
            batch = members[start:start + step]
            axy = anchors["xy"][batch]
            ci = np.floor(axy[:, 0] / cell).astype(np.int64)
            cj = np.floor(axy[:, 1] / cell).astype(np.int64)
            gi = ci[:, None] + di[None, :]
            gj = cj[:, None] + dj[None, :]
            if columns is not None:            # wrap the raster index round the loop
                if columns[0] == 0:
                    gi = gi % columns[1]
                else:
                    gj = gj % columns[1]
            inside = (gi >= 0) & (gj >= 0) & (gi < grid.shape[0]) & (gj < grid.shape[1])
            index = np.full(gi.shape, -1, np.int64)
            index[inside] = grid[gi[inside], gj[inside]]
            row, col = np.nonzero(index >= 0)
            sample = index[row, col]
            d = samples.xy[sample] - axy[row]
            if period is not None:
                axis = int(np.argmax(np.abs(period)))
                length = abs(float(period[axis]))
                d[:, axis] = (d[:, axis] + length / 2) % length - length / 2
            along = d[:, 0] * c + d[:, 1] * s
            across = (-d[:, 0] * s + d[:, 1] * c) * flip
            keep = (np.abs(along) <= width / 2) & (np.abs(across) <= height / 2)
            if shape is not None:
                ny, nx = shape.shape
                mi = np.clip(np.floor((along / width + 0.5) * nx).astype(np.int64), 0, nx - 1)
                mj = np.clip(np.floor((across / height + 0.5) * ny).astype(np.int64), 0, ny - 1)
                keep &= shape[mj, mi]
            row, sample = row[keep], sample[keep]
            order = np.lexsort((sample, row))
            row, sample = row[order], sample[order]
            if len(row):
                unique = np.ones(len(row), bool)
                unique[1:] = (row[1:] != row[:-1]) | (sample[1:] != sample[:-1])
                row, sample = row[unique], sample[unique]
            bounds = np.searchsorted(row, np.arange(len(batch) + 1))
            for n, member in enumerate(batch.tolist()):
                result[member] = sample[bounds[n]:bounds[n + 1]]
    return [empty if hits is None else hits for hits in result]


# ------------------------------------------------------------------ enclosed gaps (round 4)
def _enclosed(open_cells, cells, wrap):
    """Groups of open sample cells (rid, i, j) with target surface on every side (4-neighborhood);
    on a closed loop the neighbor across the seam wraps (wrap: rid -> (axis, columns))."""
    seen, groups = set(), []

    def neighbors(rid, i, j):
        around = ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1))
        loop = wrap.get(rid)
        for a, b in around:
            if loop is not None:
                if loop[0] == 0:
                    a %= loop[1]
                else:
                    b %= loop[1]
            yield rid, a, b

    for start in open_cells:
        if start in seen:
            continue
        seen.add(start)
        group, stack, enclosed = [], [start], True
        while stack:
            key = stack.pop()
            group.append(key)
            for neighbor in neighbors(*key):
                if neighbor not in cells:
                    enclosed = False
                elif neighbor in open_cells and neighbor not in seen:
                    seen.add(neighbor)
                    stack.append(neighbor)
        if enclosed:
            groups.append(group)
    return groups


def _fill_enclosed(selected, covered, samples, hits, grid_ids, wrap, rounds=2, closes=0.9):
    """Round 4's rule in UV cells: a gap with parts all round it gets one more part when one
    position of the even grid closes at least `closes` of it, whatever Gap Fill says
    (fondant_surface.fill_enclosed has the history). Returns (added anchor ids, covered)."""
    if covered.all() or not len(grid_ids):
        return [], covered
    keys = [(int(r), int(i), int(j)) for r, (i, j) in zip(samples.rid.tolist(), samples.ij.tolist())]
    cells = {key: index for index, key in enumerate(keys)}
    covered = covered.copy()
    added = []
    chosen = set(selected)
    for _ in range(rounds):
        open_cells = {keys[index] for index in np.flatnonzero(~covered).tolist()}
        groups = _enclosed(open_cells, cells, wrap)
        if not groups:
            break
        label = np.full(len(keys), -1, np.int64)
        for number, group in enumerate(groups):
            label[[cells[key] for key in group]] = number
        sizes = np.bincount(label[label >= 0], weights=samples.area[label >= 0], minlength=len(groups))
        best = {}
        for anchor in grid_ids:
            if anchor in chosen:
                continue
            group = hits[anchor]
            inside = label[group]
            mine = inside >= 0
            if not mine.any():
                continue
            gains = np.bincount(inside[mine], weights=samples.area[group][mine], minlength=len(groups))
            for number in np.flatnonzero(gains >= closes * sizes).tolist():
                if gains[number] > best.get(number, (0.0,))[0]:
                    best[number] = float(gains[number]), anchor
        if not best:
            break
        for _gain, anchor in best.values():
            if anchor in chosen:
                continue
            chosen.add(anchor)
            added.append(anchor)
            covered[hits[anchor]] = True
    return added, covered


# ------------------------------------------------------------------ Fill Poles (2026-12-11)
def _pole_caps(mesh, samples, covered, reach):
    """Open pole caps: per pole vertex, the uncovered samples joined to a triangle at the pole
    (raster 4-neighborhood, wrapping round a loop), within `reach` of it. Returns a list of
    {(island number, pole vertex): (pole point, triangle ids, sample ids)}."""
    caps = {}
    T = mesh.T
    for number, island in enumerate(mesh.islands):
        if not len(island["poles"]):
            continue
        grid, columns = samples.grids[number]
        mine = np.flatnonzero((samples.rid == number) & ~covered)
        for pole in island["poles"].tolist():
            point = mesh.V[pole]
            at_pole = island["tris"][(T[island["tris"]] == pole).any(axis=1)]
            near = mine[np.linalg.norm(samples.pos[mine] - point, axis=1) <= reach]
            seeds = near[np.isin(samples.tri[near], at_pole)]
            if not len(seeds):
                continue                               # the parts already cover this pole
            allowed = set(near.tolist())
            region, stack = set(seeds.tolist()), seeds.tolist()
            while stack:
                i, j = samples.ij[stack.pop()].tolist()
                for a, b in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                    if columns is not None:
                        if columns[0] == 0:
                            a %= columns[1]
                        else:
                            b %= columns[1]
                    if 0 <= a < grid.shape[0] and 0 <= b < grid.shape[1]:
                        index = int(grid[a, b])
                        if index in allowed and index not in region:
                            region.add(index)
                            stack.append(index)
            region = np.array(sorted(region))
            triangles = np.union1d(samples.tri[region], at_pole)
            caps[number, pole] = point, triangles, region
    return caps


def _flat_standoff(samples, anchors, width, height, mask, near):
    """Worst float and sink of flat-planned parts, from the samples (indices `near`) under each
    part's footprint."""
    result = np.zeros((len(anchors), 2))
    shape = None if mask is None else np.array(mask.cells, bool)
    for number, anchor in enumerate(anchors):
        N, t, b = (np.array(v) for v in (anchor.normal, anchor.tangent, anchor.bitangent))
        rel = samples.pos[near] - np.array(anchor.position)
        d, along, across = rel @ N, rel @ t, rel @ b
        keep = ((np.abs(along) <= width / 2) & (np.abs(across) <= height / 2)
                & (np.abs(d) <= max(width, height)) & (samples.nrm[near] @ N > 0))
        if shape is not None:
            ny, nx = shape.shape
            i = np.clip(np.floor((along / width + 0.5) * nx).astype(np.int64), 0, nx - 1)
            j = np.clip(np.floor((across / height + 0.5) * ny).astype(np.int64), 0, ny - 1)
            keep &= shape[j, i]
        if keep.any():
            result[number] = max(0.0, float(-d[keep].min())), max(0.0, float(d[keep].max()))
    return result


def _fill_poles(mesh, samples, covered, width, height, settings):
    """Fill Poles: plan every open pole cap with the flat-panel planner (fondant_surface.plan_panel)
    on its uncovered triangles and merge the parts in. Returns (anchors, standoff, covered, caps
    filled, error): error is POLE_REFUSED when a cap is too curved for plan_panel."""
    reaches = [factor * hypot(width, height) for factor in (2.0, 1.0, 0.5)]
    anchors, error, filled = [], "", 0
    covered = covered.copy()
    tries = [_pole_caps(mesh, samples, covered, reach) for reach in reaches]
    nearby = []
    for key in tries[0]:
        plan = None
        for reach, caps in zip(reaches, tries):     # a smaller cap round the pole is flatter
            if key not in caps:
                continue
            point, triangles, region = caps[key]
            used, local = np.unique(mesh.T[triangles], return_inverse=True)
            try:
                plan = plan_panel(mesh.V[used].tolist(), local.reshape(-1, 3).tolist(), width,
                                  height, **settings)
                used_reach = reach
                break
            except ValueError as refused:
                plan = refused
        if isinstance(plan, ValueError):
            if "gently curved" in str(plan) or "folds over" in str(plan):
                error = POLE_REFUSED
            continue                                   # (a cap too small to sample stays open)
        if plan is None or not plan.anchors:
            continue
        number, point = key[0], tries[0][key][0]
        filled += 1
        made = [replace(anchor, region=0) for anchor in plan.anchors]
        near = np.flatnonzero((samples.rid == number) & (np.linalg.norm(
            samples.pos - point, axis=1) <= used_reach + hypot(width, height)))
        open_near = near[~covered[near]]
        probe = tuple(SurfaceSample(tuple(p), tuple(n), 0.0) for p, n in zip(
            samples.pos[open_near].tolist(), samples.nrm[open_near].tolist()))
        for hits in _hit_arrays(probe, made, width, height, min(width, height) * TOLERANCE,
                                cos(0.35), settings.get("mask")):
            covered[open_near[hits]] = True
        anchors.extend(replace(anchor, region=number) for anchor in made)
        nearby.append((len(made), near))
    standoff = np.zeros((len(anchors), 2))
    start = 0
    for count, near in nearby:
        standoff[start:start + count] = _flat_standoff(samples, anchors[start:start + count], width,
                                                       height, settings.get("mask"), near)
        start += count
    return anchors, standoff, covered, filled, error


# ------------------------------------------------------------------ planner
def _key(V, T, UV):
    digest = blake2b(digest_size=16)
    for array in (V, T, UV):
        digest.update(np.ascontiguousarray(array).tobytes())
    return len(V), len(T), digest.hexdigest()


def _mesh(V, T, UV):
    key = _key(V, T, UV)
    cached = _cache["mesh"]
    if cached is None or cached[0] != key:
        _cache["mesh"] = cached = (key, _Mesh(V, T, UV))
        _cache["samples"] = None
    return cached[1]


def _samples(mesh, cell):
    key = (id(mesh), round(cell, 9))
    cached = _cache["samples"]
    if cached is None or cached[0] != key:
        _cache["samples"] = cached = (key, _Samples(mesh, cell))
    return cached[1]


def clear_cache():
    _cache["mesh"] = _cache["samples"] = _cache["unwrap"] = None


def plan_uv(V, T, UV, width, height, *, overlap=0.05, rotation=0.0, mask=None,
            min_gain_fraction=0.1, arrangement="FREE", max_placements=2000, fill_poles=False):
    """Plan coverage of a mesh from its UV map. V: (n, 3) world vertices; T: (m, 3) triangle
    vertex indices; UV: (m, 3, 2) the UVs at each triangle corner (None or empty: NoUVMap).
    fill_poles: cover open pole caps with the flat-panel planner (_fill_poles).
    Returns a fondant.Coverage with standoff (worst float / sink per part) and info."""
    if arrangement not in ARRANGEMENTS:
        raise ValueError(f"Unknown arrangement {arrangement!r}")
    if min(width, height) <= 0 or not 0 <= overlap < 1:
        raise ValueError("Expected a positive footprint and overlap in [0, 1)")
    if UV is None or not np.size(UV):
        raise NoUVMap(NO_UV)
    _stats["plans"] += 1
    V = np.asarray(V, np.float64).reshape(-1, 3)
    T = np.asarray(T, np.int64).reshape(-1, 3)
    UV = np.asarray(UV, np.float64).reshape(-1, 3, 2)
    if not len(T):
        raise ValueError("The target needs faces (surface area)")
    mesh = _mesh(V, T, UV)
    samples = _samples(mesh, min(width, height) / 10)
    anchors, looped_turn = _anchors(mesh, rotation, overlap, width, height, arrangement)
    hits = _hits(mesh, samples, anchors, width, height, rotation, mask)
    areas = samples.area
    min_gain = width * height * (mask.fill if mask is not None else 1.0) * min_gain_fraction
    wrap = {number: grid[1] for number, grid in enumerate(samples.grids) if grid[1] is not None}
    grid_ids = np.flatnonzero(anchors["grid"]).tolist()

    def finish(selected):
        covered = np.zeros(len(areas), bool)
        for anchor in selected:
            covered[hits[anchor]] = True
        added, covered = _fill_enclosed(selected, covered, samples, hits, grid_ids, wrap)
        return selected + added, covered, len(added)

    greedy, _counts = greedy_select(hits, areas, min_gain, max_placements)
    layouts = [finish(greedy)]
    if len(grid_ids) <= max_placements:
        layouts.append(finish([anchor for anchor in grid_ids if len(hits[anchor])]))

    def score(layout):
        uncovered = float(areas[~layout[1]].sum())
        return uncovered + min_gain * len(layout[0]), len(layout[0])

    selected, covered, filled = min(layouts, key=score)
    poles = None
    if fill_poles:
        poles = _fill_poles(mesh, samples, covered, width, height, dict(
            overlap=overlap, rotation=rotation, mask=mask, min_gain_fraction=min_gain_fraction,
            arrangement=arrangement))
        covered = poles[2]
    return _coverage(mesh, samples, anchors, hits, selected, covered, filled, width, height,
                     rotation, looped_turn, mask, poles)


BINS = 64


def _outline(width, height, mask):
    """Points of the part's outline in BINS directions (footprint plane: along, across): on the
    rectangle at each direction's center, or the farthest outer corner of a footprint mask cell
    in each direction (BINS, 2)."""
    angle = (np.arange(BINS) + 0.5) * 2 * np.pi / BINS
    if mask is None:
        c, s = np.abs(np.cos(angle)), np.abs(np.sin(angle))
        reach = np.minimum(width / 2 / np.maximum(c, 1e-12), height / 2 / np.maximum(s, 1e-12))
        return np.stack([reach * np.cos(angle), reach * np.sin(angle)], 1)
    cells = np.array(mask.cells, bool)
    ny, nx = cells.shape
    j, i = np.nonzero(cells)
    x = np.concatenate([((i + ox) / nx - 0.5) * width for ox in (0, 1) for _oy in (0, 1)])
    y = np.concatenate([((j + oy) / ny - 0.5) * height for _ox in (0, 1) for oy in (0, 1)])
    b = (np.floor(np.arctan2(y, x) % (2 * np.pi) / (2 * np.pi) * BINS).astype(np.int64)) % BINS
    r = np.hypot(x, y)
    points = np.zeros((BINS, 2))
    order = np.lexsort((r, b))                       # per bin, the farthest corner last
    last = np.r_[b[order][1:] != b[order][:-1], True]
    points[b[order][last]] = np.stack([x[order][last], y[order][last]], 1)
    return points


def _raster_points(samples, grid, columns, period, u, v):
    """3D surface points at meter-UV positions (u, v) of one island, interpolated bilinearly
    between the four nearest raster samples (NaN where one of them is off the surface). Across
    a closed loop's seam the last raster column is paired with the first, one period on."""
    cell = samples.cell
    coords, pairs = (u, v), []
    for axis in (0, 1):
        f = coords[axis] / cell - 0.5
        k0 = np.floor(f).astype(np.int64)
        low, high, t = k0, k0 + 1, f - k0
        if columns is not None and columns[0] == axis:
            length = abs(float(period[axis]))
            x = coords[axis] % length
            last = max(0, int(ceil(length / cell - 0.5)) - 1)   # last column centered inside the loop
            f = x / cell - 0.5
            k0 = np.floor(f).astype(np.int64)
            before, after = k0 < 0, k0 >= last
            low = np.where(before | after, last, k0)
            high = np.where(before | after, 0, k0 + 1)
            c_low = np.where(before, (last + 0.5) * cell - length, (low + 0.5) * cell)
            c_high = np.where(after, 0.5 * cell + length, (high + 0.5) * cell)
            t = (x - c_low) / np.maximum(c_high - c_low, 1e-12)
        pairs.append((low, high, t))
    (i0, i1, ti), (j0, j1, tj) = pairs
    points = np.zeros(u.shape + (3,))
    valid = np.ones(u.shape, bool)
    for gi, gj, weight in ((i0, j0, (1 - ti) * (1 - tj)), (i1, j0, ti * (1 - tj)),
                           (i0, j1, (1 - ti) * tj), (i1, j1, ti * tj)):
        inside = (gi >= 0) & (gj >= 0) & (gi < grid.shape[0]) & (gj < grid.shape[1])
        index = np.full(u.shape, -1, np.int64)
        index[inside] = grid[gi[inside], gj[inside]]
        valid &= index >= 0
        points += samples.pos[np.maximum(index, 0)] * weight[..., None]
    points[~valid] = np.nan
    return points


def _standoff(mesh, samples, anchors, hits, selected, width, height, rotation, mask):
    """Worst float and sink per part (columns 0, 1), and the part of each that the curve makes.

    Measured on the surface itself (2026-12-11; before, the samples nearest the outline were
    scaled out to it as if the offset grew with distance squared, which read up to 25% high on
    a faceted tube and turned single parts pink): the surface under the part's outline (BINS
    directions) is interpolated from the sample raster, and every sample under the part counts
    as it is. The curve's share: the offsets at opposite points of the outline averaged (a
    curve lifts or lowers both sides alike; a part tilted against the surface, at an edge or a
    crease, lifts one side and lowers the other)."""
    result = np.zeros((len(selected), 2))
    curve = np.zeros((len(selected), 2))
    if not selected:
        return result, curve
    sizes = np.array([len(hits[anchor]) for anchor in selected])
    owner = np.repeat(np.arange(len(selected)), sizes)
    index = np.concatenate([hits[anchor] for anchor in selected]) if sizes.sum() else np.zeros(0, np.int64)
    chosen = np.array(selected)
    if len(index):
        P = anchors["pos"][chosen][owner]
        N = anchors["nrm"][chosen][owner]
        d = np.einsum("ij,ij->i", samples.pos[index] - P, N)
        np.maximum.at(result[:, 0], owner, np.maximum(-d, 0.0))
        np.maximum.at(result[:, 1], owner, np.maximum(d, 0.0))
    outline = _outline(width, height, mask)
    along, across = outline[:, 0], outline[:, 1]
    reach = np.hypot(along, across)
    c, s = cos(rotation), sin(rotation)
    offsets = np.full((len(selected), BINS), np.nan)
    for number, island in enumerate(mesh.islands):
        rows = np.flatnonzero(anchors["rid"][chosen] == number)
        grid, columns = samples.grids[number]
        if not len(rows) or not grid.size:
            continue
        flip = -1.0 if island["mirror"] else 1.0
        du, dv = along * c - across * flip * s, along * s + across * flip * c
        axy = anchors["xy"][chosen[rows]]
        P = anchors["pos"][chosen[rows]]
        N = anchors["nrm"][chosen[rows]]

        def surface(stretch):
            points = _raster_points(samples, grid, columns, island["period"],
                                    axy[:, 0:1] + du[None] * stretch, axy[:, 1:2] + dv[None] * stretch)
            rel = points - P[:, None]
            return rel, np.linalg.norm(rel - np.einsum("ijk,ik->ij", rel, N)[..., None] * N[:, None], axis=2)

        stretch = np.ones((len(rows), BINS))
        for _step in range(2):
            # the part is flat: its outline is `reach` away in its plane, which on a curve is
            # further along the surface; corrected from the found point's distance in the plane
            rel, flat = surface(stretch)
            fix = np.isfinite(flat) & (flat > 1e-9)
            stretch[fix] = np.clip(stretch[fix] * (reach[None] / np.where(fix, flat, 1.0))[fix], 1.0, 1.5)
        for _step in range(8):
            # outline past the surface's edge (the part overhangs an open edge): measure at the edge
            r, b = np.nonzero(np.isnan(rel[..., 0]))
            if not len(r):
                break
            stretch[r, b] *= 0.9
            rel[r, b] = _raster_points(samples, grid, columns, island["period"],
                                       axy[r, 0] + du[b] * stretch[r, b],
                                       axy[r, 1] + dv[b] * stretch[r, b]) - P[r]
        offsets[rows] = np.einsum("ijk,ik->ij", rel, N)
    off = np.where(np.isnan(offsets), -np.inf, offsets)
    low = np.where(np.isnan(offsets), -np.inf, -offsets)
    result[:, 0] = np.maximum(result[:, 0], low.max(1))
    result[:, 1] = np.maximum(result[:, 1], off.max(1))
    even = (offsets + np.roll(offsets, BINS // 2, axis=1)) / 2     # NaN where a side is off the surface
    curve[:, 0] = np.where(np.isnan(even), -np.inf, -even).max(1)
    curve[:, 1] = np.where(np.isnan(even), -np.inf, even).max(1)
    unpaired = np.isnan(even).all(1)               # no two opposite sides on the surface: can't tell
    curve[unpaired] = result[unpaired]
    return result, np.maximum(curve, 0.0)


def _coverage(mesh, samples, anchors, hits, selected, covered, filled, width, height, rotation,
              looped_turn, mask=None, poles=None):
    tolerance = TOLERANCE * min(width, height)
    made = []
    for anchor in selected:
        N, tan = anchors["nrm"][anchor], anchors["tan"][anchor]
        made.append(Anchor(tuple(anchors["pos"][anchor].tolist()), tuple(tan.tolist()),
                           tuple(np.cross(N, tan).tolist()), tuple(N.tolist()),
                           int(anchors["rid"][anchor])))
    standoff, curve = _standoff(mesh, samples, anchors, hits, list(selected), width, height,
                                rotation, mask)
    pole_info = {"fill_poles": poles is not None, "pole_parts": 0, "pole_caps": 0, "pole_error": ""}
    if poles is not None:
        extra, extra_standoff, _covered, caps, error = poles
        made.extend(extra)
        standoff = np.concatenate([standoff, extra_standoff])
        curve = np.concatenate([curve, extra_standoff])    # a cap's parts are off by the dome's curve
        pole_info.update(pole_parts=len(extra), pole_caps=caps, pole_error=error)
    gaps = np.flatnonzero(~covered)
    uncovered = tuple(SurfaceSample(tuple(p), tuple(n), float(a), int(r)) for p, n, a, r in zip(
        samples.pos[gaps].tolist(), samples.nrm[gaps].tolist(), samples.area[gaps].tolist(),
        samples.rid[gaps].tolist()))
    floating = standoff[:, 0] > tolerance
    sinking = (standoff[:, 1] > tolerance) & ~(floating & (standoff[:, 0] >= standoff[:, 1]))
    floating &= ~sinking
    # The curve is the cause only where it alone takes the part past the tolerance (the report's
    # "Why" and the suggested Scale); the rest are tilted against uneven surface (an edge, a crease).
    curved = np.where(floating, curve[:, 0] > tolerance, curve[:, 1] > tolerance) & (floating | sinking)
    warnings = []
    if mesh.stretch_p95 > STRETCH_P95 or mesh.stretch_max > STRETCH_MAX:
        warnings.append(f"UV map stretched (up to {mesh.stretch_max:.1f}x): parts bunch up where "
                        "the UV map is stretched")
    turned = abs(((rotation / (np.pi / 2)) + 0.5) % 1 - 0.5) > 1e-4
    if mesh.loops and (turned or looped_turn):
        warnings.append("Rotation is not 0 or 90 on a closed loop: spacing round the loop "
                        "can't be even")
    if mesh.messy:
        warnings.append(f"{mesh.messy} UV island(s) have seams that don't form a clean loop")
    if pole_info["pole_error"]:
        warnings.append(pole_info["pole_error"])
    info = {"planner": "UV", "islands": len(mesh.islands), "loops": mesh.loops,
            "stretch_max": mesh.stretch_max, "stretch_p95": mesh.stretch_p95,
            "tolerance": tolerance, "floating": floating, "sinking": sinking, "standoff": standoff,
            "float_count": int(floating.sum()), "sink_count": int(sinking.sum()),
            "worst_float": float(standoff[floating, 0].max()) if floating.any() else 0.0,
            "worst_sink": float(standoff[sinking, 1].max()) if sinking.any() else 0.0,
            "curved": curved, "float_curved": int((floating & curved).sum()),
            "sink_curved": int((sinking & curved).sum()),
            "worst_curved": float(np.where(floating, standoff[:, 0], standoff[:, 1])[curved].max())
            if curved.any() else 0.0,
            "warnings": warnings, **pole_info}
    return Coverage(tuple(made), uncovered, float(samples.area.sum()), cell=(samples.cell,) * 2,
                    filled=filled, gap_axes=samples.axes[gaps], standoff=standoff, info=info)


def suggested_scale(info, scale):
    """Scale at which the worst part that the curve lifts or sinks would sit within tolerance:
    the offset grows with width squared and the tolerance with width, so about
    scale x tolerance / worst. None when no part is off because of the curve (a smaller part
    does not cure a part tilted at an edge)."""
    worst = info.get("worst_curved", max(info.get("worst_float", 0.0), info.get("worst_sink", 0.0)))
    if worst <= 0:
        return None
    return scale * info["tolerance"] / worst


# ------------------------------------------------------------------ Blender
def _world(local, matrix):
    matrix = np.array(matrix, np.float64)
    return local @ matrix[:3, :3].T + matrix[:3, 3]


def _arrays(mesh, matrix, local=False):
    """World vertices, triangle vertex indices and per-corner UVs (None without a UV map); with
    local, the local vertices too (the temporary unwrap is cached by the local mesh, so moving
    the target does not need a new unwrap)."""
    mesh.calc_loop_triangles()
    co = np.empty(len(mesh.vertices) * 3, np.float64)
    mesh.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    V = _world(co, matrix)
    count = len(mesh.loop_triangles)
    T = np.empty(count * 3, np.int32)
    mesh.loop_triangles.foreach_get("vertices", T)
    layer = mesh.uv_layers.active
    UV = None
    if layer is not None and len(mesh.loops):
        loops = np.empty(count * 3, np.int32)
        mesh.loop_triangles.foreach_get("loops", loops)
        uv = np.empty(len(mesh.loops) * 2, np.float32)
        layer.uv.foreach_get("vector", uv)
        UV = uv.reshape(-1, 2)[loops].reshape(-1, 3, 2).astype(np.float64)
    arrays = V, T.reshape(-1, 3).astype(np.int64), UV
    return (*arrays, co) if local else arrays


def mesh_arrays(obj, depsgraph, local=False):
    """World vertices, triangle vertex indices and per-corner UVs (None without a UV map) of
    the evaluated object (and its local vertices with local)."""
    if obj.type != "MESH":
        raise ValueError("The target must be a mesh")
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        return _arrays(mesh, evaluated.matrix_world, local)
    finally:
        evaluated.to_mesh_clear()


def _temporary_unwrap(obj, depsgraph):
    """Local vertices, triangles and UVs of a temporary copy of the evaluated mesh, unwrapped with Smart UV Project (user,
    2026-12-11: a target with no UV map is planned from a temporary unwrap). The copy lives in a
    temporary scene, so the operators only see its view layer: the user's mesh, UVs, mode,
    selection and active object are not touched (an Edit Mode object in the user's view layer
    would be unwrapped too). No window override (it crashes in 5.3; timers already run with the
    first window); area / region cleared so a local view can't hide the copy. Python operator
    calls push no undo step. Everything temporary is removed. NoUVMap when it can't run here."""
    import bpy
    _stats["unwraps"] += 1
    evaluated = obj.evaluated_get(depsgraph)
    mesh = bpy.data.meshes.new_from_object(evaluated, preserve_all_data_layers=False,
                                           depsgraph=depsgraph)
    temp = bpy.data.objects.new("ZK Fondant unwrap", mesh)
    scene = bpy.data.scenes.new("ZK Fondant unwrap")
    try:
        mesh.uv_layers.new(name="UVMap")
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
        _V, T, UV, co = _arrays(mesh, evaluated.matrix_world, local=True)
        arrays = co, T, UV
    except (RuntimeError, TypeError, AttributeError) as error:
        raise NoUVMap(NO_UV) from error
    finally:
        bpy.data.batch_remove(ids=(scene, temp, mesh))
    if arrays[2] is None:
        raise NoUVMap(NO_UV)
    return arrays


def plan_mesh(obj, depsgraph, width, height, *, unwrap=False, may_unwrap=True, **settings):
    """Plan from the evaluated object's active UV map. Without one: NoUVMap, or with unwrap, plan
    from a temporary Smart UV Project unwrap, cached by the local mesh (a settings change or
    moving the target does not unwrap again; info["unwrapped"] and the UNWRAPPED warning say
    so). may_unwrap=False (the replan timer): use a cached unwrap only, else NeedsUnwrap; the
    unwrap itself runs only from a click (Preview Coverage / Unwrap Target, Place Parts)."""
    V, T, UV, co = mesh_arrays(obj, depsgraph, local=True)
    if UV is not None or not unwrap:
        return plan_uv(V, T, UV, width, height, **settings)
    key = _key(co, T, np.zeros(0))
    cached = _cache["unwrap"]
    if cached is None or cached[0] != key:
        if not may_unwrap:
            raise NeedsUnwrap(NEEDS_UNWRAP)
        _cache["unwrap"] = cached = (key, _temporary_unwrap(obj, depsgraph))
    local, T, UV = cached[1]
    result = plan_uv(_world(local, obj.evaluated_get(depsgraph).matrix_world), T, UV, width,
                     height, **settings)
    result.info["unwrapped"] = True
    result.info["warnings"].insert(0, UNWRAPPED)
    return result
