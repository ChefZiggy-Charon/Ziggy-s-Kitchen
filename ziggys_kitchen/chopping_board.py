"""Chopping Board (Ziggy's Kitchen tool): replace a scaled-up panel with a grid
of smaller copies that cover the same area, so the wall stays thin.

Scaling a panel up by N also makes it N times thicker. Splitting it into
N x N copies at 1/N of the scale keeps the same footprint and brings the
thickness back down by N. Rectangular panels become an N x N grid;
triangular panels (e.g. F_TRIFLOOR) become the N x N triangle subdivision,
where every other tile is turned 180 degrees. Every tile keeps the original's part type,
rotation, custom properties (NMS ObjectID, UserData, colour) and material.

The face the user picks to preserve (front or back) stays exactly where it
was; the tiles are thinner on the other side.

Only parts on the Splittable Parts list are split. The list starts as
SPLITTABLE_DEFAULTS (panels, floors and walls); once edited in the panel it is
saved as splittable_parts.json in the add-on's user folder.
"""

import datetime
import json
import math
import os

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from mathutils import Matrix, Vector

from . import core

# Parts (ObjectID) Chopping Board can split, with a short description. This
# is the starting list; once the user edits it (Splittable Parts in the
# panel) splittable_parts.json in the add-on's user folder is the whole list.
# Only flat parts work: the footprint must be a rectangle or a triangle.
# Left out on purpose: windows, doors and arches (the opening would repeat
# in every tile), extruded (CHEV) walls, curved walls, B_WALL_Q1 (not a flat
# panel) and FRE_FACE_WALL / CUBEWALL_SPACE (no model in the Base Builder).
DECORATED_DEFAULTS = {
    # Panels
    "BUILDFLATPANEL": "Flat panel",
    "SHELFPANEL": "Shelf panel",
    "STORAGEPANEL": "Storage panel",
    # Floors: B salvaged, C concrete, F alloy, M metal, S stone, T timber, W wood
    "B_FLOOR": "Salvaged floor panel",
    "B_FLOOR_Q": "Small salvaged panel",
    "B_GFLOOR": "Salvaged-framed glass panel",
    "B_TRIFLOOR": "Salvaged triangle",
    "B_TRIFLOOR_Q": "Small salvaged triangle",
    "C_FLOOR": "Concrete floor panel",
    "C_FLOOR_Q": "Small concrete panel",
    "C_GFLOOR": "Concrete-framed glass panel",
    "C_TRIFLOOR": "Concrete triangle",
    "C_TRIFLOOR_Q": "Small concrete triangle",
    "F_FLOOR": "Alloy floor panel",
    "F_FLOOR_Q": "Small alloy panel",
    "F_GFLOOR": "Alloy-framed glass panel",
    "F_TRIFLOOR": "Alloy triangle",
    "F_TRIFLOOR_Q": "Small alloy triangle",
    "M_FLOOR": "Metal floor panel",
    "M_FLOOR_Q": "Small metal panel",
    "M_GFLOOR": "Metal-framed glass panel",
    "M_TRIFLOOR": "Metal triangle",
    "M_TRIFLOOR_Q": "Small metal triangle",
    "S_FLOOR": "Stone floor panel",
    "S_FLOOR_Q": "Small stone panel",
    "S_GFLOOR": "Stone floor grille",
    "S_TRIFLOOR": "Stone triangle",
    "S_TRIFLOOR_Q": "Small stone triangle",
    "T_FLOOR": "Timber floor panel",
    "T_FLOOR_Q": "Small timber panel",
    "T_GFLOOR": "Timber-framed glass panel",
    "T_TRIFLOOR": "Timber triangle",
    "T_TRIFLOOR_Q": "Small timber triangle",
    "W_FLOOR": "Wood floor panel",
    "W_FLOOR_Q": "Small wood panel",
    "W_GFLOOR": "Wood-framed glass panel",
    "W_TRIFLOOR": "Wooden triangle",
    "W_TRIFLOOR_Q": "Small wooden triangle",
    "CUBEFLOOR": "Cuboid room flooring",
    "L_FLOOR_Q": "Light floor",
    "ROOMFLOOR": "Roof platform",
    # Walls (B/M/T = base/mid/top variants)
    "B_WALL": "Salvaged wall",
    "B_WALLB": "Salvaged wall (base)",
    "B_WALLB_DIAGONA": "Sloping salvaged panel (base)",
    "B_WALLB_H": "Thin salvaged wall (base)",
    "B_WALLDIAGONAL": "Sloping salvaged panel",
    "B_WALLM": "Salvaged wall (mid)",
    "B_WALLM_DIAGONA": "Sloping salvaged panel (mid)",
    "B_WALLM_H": "Thin salvaged wall (mid)",
    "B_WALLT": "Salvaged wall (top)",
    "B_WALLT_DIAGONA": "Sloping salvaged panel (top)",
    "B_WALLT_H": "Thin salvaged wall (top)",
    "B_WALL_H": "Thin salvaged wall",
    "B_WALL_Q": "Small salvaged wall A",
    "B_WALL_Q_H": "Short salvaged wall A",
    "B_WALL_Q_H1": "Short salvaged wall B",
    "C_WALL": "Concrete wall",
    "C_WALLDIAGONAL": "Sloping concrete panel",
    "C_WALL_H": "Thin concrete wall",
    "C_WALL_Q": "Small concrete wall",
    "C_WALL_Q_H": "Short concrete wall",
    "F_WALL": "Alloy wall",
    "F_WALLB": "Alloy wall (base)",
    "F_WALLB_DIAGONA": "Sloping alloy panel (base)",
    "F_WALLB_H": "Thin alloy wall (base)",
    "F_WALLDIAGONAL": "Sloping alloy panel",
    "F_WALLM": "Alloy wall (mid)",
    "F_WALLM_DIAGONA": "Sloping alloy panel (mid)",
    "F_WALLM_H": "Thin alloy wall (mid)",
    "F_WALLT": "Alloy wall (top)",
    "F_WALLT_DIAGONA": "Sloping alloy panel (top)",
    "F_WALLT_H": "Thin alloy wall (top)",
    "F_WALL_H": "Thin alloy wall",
    "F_WALL_Q": "Small alloy wall A",
    "F_WALL_Q1": "Small alloy wall B",
    "F_WALL_Q_H": "Short alloy wall A",
    "F_WALL_Q_H1": "Short alloy wall B",
    "M_WALL": "Metal wall",
    "M_WALLDIAGONAL": "Sloping metal panel",
    "M_WALL_H": "Thin metal wall",
    "M_WALL_Q": "Small metal wall",
    "M_WALL_Q_H": "Short metal wall",
    "S_WALL": "Stone wall",
    "S_WALLB": "Stone wall (base)",
    "S_WALLB_DIAGONA": "Sloping stone panel (base)",
    "S_WALLB_H": "Thin stone wall (base)",
    "S_WALLDIAGONAL": "Sloping stone panel",
    "S_WALLM": "Stone wall (mid)",
    "S_WALLM_DIAGONA": "Sloping stone panel (mid)",
    "S_WALLM_H": "Thin stone wall (mid)",
    "S_WALLT": "Stone wall (top)",
    "S_WALLT_DIAGONA": "Sloping stone panel (top)",
    "S_WALLT_H": "Thin stone wall (top)",
    "S_WALL_H": "Thin stone wall",
    "S_WALL_Q": "Small stone wall A",
    "S_WALL_Q1": "Small stone wall B",
    "S_WALL_Q_H": "Short stone wall A",
    "S_WALL_Q_H1": "Short stone wall B",
    "T_WALL": "Timber wall",
    "T_WALLB": "Timber wall (base)",
    "T_WALLB_DIAGONA": "Sloping timber panel (base)",
    "T_WALLB_H": "Thin timber wall (base)",
    "T_WALLDIAGONAL": "Sloping timber panel",
    "T_WALLM": "Timber wall (mid)",
    "T_WALLM_DIAGONA": "Sloping timber panel (mid)",
    "T_WALLM_H": "Thin timber wall (mid)",
    "T_WALLT": "Timber wall (top)",
    "T_WALLT_DIAGONA": "Sloping timber panel (top)",
    "T_WALLT_H": "Thin timber wall (top)",
    "T_WALL_H": "Thin timber wall",
    "T_WALL_Q": "Small timber wall A",
    "T_WALL_Q1": "Small timber wall B",
    "T_WALL_Q_H": "Short timber wall A",
    "T_WALL_Q_H1": "Short timber wall B",
    "W_WALL": "Wooden wall",
    "W_WALLDIAGONAL": "Sloping wood panel",
    "W_WALL_H": "Thin wooden wall",
    "W_WALL_Q": "Small wooden wall",
    "W_WALL_Q_H": "Short wooden wall",
    "CUBEWALL": "Cuboid inner wall",
    "WALL": "Wall",
    "WALLTALL": "Large wall",
}

