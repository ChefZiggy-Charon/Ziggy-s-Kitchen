"""The Broom (Ziggy's Kitchen tool): sweep out a whole room in one go.

Floors, walls, windows, doors, ceilings and any other part, for planetary
bases and corvette interiors alike. Grew out of NMS Util's Floor Creator.

- Footprint: Rectangle (N x M tiles, exact grid), Round (a diameter in tiles)
  or Outline (the outer loop of any mesh or curve you pick: faces, a bare
  edge loop or a Bezier circle all work).
- Round and Outline rooms follow the curve: straight runs get full walls,
  curved runs get half walls set on chords of the curve with as little
  overlap as possible (Wall Overlap lets more pieces overlap to hug the
  curve). Floors and ceilings fill the inside with full squares, then small
  squares, then full and small triangles chosen to cover the rest; triangles
  that overlap other tiles sit a centimetre higher so they don't flicker.
- Fewest Parts: neighbouring full floor tiles merge into one scaled-up tile
  (2x2, 3x3...), keeping the top or the bottom face level. Only One Part and
  Random floor patterns work with it.
- Walls: a style (solid, windows, alternate, upper windows, random), then
  any slot can be painted in the viewport as wall, window, doorway or open.
- Other parts (any part) go along the walls, in the corners or on floor tiles.
- Preview first (outlines in the viewport + a heads-up), one undo step per
  build. A room is a collection plus an empty that keeps its settings, so
  "Sweep Again" rebuilds it in place with new settings; Delete Room and
  Start Over clear things away.
- Two-storey warning: a room more than two standard wall heights tall
  (2 x 3.33 m) gets weather on planets and spacewalking on corvettes,
  whatever pieces it is made of. Checked on the plan and, on demand, on
  parts already in the scene.

Parts are placed in the game's frame: Base Builder parts have
matrix_world = Rx(90) @ game matrix (game Y is up), and a part's mesh is in
the game's local frame. Floors and triangles are centred on their origin;
walls stand on their origin (bottom centre) with their inside face towards
local -Z (the Base Builder's MIDDLE_IN snap point is at z = -0.15).

New parts are copies of a part already in the scene with the same ObjectID
(object.copy(): shares the mesh, keeps every custom property), or, when
there is none, one made by the NMS Base Builder's own build operator.
"""

import heapq
import json
import math
import random

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty,
                       PointerProperty, StringProperty)
from mathutils import Matrix, Vector

from . import core
from .chopping_board import BLOCKED_CATEGORIES, BLOCKED_SUBCATEGORIES, part_type, parts_table, search_parts

KEY = "broom"
TITLE = "The Broom"
PANEL_LABEL = TITLE                 # out of beta 0.11.18 (user, 2026-11-24)
ICON = 'MOD_BUILD'

# ---------------------------------------------------------------------------
# Game measurements (Base Builder snapping_info.json and the part models)
# ---------------------------------------------------------------------------
GRID = 5.3379         # floor and wall pitch: floor edges snap at +-2.66895 m
HALF = GRID / 2       # small floors, small triangles, half walls (HALF_WALLS EAST at 1.335)
STOREY = 3.33         # standard wall height: wall TOP snap point
FLOOR_LO, FLOOR_HI = -0.15, 0.15   # floor slab around its origin (C_FLOOR model)
PROP_UP = 0.26        # props sit this far above a floor's origin (GENERIC snap point)
WALL_DEPTH = 0.4
CUBE_GRID = 4.0       # cuboid rooms: CUBEFLOOR edges at +-2 m, CUBEWALL 4 m tall
STANDARD_WALL = STOREY
TWO_STOREY = 2 * STANDARD_WALL    # user rule 2026-11-18: taller than this = weather / spacewalking
TALL_TOLERANCE = 0.02
GLOBAL_RECT_POINTS = 40000   # rooms up to this many raster points look for gap strips across the whole floor
FILL_LIFT = 0.01      # triangles that overlap other tiles sit this much higher per layer
RING_SLIVER = 0.4    # m2: curved rooms: this little bare floor in a half-grid square beside the ring is left to it
PATCH_WALL = 0.05     # m: floor this close to the wall line is under the wall (thin timber walls are 12 cm)
RING_SHADOW = 1      # samples: floor this close to the ring is the ring's to close (Ring Scale), not patched
RING_GAP = -4        # raster mark: bare floor left for the ring to cover (Ring Scale), not for tiles
RING = 1000           # raster mark of the curve ring's triangles (covered; lifted last, above the squares)
BIG_BUILD = 500       # ask before making more parts than this in one go
MAX_TILES = 40
MAX_STOREYS = 10
MAX_LISTED = 50
SAMPLE = 0.3          # floor coverage is measured on points this far apart
CORNER_DEG = 25.0     # an outline turning more than this at a point has a corner there
STRAIGHT_TOL = 0.1    # a run whose points stay this close to its chord is straight
OUT_TOL = 0.3         # triangle corners may reach this far past the wall line (under the wall)
FEWEST_GAP = 1.5     # Fewest Parts: gap tiles up to 1.5 tiles a side (the floor part scaled)
OVERLAP_POINTS = 3   # tiles sharing an edge touch this many sample points; not an overlap
MIN_GAIN_POINTS = 3  # a gap-filling piece must cover at least this many bare sample points (0.27 m2)
OVERLAP_COST = 0.08   # ... counting each point it overlaps as this much less
RX90 = Matrix.Rotation(math.radians(90.0), 4, 'X')

FAMILIES = (
    ('W', "Wood"), ('M', "Metal"), ('C', "Concrete"), ('S', "Stone"),
    ('T', "Timber"), ('F', "Alloy"), ('B', "Salvaged"), ('CUBE', "Cuboid"),
)
SLOTS = ("floor_part", "accent_part", "ceiling_part", "small_floor_part", "tri_part", "small_tri_part",
         "wall_part", "window_part", "door_part", "half_wall_part", "half_window_part", "half_door_part",
         "power_door_part")
SLOT_LABELS = {"floor_part": "Floor", "accent_part": "Second Floor", "ceiling_part": "Ceiling",
               "small_floor_part": "Small Floor", "tri_part": "Triangle", "small_tri_part": "Small Triangle",
               "wall_part": "Wall", "window_part": "Window", "door_part": "Doorway",
               "half_wall_part": "Half Wall", "half_window_part": "Half Window", "half_door_part": "Half Doorway",
               "power_door_part": "Power Door"}
DIRS = ('N', 'E', 'S', 'W')
DIR_STEP = {'N': (0, 1), 'E': (1, 0), 'S': (0, -1), 'W': (-1, 0)}
# wall turn about game Y so the inside face (local -Z) looks into the room
DIR_TURN = {'N': 180.0, 'E': 90.0, 'S': 0.0, 'W': -90.0}
ROLES = ('WALL', 'WINDOW', 'DOOR', 'OPEN', 'GDOOR')


def family_parts(code):
    """{slot: ObjectID} a family fills in."""
    if code == 'CUBE':
        return {"floor_part": "CUBEFLOOR", "accent_part": "CUBEFLOOR", "ceiling_part": "CUBEFLOOR",
                "small_floor_part": "", "tri_part": "", "small_tri_part": "",
                "wall_part": "CUBEWALL", "window_part": "", "door_part": "",
                "half_wall_part": "", "half_window_part": "", "half_door_part": "", "power_door_part": ""}
    return {"floor_part": f"{code}_FLOOR", "accent_part": f"{code}_GFLOOR", "ceiling_part": f"{code}_FLOOR",
            "small_floor_part": f"{code}_FLOOR_Q", "tri_part": f"{code}_TRIFLOOR",
            "small_tri_part": f"{code}_TRIFLOOR_Q",
            "wall_part": f"{code}_WALL", "window_part": f"{code}_WALL_WINDOW", "door_part": f"{code}_DOOR",
            "half_wall_part": f"{code}_WALL_H", "half_window_part": "", "half_door_part": f"{code}_DOOR_H",
            "power_door_part": f"{code}_GDOOR"}


def _family_kind(pid):
    """(kind, size) of a family part from its name: 'floor', 'tri' or 'wall'."""
    for code, _label in FAMILIES[:-1]:
        if not pid.startswith(code + "_"):
            continue
        rest = pid[len(code) + 1:]
        if rest in ("FLOOR", "GFLOOR"):
            return 'floor', GRID
        if rest == "FLOOR_Q":
            return 'floor', HALF
        if rest == "TRIFLOOR":
            return 'tri', GRID
        if rest == "TRIFLOOR_Q":
            return 'tri', HALF
        if rest in ("WALL", "WALL_WINDOW", "DOOR", "GDOOR"):
            return 'wall', GRID
        if rest in ("WALL_H", "DOOR_H"):
            return 'wall', HALF
    if pid == "CUBEFLOOR":
        return 'floor', CUBE_GRID
    if pid == "CUBEWALL":
        return 'wall', CUBE_GRID
    return None, None


def tri_vertices(cx, cy, side, angle_deg):
    """Room-frame corners of an equilateral triangle part centred on (cx, cy)
    and turned by angle (its corners point at 60, 180 and 300 degrees + angle,
    like the game's TRIFLOOR: an edge midpoint on +X)."""
    r = side / math.sqrt(3.0)
    out = []
    for a in (60.0, 180.0, 300.0):
        t = math.radians(a + angle_deg)
        out.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    return out


def _known_box(pid):
    """Local box (lo, hi) of a family part from the game's snap data, or None."""
    kind, size = _family_kind(pid or "")
    if kind == 'floor':
        h = size / 2
        if pid == "CUBEFLOOR":
            return Vector((-h, -0.2, -h)), Vector((h, 0.2, h))
        return Vector((-h, FLOOR_LO, -h)), Vector((h, FLOOR_HI, h))
    if kind == 'tri':
        r = size / math.sqrt(3.0)
        return Vector((-r, FLOOR_LO, -size / 2)), Vector((r / 2, FLOOR_HI, size / 2))
    if kind == 'wall':
        height = CUBE_GRID if pid == "CUBEWALL" else STOREY
        return Vector((-size / 2, 0.0, -WALL_DEPTH / 2)), Vector((size / 2, height, WALL_DEPTH / 2))
    return None


# ---------------------------------------------------------------------------
# Parts in the scene
# ---------------------------------------------------------------------------

def is_part(obj):
    return obj is not None and part_type(obj) is not None and "GroupID" not in obj and "child_cache" not in obj


def example(pid, scene=None):
    """A placed part with this ObjectID (to copy and to measure)."""
    if not pid:
        return None
    scene = scene or bpy.context.scene
    for o in scene.objects:
        if o.type == 'MESH' and part_type(o) == pid and is_part(o):
            return o
    return None


def local_box(obj):
    lo = Vector((min(p[i] for p in obj.bound_box) for i in range(3)))
    hi = Vector((max(p[i] for p in obj.bound_box) for i in range(3)))
    return lo, hi


def part_box(pid, scene=None):
    """(lo, hi, measured) of a part in its own (game) frame: known family sizes
    first, then a placed example, else a 1 m box."""
    known = _known_box(pid)
    if known:
        return known[0], known[1], True
    ex = example(pid, scene)
    if ex is not None and len(ex.data.vertices):
        lo, hi = local_box(ex)
        return lo, hi, True
    return Vector((-0.5, 0.0, -0.5)), Vector((0.5, 1.0, 0.5)), False


# Walking surfaces of the family floors (game y of the upward faces, from the
# Base Builder's models, 2026-11-23): (top, main). top = the highest upward
# surface with at least a fifth of the biggest one's area (what a tile shows
# at its highest); main = the biggest upward surface (where you walk on a
# triangle). The bounding box misleads: T_TRIFLOOR_Q's box top equals
# T_FLOOR's, but its walking surface is 4 cm lower.
FLOOR_SURFACES = {
    "F_FLOOR": (0.12, 0.12), "F_FLOOR_Q": (0.15, 0.12), "F_TRIFLOOR": (0.17, 0.17), "F_TRIFLOOR_Q": (0.17, 0.17),
    "B_FLOOR": (0.16, 0.16), "B_FLOOR_Q": (0.15, 0.13), "B_TRIFLOOR": (0.16, 0.16), "B_TRIFLOOR_Q": (0.16, 0.13),
    "C_FLOOR": (0.15, 0.11), "C_FLOOR_Q": (0.20, 0.20), "C_TRIFLOOR": (0.24, 0.16), "C_TRIFLOOR_Q": (0.22, 0.18),
    "M_FLOOR": (0.19, 0.17), "M_FLOOR_Q": (0.20, 0.20), "M_TRIFLOOR": (0.22, 0.20), "M_TRIFLOOR_Q": (0.22, 0.20),
    "W_FLOOR": (0.25, 0.20), "W_FLOOR_Q": (0.21, 0.20), "W_TRIFLOOR": (0.24, 0.20), "W_TRIFLOOR_Q": (0.23, 0.20),
    "S_FLOOR": (0.16, 0.16), "S_FLOOR_Q": (0.13, 0.13), "S_TRIFLOOR": (0.15, 0.15), "S_TRIFLOOR_Q": (0.14, 0.14),
    "T_FLOOR": (0.13, 0.13), "T_FLOOR_Q": (0.13, 0.13), "T_TRIFLOOR": (0.14, 0.12), "T_TRIFLOOR_Q": (0.14, 0.09),
}
_surface_cache = {}


def floor_surface(pid, scene=None, which="top"):
    """Game-y height of a floor part's walking surface ('top' or 'main', see
    FLOOR_SURFACES): measured on a placed example's upward faces when there is
    one, else the table, else its box top."""
    ex = example(pid, scene)
    if ex is not None and ex.type == 'MESH' and len(ex.data.polygons):
        key = (pid, ex.data.name, len(ex.data.vertices))
        if key not in _surface_cache:
            bins = {}
            for poly in ex.data.polygons:
                if poly.normal.y > 0.9:
                    h = round(poly.center.y, 2)
                    bins[h] = bins.get(h, 0.0) + poly.area
            if bins:
                big = max(bins.values())
                main = max(bins.items(), key=lambda kv: (kv[1], -kv[0]))[0]
                top = max(h for h, a in bins.items() if a >= 0.2 * big)
                _surface_cache[key] = (top, main)
            else:
                _surface_cache[key] = None
        found = _surface_cache[key]
        if found is not None:
            return found[0] if which == "top" else found[1]
    if pid in FLOOR_SURFACES:
        return FLOOR_SURFACES[pid][0 if which == "top" else 1]
    return part_box(pid, scene)[1].y


def part_width(pid, scene=None):
    """Snap width of a part: the game's for family parts, else the model's."""
    kind, size = _family_kind(pid or "")
    if kind is not None:
        return size
    lo, hi, _m = part_box(pid, scene)
    return hi.x - lo.x


def tri_side(pid, scene=None):
    """Edge length of a triangle part (its model's extent along local Z)."""
    kind, size = _family_kind(pid or "")
    if kind == 'tri':
        return size
    lo, hi, _m = part_box(pid, scene)
    return max(hi.z - lo.z, 0.1)


def is_triangle(pid):
    kind, _size = _family_kind(pid or "")
    if kind == 'tri':
        return True
    row = parts_table().get(pid)
    return bool(row and len(row) >= 4 and row[3] == 'TRI')


def grid_pitch(s, scene=None):
    """Tile size: from the floor part, else the wall part, else the base grid."""
    for pid in (s.floor_part, s.ceiling_part, s.wall_part):
        if pid:
            _lo, _hi, measured = part_box(pid, scene)
            if measured:
                return max(part_width(pid, scene), 0.1)
    return GRID


def storey_height(s, scene=None):
    """Height of one storey: the wall part's height, else the standard 3.33 m."""
    for pid in (s.wall_part, s.half_wall_part, s.window_part, s.door_part):
        if pid:
            lo, hi, measured = part_box(pid, scene)
            if measured:
                return max(hi.y if abs(lo.y) < 0.05 else hi.y - lo.y, 0.1)
    return STOREY


def has_job(pid):
    """(True, why) for parts with a job in game (Chopping Board's BLOCK list)."""
    row = parts_table().get(pid)
    if not row:
        return False, ""
    cat, sub = row[1], row[2]
    if cat in BLOCKED_CATEGORIES or (cat, sub) in BLOCKED_SUBCATEGORIES:
        return True, sub or cat
    return False, ""


def builder_available():
    """True when the NMS Base Builder's build operator is registered."""
    return hasattr(bpy.types, "OBJECT_OT_list_build_operator")


# ---------------------------------------------------------------------------
# 2D geometry (room frame: +X east, +Y north, tile 0,0 centred on the origin)
# ---------------------------------------------------------------------------

def signed_area(poly):
    return 0.5 * sum(poly[k][0] * poly[k - 1][1] - poly[k - 1][0] * poly[k][1] for k in range(len(poly))) * -1


def ccw(poly):
    """The polygon counter-clockwise (interior on the left of each edge)."""
    return list(poly) if signed_area(poly) > 0 else list(reversed(poly))


def inside_mask(px, py, poly):
    """numpy: which points (px, py) lie inside the polygon (even-odd rule)."""
    import numpy as np
    res = np.zeros(px.shape, dtype=bool)
    n = len(poly)
    for k in range(n):
        x1, y1 = poly[k - 1]
        x2, y2 = poly[k]
        if y1 == y2:
            continue
        cond = (y1 > py) != (y2 > py)
        xin = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
        res ^= cond & (px < xin)
    return res


def edge_distance(px, py, poly):
    """numpy: distance from each point to the polygon outline."""
    import numpy as np
    best = np.full(px.shape, np.inf)
    for k in range(len(poly)):
        x1, y1 = poly[k - 1]
        x2, y2 = poly[k]
        dx, dy = x2 - x1, y2 - y1
        ll = dx * dx + dy * dy
        if ll == 0:
            d = np.hypot(px - x1, py - y1)
        else:
            t = np.clip(((px - x1) * dx + (py - y1) * dy) / ll, 0.0, 1.0)
            d = np.hypot(px - (x1 + t * dx), py - (y1 + t * dy))
        best = np.minimum(best, d)
    return best


def circle_loop(cx, cy, radius, n=96):
    return [(cx + radius * math.cos(2 * math.pi * k / n), cy + radius * math.sin(2 * math.pi * k / n))
            for k in range(n)]


def outline_loop(obj, anchor, depsgraph=None):
    """The outer loop of a mesh, curve or text object, in the anchor's XY
    plane: boundary edges of its faces, or its edges when it has none.
    Returns a counter-clockwise list of (x, y), or []."""
    if obj is None or obj.type not in {'MESH', 'CURVE', 'FONT', 'SURFACE'}:
        return []
    depsgraph = depsgraph or bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(depsgraph)
    try:
        me = ev.to_mesh()
    except RuntimeError:
        return []
    try:
        to_local = anchor.inverted() @ obj.matrix_world
        pts = [(to_local @ v.co).to_2d() for v in me.vertices]
        if me.polygons:
            count = {}
            for poly in me.polygons:
                for ek in poly.edge_keys:
                    count[ek] = count.get(ek, 0) + 1
            edges = [ek for ek, c in count.items() if c == 1]
        else:
            edges = [tuple(e.vertices) for e in me.edges]
    finally:
        ev.to_mesh_clear()
    adj = {}
    for a, b in edges:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    seen, loops = set(), []
    for start in adj:
        if start in seen:
            continue
        loop, prev, cur = [start], None, start
        seen.add(start)
        while True:
            nxt = [v for v in adj[cur] if v != prev]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            if cur == start or cur in seen:
                break
            seen.add(cur)
            loop.append(cur)
        if len(loop) >= 3:
            loops.append([(pts[i].x, pts[i].y) for i in loop])
    if not loops:
        return []
    best = max(loops, key=lambda lp: abs(signed_area(lp)))
    clean = [best[0]]
    for q in best[1:]:
        if math.hypot(q[0] - clean[-1][0], q[1] - clean[-1][1]) > 1e-4:
            clean.append(q)
    return ccw(clean)


# ---------------------------------------------------------------------------
# Picked tiles: the outer edge of a set of floor tiles
# ---------------------------------------------------------------------------

PICK_STEP = 0.05      # m: the picked tiles' outline is traced on a grid this fine


def _rdp(pts, eps):
    """Ramer-Douglas-Peucker on an open polyline."""
    if len(pts) < 3:
        return list(pts)
    (ax, ay), (bx, by) = pts[0], pts[-1]
    L = math.hypot(bx - ax, by - ay)
    best, idx = -1.0, 0
    for k in range(1, len(pts) - 1):
        x, y = pts[k]
        d = abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / L if L > 1e-9 else math.hypot(x - ax, y - ay)
        if d > best:
            best, idx = d, k
    if best <= eps:
        return [pts[0], pts[-1]]
    return _rdp(pts[:idx + 1], eps)[:-1] + _rdp(pts[idx:], eps)


def tiles_outline(polys, step=PICK_STEP):
    """The outer loops (counter-clockwise [(x, y)], biggest first: one per
    separate group of tiles) of the union of convex polygons (floor tiles
    seen from above): traced on a fine grid (cracks under two steps wide
    between tiles close up), then simplified."""
    import numpy as np
    if not polys:
        return []
    xs = [x for poly in polys for x, _y in poly]
    ys = [y for poly in polys for _x, y in poly]
    x0, y0 = min(xs) - 2 * step, min(ys) - 2 * step
    nx = int((max(xs) - x0) / step) + 3
    ny = int((max(ys) - y0) / step) + 3
    gx = x0 + (np.arange(nx) + 0.5) * step
    gy = y0 + (np.arange(ny) + 0.5) * step
    X, Y = np.meshgrid(gx, gy)
    mask = np.zeros(X.shape, dtype=bool)
    for poly in polys:
        px = [v[0] for v in poly]
        py = [v[1] for v in poly]
        i0 = max(int((min(px) - x0) / step) - 1, 0)
        i1 = min(int((max(px) - x0) / step) + 2, nx)
        j0 = max(int((min(py) - y0) / step) - 1, 0)
        j1 = min(int((max(py) - y0) / step) + 2, ny)
        sub = (slice(j0, j1), slice(i0, i1))
        mask[sub] |= inside_mask(X[sub], Y[sub], poly)

    def grow(m, inv=False):
        m = ~m if inv else m
        g = m.copy()
        g[1:, :] |= m[:-1, :]
        g[:-1, :] |= m[1:, :]
        g[:, 1:] |= m[:, :-1]
        g[:, :-1] |= m[:, 1:]
        return ~g if inv else g

    mask = grow(grow(mask), inv=True)              # close hairline cracks between tiles
    # directed boundary edges between grid corners, the inside on the left
    nxt = {}
    rows, cols = np.nonzero(mask)
    for j, i in zip(rows.tolist(), cols.tolist()):
        if j == 0 or not mask[j - 1, i]:
            nxt[(i, j)] = (i + 1, j)                  # bottom edge, left to right
        if i == nx - 1 or not mask[j, i + 1]:
            nxt[(i + 1, j)] = (i + 1, j + 1)          # right edge, upwards
        if j == ny - 1 or not mask[j + 1, i]:
            nxt[(i + 1, j + 1)] = (i, j + 1)          # top edge, right to left
        if i == 0 or not mask[j, i - 1]:
            nxt[(i, j + 1)] = (i, j)                  # left edge, downwards
    loops, seen = [], set()
    for start in list(nxt):
        if start in seen:
            continue
        loop, cur = [], start
        while cur not in seen and cur in nxt:
            seen.add(cur)
            loop.append(cur)
            cur = nxt[cur]
        if len(loop) >= 4:
            loops.append(loop)
    if not loops:
        return []
    pts_of = lambda lp: [(x0 + i * step, y0 + j * step) for i, j in lp]
    corners = [v for poly in polys for v in poly]
    out_loops = []
    # every outer loop (traced with the inside on the left: counter-clockwise,
    # positive area); clockwise ones are holes and are left out
    for lp in loops:
        pts = pts_of(lp)
        if signed_area(pts) <= 4 * step * step:
            continue
        out_loops.append(_clean_loop(pts, corners, step))
    out_loops = [lp for lp in out_loops if len(lp) >= 3]
    out_loops.sort(key=lambda lp: -abs(signed_area(lp)))
    return out_loops


def _clean_loop(best, corners, step):
    """A traced loop simplified: RDP, short corner-cutting edges merged, and
    each corner snapped to the nearest tile corner."""
    far = max(range(len(best)), key=lambda k: (best[k][0] - best[0][0]) ** 2 + (best[k][1] - best[0][1]) ** 2)
    eps = 1.5 * step
    simple = _rdp(best[:far + 1], eps)[:-1] + _rdp(best[far:] + [best[0]], eps)[:-1]
    loop = _merge_short_edges(simple, PICK_MIN_EDGE)
    snapped = []
    for x, y in loop:
        c = min(corners, key=lambda v: (v[0] - x) ** 2 + (v[1] - y) ** 2)
        snapped.append(c if math.hypot(c[0] - x, c[1] - y) <= 4 * step else (x, y))
    out = [snapped[0]]
    for v in snapped[1:]:
        if math.hypot(v[0] - out[-1][0], v[1] - out[-1][1]) > 1e-4:
            out.append(v)
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1e-4:
        out.pop()
    return ccw(out)


