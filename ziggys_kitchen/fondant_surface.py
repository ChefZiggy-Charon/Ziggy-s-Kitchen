"""Fondant's planner: one part per cell of the surface (cell fitting, 2026-12-22).

It replaces the planners that placed one part size on a grid and tested coverage along the PART's
normal (the user's test of phase C: gaps at bends while the panel said 0.2%). Here a cell is a
piece of the surface one flat part can hide, and its part is fitted to it:

1. The part's outer face is measured (outer_plate): the largest solid rectangle on its outward side.
2. Every UV island is cut into rows, and every row into cells. Cells are as large as the part, and
   smaller where the surface turns or curves away (_Layout). Of a few row directions, the one
   needing the fewest cells is kept (_choose_layout). With follow, a course of parts is laid along
   every straight run of the open edge the rows would step along (_along_edges, fondant_edges.py),
   the part's long side along the edge.
3. The surface is clipped to each cell exactly; a plane is raised just over it, the cell is
   projected onto the plane along the surface's OWN normals, and one part is scaled (uniformly)
   and centered to cover that (_fit). So the outer faces are flush with the surface, and
   neighbors meet at bends.
4. Cells whose part comes out too large, too far off the surface or mostly past an edge are cut
   again (_recut).
5. Parts grow to overlap their neighbors by Overlap where the surface is flat enough (_grow),
   slide off open edges (_slide), and parts whose cell the others hide are dropped (_prune).
6. With Overhang below 100%, no part hangs past the target's open edge by more than that share of
   its footprint (_Edge): its cell is cut smaller first, then the part is pulled in, and what it can
   no longer hide stays open and is reported. At 100% this step does nothing.

A redo (2026-12-22) plans around parts that are there already (Faces): cover stays put and counts, so
only the surface it doesn't hide is laid out (_left_over, fondant_edges.Cut); with only, just a spot
of the surface; what leave would hide stays open.

What is reported as uncovered is measured, not assumed: samples of the surface whose own normal
meets no part's outer face.

Speed (overhead rule): pure numpy, run inside the live replan only; no handlers, timers or key
maps. 0.1 to 0.3 s on a patch of about 100 parts, 1.5 s at about 800; with courses up to twice that.
"""

from dataclasses import dataclass, replace
from math import ceil, cos, hypot, pi, radians, sin

import numpy as np

from . import fondant_edges
from . import fondant_uv as uv
from .fondant import Anchor, Coverage, SurfaceSample

STANDOFF = 0.11              # a cell may curve away from its part by this share of the smaller side
STANDOFF_MOST = 1.4          # ... times this before it is cut again (and reported if it can't be)
TURN = radians(22.5)         # most the surface may turn within one cell
SMALLEST_CELL = 0.35         # share of the full part below which cells are not cut for the curve
SMALLEST_PART = 0.12         # share of the full part below which nothing is placed smaller
LIFT = 0.004                 # m: outer faces lie this far over the surface
CLEAR = 0.0005               # m: a face closer than this over the surface doesn't hide it
SURE = 0.003                 # m: ... and this far over it, it hides the surface around it too
MARGIN = 1.004               # parts are this much larger than their cell
OVERSIZE = 1.02              # a part may come out this much larger than Scale before it is cut ...
OVERSIZE_REDO = 1.035        # ... in a redo: one part has to fit in the place of one a little larger
MAX_OVERHANG = 0.35          # share of a part past the surface's edge before its cell is cut again
ROUNDS = 3                   # times a cell may be cut again
MAX_PARTS = 3000
IN_LINE = 0.03               # rows that step less than this share of the smaller side follow an edge
CORNER = radians(30)         # an edge that turns less than this goes on round a curve
COSTLY = 1.5                 # courses that take this many times the parts are not worth it
OVER = 0.004                 # share of the smaller side by which parts still reach over their edge
COURSE = 0.985               # share of the part's width a course along an edge takes
RASTER = 64                  # outer_plate's height map
RIM = 0.03                   # share of the part's thickness an edge bevel may lie lower
KEEP = 0.7                   # the outer face is the highest level with this much of the best area
SAMPLES = 8                  # samples across the smaller side of a part
TILE = 24                    # _Edge looks at a part's footprint in TILE x TILE places
TINY = 1e-9


# ------------------------------------------------------------------ the part
@dataclass(frozen=True)
class Plate:
    """The flat outer face of a part at full size, in the frame (along, across, outward)."""
    length: float            # along
    width: float             # across
    center: tuple            # of the outer face, in the frame of the points it was measured from
    low: tuple               # the footprint's low corner, seen from that center
    size: tuple              # the footprint's length and width
    solid: object = None     # where the face reaches past that rectangle (round parts): the
                             # footprint cells it fills, (RASTER, RASTER) bool [across, along]

    @property
    def fill(self):
        return self.length * self.width / (self.size[0] * self.size[1])

    @property
    def flat(self):          # share of the footprint that is the outer face
        return self.fill if self.solid is None else float(np.mean(self.solid))

    @property
    def smaller(self):
        return min(self.length, self.width)

    @property
    def longer(self):
        return max(self.length, self.width)

    @property
    def upright(self):       # is the width the long side? (the Outward Axis decides, not the shape)
        return self.width > self.length

    @property
    def radius(self):        # from the face's center to the footprint's farthest corner
        far = [max(-low, low + size) for low, size in zip(self.low, self.size)]
        return hypot(*far)

    def scaled(self, factor):
        return replace(self, length=self.length * factor, width=self.width * factor,
                       center=tuple(v * factor for v in self.center),
                       low=tuple(v * factor for v in self.low),
                       size=tuple(v * factor for v in self.size))

    def holds(self, x, y, size, margin=0.0):
        """Are these places (m from the face's center) on the face of a part of this size, at
        least `margin` in from its edge?"""
        x, y = x + np.copysign(margin, x), y + np.copysign(margin, y)
        inside = (np.abs(x) <= self.length / 2 * size) & (np.abs(y) <= self.width / 2 * size)
        if self.solid is not None:
            i = np.floor((x / size - self.low[0]) / self.size[0] * RASTER).astype(np.int64)
            j = np.floor((y / size - self.low[1]) / self.size[1] * RASTER).astype(np.int64)
            on = (i >= 0) & (j >= 0) & (i < RASTER) & (j < RASTER)
            inside[on] |= self.solid[j[on], i[on]]
        return inside


def _largest_rectangle(solid):
    """(cells, i0, i1, j0, j1) of the largest all-True rectangle of a raster [j, i]."""
    best = (0, 0, 0, 0, 0)
    tall = np.zeros(solid.shape[1], np.int64)
    for j, row in enumerate(solid):
        tall = np.where(row, tall + 1, 0)
        open_ = []                                 # (start, height) of rectangles still growing
        for i, height in enumerate([*tall.tolist(), 0]):
            start = i
            while open_ and open_[-1][1] >= height:
                start, h = open_.pop()
                if h * (i - start) > best[0]:
                    best = (h * (i - start), start, i, j - h + 1, j + 1)
            open_.append((start, height))
    return best


def outer_plate(points, triangles):
    """The part's outer face: the largest solid rectangle of its outward side, from a height map.
    points: (n, 3) along, across, outward; triangles: (m, 3) indices. Works for any outline."""
    low, high = points.min(0), points.max(0)
    size, step = (high - low)[:2], (high - low)[:2] / RASTER
    corners = points[triangles]
    height = np.full((RASTER, RASTER), -np.inf)
    for start in range(0, len(corners), 500):
        P = corners[start:start + 500]
        i, j, k, s, t = uv.lattice_hits(P[:, :, :2], step[0], step[1], low[:2])
        z = P[k, 0, 2] * (1 - s - t) + P[k, 1, 2] * s + P[k, 2, 2] * t
        np.maximum.at(height, (j, i), z)
    if not np.isfinite(height).any():
        raise ValueError("The source has no surface on the chosen Outward Axis")
    slack = RIM * min(high[2] - low[2], size.min() / 4)
    found = []
    levels = np.quantile(height[np.isfinite(height)], np.linspace(0, 1, 24))
    for level in np.unique(np.round(levels, 4))[::-1]:
        found.append((level, _largest_rectangle(height >= level - slack)))
    most = max(rectangle[0] for _level, rectangle in found)
    _cells, i0, i1, j0, j1 = next(r for _level, r in found if r[0] >= KEEP * most)
    face = float(height[j0:j1, i0:i1].min())       # nothing inside the rectangle is lower
    x0, x1 = low[0] + (i0 + 0.25) * step[0], low[0] + (i1 - 0.25) * step[0]
    y0, y1 = low[1] + (j0 + 0.25) * step[1], low[1] + (j1 - 0.25) * step[1]
    center = (float(x0 + x1) / 2, float(y0 + y1) / 2, face)
    level = np.pad(height >= face - slack, 1)      # a cell counts when its neighbors are solid too
    solid = np.logical_and.reduce([np.roll(level, (dj, di), (0, 1)) for dj in (-1, 0, 1)
                                   for di in (-1, 0, 1)])[1:-1, 1:-1]
    beyond = solid.copy()
    beyond[j0:j1, i0:i1] = False
    if beyond.sum() < 0.02 * (j1 - j0) * (i1 - i0):
        solid = None                               # the rectangle is the whole face
    return Plate(float(x1 - x0), float(y1 - y0), center,
                 (float(low[0] - center[0]), float(low[1] - center[1])),
                 (float(size[0]), float(size[1])), solid)


