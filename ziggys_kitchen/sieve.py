"""Sieve (Ziggy's Kitchen tool): the game's own collision for a corvette, and
whether it fits through the station and Anomaly hangar doorways. It also flags
what in-game tests have shown to stop a ship: long cables and pipes, known
problem parts, and enlarged and shrunk corvette parts on the same ship.

Collision comes from collision_catalog.json and the doorways from
hangar_profiles_v2.json, both made from the game files by the tools in
D:\\NMS_DEV\\zk_collision\\tools; a copy ships inside the add-on. Parts are found by their ObjectID (Base Builder,
Base Builder Extended) or nms_id (Charon Forge) and nothing else, so no other
add-on is needed.

Collision lives in the "ZK Collision" collection as see-through objects that
follow their parts. Clicking a piece of collision selects the part it belongs
to and names it in the heads-up, so odd collision can be traced to its part.
One switch shows or hides all of it; each kind of collision present has its own
switch, and each hangar its own. With "Selected Parts" the collision shown
follows the selection.

Frames: NMS is Y-up with forward +Z; the builders store a part as
Rx(90) @ game matrix, so a collider sits at part.matrix_world @ its matrix.
Collider rotations compose as Ry @ Rx @ Rz (checked against the game models).
"""

import datetime
import json
import math
import os
import sys

import bpy
import numpy as np
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
                       StringProperty)
from mathutils import Matrix

from . import cable_rig, core

KEY = "sieve"
TITLE = "Sieve"
PANEL_LABEL = TITLE                 # out of beta 0.11.18 (user, 2026-11-24)
HEADER_INFO = "object.zk_sieve_info"   # "i" right after the title: the report lists potential problems (2026-11-29)
ICON = 'MOD_PHYSICS'

DEV_DIR = r"D:\NMS_DEV\zk_collision"     # research folder; used only where it exists
BUILTIN_DIR = os.path.dirname(os.path.abspath(__file__))   # data shipped in the add-on (0.11.9)
ROOT_NAME = "ZK Collision"
SHIP_NAME = "ZK Collision Ship"
HANGAR_NAME = "ZK Collision Hangars"
PART_PROP = "zk_sieve_part"          # on a collision object: its part's name
KIND_PROP = "zk_sieve_kind"
SHAPES_PROP = "zk_sieve_shapes"
HANGAR_PROP = "zk_sieve_hangar"
GAME_TO_BLENDER = Matrix.Rotation(math.radians(90.0), 4, "X")

# kind: (label, colour, description)
KINDS = {
    "solid": ("Solid", (1.0, 0.45, 0.05, 0.35), "Collision that ships and players hit"),
    "player": ("Player Only", (0.25, 0.6, 1.0, 0.3), "Collision ships pass through (NoVehicleCollide)"),
    "ghost": ("Not Solid", (0.6, 0.6, 0.6, 0.2), "Triggers and collision the game ignores"),
    "plug": ("Shield", (0.85, 0.2, 0.9, 0.2), "The shield filling a station doorway"),
}
HANGAR_KIND = (0.2, 0.85, 0.4, 0.15)
SOLID_ALPHA = KINDS["solid"][1][3]      # the Opacity slider's default; other kinds keep their ratio to it
# Every doorway a corvette uses (game files 7.14, round 17): key -> (label,
# button text, scene). The Cosmos station's three launch tubes differ above
# 15 m (ceilings about 80, 56 and 48 m). The plain classic station has no
# corvette pads at all; corvettes only meet its shape at outlaw (pirate) and
# abandoned stations, whose long and short tubes share one doorway.
HANGARS = {
    "station_cosmos_a": ("Cosmos Tube A", "Cosmos A",
                         "models/space/spacestation/modularpartstypeb/dock/launchtubea.scene"),
    "station_cosmos_b": ("Cosmos Tube B", "Cosmos B",
                         "models/space/spacestation/modularpartstypeb/dock/launchtubeb.scene"),
    "station_cosmos_c": ("Cosmos Tube C", "Cosmos C",
                         "models/space/spacestation/modularpartstypeb/dock/launchtubec.scene"),
    "station_outlaw": ("Outlaw / Abandoned", "Outlaw / Abandoned",
                       "models/space/spacestation/modularparts/dock/launchtube_pirate.scene"),
    "anomaly": ("Space Anomaly", "Anomaly", "models/space/nexus/parts/landingbays/landingbays.scene"),
}
HANGAR_ROWS = (("station_cosmos_a", "station_cosmos_b", "station_cosmos_c"), ("station_outlaw", "anomaly"))
PROFILES_FILE = "hangar_profiles_v2.json"   # hangar_profiles.json keeps the old shapes for 0.11.1 and older
# The stations' launch tubes run from their mouth (z = 0) into -Z, so a ship
# leaving faces +Z (NMS forward). The Anomaly's landing bay runs the other way
# (mouth at z = 18, bay towards +Z), so it is turned round to match.
HANGAR_FLIP = {"anomaly"}
# Where each doorway's mouth is along the flight axis when it isn't at the
# hangar's origin (game metres): moved so the mouth crosses the ship's middle.
HANGAR_MOUTH = {"anomaly": 17.7}
FLIP = Matrix.Rotation(math.pi, 4, "Y")      # half a turn about the game's up axis
# The station launch tubes run about 1,000-1,100 m into the station; only the
# doorway matters, so they are cut to about HANGAR_KEEP metres from the mouth
# with a torn, jagged end (user, 0.10.14). The Anomaly's bay (370 m) is kept whole.
HANGAR_KEEP = {k: 300.0 for k in HANGARS if k.startswith("station_")}
TEAR_DEPTH = 22.0       # the tear's teeth reach this far either side of HANGAR_KEEP
TEAR_CELL = 9.0         # spacing of the tear's points across the tube (m)
# closed collision with no physics filling each station doorway exactly
PLUGS = ("ENTRANCESECTION|COLLISIONMESH_2", "LAUNCHTUBEA|COLLISIONMESH3",
         "LAUNCHTUBEB|COLLISIONMESH3", "LAUNCHTUBEC|COLLISIONMESH3",
         "LAUNCHTUBEB|COLLISIONMESH7", "LAUNCHTUBEC|COLLISIONMESH7")
PLUG_ENTITY = "stationphysicsplug.entity"
PARAGON_ID = "U_PARAGON"

# Height of the ship's lowest point as it crosses a station doorway, from the
# game files: corvettes hover LandingHoverOffset (3 m) x
# CorvetteBignessLandingMultiplier (1.5) above the pad (GCSPACESHIPGLOBALS),
# and both stations' pads sit on the launch tube floor (y = 0 in the tube).
# The classic station's approach waypoints (Approach1a-4b) agree: their glide
# path from the pads crosses the doorway 3.5-6.5 m above the floor. The Anomaly
# has no corvette path in its files, so it uses the height with the most room.
GAME_CROSSING = {k: 4.5 for k in HANGARS if k.startswith("station_")}

# Parts known to cause collision trouble in game (also read from
# known_issues.json in the data folder, which can add to or change these).
# min_scale: only flagged at this scale or above.
KNOWN_ISSUES = {
    "B_WNG_W": {"note": "Collision is one hull round the whole wing, filling the gaps in its blade; "
                        "known to cause collision problems", "min_scale": 0.0},
    "B_CARRIAGEWHEEL": {"note": "Oversized Spool: landing collision problems at 4x scale or more",
                        "min_scale": 4.0},
}
MAX_LISTED = 30
# A part counts as scaled when it is this far from 1x. In-game tests (Gekko,
# 2026-11-16): the ship failed with enlarged AND shrunk corvette parts together
# and passed with every part at 1x, with only the shrunk ones or only the
# enlarged. Only the corvette's own structural parts are counted: scaled
# decorations and base parts did not stop the test ships (the Vesper core has
# shrunk hull parts and enlarged decals and is clean).
SCALE_TOL = 0.02
AMBER = (1.0, 0.65, 0.2, 1.0)
GREY = (0.8, 0.8, 0.8, 0.9)


# ---------------------------------------------------------------------------
# Catalog (no UI)
# ---------------------------------------------------------------------------

_cache = {}


_own = []


def _own_dir():
    """A folder of the user's that survives add-on updates (known_issues.json
    edits go here when no Data Folder is set)."""
    if not _own:
        try:
            d = bpy.utils.extension_path_user(__package__, path="", create=True)
        except (AttributeError, ValueError, OSError, TypeError):
            try:
                d = bpy.utils.user_resource('SCRIPTS', path="ziggys_kitchen_data", create=True)
            except (OSError, TypeError):
                d = ""
        _own.append(d)
    return _own[0]


def _folders(context=None):
    """Where data files are looked for, in order: the Data Folder setting, the
    developer's research folder (only where it exists), the user's own folder,
    then the copy that ships inside the add-on (0.11.9; 0.11.8 and older only
    looked in D:\\NMS_DEV\\zk_collision, so it failed on every other machine)."""
    context = context or bpy.context
    out = []
    try:
        d = bpy.path.abspath(context.scene.ziggys_kitchen.sieve.data_dir).strip()
    except AttributeError:
        d = ""
    if d:
        out.append(d)
    out.append(DEV_DIR)
    out.append(_own_dir())
    out.append(BUILTIN_DIR)
    seen, res = set(), []
    for f in out:
        k = os.path.normcase(os.path.abspath(f)) if f else ""
        if f and k not in seen and os.path.isdir(f):
            seen.add(k)
            res.append(f)
    return res


def find_data(name, context=None):
    """Full path of the first copy of a data file, or None."""
    for f in _folders(context):
        p = os.path.join(f, name)
        if os.path.isfile(p):
            return p
    return None


def data_dir(context=None, name="collision_catalog.json"):
    """The folder a data file is read from (for messages and the panel)."""
    p = find_data(name, context)
    return os.path.dirname(p) if p else (_folders(context) or [BUILTIN_DIR])[0]


def _load(name, context=None):
    path = find_data(name, context)
    if path is None:
        raise FileNotFoundError(name)       # caller reports it
    stamp = os.path.getmtime(path)
    key = (path, stamp)
    if _cache.get(name, (None,))[0] != key:
        with open(path, encoding="utf-8") as f:
            _cache[name] = (key, json.load(f))
    return _cache[name][1]


def catalog(context=None):
    return _load("collision_catalog.json", context)


def profiles(context=None):
    return _load(PROFILES_FILE, context)["hangars"]


def flatten(cat, scene, M=None, depth=0):
    """Every collider of a scene and the scenes it references, in its root space."""
    s = cat["scenes"].get(scene)
    M = np.eye(4) if M is None else M
    if s is None or depth > 12:
        return []
    out = []
    for c in s["colliders"]:
        d = dict(c)
        d["matrix"] = M @ np.array(c["matrix"])
        out.append(d)
    for r in s["references"]:
        out += flatten(cat, r["scene"], M @ np.array(r["matrix"]), depth + 1)
    return out