PICK_MIN_EDGE = 0.5   # m: a traced edge shorter than this is the grid rounding a corner


def _line_cross(a, b, c, d):
    """Intersection of the lines a-b and c-d, or None when parallel."""
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = a, b, c, d
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-9:
        return None
    t_ = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    return (x1 + t_ * (x2 - x1), y1 + t_ * (y2 - y1))


def _merge_short_edges(loop, min_len):
    """Replace each edge shorter than min_len by the corner where the edges
    either side of it meet (the traced grid cuts corners off slanted runs)."""
    pts = list(loop)
    while len(pts) > 3:
        n = len(pts)
        lens = [math.hypot(pts[(k + 1) % n][0] - pts[k][0], pts[(k + 1) % n][1] - pts[k][1]) for k in range(n)]
        k = min(range(n), key=lambda i: lens[i])
        if lens[k] >= min_len:
            break
        a, b = pts[k - 1], pts[k]
        c, d = pts[(k + 1) % n], pts[(k + 2) % n]
        x = _line_cross(a, b, c, d)
        if x is None or math.hypot(x[0] - b[0], x[1] - b[1]) > 3 * min_len:
            x = ((b[0] + c[0]) / 2, (b[1] + c[1]) / 2)
        j = (k + 1) % n
        pts[k] = x
        del pts[j]
    return pts


def picked_loops(s):
    """The picked outlines: [[(x, y)], ...] relative to Picked Origin (also
    reads the single loop 0.11.14 saved)."""
    try:
        data = json.loads(s.picked_loop or "[]")
    except (ValueError, TypeError):
        return []
    if data and isinstance(data[0][0], (int, float)):
        data = [data]
    return [[tuple(v) for v in lp] for lp in data if len(lp) >= 3]


def picked_copies(s, loop):
    """[(ObjectID, game matrix)] of the picked tiles whose centre is inside `loop`
    (room frame): what a Picked room's floors and ceilings copy. None when the
    room fills its outline instead (Copy Picked Tiles off, or a pick made before
    the tiles were remembered)."""
    if s.shape != 'PICKED' or not s.copy_tiles or not s.picked_tile_data:
        return None
    try:
        data = json.loads(s.picked_tile_data)
    except (ValueError, TypeError):
        return None
    out = []
    for pid, v in data:
        g = Matrix((v[0:4], v[4:8], v[8:12], v[12:16]))
        if loop and not _point_in(g.translation.x, -g.translation.z, loop):
            continue
        out.append((pid, g))
    return out or None


def picked_polys(objects, depsgraph=None, with_objects=False):
    """World XY outlines (convex hulls of the vertices seen from above) of the
    floor-like parts among `objects` (full, quarter and triangle floors), and
    their origins (and the objects)."""
    polys, origins, objs = [], [], []
    for obj in objects:
        if obj.type != 'MESH' or part_type(obj) is None:
            continue
        lo, hi = _world_box(obj)
        if not is_flat(lo, hi):
            continue
        m = obj.matrix_world
        pts = [(m @ v.co).to_2d() for v in obj.data.vertices]
        hull = _hull([(p_.x, p_.y) for p_ in pts])
        if len(hull) >= 3:
            polys.append(hull)
            origins.append(m.translation.copy())
            objs.append(obj)
    if with_objects:
        return polys, origins, objs
    return polys, origins


def _hull(pts):
    """Convex hull (counter-clockwise) of 2D points."""
    pts = sorted(set((round(x, 5), round(y, 5)) for x, y in pts))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p_ in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p_) <= 0:
            lower.pop()
        lower.append(p_)
    for p_ in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p_) <= 0:
            upper.pop()
        upper.append(p_)
    return lower[:-1] + upper[:-1]


# ---------------------------------------------------------------------------
# Walls along a loop
# ---------------------------------------------------------------------------

class Slot:
    """One wall position: centre (room frame), turn (degrees, inside face on
    the left of the run), width kind 'full' or 'half', index along its run."""
    __slots__ = ("x", "y", "turn", "kind", "index", "col", "odd")

    def __init__(self, x, y, turn, kind, index, odd=False):
        self.x, self.y, self.turn, self.kind, self.index = x, y, turn, kind, index
        self.odd = odd           # a straight run that isn't whole full walls: this piece is half or overlaps
        self.col = f"{round(x * 100)}:{round(y * 100)}"


def _turn_of(ax, ay, bx, by):
    return math.degrees(math.atan2(by - ay, bx - ax))


def _corners(loop):
    """Indices of loop points where it turns more than CORNER_DEG."""
    n = len(loop)
    out = []
    for k in range(n):
        ax, ay = loop[k - 1]
        bx, by = loop[k]
        cx, cy = loop[(k + 1) % n]
        a1 = math.atan2(by - ay, bx - ax)
        a2 = math.atan2(cy - by, cx - bx)
        d = abs((math.degrees(a2 - a1) + 180.0) % 360.0 - 180.0)
        if d > CORNER_DEG:
            out.append(k)
    return out


def _runs(loop):
    """Split a closed loop at its corners: [[points...]] each from one corner
    to the next (inclusive). A loop without corners is one closed run."""
    n = len(loop)
    cs = _corners(loop)
    if not cs:
        return [loop + [loop[0]]], False
    runs = []
    for a, b in zip(cs, cs[1:] + [cs[0] + n]):
        runs.append([loop[k % n] for k in range(a, b + 1)])
    return runs, True


def _is_straight(run):
    (ax, ay), (bx, by) = run[0], run[-1]
    L = math.hypot(bx - ax, by - ay)
    if L < 1e-6:
        return False
    for (x, y) in run[1:-1]:
        if abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / L > STRAIGHT_TOL:
            return False
    return True


def _resample(run, n):
    """n + 1 points at equal arc length along a polyline."""
    seg = [math.hypot(run[k + 1][0] - run[k][0], run[k + 1][1] - run[k][1]) for k in range(len(run) - 1)]
    total = sum(seg)
    out, k, acc = [], 0, 0.0
    for m in range(n + 1):
        target = total * m / n
        while k < len(seg) - 1 and acc + seg[k] < target:
            acc += seg[k]
            k += 1
        t = 0.0 if seg[k] == 0 else min(max((target - acc) / seg[k], 0.0), 1.0)
        out.append((run[k][0] + t * (run[k + 1][0] - run[k][0]), run[k][1] + t * (run[k + 1][1] - run[k][1])))
    return out


def loop_walls(loop, full_w, half_w, overlap=0.0, have_half=True):
    """Wall slots and the wall-line polygon (chord ends) for a closed loop.
    Straight runs: full walls, a half (or overlapping full) wall for what's
    left. Curved runs: half walls on equal chords, as few as fit (minimal
    overlap), or more when `overlap` asks pieces to overlap by that much."""
    runs, _has_corners = _runs(loop)
    slots, poly, curves, straights = [], [], [], []
    curve_w = half_w if have_half else full_w
    for run in runs:
        if _is_straight(run):
            (ax, ay), (bx, by) = run[0], run[-1]
            L = math.hypot(bx - ax, by - ay)
            ux, uy = (bx - ax) / L, (by - ay) / L
            turn = _turn_of(ax, ay, bx, by)
            nf = int(L / full_w + 0.02)
            rem = L - nf * full_w
            pieces = [((k + 0.5) * full_w, 'full', False) for k in range(nf)]
            if rem > 0.05:
                # the last piece ends flush at the corner and overlaps the one before
                kind = 'half' if (have_half and rem <= half_w + 0.05) else 'full'
                w = half_w if kind == 'half' else full_w
                pieces.append((L - w / 2 if nf else L / 2, kind, True))
            elif nf and nf * full_w > L:
                pieces[-1] = (L - full_w / 2, 'full', False)     # a hair long: the last one ends at the corner
            for k, (d, kind, odd) in enumerate(pieces):
                slots.append(Slot(ax + ux * d, ay + uy * d, turn, kind, k, odd))
            poly.append((ax, ay))
            straights.append(((ax, ay), (bx, by)))
        else:
            seg = sum(math.hypot(run[k + 1][0] - run[k][0], run[k + 1][1] - run[k][1]) for k in range(len(run) - 1))
            step = max(curve_w - max(overlap, 0.0), 0.25 * curve_w)
            n = max(1, math.ceil(seg / step - 1e-6))
            pts = _resample(run, n)
            for k in range(n):
                (ax, ay), (bx, by) = pts[k], pts[k + 1]
                slots.append(Slot((ax + bx) / 2, (ay + by) / 2, _turn_of(ax, ay, bx, by),
                                  'half' if have_half else 'full', k))
            poly += pts[:-1]
            curves.append((run, not _has_corners, pts))       # pts: the wall chords (Match Walls)
    return slots, poly, curves, straights


def rect_walls(cells, p):
    """Wall slots on the outer edges of a set of grid cells (one full wall each)."""
    slots = []
    for (i, j, d) in edges_of(cells):
        di, dj = DIR_STEP[d]
        x, y = i * p + di * p / 2, j * p + dj * p / 2
        along = i if d in ('N', 'S') else j
        slots.append(Slot(x, y, DIR_TURN[d], 'full', along))
    return slots


# ---------------------------------------------------------------------------
# Floors
# ---------------------------------------------------------------------------

class Tile:
    """One floor/ceiling piece: kind 'sq', 'sq_small', 'tri', 'tri_small';
    centre (room frame), turn (degrees), scale, lift (m), grid cell or None."""
    __slots__ = ("kind", "x", "y", "turn", "scale", "lift", "cell", "size")

    def __init__(self, kind, x, y, turn=0.0, scale=1, lift=0.0, cell=None, size=0.0):
        self.kind, self.x, self.y, self.turn, self.scale, self.lift, self.cell = kind, x, y, turn, scale, lift, cell
        self.size = size     # gap tiles: the square's side (the small part is scaled to it)


def rect_cells(nx, ny):
    return {(i, j) for i in range(nx) for j in range(ny)}


def edges_of(cells):
    """Boundary edges: (i, j, dir) where the neighbour in dir isn't a cell."""
    out = []
    for (i, j) in sorted(cells):
        for d in DIRS:
            di, dj = DIR_STEP[d]
            if (i + di, j + dj) not in cells:
                out.append((i, j, d))
    return out


def corners_of(cells):
    """Outer corner points (vi, vj) in tile units where the cell outline turns."""
    count = {}
    for (i, j, d) in edges_of(cells):
        if d == 'N':
            ends = ((i - 0.5, j + 0.5), (i + 0.5, j + 0.5))
        elif d == 'S':
            ends = ((i - 0.5, j - 0.5), (i + 0.5, j - 0.5))
        elif d == 'E':
            ends = ((i + 0.5, j - 0.5), (i + 0.5, j + 0.5))
        else:
            ends = ((i - 0.5, j - 0.5), (i - 0.5, j + 0.5))
        for v in ends:
            count.setdefault(v, set()).add('NS' if d in ('N', 'S') else 'EW')
    return sorted(v for v, kinds in count.items() if len(kinds) == 2)


class Raster:
    """Sample points over a polygon on a regular grid. layer: -2 outside,
    -1 bare floor, 0 a tile at floor level, k >= 1 a tile lifted k steps."""

    def __init__(self, poly):
        import numpy as np
        xs = [q[0] for q in poly]
        ys = [q[1] for q in poly]
        # symmetric about the outline's box centre, so a symmetric room
        # (round) is sampled, and so filled, the same way on every side
        hx = math.ceil((max(xs) - min(xs)) / 2 / SAMPLE) + 2
        hy = math.ceil((max(ys) - min(ys)) / 2 / SAMPLE) + 2
        self.x0 = (min(xs) + max(xs)) / 2 - hx * SAMPLE
        self.y0 = (min(ys) + max(ys)) / 2 - hy * SAMPLE
        self.nx, self.ny = 2 * hx, 2 * hy
        gx = self.x0 + (np.arange(self.nx) + 0.5) * SAMPLE
        gy = self.y0 + (np.arange(self.ny) + 0.5) * SAMPLE
        self.X, self.Y = np.meshgrid(gx, gy)
        inside = inside_mask(self.X, self.Y, poly)
        self.layer = np.where(inside, -1, -2)
        self.ring = np.zeros(self.layer.size, dtype=bool)    # points under the curve ring

    def window(self, xmin, xmax, ymin, ymax):
        # points whose centre lies within [min, max]
        i0 = max(math.ceil((xmin - self.x0) / SAMPLE - 0.5), 0)
        i1 = min(math.floor((xmax - self.x0) / SAMPLE - 0.5) + 1, self.nx)
        j0 = max(math.ceil((ymin - self.y0) / SAMPLE - 0.5), 0)
        j1 = min(math.floor((ymax - self.y0) / SAMPLE - 0.5) + 1, self.ny)
        return slice(j0, j1), slice(i0, i1)

    def square(self, cx, cy, h, grow=-0.55):
        """(rows, cols) slice of the points inside an axis-aligned square,
        grown (or shrunk, the default for testing) by `grow` sample steps."""
        e = SAMPLE * grow
        return self.window(cx - h - e, cx + h + e, cy - h - e, cy + h + e)

    def convex(self, verts):
        """Flat indices of the points inside a convex polygon (any winding)."""
        import numpy as np
        xs = [v[0] for v in verts]
        ys = [v[1] for v in verts]
        sj, si = self.window(min(xs), max(xs), min(ys), max(ys))
        X, Y = self.X[sj, si], self.Y[sj, si]
        neg = np.zeros(X.shape, dtype=bool)
        pos = np.zeros(X.shape, dtype=bool)
        for k in range(len(verts)):
            (x1, y1), (x2, y2) = verts[k - 1], verts[k]
            d = (x2 - x1) * (Y - y1) - (y2 - y1) * (X - x1)
            neg |= d < 0
            pos |= d > 0
        jj, ii = np.nonzero(~(neg & pos))
        return (jj + sj.start) * self.nx + (ii + si.start)

    triangle = convex

    def put_tile(self, flat):
        """Mark a tile's points and return its lift: 0 when it overlaps
        nothing (a few points along a shared edge don't count), else the
        lowest step that none of the tiles it overlaps uses."""
        import numpy as np
        lay = self.layer.reshape(-1)
        if not len(flat):
            return 0.0
        vals = lay[flat]
        # the curve ring sits above whatever is here, and squares overlapping
        # only under it can't be seen fighting: neither counts
        under = vals[(vals >= 0) & (vals < RING) & ~self.ring[flat]]
        if len(under) <= OVERLAP_POINTS:
            lay[flat[vals == -1]] = 0
            return 0.0
        used = set(np.unique(under).tolist())
        level = 1
        while level in used:
            level += 1
        lay[flat[vals != -2]] = level
        return FILL_LIFT * level


def _strip(run, closed, side, accuracy=1.0, pts=None, scale=1.0):
    """Alternating triangles along a curved run, bases on the wall line:
    [(cx, cy, angle)]. `accuracy` sets how many: 1 = one per triangle side of
    run, 2 = twice as many (shorter chords, overlapping, hugging the curve),
    0.5 = half (gaps the gap fill covers). `pts` (the wall chord ends) puts
    one triangle on each wall piece instead (Match Walls)."""
    if pts is None or len(pts) < 2:
        seg = sum(math.hypot(run[k + 1][0] - run[k][0], run[k + 1][1] - run[k][1]) for k in range(len(run) - 1))
        n = max(1, math.ceil(seg * max(accuracy, 0.1) / side - 1e-6))
        pts = _resample(run, n)
    n = len(pts) - 1
    big = side * scale        # Ring Scale: bigger triangles, bases still on the wall line, reaching further in
    inr, cir = big / (2 * math.sqrt(3.0)), big / math.sqrt(3.0)
    out, normals = [], []
    for k in range(n):
        (ax, ay), (bx, by) = pts[k], pts[k + 1]
        L = math.hypot(bx - ax, by - ay) or 1.0
        nx, ny = -(by - ay) / L, (bx - ax) / L          # into the room (loop is counter-clockwise)
        normals.append((nx, ny))
        out.append(((ax + bx) / 2 + nx * inr, (ay + by) / 2 + ny * inr, math.degrees(math.atan2(-ny, -nx))))
    inner = range(n) if closed else range(1, n)
    for k in inner:
        (n1x, n1y), (n2x, n2y) = normals[k - 1], normals[k]
        mx, my = n1x + n2x, n1y + n2y
        L = math.hypot(mx, my) or 1.0
        mx, my = mx / L, my / L
        x, y = pts[k]
        out.append((x + mx * cir, y + my * cir, math.degrees(math.atan2(my, mx))))
    return out


class Frame:
    """The floor grid: cell (i, j) is centred at origin + i*p*u + j*p*v,
    turned by `turn` degrees (u = its +X, v = its +Y)."""
    __slots__ = ("ox", "oy", "turn", "ux", "uy")

    def __init__(self, ox=0.0, oy=0.0, turn=0.0):
        self.ox, self.oy, self.turn = ox, oy, turn
        t = math.radians(turn)
        self.ux, self.uy = math.cos(t), math.sin(t)

    def xy(self, a, b, p):
        """Room-frame point of grid coordinates (a, b) in tiles."""
        return (self.ox + (a * self.ux - b * self.uy) * p, self.oy + (a * self.uy + b * self.ux) * p)

    def ab(self, x, y, p):
        dx, dy = x - self.ox, y - self.oy
        return ((dx * self.ux + dy * self.uy) / p, (-dx * self.uy + dy * self.ux) / p)


def _free_square(r, cx, cy, size, turn):
    """True when a square (shrunk by half a sample) holds only bare floor."""
    e = SAMPLE * 0.55
    inner = size - 2 * e
    flat = r.convex(square_vertices(cx, cy, inner, turn))
    need = 0.8 * (inner / SAMPLE) ** 2
    if len(flat) < need:
        return False
    return bool((r.layer.reshape(-1)[flat] == -1).all())


def _mark_square(r, cx, cy, size, turn):
    flat = r.convex(square_vertices(cx, cy, size + SAMPLE, turn))
    lay = r.layer.reshape(-1)
    v = lay[flat]
    lay[flat[v == -1]] = 0


def _grid_squares(r, poly, frame, p, size_tiles=1.0):
    """Grid cells (in tiles of size p*size_tiles) that fit whole, for one frame."""
    q = p * size_tiles
    abs_ = [frame.ab(x, y, q) for x, y in poly]
    i0 = math.floor(min(a for a, _b in abs_)) - 1
    i1 = math.ceil(max(a for a, _b in abs_)) + 1
    j0 = math.floor(min(b for _a, b in abs_)) - 1
    j1 = math.ceil(max(b for _a, b in abs_)) + 1
    out = []
    for i in range(i0, i1 + 1):
        for j in range(j0, j1 + 1):
            x, y = frame.xy(i, j, q)
            if _free_square(r, x, y, q, frame.turn):
                out.append((i, j, x, y))
    return out


def best_frame(poly, p, straights, centre=None):
    """The grid that fits the most whole tiles: lined up with one of the
    longest straight runs (a tile flush in its corner, from either end), or
    for a round room centred on, or offset half a tile from, the centre."""
    cands = []
    for (a, b) in sorted(straights, key=lambda ab: -math.hypot(ab[1][0] - ab[0][0], ab[1][1] - ab[0][1]))[:4]:
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        nx, ny = -uy, ux
        turn = math.degrees(math.atan2(uy, ux))
        for start, sign in ((a, 1.0), (b, -1.0)):
            ox = start[0] + sign * ux * p / 2 + nx * p / 2
            oy = start[1] + sign * uy * p / 2 + ny * p / 2
            cands.append(Frame(ox, oy, turn))
    if centre is not None:
        cands += [Frame(centre[0], centre[1]), Frame(centre[0] + p / 2, centre[1] + p / 2)]
    if not cands:
        cands = [Frame()]
    if len(cands) == 1:
        return cands[0]
    r = Raster(poly)
    return max(cands, key=lambda f: len(_grid_squares(r, poly, f, p)))


def _square_fits(poly, cx, cy, size, tol=OUT_TOL):
    """A square (grid turn) whose corners and edge midpoints are inside the
    polygon or at most `tol` past its outline (under the wall)."""
    import numpy as np
    h = size / 2
    xs = np.array([cx - h, cx + h, cx + h, cx - h, cx, cx + h, cx, cx - h])
    ys = np.array([cy - h, cy - h, cy + h, cy + h, cy - h, cy, cy + h, cy])
    return bool((inside_mask(xs, ys, poly) | (edge_distance(xs, ys, poly) <= tol)).all())


def _largest_rect(mask):
    """(r0, r1, c0, c1) of the largest all-True rectangle in a 2D bool array
    (rows r0..r1-1, columns c0..c1-1), or None."""
    rows, cols = mask.shape
    heights = [0] * cols
    best, out = 0, None
    for r in range(rows):
        row = mask[r]
        for c in range(cols):
            heights[c] = heights[c] + 1 if row[c] else 0
        stack = []
        for c in range(cols + 1):
            hgt = heights[c] if c < cols else 0
            start = c
            while stack and stack[-1][1] >= hgt:
                start, sh = stack.pop()
                area = sh * (c - start)
                if area > best:
                    best, out = area, (r - sh + 1, r + 1, start, c)
            stack.append((start, hgt))
    return out


def _gap_tiles(x0, x1, y0, y1, p, poly, use_small, max_t=None, centre=(0.0, 0.0)):
    """Squares of one size covering a gap rectangle with the fewest tiles:
    the side is the rectangle's short side split into as few pieces as stay
    under `max_t` (a full tile; 1.5 tiles with Fewest Parts), never under half a tile (thinner gaps get half tiles
    pushed against the side that keeps them inside the walls). Spread evenly
    along the long side, overlapping a little where they must."""
    W, H = x1 - x0, y1 - y0
    short, long_ = min(W, H), max(W, H)
    floor_t = p / 2          # never under half a tile (the small part, or the floor part scaled)
    k = max(1, math.ceil(short / (max_t or p) - 1e-6))
    t = max(short / k, floor_t)

    def spread(a0, a1, n):
        if n == 1:
            return [(a0 + a1) / 2]
        return [a0 + t / 2 + m * (a1 - a0 - t) / (n - 1) for m in range(n)]

    n_long = max(1, math.ceil(long_ / t - 1e-6))
    n_short = max(1, math.ceil(short / t - 1e-6))
    if W <= H:
        push = [[x0 + t / 2], [x1 - t / 2]]      # a thin strip: the tile overhangs towards the room's centre
        if (x0 + x1) / 2 < centre[0]:
            push.reverse()
        xs_opts = [spread(x0, x1, n_short)] if t <= W + 1e-6 else push + [[(x0 + x1) / 2]]
        ys = spread(y0, y1, n_long)
        for xs in xs_opts:
            if all(_square_fits(poly, x, y, t) for x in xs for y in ys):
                return [(x, y, t) for x in xs for y in ys]
    else:
        push = [[y0 + t / 2], [y1 - t / 2]]
        if (y0 + y1) / 2 < centre[1]:
            push.reverse()
        ys_opts = [spread(y0, y1, n_short)] if t <= H + 1e-6 else push + [[(y0 + y1) / 2]]
        xs = spread(x0, x1, n_long)
        for ys in ys_opts:
            if all(_square_fits(poly, x, y, t) for x in xs for y in ys):
                return [(x, y, t) for x in xs for y in ys]
    return []