@dataclass(frozen=True)
class Faces:
    """The outer faces of parts that are placed already."""
    plate: Plate             # of one of them, at size 1
    parts: dict              # center, along, across, normal: (n, 3); size: (n,)

    def grown(self, factor):
        return replace(self, parts=dict(self.parts, size=self.parts["size"] * factor))


# ------------------------------------------------------------------ helpers
def _dot(a, b):
    return np.einsum("...i,...i->...", a, b)


def _norm(v):
    return np.sqrt(_dot(v, v))


def _unit(v):
    return v / np.maximum(_norm(v), 1e-12)[..., None]


def _ranges(counts):
    """0 .. count-1 for every count, joined."""
    return np.arange(counts.sum()) - np.repeat(np.cumsum(counts) - counts, counts)


# ------------------------------------------------------------------ rows and cells
@dataclass
class _Strip:
    """The cells of one row, with the surface clipped to them."""
    count: int
    points: object           # every corner of every clipped triangle (3D) ...
    cell: object             # ... its cell ...
    tri: object              # ... and its triangle (index in the layout)
    sample: object           # samples (index in the layout's) ...
    sample_cell: object      # ... and their cell
    box: object              # (count, 4): across low, high, along low, high


def _steps(mesh, tris, scale, angle, crosswise, plate):
    """Rows at this angle on these triangles: per meter of map, along and across the rows, the step
    on the surface (two arrays) and how far the surface turns (2, n); and how many parts it takes
    without any overlap (2, n), by their size or by how far the surface turns."""
    c, s, (sx, sy) = cos(angle), sin(angle), scale
    pu, pv, nu, nv = mesh.Pu[tris] / sx, mesh.Pv[tris] / sy, mesh.Nu[tris] / sx, mesh.Nv[tris] / sy
    along, across = c * pu + s * pv, c * pv - s * pu
    stretch = np.maximum([_norm(along), _norm(across)], 1e-9)
    turn = np.array([_norm(c * nu + s * nv), _norm(c * nv - s * nu)])
    span = np.array([(plate.length, plate.width), (plate.width, plate.length)][crosswise])[:, None]
    # the largest flat part that stays within STANDOFF here (it stands off by turn x span / 8)
    bend = np.maximum(turn / stretch * span ** 2, 1e-9)
    largest = np.clip((8 * STANDOFF * plate.smaller / bend).min(0), SMALLEST_CELL, 1.0)

    def rate(overlap):       # parts per meter of map
        by_size = stretch / (span * (1 - overlap) * largest)
        return np.minimum(np.maximum(by_size, turn / TURN), stretch / (span * SMALLEST_CELL))
    return along, across, stretch, rate