# The starting list (0.10.12): only parts whose surface is plain enough that
# their tiles look like one panel. A tile is the whole part shrunk, so frames,
# trim, bolts, planks and texture shrink and repeat in every tile: the walls
# and framed floors above looked busy split (user, salvaged / alloy / timber
# walls; checked by rendering every one of them split 3 x 3). They can still
# be added (with a warning). 0.10.13: the user put C_WALL, the legacy short,
# small and thin walls and every triangle floor back on the starting list.
PLAIN_PARTS = (
    "BUILDFLATPANEL", "CUBEWALL",
    "B_FLOOR", "B_FLOOR_Q", "B_TRIFLOOR", "B_TRIFLOOR_Q",
    "S_FLOOR", "S_FLOOR_Q", "S_TRIFLOOR", "S_TRIFLOOR_Q",
    "S_WALL_H", "S_WALLB_H", "S_WALLM_H", "S_WALLT_H",
    "T_FLOOR", "T_FLOOR_Q", "T_TRIFLOOR",
) + (
    # added back by the user (0.10.13): details minimal and acceptable
    "C_WALL",
    "C_WALL_Q_H", "M_WALL_Q_H", "W_WALL_Q_H",                 # legacy short walls
    "C_WALL_Q", "M_WALL_Q", "W_WALL_Q",                       # legacy small walls
    "C_WALL_H", "M_WALL_H", "W_WALL_H",                       # legacy thin walls
    "T_TRIFLOOR_Q", "F_TRIFLOOR", "F_TRIFLOOR_Q",              # the other triangles
    "C_TRIFLOOR", "C_TRIFLOOR_Q", "M_TRIFLOOR", "M_TRIFLOOR_Q",
    "W_TRIFLOOR", "W_TRIFLOOR_Q",                              # legacy triangles
)
ADDED_V3 = PLAIN_PARTS[17:]
SPLITTABLE_DEFAULTS = {k: DECORATED_DEFAULTS[k] for k in PLAIN_PARTS}
DETAILED = {k for k in DECORATED_DEFAULTS if k not in SPLITTABLE_DEFAULTS}
DEFAULTS_VERSION = 3      # 1 = the old 122 (0.10.11), 2 = the 17 plain parts (0.10.12)

SPLITTABLE_FILE = "splittable_parts.json"
SPLITTABLE_ABOUT = ("Parts Chopping Board can split, keyed by ObjectID. Edit them in the "
                    "Chopping Board panel (Splittable Parts). Only flat parts whose outline "
                    "is a rectangle or a triangle can be split.")

MAX_SPLITS = 16  # 16 x 16 = 256 tiles per panel at most


# ---------------------------------------------------------------------------
# Geometry (no UI) - easy to call from other scripts too
# ---------------------------------------------------------------------------

def part_type(obj):
    if obj is None:                 # no active object (0.11.9: The Broom's eyedropper poll)
        return None
    value = obj.get("ObjectID")
    return str(value).replace("^", "") if value else None