def pick_rules(o):
    """The placement rules to draw for an object. Several rules for the SAME
    part are one model in different orientations (the game picks one from the
    neighbors): keep the first, the default. Several conditional rules with no
    locator are alternative models (e.g. bubble-pipe shapes): keep the first.
    Rules for different parts at different locators are pieces of one
    assembly: keep them all."""
    rules = o.get("rules") or [{"part": p, "locator": "", "conditional": False, "matrix": None}
                               for p in o.get("parts", [])]
    kept, seen, bare = [], set(), False
    for r in rules:
        if r["part"] in seen:
            continue
        if not r.get("locator") and r.get("conditional"):
            if bare:
                continue
            bare = True
        seen.add(r["part"])
        kept.append(r)
    return kept


def object_colliders(cat, object_id):
    """Colliders of one part in the part's own space, or None when it isn't
    catalogued. Each model sits at its placement rule's PositionLocator (for
    example a corner piece is turned 180 degrees and moved to the corner), and
    is the style entry matching the object's style (else the first)."""
    o = cat["objects"].get(str(object_id).lstrip("^"))
    if o is None:
        return None
    out = []
    for r in pick_rules(o):
        models = cat["parts"].get(r["part"], [])
        pick = [m for m in models if m["style"] == o.get("style")][:1] or models[:1]
        L = np.array(r["matrix"]) if r.get("matrix") else np.eye(4)
        for m in pick:
            out += flatten(cat, m["scene"], L)
    return out


def kind_of(c):
    ph = c.get("physics") or {}
    if c["node"].upper().endswith(PLUGS) or PLUG_ENTITY in str(ph.get("entity", "")).lower():
        return "plug"
    if ph.get("IgnoreAllCollisions") == "true" or ph.get("TriggerVolume") == "true":
        return "ghost"
    if ph.get("NoVehicleCollide") == "true":
        return "player"
    return "solid"


