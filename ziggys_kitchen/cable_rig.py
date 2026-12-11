"""Cooking Twine: the shared cable rig (P3, 2026-12-02).

Pure helpers, nothing registered: no handlers, timers, key maps or operators. The Cooking Twine tool (and later
the Sieve's Split Long Cables) call these on a button press.

A cable ("line": U_POWERLINE, U_PORTALLINE, U_BYTEBEATLINE, U_PIPELINE) is a part object whose placement is
defined by two control objects. Base Builder 7.0.2 rigs it with 3 location drivers, one LOC_DIFF scale-Z
driver and a TRACK_TO. Its exporter reads only matrix_world (Position, Up = Y column, At = Z column + unit
vector), so any rig with the same matrix_world exports the same. Ours: COPY_LOCATION to the start control +
the same TRACK_TO (Z, up Y) + the same single scale driver = 1 driver per cable instead of 4, and the same
matrix_world to float precision (test_twine_rig_1202.py checks this against a copy of Base Builder's rig and
Base Builder's own export was compared headless, see the plan doc, section 9).

The props both Base Builders read are kept: cable `start_control`, `end_control` (names), `ObjectID`, `UserData`,
`Timestamp`; controls carry `rig_item`, `SnapID` = POWER_CONTROL, `power_line` (the cable's name) and, when tied to
a device, `snapped_to`. Controls have no ObjectID, so exporters skip them.

Sockets: `load_sockets()` reads twine_sockets.json (built by zk_collision/tools/zk_extract_sockets.py) and
`sockets_for()` applies the garage door rule (an ObjectID with several game variants offers only the sockets
every variant has).
"""
import json
import math
import os
import time

import bpy
from mathutils import Vector

LINE_IDS = ("U_POWERLINE", "U_PORTALLINE", "U_BYTEBEATLINE", "U_PIPELINE")
CONTROL_SNAP_ID = "POWER_CONTROL"
# Binding props a copy of a bound control must not inherit (see sieve._mid_control).
CONTROL_BINDING_PROPS = ("snapped_to", "bbe_socket_key", "power_line")
MIN_LENGTH = 1e-6
SOCKET_FILE = "twine_sockets.json"


def is_line(pid):
    return str(pid) in LINE_IDS


# ---------------------------------------------------------------- controls and cables

# ---------------------------------------------------------------- collections (user, 2026-12-04)

# One collection per cable type, directly under the scene's collection, holding the cables and their ends. Found by
# the `zk_cable_kind` tag, so the user can rename them. Collections never change what an exporter writes.
COLLECTION_NAMES = {"U_POWERLINE": "ZK Power", "U_PORTALLINE": "ZK Teleport", "U_BYTEBEATLINE": "ZK ByteBeat",
                    "U_PIPELINE": "ZK Piping"}
COLLECTION_TAG = "zk_cable_kind"


def cable_collection(scene, object_id):
    """The scene's collection for one cable type, made when first needed."""
    for col in scene.collection.children:
        if col.get(COLLECTION_TAG) == object_id:
            return col
    col = bpy.data.collections.new(COLLECTION_NAMES[object_id])
    col[COLLECTION_TAG] = object_id
    scene.collection.children.link(col)
    return col


def file_cable(line, scene=None):
    """Move a cable and its two ends into its type's collection. No-op for what is already only there."""
    oid = str(line.get("ObjectID", "")).lstrip("^")
    if oid not in COLLECTION_NAMES:
        return
    scene = scene or bpy.context.scene
    if scene.objects.get(line.name) != line:
        return
    col = cable_collection(scene, oid)
    for ob in (line,) + line_controls(line):
        if ob is None:
            continue
        old = ob.users_collection
        if len(old) == 1 and old[0] == col:
            continue
        if col not in old:
            col.objects.link(ob)
        mine = {scene.collection, *scene.collection.children_recursive}
        for c in old:
            if c != col and c in mine:                  # another scene's collections are left alone
                c.objects.unlink(ob)


def _hidden_collections(scene):
    """Collections switched off in the scene (any view layer): excluded or hidden, with everything inside them."""
    out = set()

    def walk(lc, off):
        off = off or lc.exclude or lc.hide_viewport or lc.collection.hide_viewport
        if off:
            out.add(lc.collection)
        for child in lc.children:
            walk(child, off)

    for vl in scene.view_layers:
        walk(vl.layer_collection, False)
    return out


