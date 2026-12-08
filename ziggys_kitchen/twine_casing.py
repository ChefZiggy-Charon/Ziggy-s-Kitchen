"""Teleport Chain step 5: casings (user, 2026-12-07).

A casing is a set of placed parts (for example three CORRIDOR_WATER pieces) around one node. Use as Casing records
them relative to the node; Teleport Chain and Draw Chain then copy them onto every node they make. End teleporters
get none.

The node frame (one rule for the template node and every planned node): origin at the middle of the two teleporter
origins, Z = the first teleporter's up (its local Y), X = the first teleporter's socket side (level in the node), Y
= Z x X. For an aligned node this is the node empty's turn; Staggered nodes, turned half way round the line, carry
their casing round with them.

Clear zone (user, 2026-12-07, box B): per node, across the pair +/-1.18 m from the node center (X), +/-0.50 m deep
(Y), 0.25 to 3.48 m above the teleporter origin (Z). Measured for U_MINIPORTAL only. NOTHING may cross into any
node's clear zone: its own casing, a neighbour's, a corner's or a fill. One exception (user: "those pieces snap
together and leave an opening in game when spaced right"): the end cap of a piece (the last END_CAP m along its long
axis) does not count where that end lies inside another parallel casing piece (a joined end).

No partial objects (user, 2026-12-07: NMS won't accept them), but casing objects may be scaled as needed (user,
2026-12-07). So along an aligned run, a piece that would cross a limit (a bend's outer corner, or the body of an end
teleporter) is scaled along the line so it stops at the limit; a piece that would end up shorter than MIN_SCALE of
itself is left out, unless the node's zone needs it. With casings, no node sits at a bend: nodes stay ZONE_ROOM clear
of the corner and the cable crosses it. Continuous fills each gap along a leg, from the first node's casing to the
last one's, with whole copies of the casing scaled along the line to fit; each leg's casing runs to the bend's outer
corner (r tan(angle / 2) past the bend point), so the two legs overlap there.

Overhead: nothing runs between button presses. Planning runs on the Teleport Chain button, on Enter in Draw Chain,
and on Draw Chain's throttled mouse-move replans (at most every 0.1 s). Triangles are read once per mesh and cached
(numpy); the zone test checks only pieces whose bounding sphere reaches the zone (counters in _stats).
"""
import math

import bpy
import numpy as np
from mathutils import Matrix, Vector

ZONES = {"U_MINIPORTAL": (1.18, 0.50, 0.25, 3.48)}   # across half, depth half, low, high above the origin (m)
END_CAP = 1.15        # m: a piece's end cap (CORRIDOR_WATER's end rings are about 1.08 m long)
JOIN_PAD = 0.05       # m: how far outside another piece a joined end may lie
ZONE_ROOM = END_CAP + 0.05   # m: kept between a node's zone and a limit along the line (a scaled piece's cap stays out)
END_CLEAR = 0.10      # m: between a casing and an end teleporter's body
MIN_SCALE = 0.35      # a piece scaled shorter than this is left out (unless its node needs it)
PARALLEL = 0.999      # |cos| for "lies along the node axis"
MAX_BEND = math.radians(120.0)   # sharper bends are treated as this for the corner overlap
RAY_DIRS = 8          # directions Use as Casing checks the casing closes round the zone

_stats = {"zone_tests": 0, "tri_tests": 0, "mesh_reads": 0, "plans": 0}
_tris = {}            # mesh key -> (n, 3, 3) float64 triangles in the object's own space


def zone_dims(object_id, scale=(1.0, 1.0, 1.0)):
    """(center, half) of a node's clear zone in its node frame, or None for a teleporter not measured."""
    z = ZONES.get(object_id)
    if z is None:
        return None
    across, depth, low, high = z
    sx, sy, sz = (abs(v) for v in scale)
    return (Vector((0.0, 0.0, (low + high) / 2.0 * sy)),
            Vector((across * sz, depth * sx, (high - low) / 2.0 * sy)))


def node_frame(ma, mb, sock):
    """The node frame (4x4, unit axes) of a node whose teleporters stand at world matrices ma (first) and mb."""
    m3 = ma.to_3x3()
    z = (m3 @ Vector((0.0, 1.0, 0.0))).normalized()
    x = m3 @ Vector((sock[0], 0.0, sock[2]))
    x -= z * x.dot(z)
    if x.length < 1e-6:
        x = z.orthogonal()
    x.normalize()
    y = z.cross(x)
    f = Matrix((x, y, z)).transposed().to_4x4()
    f.translation = (ma.translation + mb.translation) / 2.0
    return f