def user_dir():
    """The add-on's own user folder (kept when the add-on is updated)."""
    try:
        return bpy.utils.extension_path_user(__package__, path="", create=True)
    except (ValueError, AttributeError, TypeError, KeyError):
        # not installed as an extension (e.g. run from a script)
        return bpy.utils.user_resource('CONFIG', path="ziggys_kitchen", create=True)


def splittable_path():
    return os.path.join(user_dir(), SPLITTABLE_FILE)


_parts_cache = [None, None]  # [(path, mtime), {ObjectID: {"description": ...}}]


def _defaults():
    return {k: {"description": v} for k, v in SPLITTABLE_DEFAULTS.items()}


def splittable_parts():
    """{ObjectID: {"description": ...}}: splittable_parts.json once it exists
    (the panel writes it), else the built-in starting list."""
    path = splittable_path()
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return _defaults()
    if _parts_cache[0] != key:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            parts = {str(k): dict(v) for k, v in data.get("parts", {}).items()}
            version = data.get("defaults_version", 1)
            if version < DEFAULTS_VERSION:
                parts = _migrate(parts, version)
                try:
                    save_splittable(parts)
                except OSError:
                    pass
                return {k: dict(v) for k, v in parts.items()}
            _parts_cache[:] = [key, parts]
        except (OSError, ValueError, AttributeError, TypeError):
            return _defaults()
    return {k: dict(v) for k, v in _parts_cache[1].items()}


def _migrate(parts, version=1):
    """Bring a saved list up to the current starting list, once.
    Before 0.10.12 (version 1) it held the old 122: drop the old defaults that
    split badly (the detailed walls and framed floors), keep everything the
    user added (those have a "source"). Before 0.10.13 (version < 3) add the
    parts that joined the starting list in 0.10.13."""
    if version < 2:
        parts = {k: v for k, v in parts.items() if "source" in v or k not in DETAILED}
    if version < 3:
        for k in ADDED_V3:
            parts.setdefault(k, {"description": SPLITTABLE_DEFAULTS[k]})
    return parts


def save_splittable(table):
    path = splittable_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"about": SPLITTABLE_ABOUT, "defaults_version": DEFAULTS_VERSION,
                   "parts": dict(sorted(table.items()))}, f, indent=2)
    os.replace(tmp, path)
    _parts_cache[:] = [None, None]


def is_panel(obj, ids=None):
    """True for a mesh whose ObjectID is on the Splittable Parts list."""
    if ids is None:
        ids = splittable_parts()
    return obj.type == 'MESH' and part_type(obj) in ids


def local_box(obj):
    """Mesh-space bounding box as (lo, hi) Vectors."""
    corners = [Vector(c) for c in obj.bound_box]
    lo = Vector((min(c[i] for c in corners) for i in range(3)))
    hi = Vector((max(c[i] for c in corners) for i in range(3)))
    return lo, hi


def panel_axes(obj):
    """(thickness axis, face axis u, face axis v) in the panel's own space.

    The thickness axis is the one with the smallest world-space size.
    """
    lo, hi = local_box(obj)
    scale = obj.matrix_world.to_scale()
    sizes = [(hi[i] - lo[i]) * abs(scale[i]) for i in range(3)]
    t = min(range(3), key=lambda i: sizes[i])
    u, v = [i for i in range(3) if i != t]
    return t, u, v


def thickness(obj):
    """World-space thickness of a panel in metres."""
    lo, hi = local_box(obj)
    t = panel_axes(obj)[0]
    return (hi[t] - lo[t]) * abs(obj.matrix_world.to_scale()[t])


def splits_for(obj, settings):
    """Grid size N (the panel becomes N x N tiles)."""
    if settings.split_mode == 'COUNT':
        return settings.splits
    target = max(settings.max_thickness, 1e-6)
    n = math.ceil(thickness(obj) / target - 1e-9)
    return max(1, min(n, MAX_SPLITS))


# --- Footprint shape --------------------------------------------------------

_shape_cache = {}