def tessellate(c, seg=16):
    """A collider as (vertices Nx3, triangles Mx3) in its parent's space."""
    sh = c["shape"]
    if sh == "Mesh":
        if not c.get("mesh"):
            return None
        v = np.array(c["mesh"]["v"], float)
        t = np.array(c["mesh"]["t"], int)
    elif sh == "Box":
        w, h, d = (c["dims"][k] / 2 for k in "whd")
        v = np.array([[x, y, z] for x in (-w, w) for y in (-h, h) for z in (-d, d)])
        t = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                      [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    elif sh in ("Sphere", "Cylinder", "Capsule"):
        r = c["dims"]["r"]
        h = c["dims"].get("h") or 0.0
        if sh == "Sphere":
            prof = [(r * math.sin(a), r * math.cos(a)) for a in np.linspace(0, math.pi, 9)]
        elif sh == "Cylinder":
            prof = [(0, h / 2), (r, h / 2), (r, -h / 2), (0, -h / 2)]
        else:   # HEIGHT is the straight part; the round ends are added
            prof = [(r * math.sin(a), h / 2 + r * math.cos(a)) for a in np.linspace(0, math.pi / 2, 5)] + \
                   [(r * math.sin(a), -h / 2 + r * math.cos(a)) for a in np.linspace(math.pi / 2, math.pi, 5)]
        v, t = [], []
        for rr, y in prof:
            for j in range(seg):
                a = 2 * math.pi * j / seg
                v.append([rr * math.cos(a), y, rr * math.sin(a)])
        for i in range(len(prof) - 1):
            for j in range(seg):
                a, b = i * seg + j, i * seg + (j + 1) % seg
                c2, d = (i + 1) * seg + j, (i + 1) * seg + (j + 1) % seg
                t += [[a, b, d], [a, d, c2]]
        v, t = np.array(v, float), np.array(t, int)
    else:
        return None
    M = np.asarray(c["matrix"])
    return (M[:3, :3] @ v.T).T + M[:3, 3], t


# ---------------------------------------------------------------------------
# Parts and collision objects
# ---------------------------------------------------------------------------

def part_id(obj):
    value = obj.get("ObjectID") or obj.get("nms_id")
    return str(value).lstrip("^") if value else None


def ship_parts(scene):
    """Every builder part in the scene (not the paragon, not our own objects)."""
    return [o for o in scene.objects
            if part_id(o) and part_id(o) != PARAGON_ID and PART_PROP not in o and HANGAR_PROP not in o]


def _collection(name, parent):
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
    if parent is not None and col.name not in parent.children:
        parent.children.link(col)
    return col


def root_collection(scene):
    return _collection(ROOT_NAME, scene.collection)


def kind_collection(scene, kind):
    ship = _collection(SHIP_NAME, root_collection(scene))
    return _collection(f"{SHIP_NAME}: {KINDS[kind][0]}", ship)


def hangar_collection(scene):
    return _collection(HANGAR_NAME, root_collection(scene))


def _material(name, colour):
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
    set_material_colour(m, colour)
    return m


def set_material_colour(m, colour):
    """Color a collision material in every shading mode: Solid uses the
    viewport color; Material Preview and Rendered use the node material,
    which is see-through (blended) at the color's alpha, so the parts show
    through instead of the collision turning solid white."""
    m.diffuse_color = colour
    m.use_backface_culling = False
    try:
        m.surface_render_method = 'BLENDED'         # Blender 4.2+ (EEVEE Next)
    except (AttributeError, TypeError):
        pass
    if hasattr(m, "blend_method"):
        try:
            m.blend_method = 'BLEND'                # older Blender / Workbench
        except (AttributeError, TypeError):
            pass
    if m.node_tree is None:
        m.use_nodes = True                          # new materials have nodes from Blender 5.0
    nodes = m.node_tree.nodes
    bsdf = next((n for n in nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled'), None)
    if bsdf is None:
        bsdf = nodes.new('ShaderNodeBsdfPrincipled')
        out = next((n for n in nodes if n.bl_idname == 'ShaderNodeOutputMaterial'), None) \
            or nodes.new('ShaderNodeOutputMaterial')
        m.node_tree.links.new(bsdf.outputs[0], out.inputs[0])
    r, g, b, a = colour
    for name, value in (("Base Color", (r, g, b, 1.0)), ("Alpha", a), ("Roughness", 0.6),
                        ("Emission Color", (r, g, b, 1.0)), ("Emission Strength", 0.4)):
        sock = bsdf.inputs.get(name)
        if sock is not None:
            sock.default_value = value


def _mesh_object(name, verts, faces, colour, collection):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    me.materials.append(_material(f"ZK Collision {name.split(' ')[-1]}", colour))
    ob = bpy.data.objects.new(name, me)
    ob.hide_render = True
    ob.display_type = 'SOLID'
    try:
        ob.visible_shadow = False       # see-through collision casts no shadow in Material Preview
    except AttributeError:
        pass
    ob.color = colour
    collection.objects.link(ob)
    return ob


def kind_colour(kind, opacity=None):
    """A kind's color at the Opacity setting (Solid shows exactly that
    opacity; the fainter kinds stay as much fainter as they were)."""
    r, g, b, a = KINDS[kind][1]
    if opacity is None:
        try:
            opacity = bpy.context.scene.ziggys_kitchen.sieve.opacity
        except AttributeError:
            opacity = SOLID_ALPHA
    return (r, g, b, max(0.0, min(1.0, a * opacity / SOLID_ALPHA)))


def apply_opacity(scene, opacity):
    for o in collision_objects(scene):
        kind = o.get(KIND_PROP)
        if kind in KINDS:
            o.color = kind_colour(kind, opacity)
    for kind, (label, _c, _d) in KINDS.items():
        if kind == "plug":
            continue                    # the hangar's shield keeps its own look
        m = bpy.data.materials.get(f"ZK Collision {label.replace(' ', '')}")
        if m is not None:
            set_material_colour(m, kind_colour(kind, opacity))


def on_opacity(self, context):
    apply_opacity(context.scene, self.opacity)
    core.tag_redraw(context)


def delete_objects(objs):
    """Delete objects and the meshes only they use, in one batch (0.12.2:
    deleting one by one took seconds for a few thousand collision objects,
    the cost grew with the square of the count, and left their meshes behind)."""
    from collections import Counter
    objs = [o for o in objs if o is not None]
    if not objs:
        return
    uses = Counter(o.data for o in objs if o.data is not None)
    meshes = [m for m, n in uses.items() if m.users <= n]
    bpy.data.batch_remove(set(objs) | set(meshes))


def collision_objects(scene, part_name=None):
    return [o for o in scene.objects if PART_PROP in o and (part_name is None or o[PART_PROP] == part_name)]


def build_part(scene, cat, part, old=None):
    """Collision objects for one part (one per kind). Returns False when the
    part isn't in the catalog. old: its existing collision objects when the
    caller already knows them ([] = none; None = look them up)."""
    delete_objects(collision_objects(scene, part.name) if old is None else old)
    cols = object_colliders(cat, part_id(part))
    if cols is None:
        return False
    by_kind, shapes = {}, {}
    for c in cols:
        vt = tessellate(c)
        if vt is None:
            continue
        k = kind_of(c)
        shapes.setdefault(k, []).append(c["shape"])
        v, t = by_kind.setdefault(k, ([], []))
        base = len(v)
        v += vt[0].tolist()
        t += (vt[1] + base).tolist()
    for kind, (v, t) in by_kind.items():
        ob = _mesh_object(f"{part.name} {KINDS[kind][0].replace(' ', '')}", v, t, kind_colour(kind),
                          kind_collection(scene, kind))
        ob[PART_PROP] = part.name
        ob[KIND_PROP] = kind
        ob[SHAPES_PROP] = shape_summary(shapes[kind])
        con = ob.constraints.new('COPY_TRANSFORMS')     # follows the part when it moves
        con.target = part
    return True


def shape_summary(shapes):
    """'3 Capsule, 1 Box' from a list of shape names."""
    counts = {}
    for sh in shapes:
        counts[sh] = counts.get(sh, 0) + 1
    return ", ".join(f"{n} {sh}" for sh, n in sorted(counts.items(), key=lambda x: -x[1]))


def remove_all(scene):
    delete_objects(collision_objects(scene) + [o for o in scene.objects if HANGAR_PROP in o])
    for name in list(bpy.data.collections.keys()):
        if name.startswith(ROOT_NAME):
            col = bpy.data.collections[name]
            if not col.objects and not col.children:
                bpy.data.collections.remove(col)
    root = bpy.data.collections.get(ROOT_NAME)
    if root is not None and not root.all_objects:
        for child in list(root.children_recursive):
            bpy.data.collections.remove(child)
        bpy.data.collections.remove(root)


def add_hangar(context, key):
    cat = catalog(context)
    scene = context.scene
    # this hangar's old mesh, and hangars of shapes Sieve no longer offers (0.11.1's
    # "station_classic" / "station_cosmos")
    delete_objects([o for o in scene.objects if o.get(HANGAR_PROP) == key or
                    (HANGAR_PROP in o and o[HANGAR_PROP] not in HANGARS)])
    label, _short, scene_path = HANGARS[key]
    v, t, pv, pt = [], [], [], []
    for c in flatten(cat, scene_path):
        vt = tessellate(c)
        if vt is None:
            continue
        tv, tt = (pv, pt) if kind_of(c) == "plug" else (v, t)
        base = len(tv)
        tv += vt[0].tolist()
        tt += (vt[1] + base).tolist()
    if key in HANGAR_KEEP and t:
        v, t = tear_off(np.array(v, float), np.array(t, int), HANGAR_KEEP[key])
    col = hangar_collection(scene)
    world = hangar_matrix(context, key)
    made = []
    for name, verts, faces, colour in ((f"Hangar {label}", v, t, HANGAR_KIND),
                                       (f"Hangar {label} Shield", pv, pt, KINDS["plug"][1])):
        if faces:
            ob = _mesh_object(name, verts, faces, colour, col)
            ob.matrix_world = world
            ob[HANGAR_PROP] = key
            ob.hide_select = True      # the ship is what gets clicked, not the hangar
            made.append(ob)
    return made


def _split(poly, axis, value):
    """A convex polygon (list of 3-vectors) cut by the plane p[axis] = value:
    (part below, part above); either may be empty."""
    below, above = [], []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        da, db = a[axis] - value, b[axis] - value
        (below if da <= 0 else above).append(a)
        if (da < 0 < db) or (db < 0 < da):
            x = a + (b - a) * (da / (da - db))
            below.append(x)
            above.append(x)
    return (below if len(below) >= 3 else []), (above if len(above) >= 3 else [])


def _tooth(ix, iy):
    """A repeatable pseudo-random number in [0, 1) for a tear point."""
    h = math.sin(ix * 12.9898 + iy * 78.233) * 43758.5453
    return h - math.floor(h)


def tear_line(x, y, keep, depth=TEAR_DEPTH, cell=TEAR_CELL):
    """Depth where the torn end is at (x, y) across the tube: random points
    every `cell` meters, joined by straight slopes (so the edge zigzags like
    torn metal), plus a slow wave so some stretches hang on longer."""
    fx, fy = x / cell, y / cell
    ix, iy = math.floor(fx), math.floor(fy)
    tx, ty = fx - ix, fy - iy
    corner = [[2.0 * _tooth(ix + i, iy + j) - 1.0 for j in (0, 1)] for i in (0, 1)]
    sharp = (corner[0][0] * (1 - tx) * (1 - ty) + corner[1][0] * tx * (1 - ty)
             + corner[0][1] * (1 - tx) * ty + corner[1][1] * tx * ty)
    wave = math.sin(x * 0.045 + 1.3) * math.cos(y * 0.06 + 0.4)
    return keep + depth * (0.65 * sharp + 0.35 * wave)


def _fan(poly):
    return [(poly[0], poly[i], poly[i + 1]) for i in range(1, len(poly) - 1)]


def _dice(poly, cell):
    """A polygon in the tear zone cut into strips across the tube (x and y), so
    the clip below can follow the tear line closely."""
    pieces = [poly]
    pts = np.array(poly)
    fine = cell / 6.0
    cuts = []
    for axis in (0, 1):
        first, last = math.floor(pts[:, axis].min() / fine) + 1, math.ceil(pts[:, axis].max() / fine)
        cuts += [(axis, i * fine) for i in range(first, last)]
    for axis, value in cuts:
        nxt = []
        for q in pieces:
            below, above = _split(q, axis, value)
            nxt += [x for x in (below, above) if x]
        pieces = nxt
    return pieces


def _clip(poly, f):
    """The part of a convex polygon where f(p) <= 0, cutting each edge where f
    changes sign (f taken as linear along the edge), so the cut is a clean line
    rather than whole cells kept or dropped."""
    vals = [f(p) for p in poly]
    out = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        fa, fb = vals[i], vals[(i + 1) % n]
        if fa <= 0:
            out.append(a)
        if (fa < 0 < fb) or (fb < 0 < fa):
            out.append(a + (b - a) * (fa / (fa - fb)))
    return out if len(out) >= 3 else []


def tear_off(v, t, keep, depth=TEAR_DEPTH, cell=TEAR_CELL):
    """Cut a station launch tube (game space, mouth at z = 0, running into -Z)
    about `keep` meters from the mouth, leaving a jagged, torn-looking end:
    triangles near the cut are cut into narrow strips across the tube and each
    strip is clipped exactly at tear_line() (0.10.14 kept or dropped whole
    cells, which looked pixelated). Returns (vertices, triangles) as lists."""
    tri = v[t]                                   # (n, 3, 3)
    d = -tri[..., 2]                             # depth from the mouth
    lo, hi = keep - depth, keep + depth
    whole = d.max(1) <= lo
    gone = d.min(1) >= hi
    f = lambda p: -p[2] - tear_line(p[0], p[1], keep, depth, cell)
    extra = []
    for corners in tri[~whole & ~gone]:
        deeper, before = _split(list(corners), 2, -lo)
        extra += _fan(before) if before else []
        if not deeper:
            continue
        _beyond, zone = _split(deeper, 2, -hi)
        if not zone:
            continue
        for piece in _dice(zone, cell):
            kept = _clip(piece, f)
            if kept:
                extra += _fan(kept)
    tris = tri[whole]
    if extra:
        tris = np.concatenate([tris, np.array(extra, float).reshape(-1, 3, 3)])
    if not len(tris):
        return [], []
    verts, inverse = np.unique(np.round(tris.reshape(-1, 3), 4), axis=0, return_inverse=True)
    faces = inverse.reshape(-1, 3)
    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
    return verts.tolist(), faces.tolist()


def hangar_matrix(context, key):
    """Where a hangar goes: placed so the ship sits in its doorway at the
    height and side-to-side position the fit check found best, with the
    doorway (the threshold) through the middle of the ship's length and the
    flight axis along -Y (NMS forward). Without a fit yet: at the 3D cursor."""
    s = _settings(context)
    f = next((f for f in s.fits if f.key == key), None)
    turn = FLIP if key in HANGAR_FLIP else Matrix.Identity(4)
    turn = turn @ Matrix.Translation((0.0, 0.0, -HANGAR_MOUTH.get(key, 0.0)))
    if not s.report_ready or f is None:
        return context.scene.cursor.matrix.copy() @ GAME_TO_BLENDER @ turn
    floor = f.floor_height           # ship's lowest point, in the hangar's frame
    return Matrix.Translation((s.ship_cx, s.ship_cy, s.ship_z0 - floor)) @ GAME_TO_BLENDER @ turn


def facing_profile(key, prof):
    """The doorway profile as the ship sees it: a turned-round hangar has its
    left and right swapped."""
    if key not in HANGAR_FLIP:
        return prof
    rows = [[r[0], -r[2], -r[1]] if r[1] is not None else list(r) for r in prof["rows"]]
    return dict(prof, rows=rows)


def align_hangars(context):
    """Keep the hangar on screen lined up with the ship (after a rebuild,
    a part move or a selection change)."""
    for o in context.scene.objects:
        if HANGAR_PROP in o:
            M = hangar_matrix(context, o[HANGAR_PROP])
            if any(abs(a - b) > 1e-4 for ra, rb in zip(o.matrix_world, M) for a, b in zip(ra, rb)):
                o.matrix_world = M


# ---------------------------------------------------------------------------
# Visibility
# ---------------------------------------------------------------------------

def _settings(context):
    return context.scene.ziggys_kitchen.sieve


def visible_part(part, view_layer=None):
    """False when the part is hidden in the viewport (eye or screen icon,
    H key, or a hidden collection): its collision hides with it."""
    try:
        return part.visible_get(view_layer=view_layer) if view_layer else part.visible_get()
    except (RuntimeError, TypeError):
        return True


def hidden_parts(context):
    view_layer = context.view_layer
    return frozenset(p.name for p in ship_parts(context.scene) if not visible_part(p, view_layer))


def wanted_parts(context):
    """Names of the parts whose collision should be on screen (and count in
    the report): not hidden parts; in Selected Parts, only the selection."""
    s = _settings(context)
    view_layer = context.view_layer
    parts = [p for p in ship_parts(context.scene) if visible_part(p, view_layer)]
    if s.scope == 'SELECTED':
        parts = [p for p in parts if p.select_get()]
    return {p.name for p in parts}


def apply_visibility(context):
    """Show or hide collision objects from the switches and the scope. Only
    touches what changes, so it is cheap to call on every update."""
    s = _settings(context)
    scene = context.scene
    view_layer = context.view_layer
    wanted = wanted_parts(context) if s.show else set()
    kinds = {"solid": s.show_solid, "player": s.show_player, "ghost": s.show_ghost}
    for o in collision_objects(scene):
        hide = not (o[PART_PROP] in wanted and kinds.get(o.get(KIND_PROP), True))
        if o.hide_get(view_layer=view_layer) != hide:
            o.hide_set(hide, view_layer=view_layer)
    for o in scene.objects:
        if HANGAR_PROP in o:
            hide = not (s.show and s.hangar == o[HANGAR_PROP])
            if o.hide_get(view_layer=view_layer) != hide:
                o.hide_set(hide, view_layer=view_layer)


def on_visibility(self, context):
    apply_visibility(context)
    update_report(context)
    core.tag_redraw(context)


def kinds_present(scene):
    return {o.get(KIND_PROP) for o in collision_objects(scene)}


def on_scope(self, context):
    if self.scope == 'SELECTED':
        ensure_built(context, [p for p in ship_parts(context.scene) if p.select_get()])
    on_visibility(self, context)


_last_selection = None
_last_hidden = frozenset()


def ensure_built(context, parts):
    """Build collision for parts that don't have it yet (selection mode)."""
    s = _settings(context)
    if not s.built:
        return 0
    try:
        cat = catalog(context)
    except (OSError, ValueError):
        return 0
    have = {o[PART_PROP] for o in collision_objects(context.scene)}
    missing = {i.obj_name for i in s.missing if i.kind == "missing"}
    made = 0
    for p in parts:
        if p.name not in have and p.name not in missing:
            if build_part(context.scene, cat, p):
                made += 1
            else:
                s.missing.add().obj_name = p.name
    return made


_orphans_pending = False


def follow_parts(scene):
    """Keep collision tied to its part: a renamed part keeps its collision;
    a deleted part's collision is removed (its follow constraint lost its
    target, so it would drop to the origin at scale 1). Returns True when a
    removal was scheduled."""
    global _orphans_pending
    orphans = []
    for o in collision_objects(scene):
        con = o.constraints[0] if o.constraints else None
        target = con.target if con is not None else None
        if target is None or target.name not in scene.objects:
            orphans.append(o.name)
        elif target.name != o[PART_PROP]:
            o[PART_PROP] = target.name
    if not orphans or _orphans_pending:
        return False
    _orphans_pending = True

    bpy.app.timers.register(lambda: remove_orphans(orphans), first_interval=0.0)
    return True


def remove_orphans(names):
    """Delete collision objects whose part is gone (run from a timer, outside
    the depsgraph update), then redo the report."""
    global _orphans_pending
    _orphans_pending = False
    delete_objects([bpy.data.objects.get(name) for name in names])
    try:
        update_report(bpy.context)
        core.tag_redraw()
    except Exception:
        pass
    return None


def identify_clicked(context, s):
    """A click on collision selects its part instead and names it in the
    heads-up. Returns True when it changed the selection."""
    view_layer = context.view_layer
    hit = [o for o in view_layer.objects if PART_PROP in o and o.select_get()]
    if not hit:
        return False
    active = view_layer.objects.active
    first = active if active in hit else hit[0]
    parts = []
    for o in hit:
        o.select_set(False)
        part = context.scene.objects.get(o[PART_PROP])
        if part is not None:
            part.select_set(True)
            parts.append(part)
    part = context.scene.objects.get(first[PART_PROP])
    if part is not None:
        view_layer.objects.active = part
        label = KINDS.get(first.get(KIND_PROP), ("",))[0].lower()
        pid = part_id(part)
        name = part.name if part.name.split(".")[0] == pid else f"{part.name} ({pid})"
        s.picked = f"{name}: {first.get(SHAPES_PROP, '')} {label}".strip()
        if len(parts) > 1:
            s.picked += f" + {len(parts) - 1} more"
        s.picked_parts = "\n".join(sorted(p.name for p in parts))
    core.tag_redraw(context)
    return True


def clear_stale_pick(context, s):
    """The picked line goes once the picked part(s) aren't what's selected."""
    if not s.picked:
        return
    sel = sorted(o.name for o in context.view_layer.objects if o.select_get())
    if "\n".join(sel) != s.picked_parts:
        s.picked = ""
        s.picked_parts = ""
        core.tag_redraw(context)


@bpy.app.handlers.persistent
def on_depsgraph(scene, depsgraph):
    """Selection mode: the collision shown follows the selection."""
    global _last_selection, _last_hidden
    context = bpy.context
    try:
        s = scene.ziggys_kitchen.sieve
    except AttributeError:
        return
    if not s.built or context.view_layer is None:
        _last_selection = None
        return
    if follow_parts(scene):
        return                      # collision of deleted parts is removed after this update
    if identify_clicked(context, s):
        return                      # the selection changed; the next update carries on
    clear_stale_pick(context, s)
    hidden = hidden_parts(context)
    if hidden != _last_hidden:              # a part was hidden or shown: its collision follows
        _last_hidden = hidden
        apply_visibility(context)
        update_report(context)
        core.tag_redraw(context)
    if s.scope != 'SELECTED':
        return
    sel = frozenset(o.name for o in context.view_layer.objects if o.select_get() and part_id(o))
    if sel == _last_selection:
        return
    _last_selection = sel
    ensure_built(context, [scene.objects[n] for n in sel if n in scene.objects])
    apply_visibility(context)
    update_report(context)


# ---------------------------------------------------------------------------
# Fit check
# ---------------------------------------------------------------------------

def solid_triangles(context):
    """World triangles of the solid collision of the parts in scope."""
    scene = context.scene
    names = wanted_parts(context)
    tris = []
    for o in collision_objects(scene):
        if o[PART_PROP] in names and o.get(KIND_PROP) == "solid":
            part = scene.objects.get(o[PART_PROP])
            if part is None:
                continue
            W = np.array(part.matrix_world)
            me = o.data
            v = np.empty(len(me.vertices) * 3)
            me.vertices.foreach_get("co", v)
            v = v.reshape(-1, 3) @ W[:3, :3].T + W[:3, 3]
            me.calc_loop_triangles()
            idx = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
            me.loop_triangles.foreach_get("vertices", idx)
            tris.append(v[idx.reshape(-1, 3)])
    return np.concatenate(tris) if tris else np.zeros((0, 3, 3))


def silhouette(tris, step=0.5):
    """Front view along the flight axis (Blender Y): for each height above the
    lowest collision point, the leftmost and rightmost collision X."""
    z0 = tris[..., 2].min()
    z1 = tris[..., 2].max()
    rows = []
    for h in np.arange(0.0, z1 - z0 + step, step):
        d = tris[..., 2] - (z0 + h)
        m = (d.min(1) <= 0) & (d.max(1) >= 0)
        if not m.any():
            continue
        T, D = tris[m], d[m]
        xs = []
        for a, b in ((0, 1), (1, 2), (2, 0)):
            da, db = D[:, a], D[:, b]
            cross = (da <= 0) != (db <= 0)
            s = np.where(cross, da / np.where(da != db, da - db, 1.0), 0.0)
            x = T[:, a, 0] + s * (T[:, b, 0] - T[:, a, 0])
            xs.append(x[cross | (da == 0)])
        xs = np.concatenate(xs)
        if len(xs):
            rows.append((h, float(xs.min()), float(xs.max())))
    return rows, float(z0), float(z1)


def fit(rows, prof):
    """Best clearance flying level through the doorway at any height:
    (worst gap in meters, ship's lowest point above the doorway floor, that
    point's height in the hangar's own frame). The gap is None when the ship
    is taller than the doorway (it is then shown resting on the floor)."""
    P = [r for r in prof["rows"] if r[1] is not None]
    if not P or not rows:
        return None, None, 0.0
    ys = np.array([r[0] for r in P])
    lo = np.array([r[1] for r in P])
    hi = np.array([r[2] for r in P])
    hs = np.array([r[0] for r in rows])
    a = np.array([r[1] for r in rows])
    b = np.array([r[2] for r in rows])
    best = (None, None, float(ys[0]))
    for y0 in ys:
        if y0 + hs[-1] > ys[-1] + 0.25:
            break
        i = np.abs(ys[None, :] - (y0 + hs)[:, None]).argmin(1)
        worst = float(min((a - lo[i]).min(), (hi[i] - b).min()))
        if best[0] is None or worst > best[0]:
            best = (worst, float(y0 - ys[0]), float(y0))
    return best


def fit_at(rows, prof, y0):
    """Worst gap with the ship's lowest point at height y0 (hangar frame), or
    None when the ship reaches above the doorway's top."""
    P = [r for r in prof["rows"] if r[1] is not None]
    if not P or not rows:
        return None
    ys = np.array([r[0] for r in P])
    lo = np.array([r[1] for r in P])
    hi = np.array([r[2] for r in P])
    hs = np.array([r[0] for r in rows])
    if y0 + hs[-1] > ys[-1] + 0.25 or y0 < ys[0] - 0.25:
        return None
    a = np.array([r[1] for r in rows])
    b = np.array([r[2] for r in rows])
    i = np.abs(ys[None, :] - (y0 + hs)[:, None]).argmin(1)
    return float(min((a - lo[i]).min(), (hi[i] - b).min()))


KNOWN_FILE = "known_issues.json"
KNOWN_ABOUT = ("Parts known to cause collision trouble in game. Sieve lists them on the ship "
               "(Known Problem Parts) and can add or remove them. Keyed by ObjectID; min_scale = "
               "flag it only at this scale or above (0 = always).")


def known_issues(context):
    """The known problem parts: known_issues.json in the data folder once it
    exists (Sieve writes it), else the built-in starting list."""
    try:
        return {k: dict(v) for k, v in _load(KNOWN_FILE, context).get("parts", {}).items()}
    except (OSError, ValueError, AttributeError):
        return {k: dict(v) for k, v in KNOWN_ISSUES.items()}


def save_known(context, table):
    """Written next to the copy in use, unless that is the add-on's own copy
    (replaced on every update): then into the user's own folder."""
    cur = find_data(KNOWN_FILE, context)
    folder = os.path.dirname(cur) if cur else ""
    if not folder or os.path.normcase(os.path.abspath(folder)) == os.path.normcase(BUILTIN_DIR):
        folder = _own_dir()
    path = os.path.join(folder, KNOWN_FILE)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"about": KNOWN_ABOUT, "parts": dict(sorted(table.items()))}, f, indent=2)
    os.replace(tmp, path)
    _cache.pop(KNOWN_FILE, None)


def selected_part_ids(context):
    """ObjectIDs of the selected ship parts, in order, without repeats."""
    ids = []
    for p in ship_parts(context.scene):
        if p.select_get():
            pid = part_id(p)
            if pid and pid not in ids:
                ids.append(pid)
    return ids


# Cables (round 18, in-game tests 2026-11-16 on a corvette at an outlaw station):
# a power line, teleport cable, bytebeat cable or supply pipe collides far
# beyond what is drawn once it is long, whatever its type. Lines of 5 m or
# less were clean in every direction (up to 7 m landed on planets). Along the
# ship 20 m is still fine at stations but gives planet collisions; 25-30 m and
# more blocks station re-entry (running forward) or bumps / hangs the exit
# (running backward) and stops planet landing. Across the ship or straight up,
# 10 m hangs and 20 m cannot leave the station.
LINE_IDS = ("U_POWERLINE", "U_PORTALLINE", "U_BYTEBEATLINE", "U_PIPELINE")
CABLE_OK = 5.0              # longest length tested clean in every direction
CABLE_ALONG_OK = 7.5        # along the ship: longest length that landed on a planet cleanly
CABLE_ALONG_BAD = 20.0      # along the ship: longer than this gives station trouble
CABLE_ACROSS_BAD = 10.0     # reach across the ship or upwards that hangs


def is_line(pid):
    return bool(pid) and (pid in LINE_IDS or pid.endswith("LINE"))


def cable_info(part):
    """(length, level, note) of a line part. The line runs along the part's
    own Z axis and its length is that axis' scale (Base Builder and the game's
    At vector alike); the ship flies along Blender -Y. Level '' = fine."""
    M = part.matrix_world
    x, y, z = M[0][2], M[1][2], M[2][2]
    length = math.sqrt(x * x + y * y + z * z)
    across = math.hypot(x, z)
    if length <= CABLE_OK or (across <= CABLE_OK and length <= CABLE_ALONG_OK):
        return length, "", ""
    if across >= CABLE_ACROSS_BAD:
        way = "straight up" if abs(z) > abs(x) and abs(z) > abs(y) else \
              "across the ship" if abs(x) > abs(y) else f"reaching {across:.0f} m across the ship"
        return length, "bad", f"{length:.1f} m {way}: hangs on the station exit or cannot leave"
    if length > CABLE_ALONG_BAD:
        if y < 0:
            return length, "bad", f"{length:.1f} m running forward: blocks station re-entry, planet collisions"
        return length, "bad", f"{length:.1f} m running backward: bumps or hangs the station exit, planet landing fails"
    if across > abs(y):
        return length, "warn", f"{length:.1f} m across or up: 5 m is clean, 10 m hangs, between is untested"
    return length, "warn", f"{length:.1f} m along the ship: fine at stations, planet collisions likely"


def scan_cables(context):
    """List the ship's cables that are long enough to cause collisions."""
    s = _settings(context)
    for i in reversed(range(len(s.missing))):
        if s.missing[i].kind in ("cable", "cable_warn"):
            s.missing.remove(i)
    found = []
    for p in ship_parts(context.scene):
        if is_line(part_id(p)):
            length, level, note = cable_info(p)
            if level:
                found.append((level != "bad", -length, p.name, level, note))
    for _warn, _neg, name, level, note in sorted(found):
        item = s.missing.add()
        item.obj_name, item.kind, item.note = name, "cable" if level == "bad" else "cable_warn", note


# Splitting long cables (user, 2026-11-24): power lines, bytebeat cables and
# supply pipes longer than Max Piece are cut into equal pieces laid end to end,
# so the run looks the same but no piece is long (in game the Vesper's long
# lines cut into 5 m pieces were clean both ways). Teleport cables are left
# alone: the Rubicon's cut teleport cables stopped working.
# A Base Builder line is rigged: its location follows the start control's
# location (drivers), its Z scale is the distance to the end control (a
# LOC_DIFF driver) and a TRACK_TO aims it at the end control. Split rigged lines
# get new controls between the old ones (copies of the start control) and the
# same rig per piece, so the run can still be edited in Base Builder. Lines
# without controls (Charon Forge, plain copies) are just placed piece by piece.
SPLIT_MAX = 9.5             # default Max Piece (user, 2026-11-29); the field runs 1-10 m in 0.1 m steps
SPLIT_LIMIT = 10.0
SPLIT_SKIP = ("U_PORTALLINE",)          # teleport cables: a cut one stops working
SPLIT_TOL = 1e-3


def splittable(pid):
    """A line Split Long Cables may cut (not a teleport cable)."""
    return is_line(pid) and pid not in SPLIT_SKIP and "PORTAL" not in pid


def line_length(part):
    """The drawn length of a line part: its own Z axis (see cable_info)."""
    M = part.matrix_world
    return math.sqrt(M[0][2] ** 2 + M[1][2] ** 2 + M[2][2] ** 2)


def split_pieces(length, limit):
    """How many equal pieces of at most `limit` a line of `length` needs."""
    if limit <= 0:
        return 1
    return max(1, math.ceil(length / limit - SPLIT_TOL))


def split_plan(context, limit=None, selected_only=None):
    """What Split Long Cables would do: ([(part, pieces)], [teleport cables
    over the limit, left alone]). Every ship part counts, hidden ones too (like
    the cable check); Selected Only keeps to the selected parts."""
    s = _settings(context)
    limit = s.split_max if limit is None else limit
    selected_only = s.split_selected if selected_only is None else selected_only
    todo, skipped = [], []
    for p in ship_parts(context.scene):
        pid = part_id(p)
        if not is_line(pid) or (selected_only and not p.select_get()):
            continue
        n = split_pieces(line_length(p), limit)
        if n < 2:
            continue
        if splittable(pid):
            todo.append((p, n))
        else:
            skipped.append(p)
    return todo, skipped


def cut_points(part, pieces):
    """World points where a line is cut into `pieces` equal pieces."""
    M = part.matrix_world
    S, A = M.translation, M.col[2].to_3d()
    return [S + A * (k / pieces) for k in range(1, pieces)]


def _line_controls(part):
    """(start, end) control objects of a rigged Base Builder line, or (None, None)."""
    a = bpy.data.objects.get(str(part.get("start_control", "")))
    b = bpy.data.objects.get(str(part.get("end_control", "")))
    if a is None or b is None or a == b:
        return None, None
    return a, b


def _unrig(obj):
    """Remove a line's constraints and drivers (Base Builder's remove_constraints)."""
    for c in list(obj.constraints):
        obj.constraints.remove(c)
    ad = obj.animation_data
    if ad is not None:
        for path in {fc.data_path for fc in ad.drivers}:
            obj.driver_remove(path, -1)


def _rig(obj, start, end):
    """Base Builder's line rig: location from the start control, Z scale = the
    distance between the controls, Z aimed at the end control."""
    for i, axis in enumerate("xyz"):
        d = obj.driver_add("location", i).driver
        d.type = 'SCRIPTED'
        v = d.variables.new()
        v.name = f"location_{axis}"
        v.targets[0].id = start
        v.targets[0].data_path = f"location.{axis}"
        d.expression = v.name
    d = obj.driver_add("scale", 2).driver
    d.type = 'SCRIPTED'
    v = d.variables.new()
    v.type = 'LOC_DIFF'
    v.name = "scale_z"
    v.targets[0].id = start
    v.targets[1].id = end
    d.expression = v.name
    track = obj.constraints.new(type='TRACK_TO')
    track.target = end
    track.track_axis = 'TRACK_Z'
    track.up_axis = 'UP_Y'
    obj["start_control"] = start.name
    obj["end_control"] = end.name


def _free_name(base):
    name, n = base, 0
    while name in bpy.data.objects:
        n += 1
        name = f"{base}.{n:03d}"
    return name


def _link_like(new, like, scene):
    cols = list(like.users_collection) or [scene.collection]
    for col in cols:
        col.objects.link(new)


# A control bound to a device socket (Base Builder Extended's wiring: drivers on
# its location reading the device's matrix, bbe_socket_key / snapped_to naming
# the socket) must not pass that binding on: a copy would sit on the device's
# socket, every middle piece would have no length and the last piece would run
# the whole way (the user saw "duplicate cables", 2026-11-25).
CONTROL_BINDING_PROPS = ("snapped_to", "bbe_socket_key", "power_line")


def _mid_control(scene, like, name, point):
    """A free control at the world `point`, made like `like` (the start control:
    same kind of object, mesh or empty, same collections) without its binding."""
    c = like.copy()
    c.animation_data_clear()                # drivers that tie it to a device
    for con in list(c.constraints):
        c.constraints.remove(con)
    c.parent = None
    c.matrix_parent_inverse.identity()
    for key in CONTROL_BINDING_PROPS:
        if key in c:
            del c[key]
    if "bbe_cable_kind" in like:            # Base Builder Extended: a junction, like its own Subdivide
        c["bbe_junction"] = True
        if c.type == 'EMPTY':
            c.empty_display_size = max(c.empty_display_size, 0.12)
    c.name = _free_name(name)
    _link_like(c, like, scene)
    c.rotation_euler = (0.0, 0.0, 0.0)
    c.location = point
    return c


def _bbe_refresh():
    """Tell Base Builder Extended its wire list changed (it caches the cables'
    ends for its selection highlight); nothing happens without it."""
    for name, mod in list(sys.modules.items()):
        if name.endswith(".wire_selection") and hasattr(mod, "invalidate"):
            try:
                mod.invalidate()
            except Exception:
                pass


def split_line(scene, part, pieces):
    """Cut one line into `pieces` equal pieces end to end. The part itself
    becomes the first piece; returns the new pieces (in order)."""
    M = part.matrix_world.copy()
    S, A = M.translation.copy(), M.col[2].to_3d()
    start, end = _line_controls(part)
    roll = cable_rig.get_roll(part)         # a rolled pipe (Cooking Twine): every piece keeps it
    objs = [part]
    for _ in range(1, pieces):
        new = part.copy()               # shares the mesh, keeps ObjectID / UserData / Timestamp
        _link_like(new, part, scene)
        objs.append(new)
    for i, ob in enumerate(objs):
        Mi = M.copy()
        for r in range(3):
            Mi[r][2] = A[r] / pieces
            Mi[r][3] = S[r] + A[r] * (i / pieces)
        if start is not None or ob is not part:
            _unrig(ob)
        elif ob.animation_data is not None or ob.constraints:
            _unrig(ob)              # a broken rig would hold the piece where it was
        ob.matrix_world = Mi
    if start is not None:
        a, b = start.matrix_world.translation.copy(), end.matrix_world.translation.copy()
        controls = [start]
        for k in range(1, pieces):
            controls.append(_mid_control(scene, start, f"{part.name}_MID_{k}", a.lerp(b, k / pieces)))
        controls.append(end)
        for i, ob in enumerate(objs):
            _rig(ob, controls[i], controls[i + 1])
            controls[i]["power_line"] = ob.name
            if roll:
                cable_rig.set_roll(ob, roll)
        end["power_line"] = objs[-1].name
    return objs[1:]


def split_cables(context, plan=None):
    """Split the planned lines; collision follows when it is shown. Returns
    (cables split, pieces made, longest piece)."""
    s = _settings(context)
    scene = context.scene
    todo = split_plan(context)[0] if plan is None else plan
    made, longest, pieces_all = 0, 0.0, []
    for p, n in todo:
        longest = max(longest, line_length(p) / n)
        new = split_line(scene, p, n)
        made += n
        pieces_all.append(p)
        pieces_all.extend(new)
    context.view_layer.update()
    if todo:
        _bbe_refresh()
    if todo and s.built:
        try:
            cat = catalog(context)
        except (OSError, ValueError):
            cat = None
        if cat is not None:
            for p in pieces_all:
                if s.scope == 'SELECTED' and not p.select_get():
                    continue
                if not build_part(scene, cat, p):
                    s.missing.add().obj_name = p.name
        apply_visibility(context)
        update_report(context)
    return len(todo), made, longest, pieces_all


def scan_known(context):
    """List the ship's parts that are known to cause collision trouble.
    Cables are judged by their length instead (scan_cables)."""
    s = _settings(context)
    for i in reversed(range(len(s.missing))):
        if s.missing[i].kind == "known":
            s.missing.remove(i)
    table = known_issues(context)
    for p in ship_parts(context.scene):
        if is_line(part_id(p)):
            continue
        info = table.get(part_id(p))
        if info is None:
            continue
        scale = max(abs(v) for v in p.matrix_world.to_scale())
        if scale + 1e-6 < float(info.get("min_scale", 0.0)):
            continue
        item = s.missing.add()
        item.obj_name, item.kind = p.name, "known"
        item.note = info.get("note", "") + (f" (this one: {scale:.1f}x)" if info.get("min_scale") else "")


def scan_scale(context):
    """Count the corvette structural parts in scope that are not at 1x."""
    s = _settings(context)
    wanted = wanted_parts(context)
    try:
        objects = catalog(context)["objects"]
    except (OSError, ValueError, KeyError):
        objects = {}
    up, down, hi, lo = 0, 0, 1.0, 1.0
    for p in ship_parts(context.scene):
        if p.name not in wanted or not objects.get(part_id(p), {}).get("ship_structural"):
            continue
        scale = max(abs(v) for v in p.matrix_world.to_scale())
        if scale > 1.0 + SCALE_TOL:
            up, hi = up + 1, max(hi, scale)
        elif scale < 1.0 - SCALE_TOL:
            down, lo = down + 1, min(lo, scale)
    s.scale_up, s.scale_down, s.scale_max, s.scale_min = up, down, hi, lo


def update_report(context):
    """Recompute the size and doorway fit of the collision in scope."""
    s = _settings(context)
    s.report_ready = False
    s.fits.clear()
    if not s.built:
        return
    scan_known(context)
    scan_cables(context)
    scan_scale(context)
    tris = solid_triangles(context)
    s.part_count = len(wanted_parts(context))
    if not len(tris):
        return
    rows, z0, z1 = silhouette(tris)
    left, right = min(r[1] for r in rows), max(r[2] for r in rows)
    cx = (left + right) / 2                      # fly the ship centred in the doorway
    rows = [(h, a - cx, b - cx) for h, a, b in rows]
    s.ship_cx, s.ship_z0 = cx, z0
    s.ship_cy = float(tris[..., 1].max() + tris[..., 1].min()) / 2
    s.size_w = right - left
    s.size_h = z1 - z0
    s.size_l = float(tris[..., 1].max() - tris[..., 1].min())
    try:
        profs = profiles(context)
    except (OSError, ValueError):
        profs = {}
    for key in HANGARS:
        prof = profs.get(key)
        if prof is None:
            continue
        prof = facing_profile(key, prof)
        gap, lift, floor = fit(rows, prof)
        item = s.fits.add()
        item.key = key
        item.label = HANGARS[key][0]
        item.best_gap = gap if gap is not None else -999.0
        if key in GAME_CROSSING:                     # the height the game flies corvettes
            floor = GAME_CROSSING[key]
            gap = fit_at(rows, prof, floor)
            first = next(r[0] for r in prof["rows"] if r[1] is not None)
            lift = floor - first
            item.basis = "game"
        else:
            item.basis = "best"
        item.too_tall = gap is None
        item.gap = gap or 0.0
        item.lift = lift or 0.0
        item.floor_height = floor
    s.report_ready = True
    align_hangars(context)


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

class ZK_PG_sieve_item(bpy.types.PropertyGroup):
    obj_name: StringProperty()
    selected: BoolProperty(name="Selected", default=False)
    kind: StringProperty(default="missing")      # 'missing' (no collision data) or 'known' (known problem)
    note: StringProperty()


class ZK_PG_sieve_fit(bpy.types.PropertyGroup):
    key: StringProperty()
    label: StringProperty()
    gap: FloatProperty()
    lift: FloatProperty()
    floor_height: FloatProperty()
    best_gap: FloatProperty()
    basis: StringProperty(default="best")
    too_tall: BoolProperty()


class ZK_PG_sieve(bpy.types.PropertyGroup):
    data_dir: StringProperty(
        name="Data Folder", subtype='DIR_PATH', default="",
        description="Folder with newer collision_catalog.json / hangar_profiles_v2.json / "
                    "known_issues.json. Empty = the data built into the add-on")
    show: BoolProperty(
        name="Show Collision", default=True, update=on_visibility,
        description="Show or hide all collision (the parts underneath stay as they are)")
    show_solid: BoolProperty(name=KINDS["solid"][0], default=True, update=on_visibility,
                             description=KINDS["solid"][2])
    show_player: BoolProperty(name=KINDS["player"][0], default=True, update=on_visibility,
                              description=KINDS["player"][2])
    show_ghost: BoolProperty(name=KINDS["ghost"][0], default=False, update=on_visibility,
                             description=KINDS["ghost"][2])
    opacity: FloatProperty(
        name="Opacity", subtype='FACTOR', min=0.02, max=1.0, default=SOLID_ALPHA, update=on_opacity,
        description="How solid the collision looks: lower to see the parts through it")
    hangar: StringProperty(default="", description="The hangar on screen ('' = none)")
    ship_cx: FloatProperty()
    ship_cy: FloatProperty()
    ship_z0: FloatProperty()
    picked: StringProperty(default="")
    picked_parts: StringProperty(default="")     # names of the picked parts, one per line
    report_open: BoolProperty(name="Show Report", default=True,
                              description="Show or fold the top of the report (size and hangar fits); "
                                          "the buttons and the problem-part lists stay")
    show_missing: BoolProperty(name="List Parts Without Collision", default=False,
                               description="List the parts the collision data doesn't cover")
    scope: EnumProperty(
        name="Parts", default='ALL', update=on_scope,
        items=[('ALL', "All Parts", "Collision for the whole ship", 'MESH_DATA', 0),
               ('SELECTED', "Selected Parts", "Collision only for the selected parts; follows the selection",
                'RESTRICT_SELECT_OFF', 1)])
    show_hud: BoolProperty(name="Heads-Up", default=True, update=lambda s, c: core.tag_redraw(c),
                           description="Show the size and doorway fit in the viewport")
    built: BoolProperty(default=False)
    missing: CollectionProperty(type=ZK_PG_sieve_item)
    fits: CollectionProperty(type=ZK_PG_sieve_fit)
    report_ready: BoolProperty(default=False)
    part_count: bpy.props.IntProperty()
    scale_up: bpy.props.IntProperty()
    scale_down: bpy.props.IntProperty()
    scale_max: FloatProperty(default=1.0)
    scale_min: FloatProperty(default=1.0)
    split_max: FloatProperty(
        # metres, shown with one decimal (0.12.2: with unit='LENGTH' Blender shows
        # significant digits, so 9.5 read "10 m" and the 0.1 m steps didn't show)
        name="Max Piece (m)", default=SPLIT_MAX, min=1.0, max=SPLIT_LIMIT, step=10, precision=1,
        update=lambda s, c: core.tag_redraw(c),
        description="Split Long Cables cuts each longer cable into equal pieces no longer than this")
    split_checked: BoolProperty(default=False, options={'HIDDEN'})     # see max_piece_once
    split_selected: BoolProperty(
        name="Selected Only", default=False, update=lambda s, c: core.tag_redraw(c),
        description="Split only the selected cables (off: every long cable on the ship)")
    split_preview: BoolProperty(
        name="Show Cuts", default=False, update=lambda s, c: core.tag_redraw(c),
        description="Mark in the viewport where Split Long Cables would cut")
    size_w: FloatProperty()
    size_h: FloatProperty()
    size_l: FloatProperty()


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class ZK_OT_sieve_build(bpy.types.Operator):
    """Make the game's collision for the ship's parts (all of them, or the
    selected ones with Selected Parts)"""
    bl_idname = "object.zk_sieve_build"
    bl_label = "Show Collision Map"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        s = _settings(context)
        try:
            cat = catalog(context)
        except FileNotFoundError:
            self.report({'ERROR'}, "Collision data not found: reinstall the add-on or set Sieve > Game Data > Data Folder")
            return {'CANCELLED'}
        scene = context.scene
        parts = ship_parts(scene)
        if s.scope == 'SELECTED':
            parts = [p for p in parts if p.select_get()]
        if not parts:
            self.report({'WARNING'}, "No ship parts" + (" selected" if s.scope == 'SELECTED' else " in the scene"))
            return {'CANCELLED'}
        s.missing.clear()
        made = 0
        names = {p.name for p in parts}             # their old collision: found once, deleted at once
        delete_objects([o for o in collision_objects(scene) if o[PART_PROP] in names])
        for p in parts:
            if build_part(scene, cat, p, old=[]):
                made += 1
            else:
                s.missing.add().obj_name = p.name
        s.built = True
        s.show = True
        apply_visibility(context)
        update_report(context)
        msg = f"Collision for {made} part(s)"
        n = sum(1 for i in s.missing if i.kind == "missing")
        if n:
            msg += f"; {n} have no collision data"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class ZK_OT_sieve_toggle(bpy.types.Operator):
    """Show or hide all collision (right-click the button to give it a shortcut)"""
    bl_idname = "view3d.zk_sieve_toggle"
    bl_label = "Toggle Collision"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = _settings(context)
        s.show = not s.show
        return {'FINISHED'}


class ZK_OT_sieve_hangar(bpy.types.Operator):
    """Show this hangar around the ship, at the height the ship would cross
    its doorway (click again to hide it). Only one hangar shows at a time"""
    bl_idname = "object.zk_sieve_hangar"
    bl_label = "Hangar"
    bl_options = {'REGISTER', 'UNDO'}

    hangar: EnumProperty(items=[(k, v[0], "") for k, v in HANGARS.items()])

    def execute(self, context):
        s = _settings(context)
        if s.hangar == self.hangar:
            s.hangar = ""                   # second click: off
        else:
            s.hangar = self.hangar
            if not any(o.get(HANGAR_PROP) == self.hangar for o in context.scene.objects):
                try:
                    add_hangar(context, self.hangar)
                except FileNotFoundError:
                    s.hangar = ""
                    self.report({'ERROR'}, "Collision data not found: reinstall the add-on or set Sieve > Game Data > Data Folder")
                    return {'CANCELLED'}
            s.show = True
            align_hangars(context)
        apply_visibility(context)
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_sieve_clear(bpy.types.Operator):
    """Clear the Sieve: delete its collision and hangars and the whole report
    (the parts are not touched). Show Collision Map makes them again"""
    bl_idname = "object.zk_sieve_clear"
    bl_label = "Clear Collision and Report"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        remove_all(context.scene)
        clear_report(context)
        st = _settings(context)
        st.built = False
        st.hangar = ""
        return {'FINISHED'}


REPORT_INFO = ("Much of the Sieve's report lists POTENTIAL problems, not guaranteed ones: collision "
               "sizes, doorway fits, scaled parts and parts without data are worked out from the game files "
               "and may not show up in game. Cables are known issues: long cables do collide.")


class ZK_OT_sieve_info(bpy.types.Operator):
    bl_idname = "object.zk_sieve_info"
    bl_label = "About the Sieve's Report"
    bl_options = {'INTERNAL'}

    @classmethod
    def description(cls, context, properties):
        return REPORT_INFO

    def execute(self, context):
        self.report({'INFO'}, REPORT_INFO)
        return {'FINISHED'}


class ZK_OT_sieve_report_place(bpy.types.Operator):
    """Show the report in the viewport or in this panel"""
    bl_idname = "view3d.zk_sieve_report_place"
    bl_label = "Move Report"

    def execute(self, context):
        s = _settings(context)
        s.show_hud = not s.show_hud
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_sieve_refresh(bpy.types.Operator):
    """Recheck the size and doorway fit (after moving or editing parts)"""
    bl_idname = "object.zk_sieve_refresh"
    bl_label = "Recheck Fit"

    def execute(self, context):
        update_report(context)
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_sieve_split_cables(bpy.types.Operator):
    """Cut every power line, bytebeat cable and supply pipe longer than Max
    Piece into equal pieces end to end (the run looks the same). Teleport
    cables are left alone: a cut teleport cable stops working"""
    bl_idname = "object.zk_sieve_split_cables"
    bl_label = "Split Long Cables"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        s = _settings(context)
        todo, skipped = split_plan(context)
        if not todo:
            what = "selected " if s.split_selected else ""
            msg = f"No {what}cables longer than {s.split_max:.1f} m to split"
            if skipped:
                msg += f" ({len(skipped)} teleport cable(s) left alone)"
            self.report({'INFO'}, msg)
            return {'CANCELLED'}
        cables, pieces, longest, objs = split_cables(context, todo)
        view_layer = context.view_layer
        for o in view_layer.objects:
            if o.select_get():
                o.select_set(False)
        shown = [o for o in objs if o.name in view_layer.objects and o.visible_get(view_layer=view_layer)]
        for o in shown:
            o.select_set(True)
        if shown:
            view_layer.objects.active = shown[0]
        s.split_preview = False
        msg = f"Split {cables} cable(s) into {pieces} pieces (longest {longest:.1f} m)"
        if skipped:
            msg += f"; {len(skipped)} teleport cable(s) left alone"
        self.report({'INFO'}, msg)
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_sieve_known_add(bpy.types.Operator):
    """Add the selected parts to the known problem parts list (saved in the
    data folder, so it's there for every ship)"""
    bl_idname = "object.zk_sieve_known_add"
    bl_label = "Add to Known Problem Parts"
    bl_options = {'REGISTER'}

    note: StringProperty(name="Problem", description="What goes wrong in game")
    min_scale: FloatProperty(name="From Scale", default=0.0, min=0.0, soft_max=10.0, precision=1,
                             description="Only flag the part at this scale or larger (0 = any scale)")

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT' or not selected_part_ids(context):
            cls.poll_message_set("Select the ship parts to add")
            return False
        return True

    def invoke(self, context, event):
        self.note = ""
        self.min_scale = 0.0
        return context.window_manager.invoke_props_dialog(self, width=360, confirm_text="Add")

    def draw(self, context):
        ids = selected_part_ids(context)
        known = known_issues(context)
        col = self.layout.column()
        col.label(text=", ".join(ids[:6]) + (f" and {len(ids) - 6} more" if len(ids) > 6 else ""),
                  icon='OBJECT_DATA')
        again = [i for i in ids if i in known]
        if again:
            col.label(text=f"Already listed (will be replaced): {', '.join(again[:4])}", icon='INFO')
        col.prop(self, "note")
        col.prop(self, "min_scale")

    def execute(self, context):
        ids = selected_part_ids(context)
        if not ids:
            self.report({'WARNING'}, "No ship parts selected")
            return {'CANCELLED'}
        table = known_issues(context)
        for pid in ids:
            table[pid] = {"note": self.note.strip() or "Known to cause collision problems",
                          "min_scale": round(self.min_scale, 2),
                          "source": f"Added in Sieve, {datetime.date.today().isoformat()}"}
        try:
            save_known(context, table)
        except OSError as e:
            self.report({'ERROR'}, f"Couldn't save {KNOWN_FILE}: {e}")
            return {'CANCELLED'}
        if _settings(context).built:
            update_report(context)
        core.tag_redraw(context)
        self.report({'INFO'}, f"Added {', '.join(ids)} to the known problem parts")
        return {'FINISHED'}


class ZK_OT_sieve_known_remove(bpy.types.Operator):
    """Take this part off the known problem parts list"""
    bl_idname = "object.zk_sieve_known_remove"
    bl_label = "Remove from Known Problem Parts"
    bl_options = {'REGISTER'}

    part: StringProperty()

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title=f"Remove {self.part}?", message="Take it off the known problem parts list",
            confirm_text="Remove")

    def execute(self, context):
        table = known_issues(context)
        if table.pop(self.part, None) is None:
            return {'CANCELLED'}
        try:
            save_known(context, table)
        except OSError as e:
            self.report({'ERROR'}, f"Couldn't save {KNOWN_FILE}: {e}")
            return {'CANCELLED'}
        if _settings(context).built:
            update_report(context)
        core.tag_redraw(context)
        return {'FINISHED'}


