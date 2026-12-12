"""Sample-based coverage for Fondant footprints (part-shaped masks).

Inputs are area-weighted surface points and candidate tangent frames in a
common coordinate system. Mesh sampling and object placement live outside
this module so the solver can be benchmarked without Blender.
"""

from collections import defaultdict
from dataclasses import dataclass
import heapq
from itertools import product
from math import ceil, floor, hypot

import numpy as np


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


@dataclass(frozen=True)
class SurfaceSample:
    position: tuple
    normal: tuple
    area: float
    region: int = 0


@dataclass(frozen=True)
class Anchor:
    position: tuple
    tangent: tuple
    bitangent: tuple
    normal: tuple
    region: int = 0


@dataclass(frozen=True)
class FootprintMask:
    """Which cells of the footprint rectangle the part really covers (row j, column i)."""
    cells: tuple
    width: float
    height: float

    def contains(self, x, y):
        ny, nx = len(self.cells), len(self.cells[0])
        i = floor((x / self.width + 0.5) * nx)
        j = floor((y / self.height + 0.5) * ny)
        return 0 <= i < nx and 0 <= j < ny and self.cells[j][i]

    @property
    def fill(self):
        return sum(map(sum, self.cells)) / (len(self.cells) * len(self.cells[0]))


def rasterize_mask(triangles, width, height, resolution=48):
    """Footprint mask from 2D triangles centred on the footprint (x along width, y along height)."""
    nx = ny = resolution
    rows = [[False] * nx for _ in range(ny)]
    for (ax, ay), (bx, by), (cx, cy) in triangles:
        ux, uy, vx, vy = bx - ax, by - ay, cx - ax, cy - ay
        determinant = ux * vy - uy * vx
        if abs(determinant) < 1e-12:
            continue
        xs, ys = (ax, bx, cx), (ay, by, cy)
        i0 = max(0, floor((min(xs) / width + 0.5) * nx))
        i1 = min(nx - 1, floor((max(xs) / width + 0.5) * nx))
        j0 = max(0, floor((min(ys) / height + 0.5) * ny))
        j1 = min(ny - 1, floor((max(ys) / height + 0.5) * ny))
        for j in range(j0, j1 + 1):
            y = ((j + 0.5) / ny - 0.5) * height - ay
            row = rows[j]
            for i in range(i0, i1 + 1):
                if row[i]:
                    continue
                x = ((i + 0.5) / nx - 0.5) * width - ax
                s = (x * vy - y * vx) / determinant
                t = (ux * y - uy * x) / determinant
                if min(s, t, 1 - s - t) >= -1e-9:
                    row[i] = True
    return FootprintMask(tuple(tuple(row) for row in rows), width, height)


@dataclass(frozen=True)
class Coverage:
    anchors: tuple
    uncovered: tuple
    total_area: float
    tangent: tuple = None    # layout direction (plan_panel), for drawing gap cells
    cell: tuple = None       # sample cell size (along tangent, across), for drawing gap cells
    filled: int = 0          # anchors added to close gaps enclosed by parts (plan_panel)
    gap_axes: object = None  # UV planner: (len(uncovered), 2, 3) cell edge vectors per gap sample
    standoff: object = None  # UV planner: (len(anchors), 2) worst float, worst sink per part (m)
    info: dict = None        # UV planner: islands, loops, stretch, warnings (fondant_uv.plan_uv)


def whole_count(span, size, overlap):
    """Parts across a span (user, 2026-12-10, D2-1 decision 4): the nearest whole count to
    span / (size x (1 - overlap)), but never fewer than ceil(span / size), so neighbours still
    meet (overlap never below 0). Used by both planners, round a closed loop too."""
    if span <= 1e-12:
        return 1
    meet = ceil(span / size - 1e-6)    # 1e-6: float32 UVs (a 2 m span read as 2.0000001 m: 3 parts)
    nearest = floor(span / (size * (1 - overlap)) + 0.5)
    return max(1, meet, nearest)


def greedy_select(hits, areas, min_gain=0.0, max_placements=2000):
    """Indices of the candidates the greedy pass keeps (largest new area first, then the
    redundant ones pruned) and the per-sample cover counts. hits: one index array per
    candidate. Shared by solve() and the UV planner."""
    queue = [(-float(areas[group].sum()), index) for index, group in enumerate(hits)]
    queue = [item for item in queue if item[0] < 0]
    heapq.heapify(queue)
    counts = np.zeros(len(areas), np.int64)
    selected = []
    while queue and len(selected) < max_placements:
        previous, candidate = heapq.heappop(queue)
        group = hits[candidate]
        gain = float(areas[group][counts[group] == 0].sum())
        if gain <= 0 or gain < min_gain:
            continue
        if gain < -previous:
            heapq.heappush(queue, (-gain, candidate))
            continue
        selected.append(candidate)
        counts[group] += 1
    retained = []
    for candidate in reversed(selected):
        group = hits[candidate]
        if len(group) and (counts[group] > 1).all():
            counts[group] -= 1
        else:
            retained.append(candidate)
    return retained[::-1], counts


