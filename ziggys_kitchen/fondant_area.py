"""Fondant: which faces of a mesh belong together (mesh selection, 2026-12-22). Numpy only.

Pick Area (fondant_pick.py) reads the clicked object once into a Surface and asks it: what does a
click here take in (grow), what does the brush touch (dab), which picked faces touch each other
(pieces), and which way do they face (outward).

Downloaded meshes are messy, so nothing here relies on shared vertices or tidy normals:

- Vertices are matched by position. A downloaded hull is often split along every edge: one Viper
  piece has 1000 open edges as it comes, 34 once its vertices are matched.
- Two faces that share an edge but wind opposite ways count as smooth when their surfaces are:
  the normal of one is turned over before the angle is measured.
- A face that lies exactly on another (a sheet modeled from both sides) never leads to its twin:
  growing on the front does not pick the back.
- A face without area (a sliver left by triangulation) passes a click through to the face behind
  it, as if it lay in the plane of its largest neighbor.

Speed: a Surface is made once per clicked object (about 0.5 s for 200,000 faces) and dropped when
picking ends. A click reuses the regions of the last limits; the brush only visits the faces it
touches.
"""

from math import pi

import numpy as np

from .fondant_uv import WELD, _components

FAN = 5                      # faces round one edge that are compared with each other
FLAT = 1e-12                 # share of the mesh's size squared below which a face has no area


def _matched(V):
    """One number per position. Two shifted grids, so that vertices a hair apart are matched
    wherever the grid lines fall."""
    size = float(np.ptp(V, axis=0).max(initial=0.0)) if len(V) else 0.0
    step = max(WELD, 2e-6 * size)
    pairs = []
    for shift in (0.0, 0.5):
        cells = np.floor(V / step + shift).astype(np.int64)
        order = np.lexsort(cells.T)
        same = (cells[order[1:]] == cells[order[:-1]]).all(1)
        pairs.append(np.stack([order[:-1][same], order[1:][same]], 1))
    label = _components(len(V), np.concatenate(pairs))
    return np.unique(label, return_inverse=True)[1].ravel()