def results_of(context):
    return _settings(context).missing


def row_objects(item):
    return [item.obj_name]


# ---------------------------------------------------------------------------
# Heads-up
# ---------------------------------------------------------------------------

_hud_handle = None


def fit_text(f):
    where = f"at the game's {f.floor_height:.1f} m hover" if f.basis == "game" else "where it has most room"
    if f.too_tall:
        return f"{f.label}: taller than the doorway"
    if f.gap < 0:
        extra = f"; fits {f.best_gap:.1f} m clear at another height" if f.basis == "game" and f.best_gap >= 0 else ""
        return f"{f.label}: overlaps the frame by {-f.gap:.1f} m {where}{extra}"
    return f"{f.label}: fits, {f.gap:.1f} m to spare {where}"


FIT_NOTE = "Doorway overlap is a guide only: the game has let such ships through"
SCALE_NOTE = "Enlarged and shrunk corvette parts together stopped a ship in game; either kind alone passed"


def fits_overlap(s):
    return any(f.too_tall or f.gap < 0 for f in s.fits)


def scale_text(s):
    """One line on how far the corvette parts are from 1x, or '' when none are."""
    bits = []
    if s.scale_up:
        bits.append(f"{s.scale_up} enlarged (up to {s.scale_max:.2g}x)")
    if s.scale_down:
        bits.append(f"{s.scale_down} shrunk (down to {s.scale_min:.2g}x)")
    return "Scaled corvette parts: " + ", ".join(bits) if bits else ""