def _arrays(samples):
    positions = np.array([sample.position for sample in samples], np.float64).reshape(-1, 3)
    normals = np.array([sample.normal for sample in samples], np.float64).reshape(-1, 3)
    areas = np.array([sample.area for sample in samples], np.float64)
    regions = np.array([sample.region for sample in samples], np.int64)
    return positions, normals, areas, regions


def _hit_arrays(samples, anchors, width, height, depth, min_normal_dot, mask=None):
    """Sample index arrays within each footprint (its mask, if given), on the same region."""
    if width <= 0 or height <= 0 or depth < 0:
        raise ValueError("Expected positive footprint dimensions and nonnegative depth")
    radius = hypot(hypot(width / 2, height / 2), depth)
    positions, normals, _, regions = _arrays(samples)
    cells = np.floor(positions / radius).astype(np.int64)
    buckets = defaultdict(list)
    for index, (region, cell) in enumerate(zip(regions.tolist(), map(tuple, cells.tolist()))):
        buckets[region, cell].append(index)
    buckets = {key: np.array(value, np.int64) for key, value in buckets.items()}
    grid = None if mask is None else np.array(mask.cells, bool)
    offsets = tuple(product((-1, 0, 1), repeat=3))
    empty = np.empty(0, np.int64)
    for anchor in anchors:
        x, y, z = (floor(coordinate / radius) for coordinate in anchor.position)
        parts = [buckets[key] for key in (
            (anchor.region, (x + dx, y + dy, z + dz)) for dx, dy, dz in offsets) if key in buckets]
        if not parts:
            yield empty
            continue
        index = np.concatenate(parts)
        delta = positions[index] - anchor.position
        along = delta @ anchor.tangent
        across = delta @ anchor.bitangent
        keep = ((np.abs(along) <= width / 2) & (np.abs(across) <= height / 2)
                & (np.abs(delta @ anchor.normal) <= depth)
                & (normals[index] @ anchor.normal >= min_normal_dot)
                & (np.einsum("ij,ij->i", delta, delta) <= radius * radius))
        if grid is not None:
            ny, nx = grid.shape
            i = np.clip(np.floor((along / width + 0.5) * nx).astype(np.int64), 0, nx - 1)
            j = np.clip(np.floor((across / height + 0.5) * ny).astype(np.int64), 0, ny - 1)
            keep &= grid[j, i]
        yield index[keep]


def footprint_hits(samples, anchors, width, height, depth, min_normal_dot, mask=None):
    """Return sample indices within each footprint (its mask, if given), on the same region."""
    for hits in _hit_arrays(samples, anchors, width, height, depth, min_normal_dot, mask):
        yield hits.tolist()


def solve(samples, anchors, width, height, *, depth, min_normal_dot, mask=None,
          min_gain=0.0, max_placements=2000, max_candidates=20000):
    """Maximize newly covered area per placement, then prune redundant tiles.

    A placement that would newly cover less than min_gain (an area) is not made:
    small slivers stay as reported gaps instead of costing a part each."""
    if len(anchors) > max_candidates:
        raise ValueError("candidate limit exceeded: raise Scale or cover a smaller patch")
    areas = _arrays(samples)[2]
    hits = list(_hit_arrays(samples, anchors, width, height, depth, min_normal_dot, mask))
    kept, counts = greedy_select(hits, areas, min_gain, max_placements)
    return Coverage(tuple(anchors[index] for index in kept), tuple(
        sample for sample, count in zip(samples, counts.tolist()) if count == 0
    ), float(areas.sum()))

def choose_layout(samples, grid, candidates, width, height, *, depth,
                  min_normal_dot, mask=None, min_gain=0.0, max_placements=2000, finish=None):
    """Keep the grid when it covers more area, breaking ties by part count. finish (if given)
    completes each layout before they are compared (plan_panel: closing enclosed gaps, so the
    parts it adds are counted in the choice)."""
    finish = finish or (lambda layout: layout)
    limits = {"depth": depth, "min_normal_dot": min_normal_dot, "mask": mask}
    greedy = solve(samples, candidates, width, height, min_gain=min_gain,
                   max_placements=max_placements, **limits)
    greedy = finish(greedy)
    if len(grid) > max_placements:
        return greedy
    covered = set()
    used = []
    for anchor, hits in zip(grid, _hit_arrays(samples, grid, width, height, **limits)):
        if len(hits):
            used.append(anchor)
            covered.update(hits.tolist())
    baseline = finish(Coverage(tuple(used), tuple(
        sample for index, sample in enumerate(samples) if index not in covered
    ), sum(sample.area for sample in samples)))

    def score(layout):
        # Each part has to pay for itself: it is worth min_gain of uncovered area.
        uncovered = sum(sample.area for sample in layout.uncovered)
        return uncovered + min_gain * len(layout.anchors), len(layout.anchors)

    return min(greedy, baseline, key=score)