def _hull(points):
    """2D convex hull (monotone chain), counter-clockwise."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _area(poly):
    return abs(sum(poly[i][0] * poly[i - 1][1] - poly[i - 1][0] * poly[i][1]
                   for i in range(len(poly)))) / 2.0


def _line_hit(p1, d1, p2, d2):
    """Intersection of the lines p1 + s*d1 and p2 + t*d2 (None if parallel)."""
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < 1e-12:
        return None
    s = ((p2[0] - p1[0]) * d2[1] - (p2[1] - p1[1]) * d2[0]) / den
    return (p1[0] + s * d1[0], p1[1] + s * d1[1])


def enclosing_triangle(hull):
    """The full triangle a triangular outline belongs to.

    Some triangle parts have trimmed corners, so their outline has extra
    short edges. The three longest edges pointing different ways are the
    triangle's sides; extending them and intersecting gives the real corners.
    Returns three (u, v) corners, or None.
    """
    edges = []
    for i in range(len(hull)):
        a, b = hull[i], hull[(i + 1) % len(hull)]
        d = (b[0] - a[0], b[1] - a[1])
        length = math.hypot(*d)
        if length > 1e-9:
            edges.append((length, a, (d[0] / length, d[1] / length)))
    edges.sort(key=lambda e: -e[0])
    sides = []
    for e in edges:
        # skip edges nearly parallel to a side already picked (within 20 degrees)
        if all(abs(e[2][0] * f[2][1] - e[2][1] * f[2][0]) > math.sin(math.radians(20)) for f in sides):
            sides.append(e)
        if len(sides) == 3:
            break
    if len(sides) < 3:
        return None
    pts = [_line_hit(sides[i][1], sides[i][2], sides[(i + 1) % 3][1], sides[(i + 1) % 3][2])
           for i in range(3)]
    if any(p is None for p in pts):
        return None
    # every outline point must lie inside (or on) the triangle
    tri = pts if _signed(pts) > 0 else pts[::-1]
    size = math.sqrt(_area(tri))
    for q in hull:
        for i in range(3):
            a, b = tri[i], tri[(i + 1) % 3]
            if (b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0]) < -1e-3 * size:
                return None
    return tuple((round(p[0], 6), round(p[1], 6)) for p in pts)


def _signed(poly):
    return sum(poly[i][0] * poly[i - 1][1] - poly[i - 1][0] * poly[i][1] for i in range(len(poly))) * -0.5


def footprint(obj):
    """Shape of the panel seen along its thickness axis, in its own space.

    Returns ('RECT', None), ('TRI', (A, B, C)) with A, B, C the corners as
    (u, v) pairs, or ('OTHER', None). A footprint is a rectangle when its
    outline fills 94% of its bounding box (salvaged walls have ragged edges:
    95%), and a triangle when it fills 90%
    of the triangle made by extending its three longest sides (which allows
    for trimmed corners).
    """
    t, u, v = panel_axes(obj)
    mesh = obj.data
    key = (mesh.name, len(mesh.vertices), t)
    if key in _shape_cache:
        return _shape_cache[key]
    pts = [(round(p.co[u], 4), round(p.co[v], 4)) for p in mesh.vertices]
    hull = _hull(pts)
    result = ('OTHER', None)
    if len(hull) >= 3:
        hull_area = _area(hull)
        lo, hi = local_box(obj)
        box_area = (hi[u] - lo[u]) * (hi[v] - lo[v])
        if hull_area >= 0.94 * box_area:
            result = ('RECT', None)
        else:
            corners = enclosing_triangle(hull)
            if corners and hull_area >= 0.9 * _area(list(corners)):
                result = ('TRI', corners)
    _shape_cache[key] = result
    return result


def tile_count(obj, n):
    """How many tiles a split makes: N x N for rectangles and triangles."""
    return n * n if footprint(obj)[0] in ('RECT', 'TRI') else 0


# --- Parts table and safety checks -------------------------------------------
# parts_table.json (shipped with the add-on) lists every NMS part the Base
# Builder knows: name, category, and the outline shape and thinness of its
# model, so a part can be judged before anyone has placed one.

PARTS_TABLE_FILE = "parts_table.json"
_table = []


def parts_table():
    """{ObjectID: [name, category, subcategory, shape?, thin?]}"""
    if not _table:
        try:
            with open(os.path.join(os.path.dirname(__file__), PARTS_TABLE_FILE), encoding="utf-8") as f:
                _table.append(json.load(f)["parts"])
        except (OSError, ValueError, KeyError):
            _table.append({})
    return _table[0]


def part_name(pid):
    row = parts_table().get(pid)
    return row[0] if row else pid


def _norm(text):
    return " ".join(str(text).lower().replace("_", " ").replace("-", " ").replace("^", " ").split())


def matches(query, *fields):
    """True when every word typed appears in the fields (ObjectID, name,
    category...). Underscores, dashes and spaces count as the same, and
    a word may also run across them ('fwall' finds F_WALL)."""
    hay = _norm(" ".join(fields))
    compact = hay.replace(" ", "")
    return all(w in hay or w in compact for w in _norm(query).split())


def rank(query, pid, *names):
    """How well a part fits what was typed (lower is better), or None for
    no match. Typed with an underscore ('C_WALL') it's an ObjectID: only
    ObjectIDs that contain it match, the exact one first. Otherwise every
    word must appear in the ObjectID, names or category; the exact
    ObjectID or name first, then those starting with it, then the rest."""
    q = _norm(query)
    if not q:
        return 3
    qc = q.replace(" ", "")
    idn = _norm(pid).replace(" ", "")
    nm = [_norm(n) for n in names[:1]]
    if "_" in str(query):
        if qc not in idn:
            return None
        return 0 if idn == qc else 1 if idn.startswith(qc) else 2
    if not matches(q, pid, *names):
        return None
    if idn == qc or q in nm:
        return 0
    if idn.startswith(qc) or any(n.startswith(q) for n in nm):
        return 1
    if qc in idn or any(q in n for n in nm):
        return 2
    return 3


# Parts with a job in game. Copies would duplicate the job (a second base
# computer, storage container, teleporter, ship cockpit or reactor...), which
# the game may refuse, strip on load, or break the base or ship over.
BLOCKED_CATEGORIES = {"Advanced Technology", "Power and Industry", "Deployable Technology"}
BLOCKED_SUBCATEGORIES = {
    ("Corvette", "Cockpits and Habitation Modules"), ("Corvette", "Reactors"), ("Corvette", "Thrusters"),
    ("Corvette", "Access and Docking"), ("Corvette", "Defensive Systems"), ("Corvette", "Utility Modules"),
    ("Corvette", "Storage"), ("Corvette", "Internal Configuration"),
    ("Large Structures", "Doors and Ladders"),
}
# Tech parts that are still just flat panels: allowed with a warning.
TECH_PANELS = {"L_FLOOR_Q": "Powered: each tile needs its own power connection"}
MAX_THIN = 0.25         # thickness / longest side; every floor and wall is under 0.24
OPENING_WORDS = {"window", "windows", "door", "doors", "doorway", "arch", "archway", "frontage"}
BIG_SPLIT = 500         # ask before making more parts than this in one go


def _shape_of(obj):
    """(shape, thin) from the mesh itself, scale left out (a panel scaled up
    evenly keeps its proportions)."""
    lo, hi = local_box(obj)
    sizes = sorted(hi[i] - lo[i] for i in range(3))
    return footprint(obj)[0], sizes[0] / max(sizes[2], 1e-9)


def assess(pid, obj=None):
    """Can this part be split safely? Returns (level, reasons) with level
    'OK', 'WARN' (allowed, but check the result) or 'BLOCK' (never split).
    obj: a placed part to measure; without one the parts table is used."""
    if obj is not None and ("GroupID" in obj or "child_cache" in obj):
        return 'BLOCK', ["It's a Base Builder group: every tile would carry the whole group"]
    row = parts_table().get(pid)
    reasons, level = [], 'OK'
    if row:
        cat, sub = row[1], row[2]
        if pid in TECH_PANELS:
            level = 'WARN'
            reasons.append(TECH_PANELS[pid])
        elif cat in BLOCKED_CATEGORIES or (cat, sub) in BLOCKED_SUBCATEGORIES:
            return 'BLOCK', [f"{sub or cat} part with a job in game: copies would duplicate it"]
    if obj is not None and obj.type == 'MESH' and len(obj.data.vertices) >= 3:
        shape, thin = _shape_of(obj)
    elif row and len(row) >= 5:
        shape, thin = row[3], row[4]
    else:
        shape = thin = None
    if shape == 'OTHER':
        return 'BLOCK', ["Its outline isn't a rectangle or a triangle"]
    if thin is not None and thin > MAX_THIN:
        return 'BLOCK', [f"Too thick to be a panel ({thin * 100:.0f}% of its length): tiles would be "
                         "small copies of the whole shape, not a thinner panel"]
    if shape is None:
        level = 'WARN'
        reasons.append("No model to check: its shape is checked when you split it")
    if not row:
        level = 'WARN'
        reasons.append("Not in the parts table (new or custom part)")
    else:
        if row[1] == "Corvette":
            level = 'WARN'
            reasons.append("Corvette part: check the tiles snap and fly in game")
        if OPENING_WORDS & set(_norm(row[0]).replace("(", " ").replace(")", " ").split()):
            level = 'WARN'
            reasons.append("Has an opening: it repeats in every tile")
    if pid in DETAILED:
        level = 'WARN'
        reasons.append("Detailed surface: its frame, trim and texture shrink and repeat in every tile")
    return level, reasons


def _local(t, u, v, uv, depth):
    p = Vector((0.0, 0.0, 0.0))
    p[u], p[v], p[t] = uv[0], uv[1], depth
    return p


def tile_matrices(obj, n, preserve='FRONT'):
    """World matrices of the tiles that replace obj.

    Every tile is the same mesh at 1/N of the scale, so it is N times
    thinner, and its kept face (FRONT = the + side of the thickness axis)
    stays on the original's kept face.

    Rectangle: an N x N grid; tile (i, j) covers 1/N of each side.
    Triangle with corners A, B, C: the classic N x N subdivision. With
    b = (B - A) / N and c = (C - A) / N, the grid points are A + i*b + j*c
    (i + j <= N). It holds N(N+1)/2 "upright" triangles, which are the
    shrunken original moved to A + i*b + j*c, and N(N-1)/2 "inverted" ones,
    which are the shrunken original turned 180 degrees about the thickness
    axis with its A corner placed on A + (i+1)*b + (j+1)*c. The 180 degree
    turn keeps the kept face on the same side and works for any triangle.
    """
    lo, hi = local_box(obj)
    t, u, v = panel_axes(obj)
    shape, corners = footprint(obj)
    depth = hi[t] if preserve == 'FRONT' else lo[t]
    shrink = Matrix.Diagonal((1.0 / n, 1.0 / n, 1.0 / n, 1.0))
    mats = []
    if shape == 'TRI':
        A, B, C = (Vector(c) for c in corners)
        b, c = (B - A) / n, (C - A) / n
        anchor = _local(t, u, v, A, depth)
        flip = Matrix.Identity(4)
        flip[u][u] = flip[v][v] = -1.0  # 180 degrees about the thickness axis
        to_anchor = Matrix.Translation(-anchor)
        for i in range(n):
            for j in range(n - i):
                target = _local(t, u, v, A + b * i + c * j, depth)
                mats.append(obj.matrix_world @ Matrix.Translation(target) @ shrink @ to_anchor)
                if i + j <= n - 2:
                    target = _local(t, u, v, A + b * (i + 1) + c * (j + 1), depth)
                    mats.append(obj.matrix_world @ Matrix.Translation(target) @ flip @ shrink @ to_anchor)
        return mats
    ext = hi - lo
    for i in range(n):
        for j in range(n):
            target = Vector((0.0, 0.0, 0.0))
            target[u] = lo[u] + ext[u] * i / n
            target[v] = lo[v] + ext[v] * j / n
            target[t] = hi[t] - ext[t] / n if preserve == 'FRONT' else lo[t]
            offset = target - lo / n
            mats.append(obj.matrix_world @ Matrix.Translation(offset) @ shrink)
    return mats


def preview_geometry(obj, n, preserve='FRONT'):
    """World-space fill triangles and grid lines on the kept face."""
    lo, hi = local_box(obj)
    t, u, v = panel_axes(obj)
    shape, corners = footprint(obj)
    depth = hi[t] if preserve == 'FRONT' else lo[t]
    axis = Vector((0.0, 0.0, 0.0))
    axis[t] = 1.0 if preserve == 'FRONT' else -1.0
    lift = (obj.matrix_world.to_3x3() @ axis).normalized() * 0.002  # just in front of the face
    W = lambda uv: obj.matrix_world @ _local(t, u, v, uv, depth) + lift
    tris, lines = [], []
    if shape == 'TRI':
        A, B, C = (Vector(c) for c in corners)
        tris = [W(A), W(B), W(C)]
        for k in range(n + 1):
            f = k / n
            lines += [W(A.lerp(B, f)), W(A.lerp(C, f))]          # parallel to BC
            lines += [W(A.lerp(B, f)), W(C.lerp(B, f))]          # parallel to AC
            lines += [W(A.lerp(C, f)), W(B.lerp(C, f))]          # parallel to AB
        return tris, lines
    q = [W(Vector((lo[u], lo[v]))), W(Vector((hi[u], lo[v]))),
         W(Vector((hi[u], hi[v]))), W(Vector((lo[u], hi[v])))]
    tris = [q[0], q[1], q[2], q[0], q[2], q[3]]
    for k in range(n + 1):
        f = k / n
        lines += [q[0].lerp(q[1], f), q[3].lerp(q[2], f)]
        lines += [q[0].lerp(q[3], f), q[1].lerp(q[2], f)]
    return tris, lines


def nms_group_available():
    """True when the NMS Base Builder's Group Objects operator is registered."""
    return hasattr(bpy.types, "OBJECT_OT_nms_group_objects")