def scale_mixed(s):
    return bool(s.scale_up and s.scale_down)


def cable_summary(s):
    """[(text, is_bad)] for the report: long cables, then cables over 5 m."""
    out = []
    for kind, bad, what in (("cable", True, "Long cables"), ("cable_warn", False, "Cables to shorten")):
        notes = [i.note for i in s.missing if i.kind == kind]
        if notes:
            longest = max(float(n.split(" m", 1)[0]) for n in notes)
            tail = "station and planet collisions" if bad else "planet collisions likely"
            out.append((f"{what}: {len(notes)} (longest {longest:.1f} m): {tail}", bad))
    return out


def hud_lines(s):
    lines = []
    if s.picked:
        lines.append((f"Picked: {s.picked}", (1.0, 0.8, 0.35, 1.0)))
    if not s.report_ready:
        return lines
    scope = "selected parts" if s.scope == 'SELECTED' else "ship"
    lines.append((f"Sieve: {scope} collision {s.size_w:.1f} w x {s.size_l:.1f} l x {s.size_h:.1f} h m",
                  (1.0, 1.0, 1.0, 0.95)))
    for f in s.fits:
        lines.append(("  " + fit_text(f), AMBER if f.too_tall or f.gap < 0 else (0.5, 1.0, 0.55, 1.0)))
    if fits_overlap(s):
        lines.append(("    " + FIT_NOTE, GREY))
    if scale_text(s):
        lines.append(("  " + scale_text(s), AMBER if scale_mixed(s) else GREY))
        if scale_mixed(s):
            lines.append(("    " + SCALE_NOTE, GREY))
    known = [i for i in s.missing if i.kind == "known"]
    if known:
        lines.append((f"  Known problem parts: {len(known)} ({', '.join(sorted({i.obj_name.split('.')[0] for i in known}))})",
                      (1.0, 0.65, 0.2, 1.0)))
    for text, bad in cable_summary(s):
        lines.append(("  " + text, (1.0, 0.35, 0.3, 1.0) if bad else (1.0, 0.65, 0.2, 1.0)))
    if not s.show:
        lines.append(("  collision hidden", (0.8, 0.8, 0.8, 0.8)))
    return lines