class Surface:
    """The faces of one mesh and how they join.

    V: (n, 3) world vertices; start, total: each face's first corner and corner count, faces in
    order and without gaps; loops: the vertex of every corner; material: a number per face."""

    def __init__(self, V, start, total, loops, material=None):
        self.V = V = np.asarray(V, np.float64).reshape(-1, 3)
        self.start, self.total = np.asarray(start, np.int64), np.asarray(total, np.int64)
        self.loops = loops = np.asarray(loops, np.int64)
        self.count = count = len(self.start)
        self.material = np.zeros(count, np.int64) if material is None else np.asarray(material)
        self.owner = owner = np.repeat(np.arange(count), self.total)
        after = np.arange(len(loops)) + 1
        after[self.start + self.total - 1] = self.start
        self.spot = spot = _matched(V)[loops]              # matched vertex of every corner
        first = V[loops[self.start]][owner]
        cross = np.cross(V[loops] - first, V[loops[after]] - first)
        normal = np.add.reduceat(cross, self.start, axis=0) if count else np.empty((0, 3))
        double = np.linalg.norm(normal, axis=1)
        self.area = double / 2
        self.normal = normal / np.maximum(double, 1e-300)[:, None]
        self.center = np.stack([np.bincount(owner, V[loops, k], count) for k in range(3)], 1)
        self.center /= np.maximum(self.total, 1)[:, None]
        size = float(np.ptp(V, axis=0).max(initial=0.0)) if len(V) else 0.0
        self.solid = self.area > FLAT * size * size        # (the others have no surface)
        self._join(spot, spot[after])
        self._labels = {}
        self._sides = None

    def _join(self, a, b):
        """Pairs of faces that share an edge: left, right; turn (angle between them, radians); way
        (+1: they wind the same way round, -1: one is turned over); mate (same material)."""
        real = a != b
        a, b, face = a[real], b[real], self.owner[real]
        forward = a < b
        key = np.minimum(a, b) * (int(self.spot.max(initial=0)) + 1) + np.maximum(a, b)
        order = np.argsort(key, kind="stable")
        key, face, forward = key[order], face[order], forward[order]
        opens = np.r_[True, key[1:] != key[:-1]] if len(key) else np.zeros(0, bool)
        crowd = np.diff(np.r_[np.flatnonzero(opens), len(key)])[np.cumsum(opens) - 1]
        self.twin = twin = self._twins()
        made = []
        for apart in range(1, FAN + 1):
            same = np.flatnonzero(key[apart:] == key[:-apart])
            left, right = face[same], face[same + apart]
            opposed = forward[same] != forward[same + apart]
            # Two faces at an edge may wind either way; of more, only those that agree go together.
            keep = (left != right) & (opposed | (crowd[same] == 2)) & (twin[left] != twin[right])
            made.append((left[keep], right[keep], opposed[keep]))
        left, right, opposed = (np.concatenate(column) for column in zip(*made))
        way = np.where(opposed, 1, -1)
        normal = self._leaned(left, right, way)
        cosine = np.einsum("ij,ij->i", normal[left], normal[right]) * way
        self.left, self.right, self.way = left, right, way
        self.turn = np.arccos(np.clip(cosine, -1.0, 1.0))
        self.mate = self.material[left] == self.material[right]
        ends = np.concatenate([left, right])               # the same pairs, listed per face
        order = np.argsort(ends, kind="stable")
        self._from = np.searchsorted(ends[order], np.arange(self.count + 1))
        self._to = np.concatenate([right, left])[order]
        self._pair = np.tile(np.arange(len(left)), 2)[order]

    def _twins(self):
        """One number per face, the same for faces with exactly the same corners."""
        order = np.lexsort((self.spot, self.owner))
        corner = self.spot[order].astype(np.uint64)
        place = (np.arange(len(corner)) - np.repeat(self.start, self.total)).astype(np.uint64)
        with np.errstate(over="ignore"):                   # (a hash: it may wrap round)
            mixed = (corner + np.uint64(0x9E3779B97F4A7C15)) * (place * np.uint64(2) + np.uint64(
                0xBF58476D1CE4E5B9))
            mixed ^= mixed >> np.uint64(31)
            mixed *= np.uint64(0x94D049BB133111EB)
            mark = np.add.reduceat(mixed, self.start) if self.count else np.empty(0, np.uint64)
        return np.unique(np.stack([mark, self.total.astype(np.uint64)], 1), axis=0,
                         return_inverse=True)[1].ravel()

    def _leaned(self, left, right, way):
        """The normals, those of faces without area taken from their largest neighbor (a few steps,
        for slivers next to slivers)."""
        normal, area = self.normal.copy(), np.where(self.solid, self.area, 0.0)
        for _step in range(4):
            a, b, s = np.r_[left, right], np.r_[right, left], np.r_[way, way]
            wanting = (area[a] <= 0) & (area[b] > 0)
            if not wanting.any():
                break
            a, b, s = a[wanting], b[wanting], s[wanting]
            order = np.lexsort((area[b], a))
            last = order[np.r_[np.diff(a[order]) != 0, True]]
            normal[a[last]] = normal[b[last]] * s[last][:, None]
            area[a[last]] = area[b[last]]
        return normal

    # ------------------------------------------------------------ what a click or the brush takes
    def _open(self, angle, material):
        """Which pairs a selection may cross. angle: radians, None for any; material: stay on
        one."""
        passes = np.ones(len(self.left), bool) if angle is None else self.turn <= angle + 1e-6
        return passes & self.mate if material else passes

    def region(self, angle=None, material=False):
        """One number per face, the same for faces that can be reached from each other without
        crossing an edge sharper than `angle` (None: the whole loose piece) or, with material, into
        another material."""
        key = (None if angle is None else round(float(angle), 6), bool(material))
        if key not in self._labels:
            passes = self._open(angle, material)
            if len(self._labels) >= 4:
                self._labels.pop(next(iter(self._labels)))
            self._labels[key] = _components(
                self.count, np.stack([self.left[passes], self.right[passes]], 1))
        return self._labels[key]

    def grow(self, face, angle=None, material=False):
        """Every face of the same region as `face`, sorted."""
        label = self.region(angle, material)
        return np.flatnonzero(label == label[face])

    def dab(self, face, point, radius, angle=None, material=False, view=None):
        """The faces under a round brush: `face` itself and those with their center within `radius`
        of `point` that join it inside the brush, within the same limits as grow. view: direction
        of sight; faces turned away from it, unlike `face`, stay out (the brush does not reach
        round a thin edge)."""
        point, reach = np.asarray(point, np.float64), radius * radius
        seen, frontier = np.zeros(self.count, bool), np.array([face], np.int64)
        seen[face] = True
        side = np.ones(1)
        want = 0.0 if view is None else float(self.normal[face] @ np.asarray(view, np.float64))
        while len(frontier):
            counts = self._from[frontier + 1] - self._from[frontier]
            at = np.repeat(self._from[frontier] - np.r_[0, np.cumsum(counts)[:-1]], counts)
            at += np.arange(int(counts.sum()))
            other, pair, turned = self._to[at], self._pair[at], np.repeat(side, counts)
            turned = turned * self.way[pair]
            keep = ((self.center[other] - point) ** 2).sum(1) <= reach
            if angle is not None:
                keep &= self.turn[pair] <= angle + 1e-6
            if material:
                keep &= self.mate[pair]
            if view is not None:
                facing = self.normal[other] @ np.asarray(view, np.float64) * turned
                keep &= (facing * want >= 0) | ~self.solid[other]
            other, first = np.unique(other[keep], return_index=True)
            turned = turned[keep][first]
            fresh = ~seen[other]
            frontier, side = other[fresh], turned[fresh]
            seen[frontier] = True
        return np.flatnonzero(seen)

    # ------------------------------------------------------------ which way it faces
    @property
    def sides(self):
        """+1 or -1 per face: faces with the same number, in one connected piece, lie on the same
        side of it, whichever way each of them winds."""
        if self._sides is None:
            sides = np.zeros(self.count, np.int64)
            label = _components(self.count, np.stack([self.left, self.right], 1))
            frontier = np.flatnonzero(label == np.arange(self.count))     # one face per piece
            sides[frontier] = 1
            while len(frontier):
                counts = self._from[frontier + 1] - self._from[frontier]
                at = np.repeat(self._from[frontier] - np.r_[0, np.cumsum(counts)[:-1]], counts)
                at += np.arange(int(counts.sum()))
                other = self._to[at]
                side = np.repeat(sides[frontier], counts) * self.way[self._pair[at]]
                fresh = sides[other] == 0
                other, first = np.unique(other[fresh], return_index=True)
                sides[other] = side[fresh][first]
                frontier = other
            self._sides = sides
        return self._sides

    def toward(self, face, faces, view):
        """+1 or -1 for each of `faces`: does its own normal point to the side of the surface that
        is seen when looking along `view` at `face`?"""
        seen = -1 if float(self.normal[face] @ np.asarray(view, np.float64)) > 0 else 1
        return self.sides[faces] * self.sides[face] * seen

    # ------------------------------------------------------------ what was picked
    def pieces(self, faces):
        """The picked faces as groups that don't touch each other, not even at a corner; the
        largest surface first. Faces without area are left out."""
        faces = np.asarray(faces, np.int64)
        faces = faces[self.solid[faces]]
        if not len(faces):
            return []
        member = np.full(self.count, -1)
        member[faces] = np.arange(len(faces))
        corner = member[self.owner] >= 0
        at, spot = member[self.owner[corner]], self.spot[corner]
        order = np.argsort(spot, kind="stable")
        at, spot = at[order], spot[order]
        same = spot[1:] == spot[:-1]
        label = _components(len(faces), np.stack([at[:-1][same], at[1:][same]], 1))
        number = np.unique(label, return_inverse=True)[1].ravel()
        size = np.bincount(number, self.area[faces])
        return [faces[number == k] for k in np.argsort(-size, kind="stable").tolist()]

    def turned_over(self, faces, outward):
        """Which of `faces` have to be turned over so that all of them face outward. outward: +1
        or -1 per face, does its own normal point out. Every connected sheet takes the side most of
        its surface asks for; a lone twin of another picked face is dropped (False in the second
        result)."""
        faces, outward = np.asarray(faces, np.int64), np.asarray(outward)
        member = np.full(self.count, -1)
        member[faces] = np.arange(len(faces))
        both = (member[self.left] >= 0) & (member[self.right] >= 0)
        sheet = _components(len(faces), np.stack([member[self.left[both]],
                                                  member[self.right[both]]], 1))
        vote = np.bincount(sheet, outward * self.sides[faces] * self.area[faces], len(faces))
        side = np.where(vote[sheet] < 0, -1, 1)
        turned = self.sides[faces] * side < 0
        # Two layers of the same faces: both would get parts. One is enough if they face the same
        # way once turned.
        twin = self.twin[faces]
        normal = np.where(turned[:, None], -1, 1) * self.normal[faces]
        keep = np.ones(len(faces), bool)
        order = np.argsort(twin, kind="stable")
        a, b = order[:-1], order[1:]
        keep[b[(twin[a] == twin[b]) & (np.einsum("ij,ij->i", normal[a], normal[b]) > 0)]] = False
        return turned, keep

    def patch(self, faces, turned):
        """A mesh of its own from `faces`: V (n, 3), start and loops as in Surface, and the corner
        of this mesh each new corner came from (for UVs). turned: faces to turn over."""
        faces, turned = np.asarray(faces, np.int64), np.asarray(turned, bool)
        total = self.total[faces]
        start = np.r_[0, np.cumsum(total)[:-1]].astype(np.int64)
        place = np.arange(int(total.sum())) - np.repeat(start, total)
        back = np.repeat(turned, total)
        place = np.where(back, np.repeat(total, total) - 1 - place, place)
        corner = np.repeat(self.start[faces], total) + place
        used, loops = np.unique(self.loops[corner], return_inverse=True)
        return self.V[used], start, loops.ravel(), corner


def sharp_enough(degrees):
    """Radians of a Sharp Edges setting in degrees; None when it lets everything through."""
    return None if degrees >= 180 else max(0.0, degrees) * pi / 180