def group_tiles(context, tiles, pivot):
    """Merge tiles into one NMS Base Builder group whose origin and axes are
    the original panel's (pivot: a matrix without scale). Returns the group
    object, or None if grouping failed."""
    view_layer = context.view_layer
    view_layer.update()
    core.deselect_all(view_layer)
    for t in tiles:
        t.select_set(True)
    view_layer.objects.active = tiles[0]
    before = set(bpy.data.objects)
    cursor = context.scene.cursor
    saved = cursor.matrix.copy()
    cursor.matrix = pivot
    try:
        result = bpy.ops.object.nms_group_objects('EXEC_DEFAULT', origin_type='cursor')
    finally:
        cursor.matrix = saved
    if 'FINISHED' not in result:
        return None
    new = [o for o in bpy.data.objects if o not in before and "GroupID" in o]
    return new[0] if new else None


def split_panel(obj, n, preserve, target_collections):
    """Replace obj with N x N tiles. Returns the new tile objects."""
    tiles = []
    for k, mat in enumerate(tile_matrices(obj, n, preserve)):
        tile = obj.copy()  # shares the mesh; keeps custom properties and material
        tile.name = f"{obj.name}_tile{k + 1:02d}"
        for coll in target_collections:
            coll.objects.link(tile)
        tile.matrix_world = mat
        tiles.append(tile)
    # anything parented to the panel stays put and moves over to the first tile
    for child in list(obj.children):
        world = child.matrix_world.copy()
        child.parent = tiles[0]
        child.matrix_world = world
    bpy.data.objects.remove(obj, do_unlink=True)
    return tiles


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