def fill_polygon(poly, p, use_small, tri_sizes, curves=(), straights=(), frame=None, accuracy=1.0,
                 match_walls=False, max_gap=1.0, ring_scale=1.0):
    """Tiles covering a polygon, all square tiles on the grid's turn (never
    turned to fit a gap):
    1. every whole grid square that fits inside the wall line;
    2. along curves, a ring of triangles (bases on the wall line), skipping
       those the squares already cover;
    3. in each grid cell, the gaps left: rectangles filled with one size of
       square each (the small part scaled), the fewest that cover it, never
       under half a tile; overlapping tiles are lifted;
    4. triangles only for what squares can't reach (slanted edges).
    `accuracy` / `match_walls` set the ring's pieces (_strip); `max_gap` is
    the largest gap tile in tiles (1.5 with Fewest Parts: gaps are then looked
    for over a two-tile window so one scaled tile can cover more).
    Works in the grid's own frame. Returns (tiles, info)."""
    import numpy as np
    frame = frame or Frame()
    loc = [frame.ab(x, y, 1.0) for x, y in poly]
    r = Raster(loc)
    lay = r.layer.reshape(-1)
    out = []         # tiles in frame coordinates
    xs = [q[0] for q in loc]
    ys = [q[1] for q in loc]
    i0, i1 = math.floor(min(xs) / p) - 1, math.ceil(max(xs) / p) + 1
    j0, j1 = math.floor(min(ys) / p) - 1, math.ceil(max(ys) / p) + 1
    full = set()
    for i in range(i0, i1 + 1):
        for j in range(j0, j1 + 1):
            if _square_fits(loc, i * p, j * p, p):
                full.add((i, j))
    if max_gap > 1.0:
        # Fewest Parts: a whole tile on a corner of the block grows (up to
        # max_gap, 1.5x) out into the gap beyond it, when the bigger square
        # still fits inside the walls and only covers cells no whole tile has
        g = max_gap
        off = (g - 1.0) * p / 2
        for (i, j) in sorted(full):
            for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                if any(c in full for c in ((i + sx, j), (i, j + sy), (i + sx, j + sy))):
                    continue
                cx, cy = i * p + sx * off, j * p + sy * off
                if _square_fits(loc, cx, cy, g * p):
                    full.discard((i, j))
                    _mark_square(r, cx, cy, g * p, 0.0)
                    out.append(Tile('sq_small', cx, cy, 0.0, 1, 0.0, None, g * p))
                    break
    for (i, j) in sorted(full):
        _mark_square(r, i * p, j * p, p, 0.0)
        out.append(Tile('sq', i * p, j * p, 0.0, cell=(i, j)))
    # inner corners of the block of whole tiles: a half tile tucked into each
    # corner two whole tiles make, before anything else fills that cell, so
    # every such corner (round rooms: all four) is done the same way
    q = p / 2
    notch = []
    for (i, j) in sorted({(i + di, j + dj) for (i, j) in full for di in (-1, 0, 1) for dj in (-1, 0, 1)} - full):
        for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            if (i + sx, j) in full and (i, j + sy) in full:
                cx, cy = i * p + sx * (p - q) / 2, j * p + sy * (p - q) / 2
                if _square_fits(loc, cx, cy, q) and _free_square(r, cx, cy, q, 0.0):
                    _mark_square(r, cx, cy, q, 0.0)
                    notch.append(Tile('sq_small', cx, cy, 0.0, 1, 0.0, None, q))
    out += notch
    tri_sorted = sorted(tri_sizes, key=lambda t: t[1])
    ring = []        # (tile, flat): the whole ring along curves, lifted after everything else
    if tri_sorted:
        kind, side = tri_sorted[0]
        for curve in curves:
            run, closed = curve[0], curve[1]
            wall_pts = curve[2] if match_walls and len(curve) > 2 else None
            run_l = [frame.ab(x, y, 1.0) for x, y in run]
            pts_l = [frame.ab(x, y, 1.0) for x, y in wall_pts] if wall_pts else None
            for cx, cy, ang in _strip(run_l, closed, side, accuracy, pts_l, ring_scale):
                # the full border of alternating triangles, never skipped (user,
                # 2026-11-21): it sits 1 cm above the squares it overlaps
                flat = r.convex(tri_vertices(cx, cy, side * ring_scale, ang))
                if not len(flat):
                    continue
                lay[flat[lay[flat] == -1]] = RING
                r.ring[flat] = True
                tile = Tile(kind, cx, cy, ang, ring_scale, FILL_LIFT)
                out.append(tile)
                ring.append((tile, flat))
    # gaps, cell by cell: rectangles of bare floor, each filled with one tile size.
    # A rectangle found on the sample grid is grown half a sample (to where the
    # bare floor really ends) and snapped onto a tile edge or a wall corner
    # line when one is that close, so gap tiles meet the full tiles exactly.
    lines_x = sorted({(k + 0.5) * p for k in range(i0 - 1, i1 + 1)} | {round(x, 4) for x in xs})
    lines_y = sorted({(k + 0.5) * p for k in range(j0 - 1, j1 + 1)} | {round(y, 4) for y in ys})
    for tl in notch:
        lines_x.extend((tl.x - q / 2, tl.x + q / 2))
        lines_y.extend((tl.y - q / 2, tl.y + q / 2))

    wall_x = sorted({round(x, 4) for x in xs})
    wall_y = sorted({round(y, 4) for y in ys})

    def snap(v, lines, grow, walls=None):
        # v is a sample-cell edge: the real edge of the bare floor lies from
        # half a sample inside it to a sample outside (tiles are marked half a
        # sample wide). Beyond the edge is the wall: snap to a wall line only
        # (a tile line just inside it would leave a strip along the wall);
        # else to the nearest tile edge / tile line in that range
        cands = walls if walls else lines
        best = None
        for q_ in cands:
            d = (q_ - v) * grow                  # > 0: outwards
            if -SAMPLE / 2 - 0.02 <= d <= SAMPLE + 0.05 and (best is None or abs(d) < abs(best[0])):
                best = (d, q_)
        if best is None and walls:
            return snap(v, lines, grow)
        return best[1] if best is not None else v + grow * SAMPLE / 2

    def beyond_wall(rows, cols):
        """True when the samples just past a rectangle edge are mostly outside the room."""
        block = r.layer[rows, cols]
        return block.size > 0 and float((block == -2).mean()) > 0.5

    mid = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    if curves:
        # curved rooms: then every half tile on the half grid (lined up with the
        # whole tiles) that fits inside the walls and still has bare floor
        # under it (not all hidden by the ring), so the stepped edge along a curve is
        # filled with half tiles tucked against each other and the whole
        # tiles, the same way all round; scaled gap tiles take what's left
        xs_l = [q_[0] for q_ in loc]
        ys_l = [q_[1] for q_ in loc]
        snap_lay = lay.copy()          # decide every square on the floor as it was (order-free, symmetric)
        m0, m1 = math.floor(min(xs_l) / q) - 1, math.ceil(max(xs_l) / q) + 1
        n0, n1 = math.floor(min(ys_l) / q) - 1, math.ceil(max(ys_l) / q) + 1
        for a in range(m0, m1 + 1):
            for b in range(n0, n1 + 1):
                cx, cy = (a + 0.5) * q, (b + 0.5) * q
                if (round(cx / p), round(cy / p)) in full:
                    continue            # inside a whole tile
                flat = r.convex(square_vertices(cx, cy, q - 2 * SAMPLE, 0.0))   # clear of the neighbours' margins
                if not len(flat):
                    continue
                bare = snap_lay[flat] == -1
                if not bare.any():
                    continue
                full_sq = r.convex(square_vertices(cx, cy, q, 0.0))
                if (int((snap_lay[full_sq] == -1).sum()) * SAMPLE * SAMPLE <= RING_SLIVER
                        and r.ring[full_sq].any()):
                    # mostly under the ring: the sliver left is the ring's to
                    # close (Ring Scale), not a job for a tile hidden under it
                    whole_sq = r.convex(square_vertices(cx, cy, q + SAMPLE, 0.0))
                    lay[whole_sq[lay[whole_sq] == -1]] = RING_GAP
                    continue
                if not _square_fits(loc, cx, cy, q):
                    continue
                if not len(flat):
                    continue
                v = lay[flat]
                if ((v >= 0) & (v < RING)).any():
                    continue            # mostly under the ring, or on another tile
                lift = r.put_tile(r.convex(square_vertices(cx, cy, q + SAMPLE, 0.0)))
                out.append(Tile('sq_small', cx, cy, 0.0, 1, lift, None, q))
                lines_x.extend((cx - q / 2, cx + q / 2))
                lines_y.extend((cy - q / 2, cy + q / 2))
    half_win = p / 2 if max_gap <= 1.0 else p     # Fewest Parts: two-tile windows, bigger gap tiles

    def fill_rect(sj, si, min_cells, min_area):
        """The largest bare rectangle in a window filled with one tile size:
        True if one was found (filled, or marked unfillable)."""
        block = r.layer[sj, si]
        if block.size == 0:
            return False
        rect = _largest_rect(block == -1)
        if rect is None:
            return False
        ra, rb, ca, cb = rect
        if min(rb - ra, cb - ca) < min_cells or (rb - ra) * (cb - ca) * SAMPLE * SAMPLE < min_area:
            return False
        R0, R1, C0, C1 = sj.start + ra, sj.start + rb, si.start + ca, si.start + cb
        rows, cols = slice(R0, R1), slice(C0, C1)
        left = C0 > 0 and beyond_wall(rows, slice(C0 - 1, C0))
        right = C1 < r.nx and beyond_wall(rows, slice(C1, C1 + 1))
        down = R0 > 0 and beyond_wall(slice(R0 - 1, R0), cols)
        up = R1 < r.ny and beyond_wall(slice(R1, R1 + 1), cols)
        gx0 = snap(r.x0 + C0 * SAMPLE, lines_x, -1, wall_x if left else None)
        gx1 = snap(r.x0 + C1 * SAMPLE, lines_x, 1, wall_x if right else None)
        gy0 = snap(r.y0 + R0 * SAMPLE, lines_y, -1, wall_y if down else None)
        gy1 = snap(r.y0 + R1 * SAMPLE, lines_y, 1, wall_y if up else None)
        placed = _gap_tiles(gx0, gx1, gy0, gy1, p, loc, use_small, max_gap * p, mid)
        sub = r.layer[sj.start + ra:sj.start + rb, si.start + ca:si.start + cb]
        if not placed:
            sub[sub == -1] = -3
            return True
        for x, y, t in placed:
            lines_x.extend((x - t / 2, x + t / 2))      # later gaps snap to these edges
            lines_y.extend((y - t / 2, y + t / 2))
            flat = r.convex(square_vertices(x, y, t + SAMPLE, 0.0))
            lift = r.put_tile(flat)
            out.append(Tile('sq_small', x, y, 0.0, 1, lift, None, t))
        return True

    def fill_gaps(min_cells, min_area):
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                if (i, j) in full:
                    continue
                for _round in range(6):
                    sj, si = r.window(i * p - half_win, i * p + half_win, j * p - half_win, j * p + half_win)
                    if not fill_rect(sj, si, min_cells, min_area):
                        break

    # whole strips first (a band along a wall is one rectangle, not one per
    # cell: fewer, evenly spread tiles), then cell by cell for what's left
    if r.layer.size <= GLOBAL_RECT_POINTS:
        whole = (slice(0, r.ny), slice(0, r.nx))
        for _round in range(80):
            if not fill_rect(*whole, 2, 0.5 * p):
                break
    fill_gaps(2, 0.5)
    # bare samples right beside a tile are the sample grid missing a shared
    # edge, not floor: count them as covered, then fill what's really left
    bare = r.layer == -1
    cov = r.layer >= 0
    up, down, left, right = (np.zeros_like(cov) for _k in range(4))
    up[:-1, :] = cov[1:, :]
    down[1:, :] = cov[:-1, :]
    right[:, :-1] = cov[:, 1:]
    left[:, 1:] = cov[:, :-1]
    seam = bare & ((up & down) | (left & right))     # one sample wide, tiles on both sides
    r.layer[seam] = 0
    fill_gaps(1, 0.3)
    r.layer[r.layer == -3] = -1
    out += _patch_leftovers(r, loc, out, p, dict(tri_sizes), [tl for tl, _f in ring], full)
    if tri_sorted and (r.layer == -1).any():
        out += _greedy_cover(r, loc, list(reversed(tri_sorted)), Frame(), (), square=False)
    if ring:
        # the ring last: one step (1 cm) above the tiles under it, all on one
        # level (user, 2026-11-22: some flicker where ring triangles overlap
        # each other is acceptable); only over a lifted gap tile is it higher
        for tile, flat in ring:
            vals = lay[flat]
            under = vals[(vals >= 0) & (vals < RING)]
            lv, n = np.unique(under, return_counts=True)
            lv = lv[n > OVERLAP_POINTS]                 # a tile just touching an edge doesn't count
            level = int(lv.max()) + 1 if len(lv) else 1
            tile.lift = FILL_LIFT * level
    tiles = []
    for t in out:
        x, y = frame.xy(t.x, t.y, 1.0)
        t.x, t.y, t.turn = x, y, t.turn + frame.turn
        tiles.append(t)
    cell_xy = {c: frame.xy(c[0] * p, c[1] * p, 1.0) for c in full}
    inside = int((r.layer != -2).sum())
    bare = int(((r.layer == -1) | (r.layer == RING_GAP)).sum())
    del np
    return tiles, {"area": inside * SAMPLE * SAMPLE, "gap": bare * SAMPLE * SAMPLE, "full": full,
                   "cell_xy": cell_xy}


def _covered(px, py, tiles, p, tri_side_of):
    """Which points the tiles really cover (their exact outlines, no sample margin)."""
    import numpy as np
    cov = np.zeros(len(px), dtype=bool)
    for tl in tiles:
        if tl.kind in ('sq', 'sq_small'):
            h = (p if tl.kind == 'sq' else (tl.size or p / 2)) * tl.scale / 2 + 1e-3
            cov |= (np.abs(px - tl.x) <= h) & (np.abs(py - tl.y) <= h)
        else:
            vs = tri_vertices(tl.x, tl.y, tri_side_of.get(tl.kind, p) * tl.scale, tl.turn)
            sel = _in_box(px, py, vs, 0.01)
            if sel.any():
                sx, sy = px[sel], py[sel]
                cov[sel] |= inside_mask(sx, sy, vs) | (edge_distance(sx, sy, vs) <= 1e-3)
    return cov


def _in_box(px, py, vs, pad):
    """Points within a polygon's bounding box (grown by pad): a cheap first cut."""
    xs = [v[0] for v in vs]
    ys = [v[1] for v in vs]
    return (px >= min(xs) - pad) & (px <= max(xs) + pad) & (py >= min(ys) - pad) & (py <= max(ys) + pad)


def _patch_leftovers(r, poly, tiles, p, tri_side_of, ring=(), full=(), max_tiles=40):
    """Last pass: floor the sample grid missed (a strip thinner than a sample
    between two tiles) checked against the tiles' exact outlines, and each
    bit left covered with a half tile placed so it stays inside the walls
    (overlapping, lifted)."""
    import numpy as np
    step = SAMPLE / 2
    xs = [q[0] for q in poly]
    ys = [q[1] for q in poly]
    cx0, cy0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2         # symmetric, like the raster
    hx = math.ceil((max(xs) - min(xs)) / 2 / step)
    hy = math.ceil((max(ys) - min(ys)) / 2 / step)
    gx, gy = np.meshgrid(cx0 + (np.arange(-hx, hx) + 0.5) * step, cy0 + (np.arange(-hy, hy) + 0.5) * step)
    px, py = gx.ravel(), gy.ravel()
    if full:     # points inside whole grid tiles are covered: drop them first (most of the floor)
        ci = np.rint(px / p).astype(int)
        cj = np.rint(py / p).astype(int)
        inner = (np.abs(px - ci * p) < p / 2 - 0.01) & (np.abs(py - cj * p) < p / 2 - 0.01)
        fi = np.array(sorted(full))
        a0, b0 = fi[:, 0].min(), fi[:, 1].min()
        grid = np.zeros((fi[:, 0].max() - a0 + 1, fi[:, 1].max() - b0 + 1), dtype=bool)
        grid[fi[:, 0] - a0, fi[:, 1] - b0] = True
        ok = (ci >= a0) & (ci < a0 + grid.shape[0]) & (cj >= b0) & (cj < b0 + grid.shape[1])
        whole = np.zeros(len(px), dtype=bool)
        whole[ok] = grid[ci[ok] - a0, cj[ok] - b0]
        px, py = px[~(whole & inner)], py[~(whole & inner)]
    keep = inside_mask(px, py, poly) & (edge_distance(px, py, poly) > PATCH_WALL)    # under the wall doesn't count
    px, py = px[keep], py[keep]
    # the slivers between the curve ring's triangles and their neighbours are
    # the ring's look (accepted), not holes to patch
    if len(ring):
        # raster points under the ring, grown by a sample (about 0.3 m)
        rm = r.ring.reshape(r.layer.shape)
        grown = rm.copy()
        for _k in range(RING_SHADOW):
            g = grown.copy()
            g[1:, :] |= grown[:-1, :]
            g[:-1, :] |= grown[1:, :]
            g[:, 1:] |= grown[:, :-1]
            g[:, :-1] |= grown[:, 1:]
            grown = g
        ii = np.clip(np.rint((px - r.x0) / SAMPLE - 0.5).astype(int), 0, r.nx - 1)    # nearest sample
        jj = np.clip(np.rint((py - r.y0) / SAMPLE - 0.5).astype(int), 0, r.ny - 1)
        drop = grown[jj, ii]          # (a hole the ring doesn't close after all is patched below)
    else:
        drop = np.zeros(len(px), dtype=bool)
    px, py = px[~drop], py[~drop]
    if not len(px):
        return []
    left = ~_covered(px, py, tiles, p, tri_side_of)
    # a hole, not a stray point: at least 4 bare points within a quarter metre
    if left.any():
        lx, ly = px[left], py[left]
        idx = np.nonzero(left)[0]
        for n, k in enumerate(idx):
            if int(((np.abs(lx - px[k]) <= 0.25) & (np.abs(ly - py[k]) <= 0.25)).sum()) < 4:
                left[k] = False
    q = p / 2
    out = []
    # lines a square can be tucked against: wall lines and the other tiles' edges
    ex = {round(v[0], 3) for v in poly}
    ey = {round(v[1], 3) for v in poly}
    for tl in tiles:
        if tl.kind in ('sq', 'sq_small'):
            h = (p if tl.kind == 'sq' else (tl.size or q)) * tl.scale / 2
            ex.update((round(tl.x - h, 3), round(tl.x + h, 3)))
            ey.update((round(tl.y - h, 3), round(tl.y + h, 3)))

    def tucked(x, y, size):
        """Centres of a square of `size` with an edge on a line near (x, y), both ways."""
        def along(v, lines):
            near = sorted((L for L in lines if abs(L - v) <= size), key=lambda L: abs(L - v))[:3]
            return [L - size / 2 if L >= v else L + size / 2 for L in near]
        xs_, ys_ = along(x, ex), along(y, ey)
        return [(a, b) for a in xs_ for b in ys_]

    moved = 0
    tries = 0
    while left.any() and len(out) + moved < max_tiles and tries < 4 * max_tiles:
        tries += 1
        k = int(np.nonzero(left)[0][0])
        x, y = px[k], py[k]
        # first: tuck a gap tile that overlaps others into the corner the hole is in
        best_move = None
        for tl in tiles + out:
            if tl.kind != 'sq_small' or abs(tl.x - x) > (tl.size or q) or abs(tl.y - y) > (tl.size or q):
                continue
            size = (tl.size or q) * tl.scale
            h = size / 2
            ox, oy = tl.x, tl.y
            box = (np.abs(px - x) <= size + 1.0) & (np.abs(py - y) <= size + 1.0)
            idx = np.nonzero(box)[0]
            before = ~left[idx]
            for cx, cy in tucked(x, y, size):
                if math.hypot(cx - ox, cy - oy) > 0.8 or (abs(cx - ox) < 1e-6 and abs(cy - oy) < 1e-6):
                    continue
                if abs(cx - x) > h or abs(cy - y) > h or not _square_fits(poly, cx, cy, size):
                    continue
                tl.x, tl.y = cx, cy
                after = _covered(px[idx], py[idx], tiles + out, p, tri_side_of)
                tl.x, tl.y = ox, oy
                if (before & ~after).any():
                    continue                     # it would open another hole
                gain = int((after & ~before).sum())
                if gain and (best_move is None or gain > best_move[0]):
                    best_move = (gain, tl, cx, cy, idx, after)
        if best_move is not None:
            _g, tl, cx, cy, idx, after = best_move
            tl.x, tl.y = cx, cy
            size = (tl.size or q) * tl.scale
            tl.lift = max(r.put_tile(r.convex(square_vertices(cx, cy, size + SAMPLE, 0.0))), tl.lift)
            left[idx] = ~after
            moved += 1
            continue
        best = None
        grid = None
        # first choice: the half-grid square the hole is in (lined up with the
        # whole tiles, so it tucks against them); else the best of nine shifts
        near = left & (np.abs(px - x) <= q) & (np.abs(py - y) <= q)
        cands = [((math.floor(x / q) + 0.5) * q, (math.floor(y / q) + 0.5) * q),
                 (float(px[near].mean()), float(py[near].mean()))]     # centred on the hole: keeps symmetry
        cands += [(cx, cy) for cx, cy in tucked(x, y, q) if abs(cx - x) <= q / 2 and abs(cy - y) <= q / 2]
        cands += [(x + dx * q, y + dy * q) for dx in (-0.45, 0.0, 0.45) for dy in (-0.45, 0.0, 0.45)]
        for c, (cx, cy) in enumerate(cands):
            if not _square_fits(poly, cx, cy, q):
                continue
            n = int((left & (np.abs(px - cx) <= q / 2) & (np.abs(py - cy) <= q / 2)).sum())
            if c == 0:
                grid = (n, cx, cy)
            if best is None or n > best[0]:
                best = (n, cx, cy)
        if grid is not None and best is not None and grid[0] >= 0.8 * best[0]:
            best = grid
        if best is None:
            left[k] = False            # nothing fits here (a sharp corner): leave it
            continue
        _n, cx, cy = best
        lift = r.put_tile(r.convex(square_vertices(cx, cy, q + SAMPLE, 0.0)))
        tl = Tile('sq_small', cx, cy, 0.0, 1, max(lift, FILL_LIFT), None, q)
        out.append(tl)
        ex.update((round(cx - q / 2, 3), round(cx + q / 2, 3)))
        ey.update((round(cy - q / 2, 3), round(cy + q / 2, 3)))
        left &= ~((np.abs(px - cx) <= q / 2 + 1e-3) & (np.abs(py - cy) <= q / 2 + 1e-3))
    return out


def square_vertices(cx, cy, size, angle_deg):
    h = size / 2
    t = math.radians(angle_deg)
    c, sn = math.cos(t), math.sin(t)
    return [(cx + c * x - sn * y, cy + sn * x + c * y) for x, y in ((-h, -h), (h, -h), (h, h), (-h, h))]


def _greedy_cover(r, poly, sizes, frame, straights, square):
    """Greedy cover of the bare raster points. Squares: flush against each
    straight run, on the grid's turn, or turned in 15 degree steps; triangles:
    turned in 10 degree steps. Pieces may overlap others (they are lifted)."""
    import numpy as np
    lay = r.layer.reshape(-1)
    bare_j, bare_i = np.nonzero(r.layer == -1)
    bx = r.X[bare_j, bare_i]
    by = r.Y[bare_j, bare_i]
    raw = []   # (kind, size, cx array, cy array, angle array)
    for kind, size in sizes:
        step = size / 4.0
        keys = np.unique(np.stack([np.round(bx / step), np.round(by / step)], axis=1), axis=0)
        if square:
            # flush against straight walls, sliding along them
            for (a, b) in straights:
                L = math.hypot(b[0] - a[0], b[1] - a[1])
                if L < 0.2:
                    continue
                ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
                ts = np.unique(np.clip(np.append(np.arange(0.0, L, step), L - size) + size / 2, size / 2,
                                       max(size / 2, L - size / 2)))
                cx = a[0] + ux * ts - uy * size / 2
                cy = a[1] + uy * ts + ux * size / 2
                raw.append((kind, size, cx, cy, np.full(len(ts), math.degrees(math.atan2(uy, ux)))))
            angles = (frame.turn + np.array([0.0, 15.0, 30.0, 45.0, 60.0, 75.0])) % 90.0
        else:
            angles = np.arange(0, 120, 10, dtype=float)
        if len(keys):
            raw.append((kind, size, np.repeat(keys[:, 0] * step, len(angles)),
                        np.repeat(keys[:, 1] * step, len(angles)), np.tile(angles, len(keys))))
    cands = []
    for kind, size, cx, cy, ang in raw:
        if not len(cx):
            continue
        if square:
            rad = size / math.sqrt(2.0)
            corners = (45.0, 135.0, 225.0, 315.0)
        else:
            rad = size / math.sqrt(3.0)
            corners = (60.0, 180.0, 300.0)
        vx = np.stack([cx + rad * np.cos(np.radians(c + ang)) for c in corners], axis=1)
        vy = np.stack([cy + rad * np.sin(np.radians(c + ang)) for c in corners], axis=1)
        mx = (vx + np.roll(vx, -1, axis=1)) / 2
        my = (vy + np.roll(vy, -1, axis=1)) / 2
        px = np.concatenate([vx, mx], axis=1).ravel()
        py = np.concatenate([vy, my], axis=1).ravel()
        ok = inside_mask(px, py, poly) | (edge_distance(px, py, poly) <= OUT_TOL)
        ok = ok.reshape(-1, 2 * len(corners)).all(axis=1)
        for k in np.nonzero(ok)[0]:
            flat = r.convex(list(zip(vx[k].tolist(), vy[k].tolist())))
            if len(flat) and (lay[flat] == -1).any():
                cands.append((kind, size, float(cx[k]), float(cy[k]), float(ang[k]), flat))
    if not cands:
        return []
    min_gain = MIN_GAIN_POINTS

    def score(c):
        v = lay[c[5]]
        return float((v == -1).sum()) - OVERLAP_COST * float((v >= 0).sum())

    heap = [(-score(c), k) for k, c in enumerate(cands)]
    heapq.heapify(heap)
    out = []
    while heap:
        _neg, k = heapq.heappop(heap)
        sc = score(cands[k])
        if heap and sc < -heap[0][0] - 1e-9:
            heapq.heappush(heap, (-sc, k))
            continue
        if sc < min_gain:
            break
        kind, size, cx, cy, ang, flat = cands[k]
        lift = r.put_tile(flat)
        out.append(Tile(kind, cx, cy, ang, 1, lift))
        if not (lay == -1).any():
            break
    return out


