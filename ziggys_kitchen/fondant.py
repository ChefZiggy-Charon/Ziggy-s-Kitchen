"""Fondant's data: what the planner (fondant_surface) hands to the preview and Place Parts."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SurfaceSample:
    position: tuple
    normal: tuple
    area: float
    region: int = 0


@dataclass(frozen=True)
class Anchor:
    """One placed part: where the center of its outer face goes, its frame and its size."""
    position: tuple
    tangent: tuple           # along the part's length ...
    bitangent: tuple         # ... across it ...
    normal: tuple            # ... and outward
    region: int = 0          # UV island
    size: float = 1.0        # share of the full part (Scale); always uniform
    edge: bool = False       # one of a course along the open edge: it lies over the rows' ends


@dataclass(frozen=True)
class Coverage:
    anchors: tuple
    uncovered: tuple         # samples of the surface no part hides
    total_area: float
    gap_axes: object = None  # (len(uncovered), 2, 3) cell edge vectors per gap sample
    standoff: object = None  # (len(anchors),) most the surface lies below each outer face (m)
    info: dict = None        # islands, parts that stand off, sizes, warnings