def draw_hud():
    import blf
    context = bpy.context
    scene = getattr(context, "scene", None)
    region = context.region
    if scene is None or region is None or not hasattr(scene, "ziggys_kitchen"):
        return
    s = scene.ziggys_kitchen.sieve
    if not (s.show_hud and s.built):
        return
    lines = hud_lines(s)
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


_cuts_handle = None


def draw_cuts():
    """Show Cuts: a dot where each long cable would be cut, over everything."""
    context = bpy.context
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "ziggys_kitchen"):
        return
    s = scene.ziggys_kitchen.sieve
    if not s.split_preview:
        return
    pts = []
    for p, n in split_plan(context)[0]:
        pts += [tuple(v) for v in cut_points(p, n)]
    if not pts:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    try:
        shader = gpu.shader.from_builtin('POINT_UNIFORM_COLOR')     # round points, sized on every GPU backend
    except (ValueError, TypeError):
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.depth_test_set('NONE')
    gpu.state.blend_set('ALPHA')
    gpu.state.point_size_set(9.0)
    shader.bind()
    shader.uniform_float("color", (0.0, 0.0, 0.0, 0.9))
    batch_for_shader(shader, 'POINTS', {"pos": pts}).draw(shader)
    gpu.state.point_size_set(6.0)
    shader.uniform_float("color", (1.0, 0.85, 0.2, 1.0))
    batch_for_shader(shader, 'POINTS', {"pos": pts}).draw(shader)
    gpu.state.point_size_set(1.0)
    gpu.state.blend_set('NONE')


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def clear_report(context):
    """Another tool was opened: remove Sieve's collision and hangars (other
    tools would otherwise find them) and drop the results."""
    s = _settings(context)
    if collision_objects(context.scene) or any(HANGAR_PROP in o for o in context.scene.objects):
        remove_all(context.scene)
    s.built = False
    s.hangar = ""
    s.missing.clear()
    s.fits.clear()
    s.report_ready = False
    s.picked = ""
    s.picked_parts = ""
    s.split_preview = False