def _redraw(self, context):
    core.tag_redraw(context)


class ZK_PG_chopping_board(bpy.types.PropertyGroup):
    split_mode: EnumProperty(
        name="Split By",
        items=[('COUNT', "Grid Size", "Split each panel into an N x N grid"),
               ('THICKNESS', "Max Thickness", "Pick the grid size that brings each panel under a thickness")],
        default='COUNT', update=_redraw)
    splits: IntProperty(
        name="Grid", description="Tiles per side: 2 makes 2 x 2 tiles at half the thickness",
        default=2, min=2, max=MAX_SPLITS, update=_redraw)
    max_thickness: FloatProperty(
        name="Max Thickness", description="Split until each tile is no thicker than this",
        default=0.1, min=0.001, soft_max=1.0, precision=3, unit='LENGTH', update=_redraw)
    preserve: EnumProperty(
        name="Keep Face",
        description="Which big face stays exactly where it is; tiles get thinner on the other side",
        items=[('FRONT', "Front", "Keep the front face (the + side of the panel's thickness)"),
               ('BACK', "Back", "Keep the back face (the - side of the panel's thickness)")],
        default='FRONT', update=_redraw)
    after: EnumProperty(
        name="Put Tiles",
        items=[('SAME', "With Original", "Keep tiles in the original panel's collections"),
               ('GROUP', "New Collection", "Put each panel's tiles in a new collection named after it"),
               ('EXISTING', "Existing Collection", "Move all tiles into the collection chosen below"),
               ('NMS_GROUP', "Grouped Object",
                "Merge each panel's tiles into one NMS Base Builder group object, "
                "pivoting where the original panel did")],
        default='SAME')
    collection: PointerProperty(name="Collection", type=bpy.types.Collection)
    preview: BoolProperty(name="Preview", default=False, update=_redraw)
    parts_filter: StringProperty(
        name="Filter", options={'TEXTEDIT_UPDATE'},
        description="Find a part by any part of its ObjectID, name or category")


def settings_of(context):
    return context.scene.ziggys_kitchen.chopping_board


def selected_listed(context):
    """Selected parts on the Splittable Parts list."""
    ids = splittable_parts()
    return [o for o in context.selected_objects if is_panel(o, ids)]


def selected_panels(context):
    """Selected parts that will actually be split: on the list and not
    blocked by the safety checks (assess)."""
    return [o for o in selected_listed(context) if assess(part_type(o), o)[0] != 'BLOCK']


def planned_parts(context):
    """How many tiles Split Panels would make from the selection."""
    settings = settings_of(context)
    total = 0
    for o in selected_panels(context):
        n = splits_for(o, settings)
        total += tile_count(o, n) if n >= 2 else 0
    return total


def selected_part_ids(context):
    """ObjectIDs of the selected objects, in order, without repeats."""
    ids = []
    for o in context.selected_objects:
        pid = part_type(o)
        if pid and pid not in ids:
            ids.append(pid)
    return ids


# ---------------------------------------------------------------------------
# Preview overlay
# ---------------------------------------------------------------------------

_draw_handle = None