def clear_cache():
    _tris.clear()


def triangles(ob):
    """The object's triangles in its own space, (n, 3, 3), cached per mesh. A part without faces is one point."""
    me = ob.data if ob.type == 'MESH' else None
    key = (me.name_full, len(me.vertices), len(me.polygons)) if me is not None else ("#", ob.name_full)
    got = _tris.get(key)
    if got is not None:
        return got
    _stats["mesh_reads"] += 1
    if me is None or not me.polygons:
        got = np.zeros((1, 3, 3))
    else:
        me.calc_loop_triangles()
        v = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", v)
        idx = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
        me.loop_triangles.foreach_get("vertices", idx)
        got = v.reshape(-1, 3)[idx].reshape(-1, 3, 3)
    _tris[key] = got
    return got


def _apply(m, pts):
    a = np.array(m, dtype=np.float64)
    return pts @ a[:3, :3].T + a[:3, 3]


def tri_box(tris, half):
    """Which triangles (n, 3, 3), in the box's own frame (box at the origin), overlap the box of half sizes `half`.
    Separating axis test, 13 axes."""
    h = np.asarray(half, dtype=np.float64)
    v0, v1, v2 = tris[:, 0], tris[:, 1], tris[:, 2]
    lo, hi = tris.min(axis=1), tris.max(axis=1)
    hit = np.all((lo <= h) & (hi >= -h), axis=1)
    if not hit.any():
        return hit
    idx = np.nonzero(hit)[0]
    a0, a1, a2 = v0[idx], v1[idx], v2[idx]
    edges = (a1 - a0, a2 - a1, a0 - a2)
    axes = [np.cross(edges[0], edges[1])]
    for e in edges:
        for k in range(3):
            unit = np.zeros(3)
            unit[k] = 1.0
            axes.append(np.cross(np.broadcast_to(unit, e.shape), e))
    ok = np.ones(len(idx), dtype=bool)
    for ax in axes:
        p0, p1, p2 = (np.einsum("ij,ij->i", a, ax) for a in (a0, a1, a2))
        r = np.abs(ax) @ h
        ok &= ~((np.minimum(np.minimum(p0, p1), p2) > r) | (np.maximum(np.maximum(p0, p1), p2) < -r))
    hit[idx] = ok
    return hit


class Piece:
    """One placed casing part: the object it copies, its world matrix and who it belongs to."""

    def __init__(self, src, matrix, node=None, label=""):
        self.src, self.m, self.node, self.label = src, matrix, node, label or src.name
        t = triangles(src)
        self.lo, self.hi = t.reshape(-1, 3).min(axis=0), t.reshape(-1, 3).max(axis=0)
        self.axis = int(np.argmax(self.hi - self.lo))         # its long axis (own space)
        self.joined = [False, False]                          # its low / high end lies in another parallel piece

    def world_axis(self):
        return (self.m.to_3x3() @ Vector([1.0 if k == self.axis else 0.0 for k in range(3)])).normalized()

    def ends(self):
        c = (self.lo + self.hi) / 2.0
        out = []
        for v in (self.lo[self.axis], self.hi[self.axis]):
            p = c.copy()
            p[self.axis] = v
            out.append(self.m @ Vector(p))
        return out

    def sphere(self):
        c = self.m @ Vector((self.lo + self.hi) / 2.0)
        return c, max((self.m.to_3x3() @ Vector((self.hi - self.lo) / 2.0)).length, 0.01) * 1.8

    def inside(self, w, pad):
        local = self.m.inverted_safe() @ w
        s = self.m.to_scale()
        return all(self.lo[k] - pad / max(abs(s[k]), 1e-6) <= local[k] <= self.hi[k] + pad / max(abs(s[k]), 1e-6)
                   for k in range(3))