def merge_blocks(cells, max_scale):
    """Group full cells into k x k blocks (largest first, up to max_scale).
    Returns [(i0, j0, k)] covering every cell exactly once."""
    free = set(cells)
    out = []
    for k in range(max(max_scale, 1), 0, -1):
        for (i, j) in sorted(cells, key=lambda c: (c[1], c[0])):
            if (i, j) not in free:
                continue
            block = [(i + a, j + b) for a in range(k) for b in range(k)]
            if all(c in free for c in block):
                for c in block:
                    free.discard(c)
                out.append((i, j, k))
    return out


# ---------------------------------------------------------------------------
# Planning (no objects are made here)
# ---------------------------------------------------------------------------

class Place:
    """One part to place: game-frame matrix relative to the room anchor."""
    __slots__ = ("pid", "role", "game", "level", "key", "tile")

    def __init__(self, pid, role, game, level=0, key=None, tile=None):
        self.pid, self.role, self.game, self.level, self.key, self.tile = pid, role, game, level, key, tile


def _sat_overlap(a, b, eps=0.03):
    """True when two convex polygons [(x, y)] overlap by more than eps (touching edges don't count)."""
    for poly in (a, b):
        n = len(poly)
        for i in range(n):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % n]
            nx, ny = y1 - y2, x2 - x1
            L = math.hypot(nx, ny) or 1.0
            nx, ny = nx / L, ny / L
            pa = [nx * x + ny * y for x, y in a]
            pb = [nx * x + ny * y for x, y in b]
            if min(max(pa), max(pb)) - max(min(pa), min(pb)) <= eps:
                return False
    return True


RING_ABOVE = 0.01     # the ring's walking surface sits this far above any floor tile it overlaps


def _ring_on_top(places, scene):
    """Lift every curve-ring triangle so its walking surface (its biggest
    upward face) is RING_ABOVE over the highest walking surface of every square
    floor tile it overlaps, measured on the real parts (floor_surface): a
    triangle's box top can match the floor's while its surface is lower."""
    boxes = {}
    surf = {}

    def box(pid):
        if pid not in boxes:
            boxes[pid] = part_box(pid, scene)
        return boxes[pid]

    def surface(pid, which):
        if (pid, which) not in surf:
            surf[(pid, which)] = floor_surface(pid, scene, which)
        return surf[(pid, which)]

    by_level = {}
    for pl in places:
        if pl.role in ('floor', 'accent', 'ceiling') and pl.tile in ('sq', 'tri', 'tri_small'):
            by_level.setdefault(pl.level, []).append(pl)
    for level, pls in by_level.items():
        squares = []
        for pl in pls:
            if pl.tile != 'sq':
                continue
            lo, hi, _m = box(pl.pid)
            m = pl.game
            top = (m @ Vector((0.0, surface(pl.pid, "top"), 0.0))).y
            corners = [(m @ Vector((x, 0.0, z))) for x, z in ((lo.x, lo.z), (hi.x, lo.z), (hi.x, hi.z), (lo.x, hi.z))]
            squares.append(([(c.x, c.z) for c in corners], top,
                            min(c.x for c in corners), max(c.x for c in corners),
                            min(c.z for c in corners), max(c.z for c in corners)))
        for pl in pls:
            if pl.tile not in ('tri', 'tri_small'):
                continue
            r_ = tri_side(pl.pid, scene) / math.sqrt(3.0)
            m = pl.game
            vs = [m @ Vector((r_ * math.cos(math.radians(a)), 0.0, r_ * math.sin(math.radians(a))))
                  for a in (60.0, 180.0, 300.0)]
            here = (m @ Vector((0.0, surface(pl.pid, "main"), 0.0))).y
            tri2 = [(v.x, v.z) for v in vs]
            x0, x1 = min(v.x for v in vs), max(v.x for v in vs)
            z0, z1 = min(v.z for v in vs), max(v.z for v in vs)
            need = here
            for sq, stop, a0, a1, b0, b1 in squares:
                if a1 < x0 or a0 > x1 or b1 < z0 or b0 > z1:
                    continue
                if stop + RING_ABOVE > need and _sat_overlap(tri2, sq):
                    need = stop + RING_ABOVE
            if need > here + 1e-6:
                pl.game = Matrix.Translation((0.0, need - here, 0.0)) @ pl.game


def game_matrix(x, y, z, turn_deg=0.0, scale=1.0):
    m = Matrix.Translation((x, y, z)) @ Matrix.Rotation(math.radians(turn_deg), 4, 'Y')
    if scale != 1.0:
        m = m @ Matrix.Scale(scale, 4)
    return m


def room_to_game(x, y):
    """Room frame (x east, y north) to game (x, z)."""
    return x, -y


def is_rim(cell, cells):
    i, j = cell
    return any((i + di, j + dj) not in cells for di, dj in DIR_STEP.values())


def floor_role(cell, cells, pattern, rng, mix):
    """'floor' or 'accent' for a cell under the floor pattern."""
    i, j = cell
    if pattern == 'BORDER':
        return 'accent' if is_rim(cell, cells) else 'floor'
    if pattern == 'INLAY':
        return 'floor' if is_rim(cell, cells) else 'accent'
    if pattern == 'CHECKER':
        return 'accent' if (i + j) % 2 else 'floor'
    if pattern == 'STRIPES':
        return 'accent' if i % 2 else 'floor'
    if pattern == 'RANDOM':
        return 'accent' if rng.random() < mix else 'floor'
    return 'floor'


MERGE_PATTERNS = ('SOLID', 'RANDOM')


def effective_pattern(s):
    if s.fewest_parts and s.floor_pattern not in MERGE_PATTERNS:
        return 'SOLID'
    return s.floor_pattern


def style_role(slot, storey, s, rng):
    style = s.wall_style
    if style == 'WINDOWS':
        return 'WINDOW'
    if style == 'ALTERNATE':
        return 'WINDOW' if slot.index % 2 else 'WALL'
    if style == 'BAND':
        return 'WINDOW' if storey >= 1 else 'WALL'
    if style == 'RANDOM':
        return 'WINDOW' if rng.random() < s.wall_mix else 'WALL'
    return 'WALL'


def slot_key(storey, slot):
    return f"{storey}|{slot.col}"


def painted(s):
    return {item.key: item.role for item in s.painted}


def painted_parts(s):
    return {item.key: item.part for item in s.painted if item.part}


def paint_variant(s, role):
    """The variant part the role paints with ('' = the role's own part)."""
    return getattr(s, f"paint_part_{role.lower()}", "") if role in VARIANT_ROLES else ""


def floor_levels(s):
    """Storey levels (0 = ground) that get a floor, and the ceiling level."""
    levels = []
    if s.floor_ground:
        levels.append(0)
    if s.floors_between:
        levels += list(range(1, s.storeys))
    if s.ceiling:
        levels.append(s.storeys)
    return levels


def tall_gaps(s, h):
    """[(from_level, to_level, height_m)] for floor-to-ceiling spans over
    two standard wall heights. A room without a ceiling is open, not listed."""
    levels = sorted(set(floor_levels(s)) | {0})
    out = []
    for a, b in zip(levels, levels[1:]):
        if (b - a) * h > TWO_STOREY + TALL_TOLERANCE:
            out.append((a, b, (b - a) * h))
    return out


def open_top(s):
    """True when walls rise with no ceiling over them (open to the sky)."""
    return s.walls and not s.ceiling


def footprint(s, anchor, p, outline=None):
    """(kind, data): ('cells', set) for rectangles, ('loop', [(x, y)]) else."""
    if s.shape == 'RECT':
        return 'cells', rect_cells(s.size_x, s.size_y)
    if s.shape == 'ROUND':     # centred on the anchor (3D cursor or active object)
        return 'loop', circle_loop(0.0, 0.0, s.diameter * p / 2.0, n=max(48, s.diameter * 12))
    if outline is not None:
        return 'loop', outline
    if s.shape == 'PICKED':     # the picked tiles' outline, relative to where they were picked
        loops = picked_loops(s)
        return 'loop', loops[0] if loops else []
    loop = outline_loop(s.outline, anchor)
    return 'loop', loop


def real_width(pid, scene=None):
    """A placed example's own mesh width (the models are often a little smaller
    than the snap grid), or the snap width."""
    w = part_width(pid, scene)
    ex = example(pid, scene)
    if ex is not None and ex.type == 'MESH' and len(ex.data.vertices):
        lo, hi = local_box(ex)
        rw = min(hi.x - lo.x, hi.z - lo.z)
        if 0.9 * w < rw < 1.1 * w:
            return rw
    return w


def tile_fit(pid, size, scene=None, real=False):
    """How a square part covers a square of `size`: (n, scale) = an n x n grid
    of copies when the part is about 1/n of the size (a small floor in a full
    cell: 2 x 2), else one copy scaled to fit."""
    w = part_width(pid, scene)
    if w <= 0:
        return 1, 1.0
    if abs(w - size) <= 0.05 * size:
        return 1, 1.0
    n = round(size / w)
    if n >= 2 and abs(n * w - size) <= 0.05 * size:
        return n, 1.0
    if real:            # gap tiles: scaled on the model's own width, so they really meet their neighbours
        return 1, size / real_width(pid, scene)
    return 1, size / w


def square_places(s, pid, role, cx, cy, turn, size, y0, lift, level, scene, fits, k=1, report=True, real=False):
    """Places covering one square of `size` (room-frame centre, turn) with a
    square part: split into n x n copies or scaled to fit (tile_fit). A part
    scaled up or down keeps the chosen face level (Keep Level)."""
    key = (pid, round(size / max(k, 1), 4), real)
    if key not in fits:
        fits[key] = tile_fit(pid, size / max(k, 1), scene, real)
    n, sc = fits[key]
    if report and (n, sc) != (1, 1.0):
        fits[pid] = (n, sc)
    scale = sc * k
    lo, hi, _m = part_box(pid, scene)
    shift = 0.0
    if abs(scale - 1.0) > 1e-6:
        if s.keep_level == 'TOP':          # the walking surface stays put (not the box top)
            top = floor_surface(pid, scene, "top")
            shift = top - scale * top
        else:
            shift = lo.y - scale * lo.y
    out = []
    t = math.radians(turn)
    ux, uy = math.cos(t), math.sin(t)
    step = size / n
    for a in range(n):
        for b in range(n):
            da, db = (a - (n - 1) / 2) * step, (b - (n - 1) / 2) * step
            x, y = cx + da * ux - db * uy, cy + da * uy + db * ux
            gx, gz = room_to_game(x, y)
            out.append(Place(pid, role, game_matrix(gx, y0 + lift + shift, gz, turn, scale), level, None,
                             'sq'))
    return out


def make_plan(s, anchor, scene=None, outline=None):
    """(places, info). places: [Place]; info: dict with cells, pitch, storey,
    slots, corners, fill stats, tall spans, warnings (texts)."""
    if s.shape == 'PICKED' and outline is None:
        loops = picked_loops(s)
        if len(loops) > 1:          # separate groups of picked tiles: one set of walls each
            return _merge_plans(s, [make_plan(s, anchor, scene, lp) for lp in loops])
    p = grid_pitch(s, scene)
    h = storey_height(s, scene)
    rng = random.Random(s.seed)
    info = {"pitch": p, "storey": h, "tall": [], "warnings": [], "cells": set(), "slots": [],
            "corners": [], "gap": 0.0, "area": 0.0, "loop": [], "unmatched": 0, "scaled": 0, "max_scale": 1}
    places = []
    copies = None
    kind, data = footprint(s, anchor, p, outline)
    if kind == 'cells':        # the rectangle is centred on the anchor
        anchor = anchor @ Matrix.Translation((-(s.size_x - 1) / 2 * p, -(s.size_y - 1) / 2 * p, 0.0))
    info["anchor"] = anchor
    frame = Frame()
    if kind == 'cells':
        cells = data
        tiles = [Tile('sq', i * p, j * p, cell=(i, j)) for (i, j) in sorted(cells)]
        cell_xy = {(i, j): (i * p, j * p) for (i, j) in cells}
        slots = rect_walls(cells, p)
        corners = [(vi * p, vj * p) for vi, vj in corners_of(cells)]
        corner_in = []                      # into the room from each corner, 1 m from both walls
        for vi, vj in corners_of(cells):
            around = {(sx, sy): (round(vi + sx * 0.5), round(vj + sy * 0.5)) in cells
                      for sx in (-1, 1) for sy in (-1, 1)}
            inside = [k for k, v in around.items() if v]
            if len(inside) == 1:
                corner_in.append(inside[0])
            else:
                missing = [k for k, v in around.items() if not v]
                corner_in.append((-missing[0][0], -missing[0][1]) if missing else (0, 0))
        info["area"] = len(cells) * p * p
    else:
        loop = data
        if len(loop) < 3:
            return places, info
        full_w = part_width(s.wall_part, scene) if s.wall_part else p
        half_w = part_width(s.half_wall_part, scene) if s.half_wall_part else full_w / 2
        slots, wall_poly, curves, straights = loop_walls(loop, full_w, half_w, s.wall_overlap,
                                                         have_half=bool(s.half_wall_part))
        if len(wall_poly) < 3:
            return places, info
        centre = (0.0, 0.0) if s.shape == 'ROUND' else None
        frame = best_frame(wall_poly, p, straights, centre)
        sizes = []
        if s.tri_part:
            sizes.append(('tri', tri_side(s.tri_part, scene)))
        if s.small_tri_part:
            sizes.append(('tri_small', tri_side(s.small_tri_part, scene)))
        copies = picked_copies(s, data)
        if copies is not None:      # Picked: floors and ceilings copy the picked tiles, no new fill
            tiles = []
            fill = {"full": {(k, 0) for k in range(len(copies))}, "gap": 0.0,
                    "cell_xy": {(k, 0): (g.translation.x, -g.translation.z) for k, (_pid, g) in enumerate(copies)},
                    "area": abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(data, data[1:] + data[:1]))) / 2}
        else:
            tiles, fill = fill_polygon(wall_poly, p, bool(s.small_floor_part), sizes, curves, straights, frame,
                                       s.ring_accuracy, s.ring_match_walls, FEWEST_GAP if s.fewest_parts else 1.0,
                                       s.ring_scale)
        cells = fill["full"]
        cell_xy = fill["cell_xy"]
        info["gap"], info["area"] = fill["gap"], fill["area"]
        info["loop"] = wall_poly
        corner_idx = _corners(wall_poly)
        corners = [wall_poly[k] for k in corner_idx]
        corner_in = [_corner_inward(wall_poly, k) for k in corner_idx]
    info["cells"], info["slots"], info["corners"] = cells, slots, corners
    info["odd_slots"] = {sl.col for sl in slots if getattr(sl, "odd", False)}
    info["cell_xy"], info["grid_turn"] = cell_xy, frame.turn

    # floors and ceilings
    pattern = effective_pattern(s)
    ceiling_part = s.ceiling_part or s.floor_part
    merged = merge_blocks(cells, s.max_scale) if s.fewest_parts and copies is None else None
    fits = {}
    for level in floor_levels(s):
        top = level == s.storeys and s.ceiling
        base_pid = ceiling_part if top else s.floor_part
        y0 = level * h
        if copies is not None:      # a copy of every picked tile, one storey up per level
            for pid, g in copies:
                if top and s.ceiling_part and pid == s.floor_part:
                    pid = s.ceiling_part
                m = g.copy()
                m.translation.y += y0
                places.append(Place(pid, 'ceiling' if top else 'floor', m, level, None, 'copy'))
            continue
        if merged is not None:
            for (i, j, k) in merged:
                role = 'ceiling' if top else floor_role((i, j), cells, pattern, rng, s.mix)
                pid = s.accent_part if role == 'accent' and s.accent_part else base_pid
                if not pid:
                    continue
                cx, cy = frame.xy(i + (k - 1) / 2, j + (k - 1) / 2, p)
                places += square_places(s, pid, role, cx, cy, frame.turn, k * p, y0, 0.0, level, scene, fits, k)
                if k > 1:
                    info["scaled"] += 1
                    info["max_scale"] = max(info["max_scale"], k)
        for t in tiles:
            if t.kind == 'sq':
                if merged is not None and t.cell is not None:
                    continue
                role = 'ceiling' if top else (floor_role(t.cell, cells, pattern, rng, s.mix)
                                              if t.cell is not None else 'floor')
                pid = s.accent_part if role == 'accent' and s.accent_part else base_pid
                if pid:
                    places += square_places(s, pid, role, t.x, t.y, t.turn, p, y0, t.lift, level, scene, fits)
                continue
            if t.kind == 'sq_small':
                size = t.size or p / 2
                pid = s.small_floor_part or base_pid          # scaled to the gap either way
                if s.fewest_parts and size >= 0.75 * p:
                    pid = base_pid                            # Fewest Parts: the floor part, 0.75x to 1.5x
                if pid:
                    places += square_places(s, pid, 'ceiling' if top else 'floor', t.x, t.y, t.turn,
                                            size, y0, t.lift, level, scene, fits, report=False, real=True)
                continue
            role = 'ceiling' if top else 'floor'
            pid = s.tri_part if t.kind == 'tri' else s.small_tri_part
            if not pid:
                continue
            gx, gz = room_to_game(t.x, t.y)
            shift = 0.0
            if abs(t.scale - 1.0) > 1e-6:          # Ring Scale: the walking surface stays where it was
                main = floor_surface(pid, scene, "main")
                shift = main - t.scale * main
            places.append(Place(pid, role, game_matrix(gx, y0 + t.lift + shift, gz, t.turn, t.scale), level, None,
                                t.kind))
    _ring_on_top(places, scene)
    info["fits"] = {k: f for k, f in fits.items() if isinstance(k, str) and f != (1, 1.0)}

    # walls
    if s.walls and (s.wall_part or s.half_wall_part):
        paint = painted(s)
        variant = painted_parts(s)
        used = set()
        for storey in range(s.storeys):
            for sl in slots:
                key = slot_key(storey, sl)
                role = paint.get(key)
                if role is not None:
                    used.add(key)
                else:
                    role = style_role(sl, storey, s, rng)
                if role == 'OPEN':
                    continue
                pid = _wall_pid(s, role, sl.kind)
                if key in variant and role != 'OPEN':
                    pid = variant[key] if sl.kind == 'full' else (half_variant(variant[key]) or pid)
                if not pid:
                    continue
                kind_role = {'WALL': 'wall', 'WINDOW': 'window', 'DOOR': 'door', 'GDOOR': 'door'}[role]
                if pid in (s.wall_part, s.half_wall_part) and role != 'WALL':
                    kind_role = 'wall'
                gx, gz = room_to_game(sl.x, sl.y)
                turn = sl.turn + (180.0 if s.flip_walls else 0.0)
                places.append(Place(pid, kind_role, game_matrix(gx, storey * h, gz, turn), storey, key))
        info["unmatched"] = len([k for k in paint if k not in used])

    # other parts
    for ex in s.extras:
        places += _extra_places(ex, s, cell_xy, frame.turn, slots, corners, p, h, corner_in)

    info["tall"] = tall_gaps(s, h)
    info["warnings"] = _warnings(s, p, scene, info)
    return places, info


def _wall_pid(s, role, kind):
    if kind == 'half':
        by_role = {'WALL': s.half_wall_part, 'WINDOW': s.half_window_part, 'DOOR': s.half_door_part,
                   'GDOOR': s.half_door_part}         # no half-width power doors: a half doorway
        return by_role[role] or s.half_wall_part or s.wall_part
    by_role = {'WALL': s.wall_part, 'WINDOW': s.window_part, 'DOOR': s.door_part,
               'GDOOR': s.power_door_part or s.door_part}
    return by_role[role] or s.wall_part


def _extra_storeys(ex, s):
    if ex.storeys == 'GROUND':
        return [0]
    if ex.storeys == 'TOP':
        return [s.storeys - 1]
    return list(range(s.storeys))


def extra_rotation(ex):
    """The other part's own rotation (Blender X/Y/Z, about its origin), as a
    matrix in the game's frame (game Y is Blender Z)."""
    from mathutils import Euler
    r = Euler(ex.rotation, 'XYZ').to_matrix().to_4x4()
    return RX90.inverted() @ r @ RX90


def _merge_plans(s, plans):
    """One plan from several (Picked: separate buildings)."""
    places = [pl for ps, _i in plans for pl in ps]
    info = dict(plans[0][1])
    info["cells"] = {(n, c) for n, (_p, i) in enumerate(plans) for c in i["cells"]}
    info["cell_xy"] = {(n, c): xy for n, (_p, i) in enumerate(plans) for c, xy in i.get("cell_xy", {}).items()}
    info["slots"] = [sl for _p, i in plans for sl in i["slots"]]
    info["corners"] = [c for _p, i in plans for c in i["corners"]]
    info["loops"] = [i["loop"] for _p, i in plans]
    for k in ("gap", "area", "scaled"):
        info[k] = sum(i[k] for _p, i in plans)
    info["max_scale"] = max(i["max_scale"] for _p, i in plans)
    info["fits"] = {k: v for _p, i in plans for k, v in i.get("fits", {}).items()}
    info["warnings"] = list(dict.fromkeys(w for _p, i in plans for w in i["warnings"]))
    info["odd_slots"] = set().union(*(i.get("odd_slots", set()) for _p, i in plans))
    keys = {slot_key(st, sl) for st in range(s.storeys) for sl in info["slots"]}
    info["unmatched"] = len([k for k in painted(s) if k not in keys])
    return places, info


def _corner_inward(loop, k):
    """The offset from loop corner k that is 1 m from both walls meeting there,
    into the room (counter-clockwise loop: the room is on the left)."""
    n = len(loop)
    (ax, ay), (bx, by), (cx, cy) = loop[k - 1], loop[k], loop[(k + 1) % n]

    def left(x0, y0, x1, y1):
        L = math.hypot(x1 - x0, y1 - y0) or 1.0
        return -(y1 - y0) / L, (x1 - x0) / L

    n1, n2 = left(ax, ay, bx, by), left(bx, by, cx, cy)
    det = n1[0] * n2[1] - n1[1] * n2[0]
    if abs(det) < 1e-6:
        return n1
    # solve o . n1 = 1, o . n2 = 1
    return ((n2[1] - n1[1]) / det, (n1[0] - n2[0]) / det)


def _extra_places(ex, s, cell_xy, grid_turn, slots, corners, p, h, corner_in=None):
    pid = ex.part.strip().upper()
    if not pid:
        return []
    out = []
    every = max(ex.every, 1)
    rot = extra_rotation(ex)
    for storey in _extra_storeys(ex, s):
        y = storey * h + ex.height + (PROP_UP if ex.role == 'CELLS' else 0.0)
        if ex.role == 'CELLS':
            for k, cell in enumerate(sorted(cell_xy, key=lambda c: (c[1], c[0]))):
                if k % every:
                    continue
                gx, gz = room_to_game(*cell_xy[cell])
                out.append(Place(pid, 'extra', game_matrix(gx, y, gz, grid_turn) @ rot, storey))
        elif ex.role == 'WALLS':
            for k, sl in enumerate(slots):
                if k % every:
                    continue
                t = math.radians(sl.turn)
                nx, ny = -math.sin(t), math.cos(t)        # into the room
                gx, gz = room_to_game(sl.x + nx * ex.inset, sl.y + ny * ex.inset)
                out.append(Place(pid, 'extra', game_matrix(gx, y, gz, sl.turn) @ rot, storey))
        else:   # CORNERS
            for k, (x, cy) in enumerate(corners):
                if k % every:
                    continue
                if corner_in and k < len(corner_in):          # In From Wall: that far from both walls
                    ox, oy = corner_in[k]
                    x, cy = x + ox * ex.corner_inset, cy + oy * ex.corner_inset
                gx, gz = room_to_game(x, cy)
                out.append(Place(pid, 'extra', game_matrix(gx, y, gz, grid_turn) @ rot, storey))
    return out