class _Layout:
    """One UV island laid out in rows at one angle. crosswise: the parts' long side runs across
    the rows. Places on the map are (along, across) the rows, in meters."""

    def __init__(self, mesh, samples, number, angle, crosswise, plate, overlap):
        island = samples.islands[number]
        tris = island["tris"]
        self.number, self.angle, self.crosswise = island.get("of", number), angle, crosswise
        corners = uv.turned(island["xy"], angle)
        self.corners, self.low, self.high = corners, corners.min(1), corners.max(1)
        self.points, self.normals = mesh.V[mesh.T[tris]], mesh.n[tris]
        self.along, self.across, stretch, rate = _steps(mesh, tris, island["scale"], angle, crosswise,
                                                        plate)
        self.need, self.wish = rate(0.0), rate(overlap)
        self.finer = [1.0, 1.0]
        self.course = False                        # a strip along the open edge (_along_edges)
        self.edges = ()                            # open edges along or across the rows (hold_to)
        self.gap = 0.3 * plate.smaller             # a wider hole in the surface breaks a row
        self.cell = samples.cell
        self.index = np.flatnonzero(samples.island == number)
        local = np.full(len(mesh.T), -1)
        local[tris] = np.arange(len(tris))
        self.sample_tri = local[samples.tri[self.index]]
        self.sample_at = uv.turned(samples.xy[self.index], angle)
        self.sample_area = samples.area[self.index]
        self.estimate = float((mesh.a3[tris] * (self.need / stretch).prod(0)).sum())

    def hold_to(self, runs, ends=None):
        """The parts next to these runs of the open edge, all along or across the rows, have to end
        on it. ends: for a course, from where to where along the row its strip goes."""
        made = []
        for run in runs:
            x, y = uv.turned(np.array(run.start), self.angle)
            way = round((run.angle - self.angle) / (pi / 2)) % 4       # the surface lies to its left
            axis, side = ((1, 0), (0, 1), (1, 1), (0, 0))[way]
            line, begin = (y, x) if axis else (x, y)
            far = begin + run.length * (1 if way < 2 else -1)
            made.append((axis, side, line + run.bulge * (1 if side else -1),
                         min(begin, far), max(begin, far)))
            if ends is not None:
                made += [(0, 0, x + ends[0], -np.inf, np.inf), (0, 1, x + ends[1], -np.inf, np.inf)]
        self.edges = tuple(made)

    def room(self, box):
        """How far the parts of these cells may reach past them before they hang over such an edge:
        (n, 2, 2) meters, along and across the rows, at their low and their high side."""
        room = np.full((len(box), 2, 2), np.inf)
        for axis, side, line, begin, far in self.edges:
            low, high = box[:, [2, 0][axis]], box[:, [3, 1][axis]]
            other = box[:, [0, 2][axis]], box[:, [1, 3][axis]]
            slack = 1e-6 * (1 + abs(line))
            beside = (other[0] < far - slack) & (other[1] > begin + slack)
            gap = line - high if side else low - line
            beside &= (line > (low + high) / 2) if side else (line < (low + high) / 2)
            room[beside, axis, side] = np.minimum(room[beside, axis, side], np.maximum(gap[beside], 0))
        return room

    def _cuts(self, axis, chosen, low, high, finer=1.0, least=1):
        """Cut low..high into pieces that each take the same share of a part, judged at the chosen
        samples: as many as parts that just meet need, or the nearest whole count to Overlap."""
        count = max(1, ceil((high - low) / self.cell - 1e-6))
        step = (high - low) / count
        at, area = self.sample_at[chosen, axis], self.sample_area[chosen]
        tri = self.sample_tri[chosen]
        if not len(at):
            return np.linspace(low, high, least + 1)
        slot = np.clip(((at - low) / step).astype(np.int64), 0, count - 1)
        filled = np.bincount(slot, area, count)

        def profile(rate):   # the power mean leans toward the tightest spot
            mean = (np.bincount(slot, area * rate[axis, tri] ** 4, count)
                    / np.maximum(filled, 1e-30)) ** 0.25
            known = np.flatnonzero(filled > 0)
            return np.interp(np.arange(count), known, mean[known])
        used = np.r_[0.0, np.cumsum(profile(self.need) * step)]
        pieces = max(least, 1, ceil(used[-1] * finer * 0.98 - 0.02),
                     int(profile(self.wish).sum() * step * finer + 0.5))
        cuts = np.interp(np.linspace(0, used[-1], pieces + 1), used, np.linspace(low, high, count + 1))
        cuts[0], cuts[-1] = low, high
        return cuts

    def rows(self):
        cuts = self._cuts(1, slice(None), self.low[:, 1].min(), self.high[:, 1].max(), self.finer[1])
        strips = [self.strip(low, high) for low, high in zip(cuts[:-1], cuts[1:])]
        return [strip for strip in strips if strip is not None]

    def _outline(self, tris, low, high):
        """The edges of every triangle's part inside the strip low..high: (row in tris, place
        along the strip at both ends, 3D point at both ends)."""
        corners, points = self.corners[tris], self.points[tris]
        start, end = corners, np.roll(corners, -1, axis=1)
        P0, P1 = points, np.roll(points, -1, axis=1)
        rise = end[..., 1] - start[..., 1]
        level = np.abs(rise) < 1e-12
        safe = np.where(level, 1.0, rise)
        at_low, at_high = (low - start[..., 1]) / safe, (high - start[..., 1]) / safe
        inside = (start[..., 1] >= low - TINY) & (start[..., 1] <= high + TINY)
        t0 = np.where(level, 0.0, np.maximum(np.minimum(at_low, at_high), 0.0))
        t1 = np.where(level, np.where(inside, 1.0, -1.0), np.minimum(np.maximum(at_low, at_high), 1.0))
        run = end[..., 0] - start[..., 0]
        row, side = np.nonzero(t1 >= t0 - 1e-12)   # the triangle's own sides inside the strip
        a, b = t0[row, side], t1[row, side]
        move = (P1 - P0)[row, side]
        place, run_, P = start[row, side, 0], run[row, side], P0[row, side]
        made = [(row, place + run_ * a, place + run_ * b, P + move * a[:, None], P + move * b[:, None])]
        for t in (at_low, at_high):                # and the strip's two borders across it
            crossed = ~level & (t >= 0) & (t <= 1)
            place = np.where(crossed, start[..., 0] + run * t, np.nan)
            row = np.flatnonzero(crossed.sum(1) >= 2)
            if len(row):
                ends = np.nanargmin(place[row], 1), np.nanargmax(place[row], 1)
                made.append((row, *(place[row, e] for e in ends),
                             *(P0[row, e] + (P1 - P0)[row, e] * t[row, e][:, None] for e in ends)))
        return [np.concatenate(column) for column in zip(*made)]

    def strip(self, low, high, left=-np.inf, right=np.inf, least=1):
        """The surface between low..high (across) and left..right (along), cut into cells: at
        least `least` of them. None where there is no surface."""
        tris = np.flatnonzero((self.low[:, 1] < high - TINY) & (self.high[:, 1] > low + TINY)
                              & (self.low[:, 0] < right - TINY) & (self.high[:, 0] > left + TINY))
        if not len(tris):
            return None
        row, start, end, P0, P1 = self._outline(tris, low, high)
        first, last = np.full(len(tris), np.inf), np.full(len(tris), -np.inf)
        np.minimum.at(first, row, np.minimum(start, end))
        np.maximum.at(last, row, np.maximum(start, end))
        first, last = np.maximum(first, left), np.minimum(last, right)
        real = last > first + TINY
        if not real.any():
            return None
        order = np.argsort(first[real])            # stretches of surface without a wide hole
        first, last = first[real][order], np.maximum.accumulate(last[real][order])
        holes = np.flatnonzero(first[1:] > last[:-1] + self.gap)
        runs = list(zip(first[np.r_[0, holes + 1]], last[np.r_[holes, len(last) - 1]]))
        within = (self.sample_at[:, 1] >= low) & (self.sample_at[:, 1] <= high)
        cuts, numbers, box, count = [], [], [], 0
        for a, b in runs:
            chosen = np.flatnonzero(within & (self.sample_at[:, 0] >= a) & (self.sample_at[:, 0] <= b))
            made = self._cuts(0, chosen, a, b, self.finer[0], least if len(runs) == 1 else 1)
            pieces = len(made) - 1
            cuts.append(made)
            numbers.append(np.r_[np.arange(count, count + pieces), -1])     # -1: the hole after it
            box.append(np.stack([np.full(pieces, low), np.full(pieces, high), made[:-1], made[1:]], 1))
            count += pieces
        cuts, number = np.concatenate(cuts), np.concatenate(numbers)[:-1]
        # Cut every edge at the columns it crosses: the ends are the clipped surface's corners.
        near, far = np.minimum(start, end), np.maximum(start, end)
        lowest = np.clip(np.searchsorted(cuts, near + TINY, "right") - 1, 0, len(number) - 1)
        highest = np.maximum(lowest, np.clip(np.searchsorted(cuts, far - TINY, "left") - 1, 0,
                                             len(number) - 1))
        spans = highest - lowest + 1
        edge = np.repeat(np.arange(len(near)), spans)
        column = lowest[edge] + _ranges(spans)
        length = (end - start)[edge]
        upright = np.abs(length) < 1e-12
        safe = np.where(upright, 1.0, length)
        t0, t1 = (np.clip((np.clip(place, cuts[column], cuts[column + 1]) - start[edge]) / safe, 0, 1)
                  for place in (start[edge], end[edge]))
        t0, t1 = np.where(upright, 0.0, t0), np.where(upright, 1.0, t1)
        keep = (number[column] >= 0) & (np.maximum(near[edge], cuts[column])
                                        <= np.minimum(far[edge], cuts[column + 1]) + 1e-7)
        edge, column, t0, t1 = edge[keep], column[keep], t0[keep], t1[keep]
        move = P1[edge] - P0[edge]
        points = np.concatenate([P0[edge] + move * t0[:, None], P0[edge] + move * t1[:, None]])
        sample = np.flatnonzero(within & (self.sample_at[:, 0] >= left)
                                & (self.sample_at[:, 0] <= right))
        sample_cell = number[np.clip(np.searchsorted(cuts, self.sample_at[sample, 0], "right") - 1, 0,
                                     len(number) - 1)]
        return _Strip(count, points, np.tile(number[column], 2), np.tile(tris[row[edge]], 2),
                      sample[sample_cell >= 0], sample_cell[sample_cell >= 0], np.concatenate(box))


class _Cells:
    """Every cell of some rows, with the surface inside them. work: (layout, strip) pairs."""

    def __init__(self, work):
        first = np.cumsum([0] + [strip.count for _layout, strip in work])
        self.count = int(first[-1])

        def join(pick):
            return np.concatenate([pick(layout, strip) for layout, strip in work])
        self.row = np.repeat(np.arange(len(work)), np.diff(first))        # index in work
        self.box = join(lambda layout, strip: strip.box)
        self.crosswise = np.array([layout.crosswise for layout, _strip in work])[self.row]
        self.course = np.array([layout.course for layout, _strip in work])[self.row]
        self.room = join(lambda layout, strip: layout.room(strip.box))
        self.cell = np.concatenate([strip.cell + at for (_l, strip), at in zip(work, first)])
        self.points = join(lambda layout, strip: strip.points)
        self.normals = join(lambda layout, strip: layout.normals[strip.tri])
        self.along = join(lambda layout, strip: layout.along[strip.tri])
        self.across = join(lambda layout, strip: layout.across[strip.tri])
        self.sample_cell = np.concatenate([strip.sample_cell + at
                                           for (_l, strip), at in zip(work, first)])
        self.sample = join(lambda layout, strip: layout.index[strip.sample])
        self.area = join(lambda layout, strip: layout.sample_area[strip.sample])
        triangle = [(layout, layout.sample_tri[strip.sample]) for layout, strip in work]
        self.sample_normals = np.concatenate([layout.normals[tri] for layout, tri in triangle])
        self.sample_along = np.concatenate([layout.along[tri] for layout, tri in triangle])
        self.sample_across = np.concatenate([layout.across[tri] for layout, tri in triangle])

    def total(self, of_samples, of_points, least):
        """Area-weighted sum per cell (the corners count a little, for cells without a sample)."""
        return np.stack([np.bincount(self.sample_cell, of_samples[:, k] * self.area, self.count)
                         + np.bincount(self.cell, of_points[:, k], self.count) * least
                         for k in range(3)], 1)

    def most(self, values):
        result = np.full(self.count, -np.inf)
        np.maximum.at(result, self.cell, values)
        return result


# ------------------------------------------------------------------ one part per cell
CORNERS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))


