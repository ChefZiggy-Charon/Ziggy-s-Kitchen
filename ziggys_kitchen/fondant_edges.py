"""Fondant: courses of parts along the target's open edges (2026-12-22, user: turn the parts near an
area's edge to follow it instead of stair stepping).

The planner's rows run one way across a UV island, so parts stepped along every edge at an angle to
them. Here the open edge is read as straight runs (straight_runs), and along each run that the rows
don't follow anyway a strip one part wide is cut off the island (Trimmed). The strip becomes a row
of its own, parallel to the edge; the ordinary rows fill what is left and end over the strip, where
their steps don't show. At a corner the longer run goes through and the shorter one butts against it.

Only the target's open edges count, not its creases and not the seams of its UV map. A ragged edge
has no straight runs and is covered as before.

Cut (the same day, for the redo) keeps only the surface that still needs parts: a spot, or what the
parts that stay put don't hide.

Numpy only; it runs inside the live replan: no handlers, timers or key maps.
"""

from dataclasses import dataclass
from math import atan2, hypot, tan

import numpy as np

from .fondant_uv import _components

STRAIGHT = 0.06              # an edge that wanders less than this share of the part's smaller side
#                              off a line is straight
SHORTEST = 0.3               # share of the part's long side below which a run is left to the rows
TINY = 1e-9


@dataclass(frozen=True)
class Run:
    """A straight piece of an island's open edge on its map (m), the surface to its left."""
    start: tuple
    along: tuple
    length: float
    before: float            # how much the edge turns to the left at its start (radians; less than
    after: float             # 0: to the right, a notch) and at its end; 0 where it ends
    bulge: float = 0.0       # how far the edge wanders out past the line (m)

    @property
    def angle(self):
        return atan2(self.along[1], self.along[0])

    def place(self, points):
        """(along the run, inward from it) of points on the map."""
        offset = np.asarray(points) - self.start
        x, y = self.along
        return offset[..., 0] * x + offset[..., 1] * y, offset[..., 1] * x - offset[..., 0] * y