def _warnings(s, p, scene, info):
    out = []
    if s.walls and s.shape == 'RECT':
        for slot in ("wall_part", "window_part", "door_part"):
            pid = getattr(s, slot)
            if pid and part_box(pid, scene)[2]:
                w = part_width(pid, scene)
                if abs(w - p) > 0.05 * p:
                    out.append(f"{pid} is {w:.2f} m wide, the grid is {p:.2f} m: walls won't meet")
    if s.fewest_parts and s.floor_pattern not in MERGE_PATTERNS:
        out.append("Fewest Parts keeps one part per merged tile: floor pattern set aside")
    if s.shape != 'RECT' and info["area"] > 0 and info["gap"] > 0.5:
        out.append(f"Floor gaps: about {info['gap']:.1f} m2 not covered "
                   f"({100 * info['gap'] / info['area']:.1f}%): add a small floor or triangle part")
    if info["unmatched"]:
        out.append(f"{info['unmatched']} painted wall slot(s) no longer match a wall (Clear Painting)")
    odd = len(info.get("odd_slots", ()))
    if s.shape == 'PICKED' and s.walls and odd:
        if s.half_wall_part:
            out.append(f"{odd} wall spot(s) where a full wall doesn't fit (half tiles / triangles): half walls "
                       "there (outlined amber)")
        else:
            out.append(f"{odd} wall spot(s) where a full wall doesn't fit: no Half Wall part, full walls "
                       "overlap there (outlined amber)")
    seen = set()
    for pid in [getattr(s, k) for k in SLOTS] + [e.part.strip().upper() for e in s.extras]:
        if pid and pid not in seen:
            seen.add(pid)
            job, why = has_job(pid)
            if job:
                out.append(f"{pid} has a job in game ({why}): every copy is another one")
    return out


def world_matrix(anchor, game):
    return anchor @ RX90 @ game


def count_by(places):
    out = {}
    for pl in places:
        out[pl.pid] = out.get(pl.pid, 0) + 1
    return out


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

def _redraw(self, context):
    core.tag_redraw(context)


def _search(self, context, text):
    return search_parts(text)


def _on_family(self, context):
    if self.family != 'NONE':
        for slot, pid in family_parts(self.family).items():
            setattr(self, slot, pid)
    core.tag_redraw(context)


def _on_fewest(self, context):
    if self.fewest_parts and self.floor_pattern not in MERGE_PATTERNS:
        self.floor_pattern = 'SOLID'
    core.tag_redraw(context)


def _upper(self, context, slot):
    v = getattr(self, slot)
    clean = v.strip().upper().replace(" ", "_").replace("^", "")
    if clean != v:
        setattr(self, slot, clean)   # re-enters once with the clean value
        return
    core.tag_redraw(context)


def _slot_prop(slot, desc):
    return StringProperty(
        name=SLOT_LABELS[slot], description=desc, search=_search, search_options={'SUGGESTION'},
        update=lambda self, context: _upper(self, context, slot))


def _outline_poll(self, obj):
    return obj.type in {'MESH', 'CURVE', 'FONT', 'SURFACE'} and part_type(obj) is None


ROLE_ITEMS = [('WALL', "Wall", "A plain wall"), ('WINDOW', "Window", "A window wall"),
              ('DOOR', "Doorway", "A doorway"), ('OPEN', "Open", "No wall here"),
              ('GDOOR', "Power Door", "A power door (the family's, e.g. S_GDOOR)")]
VARIANT_ROLES = ('WALL', 'WINDOW', 'DOOR', 'GDOOR')
VARIANT_SUBCATEGORY = "Walls, Doors and Windows"


def variant_role(pid):
    """'WALL', 'WINDOW', 'DOOR' or None for a family wall-type part, by its name
    (Base Builder naming: <family>_WALL..., _WALL..._WIN<n>, _WALL_WINDOW, _DOOR...)."""
    if "_" not in pid:
        return None
    rest = pid.split("_", 1)[1]
    if rest.endswith("_H") or "_Q" in rest or "DIAGONA" in rest:
        return None             # half / small / sloping pieces: not a full slot
    if rest.startswith("GDOOR"):
        return 'GDOOR'
    if rest.startswith("DOOR"):
        return 'DOOR'
    if rest.startswith("WALL"):
        tail = rest[4:]
        if "WIN" in tail:
            return 'WINDOW'
        if tail in ("", "B", "M", "T"):
            return 'WALL'
    return None


def wall_variants(s, role):
    """[(ObjectID, name)] the role can be painted with: same family as the
    role's part (or the wall part), full-width walls, windows or doorways."""
    base = {'WALL': s.wall_part, 'WINDOW': s.window_part or s.wall_part,
            'DOOR': s.door_part or s.wall_part, 'GDOOR': s.power_door_part or s.door_part or s.wall_part}[role]
    if not base or "_" not in base:
        return []
    code = base.split("_", 1)[0] + "_"
    out = []
    for pid, row in parts_table().items():
        if (pid.startswith(code) and len(row) > 2 and "Structures" in row[1] and variant_role(pid) == role
                and row[2] != "Structural Adornments"):    # (legacy families list their walls by material)
            out.append((pid, row[0]))
    out.sort(key=lambda v: (v[0] != base, v[0]))
    return out


def part_name_of(pid):
    row = parts_table().get(pid)
    return f"{row[0]} ({pid})" if row else pid


def half_variant(pid):
    """The half-width twin of a variant part, if the parts table has one."""
    cand = pid + "_H"
    return cand if cand in parts_table() else ""


SUB_PANELS = ("room", "materials", "shape", "options")     # panel order (user, 2026-11-24: Materials before Room Shape)


def _on_open_panel(self, key):
    """Sub-panels are always solo: opening one closes the rest."""
    if getattr(self, f"open_{key}"):
        for other in SUB_PANELS:
            if other != key and getattr(self, f"open_{other}"):
                setattr(self, f"open_{other}", False)


class ZK_PG_broom_extra(bpy.types.PropertyGroup):
    """One kind of other part placed with the room."""
    part: StringProperty(
        name="Part", search=_search, search_options={'SUGGESTION'},
        description="Any part: type any part of its ObjectID, name or category",
        update=lambda self, context: _upper(self, context, "part"))
    role: EnumProperty(
        name="Place", update=_redraw,
        items=[('WALLS', "Along Walls", "One by each wall slot, facing into the room"),
               ('CORNERS', "Corners", "One at each corner"),
               ('CELLS', "On Floor", "One on full floor tiles (props sit on the floor surface)")],
        default='CELLS')
    every: IntProperty(name="Every", description="Use every Nth spot (1 = all of them)",
                       default=1, min=1, max=50, update=_redraw)
    storeys: EnumProperty(
        name="Stories", update=_redraw,
        items=[('ALL', "All", "On every story"), ('GROUND', "Ground", "Ground story only"),
               ('TOP', "Top", "Top story only")],
        default='ALL')
    height: FloatProperty(name="Height", description="Raise the part this far above its story",
                          default=0.0, soft_min=-5.0, soft_max=10.0, unit='LENGTH', update=_redraw)
    corner_inset: FloatProperty(name="In From Wall", default=0.0, soft_min=-2.0, soft_max=5.0, unit='LENGTH',
                                update=_redraw,
                                description="Corners: distance in from both walls meeting at the corner")
    inset: FloatProperty(name="In From Wall", description="Distance in from the wall line (Along Walls)",
                         default=0.5, soft_min=-2.0, soft_max=5.0, unit='LENGTH', update=_redraw)
    rotation: FloatVectorProperty(
        name="Rotation", size=3, subtype='EULER', unit='ROTATION', default=(0.0, 0.0, 0.0), update=_redraw,
        description="Turn the part about its own origin: X, Y and Z (Z is up), on top of facing into the room")


class ZK_PG_broom_slot(bpy.types.PropertyGroup):
    """A wall slot painted by hand: '<storey>|<x cm>:<y cm>' -> role (and a variant part)."""
    key: StringProperty()
    role: EnumProperty(items=ROLE_ITEMS, default='WALL')
    part: StringProperty(default="")      # a variant (double-click a role button); empty = the role's part


class ZK_PG_broom_tall(bpy.types.PropertyGroup):
    """A tall room found by Check Room Heights (one row per room)."""
    obj_name: StringProperty()          # its first floor tile
    tiles: StringProperty()             # every floor tile, tab-separated
    count: IntProperty()
    height: FloatProperty()
    selected: BoolProperty(default=False)


class ZK_PG_broom(bpy.types.PropertyGroup):
    shape: EnumProperty(
        name="Shape", update=_redraw,
        items=[('RECT', "Rectangle", "N x M tiles"),
               ('ROUND', "Round", "A round room, a diameter in tiles; walls and floors follow the curve"),
               ('PICKED', "Picked", "Select floor tiles in the viewport, then Use Selected Tiles: walls go "
                                    "round their outer edge"),
               ('OUTLINE', "Outline", "Follow the outer loop of a mesh or curve you pick (circles, L-shapes, "
                                      "hull shapes)")],
        default='RECT')
    centre_on: EnumProperty(
        name="Center On", update=_redraw,
        items=[('CURSOR', "3D Cursor", "Center the room on the 3D cursor (and turn it with the cursor)"),
               ('ACTIVE', "Active Object", "Center the room on the active object (and turn it with it)")],
        default='CURSOR')
    size_x: IntProperty(name="Width", description="Tiles east-west", default=3, min=1, max=MAX_TILES,
                        update=_redraw)
    size_y: IntProperty(name="Depth", description="Tiles north-south", default=3, min=1, max=MAX_TILES,
                        update=_redraw)
    diameter: IntProperty(name="Diameter", description="Tiles across", default=5, min=2, max=MAX_TILES,
                          update=_redraw)
    outline: PointerProperty(name="Outline", type=bpy.types.Object, poll=_outline_poll, update=_redraw,
                             description="A mesh (faces or just an edge loop), curve or text object, not a part: "
                                         "its outer loop is the wall line")
    picked_loop: StringProperty(name="Picked Outline", default="",
                                description="The picked tiles' outer edge (JSON, relative to Picked Origin)")
    picked_origin: FloatVectorProperty(name="Picked Origin", size=3, default=(0.0, 0.0, 0.0), subtype='TRANSLATION')
    picked_count: IntProperty(default=0)
    picked_tiles: StringProperty(default="", description="The picked tiles' names (tab-separated)")
    picked_tile_data: StringProperty(default="", description="The picked tiles' parts and placements "
                                                              "(JSON: ObjectID + game matrix relative to the room)")
    copy_tiles: BoolProperty(name="Copy Picked Tiles", default=True, update=_redraw,
                             description="Floors and ceilings are copies of the picked tiles (triangles, quarter "
                                         "tiles and all, where they were) instead of a new fill of the outline. "
                                         "Off: the outline is filled again with the floor, pattern and Fewest "
                                         "Parts settings")
    picking: BoolProperty(default=False)            # Add/Remove Tiles in progress
    picking_hidden: StringProperty(default="")
    picking_preview: BoolProperty(default=True)
    wall_overlap: FloatProperty(
        name="Wall Overlap", default=0.0, min=0.0, max=2.0, unit='LENGTH', update=_redraw,
        description="On curves: how much neighboring wall pieces may overlap. 0 = as few pieces as fit "
                    "(least overlap); more = more pieces, hugging the curve closer")
    storeys: IntProperty(name="Stories", description="Wall height in stories", default=1, min=1,
                         max=MAX_STOREYS, update=_redraw)
    floor_ground: BoolProperty(name="Ground Floor", default=True, update=_redraw)
    floors_between: BoolProperty(name="Floors Between Stories", default=True, update=_redraw,
                                 description="A floor at every story; leave off for a tall open room")
    ceiling: BoolProperty(name="Ceiling", default=True, update=_redraw)
    walls: BoolProperty(name="Walls", default=True, update=_redraw)
    family: EnumProperty(
        name="Family", update=_on_family,
        items=[('NONE', "Own Picks", "Parts picked one by one")]
        + [(code, label, f"{label} floors, triangles, walls, windows and doors") for code, label in FAMILIES],
        default='NONE')
    floor_part: _slot_prop("floor_part", "Floor tile: any part")
    accent_part: _slot_prop("accent_part", "Second floor tile for the floor pattern")
    ceiling_part: _slot_prop("ceiling_part", "Ceiling tile (empty = the floor part)")
    small_floor_part: _slot_prop("small_floor_part", "Half-size floor for edges the full tiles miss (curves)")
    tri_part: _slot_prop("tri_part", "Triangle floor for curved and slanted edges")
    small_tri_part: _slot_prop("small_tri_part", "Small triangle floor for curved and slanted edges")
    wall_part: _slot_prop("wall_part", "Wall: any part")
    window_part: _slot_prop("window_part", "Window wall (empty = the wall part)")
    door_part: _slot_prop("door_part", "Doorway wall (empty = the wall part)")
    power_door_part: _slot_prop("power_door_part", "Power door (Paint Walls: Power Door; empty = the doorway)")
    half_wall_part: _slot_prop("half_wall_part", "Half-width wall for curves and leftover lengths")
    half_window_part: _slot_prop("half_window_part", "Half-width window (empty = the half wall)")
    half_door_part: _slot_prop("half_door_part", "Half-width doorway (empty = the half wall)")
    floor_pattern: EnumProperty(
        name="Floor Pattern", update=_redraw,
        items=[('SOLID', "One Part", "Every tile the floor part"),
               ('BORDER', "Border", "Rim tiles the second part"),
               ('INLAY', "Inlay", "Inner tiles the second part"),
               ('CHECKER', "Checker", "Alternate both ways"),
               ('STRIPES', "Stripes", "Alternate rows"),
               ('RANDOM', "Random", "Mix by weight")],
        default='SOLID')
    mix: FloatProperty(name="Second Part", description="Share of tiles that get the second part",
                       default=0.3, min=0.0, max=1.0, subtype='FACTOR', update=_redraw)
    seed: IntProperty(name="Seed", default=1, min=0, update=_redraw)
    fewest_parts: BoolProperty(
        name="Fewest Parts", default=False, update=_on_fewest,
        description="Merge neighboring full floor tiles into one scaled-up tile (2x2, 3x3...). A scaled tile "
                    "is thicker too, so pick which face stays level. Only One Part and Random patterns")
    keep_level: EnumProperty(
        name="Keep Level", update=_redraw,
        items=[('TOP', "Top", "The walking surface stays level; scaled tiles grow downwards"),
               ('BOTTOM', "Bottom", "The underside stays level; scaled tiles grow upwards")],
        default='TOP')
    max_scale: IntProperty(name="Largest", description="Largest merged tile, in tiles per side",
                           default=4, min=2, max=8, update=_redraw)
    wall_style: EnumProperty(
        name="Walls", update=_redraw,
        items=[('SOLID', "Solid", "Walls only"),
               ('WINDOWS', "Windows", "Every slot a window"),
               ('ALTERNATE', "Alternate", "Every other slot a window"),
               ('BAND', "Upper Windows", "Solid ground story, windows above"),
               ('RANDOM', "Random", "Mix by weight")],
        default='SOLID')
    wall_mix: FloatProperty(name="Windows", description="Share of wall slots that get a window",
                            default=0.3, min=0.0, max=1.0, subtype='FACTOR', update=_redraw)
    painted: CollectionProperty(type=ZK_PG_broom_slot)
    paint_role: EnumProperty(name="Paint", items=ROLE_ITEMS, default='DOOR', update=_redraw,
                             description="What a click on a wall slot puts there (click it again to undo)")
    paint_part_wall: StringProperty(name="Wall Variant", default="", update=_redraw)
    paint_part_window: StringProperty(name="Window Variant", default="", update=_redraw)
    paint_part_door: StringProperty(name="Doorway Variant", default="", update=_redraw)
    paint_part_gdoor: StringProperty(name="Power Door Variant", default="", update=_redraw)
    paint_column: BoolProperty(name="All Stories", default=True, update=_redraw,
                               description="Paint the slot on every story at once")
    ring_accuracy: FloatProperty(
        name="Ring Accuracy", default=1.0, min=0.5, max=3.0, step=25, update=_redraw,
        description="Curves: how many border triangles follow the wall line. 1 = one per triangle side; "
                    "more = shorter steps that overlap and hug the curve; less = fewer pieces, gaps filled "
                    "by squares")
    ring_scale: FloatProperty(
        name="Ring Scale", default=1.2, min=1.0, max=1.5, step=5, update=_redraw,
        description="Curves: make the border triangles bigger (bases stay on the wall line) so the ring reaches "
                    "further in and closes small gaps next to the squares")
    ring_match_walls: BoolProperty(
        name="Match Walls", default=False, update=_redraw,
        description="Curves: one border triangle on each wall piece (1 to 1), whatever Ring Accuracy says")
    flip_walls: BoolProperty(name="Flip Walls", default=False, update=_redraw,
                             description="Turn every wall round (if the inside faces out)")
    extras: CollectionProperty(type=ZK_PG_broom_extra)
    preview: BoolProperty(name="Preview", default=True, update=_redraw,
                          description="Show the planned room in the viewport")
    open_room: BoolProperty(name="Room", default=False, update=lambda self, c: _on_open_panel(self, "room"))
    open_shape: BoolProperty(name="Room Shape", default=True,
                             update=lambda self, c: _on_open_panel(self, "shape"))
    open_materials: BoolProperty(name="Materials", default=False,
                                 update=lambda self, c: _on_open_panel(self, "materials"))
    open_options: BoolProperty(name="Room Tools", default=False,
                               update=lambda self, c: _on_open_panel(self, "options"))
    show_hud: BoolProperty(name="Heads-Up", default=True, update=_redraw)
    show_curve_parts: BoolProperty(name="Curve Pieces", default=False)
    room: StringProperty(name="Room", default="",
                         description="The room being edited (its empty); empty = a new room")
    tall: CollectionProperty(type=ZK_PG_broom_tall)
    checked: BoolProperty(default=False)


def settings_of(context):
    return context.scene.ziggys_kitchen.broom


# settings kept on a room's empty (Sweep Again), in this order
SAVED = ("shape", "centre_on", "size_x", "size_y", "diameter", "wall_overlap", "storeys", "floor_ground",
         "floors_between", "ceiling", "walls", "family") + SLOTS + (
         "floor_pattern", "mix", "seed", "fewest_parts", "keep_level", "max_scale", "wall_style", "wall_mix",
         "flip_walls", "ring_accuracy", "ring_match_walls", "ring_scale", "picked_loop", "picked_origin",
         "picked_count", "picked_tiles", "picked_tile_data", "copy_tiles")
EXTRA_SAVED = ("part", "role", "every", "storeys", "height", "inset", "rotation", "corner_inset")


def dump_settings(s):
    data = {k: (list(v) if not isinstance(v, (str, int, float, bool)) else v)
            for k, v in ((k, getattr(s, k)) for k in SAVED)}
    data["outline"] = s.outline.name if s.outline else ""
    data["extras"] = [{k: (list(getattr(e, k)) if k == "rotation" else getattr(e, k)) for k in EXTRA_SAVED}
                      for e in s.extras]
    data["painted"] = [[p.key, p.role, p.part] for p in s.painted]
    return json.dumps(data)


def reset_settings(s):
    """Back to a blank slate (Start Over)."""
    for k in SAVED + ("paint_role", "paint_column", "room", "outline", "paint_part_wall", "paint_part_window",
                      "paint_part_door", "paint_part_gdoor"):
        s.property_unset(k)
    s.extras.clear()
    s.painted.clear()
    s.tall.clear()
    s.checked = False


def load_settings(s, text):
    data = json.loads(text)
    fam = data.get("family", "NONE")
    for k in SAVED:
        if k in data and k != "family":
            try:
                setattr(s, k, data[k])
            except (TypeError, ValueError):
                pass
    if fam != s.family:   # set the family without letting it overwrite the saved slots
        slots = {k: getattr(s, k) for k in SLOTS}
        try:
            s.family = fam
        except TypeError:
            pass
        for k, v in slots.items():
            setattr(s, k, v)
    s.outline = bpy.data.objects.get(data.get("outline", "")) if data.get("outline") else None
    s.extras.clear()
    for e in data.get("extras", []):
        item = s.extras.add()
        for k in EXTRA_SAVED:
            if k in e:
                try:
                    setattr(item, k, e[k])
                except (TypeError, ValueError):
                    pass
        if "turn" in e and "rotation" not in e:      # rooms saved by 0.11.8 / 0.11.9
            item.rotation = (0.0, 0.0, math.radians(e["turn"]))
    s.painted.clear()
    for entry in data.get("painted", []):
        key, role = entry[0], entry[1]
        item = s.painted.add()
        item.part = entry[2] if len(entry) > 2 else ""
        item.key, item.role = key, role


def paint_slot(s, key, role, column=None, toggle=True, part=None):
    """Paint one wall slot (and its column on every storey when asked) with a
    role and the role's chosen variant. Clicking a slot that already has this
    role and variant clears it back to the style."""
    column = s.paint_column if column is None else column
    part = paint_variant(s, role) if part is None else part
    col = key.split("|", 1)[1]
    keys = [f"{st}|{col}" for st in range(MAX_STOREYS)] if column else [key]
    current = {p.key: (i, p.role, p.part) for i, p in enumerate(s.painted)}
    clear = toggle and key in current and current[key][1:] == (role, part)
    for k in keys:
        if k in current:
            continue
        if not clear and (k == key or int(k.split("|")[0]) < s.storeys):
            item = s.painted.add()
            item.key, item.role, item.part = k, role, part
    for idx in sorted((v[0] for k, v in current.items() if k in keys), reverse=True):
        if clear:
            s.painted.remove(idx)
        else:
            s.painted[idx].role = role
            s.painted[idx].part = part


# ---------------------------------------------------------------------------
# Rooms: a collection of parts + an empty that keeps the settings
# ---------------------------------------------------------------------------

ROOM_PROP = "zk_broom"          # on the room's empty: the settings (JSON)
ROOM_COLL_PROP = "zk_broom_collection"


def room_empty(obj):
    """The room empty this object belongs to (the empty itself, or the empty
    in the same collection as a part), or None."""
    if obj is None:
        return None
    if ROOM_PROP in obj:
        return obj
    for coll in obj.users_collection:
        for o in coll.objects:
            if ROOM_PROP in o:
                return o
    return None


def room_collection(empty):
    name = empty.get(ROOM_COLL_PROP, "")
    coll = bpy.data.collections.get(name) if name else None
    if coll is None and empty.users_collection:
        coll = empty.users_collection[0]
    return coll


def room_part_count(empty):
    coll = room_collection(empty)
    if coll is None:
        return 0
    return sum(1 for o in coll.objects if o is not empty and part_type(o) is not None)


def room_to_delete(context):
    """The room Delete Room acts on: the one being edited, else the selected one."""
    room = target_room(context)
    if room is None and context.active_object is not None and context.active_object.select_get():
        room = room_empty(context.active_object)
    return room


def target_room(context):
    s = settings_of(context)
    if not s.room:
        return None
    o = context.scene.objects.get(s.room)
    return o if o is not None and ROOM_PROP in o else None


def cursor_anchor(context):
    c = context.scene.cursor
    yaw = c.matrix.to_euler('XYZ').z
    return Matrix.Translation(c.location) @ Matrix.Rotation(yaw, 4, 'Z')


def anchor_of(context):
    """The room's centre (rectangles and round rooms are centred on it): the
    room being edited, else the active object (Centre On: Active Object, when
    one is active and isn't one of this room's parts), else the 3D cursor.
    Location and turn about Z only."""
    room = target_room(context)
    if room is not None:
        return room.matrix_world.normalized()
    s = settings_of(context)
    if s.shape == 'PICKED':
        return Matrix.Translation(Vector(s.picked_origin))
    obj = getattr(context, "active_object", None)
    if s.centre_on == 'ACTIVE' and obj is not None:
        yaw = obj.matrix_world.to_euler('XYZ').z
        return Matrix.Translation(obj.matrix_world.translation) @ Matrix.Rotation(yaw, 4, 'Z')
    return cursor_anchor(context)


def _from_builder(context, pid):
    """One new part made by the Base Builder (nothing selected, so it
    doesn't snap to anything), or None."""
    if not builder_available():
        return None
    view_layer = context.view_layer
    core.deselect_all(view_layer)
    view_layer.objects.active = None
    before = set(bpy.data.objects)
    try:
        result = bpy.ops.object.list_build_operator(part_id=pid)
    except (RuntimeError, TypeError):
        return None
    if 'FINISHED' not in result:
        return None
    new = [o for o in bpy.data.objects if o not in before and part_type(o) == pid]
    return new[0] if new else None


class Source:
    """Where copies of a part come from. A part made by the Base Builder (or
    kept from the room being rebuilt) is used as the first copy itself."""
    __slots__ = ("obj", "fresh")

    def __init__(self, obj, fresh):
        self.obj, self.fresh = obj, fresh