def _fit(cells, plate):
    """The part of every cell, as a dict of arrays: center (of the outer face; home is the same
    point with the part in the middle of its cell), normal, along, across (its frame), size (share
    of the full part), span (what it has to cover, along and across it, m), depth (most the surface
    lies below the face), facing (the least the surface faces the part), empty (no surface in the
    cell); and the outermost corners of each cell (corner_cell, corner, corner_normal)."""
    n, cell = cells.count, cells.cell
    least = 1e-6 * plate.length * plate.width
    corners = np.bincount(cell, minlength=n)
    normal = _unit(cells.total(cells.sample_normals, cells.normals, least))
    along = cells.total(cells.sample_along, cells.along, least)
    along = _unit(along - _dot(along, normal)[:, None] * normal)
    across = np.cross(normal, along)
    middle = np.stack([np.bincount(cell, cells.points[:, k], n) for k in range(3)], 1)
    middle /= np.maximum(corners, 1)[:, None]
    # Raise the plane over the cell and project the cell's corners on it along their own normals.
    offset = cells.points - middle[cell]
    height = _dot(offset, normal[cell])
    top = cells.most(height)
    depth = top + cells.most(-height)
    facing = _dot(cells.normals, normal[cell])
    reach = ((top + LIFT)[cell] - height) / np.maximum(facing, 0.25)
    offset = offset + cells.normals * reach[:, None]
    x, y = _dot(offset, along[cell]), _dot(offset, across[cell])
    # Turn the part in its plane: along the rows, along the columns (a skewed map), or between.
    column = cells.total(cells.sample_across, cells.across, least)
    u, v = _dot(column, along), _dot(column, across)
    skew = np.clip(np.arctan2(-u * np.sign(v), np.abs(v)), -0.8, 0.8)
    skew = np.where(cells.course, 0.0, skew)       # (a part along an edge keeps to it)
    room = cells.room.copy()                       # (on a mirrored map across runs the other way)
    room[v < 0, 1] = room[v < 0, 1, ::-1]
    length = np.where(cells.crosswise, plate.width, plate.length)
    width = np.where(cells.crosswise, plate.length, plate.width)
    size, angle, box = np.full(n, np.inf), np.zeros(n), np.zeros((4, n))
    for share in (0.0, 1.0, 0.5):
        c, s = np.cos(skew * share), np.sin(skew * share)
        a, b = x * c[cell] + y * s[cell], y * c[cell] - x * s[cell]
        found = np.array([-cells.most(-a), cells.most(a), -cells.most(-b), cells.most(b)])
        needed = np.maximum((found[1] - found[0]) / length, (found[3] - found[2]) / width)
        better = needed < size * 0.98
        size, angle = np.where(better, needed, size), np.where(better, skew * share, angle)
        box = np.where(better, found, box)
    c, s = np.cos(angle), np.sin(angle)
    x, y = x * c[cell] + y * s[cell], y * c[cell] - x * s[cell]
    along, across = (along * c[:, None] + across * s[:, None], across * c[:, None] - along * s[:, None])
    outer = []                                     # the cell's outermost corner in 8 directions
    for u, v in CORNERS:
        out = u * x + v * y
        at = np.flatnonzero(out >= cells.most(out)[cell] - TINY)
        outer.append(at[np.unique(cell[at], return_index=True)[1]])
    outer = np.concatenate(outer)
    empty = corners == 0
    box = np.where(empty, 0.0, box)
    size = np.where(empty, 0.0, size)
    shift = (box[0] + box[1]) / 2, (box[2] + box[3]) / 2
    span = np.stack([box[1] - box[0], box[3] - box[2]], 1)
    center = middle + (normal * np.where(empty, 0.0, top + LIFT)[:, None]
                       + along * shift[0][:, None] + across * shift[1][:, None])
    turned = cells.crosswise[:, None]              # from here on along the PART's own length
    along, across = np.where(turned, across, along), np.where(turned, -along, across)
    span = np.where(turned, span[:, ::-1], span)
    room = np.where(turned[..., None], np.stack([room[:, 1], room[:, 0, ::-1]], 1), room)
    return {"center": center, "home": center, "normal": normal, "along": along, "across": across,
            "size": np.maximum(size * MARGIN, SMALLEST_PART), "span": span,
            "depth": np.where(empty, 0.0, depth), "facing": -cells.most(-facing),
            "empty": empty, "room": room, "edge": cells.course,
            "corner_cell": cell[outer], "corner": cells.points[outer],
            "corner_normal": cells.normals[outer]}


def _row_shares(cells, parts, plate):
    """How much of a full part each cell takes up along and across its row."""
    share = parts["span"] / (plate.length, plate.width)
    share = np.where(cells.crosswise[:, None], share[:, ::-1], share)
    return share[:, 0], share[:, 1]


def _needed(cells, parts, plate):
    """How many parts these cells take: one that would be cut again counts as the pieces it needs."""
    pieces = np.maximum(np.ceil(parts["size"] / OVERSIZE), np.ceil(parts["depth"] / (
        STANDOFF_MOST * STANDOFF * plate.smaller * np.minimum(parts["size"], 1.0))))
    return cells.count + float(np.maximum(pieces - 1, 0).sum())


def _lay(layout, plate, fewest=np.inf):
    """The rows of one layout as (layout, strip) pairs and the parts they need, finer when most
    cells come out too large. None when it takes no fewer than `fewest`."""
    best = None
    for _again in range(2):
        strips = [(layout, strip) for strip in layout.rows()]
        if not strips:
            break
        cells = _Cells(strips)
        parts = _fit(cells, plate)
        count = _needed(cells, parts, plate)
        if count < fewest * 0.97:
            fewest, best = count, (count, strips)
        # most cells too large: more of them, evenly, before any is cut on its own
        finer = [float(np.quantile(share, 0.9)) for share in _row_shares(cells, parts, plate)]
        if count <= 1 or max(finer) <= 1.0:
            break
        layout.finer = [max(1.0, each) for each in finer]
    return best


def _choose_layout(mesh, samples, number, plate, overlap, rotation, angles=None, ways=2):
    """The rows of one island as (parts needed, (layout, strip) pairs), laid the way that needs the
    fewest parts: along its UV axes, or its flattest direction or its tightest box when that looks
    better; the parts lengthwise along the rows or across them. Rotation turns the rows from there.
    angles: try only these directions (of the parts' long side); ways=1: only with the rows along it."""
    island = samples.islands[number]
    turns = (0.0, False), (pi / 2, True)
    if angles is not None and plate.upright:
        turns = (0.0, True), (pi / 2, False)

    def layout(angle, crosswise=False):
        return _Layout(mesh, samples, number, angle, crosswise, plate, overlap)
    if angles is None:
        angles = [0.0, pi / 2]
        if not island["loop"]:                     # (a tube's rows follow its UV map)
            tris, (sx, sy) = island["tris"], island["scale"]
            nu, nv, area = mesh.Nu[tris] / sx, mesh.Nv[tris] / sy, mesh.a3[tris]
            uu, uw, ww = ((_dot(a, b) * area).sum() for a, b in ((nu, nu), (nu, nv), (nv, nv)))
            flattest = 0.5 * np.arctan2(2 * uw, uu - ww)
            corners = island["xy"].reshape(-1, 2)
            tightest = min(np.linspace(0, pi / 2, 18, endpoint=False),
                           key=lambda angle: np.prod(np.ptp(uv.turned(corners, angle), 0)))
            angles += [flattest, flattest + pi / 2, tightest, tightest + pi / 2]
        ranked = sorted((layout(angle) for angle in angles), key=lambda each: each.estimate)
        if ranked[0].estimate > 2 * MAX_PARTS:
            raise ValueError(uv.TOO_LARGE)
        on_axis = next(each for each in ranked if each.angle in (0.0, pi / 2))
        angles = ranked[0].angle, on_axis.angle
    best = np.inf, []
    for angle in dict.fromkeys(angles):
        for quarter, crosswise in turns[:ways]:
            best = _lay(layout(angle + rotation + quarter, crosswise), plate, best[0]) or best
            if best[0] <= 1:
                return best
    return best


def _follows(run, angle, plate):
    """Do rows at this angle follow the run as they are, along or across them?"""
    apart = (run.angle - angle + pi / 4) % (pi / 2) - pi / 4
    return abs(sin(apart)) * min(plate.longer, run.length) < IN_LINE * plate.smaller


def _course_width(mesh, samples, number, plate, run):
    """How wide a strip along this run one part can hide, its long side along the run, on the
    island's map (m)."""
    share = COURSE
    if min(run.before, run.after) > CORNER:        # a short edge between two corners: a small part,
        share *= min(1.0, max(run.length / plate.longer, 0.5))   # to not reach past them
    x, y = run.place(samples.xy)
    near = (samples.island == number) & (x >= 0) & (x <= run.length) & (np.abs(y) <= plate.smaller)
    if not near.any():
        return share * plate.smaller
    rate = _steps(mesh, samples.tri[near], samples.islands[number]["scale"], run.angle, plate.upright,
                  plate)[3]
    return share / float(np.mean(rate(0.0)[1] ** 4) ** 0.25)