def _wrap(text, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return lines + ([cur] if cur else [])


def _draw_fits(layout, s):
    box = layout.box().column(align=True)
    box.label(text=f"Collision {s.size_w:.1f} w x {s.size_l:.1f} l x {s.size_h:.1f} h m", icon='MESH_DATA')
    for f in s.fits:
        bad = f.too_tall or f.gap < 0
        box.label(text=fit_text(f), icon='INFO' if bad else 'CHECKMARK')
    if fits_overlap(s):
        sub = box.column(align=True)
        sub.scale_y = 0.8
        for line in _wrap(FIT_NOTE, 46):
            sub.label(text="    " + line)
    if scale_text(s):
        box.label(text=scale_text(s), icon='ERROR' if scale_mixed(s) else 'INFO')
        if scale_mixed(s):
            sub = box.column(align=True)
            sub.scale_y = 0.8
            for line in _wrap(SCALE_NOTE, 46):
                sub.label(text="    " + line)


def _draw_split(layout, context, s):
    """Split Long Cables: shown while the ship has any cable or pipe."""
    if not any(is_line(part_id(p)) for p in ship_parts(context.scene)):
        return
    todo, skipped = split_plan(context)
    box = layout.box()
    box.label(text="Split Long Cables", icon='MOD_EDGESPLIT')
    row = box.row(align=True)
    row.prop(s, "split_max")
    row.prop(s, "split_selected", toggle=True, icon='RESTRICT_SELECT_OFF', text="")
    row = box.row(align=True)
    row.scale_y = 1.2
    if todo:
        cables, pieces = len(todo), sum(n for _p, n in todo)
        text = f"Split {cables} Cable{'s' if cables != 1 else ''} into {pieces} Pieces"
    else:
        text = "No Selected Cables to Split" if s.split_selected else "No Cables to Split"
    sub = row.row(align=True)
    sub.enabled = bool(todo)
    sub.operator(ZK_OT_sieve_split_cables.bl_idname, text=text, icon='MOD_EDGESPLIT')
    sub = row.row(align=True)
    sub.enabled = bool(todo)
    sub.prop(s, "split_preview", toggle=True, text="Hide Cuts" if s.split_preview else "Show Cuts",
             icon='HIDE_OFF' if not s.split_preview else 'HIDE_ON')
    if skipped:
        col = box.column(align=True)
        col.scale_y = 0.8
        n = len(skipped)
        for line in _wrap(f"{n} teleport cable{'s' if n != 1 else ''} over {s.split_max:.1f} m left alone: "
                          "a cut teleport cable stops working.", 46):
            col.label(text=line)


CLICK_HINT = "Click collision to find its part"


def _draw_top(layout, context, s, built):
    """Scope, Show / Rebuild Collision Map, the collision box and the hangars."""
    scene = context.scene
    row = layout.row(align=True)
    row.prop(s, "scope", expand=True)
    col = layout.column()
    col.scale_y = 1.3
    label = "Show Selected Collision Map" if s.scope == 'SELECTED' else "Show Collision Map"
    col.operator(ZK_OT_sieve_build.bl_idname, text=label if not s.built else "Rebuild Collision Map",
                 icon=ICON)

    if built:
        box = layout.box()
        row = box.row(align=True)
        row.scale_y = 1.2
        row.operator(ZK_OT_sieve_toggle.bl_idname, text="Collision On" if s.show else "Collision Off",
                     icon='HIDE_OFF' if s.show else 'HIDE_ON', depress=s.show)
        row.operator(ZK_OT_sieve_clear.bl_idname, text="Clear", icon='TRASH')
        sub = box.row()
        sub.active = s.show
        sub.prop(s, "opacity", slider=True)
        present = [k for k in ("solid", "player", "ghost") if k in kinds_present(scene)]
        if present == ["solid"]:
            box.label(text="All of this ship's collision is solid", icon='INFO')
        elif present:
            sub = box.row(align=True)
            sub.active = s.show
            for k in present:
                sub.prop(s, f"show_{k}", toggle=True)
        if s.scope == 'SELECTED':
            box.label(text=f"Following the selection: {len(wanted_parts(context))} part(s)",
                      icon='RESTRICT_SELECT_OFF')

    # hangars: radio buttons, above the report; clicking the lit one turns it off
    box = layout.box()
    box.label(text="Hangar", icon='HOME')
    col = box.column(align=True)
    for keys in HANGAR_ROWS:
        row = col.row(align=True)
        for key in keys:
            row.operator(ZK_OT_sieve_hangar.bl_idname, text=HANGARS[key][1],
                         depress=s.hangar == key).hangar = key
    if s.hangar in HANGARS:
        f = next((f for f in s.fits if f.key == s.hangar), None)
        if f is not None and f.basis == "game":
            box.label(text=f"Ship {f.floor_height:.1f} m above the pads (game hover)", icon='SORT_ASC')
        elif f is not None and not f.too_tall:
            box.label(text=f"No path in the game files: most room, {f.lift:.1f} m up", icon='SORT_ASC')
        elif f is not None:
            box.label(text="Ship too tall: shown resting on the floor", icon='ERROR')
        else:
            box.label(text="Show the ship's collision to line it up", icon='INFO')


def draw(layout, context):
    s = _settings(context)
    scene = context.scene
    built = bool(collision_objects(scene))
    _draw_top(layout, context, s, built)        # the buttons never fold (user, 2026-11-30)

    # the report: in the viewport while Heads-Up is on, else here
    if s.report_ready or s.picked:
        row = layout.row(align=True)
        if not s.show_hud:      # the report's fold, on this row (user, 2026-11-30)
            row.prop(s, "report_open", text="", emboss=False,
                     icon='TRIA_DOWN' if s.report_open else 'TRIA_RIGHT')
        row.operator(ZK_OT_sieve_report_place.bl_idname, icon='INFO',
                     text="Move Report to Panel" if s.show_hud else "Move Report to Viewport")
        row.operator(ZK_OT_sieve_refresh.bl_idname, text="", icon='FILE_REFRESH')
        if not built:           # (with collision on screen, Clear sits next to Collision On / Off)
            row.operator(ZK_OT_sieve_clear.bl_idname, text="", icon='TRASH')
        if not s.show_hud and s.report_open:
            if s.picked:
                layout.label(text=f"Picked: {s.picked}", icon='RESTRICT_SELECT_OFF')
            if s.report_ready:
                _draw_fits(layout, s)

    # parts without data (multi-select list)
    # known problem parts on this ship: in the heads-up while it's on, else here
    known = [(i, item) for i, item in enumerate(s.missing) if item.kind == "known"]
    cables = [(i, item) for i, item in enumerate(s.missing) if item.kind in ("cable", "cable_warn")]
    lists_here = not (s.show_hud and s.report_ready)
    # "Click collision to find its part": only with parts found, right above their list (user, 2026-11-30)
    if built and lists_here and (known or cables):
        layout.label(text=CLICK_HINT, icon='RESTRICT_SELECT_OFF')
    if known and lists_here:
        kb = layout.box()
        r = kb.row()
        r.alert = True
        r.label(text=f"Known problem parts ({len(known)})", icon='ERROR')
        for i, item in known[:MAX_LISTED]:
            core.draw_pick(kb.row(align=True), KEY, i, item, item.obj_name)
            sub = kb.column(align=True)
            sub.scale_y = 0.8
            for line in _wrap(item.note, 46):
                sub.label(text="    " + line)
    # cables long enough to collide: same place as the known problem parts
    if cables and lists_here:
        cb = layout.box()
        for text, bad in cable_summary(s):
            r = cb.row()
            r.alert = bad
            r.label(text=text, icon='ERROR')
        for i, item in cables[:MAX_LISTED]:
            row = cb.row(align=True)
            row.alert = item.kind == "cable"
            core.draw_pick(row, KEY, i, item, item.obj_name)
            sub = cb.column(align=True)
            sub.scale_y = 0.8
            for line in _wrap(item.note, 46):
                sub.label(text="    " + line)
        if len(cables) > MAX_LISTED:
            cb.label(text=f"...and {len(cables) - MAX_LISTED} more")
        sub = cb.column(align=True)
        sub.scale_y = 0.8
        for line in _wrap("Keep every cable at 5 m or less. Cutting a long run into short pieces "
                          "stops the collisions (Split Long Cables, below), but a cut teleport cable stops working.", 46):
            sub.label(text=line)
    _draw_split(layout, context, s)
    missing = [(i, item) for i, item in enumerate(s.missing) if item.kind == "missing"]
    if missing:
        box = layout.box()
        r = box.row()
        r.prop(s, "show_missing", text=f"{len(missing)} part(s) without collision data",
               icon='TRIA_DOWN' if s.show_missing else 'TRIA_RIGHT', emboss=False)
    if missing and s.show_missing:
        for i, item in missing[:MAX_LISTED]:
            core.draw_pick(box.row(align=True), KEY, i, item, item.obj_name)
        if len(missing) > MAX_LISTED:
            box.label(text=f"...and {len(missing) - MAX_LISTED} more")
        row = box.row(align=True)
        row.label(text=f"{core.selected_count(s.missing)} of {len(s.missing)} selected")
        core.draw_select_toggle(row, KEY, s.missing)

    # the whole known problem parts list, for any ship (collapsed)
    table = known_issues(context)
    header, body = layout.panel("ZK_sieve_known", default_closed=True)
    header.label(text=f"Known Problem Parts ({len(table)})", icon='ERROR')
    if body:
        body.operator(ZK_OT_sieve_known_add.bl_idname, text="Add Selected Parts", icon='ADD')
        for pid, info in sorted(table.items()):
            col = body.box().column(align=True)
            r = col.row(align=True)
            scale = float(info.get("min_scale", 0.0) or 0.0)
            r.label(text=pid + (f"  (from {scale:g}x)" if scale > 0 else ""), icon='OBJECT_DATA')
            r.operator(ZK_OT_sieve_known_remove.bl_idname, text="", icon='X', emboss=False).part = pid
            sub = col.column(align=True)
            sub.scale_y = 0.8
            for line in _wrap(info.get("note", ""), 46):
                sub.label(text="    " + line)

    header, body = layout.panel("ZK_sieve_data", default_closed=True)
    header.label(text="Game Data", icon='FILE_FOLDER')
    if body:
        body.label(text="Where the collision shapes come from.")
        body.label(text="Empty = the data built into the add-on.")
        body.prop(s, "data_dir", text="")
        try:
            cat = catalog(context)
            src = data_dir(context)
            same = os.path.normcase(os.path.abspath(src)) == os.path.normcase(BUILTIN_DIR)
            body.label(text="Using: built-in data" if same else f"Using: {src}")
            body.label(text=f"Game files of {(cat.get('source_paks_mtime') or '?')[:10]}, "
                            f"{len(cat['objects'])} parts", icon='CHECKMARK')
        except (OSError, ValueError):
            r = body.row()
            r.alert = True
            r.label(text="collision_catalog.json not found", icon='ERROR')


def draw_context_menu(self, context):
    s = getattr(context.scene.ziggys_kitchen, "sieve", None)
    if s is None or not s.built:
        return
    self.layout.operator(ZK_OT_sieve_toggle.bl_idname,
                         text="Hide Collision" if s.show else "Show Collision",
                         icon='HIDE_ON' if s.show else 'HIDE_OFF')


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

property_classes = (ZK_PG_sieve_item, ZK_PG_sieve_fit, ZK_PG_sieve)
classes = (ZK_OT_sieve_build, ZK_OT_sieve_toggle, ZK_OT_sieve_hangar, ZK_OT_sieve_clear, ZK_OT_sieve_info,
           ZK_OT_sieve_report_place, ZK_OT_sieve_refresh, ZK_OT_sieve_split_cables, ZK_OT_sieve_known_add,
           ZK_OT_sieve_known_remove)


def register_properties():
    for cls in property_classes:
        bpy.utils.register_class(cls)


def unregister_properties():
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)