def sources_for(context, pids, keep=None):
    """{pid: Source} and [missing pids]."""
    keep = keep or {}
    out, missing = {}, []
    for pid in pids:
        if pid in keep:
            out[pid] = Source(keep[pid], True)
            continue
        ex = example(pid, context.scene)
        if ex is not None:
            out[pid] = Source(ex, False)
            continue
        new = _from_builder(context, pid)
        if new is not None:
            out[pid] = Source(new, True)
        else:
            missing.append(pid)
    return out, missing


def place_part(src, world, coll):
    if src.fresh:
        obj, src.fresh = src.obj, False
        for c in list(obj.users_collection):
            c.objects.unlink(obj)
    else:
        obj = src.obj.copy()   # shares the mesh; keeps ObjectID, UserData, colour
        if obj.animation_data:
            obj.animation_data_clear()
    obj.parent = None
    for con in list(obj.constraints):
        obj.constraints.remove(con)
    coll.objects.link(obj)
    obj.matrix_world = world
    return obj


def _new_room(context, anchor):
    base = "Broom Room"
    n = 1
    while bpy.data.collections.get(f"{base} {n}") or bpy.data.objects.get(f"{base} {n}"):
        n += 1
    name = f"{base} {n}"
    coll = bpy.data.collections.new(name)
    context.scene.collection.children.link(coll)
    empty = bpy.data.objects.new(name, None)
    empty.empty_display_type = 'ARROWS'
    empty.empty_display_size = 1.5
    coll.objects.link(empty)
    empty.matrix_world = anchor
    empty[ROOM_COLL_PROP] = coll.name
    return empty, coll


def clear_room(empty, keep=()):
    """Remove the parts of a room except `keep` (keeps the empty and the collection)."""
    coll = room_collection(empty)
    if coll is None:
        return 0
    doomed = [o for o in coll.objects if o is not empty and part_type(o) is not None and o not in keep]
    for o in doomed:
        bpy.data.objects.remove(o, do_unlink=True)
    return len(doomed)


def delete_room(empty):
    """Remove a room completely: its parts, its empty and its collection
    (other objects someone put in the collection move to the scene)."""
    coll = room_collection(empty)
    n = clear_room(empty)
    if coll is not None:
        scene_coll = bpy.context.scene.collection
        for o in list(coll.objects):
            if o is not empty and o.name not in scene_coll.objects:
                scene_coll.objects.link(o)
        bpy.data.collections.remove(coll)
    bpy.data.objects.remove(empty, do_unlink=True)
    return n


def _only_in_room(context, coll, pids):
    """{pid: one of the room's own parts} for parts found nowhere else in the scene."""
    out = {}
    if coll is None:
        return out
    inside = set(coll.objects)
    for pid in pids:
        mine = [o for o in coll.objects if o.type == 'MESH' and part_type(o) == pid and is_part(o)]
        if mine and not any(o not in inside and o.type == 'MESH' and part_type(o) == pid and is_part(o)
                            for o in context.scene.objects):
            out[pid] = mine[0]
    return out


def build(context, s):
    """Make the planned room. Returns (empty or None, made objects, missing pids).
    Nothing is made (and no room is started) when none of the parts can be placed."""
    room = target_room(context)
    anchor = anchor_of(context)
    places, _info = make_plan(s, anchor, context.scene)
    plan_anchor = _info.get("anchor", anchor)
    pids = []
    for pl in places:
        if pl.pid not in pids:
            pids.append(pl.pid)
    coll = room_collection(room) if room is not None else None
    keep = _only_in_room(context, coll, pids)
    made_new = [pid for pid in pids if pid not in keep and example(pid, context.scene) is None]
    sources, missing = sources_for(context, pids, keep)
    if not sources:
        return None, [], missing
    if any(pid in sources for pid in made_new):
        # parts the Base Builder just made: plan again with their real shapes
        # (walking surfaces, the ring's height over the tiles)
        places, _info = make_plan(s, anchor, context.scene)
        plan_anchor = _info.get("anchor", anchor)
    if room is not None:
        # a source inside the room being rebuilt (an example found there, or a
        # part the Base Builder just made into the active collection = this
        # room's) must survive clearing: it becomes the first copy instead
        for src in sources.values():
            if coll is not None and src.obj.name in coll.objects:
                src.fresh = True
        clear_room(room, keep={src.obj for src in sources.values() if src.fresh} | set(keep.values()))
        empty = room
    else:
        empty, coll = _new_room(context, anchor)
    made = []
    for pl in places:
        src = sources.get(pl.pid)
        if src is not None:
            made.append(place_part(src, world_matrix(plan_anchor, pl.game), coll))
    for src in sources.values():       # a kept or newly made part that ended up unused
        if src.fresh:
            bpy.data.objects.remove(src.obj, do_unlink=True)
    empty[ROOM_PROP] = dump_settings(s)
    s.room = empty.name
    view_layer = context.view_layer
    view_layer.update()
    core.deselect_all(view_layer)
    if empty.name in view_layer.objects:
        empty.select_set(True)
        view_layer.objects.active = empty
    return empty, made, missing


# ---------------------------------------------------------------------------
# Two-storey check on parts already in the scene
# ---------------------------------------------------------------------------

def _world_box(obj):
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    lo = Vector((min(p[i] for p in pts) for i in range(3)))
    hi = Vector((max(p[i] for p in pts) for i in range(3)))
    return lo, hi


def is_flat(lo, hi):
    """Floor or ceiling-like: wide and thin (lying flat in the world)."""
    dz = hi.z - lo.z
    short = min(hi.x - lo.x, hi.y - lo.y)
    return dz < 1.5 and short > 1.0 and dz < 0.25 * short


def is_wallish(lo, hi):
    """A standing part: at least 2 m tall and thin one way."""
    dz = hi.z - lo.z
    return dz >= 2.0 and min(hi.x - lo.x, hi.y - lo.y) < 0.6 * dz


def _covered_height(scene, depsgraph, lo, hi):
    """Height from a floor's top to whatever is above it, or None when any of
    five points (the middle and four points 30% in from its corners) sees open
    sky: the floor must be covered when looked at along global Z."""
    top = hi.z
    cx, cy = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2
    dx, dy = (hi.x - lo.x) * 0.3, (hi.y - lo.y) * 0.3
    up = Vector((0.0, 0.0, 1.0))
    heights = []
    for x, y in ((cx, cy), (cx - dx, cy - dy), (cx + dx, cy - dy), (cx + dx, cy + dy), (cx - dx, cy + dy)):
        hit, loc, _n, _i, _o, _m = scene.ray_cast(depsgraph, Vector((x, y, top + 0.05)), up)
        if not hit:
            return None
        heights.append(loc.z - top)
    return min(heights)


def find_tall_rooms(context, objects):
    """Rooms over two standard wall heights among parts already built:
    [(floor tiles, clear height)]. Only floors with something above covering
    them (looked at along global Z) count, so open platforms and walkways are
    left alone; covered floors at the same level that touch and have about the
    same height are one room, and a room needs a standing part (a wall) on or
    near it."""
    scene = context.scene
    depsgraph = context.evaluated_depsgraph_get()
    flats, walls = [], []
    for o in scene.objects if objects is None else objects:
        if o.type != 'MESH' or not is_part(o) or not len(o.bound_box):
            continue
        lo, hi = _world_box(o)
        if is_flat(lo, hi):
            flats.append((o, lo, hi))
    for o in scene.objects:
        if o.type == 'MESH' and len(o.bound_box) and o.visible_get():
            lo, hi = _world_box(o)
            if is_wallish(lo, hi):
                walls.append((lo, hi))
    tall = []
    for o, lo, hi in flats:
        h = _covered_height(scene, depsgraph, lo, hi)
        if h is not None and h > TWO_STOREY + TALL_TOLERANCE:
            tall.append((o, lo, hi, h))
    # group into rooms: same level, touching, about the same height
    rooms, seen = [], set()
    for k, (o, lo, hi, h) in enumerate(tall):
        if k in seen:
            continue
        group, todo = [k], [k]
        seen.add(k)
        while todo:
            a = todo.pop()
            _oa, la, ha, hgt = tall[a]
            for m, (_ob, lb, hb, hb_h) in enumerate(tall):
                if m in seen or abs(hb.z - ha.z) > 0.3 or abs(hb_h - hgt) > 0.5:
                    continue
                if lb.x <= ha.x + 0.3 and la.x <= hb.x + 0.3 and lb.y <= ha.y + 0.3 and la.y <= hb.y + 0.3:
                    seen.add(m)
                    group.append(m)
                    todo.append(m)
        glo = Vector((min(tall[m][1].x for m in group) - 1.0, min(tall[m][1].y for m in group) - 1.0,
                      min(tall[m][1].z for m in group) - 0.5))
        ghi = Vector((max(tall[m][2].x for m in group) + 1.0, max(tall[m][2].y for m in group) + 1.0,
                      max(tall[m][2].z for m in group) + max(tall[m][3] for m in group)))
        near = any(wl.x <= ghi.x and glo.x <= wh.x and wl.y <= ghi.y and glo.y <= wh.y and
                   wl.z <= ghi.z and glo.z <= wh.z for wl, wh in walls)
        if near:
            rooms.append(([tall[m][0] for m in group], max(tall[m][3] for m in group)))
    return rooms


# ---------------------------------------------------------------------------
# Preview and heads-up
# ---------------------------------------------------------------------------

RED = (1.0, 0.3, 0.25, 1.0)
AMBER = (1.0, 0.65, 0.2, 1.0)
GREY = (0.8, 0.8, 0.8, 0.85)
WHITE = (1.0, 1.0, 1.0, 0.95)
GREEN = (0.5, 1.0, 0.55, 1.0)
ROLE_COLOURS = {
    'floor': (1.0, 0.6, 0.15), 'accent': (0.3, 0.8, 1.0), 'ceiling': (0.75, 0.75, 0.75),
    'wall': (1.0, 0.85, 0.3), 'window': (0.45, 0.7, 1.0), 'door': (0.4, 1.0, 0.45), 'extra': (1.0, 0.45, 1.0),
}
WALL_COLOURS = {ROLE_COLOURS[r] for r in ('wall', 'window', 'door')}
TALL_TINT = (1.0, 0.15, 0.1, 0.35)
HOVER = (1.0, 1.0, 1.0, 1.0)

_cache = {"key": None, "plan": None}
_paint = {"on": False, "hover": None, "stop": False}


def _plan_key(context, s, anchor):
    out = s.outline
    okey = None
    if out is not None:
        data = getattr(out, "data", None)
        okey = (out.name, tuple(map(tuple, out.matrix_world)), getattr(data, "name", ""),
                len(getattr(data, "vertices", ())) or len(getattr(data, "splines", ())))
    return (dump_settings(s), tuple(map(tuple, anchor)), okey, s.room, len(context.scene.objects))


def current_plan(context):
    """(places, info, anchor) for the panel and preview, cached until a setting changes."""
    s = settings_of(context)
    anchor = anchor_of(context)
    key = _plan_key(context, s, anchor)
    if _cache["key"] != key:
        places, info = make_plan(s, anchor, context.scene)
        _cache["key"], _cache["plan"] = key, (places, info, info.get("anchor", anchor))
    return _cache["plan"]


def missing_parts(context, places):
    """Parts the build can't make: no example in the scene and no Base Builder."""
    if builder_available():
        return []
    return [pid for pid in count_by(places) if example(pid, context.scene) is None]


def report_lines(context):
    """[(text, colour)] for the heads-up (or the panel)."""
    s = settings_of(context)
    places, info, _anchor = current_plan(context)
    lines = []
    if _paint["on"]:
        var = paint_variant(s, s.paint_role)
        lines.append((f"Painting walls: click a slot for {dict((i[0], i[1]) for i in ROLE_ITEMS)[s.paint_role]}"
                      f"{' - ' + part_name_of(var) if var else ''}"
                      f"{' on every story' if s.paint_column else ''} (again to undo); right-click or Esc to finish",
                      GREEN))
    if not info["slots"] and not info["cells"]:
        if s.shape == 'OUTLINE':
            lines.append(("The Broom: pick an outline (a mesh or a curve with a closed loop)", AMBER))
        elif s.shape == 'PICKED':
            lines.append(("The Broom: select floor tiles, then Use Selected Tiles (Room Shape)", AMBER))
        return lines
    p, h = info["pitch"], info["storey"]
    if s.shape == 'RECT':
        size = f"{len(info['cells'])} tiles, {s.size_x * p:.1f} x {s.size_y * p:.1f} m"
    else:
        loop = info["loop"]
        xs = [q[0] for q in loop]
        ys = [q[1] for q in loop]
        size = f"{info['area']:.0f} m2, {max(xs) - min(xs):.1f} x {max(ys) - min(ys):.1f} m"
    head = f"The Broom: {size}, {s.storeys} {'stories' if s.storeys > 1 else 'story'}"
    lines.append((head + (f" ({s.storeys * h:.2f} m)" if s.walls else ""), WHITE))
    room = target_room(context)
    if room is not None:
        lines.append((f"  Sweeping again: {room.name} (replaces its parts)", GREEN))
    counts = count_by(places)
    if counts:
        top = sorted(counts.items(), key=lambda kv: -kv[1])
        parts = ", ".join(f"{pid} {n}" for pid, n in top[:5]) + (", ..." if len(top) > 5 else "")
        lines.append((f"  Parts: {len(places)} ({parts})", GREY))
    for pid, (n, sc) in sorted(info.get("fits", {}).items()):
        if n > 1:
            lines.append((f"  {pid} fills each tile as {n} x {n}", GREY))
        else:
            lines.append((f"  {pid} scaled {sc:.2f}x to fit the {info['pitch']:.2f} m tiles", AMBER))
    if info["scaled"]:
        lines.append((f"  Scaled floors: {info['scaled']} (up to {info['max_scale']}x), "
                      f"{'top' if s.keep_level == 'TOP' else 'bottom'} kept level", GREY))
    if len(places) > BIG_BUILD:
        lines.append((f"  Big build: {len(places):,} parts (asks before building)", AMBER))
    for _a, _b, height in info["tall"][:1]:
        lines.append((f"  Room over two stories: {height:.2f} m floor to ceiling (limit {TWO_STOREY:.2f} m)", RED))
        lines.append(("    Weather on planets, spacewalking on corvettes", RED))
    if open_top(s):
        lines.append(("  No ceiling: open to the sky", GREY))
    for pid in missing_parts(context, places):
        lines.append((f"  {pid}: none in the scene and no Base Builder: won't be placed", AMBER))
    for text in info["warnings"]:
        lines.append(("  " + text, AMBER))
    return lines


def _box_corners(lo, hi):
    return [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]


def _quad(m, pts):
    return [m @ Vector(v) for v in pts]


def preview_geometry(context):
    """{colour: (tris, lines)} in world space."""
    places, info, anchor = current_plan(context)
    tall_levels = {a for a, _b, _h in info["tall"]}
    hover = set(_paint["hover"] or ())
    boxes = {}
    out = {}
    for pl in places:
        if pl.pid not in boxes:
            boxes[pl.pid] = (part_box(pl.pid, context.scene), is_triangle(pl.pid), tri_side(pl.pid, context.scene))
        (lo, hi, _m), tri, side = boxes[pl.pid]
        m = world_matrix(anchor, pl.game)
        rgb = ROLE_COLOURS.get(pl.role, (1.0, 1.0, 1.0))
        tris, lines = out.setdefault(rgb, ([], []))
        if pl.role in ('floor', 'accent', 'ceiling'):
            y = hi.y
            if tri:
                r = side / math.sqrt(3.0)
                q = _quad(m, [(r * math.cos(math.radians(a)), y, r * math.sin(math.radians(a)))
                              for a in (60.0, 180.0, 300.0)])
                lines += [q[0], q[1], q[1], q[2], q[2], q[0]]
                tris += q
                face = q
            else:
                q = _quad(m, ((lo.x, y, lo.z), (hi.x, y, lo.z), (hi.x, y, hi.z), (lo.x, y, hi.z)))
                lines += [q[0], q[1], q[1], q[2], q[2], q[3], q[3], q[0]]
                face = [q[0], q[1], q[2], q[0], q[2], q[3]]
                tris += face
            if pl.role != 'ceiling' and pl.level in tall_levels:
                t, _l = out.setdefault(TALL_TINT, ([], []))
                t += face
        elif pl.role in ('wall', 'window', 'door'):
            q = _quad(m, ((lo.x, lo.y, 0.0), (hi.x, lo.y, 0.0), (hi.x, hi.y, 0.0), (lo.x, hi.y, 0.0)))
            lines += [q[0], q[1], q[1], q[2], q[2], q[3], q[3], q[0]]
            if pl.role != 'wall':
                lines += [q[0], q[2], q[1], q[3]]
            tris += [q[0], q[1], q[2], q[0], q[2], q[3]]
            if pl.key in hover:
                _t, hl = out.setdefault(HOVER, ([], []))
                hl += [q[0], q[1], q[1], q[2], q[2], q[3], q[3], q[0]]
        else:
            c = [m @ v for v in _box_corners(lo, hi)]
            for a, b in ((0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7), (0, 4), (1, 5), (2, 6),
                         (3, 7)):
                lines += [c[a], c[b]]
    # Picked: wall spots where a full wall doesn't fit (half walls / overlaps)
    odd = info.get("odd_slots") or ()
    if odd and settings_of(context).shape == 'PICKED':
        h_ = info["storey"]
        _t, ol = out.setdefault(AMBER, ([], []))
        for sl in info["slots"]:
            if sl.col not in odd:
                continue
            half = (GRID if sl.kind == 'full' else HALF) / 2
            gx, gz = room_to_game(sl.x, sl.y)
            for st in range(settings_of(context).storeys):
                m = world_matrix(anchor, game_matrix(gx, st * h_, gz, sl.turn))
                q = _quad(m, ((-half, 0, 0), (half, 0, 0), (half, h_, 0), (-half, h_, 0)))
                ol += [q[0], q[1], q[1], q[2], q[2], q[3], q[3], q[0], q[0], q[2]]
                ol.append(q[1])
                ol.append(q[3])
    # open (painted) slots and hovered open slots: a dashed-looking outline
    if _paint["on"]:
        s = settings_of(context)
        h = info["storey"]
        paint = painted(s)
        for storey in range(s.storeys):
            for sl in info["slots"]:
                key = slot_key(storey, sl)
                if paint.get(key) != 'OPEN' and key not in hover:
                    continue
                if any(pl.key == key for pl in places):
                    continue
                half = (GRID if sl.kind == 'full' else HALF) / 2
                gx, gz = room_to_game(sl.x, sl.y)
                m = world_matrix(anchor, game_matrix(gx, storey * h, gz, sl.turn))
                q = _quad(m, ((-half, 0, 0), (half, 0, 0), (half, h, 0), (-half, h, 0)))
                _t, ol = out.setdefault(HOVER if key in hover else GREY, ([], []))
                ol += [q[0], q[1], q[1], q[2], q[2], q[3], q[3], q[0]]
    return out


def slot_quads(context):
    """[(key, world matrix, half width, height)] of every wall slot on every storey."""
    s = settings_of(context)
    _places, info, anchor = current_plan(context)
    h = info["storey"]
    p = info["pitch"]
    full_w = part_width(s.wall_part, context.scene) if s.wall_part else p
    half_w = part_width(s.half_wall_part, context.scene) if s.half_wall_part else full_w / 2
    out = []
    for storey in range(s.storeys):
        for sl in info["slots"]:
            gx, gz = room_to_game(sl.x, sl.y)
            m = world_matrix(anchor, game_matrix(gx, storey * h, gz, sl.turn))
            out.append((slot_key(storey, sl), m, (full_w if sl.kind == 'full' else half_w) / 2, h))
    return out


PICK_DEPTH = 0.35     # a part this close in front of a wall slot is the wall itself (its thickness)


def _blocked(context, origin, direction, dist, ignore=()):
    """True when something in the scene is hit before `dist` along the ray."""
    if dist <= PICK_DEPTH:
        return False
    depsgraph = context.evaluated_depsgraph_get()
    start = Vector(origin)
    left = dist - PICK_DEPTH
    for _k in range(8):            # step past ignored objects
        hit, loc, _n, _i, obj, _m = context.scene.ray_cast(depsgraph, start, direction, distance=left)
        if not hit:
            return False
        if obj is None or obj.name not in ignore:
            return True
        step = (loc - start).length + 1e-3
        start = loc + direction * 1e-3
        left -= step
        if left <= 0:
            return False
    return False


def slot_hit(context, origin, direction):
    """The wall slot the view ray meets first, or None when it meets nothing
    or something else is in front of it (painting never reaches through)."""
    direction = Vector(direction).normalized()
    origin = Vector(origin)
    best = None
    for key, m, hw, h in slot_quads(context):
        inv = m.inverted_safe()
        o = inv @ origin
        d = inv.to_3x3() @ direction
        if abs(d.z) < 1e-6:
            continue
        tt = -o.z / d.z
        if tt <= 0:
            continue
        q = o + d * tt
        if -hw <= q.x <= hw and 0.0 <= q.y <= h and (best is None or tt < best[1]):
            best = (key, tt)
    if best is None:
        return None
    if _blocked(context, origin, direction, best[1]):
        return None
    return best[0]


def slot_under_mouse(context, region, rv3d, mx, my):
    """The wall slot under the mouse: the first one the view ray meets, unless
    something is in front of it. Near a slot seen edge-on, the nearest slot
    centre on screen (also only when nothing is in front of it)."""
    from bpy_extras.view3d_utils import (location_3d_to_region_2d, region_2d_to_origin_3d,
                                         region_2d_to_vector_3d)
    origin = region_2d_to_origin_3d(region, rv3d, (mx, my))
    direction = region_2d_to_vector_3d(region, rv3d, (mx, my))
    key = slot_hit(context, origin, direction)
    if key is not None:
        return key
    ui = max(context.preferences.system.ui_scale, 0.5)
    best, best_d = None, 12.0 * ui
    for k, m, _hw, h in slot_quads(context):
        co = m @ Vector((0.0, h / 2, 0.0))
        p2 = location_3d_to_region_2d(region, rv3d, co)
        if p2 is None:
            continue
        d = math.hypot(p2.x - mx, p2.y - my)
        if d < best_d:
            best, best_d = (k, co), d
    if best is None:
        return None
    k, co = best
    eye = region_2d_to_origin_3d(region, rv3d, location_3d_to_region_2d(region, rv3d, co))
    ray = co - eye
    return None if _blocked(context, eye, ray.normalized(), ray.length) else k


_draw_handle = None
_hud_handle = None


def _active(context):
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "ziggys_kitchen"):
        return None
    s = scene.ziggys_kitchen.broom
    if not (s.preview or _paint["on"]) or not core.is_open(KEY) or context.mode != 'OBJECT':
        return None
    return s


def draw_preview():
    context = bpy.context
    if _active(context) is None:
        return
    # Over a built room (editing it, or painting) the parts sit exactly where
    # the preview walls are and hide them: draw the wall roles on top.
    xray = _paint["on"] or target_room(context) is not None
    for colour, (tris, lines) in preview_geometry(context).items():
        if colour == TALL_TINT:
            core.draw_tris(tris, colour, depth=False)
        elif colour == HOVER:
            core.draw_lines(lines, colour, width=4.0, depth=False)
        elif len(colour) == 4:
            core.draw_lines(lines, colour, width=1.5, depth=not xray)
        elif xray and colour in WALL_COLOURS:
            core.draw_tris(tris, (*colour, 0.08), depth=False)
            core.draw_lines(lines, (*colour, 0.9), width=1.5, depth=False)
        else:
            core.draw_tris(tris, (*colour, 0.12))
            core.draw_lines(lines, (*colour, 0.9), width=1.5)