def mark_joined(pieces):
    """Set each piece's joined ends: an end inside another piece lying the same way."""
    info = [(p, p.world_axis(), p.ends(), p.sphere()) for p in pieces]
    for p, ax, ends, _s in info:
        p.joined = [False, False]
        for q, qax, _e, (qc, qr) in info:
            if q is p or abs(ax.dot(qax)) < 0.98:
                continue
            for k in (0, 1):
                if not p.joined[k] and (ends[k] - qc).length <= qr + JOIN_PAD and q.inside(ends[k], JOIN_PAD):
                    p.joined[k] = True


def crossing(piece, frame, center, half):
    """Does `piece` cross the zone (box `center` / `half` in the 4x4 `frame`)? Joined end caps do not count."""
    _stats["zone_tests"] += 1
    c, r = piece.sphere()
    zc = frame @ center
    if (c - zc).length > r + half.length:
        return False
    t = triangles(piece.src)
    _stats["tri_tests"] += len(t)
    to_box = Matrix.Translation(-center) @ frame.inverted_safe() @ piece.m
    tb = _apply(to_box, t.reshape(-1, 3)).reshape(-1, 3, 3)
    hit = tri_box(tb, np.asarray(half) - 1e-3)
    if not hit.any():
        return False
    if any(piece.joined):
        s = piece.m.to_scale()[piece.axis]
        cap = END_CAP / max(abs(s), 1e-6)
        a = t[:, :, piece.axis]
        free = np.zeros(len(t), dtype=bool)
        if piece.joined[0]:
            free |= np.all(a <= piece.lo[piece.axis] + cap, axis=1)
        if piece.joined[1]:
            free |= np.all(a >= piece.hi[piece.axis] - cap, axis=1)
        hit &= ~free
    return bool(hit.any())


def ray_hits(tris, origin, direction):
    """Does a ray from `origin` along `direction` hit any of the triangles (n, 3, 3)? Moller-Trumbore."""
    o, d = np.asarray(origin, dtype=np.float64), np.asarray(direction, dtype=np.float64)
    v0, e1, e2 = tris[:, 0], tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    p = np.cross(d, e2)
    det = np.einsum("ij,ij->i", e1, p)
    ok = np.abs(det) > 1e-12
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    s = o - v0
    u = np.einsum("ij,ij->i", s, p) * inv
    q = np.cross(s, e1)
    v = (q @ d) * inv
    t = np.einsum("ij,ij->i", e2, q) * inv
    return bool(np.any(ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6)))


# ---------------------------------------------------------------- the template

class Template:
    """A recorded casing: [(object, 4x4 in the node frame)] plus what planning needs to know about it."""

    def __init__(self, items, object_id="U_MINIPORTAL", scale=(1.0, 1.0, 1.0)):
        self.items = [(ob, Matrix(m)) for ob, m in items]
        dims = zone_dims(object_id, scale)
        if dims is None:
            raise ValueError("The clear zone is measured for U_MINIPORTAL nodes only (this node is %s)" % object_id)
        self.zone = dims
        zc, zh = dims
        self.zlo, self.zhi = zc.z - zh.z, zc.z + zh.z
        self.parts = []                  # per item: (z0, z1, aligned local axis or None, core)
        radius = 0.0
        for ob, m in self.items:
            pts = _apply(m, triangles(ob).reshape(-1, 3))
            z0, z1 = float(pts[:, 2].min()), float(pts[:, 2].max())
            radius = max(radius, float(np.sqrt(pts[:, 0] ** 2 + pts[:, 1] ** 2).max()))
            m3 = m.to_3x3()
            axis = None
            for k in range(3):
                col = m3.col[k]
                if col.length > 1e-9 and abs(col.normalized().z) >= PARALLEL:
                    axis = k
            core = z0 < self.zhi and z1 > self.zlo
            self.parts.append((z0, z1, axis, core))
        self.zmin = min(p[0] for p in self.parts)
        self.zmax = max(p[1] for p in self.parts)
        self.radius = radius
        spans = sorted((p[0], p[1]) for p in self.parts if p[2] is not None)
        laps = [max(0.0, a[1] - b[0]) for a, b in zip(spans, spans[1:]) if b[0] < a[1]]
        self.overlap = float(np.median(laps)) if laps else 0.0     # how far the casing's own pieces overlap
        if self.overlap >= self.zmax - self.zmin:
            self.overlap = 0.0

    @property
    def length(self):
        return self.zmax - self.zmin

    def placed(self, frame, node, label, clip=None, along=None):
        """Pieces at `frame`. `clip` = (lo, hi) along the frame's Z (node-frame z): pieces crossing it are scaled
        along Z to stop there (aligned ones) or left out. `along` = (scale, shift): the whole casing scaled along Z
        about z = 0, then moved (a fill copy)."""
        out = []
        f, c = along or (1.0, 0.0)
        for (ob, m), (z0, z1, axis, core) in zip(self.items, self.parts):
            a, b = z0 * f + c, z1 * f + c
            mm = m
            if f != 1.0 or c:
                if axis is not None:
                    mm = Matrix.Translation((0.0, 0.0, c)) @ Matrix.Diagonal((1.0, 1.0, f, 1.0)) @ m
                else:
                    mid = (z0 + z1) / 2.0
                    mm = Matrix.Translation((0.0, 0.0, mid * (f - 1.0) + c)) @ m
                    a, b = z0 + mid * (f - 1.0) + c, z1 + mid * (f - 1.0) + c
            if clip is not None and (a < clip[0] - 1e-6 or b > clip[1] + 1e-6):
                lo, hi = max(a, clip[0]), min(b, clip[1])
                if axis is None or hi - lo < MIN_SCALE * (b - a):
                    if core and node is not None:
                        raise ValueError("Casing piece %s of node %d cannot be fitted before a bend or end: move "
                                         "the points apart" % (ob.name, node))
                    continue
                g = (hi - lo) / (b - a)
                mm = Matrix.Translation((0.0, 0.0, lo - a * g)) @ Matrix.Diagonal((1.0, 1.0, g, 1.0)) @ mm
            out.append(Piece(ob, frame @ mm, node, "%s (%s)" % (ob.name, label)))
        return out