def sort_all():
    """File every cable in every scene (old files, Base Builder imports). A cable in a hidden collection stays where
    it is (an earlier ship The Pass hid, parts the user put away). One pass over each scene's objects and one over its
    collections: asking an object for its collections walks them all, so that is only done for a cable to be moved."""
    for scene in bpy.data.scenes:
        lines = [o for o in scene.objects if str(o.get("ObjectID", "")).lstrip("^") in COLLECTION_NAMES]
        if not lines:
            continue
        hidden = _hidden_collections(scene)
        away = {o for c in hidden for o in c.objects}
        filed = {}
        for col in scene.collection.children:
            if col.get(COLLECTION_TAG):
                filed[col[COLLECTION_TAG]] = set(col.objects)
        elsewhere = {o for c in (scene.collection, *scene.collection.children_recursive)
                     if not c.get(COLLECTION_TAG) for o in c.objects}
        for line in lines:
            if line in away:
                continue
            home = filed.get(str(line["ObjectID"]).lstrip("^"), set())
            if all(ob in home and ob not in elsewhere for ob in (line,) + line_controls(line) if ob is not None):
                continue
            file_cable(line, scene)


def line_controls(line):
    """(start, end) control objects of a rigged cable, or (None, None)."""
    a = bpy.data.objects.get(str(line.get("start_control", "")))
    b = bpy.data.objects.get(str(line.get("end_control", "")))
    if a is None or b is None or a == b:
        return None, None
    return a, b


_NAME_HINT = {}


def _free_name(base):
    """An object name not in use: `base`, else `base.001`, `base.002`... Probing from 1 every time made each new
    cable slower than the last (1,500 cables: 150 s); the last number used for a base is remembered, so a probe
    starts there (a freed number is simply not reused)."""
    objects = bpy.data.objects
    if base not in objects:
        _NAME_HINT.pop(base, None)
        return base
    n = _NAME_HINT.get(base, 0)
    while True:
        n += 1
        name = "%s.%03d" % (base, n)
        if name not in objects:
            _NAME_HINT[base] = n
            return name


def _link_like(new, like, scene):
    cols = list(like.users_collection) if like is not None else []
    for col in cols or [scene.collection]:
        col.objects.link(new)


def _control_mesh():
    me = bpy.data.meshes.get("twine_control_shape")
    if me is None:
        me = bpy.data.meshes.new("twine_control_shape")
        r = 0.05                                    # a small octahedron
        v = [(r, 0, 0), (-r, 0, 0), (0, r, 0), (0, -r, 0), (0, 0, r), (0, 0, -r)]
        f = [(0, 2, 4), (2, 1, 4), (1, 3, 4), (3, 0, 4), (2, 0, 5), (1, 2, 5), (3, 1, 5), (0, 3, 5)]
        me.from_pydata(v, [], f)
    return me


def find_control_like(scene=None):
    """An existing control object to copy (so Base Builder's look is kept), or None."""
    for o in (scene.objects if scene is not None else bpy.data.objects):
        if o.get("SnapID") == CONTROL_SNAP_ID and o.get("rig_item"):
            return o
    return None


def new_control(scene, name, point, like=None):
    """A free control at the world `point`: a copy of `like` (same shape and collections, binding removed), else
    a small octahedron. Tagged the way Base Builder tags its controls."""
    if like is None:
        like = find_control_like(scene)
    if like is not None:
        c = like.copy()
        c.animation_data_clear()
        for con in list(c.constraints):
            c.constraints.remove(con)
        c.parent = None
        c.matrix_parent_inverse.identity()
        for key in CONTROL_BINDING_PROPS:
            if key in c:
                del c[key]
        _link_like(c, like, scene)
    else:
        c = bpy.data.objects.new(_free_name(name), _control_mesh())
        scene.collection.objects.link(c)
    c.name = _free_name(name)
    c["rig_item"] = True
    c["SnapID"] = CONTROL_SNAP_ID
    c.rotation_euler = (0.0, 0.0, 0.0)
    c.location = point
    return c


def free_control(control):
    """Detach a control from any device: drops its drivers and constraints and the binding props, keeps it where it
    is in the world (Disconnect)."""
    world = control.matrix_world.copy()
    control.animation_data_clear()
    for con in list(control.constraints):
        control.constraints.remove(con)
    control.parent = None
    control.matrix_parent_inverse.identity()
    control.matrix_world = world
    for key in ("snapped_to", "bbe_socket_key"):
        if key in control:
            del control[key]