def draw_hud():
    import blf
    context = bpy.context
    s = _active(context)
    region = context.region
    if s is None or region is None or not (s.show_hud or _paint["on"]):
        return
    lines = report_lines(context)
    if not s.show_hud:
        lines = lines[:1]
    if not lines:
        return
    ui = max(context.preferences.system.ui_scale, 0.5)
    size = int(12 * ui)
    x = 20 * ui
    top = region.height
    area = getattr(context, "area", None)
    if area is not None and context.preferences.system.use_region_overlap:
        for r in area.regions:
            if r.type == 'TOOLS' and r.width > 1 and r.x <= region.x + 2:
                x = max(x, r.width + 12 * ui)
            if r.type in {'HEADER', 'TOOL_HEADER'} and r.height > 1 and r.y >= region.y + region.height - r.height - 2:
                top -= r.height
    y = top - 78 * ui            # below Blender's own viewport text
    font = 0
    blf.size(font, size)
    for msg, colour in lines:
        blf.color(font, 0.0, 0.0, 0.0, 0.8)
        blf.position(font, x + 1, y - 1, 0)
        blf.draw(font, msg)
        blf.color(font, *colour)
        blf.position(font, x, y, 0)
        blf.draw(font, msg)
        y -= size * 1.5


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class ZK_OT_broom_build(bpy.types.Operator):
    """Build the room shown in the preview (one undo step).
Parts are copies of ones already in the scene, or made by the NMS Base Builder when there are none.
When a room is being edited, its parts are replaced"""
    bl_idname = "object.zk_broom_build"
    bl_label = "Sweep"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT':
            cls.poll_message_set("Works in Object Mode")
            return False
        s = settings_of(context)
        if not any(getattr(s, k) for k in SLOTS) and not len(s.extras):
            cls.poll_message_set("Pick a family or at least one part")
            return False
        if s.shape == 'OUTLINE' and s.outline is None:
            cls.poll_message_set("Pick an outline (a mesh or a curve)")
            return False
        if s.shape == 'PICKED' and not s.picked_loop:
            cls.poll_message_set("Select floor tiles and click Use Selected Tiles")
            return False
        if s.shape == 'PICKED' and s.picking:
            cls.poll_message_set("Finish Add/Remove Tiles first (Done or Cancel)")
            return False
        return True

    def invoke(self, context, event):
        places, _info, _a = current_plan(context)
        if len(places) > BIG_BUILD:
            return context.window_manager.invoke_confirm(
                self, event, title=f"Make {len(places):,} parts?",
                message="Very large part counts can hit the game's part limits and slow Blender down",
                confirm_text="Build Anyway", icon='WARNING')
        return self.execute(context)

    def execute(self, context):
        s = settings_of(context)
        if _paint["on"]:
            _paint["stop"] = True        # Paint Walls ends first (its next event), so its undo step comes before this
        places, info, _a = current_plan(context)
        if not places:
            self.report({'WARNING'}, "Nothing to build: no tiles or walls in the footprint")
            return {'CANCELLED'}
        again = target_room(context) is not None
        empty, made, missing = build(context, s)
        _cache["key"] = None
        if empty is None:
            self.report({'WARNING'}, "Nothing built: none of the parts is in the scene and the NMS Base Builder "
                                     f"isn't enabled ({', '.join(missing)}). Place one of each first")
            return {'CANCELLED'}
        msg = f"{'Swept again' if again else 'Swept'} {empty.name}: {len(made)} parts"
        if missing:
            msg += f"; not placed (none in the scene, no Base Builder): {', '.join(missing)}"
        if info["tall"]:
            msg += f"; room over two stories ({info['tall'][0][2]:.2f} m): weather / spacewalking"
        self.report({'WARNING'} if missing or info["tall"] else {'INFO'}, msg)
        return {'FINISHED'}


class ZK_OT_broom_new_room(bpy.types.Operator):
    """Stop editing this room (it stays as it is) and plan a new one: the next Sweep makes a new room"""
    bl_idname = "object.zk_broom_new_room"
    bl_label = "New Room"

    def execute(self, context):
        s = settings_of(context)
        s.room = ""
        s.preview = True
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_broom_done(bpy.types.Operator):
    """Finish with this room: it stays as built, nothing is being edited and the preview is hidden.
Select any room later and press Edit Room to change it again"""
    bl_idname = "object.zk_broom_done"
    bl_label = "Done"

    def execute(self, context):
        s = settings_of(context)
        s.room = ""
        s.preview = False
        _paint["on"] = False
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_broom_edit_room(bpy.types.Operator):
    """Load the selected room's settings so you can change them and Sweep Again.
Move the room's empty to move where it rebuilds"""
    bl_idname = "object.zk_broom_edit_room"
    bl_label = "Edit Room"

    @classmethod
    def poll(cls, context):
        if room_empty(context.active_object) is None:
            cls.poll_message_set("Select a room made by The Broom (its empty or any of its parts)")
            return False
        return True

    def execute(self, context):
        empty = room_empty(context.active_object)
        s = settings_of(context)
        try:
            load_settings(s, empty[ROOM_PROP])
        except (ValueError, TypeError):
            self.report({'WARNING'}, f"{empty.name}: its settings couldn't be read")
            return {'CANCELLED'}
        s.room = empty.name
        s.preview = True
        _cache["key"] = None
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_broom_delete_room(bpy.types.Operator):
    """Delete a room: all its parts, its empty and its collection (the room being
edited, else the selected room). The preview is hidden afterwards"""
    bl_idname = "object.zk_broom_delete_room"
    bl_label = "Delete Room"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if room_to_delete(context) is None:
            cls.poll_message_set("Select a room made by The Broom (its empty or any of its parts)")
            return False
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title=f"Delete {room_to_delete(context).name}?",
            message="Removes every part of this room (Ctrl+Z brings it back)", confirm_text="Delete")

    def execute(self, context):
        s = settings_of(context)
        empty = room_to_delete(context)
        name = empty.name
        n = delete_room(empty)
        s.room = ""
        s.preview = False           # nothing left on screen; the eye plans a new room
        _cache["key"] = None
        core.tag_redraw(context)
        self.report({'INFO'}, f"Deleted {name} ({n} parts). Turn the preview on (eye) to plan a new room")
        return {'FINISHED'}


class ZK_OT_broom_reset(bpy.types.Operator):
    """Start over: every Broom setting back to its default (rooms already built stay)"""
    bl_idname = "object.zk_broom_reset"
    bl_label = "Start Over"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="Start over?", message="Clears the parts, patterns, painted walls and other parts",
            confirm_text="Start Over")

    def execute(self, context):
        reset_settings(settings_of(context))
        _cache["key"] = None
        core.tag_redraw(context)
        return {'FINISHED'}


OVERLAY_REGIONS = {'UI', 'TOOLS', 'HEADER', 'TOOL_HEADER', 'ASSET_SHELF', 'ASSET_SHELF_HEADER', 'NAVIGATION_BAR',
                   'HUD', 'FOOTER'}


def view_region_at(context, event):
    """(window region, region_3d, mx, my) of the 3D view under the mouse, or
    None when the mouse is over the sidebar, toolbar, a header or another
    area (so clicks there go to Blender as usual)."""
    area = context.area
    if area is None or area.type != 'VIEW_3D':
        return None
    x, y = event.mouse_x, event.mouse_y
    for r in area.regions:
        if r.type in OVERLAY_REGIONS and r.width > 1 and r.height > 1 and \
                r.x <= x < r.x + r.width and r.y <= y < r.y + r.height:
            return None
    for r in area.regions:
        if r.type == 'WINDOW' and r.x <= x < r.x + r.width and r.y <= y < r.y + r.height:
            rv3d = r.data if getattr(r, "data", None) is not None else context.space_data.region_3d
            return r, rv3d, x - r.x, y - r.y
    return None


def object_under_mouse(context, region, rv3d, mx, my):
    """The visible object under the mouse (ray cast through the scene), or None."""
    from bpy_extras.view3d_utils import region_2d_to_origin_3d, region_2d_to_vector_3d
    origin = region_2d_to_origin_3d(region, rv3d, (mx, my))
    direction = region_2d_to_vector_3d(region, rv3d, (mx, my))
    depsgraph = context.evaluated_depsgraph_get()
    hit, _loc, _nor, _idx, obj, _m = context.scene.ray_cast(depsgraph, origin, direction)
    if not hit or obj is None:
        return None
    return getattr(obj, "original", obj)


def pick_check(obj):
    """(ObjectID, '') for a usable part, else (None, why not)."""
    if obj is None:
        return None, "Nothing there"
    if "GroupID" in obj or "child_cache" in obj:
        return None, f"{obj.name} is a Base Builder group, not a single part"
    pid = part_type(obj)
    if pid is None:
        parent = obj.parent
        if parent is not None and ("GroupID" in parent or "child_cache" in parent):
            return None, f"{obj.name} is inside a Base Builder group: pick a loose part"
        return None, f"{obj.name} isn't a part (no ObjectID)"
    if pid not in parts_table():
        return pid, f"{pid} isn't in the parts list (new or custom part): used anyway"
    return pid, ""