def draw_preview():
    """Viewport overlay: preserved face tinted, tile edges drawn on it."""
    context = bpy.context
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "ziggys_kitchen"):
        return
    settings = scene.ziggys_kitchen.chopping_board
    if not settings.preview or not core.is_open(KEY):
        return  # only while the Chopping Board panel is open
    tris, lines = [], []
    for obj in selected_panels(context):
        if footprint(obj)[0] == 'OTHER':
            continue
        t, l = preview_geometry(obj, splits_for(obj, settings), settings.preserve)
        tris += t
        lines += l
    core.draw_tris(tris, core.theme_color("object_active", 0.25))
    core.draw_lines(lines, core.theme_color("object_active", 1.0), width=2.0)


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class ZK_OT_chop_panels(bpy.types.Operator):
    """Replace each selected panel with a grid of thinner tiles covering the same area.
Only parts on the Splittable Parts list can be split (flat floors, walls and panels whose outline is a rectangle or a triangle); anything else selected is left alone. Base Builder groups, parts with a job in game and parts that aren't flat are never split"""
    bl_idname = "object.zk_chop_panels"
    bl_label = "Split Panels"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT':
            cls.poll_message_set("Works in Object Mode")
            return False
        if not selected_panels(context):
            if selected_listed(context):
                cls.poll_message_set("The selected parts failed the safety checks (see the panel)")
            else:
                cls.poll_message_set("Select a part on the Splittable Parts list: only those can be split")
            return False
        return True

    def invoke(self, context, event):
        n = planned_parts(context)
        if n > BIG_SPLIT:
            return context.window_manager.invoke_confirm(
                self, event, title=f"Make {n:,} parts?",
                message="Very large part counts can hit the game's part limits and slow Blender down",
                confirm_text="Split Anyway", icon='WARNING')
        return self.execute(context)

    def execute(self, context):
        settings = settings_of(context)
        panels = selected_panels(context)
        blocked = [o for o in selected_listed(context) if o not in panels]
        skipped = len(context.selected_objects) - len(panels) - len(blocked)
        if settings.after == 'EXISTING' and settings.collection is None:
            self.report({'WARNING'}, "Pick a collection for the tiles first")
            return {'CANCELLED'}
        if settings.after == 'NMS_GROUP' and not nms_group_available():
            self.report({'WARNING'}, "Grouped Object needs the NMS Base Builder add-on enabled")
            return {'CANCELLED'}

        all_tiles, report = [], []
        for obj in panels:
            n = splits_for(obj, settings)
            if n < 2:
                report.append(f"{obj.name} already thin enough")
                continue
            if footprint(obj)[0] == 'OTHER':
                report.append(f"{obj.name}: shape not supported (only rectangles and triangles)")
                continue
            before = thickness(obj)
            name = obj.name
            pivot = obj.matrix_world.normalized()
            if settings.after in ('SAME', 'NMS_GROUP'):
                colls = list(obj.users_collection)
            elif settings.after == 'GROUP':
                parent = obj.users_collection[0] if obj.users_collection else context.scene.collection
                group = bpy.data.collections.new(f"{name} tiles")
                parent.children.link(group)
                colls = [group]
            else:
                colls = [settings.collection]
            tiles = split_panel(obj, n, settings.preserve, colls)
            report.append(f"{name}: {n}x{n} tiles, {before:.3g} m to {thickness(tiles[0]):.3g} m thick")
            if settings.after == 'NMS_GROUP':
                group = group_tiles(context, tiles, pivot)
                if group is None:
                    report.append("grouping failed, tiles left as they are")
                else:
                    tiles = [group]
            all_tiles += tiles

        context.view_layer.update()
        core.deselect_all(context.view_layer)
        for tile in all_tiles:
            if tile.name in context.view_layer.objects:
                tile.select_set(True)
        if all_tiles:
            context.view_layer.objects.active = all_tiles[0]
        msg = "; ".join(report) if report else "Nothing split"
        for o in blocked:
            msg += f"; {o.name} not split: {assess(part_type(o), o)[1][0]}"
        if skipped:
            msg += f" ({skipped} object(s) not on the Splittable Parts list skipped)"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class ZK_OT_chop_flip_face(bpy.types.Operator):
    """Switch which face is kept in place"""
    bl_idname = "object.zk_chop_flip_face"
    bl_label = "Flip Kept Face"

    def execute(self, context):
        s = settings_of(context)
        s.preserve = 'BACK' if s.preserve == 'FRONT' else 'FRONT'
        return {'FINISHED'}


def search_parts(text, limit=300):
    """Live search of the parts table for Add Parts: (ObjectID, name - category)
    pairs whose ObjectID, name or category contain every word typed. Closest
    ObjectIDs first."""
    hits = []
    for pid, row in parts_table().items():
        r = rank(text, pid, row[0], row[1], row[2])
        if r is not None:
            hits.append((r, pid, f"{row[0]}  ({row[1]})"))
    hits.sort()
    return [(pid, label) for _, pid, label in hits[:limit]]


def _save_or_report(op, table):
    try:
        save_splittable(table)
    except OSError as e:
        op.report({'ERROR'}, f"Couldn't save {SPLITTABLE_FILE}: {e}")
        return False
    return True


def _example(context, pid):
    """A placed part with this ObjectID to measure (selected ones first)."""
    for o in list(context.selected_objects) + list(context.scene.objects):
        if part_type(o) == pid and o.type == 'MESH':
            return o
    return None


def _draw_verdict(layout, level, reasons):
    col = layout.column(align=True)
    if level == 'OK':
        col.label(text="Flat panel: safe to split", icon='CHECKMARK')
        return
    for i, why in enumerate(reasons):
        r = col.row()
        r.alert = level == 'BLOCK'
        r.label(text=why, icon=('CANCEL' if level == 'BLOCK' else 'ERROR') if i == 0 else 'BLANK1')


class ZK_OT_chop_part_add(bpy.types.Operator):
    """Add a part to the Splittable Parts list (saved with the add-on, so it's there in every file).
Search by any part of its ObjectID, name or category. Parts with a job in game (tech, storage, ship systems) and parts that aren't flat rectangles or triangles can't be added"""
    bl_idname = "object.zk_chop_part_add"
    bl_label = "Add Splittable Part"
    bl_options = {'REGISTER'}

    part: StringProperty(
        name="Part", search=lambda self, context, text: search_parts(text), search_options={'SUGGESTION'},
        description="Type any part of the ObjectID, name or category, e.g. 'alloy wall', 'f_floor', 'glass'")

    def invoke(self, context, event):
        ids = selected_part_ids(context)
        listed = splittable_parts()
        fresh = [i for i in ids if i not in listed]
        self.part = (fresh or ids or [""])[0]
        return context.window_manager.invoke_props_dialog(self, width=420, confirm_text="Add")

    def verdict(self, context):
        pid = _norm(self.part).upper().replace(" ", "_")
        return pid, assess(pid, _example(context, pid))

    def draw(self, context):
        col = self.layout.column()
        col.activate_init = not self.part
        col.prop(self, "part", text="", icon='VIEWZOOM')
        if not self.part.strip():
            col.label(text="Start typing to search all NMS parts")
            return
        pid, (level, reasons) = self.verdict(context)
        box = col.box().column(align=True)
        row = parts_table().get(pid)
        box.label(text=f"{pid}:  {row[0] if row else 'unknown part'}", icon='OBJECT_DATA')
        if row:
            box.label(text=f"{row[1]} / {row[2]}", icon='BLANK1')
        if pid in splittable_parts():
            box.label(text="Already on the list", icon='INFO')
            return
        _draw_verdict(col, level, reasons)
        if level == 'WARN':
            col.label(text="Press Add to add it anyway", icon='BLANK1')

    def execute(self, context):
        pid, (level, reasons) = self.verdict(context)
        if not pid:
            self.report({'WARNING'}, "Search for a part first")
            return {'CANCELLED'}
        if pid in splittable_parts():
            self.report({'INFO'}, f"{pid} is already on the list")
            return {'CANCELLED'}
        if level == 'BLOCK':
            self.report({'WARNING'}, f"{pid} can't be split: {reasons[0]}")
            return {'CANCELLED'}
        table = splittable_parts()
        table[pid] = {"description": part_name(pid),
                      "source": f"Added in Chopping Board, {datetime.date.today().isoformat()}"}
        if not _save_or_report(self, table):
            return {'CANCELLED'}
        core.tag_redraw(context)
        self.report({'INFO'}, f"Added {pid} ({part_name(pid)}) to the splittable parts")
        return {'FINISHED'}