def unit_line_mesh(name="twine_line_shape"):
    """A thin prism along +Z, 1 m long (placeholder mesh when no cable of that ObjectID exists to copy)."""
    me = bpy.data.meshes.get(name)
    if me is None:
        me = bpy.data.meshes.new(name)
        r = 0.04
        ring = [(r, 0, 0), (0, r, 0), (-r, 0, 0), (0, -r, 0)]
        v = [(x, y, 0.0) for x, y, _ in ring] + [(x, y, 1.0) for x, y, _ in ring]
        f = [(i, (i + 1) % 4, 4 + (i + 1) % 4, 4 + i) for i in range(4)] + [(3, 2, 1, 0), (4, 5, 6, 7)]
        me.from_pydata(v, [], f)
    return me


# Cable looks (user, 2026-12-02: all white, pipes without detail): a color and a shape per cable type. The color is a
# real material (base color + a little emission, so Material Preview shows it without lights) and also the viewport
# color for Solid mode. Round 2 (user, 2026-12-02, on 0.12.16): power is a dark blue, teleport the green of the
# teleporter's field.
STYLE = {
    "U_POWERLINE": ("ZK Cable Power", (0.02, 0.09, 0.52, 1.0), 0.6),         # dark blue (user: keep)
    "U_PORTALLINE": ("ZK Cable Teleport", (0.02, 0.40, 0.24, 1.0), 0.3),     # deep emerald (round 3: darker)
    "U_BYTEBEATLINE": ("ZK Cable ByteBeat", (0.55, 0.07, 0.33, 1.0), 0.3),   # deep magenta (round 3: darker)
    "U_PIPELINE": ("ZK Pipe", (0.60, 0.65, 0.72, 1.0), 0.0),                 # steel grey, procedural metal
}
# Bump when STYLE or the pipe nodes change: a material or shape made by an older version (it is found by its name in
# the .blend) is refreshed in place the next time a cable is made, so old cables take the new look too.
LOOK_VERSION = 3
SHAPE_VERSION = 3