def pick_from_selection(context, s):
    """Take the selected floor tiles as the Picked footprint. Returns (message, ok)."""
    sel = list(context.selected_objects)
    active = context.active_object
    if active in sel:
        sel.remove(active)
        sel.insert(0, active)
    polys, origins, objs = picked_polys(sel, with_objects=True)
    if not polys:
        return "Select floor tiles (flat parts: full, quarter or triangle floors) first", False
    loops = tiles_outline(polys)
    if not loops:
        return "Couldn't trace an outline round the selected tiles", False
    first = not s.picked_loop
    room = target_room(context)
    if room is not None:
        # editing a built room: keep its place (the room's empty), outline relative to it
        to_local = room.matrix_world.normalized().inverted()
        s.picked_origin = room.matrix_world.translation
        z0 = room.matrix_world.translation.z
        rel = [[list((to_local @ Vector((x, y, z0))).to_2d()) for x, y in lp] for lp in loops]
    else:
        zs = sorted(o.z for o in origins)
        cx = sum(o.x for o in origins) / len(origins)
        cy = sum(o.y for o in origins) / len(origins)
        s.picked_origin = Vector((cx, cy, zs[len(zs) // 2]))
        rel = [[[x - cx, y - cy] for x, y in lp] for lp in loops]
    s.picked_count = len(polys)
    s.picked_tiles = "\t".join(o.name for o in objs)
    # where each tile sits in the game frame relative to the room (new room: the picked origin; edited
    # room: its empty), so floors and ceilings can copy them (Copy Picked Tiles)
    to_room = room.matrix_world.normalized().inverted() if room is not None \
        else Matrix.Translation(-Vector(s.picked_origin))
    s.picked_tile_data = json.dumps([[part_type(o), [round(c, 5) for row in (RX90.inverted() @ (to_room @ o.matrix_world))
                                                      for c in row]] for o in objs])
    s.picked_loop = json.dumps([[[round(v[0], 4), round(v[1], 4)] for v in lp] for lp in rel])
    s.shape = 'PICKED'
    msg = f"Picked {len(polys)} tiles: {len(loops)} building(s)"
    if first:
        # the first pick sets the family from the first tile (the active one first)
        code = part_type(objs[0]).split("_", 1)[0] if "_" in (part_type(objs[0]) or "") else ""
        if code in dict(FAMILIES) and s.family != code:
            s.family = code
            msg += f", family {dict(FAMILIES)[code]}"
        if s.floor_ground:
            s.floor_ground = False
            msg += "; Ground Floor off (your tiles are the floor)"
    s.preview = True
    return msg, True


def _point_in(px, py, loop):
    inside = False
    n = len(loop)
    for i in range(n):
        (x1, y1), (x2, y2) = loop[i], loop[(i + 1) % n]
        if (y1 > py) != (y2 > py) and px < x1 + (py - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def picked_world_loops(s, room=None):
    """The picked outline(s) in world XY: relative to the room's empty when
    editing a built room, else to picked_origin (as pick_from_selection stores them)."""
    try:
        loops = json.loads(s.picked_loop) if s.picked_loop else []
    except ValueError:
        return []
    if room is not None:
        m = room.matrix_world.normalized()
        return [[tuple((m @ Vector((x, y, 0.0))).to_2d()) for x, y in lp] for lp in loops]
    ox, oy = s.picked_origin[0], s.picked_origin[1]
    return [[(x + ox, y + oy) for x, y in lp] for lp in loops]


def picked_tile_objects(context, s, room=None):
    """The floor tiles of the current pick: the ones stored by name; when
    some of those names are gone (a Sweep Again rebuilds a room's own tiles
    under new names), also every floor-level flat part whose centre is
    inside the picked outline. Hidden ones included."""
    view_layer = context.view_layer
    loops = picked_world_loops(s, room)
    z0 = room.matrix_world.translation.z if room is not None else s.picked_origin[2]

    def on_footprint(o):
        """A floor-level flat part with its centre inside the picked outline."""
        if o.type != 'MESH' or part_type(o) is None:
            return False
        if abs(o.matrix_world.translation.z - z0) > 0.6:          # floor level only (not ceilings)
            return False
        lo, hi = _world_box(o)
        if not is_flat(lo, hi):
            return False
        cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
        return any(_point_in(cx, cy, lp) for lp in loops)

    out = {}
    names = [n for n in (s.picked_tiles or "").split("\t") if n]
    for name in names:
        o = view_layer.objects.get(name)
        # a name can come back on another object (renamed / deleted tiles): check it is on the footprint
        if o is not None and (not loops or on_footprint(o)):
            out[o.name] = o
    if len(out) == len(names) or not loops:
        return list(out.values())          # all still there under their names
    for o in view_layer.objects:
        if o.name not in out and on_footprint(o):
            out[o.name] = o
    return list(out.values())


class ZK_OT_broom_pick_tiles(bpy.types.Operator):
    """Use the selected floor tiles (full, quarter or triangle floors) as the room's footprint: walls go round
the outer edge of each group of tiles. The first pick sets the family from the tiles and turns Ground Floor off
(your tiles are the floor)"""
    bl_idname = "object.zk_broom_pick_tiles"
    bl_label = "Use Selected Tiles"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = settings_of(context)
        msg, ok = pick_from_selection(context, s)
        self.report({'INFO'} if ok else {'WARNING'}, msg)
        core.tag_redraw(context)
        return {'FINISHED'} if ok else {'CANCELLED'}


class ZK_OT_broom_pick_edit(bpy.types.Operator):
    """Add or remove floor tiles from the picked footprint: the room being edited and the preview hide and the
picked tiles are selected; Shift-click tiles to add or remove them, then Done"""
    bl_idname = "object.zk_broom_pick_edit"
    bl_label = "Add/Remove Tiles"
    bl_options = {'REGISTER', 'UNDO'}

    action: EnumProperty(items=[('START', "Add/Remove Tiles", ""), ('DONE', "Done", ""),
                                ('CANCEL', "Cancel", "")], default='START')

    @classmethod
    def description(cls, context, props):
        if props.action == 'DONE':
            return "Use the tiles selected now as the footprint and show the room again"
        if props.action == 'CANCEL':
            return "Keep the footprint as it was and show the room again"
        return cls.__doc__

    def execute(self, context):
        s = settings_of(context)
        view_layer = context.view_layer
        if self.action == 'START':
            room = target_room(context)
            hidden = []
            picked = {o.name for o in picked_tile_objects(context, s, room)}
            coll = room_collection(room) if room is not None else None
            if coll is not None:
                for o in coll.objects:
                    # the picked tiles stay visible (they may be the room's own floor tiles):
                    # a hidden object can't be selected, so they used to drop out of the pick
                    if o is not room and o.name not in picked and o.name in view_layer.objects and not o.hide_get():
                        o.hide_set(True)
                        hidden.append(o.name)
            s.picking_hidden = "\t".join(hidden)
            s.picking_preview = s.preview
            s.preview = False
            s.picking = True
            core.deselect_all(view_layer)
            first = None
            for name in sorted(picked):
                o = view_layer.objects.get(name)
                if o is not None and not o.hide_get():
                    o.select_set(True)
                    first = first or o
            if first is not None:
                view_layer.objects.active = first
            self.report({'INFO'}, "Shift-click floor tiles to add or remove them, then Done")
            core.tag_redraw(context)
            return {'FINISHED'}
        ok, msg = True, "Footprint kept"
        if self.action == 'DONE':
            msg, ok = pick_from_selection(context, s)
            if not ok:
                self.report({'WARNING'}, msg)
                return {'CANCELLED'}
        for name in (s.picking_hidden or "").split("\t"):
            o = bpy.data.objects.get(name)
            if o is not None and o.name in view_layer.objects:
                o.hide_set(False)
        s.picking_hidden = ""
        s.picking = False
        s.preview = True if self.action == 'DONE' else s.picking_preview
        self.report({'INFO'}, msg)
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_broom_pick(bpy.types.Operator):
    """Pick a part in the viewport for this slot: click any visible part. Things that aren't parts are refused.
Right-click or Esc to stop"""
    bl_idname = "object.zk_broom_pick"
    bl_label = "Pick Part"
    bl_options = {'REGISTER', 'UNDO'}

    slot: StringProperty(options={'HIDDEN'})
    index: IntProperty(default=-1, options={'HIDDEN'})
    obj_name: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        if context.area is None or context.area.type != 'VIEW_3D':
            cls.poll_message_set("Use it from the 3D Viewport")
            return False
        return True

    def _set(self, context, pid):
        s = settings_of(context)
        if self.index >= 0:
            if self.index >= len(s.extras):
                return False
            s.extras[self.index].part = pid
        elif self.slot in SLOTS:
            setattr(s, self.slot, pid)
        else:
            return False
        return True

    def execute(self, context):
        obj = context.scene.objects.get(self.obj_name) if self.obj_name else None
        pid, why = pick_check(obj)
        if pid is None:
            self.report({'WARNING'}, why)
            return {'CANCELLED'}
        if why:
            self.report({'WARNING'}, why)
        return {'FINISHED'} if self._set(context, pid) else {'CANCELLED'}

    def invoke(self, context, event):
        if self.obj_name:
            return self.execute(context)
        context.window.cursor_modal_set('EYEDROPPER')
        what = SLOT_LABELS.get(self.slot, "Other Part")
        context.area.header_text_set(f"Pick a part for {what}: click it; right-click or Esc to stop")
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _end(self, context):
        context.window.cursor_modal_restore()
        if context.area is not None:
            context.area.header_text_set(None)
        core.tag_redraw(context)

    def modal(self, context, event):
        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        at = view_region_at(context, event)
        if event.type == 'MOUSEMOVE' and at is not None:
            obj = object_under_mouse(context, *at)
            pid, why = pick_check(obj)
            what = SLOT_LABELS.get(self.slot, "Other Part")
            note = f"{pid}" + (f"  ({why})" if why else "") if pid else why
            context.area.header_text_set(f"Pick a part for {what}: {note}")
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if at is None:
                return {'PASS_THROUGH'}
            obj = object_under_mouse(context, *at)
            pid, why = pick_check(obj)
            if pid is None:
                self.report({'WARNING'}, f"Not used: {why}")
                return {'RUNNING_MODAL'}        # keep picking
            if why:
                self.report({'WARNING'}, why)
            self._set(context, pid)
            self._end(context)
            return {'FINISHED'}
        return {'PASS_THROUGH'}

    def cancel(self, context):
        self._end(context)


class ZK_OT_broom_paint(bpy.types.Operator):
    """Click wall slots in the viewport to make them walls, windows, doorways or openings.
Click a slot again to give it back to the wall style. Drag to paint several. Right-click, Esc or Enter to finish"""
    bl_idname = "view3d.zk_broom_paint"
    bl_label = "Paint Walls"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if context.area is None or context.area.type != 'VIEW_3D':
            cls.poll_message_set("Use it from the 3D Viewport")
            return False
        if not current_plan(context)[1]["slots"]:
            cls.poll_message_set("No walls to paint: turn Walls on and pick a wall part")
            return False
        return True

    def invoke(self, context, event):
        self.dragging = False
        self.done = set()
        self.history = []          # painting's own undo (Ctrl+Z while painting): Blender's undo waits till the end
        _paint["on"], _paint["hover"], _paint["stop"] = True, None, False
        context.window_manager.modal_handler_add(self)
        self._header(context)
        core.tag_redraw(context)
        return {'RUNNING_MODAL'}

    def _header(self, context):
        s = settings_of(context)
        names = dict((i[0], i[1]) for i in ROLE_ITEMS)
        context.area.header_text_set(
            f"Paint Walls: {names[s.paint_role]} (1 Wall, 2 Window, 3 Doorway, 4 Open, 5 Power Door) - click a slot, drag for "
            "several, click again to undo; the sidebar still works; right-click / Esc / Enter to finish")

    def _hover(self, context, at):
        key = slot_under_mouse(context, *at) if at is not None else None
        s = settings_of(context)
        if key is None:
            _paint["hover"] = None
        elif s.paint_column:
            col = key.split("|", 1)[1]
            _paint["hover"] = [f"{st}|{col}" for st in range(s.storeys)]
        else:
            _paint["hover"] = [key]
        return key

    def _snapshot(self, s):
        self.history.append([(p.key, p.role, p.part) for p in s.painted])
        del self.history[:-50]

    def modal(self, context, event):
        s = settings_of(context)
        if _paint.get("stop"):           # Sweep (or anything else) asked painting to end
            return self._finish(context)
        if event.type in {'RIGHTMOUSE', 'ESC', 'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            return self._finish(context)
        if event.type == 'Z' and event.value == 'PRESS' and (event.ctrl or event.oskey):
            # undo the last click / drag here instead of Blender's undo, which
            # reloads the scene under a running tool (and other add-ons' undo
            # handlers have crashed on that)
            if self.history:
                s.painted.clear()
                for key, role, part in self.history.pop():
                    item = s.painted.add()
                    item.key, item.role, item.part = key, role, part
                core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        keys = {'ONE': 'WALL', 'TWO': 'WINDOW', 'THREE': 'DOOR', 'FOUR': 'OPEN', 'FIVE': 'GDOOR',
                'NUMPAD_1': 'WALL', 'NUMPAD_2': 'WINDOW', 'NUMPAD_3': 'DOOR', 'NUMPAD_4': 'OPEN',
                'NUMPAD_5': 'GDOOR'}
        if event.type in keys and event.value == 'PRESS':
            s.paint_role = keys[event.type]
            self._header(context)
            return {'RUNNING_MODAL'}
        at = view_region_at(context, event)
        if event.type == 'MOUSEMOVE':
            key = self._hover(context, at)
            if self.dragging and key and key.split("|", 1)[1] not in self.done:
                paint_slot(s, key, s.paint_role, toggle=False)
                self.done.add(key.split("|", 1)[1])
            core.tag_redraw(context)
            return {'PASS_THROUGH'} if at is None else {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE':
            if event.value == 'RELEASE':
                self.dragging = False
                self.done = set()
                return {'PASS_THROUGH'} if at is None else {'RUNNING_MODAL'}
            if event.value == 'PRESS':
                if at is None:
                    return {'PASS_THROUGH'}        # sidebar, header...: Blender handles it
                key = self._hover(context, at)
                if key:
                    self._snapshot(s)
                    paint_slot(s, key, s.paint_role, toggle=True)
                    self.done = {key.split("|", 1)[1]}
                    self.dragging = True
                core.tag_redraw(context)
                return {'RUNNING_MODAL'}
        return {'PASS_THROUGH'}

    def _finish(self, context):
        _paint["on"], _paint["hover"] = False, None
        if context.area is not None:
            context.area.header_text_set(None)
        core.tag_redraw(context)
        return {'FINISHED'}

    def cancel(self, context):
        self._finish(context)


DOUBLE_CLICK = 0.4      # seconds between two clicks on a role button that count as a double click
_role_click = {"role": None, "at": 0.0}


class ZK_OT_broom_paint_role(bpy.types.Operator):
    """Click: paint with this. Double-click: pick which wall, window or doorway part (variants of the family)"""
    bl_idname = "object.zk_broom_paint_role"
    bl_label = "Paint Role"
    bl_options = {'INTERNAL'}

    role: EnumProperty(items=ROLE_ITEMS, default='WALL')
    menu: BoolProperty(default=False, options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        names = dict((i[0], i[1]) for i in ROLE_ITEMS)
        name = names.get(props.role, "")
        if props.role in VARIANT_ROLES:
            return f"Paint {name.lower()}s. Double-click to pick which {name.lower()} part (the family's variants)"
        return "Paint openings (no wall)"

    def invoke(self, context, event):
        import time
        now = time.monotonic()
        double = _role_click["role"] == self.role and now - _role_click["at"] <= DOUBLE_CLICK
        _role_click["role"], _role_click["at"] = (None, 0.0) if double else (self.role, now)
        if double:
            self.menu = True
        return self.execute(context)

    def execute(self, context):
        s = settings_of(context)
        s.paint_role = self.role
        if self.menu and self.role in VARIANT_ROLES:
            role = self.role
            options = wall_variants(s, role)
            names = dict((i[0], i[1]) for i in ROLE_ITEMS)

            def draw(menu, _context):
                lay = menu.layout
                cur = paint_variant(s, role)
                op = lay.operator(ZK_OT_broom_paint_variant.bl_idname, text=f"Default {names[role]}",
                                  icon='CHECKBOX_HLT' if not cur else 'CHECKBOX_DEHLT')
                op.role, op.part = role, ""
                if not options:
                    lay.label(text="No variants for this part", icon='INFO')
                for pid, name in options:
                    op = lay.operator(ZK_OT_broom_paint_variant.bl_idname, text=f"{name}  ({pid})",
                                      icon='CHECKBOX_HLT' if pid == cur else 'CHECKBOX_DEHLT')
                    op.role, op.part = role, pid

            context.window_manager.popup_menu(draw, title=f"{names[role]} Variants", icon='MOD_BUILD')
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_broom_paint_variant(bpy.types.Operator):
    """Paint this role with this part"""
    bl_idname = "object.zk_broom_paint_variant"
    bl_label = "Paint Variant"
    bl_options = {'INTERNAL', 'UNDO'}

    role: EnumProperty(items=ROLE_ITEMS, default='WALL')
    part: StringProperty(default="")

    def execute(self, context):
        s = settings_of(context)
        s.paint_role = self.role
        if self.role in VARIANT_ROLES:
            setattr(s, f"paint_part_{self.role.lower()}", self.part)
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_broom_clear_paint(bpy.types.Operator):
    """Give every painted wall slot back to the wall style"""
    bl_idname = "object.zk_broom_clear_paint"
    bl_label = "Clear Painting"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings_of(context).painted.clear()
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_broom_reroll(bpy.types.Operator):
    """Shuffle the random mix"""
    bl_idname = "object.zk_broom_reroll"
    bl_label = "Reroll"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings_of(context).seed += 1
        return {'FINISHED'}


class ZK_OT_broom_extra_add(bpy.types.Operator):
    """Add another part to place with the room (any part: lights, pillars, furniture, stairs...)"""
    bl_idname = "object.zk_broom_extra_add"
    bl_label = "Add Other Part"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = settings_of(context)
        item = s.extras.add()
        pid = part_type(context.active_object)
        if pid and pid not in [getattr(s, k) for k in SLOTS]:
            item.part = pid
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_broom_extra_remove(bpy.types.Operator):
    """Stop placing this part"""
    bl_idname = "object.zk_broom_extra_remove"
    bl_label = "Remove Other Part"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(options={'HIDDEN'})

    def execute(self, context):
        s = settings_of(context)
        if 0 <= self.index < len(s.extras):
            s.extras.remove(self.index)
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_broom_hud(bpy.types.Operator):
    """Show the report in the viewport or in this panel"""
    bl_idname = "view3d.zk_broom_hud"
    bl_label = "Move Report"

    def execute(self, context):
        s = settings_of(context)
        s.show_hud = not s.show_hud
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_broom_check(bpy.types.Operator):
    """Find rooms more than two standard wall heights tall (2 x 3.33 m) among parts already built:
covered floors (something above them, looked at along Z) with more than that up to it, beside walls; open platforms are left alone. Such rooms get weather on planets and spacewalking on corvettes, whatever pieces they are made of"""
    bl_idname = "object.zk_broom_check"
    bl_label = "Check Room Heights"
    bl_options = {'REGISTER'}

    scope: EnumProperty(items=[('SELECTED', "Selected", "Selected parts"), ('SCENE', "Scene", "Every part")],
                        default='SCENE')

    def execute(self, context):
        s = settings_of(context)
        objs = list(context.selected_objects) if self.scope == 'SELECTED' else None
        found = find_tall_rooms(context, objs)
        s.tall.clear()
        for tiles, gap in sorted(found, key=lambda t: -t[1]):
            item = s.tall.add()
            names = sorted(t.name for t in tiles)
            item.obj_name, item.tiles, item.count, item.height = names[0], "\t".join(names), len(names), gap
        s.checked = True
        if found:
            self.report({'WARNING'}, f"{len(found)} room(s) over two stories")
        else:
            self.report({'INFO'}, "No room over two stories")
        return {'FINISHED'}


class ZK_OT_broom_check_clear(bpy.types.Operator):
    """Clear the room-height report"""
    bl_idname = "object.zk_broom_check_clear"
    bl_label = "Clear Report"

    def execute(self, context):
        clear_report(context)
        core.tag_redraw(context)
        return {'FINISHED'}


# results list (core multi-select rows)
def results_of(context):
    return settings_of(context).tall


def row_objects(item):
    return item.tiles.split("\t") if item.tiles else [item.obj_name]


def draw_row_menu(layout, context, index):
    layout.operator(ZK_OT_broom_check.bl_idname, text="Check Again", icon='FILE_REFRESH')


def clear_report(context):
    """Another tool was opened: drop the height check results."""
    s = settings_of(context)
    s.tall.clear()
    s.checked = False


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def _slot_row(layout, s, slot):
    row = layout.row(align=True)
    row.prop(s, slot, text=SLOT_LABELS[slot])
    op = row.operator(ZK_OT_broom_pick.bl_idname, text="", icon='EYEDROPPER')
    op.slot, op.index = slot, -1


def _draw_report(layout, context):
    for text, colour in report_lines(context):
        r = layout.row()
        r.alert = colour == RED
        icon = 'ERROR' if colour in (RED, AMBER) else 'BLANK1'
        r.label(text=text.strip(), icon=icon if not text.startswith("    ") else 'BLANK1')


def _draw_extra(layout, s, index, item):
    box = layout.box()
    col = box.column(align=True)
    row = col.row(align=True)
    row.prop(item, "part", text="")
    op = row.operator(ZK_OT_broom_pick.bl_idname, text="", icon='EYEDROPPER')
    op.slot, op.index = "", index
    row.operator(ZK_OT_broom_extra_remove.bl_idname, text="", icon='X').index = index
    col.row(align=True).prop(item, "role", expand=True)
    row = col.row(align=True)
    row.prop(item, "every")
    row.prop(item, "storeys", text="")
    col.prop(item, "height")
    col.row(align=True).prop(item, "rotation", text="")
    if item.role == 'WALLS':
        col.prop(item, "inset")
    elif item.role == 'CORNERS':
        col.prop(item, "corner_inset")


def _sub_panel(layout, s, key, label):
    """A collapsing sub-panel of The Broom's panel, always solo: its open state
    is the open_<key> setting (layout.panel_prop) and opening one closes the
    others (_on_open_panel). Returns the body layout, or None while collapsed."""
    header, body = layout.panel_prop(s, f"open_{key}")
    header.label(text=label)
    return body


def selected_other_room(context, room):
    """A room the selected object belongs to, if it isn't the one being edited."""
    obj = context.active_object
    if obj is None or not obj.select_get():
        return None
    other = room_empty(obj)
    return other if other is not None and other != room else None


def _draw_room_functions(layout, s, room, context):
    """The top sub-panel: the room as a whole (new / edit / done / delete /
    start over), the preview and the report."""
    other = selected_other_room(context, room)
    if room is not None:
        box = layout.box()
        row = box.row(align=True)
        row.label(text=f"Editing {room.name}", icon='GREASEPENCIL')
        row.operator(ZK_OT_broom_done.bl_idname, text="Done", icon='CHECKMARK')
        row = box.row(align=True)
        if room_part_count(room) == 0:
            row.alert = True
            row.label(text="Its parts are gone", icon='ERROR')
        row.operator(ZK_OT_broom_new_room.bl_idname, text="New Room", icon='ADD')
        row.operator(ZK_OT_broom_delete_room.bl_idname, text="Delete Room", icon='TRASH')
    if other is not None:
        row = layout.row(align=True)
        row.operator(ZK_OT_broom_edit_room.bl_idname, text=f"Edit {other.name}", icon='GREASEPENCIL')
        if room is None:
            row.operator(ZK_OT_broom_delete_room.bl_idname, text="Delete Room", icon='TRASH')
    elif room is None and not s.preview:
        layout.label(text="Select a room to edit it, or turn the preview on (eye, header) for a new one", icon='INFO')
    layout.operator(ZK_OT_broom_reset.bl_idname, icon='LOOP_BACK')

    if s.preview:       # the preview's eye is in the panel header
        layout.operator(ZK_OT_broom_hud.bl_idname, icon='INFO',
                        text="Move Report to Panel" if s.show_hud else "Move Report to Viewport")
    if not (s.preview and s.show_hud):
        _draw_report(layout.column(align=True), context)


def _draw_shape(layout, s):
    """Room Shape and the general description of the room."""
    curved = s.shape != 'RECT'
    col = layout.column(align=True)
    col.row(align=True).prop(s, "shape", expand=True)
    if s.shape == 'RECT':
        row = col.row(align=True)
        row.prop(s, "size_x")
        row.prop(s, "size_y")
    elif s.shape == 'ROUND':
        col.prop(s, "diameter")
    elif s.shape == 'PICKED':
        if s.picking:
            col.label(text="Shift-click tiles to add / remove them", icon='RESTRICT_SELECT_OFF')
            row = col.row(align=True)
            row.operator(ZK_OT_broom_pick_edit.bl_idname, text="Done", icon='CHECKMARK').action = 'DONE'
            row.operator(ZK_OT_broom_pick_edit.bl_idname, text="Cancel", icon='X').action = 'CANCEL'
        elif s.picked_loop:
            n = len(picked_loops(s))
            col.label(text=f"{s.picked_count} tiles picked" + (f", {n} buildings" if n > 1 else ""),
                      icon='CHECKMARK')
            col.operator(ZK_OT_broom_pick_edit.bl_idname, text="Add/Remove Tiles", icon='RESTRICT_SELECT_OFF')
            col.prop(s, "copy_tiles")
            if s.copy_tiles and not s.picked_tile_data:
                col.label(text="Add/Remove Tiles, then Done, to copy them", icon='INFO')
        else:
            col.label(text="Select floor tiles, then Use Selected Tiles", icon='INFO')
            col.operator(ZK_OT_broom_pick_tiles.bl_idname, icon='RESTRICT_SELECT_OFF')
    else:
        col.prop(s, "outline", text="")
    if s.shape not in ('OUTLINE', 'PICKED'):
        col.row(align=True).prop(s, "centre_on", expand=True)
    if curved:
        col.prop(s, "wall_overlap")
        ring = col.row(align=True)
        ring.enabled = bool(s.tri_part or s.small_tri_part)      # the border ring needs a triangle part
        acc = ring.row(align=True)
        acc.enabled = not s.ring_match_walls
        acc.prop(s, "ring_accuracy")
        ring.prop(s, "ring_match_walls", toggle=True)
        sc = col.row(align=True)
        sc.enabled = bool(s.tri_part or s.small_tri_part)
        sc.prop(s, "ring_scale", slider=True)
    col.prop(s, "storeys")
    flow = layout.grid_flow(columns=2, even_columns=True, align=True)
    flow.prop(s, "floor_ground")
    flow.prop(s, "ceiling")
    flow.prop(s, "walls")
    sub = flow.row()
    sub.enabled = s.storeys > 1
    sub.prop(s, "floors_between", text="Floors Between")


def _draw_materials(layout, s):
    """Which part goes in each slot."""
    curved = s.shape != 'RECT'
    layout.label(text="Family")
    layout.grid_flow(columns=3, even_columns=True, align=True).prop(s, "family", expand=True)
    pcol = layout.column(align=True)
    _slot_row(pcol, s, "floor_part")
    if s.floor_pattern != 'SOLID' and effective_pattern(s) != 'SOLID':
        _slot_row(pcol, s, "accent_part")
    if s.ceiling:
        _slot_row(pcol, s, "ceiling_part")
    if s.walls:
        _slot_row(pcol, s, "wall_part")
        _slot_row(pcol, s, "window_part")
        _slot_row(pcol, s, "door_part")
        _slot_row(pcol, s, "power_door_part")
    if curved:
        box = layout.box()
        box.prop(s, "show_curve_parts", icon='TRIA_DOWN' if s.show_curve_parts else 'TRIA_RIGHT', emboss=False)
        if s.show_curve_parts:
            ccol = box.column(align=True)
            for slot in ("small_floor_part", "tri_part", "small_tri_part"):
                _slot_row(ccol, s, slot)
            if s.walls:
                for slot in ("half_wall_part", "half_window_part", "half_door_part"):
                    _slot_row(ccol, s, slot)


def _draw_options(layout, s):
    """Floor pattern, wall / window / door choices and painting, other parts and
    the height check on what is already built."""
    layout.label(text="Floor Pattern")
    grid = layout.grid_flow(columns=3, even_columns=True, align=True)
    for ident in ('SOLID', 'BORDER', 'INLAY', 'CHECKER', 'STRIPES', 'RANDOM'):
        cell = grid.row(align=True)
        cell.enabled = not (s.fewest_parts and ident not in MERGE_PATTERNS)
        cell.prop_enum(s, "floor_pattern", ident)
    if s.floor_pattern == 'RANDOM':
        row = layout.row(align=True)
        row.prop(s, "mix")
        row.operator(ZK_OT_broom_reroll.bl_idname, text="", icon='FILE_REFRESH')
    row = layout.row(align=True)
    row.prop(s, "fewest_parts", toggle=True, icon='MOD_ARRAY')
    if s.fewest_parts:
        row.prop(s, "keep_level", expand=True)
        layout.prop(s, "max_scale")

    if s.walls:
        layout.separator()
        layout.label(text="Walls, Windows and Doors")
        layout.grid_flow(columns=3, even_columns=True, align=True).prop(s, "wall_style", expand=True)
        if s.wall_style == 'RANDOM':
            row = layout.row(align=True)
            row.prop(s, "wall_mix")
            row.operator(ZK_OT_broom_reroll.bl_idname, text="", icon='FILE_REFRESH')
        box = layout.box()
        row = box.row(align=True)          # role buttons: double-click one for its variants
        for ident, name, _d in ROLE_ITEMS:
            op = row.operator(ZK_OT_broom_paint_role.bl_idname, text=name, depress=s.paint_role == ident)
            op.role = ident
        var = paint_variant(s, s.paint_role)
        if var:
            box.label(text=f"{dict((i[0], i[1]) for i in ROLE_ITEMS)[s.paint_role]}: {part_name_of(var)}",
                      icon='MOD_BUILD')
        row = box.row(align=True)
        row.operator(ZK_OT_broom_paint.bl_idname, icon='BRUSH_DATA',
                     depress=_paint["on"], text="Painting..." if _paint["on"] else "Paint Walls")
        row.prop(s, "paint_column", toggle=True, text="All Stories")
        if len(s.painted):
            box.operator(ZK_OT_broom_clear_paint.bl_idname, icon='X',
                         text=f"Clear Painting ({len(s.painted)})")
        layout.prop(s, "flip_walls")

    layout.separator()
    layout.label(text=f"Other Parts ({len(s.extras)})" if len(s.extras) else "Other Parts")
    for i, item in enumerate(s.extras):
        _draw_extra(layout, s, i, item)
    layout.operator(ZK_OT_broom_extra_add.bl_idname, icon='ADD')

    layout.separator()
    layout.label(text="Room Heights (parts already built)")
    row = layout.row(align=True)
    row.operator(ZK_OT_broom_check.bl_idname, text="Check Scene").scope = 'SCENE'
    row.operator(ZK_OT_broom_check.bl_idname, text="Check Selected").scope = 'SELECTED'
    if s.checked:
        if not s.tall:
            row = layout.row(align=True)
            row.label(text="No room over two stories", icon='CHECKMARK')
            row.operator(ZK_OT_broom_check_clear.bl_idname, text="", icon='X')
        else:
            box = layout.box()
            head = box.row(align=True)
            head.alert = True
            n = len(s.tall)
            head.label(text=f"{n} room{'s' if n > 1 else ''} over two stories", icon='ERROR')
            core.draw_select_toggle(head, KEY, s.tall)
            head.operator(ZK_OT_broom_check_clear.bl_idname, text="", icon='X')
            box.label(text="Weather on planets, spacewalking on corvettes", icon='BLANK1')
            for i, item in enumerate(s.tall[:MAX_LISTED]):
                tiles = f"{item.count} floor tile{'s' if item.count != 1 else ''}"
                core.draw_pick(box.row(align=True), KEY, i, item,
                               f"Room {i + 1}: {item.height:.2f} m high, {tiles}")
            if len(s.tall) > MAX_LISTED:
                box.label(text=f"... and {len(s.tall) - MAX_LISTED} more")


def sweep_label(context):
    return "Sweep"


def draw_header_buttons(layout, context):
    """Right side of The Broom's header: Sweep, there even
    when the panel is collapsed (the floating button is the other way in)."""
    s = settings_of(context)
    row = layout.row(align=True)
    row.prop(s, "preview", text="", toggle=True, icon='HIDE_OFF' if s.preview else 'HIDE_ON')
    row.operator(ZK_OT_broom_build.bl_idname, text=sweep_label(context))


def draw(layout, context):
    s = settings_of(context)
    room = target_room(context)
    body = _sub_panel(layout, s, "room", "Room")
    if body is not None:
        _draw_room_functions(body, s, room, context)
    body = _sub_panel(layout, s, "materials", "Materials")
    if body is not None:
        _draw_materials(body, s)
    body = _sub_panel(layout, s, "shape", "Room Shape")
    if body is not None:
        _draw_shape(body, s)
    body = _sub_panel(layout, s, "options", "Room Tools")
    if body is not None:
        _draw_options(body, s)


# ---------------------------------------------------------------------------
# Floating Sweep button (lower-right corner of the viewport)
# ---------------------------------------------------------------------------
# Same idea as The Pass's Order Up! button (see the_pass.py): a viewport gizmo
# fires on mouse PRESS, so it runs view3d.zk_broom_button, which waits for the
# release and only then runs object.zk_broom_build through invoke (the
# "make N parts?" question would otherwise get the release). Shown while The
# Broom's panel is open (as the preview is); it sits in the lower-right corner
# of the clear viewport, above Order Up! when that is showing, and steps aside
# while the Kitchen Window D-pad is up. Viewport gizmos off hides it too; the
# header button is always there.

BUTTON_W, BUTTON_H, BUTTON_GAP = 152, 36, 8        # px at UI scale 1
BUTTON_COLOUR = (0.10, 0.52, 0.50)                 # teal: a clean sweep


def _pass_button_showing(context):
    try:
        from . import the_pass
        return bool(the_pass.show_button(context))
    except Exception:
        return False


def _dpad_up(context):
    try:
        from . import the_pass
        return bool(the_pass._dpad_up(context))
    except Exception:
        return False


def button_rect(context, region):
    """(x, y, w, h) in region pixels. Right edge on The Pass button's (same
    corner); above it while Order Up! is showing."""
    from . import the_pass
    ui = max(context.preferences.system.ui_scale, 0.5)
    px, py, pw, ph = the_pass.button_rect(context, region)
    w, h = BUTTON_W * ui, BUTTON_H * ui
    y = py + ph + BUTTON_GAP * ui if _pass_button_showing(context) else py
    return px + pw - w, y, w, h


def show_button(context):
    """While The Broom's panel is open, or while a room is being edited."""
    scene = getattr(context, "scene", None)
    editing = scene is not None and hasattr(scene, "ziggys_kitchen") and target_room(context) is not None
    return (core.is_open(KEY) or editing) and not _dpad_up(context)


def broom_glyph(cx, cy, size):
    """Triangles of a little broom (handle, collar, bristles) in a square of
    `size` px centred on (cx, cy), the head to the lower left."""
    ang = math.radians(35)
    ca, sa = math.cos(ang), math.sin(ang)

    def p(x, y):   # unit coords (broom upright, head down) -> turned, scaled, placed
        return (cx + size * (x * ca - y * sa), cy + size * (x * sa + y * ca))

    def quad(a, b, c, d):
        return [p(*a), p(*b), p(*c), p(*a), p(*c), p(*d)]

    tris = quad((-0.04, 0.50), (0.04, 0.50), (0.04, 0.02), (-0.04, 0.02))            # handle
    tris += quad((-0.13, 0.02), (0.13, 0.02), (0.13, -0.08), (-0.13, -0.08))         # collar
    tris += quad((-0.12, -0.08), (0.12, -0.08), (0.24, -0.50), (-0.24, -0.50))       # bristles
    return tris


class ZK_OT_broom_button(bpy.types.Operator):
    """Click on the floating Sweep button: waits for the mouse release."""
    bl_idname = "view3d.zk_broom_button"
    bl_label = "Sweep"
    bl_description = ZK_OT_broom_build.__doc__
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return ZK_OT_broom_build.poll(context)

    def invoke(self, context, event):
        if event.value == 'RELEASE':
            return self._sweep(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            return self._sweep(context, event)
        return {'RUNNING_MODAL'}

    def _sweep(self, context, event):
        region = context.region
        if region is None or not released_on_button(context, region, event.mouse_region_x, event.mouse_region_y):
            return {'CANCELLED'}
        bpy.ops.object.zk_broom_build('INVOKE_DEFAULT')
        return {'FINISHED'}


def released_on_button(context, region, x, y):
    bx, by, bw, bh = button_rect(context, region)
    return bx <= x <= bx + bw and by <= y <= by + bh


class ZK_GT_sweep(bpy.types.Gizmo):
    bl_idname = "ZK_GT_broom_sweep"

    def setup(self):
        self.use_draw_modal = False

    def test_select(self, context, location):
        x, y, w, h = button_rect(context, context.region)
        return 0 if x <= location[0] <= x + w and y <= location[1] <= y + h else -1

    def draw(self, context):
        import blf
        from . import the_pass
        ui = max(context.preferences.system.ui_scale, 0.5)
        x, y, w, h = button_rect(context, context.region)
        ready = ZK_OT_broom_build.poll(context)
        alpha = 1.0 if self.is_highlight else 0.85
        base = BUTTON_COLOUR if ready else (0.35, 0.35, 0.35)
        if self.is_highlight and ready:
            base = tuple(min(1.0, c * 1.15 + 0.05) for c in base)
        the_pass._draw_2d(the_pass._pill(x - 1, y - 1, w + 2, h + 2), (0.0, 0.0, 0.0, 0.5 * alpha))
        the_pass._draw_2d(the_pass._pill(x, y, w, h), (*base, alpha))
        white = (1.0, 1.0, 1.0, alpha if ready else 0.6 * alpha)
        the_pass._draw_2d(broom_glyph(x + h * 0.55, y + h * 0.5, h * 0.62), white)
        font = 0
        blf.size(font, int(14 * ui))
        text = sweep_label(context)
        tw, th = blf.dimensions(font, text)
        left = x + h * 0.95
        blf.color(font, *white)
        blf.position(font, left + (x + w - h * 0.35 - left - tw) / 2, y + (h - th) / 2 + 1, 0)
        blf.draw(font, text)


class ZK_GGT_sweep(bpy.types.GizmoGroup):
    bl_idname = "ZK_GGT_broom_sweep"
    bl_label = "The Broom: Sweep"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'PERSISTENT', 'SHOW_MODAL_ALL'}

    @classmethod
    def poll(cls, context):
        try:
            return show_button(context)
        except Exception:
            return False

    def setup(self, context):
        gz = self.gizmos.new(ZK_GT_sweep.bl_idname)
        gz.target_set_operator(ZK_OT_broom_button.bl_idname)
        self.button = gz


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

property_classes = (ZK_PG_broom_extra, ZK_PG_broom_slot, ZK_PG_broom_tall, ZK_PG_broom)
classes = (ZK_OT_broom_build, ZK_OT_broom_new_room, ZK_OT_broom_done, ZK_OT_broom_edit_room, ZK_OT_broom_delete_room,
           ZK_OT_broom_reset, ZK_OT_broom_pick, ZK_OT_broom_pick_tiles, ZK_OT_broom_pick_edit, ZK_OT_broom_paint,
           ZK_OT_broom_paint_role,
           ZK_OT_broom_paint_variant, ZK_OT_broom_clear_paint, ZK_OT_broom_reroll,
           ZK_OT_broom_extra_add, ZK_OT_broom_extra_remove, ZK_OT_broom_hud, ZK_OT_broom_check,
           ZK_OT_broom_check_clear,
           ZK_OT_broom_button, ZK_GT_sweep, ZK_GGT_sweep)


def register_properties():
    for cls in property_classes:
        bpy.utils.register_class(cls)


def unregister_properties():
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    """An edited outline (mesh or curve) makes the preview plan stale."""
    s = getattr(getattr(scene, "ziggys_kitchen", None), "broom", None)
    out = getattr(s, "outline", None)
    if out is None:
        return
    for u in depsgraph.updates:
        if getattr(u.id, "original", None) in (out, out.data) and (u.is_updated_geometry or u.is_updated_transform):
            _cache["key"] = None
            return


def register():
    global _draw_handle, _hud_handle
    for cls in classes:
        bpy.utils.register_class(cls)
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    if not bpy.app.background:
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(draw_preview, (), 'WINDOW', 'POST_VIEW')
        _hud_handle = bpy.types.SpaceView3D.draw_handler_add(draw_hud, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    global _draw_handle, _hud_handle
    if _hud_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_hud_handle, 'WINDOW')
        _hud_handle = None
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, 'WINDOW')
        _draw_handle = None
    for h in list(bpy.app.handlers.depsgraph_update_post):
        if getattr(h, "__name__", "") == "_on_depsgraph" and getattr(h, "__module__", "") == __name__:
            bpy.app.handlers.depsgraph_update_post.remove(h)
    _cache["key"] = _cache["plan"] = None
    _paint["on"], _paint["hover"] = False, None
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