def _courses(mesh, samples, number, plate, overlap, runs):
    """A course of parts along each of these runs: (the island without their strips, or None when
    nothing is left; parts needed; (layout, strip) pairs)."""
    trimmed = fondant_edges.Trimmed(mesh, samples, number, [
        (run, _course_width(mesh, samples, number, plate, run)) for run in runs])
    strips = []
    for k, run in enumerate(runs):
        if len(trimmed.islands[k]["tris"]):
            layout = _Layout(trimmed, trimmed, k, run.angle, plate.upright, plate, overlap)
            layout.course = True
            layout.hold_to([run], trimmed.ends[k])
            strips += [(layout, strip) for strip in layout.rows()]
    count = 0
    if strips:
        cells = _Cells(strips)
        count = _needed(cells, _fit(cells, plate), plate)
    return trimmed if len(trimmed.islands[-1]["tris"]) else None, count, strips


def _along_edges(mesh, samples, number, plate, overlap, rotation, runs):
    """As _choose_layout, with a course of parts along every run of the open edge that the rows
    don't follow anyway, unless that is COSTLY (areas hardly wider than a part). The rows may take
    the direction of the longest runs. A third value tells whether courses were left out for that."""
    plain = _choose_layout(mesh, samples, number, plate, overlap, rotation)
    if not runs or not plain[1]:
        return *plain, False
    first = plain[1][0][0]
    angles = [first.angle - rotation - pi / 2 * (first.crosswise != plate.upright)]    # (the long side)
    for run in runs[:2 if len(runs) <= 8 else 1]:
        for angle in (run.angle, run.angle + pi / 2):
            if all(abs(sin(angle - other)) > 0.01 for other in angles):
                angles.append(angle)
    total = sum(run.length for run in runs)
    courses = {}

    def lay(angle, followed, ways):
        askew = tuple(run for run in runs if run not in followed)
        if not askew:
            return _choose_layout(mesh, samples, number, plate, overlap, rotation, (angle,), ways)
        if askew not in courses:
            courses[askew] = _courses(mesh, samples, number, plate, overlap, askew)
        left, count, strips = courses[askew]
        rows = (0, []) if left is None else _choose_layout(
            left, left, len(askew), plate, overlap, rotation, (angle,), ways)
        return count + rows[0], rows[1] + strips
    followed = {angle: [run for run in runs if _follows(run, angle + rotation, plate)]
                for angle in angles}
    best, held, left_out = plain, followed[angles[0]], False
    if len(held) < len(runs):
        def score(angle):    # (as good as even: the one with more of the edge along its rows)
            count = lay(angle, followed[angle], 1)[0] or np.inf
            return count * (1.05 - 0.05 * sum(run.length for run in followed[angle]) / total)
        angle = min(angles, key=score)
        made = lay(angle, followed[angle], 2)
        if made[1] and made[0] <= plain[0] * COSTLY + 2:
            best, held = made, followed[angle]
        else:
            left_out = True
    for layout in {id(layout): layout for layout, _strip in best[1]}.values():
        if not layout.course:
            layout.hold_to(held)
    return *best, left_out


# ------------------------------------------------------------------ parts against the surface
def _keys(cells, dims):
    return (cells[..., 0] * dims[1] + cells[..., 1]) * dims[2] + cells[..., 2]


class _Nearby:
    """Is a point over the surface? From voxels filled a little to both sides of the samples."""

    def __init__(self, samples, step):
        self.step, self.low = step, samples.pos.min(0) - 8 * step
        filled = np.concatenate([samples.pos + samples.nrm * (k * step)
                                 for k in (-1.2, -0.6, 0.0, 0.6, 1.2)])
        self.dims = np.floor((filled.max(0) - self.low) / step).astype(np.int64) + 9
        self.filled = np.unique(self._voxel(filled))

    def _voxel(self, points):
        cells = np.floor((points - self.low) / self.step).astype(np.int64)
        return _keys(np.clip(cells, 0, self.dims - 1), self.dims)

    def over(self, points):
        voxel = self._voxel(points)
        at = np.minimum(np.searchsorted(self.filled, voxel), len(self.filled) - 1)
        return self.filled[at] == voxel


class _Grid:
    """Points in buckets, to find those near a part."""

    def __init__(self, points, step):
        self.points, self.step, self.low = points, step, points.min(0) - 1e-6
        cells = np.floor((points - self.low) / step).astype(np.int64) + 1
        self.dims = cells.max(0) + 3
        keys = _keys(cells, self.dims)
        self.order = np.argsort(keys, kind="stable")
        self.sorted = keys[self.order]

    def near(self, centers, radius):
        """Pairs (part, point) with every point within `radius` of the part's center (and some
        farther ones)."""
        around = np.ceil(radius / self.step).astype(np.int64)
        parts, points = [], []
        for reach in np.unique(around).tolist():
            who = np.flatnonzero(around == reach)
            axis = np.arange(-reach, reach + 1)
            offsets = np.stack(np.meshgrid(axis, axis, axis, indexing="ij"), -1).reshape(-1, 3)
            home = np.floor((centers[who] - self.low) / self.step).astype(np.int64)[:, None] + 1
            cells = home + offsets
            inside = ((cells >= 0) & (cells < self.dims)).all(-1)
            keys = _keys(cells[inside], self.dims)
            start = np.searchsorted(self.sorted, keys, "left")
            counts = np.searchsorted(self.sorted, keys, "right") - start
            points.append(self.order[np.repeat(start, counts) + _ranges(counts)])
            parts.append(np.repeat(who[np.nonzero(inside)[0]], counts))
        return np.concatenate(parts), np.concatenate(points)


def _slide(parts, nearby, plate):
    """Slide parts with room to spare off open edges, onto the surface (their cell stays
    covered). Parts next to an edge their rows follow end exactly on it (_Layout.room). Returns the
    share of each part that stays past the surface's edge."""
    spots = (np.arange(6) + 0.5) / 6
    x, y = (axis.ravel() for axis in np.meshgrid(plate.low[0] + spots * plate.size[0],
                                                 plate.low[1] + spots * plate.size[1]))
    on = plate.holds(x, y, 1.0) if plate.solid is not None else np.ones(len(x), bool)
    size = parts["size"][:, None]
    at = parts["home"] - parts["normal"] * (parts["depth"] / 2)[:, None]
    grid = (at[:, None] + parts["along"][:, None] * (x[on] * size)[..., None]
            + parts["across"][:, None] * (y[on] * size)[..., None])
    spare = np.maximum(size * (plate.length, plate.width) - parts["span"], 0.0) / 2 * 0.98
    moved = np.zeros_like(at)
    held = np.isfinite(parts["room"]).any(2)       # (n, 2): along, across the part
    k = np.flatnonzero(held.any(1))
    if len(k):
        past = np.maximum(spare[k, :, None] - parts["room"][k] - OVER * plate.smaller, 0.0)
        inward = np.clip(past[..., 0] - past[..., 1], -spare[k], spare[k])
        moved[k] = parts["along"][k] * inward[:, :1] + parts["across"][k] * inward[:, 1:]
        grid[k] += moved[k][:, None]
    past = 1 - nearby.over(grid).mean(1)
    spare[held] = 0.0
    free = np.flatnonzero((past > 0.03) & (spare.max(1) > 0))     # (the others have nothing to gain)
    first = moved[free]
    for u, v in CORNERS:
        step = (parts["along"] * (u * spare[:, :1]) + parts["across"] * (v * spare[:, 1:]))[free]
        share = 1 - nearby.over(grid[free] + step[:, None]).mean(1)
        better = share < past[free] - 0.03
        past[free[better]], moved[free[better]] = share[better], (first + step)[better]
    parts["center"] = parts["home"] + moved
    return past


def _recut(work, cells, parts, poor, plate):
    """New rows, twice as fine, for the cells whose part does not fit; neighbors in one row are
    cut together."""
    share = np.stack(_row_shares(cells, parts, plate), 1)
    groups = []
    for k in np.flatnonzero(poor).tolist():
        row, (low, high, left, right) = int(cells.row[k]), cells.box[k].tolist()
        layout = work[row][0]
        along = share[k, 0] >= share[k, 1]         # cut the row shorter, or lower
        if parts["size"][k] <= 1.0:                # not too large: cut across the way it bends
            inside = _inside(layout, low, high, left, right)
            if len(inside) > 2:
                normals = layout.normals[layout.sample_tri[inside]]
                place = layout.sample_at[inside] - layout.sample_at[inside].mean(0)
                turn = np.abs(place.T @ (normals - normals.mean(0))).sum(1)
                turn = turn / np.maximum((place ** 2).sum(0), 1e-12) * (right - left, high - low)
                if turn.sum() > TINY:
                    along = turn[0] >= turn[1]
        last = groups[-1] if groups else None
        if last and last[:3] == [row, low, high] and abs(last[4] - left) < TINY and last[6] == along:
            last[4], last[5] = right, last[5] + 1
        else:
            groups.append([row, low, high, left, right, 1, along])
    result = []
    for row, low, high, left, right, count, along in groups:
        layout = work[row][0]
        if along:
            pieces = [(low, high, 2 * count)]
        else:                                      # split the row where the surface turns
            middle = (low + high) / 2
            inside = _inside(layout, low, high, left, right)
            if len(inside) > 3:
                edge = 0.1 * (high - low)
                middle = float(np.clip(layout._cuts(1, inside, low, high, finer=1e-6, least=2)[1],
                                       low + edge, high - edge))
            pieces = [(low, middle, count), (middle, high, count)]
        for a, b, least in pieces:
            strip = layout.strip(a, b, left, right, least)
            if strip is not None:
                result.append((layout, strip))
    return result