def check_template(template):
    """Use as Casing's checks on a template at the identity frame: no piece crosses the zone (joined end caps
    excepted) and the pieces close round the zone. Returns an error message or ''."""
    pieces = template.placed(Matrix.Identity(4), 0, "casing")
    mark_joined(pieces)
    zc, zh = template.zone
    for p in pieces:
        if crossing(p, Matrix.Identity(4), zc, zh):
            return "%s crosses the node's clear zone" % p.src.name
    tris = np.concatenate([_apply(p.m, triangles(p.src).reshape(-1, 3)).reshape(-1, 3, 3) for p in pieces])
    for z in (template.zlo + 0.05, (template.zlo + template.zhi) / 2.0, template.zhi - 0.05):
        for i in range(RAY_DIRS):
            a = 2.0 * math.pi * i / RAY_DIRS
            d = (math.cos(a), math.sin(a), 0.0)
            if not ray_hits(tris, (0.0, 0.0, z), d):
                return "The casing does not close round the node: open towards %s at %.1f m up" % (
                    _side_name(a), z)
    return ""


def _side_name(a):
    names = ["the first socket's side", "a front corner", "the front", "a front corner", "the second socket's side",
             "a back corner", "the back", "a back corner"]
    return names[int(round(a / (2.0 * math.pi) * 8)) % 8]


# ---------------------------------------------------------------- planning along a run

def check_run(pieces, zones):
    """Raise ValueError naming the first piece that crosses a node's zone. zones: [(frame, center, half, node)]."""
    mark_joined(pieces)
    for p in pieces:
        for frame, zc, zh, n in zones:
            if crossing(p, frame, zc, zh):
                raise ValueError("Casing piece %s crosses node %d's clear zone" % (p.label, n))


def node_frames(nodes, sock):
    return [node_frame(nd[0], nd[1], sock) for nd in nodes]


def upright_casing(template, nodes, sock):
    """One casing per node, nothing scaled (upright nodes)."""
    _stats["plans"] += 1
    frames = node_frames(nodes, sock)
    pieces = []
    for i, f in enumerate(frames, 1):
        pieces += template.placed(f, i, "node %d" % i)
    zc, zh = template.zone
    check_run(pieces, [(f, zc, zh, i) for i, f in enumerate(frames, 1)])
    return pieces


def body_reach(points, at, t):
    """How far the points (an end teleporter's body) reach from `at` along `t`."""
    return max([(Vector(p) - Vector(at)).dot(t) for p in points] or [0.0])