# ------------------------------------------------------------------ the open edge as straight runs
def open_sides(mesh):
    """(triangle, side) of every triangle side no other triangle shares. Side k: corner k to k + 1."""
    sides = np.sort(mesh.T[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
    _, index, count = np.unique(sides[:, 0] * len(mesh.V) + sides[:, 1], return_index=True,
                                return_counts=True)
    found = index[count == 1]
    found = found[sides[found, 0] != sides[found, 1]]
    return found // 3, found % 3


def _chains(start, end):
    """Segments joined end to start: a list of (points, closed)."""
    step = 1e-7 * max(1.0, float(np.abs(start).max(initial=0.0)))
    nodes = np.unique(np.round(np.concatenate([start, end]) / step).astype(np.int64), axis=0,
                      return_inverse=True)[1].ravel()
    first, last = nodes[:len(start)].tolist(), nodes[len(start):].tolist()
    leaving = {}
    for k, node in enumerate(first):
        leaving.setdefault(node, []).append(k)
    reached = set(last)
    result, used = [], np.zeros(len(start), bool)
    # chains that begin somewhere first, then the closed ones
    for k in sorted(range(len(start)), key=lambda k: first[k] in reached):
        if used[k]:
            continue
        chain = []
        while k is not None:
            used[k] = True
            chain.append(k)
            k = next((n for n in leaving.get(last[k], ()) if not used[n]), None)
        points = np.concatenate([start[chain], end[chain[-1:]]])
        result.append((points, last[chain[-1]] == first[chain[0]]))
    return result


def _straighten(points, closed, slack):
    """The corners that keep every point within `slack` of the lines between them, and how far out
    (to the right) the points of each line reach."""
    if closed:                                     # begin at the sharpest corner
        ring = points[:-1]
        step = np.diff(points, axis=0)
        step = step / np.maximum(np.hypot(*step.T), 1e-30)[:, None]
        straight = (step * np.roll(step, 1, axis=0)).sum(1)
        points = np.roll(ring, -int(np.argmin(straight)), axis=0)
        points = np.concatenate([points, points[:1]])
    keep, todo = {0, len(points) - 1}, [(0, len(points) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        offset, line = points[a + 1:b] - points[a], points[b] - points[a]
        size = hypot(*line)
        away = (np.abs(offset[:, 0] * line[1] - offset[:, 1] * line[0]) / size if size > TINY
                else np.hypot(*offset.T))
        far = int(np.argmax(away))
        if away[far] > slack:
            middle = a + 1 + far
            keep.add(middle)
            todo += [(a, middle), (middle, b)]
    keep = sorted(keep)
    bulge = []
    for a, b in zip(keep[:-1], keep[1:]):
        offset, line = points[a:b + 1] - points[a], points[b] - points[a]
        out = (offset[:, 1] * line[0] - offset[:, 0] * line[1]) / max(hypot(*line), TINY)
        bulge.append(max(0.0, -float(out.min())))
    return points[keep], np.array(bulge)


def _turn(a, b):
    """How much b turns to the left of a (radians)."""
    return atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1])


def _past_notch(turn):
    """How far a strip goes on past a notch, as a share of its width: to where it meets the next."""
    return min(1.0, tan(min(max(-turn, 0.0), 1.6) / 2))


def straight_runs(mesh, islands, plate):
    """The straight runs of every island's open edge, the longest first: {island number: [Run]}."""
    tri, side = open_sides(mesh)
    owner = np.full(len(mesh.T), -1)
    place = np.zeros(len(mesh.T), np.int64)
    for number, island in enumerate(islands):
        owner[island["tris"]] = number
        place[island["tris"]] = np.arange(len(island["tris"]))
    result = {}
    for number in np.unique(owner[tri]).tolist():
        if number < 0:
            continue
        mine = owner[tri] == number
        corners, k = islands[number]["xy"][place[tri[mine]]], side[mine]
        row = np.arange(len(k))
        a, b, c = corners[row, k], corners[row, (k + 1) % 3], corners[row, (k + 2) % 3]
        left = ((b - a) * (c - a)[:, ::-1] * (1, -1)).sum(1) >= 0
        a, b = np.where(left[:, None], a, b), np.where(left[:, None], b, a)
        runs = []
        for points, closed in _chains(a, b):
            corner, bulge = _straighten(points, closed, STRAIGHT * plate.smaller)
            line = np.diff(corner, axis=0)
            size = np.hypot(*line.T)
            real = size > TINY
            corner, line, size, bulge = corner[:-1][real], line[real], size[real], bulge[real]
            line = line / size[:, None]
            count = len(size)
            for i in np.flatnonzero(size >= SHORTEST * plate.longer).tolist():
                before = _turn(line[i - 1], line[i]) if closed or i else 0.0
                after = _turn(line[i], line[(i + 1) % count]) if closed or i < count - 1 else 0.0
                runs.append(Run(tuple(corner[i].tolist()), tuple(line[i].tolist()), float(size[i]),
                                before, after, float(bulge[i])))
        if runs:
            result[number] = sorted(runs, key=lambda run: -run.length)
    return result


# ------------------------------------------------------------------ cutting the strips off
def _slice(weight, parent, value):
    """Cut triangles along value == 0. weight: (m, 3, 3) corners as shares of the corners of their
    parent triangle; value: (m, 3) at the corners. Returns (weight, parent) of what lies on the
    positive side and of the rest."""
    over = value > TINY
    under = value < -TINY
    mixed = over.any(1) & under.any(1)
    whole = over.any(1) & ~mixed
    rest = ~over.any(1)
    w, p, v = weight[mixed], parent[mixed], value[mixed]
    row = np.arange(len(p))
    lone_over = (v > 0).sum(1) == 1                # the corner that is alone on its side comes first
    lone = np.where(lone_over, np.argmax(v, 1), np.argmin(v, 1))
    order = (lone[:, None] + [0, 1, 2]) % 3
    w, v = w[row[:, None], order], v[row[:, None], order]
    t = np.clip(v[:, :1] / (v[:, :1] - v[:, 1:]), 0, 1)
    near = w[:, :1] + (w[:, 1:] - w[:, :1]) * t[..., None]
    tip = np.stack([w[:, 0], near[:, 0], near[:, 1]], 1)
    base = np.concatenate([np.stack([near[:, 0], w[:, 1], w[:, 2]], 1),
                           np.stack([near[:, 0], w[:, 2], near[:, 1]], 1)])
    twice = np.r_[lone_over, lone_over]
    pp = np.r_[p, p]
    return ((np.concatenate([weight[whole], tip[lone_over], base[~twice]]),
             np.r_[parent[whole], p[lone_over], pp[~twice]]),
            (np.concatenate([weight[rest], tip[~lone_over], base[twice]]),
             np.r_[parent[rest], p[~lone_over], pp[twice]]))


class _Pieces:
    """What is left of one UV island after cutting, as islands. It stands in for both the mesh and its
    samples where a _Layout is made: the samples keep their numbers, the triangles are the pieces."""

    def _assemble(self, mesh, samples, number, weight, parent, piece, count, mine, region):
        """weight: (m, 3, 3) the pieces' corners as shares of the corners of their parent triangle;
        parent: its place in the island; piece: the new island of each (count of them); mine: the
        island's samples; region: the new island of each, -1: none."""
        island = samples.islands[number]
        tris, xy = island["tris"], island["xy"]
        P = mesh.V[mesh.T[tris[parent]]]
        corners = np.einsum("mij,mjk->mik", weight, P)
        cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        area = np.sqrt((cross ** 2).sum(1)) / 2
        real = area > 1e-14
        weight, parent, piece, corners, self.a3 = (
            values[real] for values in (weight, parent, piece, corners, area))
        whole = tris[parent]
        self.V, self.T = corners.reshape(-1, 3), np.arange(3 * len(parent)).reshape(-1, 3)
        self.n, self.Pu, self.Pv = mesh.n[whole], mesh.Pu[whole], mesh.Pv[whole]
        self.Nu, self.Nv = mesh.Nu[whole], mesh.Nv[whole]
        flat = np.einsum("mij,mjk->mik", weight, xy[parent])
        self.islands = [dict(island, tris=np.flatnonzero(piece == k), xy=flat[piece == k],
                             of=island.get("of", number)) for k in range(count)]
        # The samples: each on a piece of its own triangle, in its own new island where there is one.
        # (Its triangle on the target: when what is cut has been cut before, a sample there is on any
        # piece of that triangle, not always on the one it lies in.)
        root = getattr(mesh, "root", None)
        root = np.arange(len(mesh.T)) if root is None else root
        self.root = root[whole]
        self.cell, self.xy, self.area = samples.cell, samples.xy, samples.area
        self.tri = np.zeros(len(samples.tri), np.int64)
        self.island = np.full(len(samples.island), -1)
        mine, region = mine[region >= 0], region[region >= 0]
        if not len(piece) or not len(mine):
            return
        key = self.root * count + piece
        order = np.argsort(key, kind="stable")
        key = key[order]
        own = root[samples.tri[mine]]
        at = np.searchsorted(key, own * count + region)
        exact = at < len(key)
        exact[exact] = key[at[exact]] == (own * count + region)[exact]
        at = np.where(exact, at, np.minimum(np.searchsorted(key, own * count), len(key) - 1))
        self.tri[mine] = order[at]
        self.island[mine] = piece[order[at]]


class Trimmed(_Pieces):
    """One UV island cut into strips along some runs of its edge and the rest (the last island)."""

    def __init__(self, mesh, samples, number, strips):
        """strips: (run, width in m) in the order they are cut; the first ones go through."""
        island = samples.islands[number]
        tris, xy = island["tris"], island["xy"]
        weight, parent = np.broadcast_to(np.eye(3), (len(tris), 3, 3)), np.arange(len(tris))
        mine = np.flatnonzero(samples.island == number)
        region = np.full(len(mine), len(strips))
        pieces, self.ends = [], []
        for k, (run, width) in enumerate(strips):
            # Past a notch the strip goes on to where it meets the next run's.
            start, end = -width * _past_notch(run.before), run.length + width * _past_notch(run.after)
            self.ends.append((start, end))
            low, high = -run.bulge, width - run.bulge
            x, y = run.place(samples.xy[mine])
            taken = []
            for left, right, bottom in ((0.0, run.length, low - TINY), (start, 0.0, 0.0),
                                        (run.length, end, 0.0)):
                if right - left < TINY:
                    continue
                inside, rest = (weight, parent), []
                for side in (lambda x, y: high - y, lambda x, y: y - bottom,
                             lambda x, y: x - left, lambda x, y: right - x):
                    corners = np.einsum("mij,mjk->mik", inside[0], xy[inside[1]])
                    inside, outside = _slice(*inside, side(*run.place(corners)))
                    rest.append(outside)
                taken.append(inside)
                weight, parent = (np.concatenate(column) for column in zip(*rest))
                region[(region == len(strips)) & (y <= high) & (y >= bottom) & (x >= left)
                       & (x <= right)] = k
            pieces.append(tuple(np.concatenate(column) for column in zip(*taken)))
        pieces.append((weight, parent))
        weight, parent = (np.concatenate(column) for column in zip(*pieces))
        piece = np.repeat(np.arange(len(pieces)), [len(p) for _w, p in pieces])
        self._assemble(mesh, samples, number, weight, parent, piece, len(pieces), mine, region)


class Cut(_Pieces):
    """One UV island cut down to the surface that still needs parts (fondant_surface._Left), each piece
    that touches no other an island of its own. Stands in for the mesh and its samples as Trimmed
    does. The surface is cut along the tiles of the sample raster, finer where a tile is hidden in
    part (open_tiles: fondant_surface's)."""

    def __init__(self, mesh, samples, number, left, open_tiles):
        cell, xy = samples.cell, samples.islands[number]["xy"]
        fine = left.open.shape[1]
        mine = np.flatnonzero(samples.island == number)
        at = np.floor(samples.xy[mine] / cell).astype(np.int64)
        low = at.min(0) - 2
        at = at - low
        wide = int(at[:, 1].max()) + 3
        wanted = left.need[mine]
        key = at[:, 0] * wide + at[:, 1]
        # The surface's own edge: tiles whose middle lies just past it go with a wanted one beside them.
        around = np.array([(i, j) for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j])
        beside = (at[wanted][:, None] + around).reshape(-1, 2)
        source = np.repeat(np.flatnonzero(wanted), len(around))
        step = np.tile(around, (int(wanted.sum()), 1))
        edge = beside[:, 0] * wide + beside[:, 1]
        edge, first = np.unique(edge, return_index=True)
        new = ~np.isin(edge, key)
        edge, first = edge[new], first[new]
        source, step = mine[source[first]], step[first]
        u, v = samples.axes[source, 0], samples.axes[source, 1]
        corner = samples.pos[source] + u * (step[:, :1] - 0.5) + v * (step[:, 1:] - 0.5)
        tiles = np.concatenate([key[wanted], edge])
        parts = np.ones((len(tiles), fine, fine), bool)
        slot = np.minimum(np.searchsorted(left.rim, mine[wanted]), max(len(left.rim) - 1, 0))
        if len(left.rim):
            partly = left.rim[slot] == mine[wanted]
            parts[:len(slot)][partly] = left.open[slot[partly]]
        if len(edge):
            parts[len(slot):] = open_tiles(corner, u, v, samples.nrm[source], left.hide)
        keep = parts.any((1, 2))
        tiles, parts = tiles[keep], parts[keep]
        order = np.argsort(tiles)
        tiles, parts = tiles[order], parts[order]
        i, j = tiles // wide, tiles % wide
        pairs = [np.empty((0, 2), np.int64)]
        for di, dj in ((1, -1), (1, 0), (1, 1), (0, 1)):
            other = (i + di) * wide + j + dj
            slot = np.minimum(np.searchsorted(tiles, other), len(tiles) - 1)
            touch = tiles[slot] == other
            pairs.append(np.stack([np.flatnonzero(touch), slot[touch]], 1))
        label = np.unique(_components(len(tiles), np.concatenate(pairs)), return_inverse=True)[1]
        whole = parts.all((1, 2))
        k, a, b = np.nonzero(parts & ~whole[:, None, None])
        boxes = np.concatenate([
            _boxes(label[whole], i[whole], j[whole]) * (1, fine, fine, fine, fine),
            _boxes(label[k], i[k] * fine + a, j[k] * fine + b)])
        owner, bounds = boxes[:, 0], (boxes[:, 1:] / fine + np.repeat(low, 2)) * cell
        near = ((xy[None, ..., 0].min(2) < bounds[:, None, 1])
                & (xy[None, ..., 0].max(2) > bounds[:, None, 0])
                & (xy[None, ..., 1].min(2) < bounds[:, None, 3])
                & (xy[None, ..., 1].max(2) > bounds[:, None, 2]))
        box, tri = np.nonzero(near)
        weight, parent = np.broadcast_to(np.eye(3), (len(box), 3, 3)), np.arange(len(box))
        for axis, side, sign in ((0, 0, 1), (0, 1, -1), (1, 2, 1), (1, 3, -1)):
            value = np.einsum("mij,mj->mi", weight, xy[tri[parent]][..., axis])
            value = sign * (value - bounds[box[parent], side][:, None])
            (weight, parent), _outside = _slice(weight, parent, value)
        region = np.full(len(mine), -1)
        slot = np.minimum(np.searchsorted(tiles, key[wanted]), len(tiles) - 1)
        region[wanted] = label[slot]
        self._assemble(mesh, samples, number, weight, tri[parent], owner[box[parent]],
                       int(label.max()) + 1, mine, region)
        for island in self.islands:
            island["loop"] = False


def _boxes(label, i, j):
    """Tiles (i, j) of some groups as few boxes: runs along i, equal runs of the next j added on.
    (n, 5): the group, i from and to, j from and to."""
    if not len(i):
        return np.empty((0, 5), np.int64)
    order = np.lexsort((i, j, label))
    label, i, j = label[order], i[order], j[order]
    first = np.flatnonzero(np.r_[True, (np.diff(label) != 0) | (np.diff(j) != 0) | (np.diff(i) != 1)])
    last = np.r_[first[1:], len(i)] - 1
    made, growing = [], {}
    for run in zip(label[first].tolist(), i[first].tolist(), (i[last] + 1).tolist(), j[first].tolist()):
        box = growing.get(run[:3])
        if box is not None and box[4] == run[3]:
            box[4] += 1
        else:
            growing[run[:3]] = box = [*run, run[3] + 1]
            made.append(box)
    return np.array(made)


def clipped_runs(runs, xy, cell, plate):
    """The parts of these runs that pass the samples at xy (a Cut's island), as runs."""
    made = []
    for run in runs or ():
        x, y = run.place(xy)
        near = (x >= 0) & (x <= run.length) & (y <= 0.5 * plate.smaller) & (y >= -run.bulge - cell)
        if not near.any():
            continue
        start, end = max(0.0, float(x[near].min()) - cell / 2), min(run.length, float(x[near].max()) + cell / 2)
        if end - start < SHORTEST * plate.longer:
            continue
        made.append(Run((run.start[0] + run.along[0] * start, run.start[1] + run.along[1] * start),
                        run.along, end - start, run.before if start < cell else 0.0,
                        run.after if end > run.length - cell else 0.0, run.bulge))
    return sorted(made, key=lambda run: -run.length)
