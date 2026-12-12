"""Project triangulated panels onto footprint-spaced sampling grids."""

from dataclasses import replace
from math import ceil, cos, floor, hypot, sin

import numpy as np

from .fondant import Anchor, SurfaceSample, _dot, _hit_arrays, choose_layout, whole_count


def _subtract(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return y * w - z * v, z * u - x * w, x * v - y * u


def _unit(vector):
    length = hypot(hypot(*vector[:2]), vector[2])
    return tuple(value / length for value in vector)


ARRANGEMENTS = ("GRID", "ROWS", "FREE")


def plan_panel(vertices, triangles, width, height, *, overlap=0.05, rotation=0.0, mask=None,
               min_gain_fraction=0.1, arrangement="FREE", max_probes=100000):
    """Plan coverage for a single, gently curved, projectable panel in world space.

    rotation turns the whole layout (grid and parts) about the panel normal. mask is the
    part's real footprint shape (fondant.FootprintMask); without it the footprint is the
    full width x height rectangle. A placement must newly cover at least min_gain_fraction
    of the footprint's area. arrangement: GRID = the even grid only; ROWS = rows stay on the
    grid's rows, parts may slide along a row; FREE = parts may go anywhere (staggered)."""
    if arrangement not in ARRANGEMENTS:
        raise ValueError(f"Unknown arrangement {arrangement!r}")
    if min(width, height) <= 0 or not 0 <= overlap < 1:
        raise ValueError("Expected a positive footprint and overlap in [0, 1)")
    faces = []
    for indices in triangles:
        a, b, c = (vertices[index] for index in indices)
        normal = _cross(_subtract(b, a), _subtract(c, a))
        area = _dot(normal, normal)
        if area:
            faces.append((a, b, c, _unit(normal), area))
    if not faces:
        raise ValueError("The target needs faces (surface area)")

    seed = max(faces, key=lambda face: face[4])
    average = tuple(
        sum(face[3][axis] * face[4] ** 0.5 for face in faces) for axis in range(3)
    )
    normal = _unit(average) if any(average) else seed[3]
    origin = seed[0]
    reference = (1, 0, 0) if abs(normal[0]) < 0.9 else (0, 1, 0)
    tangent = _unit(_subtract(reference, tuple(_dot(reference, normal) * v for v in normal)))
    # Turn the layout frame itself, so the grid follows the rotated parts (0.12.25 feedback).
    side = _cross(normal, tangent)
    tangent = tuple(cos(rotation) * t + sin(rotation) * b for t, b in zip(tangent, side))
    bitangent = _cross(normal, tangent)
    min_dot = cos(0.65)
    if any(_dot(face[3], normal) < min_dot for face in faces):
        raise ValueError("The target must be one gently curved panel with consistent normals")

    projected = []
    for a, b, c, face_normal, _ in faces:
        uv = []
        for point in (a, b, c):
            delta = _subtract(point, origin)
            uv.append((_dot(delta, tangent), _dot(delta, bitangent)))
        projected.append((uv, (a, b, c), face_normal))
    low_x = min(x for uv, _, _ in projected for x, _ in uv)
    low_y = min(y for uv, _, _ in projected for _, y in uv)
    span_x = max(x for uv, _, _ in projected for x, _ in uv) - low_x
    span_y = max(y for uv, _, _ in projected for _, y in uv) - low_y

    def raster(spacing_x, spacing_y, limit, counts=None):
        nx, ny = counts or (max(1, ceil(span_x / spacing_x)), max(1, ceil(span_y / spacing_y)))
        if nx * ny > limit:
            raise ValueError("Surface too large for this part size: raise Scale or cover a smaller patch")
        dx, dy = span_x / nx, span_y / ny
        points = {}
        for uv, (a, b, c), face_normal in projected:
            (ax, ay), (bx, by), (cx, cy) = uv
            ux, uy = bx - ax, by - ay
            vx, vy = cx - ax, cy - ay
            determinant = ux * vy - uy * vx
            x_values, y_values = zip(*uv)
            i0 = max(0, ceil((min(x_values) - low_x) / dx - 0.500000001))
            j0 = max(0, ceil((min(y_values) - low_y) / dy - 0.500000001))
            i1 = min(nx - 1, floor((max(x_values) - low_x) / dx - 0.499999999))
            j1 = min(ny - 1, floor((max(y_values) - low_y) / dy - 0.499999999))
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    x = low_x + (i + 0.5) * dx - ax
                    y = low_y + (j + 0.5) * dy - ay
                    s = (x * vy - y * vx) / determinant
                    t = (ux * y - uy * x) / determinant
                    if min(s, t, 1 - s - t) < -1e-9:
                        continue
                    position = tuple(p + s * (q - p) + t * (r - p) for p, q, r in zip(a, b, c))
                    existing = points.get((i, j))
                    if existing is not None:
                        if abs(_dot(_subtract(position, existing[0]), normal)) > 1e-7:
                            raise ValueError("The target folds over itself (overlapping layers)")
                        continue
                    points[i, j] = position, face_normal
        return [(*points[key], dx * dy / _dot(points[key][1], normal)) for key in sorted(points)]

    def anchors(spacing_x, spacing_y, counts=None):
        result = []
        for position, face_normal, _ in raster(spacing_x, spacing_y, 20000, counts):
            local_bitangent = _unit(_cross(face_normal, tangent))
            local_tangent = _cross(local_bitangent, face_normal)
            result.append(Anchor(position, local_tangent, local_bitangent, face_normal))
        return tuple(result)

    samples = tuple(SurfaceSample(*point) for point in raster(width / 10, height / 10, max_probes))
    if not samples:
        raise ValueError("Could not sample this target at the current part size")
    # Overlap is a target: the nearest whole count of parts per span (D2-1 decision 4),
    # measured along the surface (a bent panel's 5.0 m chord is 5.24 m of surface), so that
    # parts still meet on a curved panel.
    surface_x, surface_y = _surface_spans(samples, origin, normal, tangent, bitangent,
                                          low_x, low_y, span_x, span_y, width / 10, height / 10)
    columns, rows = whole_count(surface_x, width, overlap), whole_count(surface_y, height, overlap)
    grid = anchors(0, 0, (columns, rows))
    if arrangement == "GRID":
        candidates = grid
    elif arrangement == "ROWS":   # same rows as the grid, so rows line up
        candidates = tuple(dict.fromkeys(grid + anchors(
            width / 3, 0, (max(1, ceil(span_x / (width / 3))), rows))))
    else:
        candidates = tuple(dict.fromkeys(grid + anchors(width / 3, height / 3)))
    footprint_area = width * height * (mask.fill if mask is not None else 1.0)
    cell = (span_x / max(1, ceil(span_x / (width / 10))), span_y / max(1, ceil(span_y / (height / 10))))
    limits = {"depth": min(width, height) * 0.08, "min_normal_dot": cos(0.35), "mask": mask}

    def key_of(position):
        delta = _subtract(position, origin)
        return (round((_dot(delta, tangent) - low_x) / cell[0] - 0.5),
                round((_dot(delta, bitangent) - low_y) / cell[1] - 0.5))

    result = choose_layout(samples, grid, candidates, width, height,
                         min_gain=footprint_area * min_gain_fraction, **limits,
                         finish=lambda layout: fill_enclosed(layout, samples, grid, width, height,
                                                             key_of, tangent, limits))
    return replace(result, tangent=tangent, cell=cell)


def _surface_spans(samples, origin, normal, tangent, bitangent, low_x, low_y, span_x, span_y,
                   step_x, step_y):
    """Longest run of surface along the layout's two directions (the longest sample row and
    column, each cell's projected size stretched by the surface slope), never less than the
    projected span."""
    nx, ny = max(1, ceil(span_x / step_x)), max(1, ceil(span_y / step_y))
    dx, dy = span_x / nx, span_y / ny
    pos = np.array([sample.position for sample in samples], np.float64) - origin
    nrm = np.array([sample.normal for sample in samples], np.float64)
    i = np.clip(np.floor((pos @ np.array(tangent) - low_x) / max(dx, 1e-12)), 0, nx - 1).astype(np.int64)
    j = np.clip(np.floor((pos @ np.array(bitangent) - low_y) / max(dy, 1e-12)), 0, ny - 1).astype(np.int64)
    up = np.maximum(nrm @ np.array(normal), 1e-6)
    stretch_x = np.sqrt(1 + ((nrm @ np.array(tangent)) / up) ** 2)
    stretch_y = np.sqrt(1 + ((nrm @ np.array(bitangent)) / up) ** 2)
    along = np.bincount(j, weights=dx * stretch_x, minlength=ny).max()
    across = np.bincount(i, weights=dy * stretch_y, minlength=nx).max()
    return max(span_x, float(along)), max(span_y, float(across))


def _enclosed(open_cells, cells):
    """Groups of open (uncovered) sample cells with target surface on every side: no cell
    of the group touches the target's edge or a hole in it (4-neighborhood)."""
    seen, groups = set(), []
    for start in open_cells:
        if start in seen:
            continue
        seen.add(start)
        group, stack, enclosed = [], [start], True
        while stack:
            i, j = stack.pop()
            group.append((i, j))
            for neighbor in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                if neighbor not in cells:
                    enclosed = False
                elif neighbor in open_cells and neighbor not in seen:
                    seen.add(neighbor)
                    stack.append(neighbor)
        if enclosed:
            groups.append(group)
    return groups


def fill_enclosed(result, samples, candidates, width, height, key_of, tangent, limits,
                  rounds=2, closes=0.9):
    """A gap with parts all round it gets one more part when one position of the current
    Arrangement closes at least `closes` of it, whatever Gap Fill says (user, 2026-12-10: "one
    more piece and it would have been completely covered"). Positions are the layout's even grid
    (the pattern a missing part belongs to) in every Arrangement: Rows' and Free's sliding
    positions also close the small gaps round parts leave, which cost more parts than Gap Fill
    100% (10 m, 1 m disc, Rows 50%: 273 parts against 243). The small gaps a round or odd part
    always leaves between its neighbours can't be closed by one layout position, so they still
    follow Gap Fill (filling every one of them nearly doubled the part count). Gaps touching the
    target's edge follow Gap Fill too. Only positions within a part's reach of an enclosed gap
    are tested (one footprint test each)."""
    if not result.uncovered:
        return result
    cells = {key_of(sample.position): index for index, sample in enumerate(samples)}
    open_cells = {key_of(sample.position) for sample in result.uncovered}
    areas = np.array([sample.area for sample in samples], np.float64)
    reach = hypot(width, height)
    spots = np.array([anchor.position for anchor in candidates], np.float64).reshape(-1, 3)
    hashed = [tuple(key) for key in np.floor(spots / reach).astype(np.int64).tolist()]
    added = []
    for _ in range(rounds):
        groups = _enclosed(open_cells, cells)
        if not groups or not len(spots):
            break
        label = np.full(len(samples), -1, np.int64)
        for number, group in enumerate(groups):
            label[[cells[key] for key in group]] = number
        sizes = np.bincount(label[label >= 0], weights=areas[label >= 0], minlength=len(groups))
        points = np.array([samples[index].position for index in np.flatnonzero(label >= 0)])
        near = set(map(tuple, np.floor(points / reach).astype(np.int64).tolist()))
        close = [index for index, key in enumerate(hashed) if any(
            (key[0] + dx, key[1] + dy, key[2] + dz) in near
            for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1))]
        best = {}
        tried = [candidates[index] for index in close]
        for anchor, hits in zip(tried, _hit_arrays(samples, tried, width, height, **limits)):
            inside = label[hits]
            mine = inside >= 0
            if not mine.any():
                continue
            gains = np.bincount(inside[mine], weights=areas[hits][mine], minlength=len(groups))
            for number in np.flatnonzero(gains >= closes * sizes).tolist():
                if gains[number] > best.get(number, (0.0,))[0]:
                    best[number] = float(gains[number]), anchor, hits
        if not best:
            break
        for _gain, anchor, hits in best.values():
            added.append(anchor)
            open_cells.difference_update(key_of(samples[i].position) for i in hits.tolist())
    if not added:
        return result
    return replace(result, anchors=result.anchors + tuple(added), filled=len(added), uncovered=tuple(
        sample for sample in result.uncovered if key_of(sample.position) in open_cells))


def plan_mesh(obj, depsgraph, width, height, **settings):
    """Read evaluated Blender triangles and plan a layout without changing the scene."""
    if obj.type != "MESH":
        raise ValueError("The target must be a mesh")
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        mesh.calc_loop_triangles()
        vertices = [tuple(evaluated.matrix_world @ vertex.co) for vertex in mesh.vertices]
        triangles = [tuple(triangle.vertices) for triangle in mesh.loop_triangles]
        return plan_panel(vertices, triangles, width, height, **settings)
    finally:
        evaluated.to_mesh_clear()