def plan_cased_run(points, max_len, make_node, height, shortest, template, sock, start_body=(), end_body=(),
                   continuous=False):
    """An aligned run with casings: nodes on the legs (never at a bend), each leg's nodes evenly spaced where the
    casing allows, the fewest nodes for which no cable is longer than max_len. `make_node(mid, t, index)` makes an
    aligned node as plan_aligned_run does; `height`: socket height above the teleporter origin; `shortest`: the
    closest two nodes may be. Returns (nodes, pieces) or raises ValueError."""
    _stats["plans"] += 1
    pts = [Vector(p) for p in points]
    legs = [b - a for a, b in zip(pts, pts[1:])]
    if any(d.length < 1e-3 for d in legs):
        raise ValueError("Two points are on top of each other")
    ts = [d.normalized() for d in legs]
    lens = [d.length for d in legs]
    over = []                                                       # the corner overlap past each bend
    for k in range(len(legs) - 1):
        ang = min(MAX_BEND, ts[k].angle(ts[k + 1], 0.0))
        over.append(template.radius * math.tan(ang / 2.0))
    lim = []                                                        # (lo, hi) of casing along each leg
    room = []                                                       # (A, B): where a node's middle may go
    zlo, zhi = template.zlo - height, template.zhi - height         # the zone, from the node's middle
    for k, d in enumerate(lens):
        lo = body_reach(start_body, pts[0], ts[0]) + END_CLEAR if k == 0 else -over[k - 1]
        hi = d - body_reach(end_body, pts[-1], -ts[-1]) - END_CLEAR if k == len(legs) - 1 else d + over[k]
        nlo = lo + ZONE_ROOM if k == 0 else over[k - 1] + ZONE_ROOM
        nhi = hi - ZONE_ROOM if k == len(legs) - 1 else d - over[k] - ZONE_ROOM
        lim.append((lo, hi))
        room.append((nlo - zlo, nhi - zhi))

    pinned = [[False, False] for _ in legs]                         # a leg's first / last node held at A / B

    def spots(k, n):
        if n == 0:
            return []
        a, b = room[k]
        even = [lens[k] * i / (n + 1) for i in range(1, n + 1)]
        if n == 1:
            x = a if pinned[k][0] else b if pinned[k][1] else even[0]
            return [min(max(x, a), b)]
        x0 = a if pinned[k][0] else min(max(even[0], a), b)
        x1 = b if pinned[k][1] else min(max(even[-1], a), b)
        if (x1 - x0) / (n - 1) < shortest - 1e-6:                   # even spacing is too tight: use the room
            x0, x1 = a, b
        return [x0 + (x1 - x0) * i / (n - 1) for i in range(n)]

    def fits(k, n):
        a, b = room[k]
        if n == 0:
            return True
        if b < a - 1e-6:
            return False
        s = spots(k, n)
        return all(q - p >= shortest - 1e-6 for p, q in zip(s, s[1:]))

    def layout(counts):
        out, where = [], []
        for k, n in enumerate(counts):
            for s in spots(k, n):
                out.append(make_node(pts[k] + ts[k] * s, ts[k], len(out) + 1))
                where.append((k, s))
        return out, where

    counts = [0] * len(legs)
    while True:
        nodes, where = layout(counts)
        stops = [pts[0]] + [x for nd in nodes for x in (nd[2], nd[3])] + [pts[-1]]
        cables = [(stops[i + 1] - stops[i]).length for i in range(0, len(stops), 2)]
        worst = max(range(len(cables)), key=lambda i: cables[i])
        if cables[worst] <= max_len + 1e-5:
            break
        first = where[worst - 1][0] if worst > 0 else 0
        last = where[worst][0] if worst < len(where) else len(legs) - 1
        loose = []                                                  # a cable across a bend: nodes to the limits first
        if first != last:
            if counts[first] and not pinned[first][1]:
                loose.append((first, 1))
            if counts[last] and not pinned[last][0]:
                loose.append((last, 0))
        if loose:
            for k, side in loose:
                pinned[k][side] = True
            continue
        options = [k for k in range(first, last + 1) if fits(k, counts[k] + 1)]
        if not options or sum(counts) >= 500:
            raise ValueError("With the casing, a cable would be %.1f m (Length %.1f m): nodes need %.1f m behind and "
                             "%.1f m ahead of their sockets, clear of bends and end teleporters. Raise the Length or "
                             "move the points apart" % (cables[worst], max_len, -zlo + ZONE_ROOM, zhi + ZONE_ROOM))
        counts[max(options, key=lambda k: lens[k] / (counts[k] + 1))] += 1

    frames = node_frames(nodes, sock)
    pieces, cover = [], [[] for _ in legs]
    for i, ((k, s), f) in enumerate(zip(where, frames), 1):
        base = s - height                                           # node-frame z = 0 along the leg
        got = template.placed(f, i, "node %d" % i, clip=(lim[k][0] - base, lim[k][1] - base))
        pieces += got
        for p in got:
            zs = [(p.m @ Vector(c) - pts[k]).dot(ts[k]) for c in _corners(p)]
            cover[k].append((min(zs), max(zs)))
    zc, zh = template.zone
    zones = [(f, zc, zh, i) for i, f in enumerate(frames, 1)]
    if continuous and nodes:
        pieces += _fills(template, pts, ts, lim, cover, where, frames, zones, make_node, sock, pieces)
    check_run(pieces, zones)
    return nodes, pieces