def _pipe_nodes(mat, bsdf):
    """The pipe's metal (user, 2026-12-02: the pipe needs a texture; no game files, so procedural): brushed steel from
    one noise texture in the pipe's own (object) coordinates, squeezed along the pipe so the grain runs with it, as a
    color variation, a little roughness variation and a fine bump. Object coordinates need no UV map."""
    nt = mat.node_tree
    for n in list(nt.nodes):
        if n.name.startswith("ZK "):
            nt.nodes.remove(n)
    new = nt.nodes.new
    tc = new("ShaderNodeTexCoord")
    tc.name = "ZK Coords"
    mp = new("ShaderNodeMapping")
    mp.name = "ZK Mapping"
    mp.inputs["Scale"].default_value = (40.0, 40.0, 2.0)
    noise = new("ShaderNodeTexNoise")
    noise.name = "ZK Grain"
    noise.inputs["Scale"].default_value = 1.0
    noise.inputs["Detail"].default_value = 8.0
    noise.inputs["Roughness"].default_value = 0.65
    ramp = new("ShaderNodeValToRGB")
    ramp.name = "ZK Steel"
    ramp.color_ramp.elements[0].position = 0.30
    ramp.color_ramp.elements[0].color = (0.30, 0.33, 0.38, 1.0)
    ramp.color_ramp.elements[1].position = 0.75
    ramp.color_ramp.elements[1].color = (0.72, 0.75, 0.80, 1.0)
    rough = new("ShaderNodeMapRange")
    rough.name = "ZK Roughness"
    rough.inputs["To Min"].default_value = 0.30
    rough.inputs["To Max"].default_value = 0.55
    bump = new("ShaderNodeBump")
    bump.name = "ZK Bump"
    bump.inputs["Strength"].default_value = 0.25
    bump.inputs["Distance"].default_value = 0.02
    L = nt.links.new
    L(tc.outputs["Object"], mp.inputs["Vector"])
    L(mp.outputs["Vector"], noise.inputs["Vector"])
    L(noise.outputs["Fac"], ramp.inputs["Fac"])
    L(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    L(noise.outputs["Fac"], rough.inputs["Value"])
    L(rough.outputs["Result"], bsdf.inputs["Roughness"])
    L(noise.outputs["Fac"], bump.inputs["Height"])
    L(bump.outputs["Normal"], bsdf.inputs["Normal"])


def _apply_look(mat, object_id, col, glow):
    mat.diffuse_color = col
    if mat.node_tree is None:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF") if mat.node_tree else None
    if bsdf is None:
        return
    bsdf.inputs["Base Color"].default_value = col
    bsdf.inputs["Roughness"].default_value = 0.45
    if str(object_id) == "U_PIPELINE":
        bsdf.inputs["Metallic"].default_value = 0.8
        _pipe_nodes(mat, bsdf)
    if glow:
        for key, val in (("Emission Color", col), ("Emission Strength", glow)):
            if key in bsdf.inputs:
                bsdf.inputs[key].default_value = val


def style_material(object_id, force=False):
    """The material for a cable type (made once; one made by an older look version is refreshed in place; `force`
    applies the look again whatever the version), or None for an unknown type."""
    st = STYLE.get(str(object_id))
    if st is None:
        return None
    name, col, glow = st
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
    if force or mat.get("zk_look", 0) < LOOK_VERSION:
        _apply_look(mat, object_id, col, glow)
        mat["zk_look"] = LOOK_VERSION
    return mat


def _tube(v, f, cx, cy, r, z0, z1, n):
    """A closed tube along Z appended to the vertex / face lists."""
    base = len(v)
    for z in (z0, z1):
        for i in range(n):
            a = 2 * math.pi * i / n
            v.append((cx + r * math.cos(a), cy + r * math.sin(a), z))
    for i in range(n):
        j = (i + 1) % n
        f.append((base + i, base + j, base + n + j, base + n + i))
    f.append(tuple(reversed(range(base, base + n))))
    f.append(tuple(range(base + n, base + 2 * n)))


def _prism(v, f, pts, z0, z1):
    """A closed prism along Z from a polygon cross-section [(x, y)...] (the game's collision hull outlines)."""
    base, n = len(v), len(pts)
    for z in (z0, z1):
        for x, y in pts:
            v.append((x, y, z))
    for i in range(n):
        j = (i + 1) % n
        f.append((base + i, base + j, base + n + j, base + n + i))
    f.append(tuple(reversed(range(base, base + n))))
    f.append(tuple(range(base + n, base + 2 * n)))


# Cross-sections read from the game's conduit parts (collision hulls in conduit_pipeline / conduit_portalwire /
# conduit_bytebeat .geometry): the game's mesh streams are not in the unpacked files, so these outlines are the
# approximation. Each part is 1 m along +Z in the game and is stretched, as here.
PIPELINE_SECTION = [(0.164, 0.028), (0.125, 0.066), (-0.125, 0.066), (-0.164, 0.028),
                    (-0.164, -0.028), (-0.125, -0.066), (0.125, -0.066), (0.164, -0.028)]   # flat chamfered band
BYTEBEAT_SECTION = [(0.07, 0.0), (0.0, 0.07), (-0.07, 0.0), (0.0, -0.07)]                  # diamond, half-diagonal 7 cm
# Round 2 (user, 2026-12-02, on 0.12.16): power and ByteBeat were too thin to see; both are now about as thick as the
# teleport (portal) cable, whose octagon has a radius of 6.4 cm. The game's own conduits are thinner.
POWER_RADIUS = 0.064
PORTAL_RADIUS = 0.064


# Round 3 (user, 2026-12-02, on 0.12.17): the pipe is two parallel round tubes, like the game's, with a collar every
# 0.25 m. The mesh is 1 unit long and the object's Z scale stretches it, so the collar count is part of the mesh: one
# shared mesh per count n = round(length / 0.25) (n collars + 1 end collar), the collar thickness divided by the length
# so it stays about 2 cm. A pipe dragged longer or shorter keeps its mesh, so its collars spread or bunch with it
# until fit_shape is called again (every Connect, Subdivide and Split does).
PIPE_TUBE_R = 0.066
PIPE_TUBE_X = 0.098                 # tube centers at +-x: the whole pipe stays 32.8 cm wide like the game's hull
PIPE_COLLAR_EVERY = 0.25
PIPE_COLLAR_WIDTH = 0.02
PIPE_COLLAR_R = 0.082


def _stadium(cx, r, seg=8):
    """A rounded slot outline around two circles centered at +-cx, radius r (counter-clockwise)."""
    pts = []
    for i in range(seg + 1):
        a = -math.pi / 2 + math.pi * i / seg
        pts.append((cx + r * math.cos(a), r * math.sin(a)))
    for i in range(seg + 1):
        a = math.pi / 2 + math.pi * i / seg
        pts.append((-cx + r * math.cos(a), r * math.sin(a)))
    return pts


def pipe_count(length):
    """How many 0.25 m spans a pipe of `length` m has (at least one)."""
    return max(1, int(round(length / PIPE_COLLAR_EVERY)))


def _fill_pipe(v, f, n):
    for sx in (PIPE_TUBE_X, -PIPE_TUBE_X):
        _tube(v, f, sx, 0.0, PIPE_TUBE_R, 0.0, 1.0, 16)
    t = PIPE_COLLAR_WIDTH / (n * PIPE_COLLAR_EVERY)          # unit-space thickness of a collar
    ring = _stadium(PIPE_TUBE_X, PIPE_COLLAR_R)
    for k in range(n + 1):
        z = k / n
        _prism(v, f, ring, max(0.0, z - t / 2), min(1.0, z + t / 2))


def _ngon(r, n):
    return [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def _fill_shape(me, oid, n=4):
    v, f = [], []
    if oid == "U_PIPELINE":
        _fill_pipe(v, f, n)
    elif oid == "U_PORTALLINE":
        _prism(v, f, _ngon(PORTAL_RADIUS, 8), 0.0, 1.0)
    elif oid == "U_BYTEBEATLINE":
        _prism(v, f, BYTEBEAT_SECTION, 0.0, 1.0)
    else:
        _tube(v, f, 0.0, 0.0, POWER_RADIUS, 0.0, 1.0, 12)
    me.from_pydata(v, [], f)
    me["zk_shape"] = SHAPE_VERSION


def line_mesh(object_id, length=None):
    """A 1 m mesh along +Z for a cable type, approximating the game's conduit part, with its material (the Z scale
    stretches it): pipe is the flat chamfered band with a collar at each end, ByteBeat the diamond, the teleport
    (portal) wire an octagon, power a round cable. A mesh made by an older shape version is rebuilt in place, so
    every cable sharing it changes."""
    oid = str(object_id)
    n = pipe_count(length) if (oid == "U_PIPELINE" and length is not None) else 4
    name = "twine_shape_%s" % object_id
    if oid == "U_PIPELINE" and length is not None:
        name += "_%d" % n
    me = bpy.data.meshes.get(name)
    if me is None:
        me = bpy.data.meshes.new(name)
        _fill_shape(me, oid, n)
    elif me.get("zk_shape", 0) < SHAPE_VERSION:
        me.clear_geometry()
        _fill_shape(me, oid, n)
    ensure_material(me, oid)
    return me


def ensure_material(me, object_id, force=False):
    """Make sure a shared cable mesh carries its type's material (user, 2026-12-02: teleport cables were white again
    and Update Cable Looks did nothing: a mesh made by an older version, rebuilt in place, never got a material, and
    the material step only ran when a mesh was first made). Returns True when the mesh was changed."""
    mat = style_material(object_id, force)
    if mat is None:
        return False
    if len(me.materials) == 1 and me.materials[0] is mat:
        return False
    me.materials.clear()
    me.materials.append(mat)
    return True


def _own_slots(line):
    """A cable's material slots follow its mesh (a slot linked to the OBJECT kept a copied cable's own material over
    ours). Returns True when a slot was changed."""
    changed = False
    for slot in line.material_slots:
        if slot.link == 'OBJECT':
            slot.link = 'DATA'
            changed = True
    return changed


def fit_shape(line):
    """Give a cable of ours the shared mesh for its length (pipes: the one with a collar every 0.25 m). Other types
    have one mesh for every length. Replaces whatever mesh the cable had (a copy of Base Builder's cable brought its
    connector ends along: round 3, user 2026-12-02)."""
    oid = str(line.get("ObjectID", "")).lstrip("^")
    if oid not in LINE_IDS:
        return
    a, b = line_controls(line)
    length = (_world_pos(a) - _world_pos(b)).length if a is not None and b is not None else None
    me = line_mesh(oid, length)
    changed = False
    if line.data is not me:
        line.data = me
        changed = True
    if _own_slots(line):
        changed = True
    return changed


def refresh_all(objects=None, force=False):
    """Bring every cable of ours in the file up to the current look (user, 2026-12-02: old files kept their old cable
    styles, because a look was only refreshed when a new cable was made): the four materials and the shared shapes are
    rebuilt if an older version made them, and every cable gets the shared shape for its length (a cable copied from
    Base Builder's own brought its connector mesh along; a pipe dragged longer kept its collar count). One pass over
    the objects, nothing kept; safe to run again (a cable already right is left alone). Returns the number of cables
    whose mesh or material changed. `force` (the Update Cable Looks button) applies the four looks and shapes again
    whatever version made them."""
    changed, seen = 0, set()
    for ob in (bpy.data.objects if objects is None else objects):
        oid = str(ob.get("ObjectID", "")).lstrip("^")
        if oid not in LINE_IDS:
            continue
        if oid not in seen:
            seen.add(oid)
            style_material(oid, force)                  # older look version: refreshed in place
            refresh_shape(oid, force)
        if fit_shape(ob):
            changed += 1
        elif ensure_material(ob.data, oid):         # a shape of ours that has lost its material
            changed += 1
    return changed


def refresh_shape(object_id, force=False):
    """Rebuild the shared shape of a cable type if an older version made it (see line_mesh); no-op when there is none.
    `force` rebuilds it whatever the version (and gives it its material)."""
    me = bpy.data.meshes.get("twine_shape_%s" % object_id)
    if me is not None and (force or me.get("zk_shape", 0) < SHAPE_VERSION):
        if force:
            me["zk_shape"] = 0
        line_mesh(object_id)
        ensure_material(me, object_id)


def style_line(line, object_id):
    """Give a cable made from a copy of a cable that has no material (the user's scene had white ones) its type's
    material, on its own mesh copy so the cables it was copied from are left alone."""
    mat = style_material(object_id)
    me = line.data
    if mat is None or me is None or any(m is not None for m in me.materials):
        return
    line.data = me = me.copy()
    me.materials.append(mat)


def unrig(line):
    """Remove a cable's constraints and drivers (Base Builder's remove_constraints)."""
    for c in list(line.constraints):
        line.constraints.remove(c)
    ad = line.animation_data
    if ad is not None:
        for path in {fc.data_path for fc in ad.drivers}:
            line.driver_remove(path, -1)


# ---------------------------------------------------------------- roll (P5)

# A pipe's roll about its own axis: one constant Transform constraint after the TRACK_TO, so the origin, the length
# and both ends stay put and only the Up (Y) and X axes turn. The exporter reads matrix_world, so Up carries the roll.
# Base Builder's rig rebuild removes it; the imported rotation stays on the object, which restore_roll reads back.
ROLL_NAME = "ZK Roll"
ROLL_TOL = 0.5          # degrees: less than this is no roll


def get_roll(line):
    """The cable's roll in degrees (0 when it has none)."""
    c = line.constraints.get(ROLL_NAME)
    return math.degrees(c.to_min_z_rot) if c is not None else 0.0


def set_roll(line, degrees):
    """Give a rigged cable the roll `degrees` (wrapped to -180..180; 0 removes the constraint)."""
    degrees = (degrees + 180.0) % 360.0 - 180.0
    # The TRACK_TO overrides the object's own rotation, but an import leaves its Up there: once a roll is set here,
    # that is dropped, so restore_roll cannot bring an old roll back.
    line.rotation_euler = (0.0, 0.0, 0.0)
    line.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
    c = line.constraints.get(ROLL_NAME)
    if abs(degrees) < 1e-4:
        if c is not None:
            line.constraints.remove(c)
        return 0.0
    if c is None:
        c = line.constraints.new('TRANSFORM')
        c.name = ROLL_NAME
        c.map_from = 'LOCATION'
        c.map_to = 'ROTATION'
        c.mix_mode_rot = 'AFTER'
    c.target = line_controls(line)[0]           # the value is constant; Blender only needs a valid target
    c.to_min_z_rot = c.to_max_z_rot = math.radians(degrees)
    return degrees


def restore_roll(line):
    """Give back the roll an import left on the object itself (Base Builder sets the exported Up and At as the cable's
    rotation, then its rig's TRACK_TO overrides it). Only for a rigged cable without a roll of ours whose own rotation
    is set and points along the cable, so a cable made here (no rotation) is never touched. matrix_world must be up
    to date. Returns the roll applied, or 0."""
    if line.constraints.get(ROLL_NAME) is not None or line_controls(line)[0] is None:
        return 0.0
    if not any(c.type == 'TRACK_TO' for c in line.constraints):
        return 0.0
    own = line.matrix_basis.to_3x3()
    if line.matrix_basis.to_quaternion().angle < 1e-5:
        return 0.0
    now = line.matrix_world.to_3x3()
    axis, own_axis = now.col[2].normalized(), own.col[2].normalized()
    if axis.length < 0.5 or own_axis.dot(axis) < 0.99999:
        return 0.0
    a, b = now.col[1].normalized(), own.col[1].normalized()
    degrees = math.degrees(math.atan2(a.cross(b).dot(axis), a.dot(b)))
    if abs(degrees) < ROLL_TOL:
        return 0.0
    return set_roll(line, degrees)


def rig(line, start, end):
    """Rig `line` between two controls: COPY_LOCATION to `start`, TRACK_TO `end` (Z, up Y), and one driver for the
    Z scale (the distance between the controls). Location, rotation and scale are locked like Base Builder's."""
    roll = get_roll(line)
    unrig(line)
    k = line.constraints.new('COPY_LOCATION')
    k.target = start
    t = line.constraints.new('TRACK_TO')
    t.target = end
    t.track_axis = 'TRACK_Z'
    t.up_axis = 'UP_Y'
    d = line.driver_add("scale", 2).driver
    d.type = 'SCRIPTED'
    v = d.variables.new()
    v.type = 'LOC_DIFF'
    v.name = "scale_z"
    v.targets[0].id = start
    v.targets[0].data_path = "location"
    v.targets[1].id = end
    v.targets[1].data_path = "location"
    d.expression = "scale_z"
    line.lock_location = (True, True, True)
    line.lock_rotation = (True, True, True)
    line.lock_scale = (True, True, True)
    line["start_control"] = start.name
    line["end_control"] = end.name
    start["power_line"] = line.name
    end["power_line"] = line.name
    if roll:
        set_roll(line, roll)
    file_cable(line)
    return line


def thickness(line):
    """A cable's thickness as (X scale, Y scale). Cables stretch along Z (the rig's driver); X and Y are free, and a
    cable-type object is the one part the game lets scale non-uniformly (user, 2026-12-09)."""
    return abs(line.scale[0]), abs(line.scale[1])


def set_thickness(line, value):
    """Set a cable's X and Y scale to `value` (always equal); Z, its length, is never touched."""
    line.scale[0] = line.scale[1] = value


def make_line(scene, object_id, start, end, like=None, name=None, keep_thickness=False):
    """A new cable of `object_id` between two existing controls. `like` is a part to copy (shares its mesh and keeps
    its collections, UserData and ObjectID); without one the mesh is a thin placeholder prism. A new cable is
    normal thickness (X / Y scale 1) even when `like` is thick; `keep_thickness` (a piece cut from a cable:
    Subdivide, Split) keeps it."""
    refresh_shape(object_id)                    # cables copied from an older one share its shape: bring it up to date first
    if like is not None:
        line = like.copy()
        line.animation_data_clear()
        for c in list(line.constraints):
            line.constraints.remove(c)
        line.parent = None
        line.matrix_parent_inverse.identity()
        if not keep_thickness:
            set_thickness(line, 1.0)
        for key in ("start_control", "end_control"):
            if key in line:
                del line[key]
        _link_like(line, like, scene)
        line.name = _free_name(name or object_id)
    else:
        line = bpy.data.objects.new(_free_name(name or object_id), line_mesh(object_id))
        scene.collection.objects.link(line)
    line["ObjectID"] = object_id
    line["Timestamp"] = int(time.time())
    if "UserData" not in line:
        line["UserData"] = 0
    rig(line, start, end)
    fit_shape(line)                             # our own mesh, never the copied cable's (it had connector ends)
    style_line(line, object_id)
    return line


def line_length(line):
    """The drawn length of a cable: its own Z axis in world space."""
    M = line.matrix_world
    return math.sqrt(M[0][2] ** 2 + M[1][2] ** 2 + M[2][2] ** 2)


def exporter_vectors(line):
    """What Base Builder's exporter writes for a cable (Position, Up, At) from matrix_world: the translation of
    Rx(-90) @ M, its Y column, and its Z column plus that column's unit vector. For tests and length readouts."""
    from mathutils import Matrix
    R = Matrix.Rotation(-math.pi / 2, 4, 'X') @ line.matrix_world
    pos = R.translation.copy()
    up = Vector((R[0][1], R[1][1], R[2][1]))
    z = Vector((R[0][2], R[1][2], R[2][2]))
    at = z + (z.normalized() if z.length > MIN_LENGTH else Vector((0, 0, 0)))
    return pos, up, at


# ---------------------------------------------------------------- Connect / Disconnect / Subdivide

def connect(scene, object_id, start_point, end_point, like=None, start=None, end=None):
    """Make a cable between two world points (or two given controls). Returns (line, start, end)."""
    start = start or new_control(scene, "%s_START" % object_id, start_point)
    end = end or new_control(scene, "%s_END" % object_id, end_point)
    line = make_line(scene, object_id, start, end, like=like)
    start.name = _free_name(line.name + "_START") if start.name.startswith(object_id + "_START") else start.name
    end.name = _free_name(line.name + "_END") if end.name.startswith(object_id + "_END") else end.name
    rig(line, start, end)                       # control renames changed no names the props hold, but re-tag
    return line, start, end


def segment_count(length, max_len):
    """How many cables a run of `length` needs so none is longer than `max_len` (0 or less = one cable)."""
    if not max_len or max_len <= 0 or length <= max_len + 1e-9:
        return 1
    return int(math.ceil(length / max_len - 1e-9))


def connect_segments(scene, object_id, p0, p1, max_len=0.0, like=None, start=None, end=None):
    """A run of cables between two world points, none longer than `max_len` (0 = one cable), in equal pieces that
    share their joining controls. `start` / `end` are optional existing controls for the two ends. Returns
    (lines, controls) with the controls in order, ends included."""
    p0, p1 = Vector(p0), Vector(p1)
    n = segment_count((p1 - p0).length, max_len)
    lines, ctrls, prev = [], [], start
    for i in range(n):
        a, b = p0.lerp(p1, i / n), p0.lerp(p1, (i + 1) / n)
        line, s, e = connect(scene, object_id, a, b, like=like, start=prev, end=end if i == n - 1 else None)
        if not ctrls:
            ctrls.append(s)
        ctrls.append(e)
        lines.append(line)
        prev = e
    return lines, ctrls


def _world_pos(ob):
    """World position of a control. A free control's own location is exact even before a depsgraph update (its
    matrix_world can be stale right after it was made); a parented or constrained one needs matrix_world."""
    if ob.parent is None and not ob.constraints:
        return Vector(ob.location)
    return ob.matrix_world.translation.copy()


def divide(scene, line):
    """Base Builder's Subdivide: a control at the midpoint and a second cable; returns (new_cable, mid_control)."""
    a, b = line_controls(line)
    if a is None:
        raise ValueError("%s has no controls" % line.name)
    mid = new_control(scene, line.name + "_MID", _world_pos(a).lerp(_world_pos(b), 0.5), like=a)
    rig(line, a, mid)                           # Base Builder's order: the new cable ends up as the middle control's power_line
    new = make_line(scene, str(line["ObjectID"]), mid, b, like=line, name=line.name, keep_thickness=True)
    set_roll(new, get_roll(line))
    fit_shape(line)                             # the first half is shorter now
    return new, mid


def split(scene, line):
    """Base Builder's Split: two controls at 0.4 and 0.6 and a second cable between them and the end; returns
    (new_cable, mid_a, mid_b)."""
    a, b = line_controls(line)
    if a is None:
        raise ValueError("%s has no controls" % line.name)
    pa, pb = _world_pos(a), _world_pos(b)
    m1 = new_control(scene, line.name + "_MID_A", pa.lerp(pb, 0.4), like=a)
    m2 = new_control(scene, line.name + "_MID_B", pa.lerp(pb, 0.6), like=a)
    rig(line, a, m1)
    new = make_line(scene, str(line["ObjectID"]), m2, b, like=line, name=line.name, keep_thickness=True)
    set_roll(new, get_roll(line))
    fit_shape(line)
    return new, m1, m2


def disconnect(line):
    """Free both ends of a cable from their devices (controls stay where they are)."""
    a, b = line_controls(line)
    for c in (a, b):
        if c is not None:
            free_control(c)
    return a, b


# ---------------------------------------------------------------- socket data

_SOCKET_CACHE = {}


def socket_path():
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, SOCKET_FILE)
    return path if os.path.exists(path) else None


def load_sockets(path=None):
    """The socket document (cached by file and mtime), or None when the file is missing."""
    path = path or socket_path()
    if not path or not os.path.exists(path):
        return None
    key = (path, os.path.getmtime(path))
    if key not in _SOCKET_CACHE:
        _SOCKET_CACHE.clear()
        with open(path) as fh:
            _SOCKET_CACHE[key] = json.load(fh)
    return _SOCKET_CACHE[key]


def sockets_for(doc, object_id, types=None):
    """Sockets of one placed object in object space: one game variant gives its sockets; several variants (garage
    doors) give only the sockets every variant has (same type and position to 0.1 mm), so a socket is never offered
    where the placed door may not have one. `types` filters ("power", "teleport", "bytebeat", "pipe")."""
    o = (doc or {}).get("objects", {}).get(object_id)
    if not o:
        return []
    variants = list(o["variants"].values())
    if not variants:
        return []

    def key(r):
        return (r["type"], tuple(round(x, 4) for x in r["p"]))

    keep = set.intersection(*[{key(r) for r in v} for v in variants])
    out = [r for r in variants[0] if key(r) in keep]
    return [r for r in out if types is None or r["type"] in types]