class ZK_OT_chop_part_remove(bpy.types.Operator):
    """Take this part off the Splittable Parts list"""
    bl_idname = "object.zk_chop_part_remove"
    bl_label = "Remove Splittable Part"
    bl_options = {'REGISTER'}

    part: StringProperty()

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title=f"Remove {self.part}?", message="Chopping Board won't split it any more",
            confirm_text="Remove")

    def execute(self, context):
        table = splittable_parts()
        if table.pop(self.part, None) is None:
            return {'CANCELLED'}
        if not _save_or_report(self, table):
            return {'CANCELLED'}
        core.tag_redraw(context)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def clear_report(context):
    """Turn the preview off (another tool was opened)."""
    settings_of(context).preview = False


KEY = "chopping_board"
TITLE = "Chopping Board"
ICON = 'MOD_ARRAY'


def draw(layout, context):
    """Body of this tool's section in the Ziggy's Kitchen panel."""
    settings = settings_of(context)

    col = layout.column(align=True)
    col.row(align=True).prop(settings, "split_mode", expand=True)
    if settings.split_mode == 'COUNT':
        col.prop(settings, "splits")
    else:
        col.prop(settings, "max_thickness")
    row = layout.row(align=True)
    row.prop(settings, "preserve", expand=True)
    row.operator(ZK_OT_chop_flip_face.bl_idname, text="", icon='ARROW_LEFTRIGHT')
    layout.prop(settings, "preview", toggle=True, icon='HIDE_OFF' if settings.preview else 'HIDE_ON',
                text="Preview Tiles")

    col = layout.column(align=True)
    col.prop(settings, "after", text="")
    if settings.after == 'EXISTING':
        col.prop(settings, "collection", text="")
    elif settings.after == 'NMS_GROUP' and not nms_group_available():
        r = col.row()
        r.alert = True
        r.label(text="Needs the NMS Base Builder add-on", icon='ERROR')

    layout.operator(ZK_OT_chop_panels.bl_idname, icon='MOD_ARRAY')
    if context.mode == 'OBJECT':
        _draw_selection_warnings(layout, context)

    draw_parts_list(layout, settings)


def _draw_selection_warnings(layout, context):
    """Why listed parts in the selection won't split, and huge part counts."""
    ok = selected_panels(context)
    blocked = [o for o in selected_listed(context) if o not in ok]
    col = layout.column(align=True)
    for o in blocked[:3]:
        r = col.row()
        r.alert = True
        r.label(text=f"{o.name}: {assess(part_type(o), o)[1][0]}", icon='CANCEL')
    if len(blocked) > 3:
        col.label(text=f"...and {len(blocked) - 3} more not split", icon='BLANK1')
    n = planned_parts(context) if ok else 0
    if n > BIG_SPLIT:
        col.label(text=f"Makes {n:,} parts", icon='ERROR')


def draw_parts_list(layout, settings):
    """The Splittable Parts list (collapsed): ObjectID and description, with
    add and remove, like Sieve's Known Problem Parts."""
    table = splittable_parts()
    header, body = layout.panel("ZK_chop_parts", default_closed=True)
    header.label(text=f"Splittable Parts ({len(table)})", icon='OBJECT_DATA')
    if not body:
        return
    body.operator(ZK_OT_chop_part_add.bl_idname, text="Add Part", icon='ADD')
    body.prop(settings, "parts_filter", text="", icon='VIEWZOOM')
    info = parts_table()
    ranked = []
    for pid, entry in table.items():
        r = rank(settings.parts_filter, pid, entry.get("description", ""), *(info.get(pid, [])[:3]))
        if r is not None:
            ranked.append((r, pid, entry))
    shown = [(pid, entry) for _r, pid, entry in sorted(ranked, key=lambda x: (x[0], x[1]))]
    if settings.parts_filter.strip():
        body.label(text=f"{len(shown)} of {len(table)} shown")
    for pid, entry in shown:
        col = body.box().column(align=True)
        r = col.row(align=True)
        r.label(text=pid)
        r.operator(ZK_OT_chop_part_remove.bl_idname, text="", icon='X', emboss=False).part = pid
        sub = col.row()
        sub.scale_y = 0.8
        sub.enabled = False  # greyed: secondary text
        sub.label(text="    " + entry.get("description", ""))


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

property_classes = (ZK_PG_chopping_board,)
classes = (ZK_OT_chop_panels, ZK_OT_chop_flip_face, ZK_OT_chop_part_add, ZK_OT_chop_part_remove)


def register_properties():
    for cls in property_classes:
        bpy.utils.register_class(cls)


def unregister_properties():
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)


def register():
    global _draw_handle
    for cls in classes:
        bpy.utils.register_class(cls)
    if not bpy.app.background:
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(draw_preview, (), 'WINDOW', 'POST_VIEW')


def unregister():
    global _draw_handle
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, 'WINDOW')
        _draw_handle = None
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