def _corners(p):
    return [Vector((x, y, z)) for x in (p.lo[0], p.hi[0]) for y in (p.lo[1], p.hi[1]) for z in (p.lo[2], p.hi[2])]


def _fills(template, pts, ts, lim, cover, where, frames, zones, make_node, sock, placed):
    """Continuous: whole casing copies, scaled along the line, in every gap from the first node's casing to the last
    one's. A fill piece that would cross a zone is left out."""
    first_leg, last_leg = where[0][0], where[-1][0]
    out = []
    for k in range(first_leg, last_leg + 1):
        r0 = min(c[0] for c in cover[k]) if k == first_leg else lim[k][0]
        r1 = max(c[1] for c in cover[k]) if k == last_leg else lim[k][1]
        gaps, at = [], r0
        for a, b in sorted(cover[k]):
            if a > at + 0.05:
                gaps.append((at, min(a, r1)))
            at = max(at, b)
        if at < r1 - 0.05:
            gaps.append((at, r1))
        here = [i for i, (kk, _s) in enumerate(where) if kk == k]
        for g0, g1 in gaps:
            before = [i for i in here if where[i][1] <= g0] or here
            if before:
                turn = frames[before[-1]].to_3x3()
            else:
                nd = make_node(pts[k], ts[k], 1)
                turn = node_frame(nd[0], nd[1], sock).to_3x3()                # a level node on this leg
            x0, x1 = max(lim[k][0], g0 - template.overlap), min(lim[k][1], g1 + template.overlap)
            size, ov = x1 - x0, template.overlap
            m = max(1, math.ceil((size - ov) / max(template.length - ov, 1e-3) - 1e-9))
            f = (size + (m - 1) * ov) / (m * template.length)
            for j in range(m):
                start = x0 + j * (f * template.length - ov)
                frame = Matrix.Translation(pts[k] + ts[k] * (start - f * template.zmin)) @ turn.to_4x4()
                for p in template.placed(frame, None, "fill on leg %d" % (k + 1), along=(f, 0.0)):
                    near = [q for q in placed + out if (q.sphere()[0] - p.sphere()[0]).length <
                            q.sphere()[1] + p.sphere()[1]]
                    mark_joined(near + [p])
                    if not any(crossing(p, fr, zc, zh) for fr, zc, zh, _n in zones):
                        out.append(p)
    return out


# ---------------------------------------------------------------- making them

def copy_piece(src, name, matrix):
    n = src.copy()
    n.animation_data_clear()
    for con in list(n.constraints):
        n.constraints.remove(con)
    n.parent = None
    n["zk_casing"] = True
    n.name = name
    for col in (list(src.users_collection) or [bpy.context.scene.collection]):
        col.objects.link(n)
    n.matrix_world = matrix
    return n


def make_pieces(pieces, empties):
    """Make the planned pieces. A node's pieces are parented to its empty (empties[node - 1]) so the casing moves with
    the node; fills stand alone. Returns the objects."""
    made = []
    for p in pieces:
        ob = copy_piece(p.src, "%s_CASE" % p.src.name.split(".")[0], p.m)
        e = empties[p.node - 1] if p.node and p.node <= len(empties) else None
        if e is not None:
            mw = p.m.copy()
            ob.parent = e
            ob.matrix_parent_inverse = e.matrix_basis.inverted()
            ob.matrix_basis = mw
        made.append(ob)
    return made