def _inside(layout, low, high, left, right):
    x, y = layout.sample_at.T
    return np.flatnonzero((x >= left) & (x <= right) & (y >= low) & (y <= high))


def _grow(parts, samples, nearby, past, plate, overlap):
    """Larger parts, so each overlaps its neighbors by Overlap; never past Scale, and not over
    surface that has already bent away from the part (its edge would stick out at a fold)."""
    size = parts["size"]
    wanted = np.minimum(np.maximum(size, 1.0), size / (1 - overlap))
    half = np.array([plate.length, plate.width]) / 2
    radius = wanted * hypot(*half) + plate.smaller / 2
    grid = _Grid(samples.pos, float(np.percentile(radius, 90)))
    limit = STANDOFF * plate.smaller * size
    allowed = wanted.copy()
    for start in range(0, len(size), 500):
        who = np.arange(start, min(start + 500, len(size)))
        part, point = grid.near(parts["home"][who], radius[who])
        part = who[part]
        offset = samples.pos[point] - parts["home"][part]
        below = -_dot(offset, parts["normal"][part])
        away = ((below > limit[part]) & (below < 0.9 * plate.smaller)
                & (_dot(samples.nrm[point], parts["normal"][part]) > -0.2))
        part, offset = part[away], offset[away]
        reached = np.maximum(np.abs(_dot(offset, parts["along"][part])) / half[0],
                             np.abs(_dot(offset, parts["across"][part])) / half[1])
        np.minimum.at(allowed, part, reached * 0.98)
    before = parts["center"]
    parts["size"] = np.maximum(size, allowed)
    now = _slide(parts, nearby, plate)
    worse = now > past + 0.05                      # hangs further past an edge: leave it as it was
    parts["size"] = np.where(worse, size, parts["size"])
    parts["center"] = np.where(worse[:, None], before, parts["center"])