def max_piece_once():
    """Max Piece starts at 9.5 m (user, 2026-11-29), but a file saved with the
    old default keeps 10 m. Move exactly 10 m to 9.5 m once per scene; the
    user's own value after that is kept (ID properties: no update callbacks)."""
    for sc in bpy.data.scenes:
        s = getattr(getattr(sc, "ziggys_kitchen", None), "sieve", None)
        if s is None or s.split_checked or not sc.is_editable:
            continue
        if abs(s.split_max - 10.0) < 1e-6:
            s["split_max"] = SPLIT_MAX
        s["split_checked"] = True


@bpy.app.handlers.persistent
def _on_load_post(*_):
    if not core.auto_file_updates():
        return
    try:
        max_piece_once()
    except Exception as e:      # noqa: BLE001
        print("Ziggy's Kitchen: Sieve:", e)


def _first_look():
    _on_load_post()
    return None


def register():
    global _hud_handle, _cuts_handle
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    if not bpy.app.background:
        bpy.app.timers.register(_first_look, first_interval=0.5)     # a file already open
    for cls in classes:
        bpy.utils.register_class(cls)
    if on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(on_depsgraph)
    bpy.types.VIEW3D_MT_object_context_menu.append(draw_context_menu)
    if not bpy.app.background:
        _hud_handle = bpy.types.SpaceView3D.draw_handler_add(draw_hud, (), 'WINDOW', 'POST_PIXEL')
        _cuts_handle = bpy.types.SpaceView3D.draw_handler_add(draw_cuts, (), 'WINDOW', 'POST_VIEW')


def unregister():
    global _hud_handle, _cuts_handle
    if _hud_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_hud_handle, 'WINDOW')
        _hud_handle = None
    if _cuts_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_cuts_handle, 'WINDOW')
        _cuts_handle = None
    bpy.types.VIEW3D_MT_object_context_menu.remove(draw_context_menu)
    for h in list(bpy.app.handlers.depsgraph_update_post):
        if getattr(h, "__name__", "") == "on_depsgraph" and getattr(h, "__module__", "") == __name__:
            bpy.app.handlers.depsgraph_update_post.remove(h)
    for h in list(bpy.app.handlers.load_post):
        if getattr(h, "__name__", "") == "_on_load_post" and getattr(h, "__module__", "") == __name__:
            bpy.app.handlers.load_post.remove(h)
    if bpy.app.timers.is_registered(_first_look):
        bpy.app.timers.unregister(_first_look)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
