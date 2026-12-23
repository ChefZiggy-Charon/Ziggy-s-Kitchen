"""RETIRED 2026-12-22: tests the grid planner that cell fitting replaced (test_fondant_cellfit_1222.py).
Kept for reference; not collected (the name does not start with test_).

Run from the workspace with python zk_tests/fondant_bench.py."""

from itertools import product
from math import ceil, cos, pi, sin
from pathlib import Path
from importlib import import_module
import os
import sys
from types import ModuleType
from time import perf_counter


# Import the solver modules without running the Blender add-on initializer.
package = ModuleType("_fondant_bench")
package.__path__ = [os.environ.get("ZK_ADDON") or str(Path(__file__).absolute().parents[1] / "ziggys_kitchen")]
sys.modules[package.__name__] = package
fondant = import_module(".fondant", package.__name__)
surface = import_module(".fondant_surface", package.__name__)
Anchor = fondant.Anchor
SurfaceSample = fondant.SurfaceSample
W, H = 6.2, 4.3
TILE = (1.15, 0.85)
LIMITS = {"depth": 0.06, "min_normal_dot": cos(0.35)}


def position(u, v, curvature):
    if curvature == 0:
        return u, v, 0
    return sin(u * curvature) / curvature, v, (1 - cos(u * curvature)) / curvature


def frame(u, v, curvature):
    angle = u * curvature
    return Anchor(position(u, v, curvature), (cos(angle), 0, sin(angle)),
                  (0, 1, 0), (-sin(angle), 0, cos(angle)))


def grid(nx, ny, offset_x=0.5, offset_y=0.5):
    return (((i + offset_x) * W / nx, (j + offset_y) * H / ny)
            for i, j in product(range(nx), range(ny)))


def samples(nx, ny, curvature, offset_x=0.5, offset_y=0.5):
    for u, v in grid(nx, ny, offset_x, offset_y):
        anchor = frame(u, v, curvature)
        yield SurfaceSample(anchor.position, anchor.normal, W * H / (nx * ny))


def overhang(anchors, curvature):
    """Estimate tile area beyond the panel using 16x16 probes per placement."""
    outside = 0
    for anchor in anchors:
        u = anchor.position[0]
        if curvature:
            # Project the cylindrical panel boundaries onto this tile's tangent.
            far_x, _, far_z = position(W, 0, curvature)
            lower = -u * anchor.tangent[0] - anchor.position[2] * anchor.tangent[2]
            upper = ((far_x - u) * anchor.tangent[0]
                     + (far_z - anchor.position[2]) * anchor.tangent[2])
        else:
            lower, upper = -u, W - u
        for i, j in product(range(16), repeat=2):
            x = ((i + 0.5) / 16 - 0.5) * TILE[0]
            y = anchor.position[1] + ((j + 0.5) / 16 - 0.5) * TILE[1]
            outside += not (lower <= x <= upper and 0 <= y <= H)
    return outside * TILE[0] * TILE[1] / 256


def benchmark(curvature):
    training = tuple(samples(62, 43, curvature))
    validation = tuple(samples(101, 71, curvature, 0.37, 0.63))
    start = perf_counter()
    baseline = tuple(frame(u, v, curvature) for u, v in grid(
        ceil(W / (TILE[0] * 0.95)), ceil(H / (TILE[1] * 0.95))))
    baseline_ms = (perf_counter() - start) * 1000
    # Include the baseline and quarter-tile offsets for alternative placements.
    candidates = dict.fromkeys(baseline)
    for u, v in grid(24, 22):
        candidates[frame(u, v, curvature)] = None

    start = perf_counter()
    result = fondant.solve(training, tuple(candidates), *TILE, **LIMITS)
    solve_ms = (perf_counter() - start) * 1000
    for label, anchors, layout_ms in (
        ("grid", baseline, baseline_ms), ("greedy", result.anchors, solve_ms)
    ):
        covered = set().union(*fondant.footprint_hits(validation, anchors, *TILE, **LIMITS))
        missing = 100 * (1 - len(covered) / len(validation))
        print(f"{curvature:4.2f}  {label:6s}  {len(anchors):5d}  {missing:10.2f}%"
              f"  {overhang(anchors, curvature):8.3f}  {layout_ms:9.2f}")
        assert missing < 5, "Unexpected gaps in the panel fixture"


def check_solver_limits():
    solve = fondant.solve
    tile = frame(0, 0, 0)
    reachable = SurfaceSample((0, 0, 0), (0, 0, 1), 1)
    other_region = SurfaceSample((0, 0, 0), (0, 0, 1), 1, region=1)
    back_face = SurfaceSample((0, 0, 0), (0, 0, -1), 1)
    points = (reachable, other_region, back_face)
    result = solve(points, (tile, tile), *TILE, **LIMITS)
    assert result.anchors == (tile,)
    assert result.uncovered == (other_region, back_face)
    capped = solve(points, (tile,), *TILE, max_placements=0, **LIMITS)
    assert capped.anchors == () and capped.uncovered == points
    try:
        solve(points, (tile,), *TILE, max_candidates=0, **LIMITS)
    except ValueError as error:
        assert "candidate limit" in str(error)
    else:
        raise AssertionError("Candidate cap was ignored")



def check_panel_sampling():
    for curvature in (0, 0.12):
        columns = 12
        vertices = [position(i * W / columns, y, curvature)
                    for i in range(columns + 1) for y in (0, H)]
        triangles = [(i, i + 2, i + 3) if flip else (i, i + 3, i + 1)
                     for i in range(0, 2 * columns, 2) for flip in (True, False)]
        layout = surface.plan_panel(vertices, triangles, *TILE)
        assert len(layout.anchors) <= 36
        assert not layout.uncovered

    corners = [(0, 0, 0), (W, 0, 0), (W, H, 0), (0, H, 0)]
    coarse = surface.plan_panel(corners, [(0, 1, 2), (0, 2, 3)], *TILE)
    dense = surface.plan_panel(corners + [(0.1, 0.1, 0)],
                               [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)], *TILE)
    assert len(coarse.anchors) == len(dense.anchors) == 36
    assert not coarse.uncovered and not dense.uncovered

    rotated = surface.plan_panel(corners, [(0, 1, 2), (0, 2, 3)], *TILE, rotation=pi / 2)
    assert rotated.anchors and all(anchor.tangent[1] > 0.999 for anchor in rotated.anchors)
    assert abs(rotated.total_area - W * H) < 1e-8

    stacked = corners + [(x, y, 0.1) for x, y, _ in corners]
    try:
        surface.plan_panel(stacked, [(0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7)], *TILE)
    except ValueError as error:
        assert "overlapping layers" in str(error)
    else:
        raise AssertionError("Overlapping layers were accepted")


if __name__ == "__main__":
    check_panel_sampling()
    check_solver_limits()
    print("Curve  Method  Parts   Uncovered   Overhang  Layout ms")
    for curvature in (0, 0.12):
        benchmark(curvature)






