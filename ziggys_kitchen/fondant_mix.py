"""Fondant: height steps for overlapping parts (2026-12-22).

Parts that lie in one plane and overlap would flicker. step_heights raises them apart by STEP
(the technique of the user's ship hulls, Highwind and Heart of Gold; numbers in design_fondant.md
"Phase C"). It runs once, at Place Parts: no handlers, timers or key maps.

(Mixed Sizes and Auto Turn, held here on 2026-12-22 and never released, were replaced by the cell
planner in fondant_surface.py the same day.)
"""

from collections import defaultdict
from dataclasses import replace

import numpy as np

STEP = 0.0011                # m between overlapping parts in one plane (the ships used 1.1-1.2 mm)
CLEAR = 0.0010               # m: closer than this counts as one plane


def step_heights(anchors, plate, faces=()):
    """Raise overlapping parts whose outer faces lie in one plane by whole STEPs, so no two of them
    share a height; the parts of a course along an edge (listed last) go over the rows they overlap.
    plate: the part's outer face at full size (fondant_surface.Plate); the whole
    footprint counts. faces: parts that are placed already (fondant_surface.Faces): they stay as they
    are, the new ones go over or between them. Returns (anchors, parts raised, highest raise in m)."""
    if not anchors or len(anchors) + sum(len(each.parts["size"]) for each in faces) < 2:
        return tuple(anchors), 0, 0.0
    names = "position", "tangent", "bitangent", "normal"
    groups = [(each.plate, [each.parts[name] for name in ("center", "along", "across", "normal")],
               each.parts["size"]) for each in faces if len(each.parts["size"])]
    groups.append((plate, [np.array([getattr(a, name) for a in anchors]) for name in names],
                   np.array([a.size for a in anchors])))
    there = sum(len(size) for _plate, _frame, size in groups[:-1])        # (they come first)
    count = there + len(anchors)
    pos, tan, bit, nrm = (np.concatenate([frame[k] for _plate, frame, _size in groups]) for k in range(4))
    half = np.concatenate([np.outer(size, face.size) / 2 for face, _frame, size in groups])
    middle = np.concatenate([np.outer(size, np.array(face.low) + np.array(face.size) / 2)   # of the
                             for face, _frame, size in groups])                             # footprint
    edge = np.r_[np.zeros(there, bool), [a.edge for a in anchors]].astype(bool)
    pos = pos + tan * middle[:, :1] + bit * middle[:, 1:]
    reach = 2 * float(np.hypot(half[:, 0], half[:, 1]).max())
    cells = np.floor(pos / reach).astype(np.int64)
    buckets = defaultdict(list)
    level = np.zeros(count, np.int64)
    for k in range(count):
        x, y, z = cells[k].tolist()
        near = [i for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                for i in buckets.get((x + dx, y + dy, z + dz), ())]
        buckets[x, y, z].append(k)
        if k < there or not near:
            continue
        near = np.array(near)
        delta = pos[near] - pos[k]
        apart = delta @ nrm[k]
        same = (nrm[near] @ nrm[k] > 0.99999) & (np.abs(apart) < CLEAR + STEP * (level[near] + 8))
        near, delta, apart = near[same], delta[same], apart[same]
        if not len(near):
            continue
        overlapping = np.ones(len(near), bool)    # separating axes: both parts' own two directions
        for axis in (np.broadcast_to(tan[k], delta.shape), np.broadcast_to(bit[k], delta.shape),
                     tan[near], bit[near]):
            def extent(which):
                return (np.abs(np.einsum("ij,ij->i", tan[which], axis)) * half[which, 0]
                        + np.abs(np.einsum("ij,ij->i", bit[which], axis)) * half[which, 1])
            distance = np.abs(np.einsum("ij,ij->i", delta, axis))
            overlapping &= distance < extent(np.full(len(near), k)) + extent(near) - 0.001
        heights = (apart + level[near] * STEP)[overlapping]
        if edge[k] and len(heights):
            under = heights[~edge[near][overlapping]]
            if len(under):                        # a course lies over the ends of the rows
                level[k] = max(0, int(np.ceil(under.max() / STEP + 1 - 1e-3)))
        while len(heights) and (np.abs(heights - level[k] * STEP) < CLEAR).any():
            level[k] += 1
    raised = [replace(a, position=tuple(p + n * float(level[k]) * STEP
                                        for p, n in zip(a.position, a.normal)))
              if level[k] else a for k, a in enumerate(anchors, there)]
    return tuple(raised), int((level > 0).sum()), float(level.max()) * STEP