class _Edge:
    """The target's open edge (edges of one triangle only), and the parts that hang past it: the
    whole footprint of a part counts, not only its outer face."""

    def __init__(self, mesh, plate):
        self.mesh, self.plate = mesh, plate
        self.shape = np.ones((TILE, TILE), bool)   # the places of the footprint the part fills
        if plate.solid is not None:                # (a round part's corners are empty)
            solid = np.pad(plate.solid, 1)
            solid = np.logical_or.reduce([np.roll(solid, (dj, di), (0, 1)) for dj in (-1, 0, 1)
                                          for di in (-1, 0, 1)])[1:-1, 1:-1]
            at = ((np.arange(TILE) + 0.5) / TILE * RASTER).astype(np.int64)
            self.shape = solid.T[np.ix_(at, at)]
        sides = np.sort(mesh.T[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
        found, count = np.unique(sides, axis=0, return_counts=True)
        ends = mesh.V[found[(count == 1) & (found[:, 0] != found[:, 1])]]
        self.grid = None
        if len(ends):                              # points along the edge, close together
            length = _norm(ends[:, 1] - ends[:, 0])
            pieces = np.ceil(length / (0.06 * plate.smaller)).astype(np.int64) + 1
            at = (_ranges(pieces) + 0.5) / np.repeat(pieces, pieces)
            points = np.repeat(ends[:, 0], pieces, 0) + np.repeat(
                ends[:, 1] - ends[:, 0], pieces, 0) * at[:, None]
            self.grid = _Grid(points, plate.radius)
        corners = mesh.V[mesh.T]
        self.low, self.high = corners.min(1), corners.max(1)

    def _local(self, points, parts, part):
        """Points in the part's own frame: along and across its footprint (0 to 1 on it), and how
        far over its face (m)."""
        offset, size, plate = points - parts["center"][part], parts["size"][part], self.plate
        return np.stack([
            (_dot(offset, parts["along"][part]) / size - plate.low[0]) / plate.size[0],
            (_dot(offset, parts["across"][part]) / size - plate.low[1]) / plate.size[1],
            _dot(offset, parts["normal"][part])], 1)

    def reached(self, parts):
        """The parts the open edge runs under."""
        if self.grid is None or not len(parts["size"]):
            return np.zeros(0, np.int64)
        part, point = self.grid.near(parts["center"], parts["size"] * self.plate.radius)
        x, y, z = self._local(self.grid.points[point], parts, part).T
        depth = self.plate.smaller
        under = (x > 0) & (x < 1) & (y > 0) & (y < 1) & (z < 0.25 * depth) & (z > -0.9 * depth)
        return np.unique(part[under])

    def under(self, parts, who):
        """(len(who), TILE, TILE): is there surface under this place of the part's footprint?"""
        found = np.zeros((len(who), TILE, TILE), bool)
        n, size, depth = parts["normal"][who], parts["size"][who][:, None], self.plate.smaller
        far = [max(-low, low + size_) for low, size_ in zip(self.plate.low, self.plate.size)]
        below = (0.9 * depth * np.abs(n) + np.abs(parts["along"][who]) * size * far[0]
                 + np.abs(parts["across"][who]) * size * far[1])
        low, high = parts["center"][who] - below, parts["center"][who] + below
        for start in range(0, len(who), 64):
            part, tri = np.nonzero(((self.low[None] <= high[start:start + 64, None])
                                    & (self.high[None] >= low[start:start + 64, None])).all(2))
            part += start
            facing = _dot(self.mesh.n[tri], n[part]) > 0.2
            part, tri = part[facing], tri[facing]
            corner = np.stack([self._local(self.mesh.V[self.mesh.T[tri, k]], parts, who[part])
                               for k in range(3)], 1)
            near = (corner[..., 2].min(1) < 0.25 * depth) & (corner[..., 2].max(1) > -0.9 * depth)
            part, corner = part[near], corner[near, :, :2] * TILE
            first = np.clip(np.ceil(corner.min(1) - 0.5 - 1e-6), 0, TILE).astype(np.int64)
            last = np.clip(np.floor(corner.max(1) - 0.5 + 1e-6), -1, TILE - 1).astype(np.int64)
            wide = np.maximum(last - first + 1, 0)
            count = wide.prod(1)
            k = np.repeat(np.arange(len(part)), count)
            step = _ranges(count)
            i, j = first[k, 0] + step // wide[k, 1], first[k, 1] + step % wide[k, 1]
            a, u, v = corner[k, 0], corner[k, 1] - corner[k, 0], corner[k, 2] - corner[k, 0]
            det = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
            px, py = i + 0.5 - a[:, 0], j + 0.5 - a[:, 1]
            safe = np.where(np.abs(det) < 1e-12, 1.0, det)
            s, t = (px * v[:, 1] - py * v[:, 0]) / safe, (u[:, 0] * py - u[:, 1] * px) / safe
            inside = (np.abs(det) >= 1e-12) & (s >= -1e-6) & (t >= -1e-6) & (s + t <= 1 + 1e-6)
            found[part[k[inside]], i[inside], j[inside]] = True
        return found

    def over_limit(self, parts, limit):
        """The parts that hang past the open edge by more than `limit` of their footprint, and
        where there is surface under them."""
        who = self.reached(parts)
        under = self.under(parts, who)
        beyond = (~under & self.shape).sum((1, 2)) > (limit + 1e-9) * self.shape.sum()
        return who[beyond], under[beyond]

    def pull_in(self, parts, limit):
        """Move and shrink the parts over the limit until they are within it: to the place inside
        their own outline that keeps the most surface hidden. Returns the parts with no such
        place."""
        who, under = self.over_limit(parts, limit)
        if not len(who):
            return who
        total = np.zeros((len(who), TILE + 1, TILE + 1), np.int64)
        total[:, 1:, 1:] = under.cumsum(1).cumsum(2)
        best = np.zeros(len(who), np.int64)
        place = np.zeros((len(who), 3))
        for side in range(TILE, 0, -1):
            on = (total[:, side:, side:] - total[:, :-side, side:] - total[:, side:, :-side]
                  + total[:, :-side, :-side])
            on = np.where((side / TILE * parts["size"][who] >= SMALLEST_PART)[:, None, None]
                          & (on >= (1 - limit) * side * side - 1e-9), on, 0).reshape(len(who), -1)
            most = on.argmax(1)
            better = on[np.arange(len(who)), most] > best
            best = np.where(better, on[np.arange(len(who)), most], best)
            steps = TILE + 1 - side
            place[better] = np.stack([most // steps, most % steps, np.full(len(who), side)],
                                     1)[better] / TILE
        found = best > 0
        moved, (x, y, share) = who[found], place[found].T
        size, plate = parts["size"][moved], self.plate     # the footprint's low corner moves to x, y
        parts["center"][moved] += (
            parts["along"][moved] * (size * (x * plate.size[0] + (1 - share) * plate.low[0]))[:, None]
            + parts["across"][moved] * (size * (y * plate.size[1]
                                                + (1 - share) * plate.low[1]))[:, None])
        parts["size"][moved] = size * share
        return who[~found]


def _without(parts, own, gone):
    """The parts, and the samples of their cells, without the parts numbered `gone`."""
    keep = np.ones(len(parts["size"]), bool)
    keep[gone] = False
    number = np.where(keep, np.cumsum(keep) - 1, -1)
    corner = keep[parts["corner_cell"]]
    parts = {name: values[corner if name.startswith("corner") else keep]
             for name, values in parts.items()}
    parts["corner_cell"] = number[parts["corner_cell"]]
    mine = keep[own[0]]
    return parts, [number[own[0][mine]], own[1][mine]]


def _hiding(points, normals, parts, plate, margin):
    """Pairs (part, point) where the point's own normal meets the part's outer face; whether that
    is at least `margin` in from the face's edge; and whether the face is SURE over the point (in
    a fold the surface between two samples can rise through the parts beside it)."""
    reach = 0.45 * plate.smaller                   # farther off than this it is another surface
    size = parts["size"]
    radius = size * plate.radius + reach / 2
    grid = _Grid(points, float(np.percentile(radius, 90)))
    made = []
    for start in range(0, len(size), 500):
        who = np.arange(start, min(start + 500, len(size)))
        part, point = grid.near(parts["center"][who], radius[who])
        part = who[part]
        offset = points[point] - parts["center"][part]
        facing = _dot(normals[point], parts["normal"][part])
        distance = -_dot(offset, parts["normal"][part]) / np.where(facing > 0.2, facing, 1.0)
        near = (facing > 0.2) & (distance > CLEAR) & (distance < reach)
        part, point, distance = part[near], point[near], distance[near]
        met = offset[near] + normals[point] * distance[:, None]
        x, y = _dot(met, parts["along"][part]), _dot(met, parts["across"][part])
        on = plate.holds(x, y, size[part])
        part, point, x, y = part[on], point[on], x[on], y[on]
        made.append((part, point, plate.holds(x, y, size[part], margin), distance[on] > SURE))
    return [np.concatenate(column) for column in zip(*made)]


def hidden_by(points, normals, faces):
    """Which of these places of the surface do the given Faces hide?"""
    hidden = np.zeros(len(points), bool)
    for each in faces:
        if len(points) and len(each.parts["size"]):
            hidden[_hiding(points, normals, each.parts, each.plate, 0.0)[1]] = True
    return hidden


def neighbors(samples):
    """For every sample, the sample in each of the eight cells around its own (-1: none)."""
    at = np.floor(samples.xy / samples.cell).astype(np.int64)
    at = np.column_stack([samples.island, at - at.min(0) + 1])
    dims = at.max(0) + 2
    keys = _keys(at, dims)
    order = np.argsort(keys)
    ordered = keys[order]
    result = []
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            if di or dj:
                wanted = _keys(at + (0, di, dj), dims)
                slot = np.minimum(np.searchsorted(ordered, wanted), len(keys) - 1)
                result.append(np.where(ordered[slot] == wanted, order[slot], -1))
    return np.stack(result, 1)


BESIDE = 1.15                # a spot takes in the open surface this close round the picked parts


@dataclass
class _Left:
    """What still needs parts in a redo."""
    need: object             # samples whose cell is not hidden all over ...
    region: object           # ... out of those the plan is about
    covered: object          # samples the parts that stay hide
    rim: object              # samples whose cell is hidden in part ...
    open: object             # ... and which of its FINE x FINE tiles are not: (len(rim), FINE, FINE)
    hide: object             # places, normals -> hidden by the parts that stay?


FINE = 10                    # the edge of what is hidden is followed to this share of a sample cell


def open_tiles(corner, u, v, normals, hide):
    """Which FINE x FINE tiles of some cells are not hidden all over: a tile is when its four corners
    are. corner: (n, 3) each cell's low corner; u, v: its edges."""
    at = np.arange(FINE + 1) / FINE
    places = (corner[:, None, None] + u[:, None, None] * at[None, :, None, None]
              + v[:, None, None] * at[None, None, :, None])
    hidden = hide(places.reshape(-1, 3), np.repeat(normals, (FINE + 1) ** 2, 0)).reshape(places.shape[:3])
    return ~(hidden[:, 1:, 1:] & hidden[:, :-1, 1:] & hidden[:, 1:, :-1] & hidden[:, :-1, :-1])


def _left_over(samples, cover, leave, only):
    """The surface that cover doesn't hide, as _Left; with only just that spot of it."""
    def hide(points, normals):
        return hidden_by(points, normals, cover)
    covered = hide(samples.pos, samples.nrm)
    region = np.ones(len(covered), bool)
    if only is not None:
        faces, points, reach = only
        region = hidden_by(samples.pos, samples.nrm, [each.grown(BESIDE) for each in faces])
        if len(points):
            spot, sample = _Grid(samples.pos, max(reach, samples.cell)).near(
                np.asarray(points, np.float64), np.full(len(points), reach))
            near = _norm(samples.pos[sample] - np.asarray(points)[spot]) <= reach
            region[sample[near]] = True
    if leave:
        region &= covered | ~hidden_by(samples.pos, samples.nrm, leave)
    beside = neighbors(samples)
    some = covered | (covered[beside] & (beside >= 0)).any(1)
    every = covered & (covered[beside] | (beside < 0)).all(1)
    rim = np.flatnonzero(region & some & ~every)
    u, v = samples.axes[rim, 0], samples.axes[rim, 1]
    tiles = open_tiles(samples.pos[rim] - (u + v) / 2, u, v, samples.nrm[rim], hide)
    need = region & ~some
    need[rim] = tiles.any((1, 2))
    return _Left(need, region, covered, rim, tiles, hide)


def _prune(parts, samples, own, plate, skip, left=None):
    """Drop parts whose cell the others hide, least own surface first; with skip, also those that
    alone hide less than this share of a full part. own: pairs (part, sample) of each cell. left:
    what needs parts at all (_Left; None: everything).
    Returns the mask of parts to keep and of the samples they hide."""
    count, corners = len(parts["size"]), len(parts["corner"])
    first = len(samples.area)                      # points: the samples, then the exact corners
    points = np.concatenate([samples.pos, parts["corner"]])
    normals = np.concatenate([samples.nrm, parts["corner_normal"]])
    area = np.r_[samples.area, np.zeros(corners)]
    part, point, inside, high = _hiding(points, normals, parts, plate, samples.cell / 2)
    pairs = part * len(points) + point
    # A sample stands for the surface half a sample cell around it: another part has to reach
    # that far past it. A cell's own part hides its samples (where it does) and its corners.
    others = pairs[high & (inside | (point >= first))]
    mine = own[0] * len(points) + own[1]
    mine = np.r_[mine[np.isin(mine, pairs)],
                 parts["corner_cell"] * len(points) + first + np.arange(corners)]
    counted = np.unique(np.r_[others, mine])
    part_, point_ = counted // len(points), counted % len(points)
    hiders = np.bincount(point_, minlength=len(points))
    if left is not None:
        hiders[:first] += ~left.need
        hiders[first:] += left.hide(points[first:], normals[first:])
    alone = np.bincount(part_, area[point_] * (hiders[point_] == 1), count)
    bounds = np.searchsorted(part_, np.arange(count + 1))
    least = skip * plate.length * plate.width
    keep = np.ones(count, bool)
    # (the parts of a course last: they make the edge)
    for k in np.lexsort((parts["size"], alone / parts["size"] ** 2, parts["edge"])).tolist():
        mine = point_[bounds[k]:bounds[k + 1]]
        single = mine[hiders[mine] == 1]
        if not len(single) or area[single].sum() < least:
            hiders[mine] -= 1
            keep[k] = False
    hidden = np.zeros(len(points), bool)
    hidden[point[keep[part]]] = True
    return keep, hidden[:first]


def _work(mesh, samples, plate, overlap, rotation, follow, left):
    """The rows of every island as (layout, strip) pairs; left: only what this leaves (_Left). And how
    many islands Follow Edges was left out on (or on part of), of how many with a straight open edge."""
    work, need = [], None if left is None else left.need
    runs = fondant_edges.straight_runs(mesh, samples.islands, plate) if follow else {}
    stepped = edged = 0
    for number in range(len(samples.islands)):
        mine = samples.island == number
        pieces = []                                # (mesh, samples, number, runs) to lay out
        if left is None or (need[mine].all() and not np.isin(left.rim, np.flatnonzero(mine)).any()):
            pieces.append((mesh, samples, number, runs.get(number)))
        elif need[mine].any():
            cut = fondant_edges.Cut(mesh, samples, number, left, open_tiles)
            pieces += [(cut, cut, k, fondant_edges.clipped_runs(
                runs.get(number), samples.xy[cut.island == k], samples.cell, plate))
                       for k, island in enumerate(cut.islands) if len(island["tris"])]
        made = [_along_edges(*piece[:3], plate, overlap, rotation, piece[3]) for piece in pieces]
        for _count, strips, _left_out in made:
            work += strips
        stepped += any(left_out for _count, _strips, left_out in made)
        edged += any(bool(piece[3]) for piece in pieces)
        if sum(strip.count for _layout, strip in work) > 2 * MAX_PARTS:
            raise ValueError(uv.TOO_LARGE)
    return work, (stepped, edged)


def plan_cells(V, T, UV, plate, *, overlap=0.05, rotation=0.0, skip=0.0, overhang=1.0, follow=False,
               cover=(), leave=(), only=None):
    """Cover a mesh with parts whose outer face is `plate` at full size (Scale).

    V: (n, 3) world vertices; T: (m, 3) triangle vertex indices; UV: (m, 3, 2) the UVs at each
    triangle corner. overlap: share of a part its neighbors overlap where size, not the curve,
    sets the spacing. rotation: turns the rows from the direction the planner picks. skip: leave
    out parts that alone would hide less than this share of a full part. overhang: most of a part's
    face that may hang past the target's open edge; 1: as much as covering everything takes.
    follow: lay a course of parts along every straight run of the open edge that the rows would step
    along (fondant_edges).

    A redo: cover: Faces of parts that stay put, only what they don't hide gets parts. leave: Faces of
    parts that are gone, what only they hid stays open. only: (Faces, points, reach): cover just what
    these faces hid and the surface within reach of the points. There may be nothing left to cover:
    then no anchors. The report is about that part of the surface.

    Returns a fondant.Coverage; its anchors are the centers of the outer faces."""
    if not 0 <= overlap < 1:
        raise ValueError("Expected an overlap in [0, 1)")
    mesh = uv.analyze(V, T, UV)
    samples = uv.sample(mesh, plate.smaller / SAMPLES)
    left = _left_over(samples, cover, leave, only) if cover or leave or only is not None else None
    most = STANDOFF_MOST * STANDOFF * plate.smaller
    work, stepped = _work(mesh, samples, plate, overlap, rotation, follow, left)
    if not work and left is not None:
        none = {name: np.zeros((0, 3)) for name in ("center", "along", "across", "normal")}
        none.update({name: np.zeros(0) for name in ("size", "depth", "region")}, edge=np.zeros(0, bool))
        return _coverage(mesh, samples, none, left.covered, most, left.region)
    nearby = _Nearby(samples, plate.smaller / 5)
    oversize = OVERSIZE if left is None else OVERSIZE_REDO
    edge = _Edge(mesh, plate) if overhang < 1 else None
    done, past, own, made, attempt = [], [], [], 0, 0
    while work:
        cells = _Cells(work)
        parts = _fit(cells, plate)
        parts["region"] = np.array([layout.number for layout, _strip in work])[cells.row]
        over = _slide(parts, nearby, plate)
        size = parts["size"]
        poor = size > oversize
        if attempt < ROUNDS:
            poor |= ((parts["depth"] > most * size) | (parts["facing"] < 0.45)
                     | ((over > MAX_OVERHANG) & (size > 1.5 * SMALLEST_CELL)))
            if edge is not None:
                poor[edge.over_limit(parts, overhang)[0]] = True
            poor &= size > SMALLEST_CELL
        poor &= ~parts["empty"] & (parts["span"].min(1) > 0)
        if attempt == ROUNDS + 4:                  # (a surface crumpled within one cell)
            poor[:] = False
            parts["size"] = np.minimum(size, oversize)
        keep = ~poor & ~parts["empty"]
        number = np.where(keep, np.cumsum(keep) - 1 + made, -1)
        made += int(keep.sum())
        inside = number[cells.sample_cell] >= 0
        own.append((number[cells.sample_cell[inside]], cells.sample[inside]))
        corner = keep[parts["corner_cell"]]
        done.append({name: values[corner if name.startswith("corner") else keep]
                     for name, values in parts.items()})
        done[-1]["corner_cell"] = number[done[-1]["corner_cell"]]
        past.append(over[keep])
        work = _recut(work, cells, parts, poor, plate)
        attempt += 1
    if not made:
        raise ValueError("Could not lay out parts on this target")
    parts = {name: np.concatenate([each[name] for each in done]) for name in done[0]}
    own = [np.concatenate(column) for column in zip(*own)]
    if overlap > 0:
        _grow(parts, samples, nearby, np.concatenate(past), plate, overlap)
    if edge is not None:
        gone = edge.pull_in(parts, overhang)
        if len(gone) == len(parts["size"]):
            raise ValueError("No part fits inside this area's edge: raise Overhang or lower Scale")
        parts, own = _without(parts, own, gone)
    keep, hidden = _prune(parts, samples, own, plate, skip, left)
    if left is not None:
        hidden |= left.covered
    if keep.sum() > MAX_PARTS:
        raise ValueError(uv.TOO_LARGE)
    result = _coverage(mesh, samples, {name: values[keep] for name, values in parts.items()
                                       if not name.startswith("corner")}, hidden, most,
                       None if left is None else left.region)
    if stepped[0]:
        result.info["stepped"] = stepped           # (islands without Follow Edges, those with an edge)
    return result


def _coverage(mesh, samples, parts, hidden, most, region=None):
    """region: the samples the report is about (all: None)."""
    order = np.argsort(parts["edge"], kind="stable")      # courses last
    parts = {name: values[order] for name, values in parts.items()}
    size = parts["size"]
    anchors = tuple(Anchor(tuple(c), tuple(t), tuple(b), tuple(n), region, share, edge)
                    for c, t, b, n, region, share, edge in zip(*(parts[name].tolist() for name in (
                        "center", "along", "across", "normal", "region", "size", "edge"))))
    standoff = parts["depth"] + LIFT
    proud = parts["depth"] > most                  # (what a full-size part may stand off)
    region = np.ones(len(hidden), bool) if region is None else region
    gaps = np.flatnonzero(~hidden & region)
    total = float(mesh.a3.sum())                   # (the raster's own sum is a little off)
    exact = (total - mesh.unmapped) / samples.area.sum()
    area, unmapped = samples.area[gaps] * exact, mesh.unmapped
    if not region.all():
        total, unmapped = max(float(samples.area[region].sum()) * exact, 1e-12), 0.0
    uncovered = tuple(SurfaceSample(tuple(p), tuple(n), a, i) for p, n, a, i in zip(
        samples.pos[gaps].tolist(), samples.nrm[gaps].tolist(), area.tolist(),
        samples.island[gaps].tolist()))
    info = {"islands": len(mesh.islands),
            "missing": (float(area.sum()) + unmapped) / total,
            "proud": proud, "proud_count": int(proud.sum()),
            "worst_standoff": float(standoff[proud].max()) if proud.any() else 0.0,
            "smallest": float(size.min()) if len(size) else 0.0,
            "largest": float(size.max()) if len(size) else 0.0}
    return Coverage(anchors, uncovered, total, samples.axes[gaps], standoff, info)
