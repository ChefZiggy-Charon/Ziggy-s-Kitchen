"""Sous Chefs: movable scale reference figures (seated or standing), one per race.

The figures are the game's own player character models (the race's default parts, posed with
the game's sit and idle animations), reduced to about 7,200 triangles each and stored in the
data file sous_chefs_figures.npz next to this module, so nothing has to be extracted from the
game on the user's machine. Since 0.12.9 they carry the game's color and normal textures (WebP
files in sous_chefs_textures.pack, a zip archive next to this module; Blender can't read images in a zip, so
the first figure added unpacks them once into the extension's user folder, and again only when
the archive changes): one material per texture pair, the race's flat color in the Solid view. If the data file is missing, plain figures built in code from boxes and
ellipsoids are used, sized to the same measured extents; missing texture files fall back to the
race color. Either way they are never game parts: no ObjectID,
hidden from renders, tagged so exporters and Ziggy's Kitchen's own tools skip them.

A heads-up picker tray (chefs_tray.py, user 2026-12-01) adds, swaps and drops figures in the
viewport; the panel keeps the race list, pose and Add (and Swap Selected) as the exact controls.

Overhead: no app handler. A mesh is built the first time
its race and pose are added and then shared by every reference of that race and pose
(instances). The Asset Browser library ships ready-made (sous_chefs_assets.blend): a one-shot
setup action in the panel copies it to the user folder, unpacks the textures and adds the library
entry. Removing the entry or disabling the add-on leaves the copied files in place. Nothing repeats
unless the user runs setup again.
The picker tray's draw handlers and key-map items exist only while the panel is open (chefs_tray.py).

Cockpit pilot (P2, user 2026-12-01): Seat Pilot puts a seated figure on the first cockpit. An empty at the
cockpit's origin parents the cockpit and the figure; the figure follows the seat point and never scales.
Constraints only (no driver, handler or timer); see "Cockpit pilot" below. Heads-up (user, 2026-12-01: mockups
B + D): a pilot card beside the first cockpit while it, its rig or its pilot is selected, and dragging a seated
figure from the tray onto the first cockpit seats it (chefs_tray.py).

Asset shelf (user, 2026-12-01, mockup A): a Blender asset shelf (VIEW3D_AST_zk_sous_chefs) along the
bottom of the 3D view lists the 14 figures from the shipped library; drag one into the scene
(Blender's own asset drop). Hidden by default; the panel's Show / Hide Asset Shelf button toggles
the 3D view's asset shelf region. Blender draws it: our cost is its poll (one mode compare, when
Blender refreshes the area) and asset_poll (two comparisons per asset, when the shelf rebuilds
its list), nothing while it is hidden or the mode is not Object.
"""
import os

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, PointerProperty, StringProperty

KEY = "sous_chefs"
TITLE = "Sous Chefs"
ICON = 'OUTLINER_OB_ARMATURE'

TAG = "zk_sous_chef"                       # custom property on every reference
COLLECTION = "ZK Character References"
SEATED, STANDING = 'SEATED', 'STANDING'
LIBRARY_NAME = "Ziggy's Kitchen"            # asset library entry in the preferences
ASSET_FILE = "sous_chefs.blend"             # the library file, in library_dir()
SHIPPED_ASSET_FILE = "sous_chefs_assets.blend"  # built at release (zk_tools/sous_chef_figures/build_asset_file.py), next to this module
_ASSET_STAMP = "sous_chefs.blend.stamp"     # which shipped file the library copy came from
CATALOG_FILE = "blender_assets.cats.txt"
CATALOGS = {                                 # pose -> (catalog UUID, path); fixed so they never change
    'SEATED': ("6f1d0c52-8a3b-4c6e-9d1a-5b2e7f40a101", "Sous Chefs/Seated"),
    'STANDING': ("6f1d0c52-8a3b-4c6e-9d1a-5b2e7f40a102", "Sous Chefs/Standing"),
}

# id, label, color, standing (x, y, z) m, seated (x, y, z) m, build tweaks.
# Extents are the measured bounds of the game's player characters (width, depth, height).
RACES = (
    ('ANOMALY', "Anomaly", (0.22, 0.43, 0.60), (0.818, 0.726, 1.986), (0.696, 1.027, 1.585), {}),
    ('GEK', "Gek", (0.45, 0.57, 0.23), (0.795, 0.914, 1.446), (0.655, 0.903, 1.250), {"head": 1.35, "legs": 0.8}),
    ('KORVAX', "Korvax", (0.80, 0.62, 0.20), (0.808, 0.770, 1.960), (0.694, 1.038, 1.567), {"head": 0.9}),
    ('VYKEEN', "Vy'keen", (0.62, 0.25, 0.18), (0.889, 1.001, 2.066), (0.784, 1.142, 1.643), {"torso": 1.15}),
    ('TRAVELLER', "Traveller", (0.55, 0.55, 0.58), (0.794, 0.737, 1.952), (0.686, 1.033, 1.548), {}),
    ('AUTOPHAGE', "Autophage", (0.45, 0.30, 0.52), (0.834, 0.916, 1.954), (0.746, 1.071, 1.563), {"torso": 1.1}),
    ('ARMOURED', "Armoured Anomaly", (0.30, 0.38, 0.50), (0.896, 0.772, 1.979), (0.860, 1.114, 1.611),
     {"torso": 1.2, "arms": 1.2}),
)
RACE_BY_ID = {r[0]: r for r in RACES}
POSES = ((SEATED, "Seated", ""), (STANDING, "Standing", ""))


# ---------------------------------------------------------------------------
# Figures from the bundled data file (the game's player character models, reduced)
# ---------------------------------------------------------------------------

FIGURES_FILE = "sous_chefs_figures.npz"     # next to this module; made by zk_tools/build_sous_chef_figures.py
TARGET_TRIANGLES = 7200                      # what the data file was reduced to (about, per figure)
TEXTURE_ARCHIVE = "sous_chefs_textures.pack" # a zip archive next to this module: <name>.webp color, <name>_normal.webp normal
TEXTURE_DIR = "textures"                     # unpacked into library_dir()/textures, so the asset file finds them at //textures
_MARKER = "unpacked_from.txt"
DATA_VERSION = 3                             # 3 = + backpack and extras (0.12.12); 2 = UVs and textured materials (0.12.9); 1 = untextured (0.12.8)
_figure_cache = {}


def _local(collection, name):
    """The datablock of this name that belongs to this file, or None. Data LINKED from another file
    (a figure dragged in from an asset library with Link, 0.12.9 bug) has the same name but can't be
    renamed, changed or added to, so it is never reused or replaced."""
    return collection.get((name, None))


def figures_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), FIGURES_FILE)


def load_figures():
    """The figure arrays by key ("<RACE>_<POSE>_v" vertices, "_f" triangles), read once.
    An empty dict when the data file is missing or unreadable."""
    if "data" not in _figure_cache:
        data = {}
        try:
            import numpy as np
            with np.load(figures_path()) as z:
                for key in z.files:
                    data[key] = z[key]
        except Exception:
            data = {}
        _figure_cache["data"] = data
    return _figure_cache["data"]


def have_figures():
    return bool(load_figures())


def forget_figures():
    _figure_cache.clear()


def texture_archive():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), TEXTURE_ARCHIVE)


def textures_dir():
    """Where the texture files are unpacked: a "textures" folder inside the asset library folder, so the
    asset file (written with relative paths) finds them at //textures/<file> wherever the folder is."""
    folder = os.path.join(library_dir(), TEXTURE_DIR)
    os.makedirs(folder, exist_ok=True)
    return folder


def _archive_stamp(zf, size):
    """Size + every member's name and CRC: changes whenever the archive's contents change."""
    import zlib
    text = ";".join(f"{i.filename}:{i.CRC}" for i in zf.infolist())
    return f"{size}:{zlib.crc32(text.encode())}"


def ensure_textures():
    """Unpack the texture archive when it hasn't been, or has changed since. Returns the folder,
    or None when there is no archive or it can't be unpacked. Runs only when a figure is built."""
    if "textures" in _figure_cache:
        return _figure_cache["textures"]
    folder = None
    path = texture_archive()
    if os.path.isfile(path):
        import zipfile
        try:
            target = textures_dir()
            marker = os.path.join(target, _MARKER)
            with zipfile.ZipFile(path) as zf:
                stamp = _archive_stamp(zf, os.path.getsize(path))
                old = ""
                if os.path.isfile(marker):
                    with open(marker, encoding="utf-8") as f:
                        old = f.read().strip()
                if old != stamp:
                    for info in zf.infolist():
                        name = os.path.basename(info.filename)
                        if not name or info.is_dir():
                            continue
                        with zf.open(info) as src, open(os.path.join(target, name), "wb") as dst:
                            dst.write(src.read())
                    with open(marker, "w", encoding="utf-8") as f:
                        f.write(stamp)
            folder = target
        except Exception:
            folder = None
    _figure_cache["textures"] = folder
    return folder


def have_textures():
    """True when the data file has UVs and the texture archive ships with the add-on."""
    return any(k.endswith("_uv") for k in load_figures()) and os.path.isfile(texture_archive())


def data_version(mesh):
    """What a data-file mesh was built with: DATA_VERSION for textured, 1 for the 0.12.8 meshes, 0 otherwise."""
    if mesh.get("zk_source") != "data":
        return 0
    return int(mesh.get("zk_data", 1))


def _image(file_name, non_color):
    """The texture file as an image, loaded once per file; None when the file is missing."""
    folder = ensure_textures()
    if folder is None:
        return None
    path = os.path.join(folder, file_name)
    if not os.path.isfile(path):
        return None
    try:
        img = bpy.data.images.load(path, check_existing=True)
    except RuntimeError:
        return None
    if non_color:
        img.colorspace_settings.name = 'Non-Color'
    return img


def texture_material(race_id, key):
    """Material for one texture pair ("<color file>|<normal file>") of one race. The Solid view shows
    the race's flat color (diffuse_color); Material Preview and renders show the game textures."""
    color_file, _sep, normal_file = key.partition("|")
    stem = (color_file or normal_file or "plain").rsplit(".", 1)[0]
    name = f"ZK Chef {race_id.title()} {stem}"
    mat = _local(bpy.data.materials, name)
    if mat is not None:
        return mat
    color = RACE_BY_ID[race_id][2]
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1.0)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        return mat
    bsdf.inputs["Roughness"].default_value = 0.6
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    img = _image(color_file, False) if color_file else None
    if img is not None:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        tex.location = (-420, 260)
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    img = _image(normal_file, True) if normal_file else None
    if img is not None:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        tex.location = (-620, -160)
        nmap = nt.nodes.new("ShaderNodeNormalMap")
        nmap.location = (-300, -160)
        nt.links.new(tex.outputs["Color"], nmap.inputs["Color"])
        nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def build_data_mesh(race_id, pose, name):
    """The data-file figure for (race, pose) as a new smooth-shaded mesh, or None when the
    data file has none. Feet are on z = 0; the horizontal origin is the game's."""
    data = load_figures()
    verts = data.get(f"{race_id}_{pose}_v")
    tris = data.get(f"{race_id}_{pose}_f")
    if verts is None or tris is None:
        return None
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts.astype(float).tolist(), [], tris.astype(int).tolist())
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    uv = data.get(f"{race_id}_{pose}_uv")
    slots = data.get(f"{race_id}_{pose}_m")
    keys = data.get(f"{race_id}_{pose}_mats")
    textured = (uv is not None and slots is not None and keys is not None
                and len(uv) == 3 * len(tris) and len(slots) == len(tris))
    if textured:
        layer = mesh.uv_layers.new(name="UVMap")
        # from_pydata keeps the triangles' corner order, so loop i is corner i of the data
        layer.data.foreach_set("uv", uv.astype(float).ravel().tolist())
        for key in keys:
            mesh.materials.append(texture_material(race_id, str(key)))
        mesh.polygons.foreach_set("material_index", slots.astype(int).tolist())
    else:
        mesh.materials.append(material_for(race_id))
    mesh.update()
    mesh["zk_source"] = "data"
    mesh["zk_data"] = DATA_VERSION if textured else 1
    if textured:
        joined, had = _with_extras(mesh, race_id, pose)          # the backpack and the race's other parts
        if had:
            bpy.data.meshes.remove(mesh)
            joined.name = name
            mesh = joined
        else:
            bpy.data.meshes.remove(joined)
    return mesh


# ---------------------------------------------------------------------------
# Figure geometry (template in metres, facing -Y, then fitted to the extents)
# ---------------------------------------------------------------------------

def _box(bm, center, size, smooth=False):
    cx, cy, cz = center
    sx, sy, sz = (s / 2 for s in size)
    verts = [bm.verts.new((cx + dx * sx, cy + dy * sy, cz + dz * sz))
             for dx in (-1, 1) for dy in (-1, 1) for dz in (-1, 1)]
    for quad in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
        bm.faces.new([verts[i] for i in quad])


def _rbox(bm, center, size, r=0.02, seg=2):
    """A box with rounded (beveled) edges, flat shaded."""
    res = bmesh.ops.create_cube(bm, size=1.0)
    verts = res["verts"]
    for v in verts:
        v.co = (center[0] + v.co.x * size[0], center[1] + v.co.y * size[1], center[2] + v.co.z * size[2])
    edges = list({e for v in verts for e in v.link_edges})
    bmesh.ops.bevel(bm, geom=edges, offset=r, offset_type='OFFSET', segments=seg, profile=0.5, affect='EDGES')


def _ellip(bm, center, radii, u=10, v=6):
    """An ellipsoid (limbs, joints, tanks, head), smooth shaded."""
    res = bmesh.ops.create_uvsphere(bm, u_segments=u, v_segments=v, radius=1.0)
    for vert in res["verts"]:
        vert.co = (center[0] + vert.co.x * radii[0], center[1] + vert.co.y * radii[1],
                   center[2] + vert.co.z * radii[2])
        for f in vert.link_faces:
            f.smooth = True


def _limb(bm, p0, p1, r, u=10, v=5, stretch=1.2):
    """A smooth capsule-like limb segment from p0 to p1 (overlaps its neighbours so joints close)."""
    from mathutils import Vector
    a, b = Vector(p0), Vector(p1)
    d = b - a
    length = d.length
    rot = d.to_track_quat('Z', 'Y').to_matrix()
    mid = (a + b) / 2
    res = bmesh.ops.create_uvsphere(bm, u_segments=u, v_segments=v, radius=1.0)
    for vert in res["verts"]:
        local = Vector((vert.co.x * r, vert.co.y * r, vert.co.z * length / 2 * stretch))
        vert.co = mid + rot @ local
        for f in vert.link_faces:
            f.smooth = True


def _hand(bm, x, y, z, forward):
    """Glove: palm, four fingers and a thumb. forward: fingers point along -Y, else down (-Z)."""
    side = 1 if x > 0 else -1
    if forward:
        _rbox(bm, (x, y, z), (0.09, 0.08, 0.07), 0.015, 2)
        for i in range(4):
            _box(bm, (x + (i - 1.5) * 0.02, y - 0.075, z), (0.017, 0.07, 0.02))
        _box(bm, (x + side * 0.055, y - 0.03, z - 0.01), (0.02, 0.05, 0.02))
    else:
        _rbox(bm, (x, y, z), (0.09, 0.07, 0.08), 0.015, 2)
        for i in range(4):
            _box(bm, (x + (i - 1.5) * 0.02, y, z - 0.075), (0.017, 0.02, 0.07))
        _box(bm, (x + side * 0.055, y - 0.015, z - 0.03), (0.02, 0.02, 0.05))


def _upper_body(bm, zt, torso, tk, ak, hk, forward_arms, ty):
    """Torso, pack, collar, shoulders, arms, gloves, helmet and visor; zt = bottom of the torso."""
    _rbox(bm, (0.0, ty, zt + torso / 2), (0.46 * tk, 0.30 * tk, torso), 0.07, 3)             # torso
    top = zt + torso
    _rbox(bm, (0.0, ty - 0.15 * tk, top - 0.20), (0.32, 0.05, 0.24), 0.02, 2)                # chest plate
    _rbox(bm, (0.0, ty + 0.20, top - 0.24), (0.36, 0.16, 0.44), 0.05, 3)                     # backpack
    for sx in (-1, 1):
        _ellip(bm, (sx * 0.10, ty + 0.31, top - 0.28), (0.055, 0.055, 0.19), 10, 6)          # pack tanks
    _ellip(bm, (0.0, ty - 0.01, top + 0.03), (0.105, 0.105, 0.06), 10, 5)                   # collar
    sh = 0.23 * tk + 0.075
    for sx in (-1, 1):
        ax = sx * sh
        _ellip(bm, (ax, ty, top - 0.06), (0.095, 0.095, 0.085), 10, 6)                      # shoulders
        _rbox(bm, (ax * 1.06, ty, top - 0.005), (0.13, 0.18, 0.04), 0.015, 2)               # shoulder pads
        if forward_arms:
            elbow = (ax, ty - 0.05, top - 0.34 * ak)
            wrist = (ax * 0.92, ty - 0.05 - 0.31 * ak, top - 0.30 * ak)
            _limb(bm, (ax, ty, top - 0.06), elbow, 0.062)                                    # upper arm
            _ellip(bm, elbow, (0.065, 0.065, 0.06), 8, 4)                                    # elbow
            _limb(bm, elbow, wrist, 0.055)                                                   # forearm
            _hand(bm, wrist[0], wrist[1] - 0.05, wrist[2], True)
        else:
            elbow = (ax, ty, top - 0.36 * ak)
            wrist = (ax, ty - 0.02, top - 0.64 * ak)
            _limb(bm, (ax, ty, top - 0.06), elbow, 0.062)
            _ellip(bm, elbow, (0.065, 0.065, 0.06), 8, 4)
            _limb(bm, elbow, wrist, 0.055)
            _hand(bm, wrist[0], wrist[1], wrist[2] - 0.04, False)
    hz = top + 0.13 * hk
    _ellip(bm, (0.0, ty - 0.01, hz), (0.125 * hk, 0.13 * hk, 0.13 * hk), 14, 9)             # helmet
    _ellip(bm, (0.0, ty - 0.01 - 0.085 * hk, hz + 0.005), (0.095 * hk, 0.065 * hk, 0.06 * hk), 10, 6)   # visor


def _template(pose, tweak):
    """Template mesh parts for one pose. Returns a bmesh; the caller frees it."""
    head_k = tweak.get("head", 1.0)
    torso_k = tweak.get("torso", 1.0)
    leg_k = tweak.get("legs", 1.0)
    arm_k = tweak.get("arms", 1.0)
    bm = bmesh.new()
    if pose == STANDING:
        leg = 0.85 * leg_k
        z0 = 0.10 + leg
        for sx in (-1, 1):
            x = sx * 0.11
            _rbox(bm, (x, -0.04, 0.06), (0.17, 0.32, 0.12), 0.03, 2)                         # boots
            _limb(bm, (x, 0.0, 0.14), (x, 0.0, 0.10 + leg * 0.5), 0.075)                     # shins
            _ellip(bm, (x, 0.0, 0.10 + leg * 0.5), (0.085, 0.085, 0.075), 8, 4)              # knees
            _rbox(bm, (x, -0.085, 0.10 + leg * 0.5), (0.13, 0.05, 0.11), 0.015, 2)           # knee pads
            _limb(bm, (x, 0.0, 0.10 + leg * 0.5), (x, 0.0, z0 + 0.02), 0.095)                # thighs
        _rbox(bm, (0.0, 0.0, z0 + 0.05), (0.38, 0.24, 0.13), 0.035, 3)                       # pelvis
        _rbox(bm, (0.0, 0.0, z0 + 0.12), (0.42, 0.29, 0.04), 0.015, 2)                       # belt
        for sx in (-1, 1):
            _rbox(bm, (sx * 0.21, 0.0, z0 + 0.09), (0.06, 0.10, 0.10), 0.015, 2)             # pouches
        _upper_body(bm, z0 + 0.13, 0.54 * torso_k, torso_k, arm_k, head_k, False, 0.0)
    else:
        seat = 0.42
        for sx in (-1, 1):
            x = sx * 0.11
            hip = (x, 0.0, seat + 0.10)
            knee = (x, -0.44, seat + 0.10)
            ankle = (x, -0.47, 0.14)
            _limb(bm, hip, knee, 0.095)                                                      # thighs, forward
            _ellip(bm, knee, (0.085, 0.085, 0.085), 8, 4)                                    # knees
            _rbox(bm, (x, -0.47, seat + 0.17), (0.13, 0.11, 0.05), 0.015, 2)                 # knee pads
            _limb(bm, knee, ankle, 0.075)                                                    # shins
            _rbox(bm, (x, -0.51, 0.06), (0.17, 0.32, 0.12), 0.03, 2)                         # boots
        _rbox(bm, (0.0, 0.0, seat + 0.07), (0.38, 0.32, 0.15), 0.035, 3)                     # hips
        _rbox(bm, (0.0, 0.0, seat + 0.16), (0.42, 0.34, 0.04), 0.015, 2)                     # belt
        for sx in (-1, 1):
            _rbox(bm, (sx * 0.21, 0.0, seat + 0.12), (0.06, 0.10, 0.10), 0.015, 2)           # pouches
        _upper_body(bm, seat + 0.14, 0.50 * torso_k, torso_k, arm_k, head_k, True, 0.02)
    return bm


def build_simple_mesh(race_id, pose, name):
    """A new mesh for (race, pose): template fitted to the measured extents,
    x and y centered, lowest point on z = 0, flat shaded."""
    _id, _label, color, stand, seat, tweak = RACE_BY_ID[race_id]
    target = stand if pose == STANDING else seat
    bm = _template(pose, tweak)
    lo = [min(v.co[i] for v in bm.verts) for i in range(3)]
    hi = [max(v.co[i] for v in bm.verts) for i in range(3)]
    for v in bm.verts:
        v.co = [(v.co[i] - (lo[i] + hi[i]) / 2 if i < 2 else v.co[i] - lo[2]) * target[i] / (hi[i] - lo[i])
                for i in range(3)]
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(material_for(race_id))
    mesh["zk_source"] = "simple"
    return mesh


def build_mesh(race_id, pose, name):
    """The data-file figure when there is one, else the simple built-in figure."""
    return build_data_mesh(race_id, pose, name) or build_simple_mesh(race_id, pose, name)


def material_for(race_id):
    name = f"ZK Chef {race_id.title()}"
    mat = _local(bpy.data.materials, name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        color = RACE_BY_ID[race_id][2]
        mat.diffuse_color = (*color, 1.0)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = (*color, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.8
    return mat


def mesh_name(race_id, pose):
    return f"ZK Chef {race_id.title()} {pose.title()}"


def _outdated(mesh):
    """An older figure the data file can replace: a simple one, or an untextured game model."""
    if not have_figures():
        return False
    if mesh.get("zk_source") != "data":
        return True
    return have_textures() and data_version(mesh) < DATA_VERSION


def shared_mesh(race_id, pose):
    """The one mesh every reference of this race and pose uses (built on first use). An older
    figure of this race and pose is replaced, and the references already in the file switch to
    the new one (they share the mesh), keeping their place, name and tags."""
    name = mesh_name(race_id, pose)
    mesh = _local(bpy.data.meshes, name)
    if mesh is not None and _outdated(mesh):
        old = mesh
        old.name = name + " (old)"
        mesh = build_mesh(race_id, pose, name)
        if old.users:
            old.user_remap(mesh)
        bpy.data.meshes.remove(old)
    if mesh is None:
        mesh = build_mesh(race_id, pose, name)
    elif not mesh.materials:
        mesh.materials.append(material_for(race_id))
    return mesh


# ---------------------------------------------------------------------------
# References in the scene
# ---------------------------------------------------------------------------

def is_reference(obj):
    return obj is not None and TAG in obj


def references(scene):
    return [o for o in scene.objects if TAG in o]


def _collection(scene):
    coll = _local(bpy.data.collections, COLLECTION)
    if coll is None:
        coll = bpy.data.collections.new(COLLECTION)
    if coll.name not in scene.collection.children:
        scene.collection.children.link(coll)
    return coll


def tag_reference(obj, race_id, pose):
    obj[TAG] = f"{race_id}_{pose}"
    obj["excluded_from_nms_export"] = True      # tags both Base Builders and our tools skip
    obj["reference_only"] = True
    obj.hide_render = True


def reference_name(race_id, pose):
    return f"Sous Chef {RACE_BY_ID[race_id][1]} {pose.title()}"


def swap_references(objs, race_id, pose):
    """Turn these Sous Chefs into race_id / pose where they stand: same place, rotation, scale,
    collections and selection; the shared mesh, tags and (default) name change. Figures linked from
    another file can't change and are skipped. Returns the objects changed."""
    mesh = shared_mesh(race_id, pose)
    done = []
    for obj in objs:
        if not is_reference(obj) or obj.library is not None:
            continue
        if PILOT_TAG in obj:                 # the cockpit pilot stays seated, in its turned mesh
            pm = pilot_mesh(race_id)
            if obj.data is not pm:
                obj.data = pm
            tag_reference(obj, race_id, SEATED)
            obj.name = f"{RACE_BY_ID[race_id][1]} Pilot"
            if obj.parent is not None and RIG_TAG in obj.parent:
                obj.parent[RIG_FIGURE] = obj.name
            pilot_rev[0] += 1
            done.append(obj)
            continue
        if obj.data is not mesh:
            obj.data = mesh
        tag_reference(obj, race_id, pose)
        if obj.name.startswith("Sous Chef "):
            obj.name = reference_name(race_id, pose)
        done.append(obj)
    return done


def add_reference(context, race_id, pose):
    """Add one reference at the 3D cursor (feet on the cursor), selected and active."""
    scene = context.scene
    obj = bpy.data.objects.new(reference_name(race_id, pose), shared_mesh(race_id, pose))
    obj.location = scene.cursor.location
    tag_reference(obj, race_id, pose)
    _collection(scene).objects.link(obj)
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


# ---------------------------------------------------------------------------
# Asset Browser library (written on request, never in the background)
# ---------------------------------------------------------------------------

PREVIEW_SIZE = 256


TEXTURE_SAMPLE = 256                         # longest side of a texture copy used for the previews


def _material_texture(mat):
    """A small numpy copy (rows bottom first, RGB) of the material's color image, or None."""
    import numpy as np
    if mat is None or not mat.use_nodes or mat.node_tree is None:
        return None
    for node in mat.node_tree.nodes:
        if node.type == 'TEX_IMAGE' and node.image is not None and node.image.colorspace_settings.name != 'Non-Color':
            img = node.image
            w, h = img.size
            if w == 0 or h == 0:
                return None
            px = np.empty(w * h * 4, dtype=np.float32)
            img.pixels.foreach_get(px)
            px = px.reshape(h, w, 4)[:, :, :3]
            step = max(1, max(w, h) // TEXTURE_SAMPLE)
            return np.ascontiguousarray(px[::step, ::step])
    return None


def preview_pixels(mesh, color, size=PREVIEW_SIZE, yaw_deg=None):
    """A small software render of the figure (3/4 view, transparent background) as a flat RGBA float
    list, bottom row first. Textured figures show their color textures, others the race color.
    Needs no GPU, so it works in any Blender session."""
    import math

    import numpy as np
    n = len(mesh.vertices)
    co = np.empty(n * 3, dtype=np.float64)
    mesh.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    mesh.calc_loop_triangles()
    nt = len(mesh.loop_triangles)
    tri = np.empty(nt * 3, dtype=np.int64)
    mesh.loop_triangles.foreach_get("vertices", tri)
    tri = tri.reshape(-1, 3)
    # the data-file figures face +Y, the built-in ones -Y
    if yaw_deg is None:
        yaw_deg = 215.0 if mesh.get("zk_source") == "data" else 35.0
    yaw, pitch = math.radians(yaw_deg), math.radians(12.0)
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    x1 = co[:, 0] * cy + co[:, 1] * sy                       # turn about Z
    y1 = -co[:, 0] * sy + co[:, 1] * cy
    z1 = co[:, 2]
    y2 = y1 * cp - z1 * sp                                   # tilt down a little
    z2 = y1 * sp + z1 * cp
    pts = np.stack([x1, y2, z2], axis=1)                    # screen x, depth (-Y is toward the camera), screen y
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    span = max(hi[0] - lo[0], hi[2] - lo[2]) or 1.0
    scale = (size * 0.9) / span
    sx = (pts[:, 0] - (lo[0] + hi[0]) / 2) * scale + size / 2
    sz = (pts[:, 2] - (lo[2] + hi[2]) / 2) * scale + size / 2
    depth = pts[:, 1]
    p0, p1, p2 = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
    nrm = np.cross(p1 - p0, p2 - p0)
    ln = np.linalg.norm(nrm, axis=1)
    ln[ln == 0] = 1.0
    nrm /= ln[:, None]
    light = np.array([-0.4, -0.7, 0.6])
    light /= np.linalg.norm(light)
    shade = 0.35 + 0.65 * np.abs(nrm @ light)                # two-sided, so winding doesn't matter
    vn = np.empty(n * 3, dtype=np.float64)
    mesh.vertex_normals.foreach_get("vector", vn)
    vshade = 0.35 + 0.65 * np.abs(vn.reshape(-1, 3) @ light)
    npoly = len(mesh.polygons)
    smooth_poly = np.empty(npoly, dtype=np.bool_)
    mesh.polygons.foreach_get("use_smooth", smooth_poly)
    tri_poly = np.empty(nt, dtype=np.int64)
    mesh.loop_triangles.foreach_get("polygon_index", tri_poly)
    tri_smooth = smooth_poly[tri_poly]
    zbuf = np.full((size, size), np.inf)
    img = np.zeros((size, size, 4), dtype=np.float32)
    base = np.array(color, dtype=np.float32)
    tex_of_tri = None
    if mesh.uv_layers:
        texs = [_material_texture(m) for m in mesh.materials]
        if any(t is not None for t in texs):
            luv = np.empty(len(mesh.loops) * 2, dtype=np.float64)
            mesh.uv_layers[0].data.foreach_get("uv", luv)
            luv = luv.reshape(-1, 2)
            tl = np.empty(nt * 3, dtype=np.int64)
            mesh.loop_triangles.foreach_get("loops", tl)
            tri_uv = luv[tl].reshape(nt, 3, 2)
            pmat = np.empty(npoly, dtype=np.int64)
            mesh.polygons.foreach_get("material_index", pmat)
            tex_of_tri = pmat[tri_poly]
    for t in range(nt):
        a, b, c = tri[t]
        xs = (sx[a], sx[b], sx[c])
        zs = (sz[a], sz[b], sz[c])
        x0, x1_ = max(int(min(xs)), 0), min(int(max(xs)) + 1, size - 1)
        y0, y1_ = max(int(min(zs)), 0), min(int(max(zs)) + 1, size - 1)
        if x1_ < x0 or y1_ < y0:
            continue
        den = (zs[1] - zs[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (zs[0] - zs[2])
        if abs(den) < 1e-9:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1_ + 1) + 0.5, np.arange(y0, y1_ + 1) + 0.5)
        w0 = ((zs[1] - zs[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - zs[2])) / den
        w1 = ((zs[2] - zs[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - zs[2])) / den
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not inside.any():
            continue
        d = w0 * depth[a] + w1 * depth[b] + w2 * depth[c]
        block = zbuf[y0:y1_ + 1, x0:x1_ + 1]
        win = inside & (d < block)
        if not win.any():
            continue
        block[win] = d[win]
        tex = texs[tex_of_tri[t]] if tex_of_tri is not None and tex_of_tri[t] < len(texs) else None
        if tex is not None:
            ua = tri_uv[t]
            u = (w0[win] * ua[0, 0] + w1[win] * ua[1, 0] + w2[win] * ua[2, 0]) % 1.0
            v = (w0[win] * ua[0, 1] + w1[win] * ua[1, 1] + w2[win] * ua[2, 1]) % 1.0
            th, tw = tex.shape[:2]
            texel = tex[np.minimum((v * th).astype(np.int64), th - 1), np.minimum((u * tw).astype(np.int64), tw - 1)]
            if tri_smooth[t]:
                sh = (w0 * vshade[a] + w1 * vshade[b] + w2 * vshade[c])[win]
            else:
                sh = np.full(int(win.sum()), shade[t])
            img[y0:y1_ + 1, x0:x1_ + 1][win, :3] = np.clip(texel * sh[:, None], 0.0, 1.0)
            img[y0:y1_ + 1, x0:x1_ + 1][win, 3] = 1.0
        elif tri_smooth[t]:
            sh = w0 * vshade[a] + w1 * vshade[b] + w2 * vshade[c]
            col = np.clip(base[None, :] * sh[win][:, None], 0.0, 1.0)
            img[y0:y1_ + 1, x0:x1_ + 1][win, :3] = col
            img[y0:y1_ + 1, x0:x1_ + 1][win, 3] = 1.0
        else:
            col = np.append(np.clip(base * shade[t], 0.0, 1.0), 1.0)
            img[y0:y1_ + 1, x0:x1_ + 1][win] = col
    return img.reshape(-1).tolist()


def set_preview(obj, color, size=PREVIEW_SIZE):
    """Store a software-rendered picture as the object's asset preview."""
    pixels = preview_pixels(obj.data, color, size)
    prev = obj.preview_ensure()
    prev.image_size = (size, size)
    prev.image_pixels_float = pixels
    small = 32
    step = size // small
    import numpy as np
    arr = np.asarray(pixels, dtype=np.float32).reshape(size, size, 4)
    icon = arr.reshape(small, step, small, step, 4).mean(axis=(1, 3))
    prev.icon_size = (small, small)
    prev.icon_pixels_float = icon.reshape(-1).tolist()


def library_dir():
    """Folder that holds the asset file: the extension's user folder, else Blender's user data."""
    try:
        return bpy.utils.extension_path_user(__package__, path="assets", create=True)
    except Exception:
        return bpy.utils.user_resource('DATAFILES', path="ziggys_kitchen_assets", create=True)


def write_asset_library(directory=None, source=None):
    """Write sous_chefs.blend with the 14 figures marked as assets. Returns (path, count).
    source: a text stored on each asset (zk_asset_source) by the release build, to spot a stale shipped file."""
    directory = directory or library_dir()
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, ASSET_FILE)
    objs = set()
    for race_id, label, *_rest in RACES:
        for pose, pose_label, _d in POSES:
            obj = bpy.data.objects.new(f"Sous Chef {label} {pose_label}", shared_mesh(race_id, pose))
            tag_reference(obj, race_id, pose)
            obj.asset_mark()
            set_preview(obj, RACE_BY_ID[race_id][2])
            obj.asset_data.description = f"{label} scale reference, {pose_label.lower()} (reference only, not exported)"
            obj.asset_data.tags.new(label, skip_if_exists=True)
            obj.asset_data.tags.new(pose_label, skip_if_exists=True)
            obj.asset_data.catalog_id = CATALOGS[pose][0]
            if source:
                obj["zk_asset_source"] = source
            objs.add(obj)
    # Relative paths: the images are in directory/textures, so the file keeps working wherever the
    # folder is (the shipped copy is built on another machine). Blender rebases them on append.
    bpy.data.libraries.write(path, objs, fake_user=True, compress=True, path_remap='RELATIVE')
    n = len(objs)
    bpy.data.batch_remove(objs)
    write_catalogs(directory)
    return path, n


def write_catalogs(directory):
    """The catalog file that puts the figures under Sous Chefs / Seated and Sous Chefs / Standing."""
    lines = ["# This is an Asset Catalog Definition file for Blender.", "#",
             "# Written by Ziggy's Kitchen (Sous Chefs).", "", "VERSION 1", ""]
    lines += [f"{uuid}:{cat}:{cat.replace('/', '-')}" for uuid, cat in CATALOGS.values()]
    text = "\n".join(lines) + "\n"
    path = os.path.join(directory, CATALOG_FILE)
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return path
    except OSError:
        pass
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def shipped_asset_file():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), SHIPPED_ASSET_FILE)


def _shipped_stamp(path):
    st = os.stat(path)
    return f"{st.st_size}:{st.st_mtime_ns}"


def install_library(directory=None):
    """Explicitly set up the shipped Asset Browser library: copy its asset file into the library folder
    only when missing or changed, unpack its textures only when needed, write the catalogs, and add the
    "Ziggy's Kitchen" library to preferences once. This is called by the user's setup action, not when
    the add-on is enabled. Returns what it did, for tests and the log."""
    done = {"copied": False, "added": False, "skipped": None}
    src = shipped_asset_file()
    if not os.path.isfile(src):
        done["skipped"] = "no shipped asset file"
        return done
    try:
        directory = directory or library_dir()
        os.makedirs(directory, exist_ok=True)
        dst = os.path.join(directory, ASSET_FILE)
        stamp_path = os.path.join(directory, _ASSET_STAMP)
        want = _shipped_stamp(src)
        have = ""
        if os.path.isfile(stamp_path):
            with open(stamp_path, encoding="utf-8") as f:
                have = f.read().strip()
        if have != want or not os.path.isfile(dst):
            import shutil
            tmp = dst + ".part"
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)
            with open(stamp_path, "w", encoding="utf-8") as f:
                f.write(want)
            done["copied"] = True
        if directory == library_dir():
            ensure_textures()
            _ensure_extra_textures()       # the backpacks' textures live in the extras file, not the archive
        write_catalogs(directory)
        done["added"] = ensure_library(directory)
    except Exception as exc:              # never stop the add-on from loading
        done["skipped"] = f"error: {exc}"
    return done


def _install_library_once():
    install_library()
    return None                           # one-shot timer


def remove_library():
    """Take our entry out of the preferences (on disable / uninstall). Only the entry that points at
    this add-on's own folder; a library the user added by hand elsewhere is left alone."""
    try:
        libs = bpy.context.preferences.filepaths.asset_libraries
        want = os.path.normcase(os.path.normpath(library_dir()))
        for lib in list(libs):
            if os.path.normcase(os.path.normpath(lib.path)) == want:
                libs.remove(lib)
                return True
    except Exception:
        pass
    return False


def ensure_library(directory):
    """Register the folder as an asset library in the preferences, once. Returns True if added."""
    libs = bpy.context.preferences.filepaths.asset_libraries
    want = os.path.normcase(os.path.normpath(directory))
    for lib in libs:
        if os.path.normcase(os.path.normpath(lib.path)) == want:
            return False
    libs.new(name=LIBRARY_NAME, directory=directory)
    return True


# ---------------------------------------------------------------------------
# Settings, operators, panel
# ---------------------------------------------------------------------------

class ZK_PG_sous_chefs(bpy.types.PropertyGroup):
    race: EnumProperty(name="Race", items=[(r[0], r[1], "") for r in RACES], default='ANOMALY')
    pose: EnumProperty(name="Pose", items=POSES, default=SEATED)
    shy: BoolProperty(name="Shy Mode", default=False,
                      description="Fold the picker tray away while the mouse is off it")
    # The Pilot Rig empty's name (a name, not an object pointer: a pointer would keep a deleted empty alive)
    pilot_rig: StringProperty(name="Pilot Rig", default="",
                              description="The empty holding the first cockpit and its pilot")


def settings_of(context):
    return context.scene.ziggys_kitchen.sous_chefs


class ZK_OT_chefs_add(bpy.types.Operator):
    bl_idname = "object.zk_chefs_add"
    bl_label = "Add Sous Chef"
    bl_description = "Add the chosen figure at the 3D cursor"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = settings_of(context)
        add_reference(context, s.race, s.pose)
        return {'FINISHED'}


class ZK_OT_chefs_swap(bpy.types.Operator):
    bl_idname = "object.zk_chefs_swap"
    bl_label = "Swap Selected"
    bl_description = "Turn the selected Sous Chefs into the chosen figure where they stand"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(is_reference(o) and o.library is None for o in context.selected_objects)

    def execute(self, context):
        s = settings_of(context)
        done = swap_references(context.selected_objects, s.race, s.pose)
        self.report({'INFO'}, f"Swapped {len(done)} Sous Chef{'s' if len(done) != 1 else ''}")
        return {'FINISHED'}


class ZK_OT_chefs_library(bpy.types.Operator):
    bl_idname = "object.zk_chefs_library"
    bl_label = "Rebuild Sous Chefs Asset Library"
    bl_description = ("Write the 14 figures to the \"Ziggy's Kitchen\" asset library again. Not normally "
                      "needed: setup copies the shipped library into Blender's user folder")
    bl_options = {'REGISTER'}

    def execute(self, context):
        path, n = write_asset_library()
        added = ensure_library(os.path.dirname(path))
        self.report({'INFO'}, f"{n} figures are in the Asset Browser under \"{LIBRARY_NAME}\"" +
                    (" (library added to the preferences)" if added else ""))
        return {'FINISHED'}


class ZK_OT_chefs_setup_library(bpy.types.Operator):
    bl_idname = "object.zk_chefs_setup_library"
    bl_label = "Set Up Asset Browser Library"
    bl_description = ("Copy the shipped figures and textures to Blender's user folder and add the Asset Library "
                      "preference")
    bl_options = {'REGISTER'}

    def execute(self, context):
        done = install_library()
        if done["skipped"]:
            self.report({'ERROR'}, f"Asset Library setup skipped: {done['skipped']}")
            return {'CANCELLED'}
        self.report({'INFO'}, "Sous Chefs Asset Library is set up in Blender's preferences")
        return {'FINISHED'}


class ZK_OT_chefs_remove_library(bpy.types.Operator):
    bl_idname = "object.zk_chefs_remove_library"
    bl_label = "Remove Asset Library Entry"
    bl_description = "Remove the Blender preference entry; copied library files remain in Blender's user folder"
    bl_options = {'REGISTER'}

    def execute(self, context):
        removed = remove_library()
        self.report({'INFO'}, "Asset Library entry removed; copied files remain" if removed else
                    "No Ziggy's Kitchen Asset Library entry was registered")
        return {'FINISHED'}


SHELF_ID = "VIEW3D_AST_zk_sous_chefs"
_SHELF_CATALOGS = frozenset(c[0] for c in CATALOGS.values())


class VIEW3D_AST_zk_sous_chefs(bpy.types.AssetShelf):
    """The 14 figures along the bottom of the 3D view (Object Mode). Hidden until the panel's button
    shows it. Enabled catalog tabs (Standing / Seated) are kept in the preferences, for every file."""
    bl_space_type = 'VIEW_3D'
    bl_options = {'STORE_ENABLED_CATALOGS_IN_PREFERENCES'}   # no DEFAULT_VISIBLE: hidden by default
    bl_default_preview_size = 64
    filter_object = True

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    @classmethod
    def asset_poll(cls, asset):
        return asset.id_type == 'OBJECT' and asset.metadata.catalog_id in _SHELF_CATALOGS


def shelf_shown(space):
    return bool(getattr(space, "show_region_asset_shelf", False))


class ZK_OT_chefs_shelf(bpy.types.Operator):
    bl_idname = "view3d.zk_chefs_shelf"
    bl_label = "Show / Hide Asset Shelf"
    bl_description = "Show or hide the strip of figures along the bottom of the viewport; drag one into the scene"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        if getattr(context.space_data, "type", "") != 'VIEW_3D':
            return False
        if context.mode != 'OBJECT':
            cls.poll_message_set("The figure shelf works in Object Mode")
            return False
        return True

    def execute(self, context):
        space = context.space_data
        want = not shelf_shown(space)
        try:
            space.show_region_asset_shelf = want
            ok = shelf_shown(space) == want
        except (AttributeError, TypeError):
            ok = False
        if not ok:
            # Blender has not polled the shelf region for this view yet (first use after enabling).
            context.area.tag_redraw()
            self.report({'WARNING'}, "The asset shelf isn't ready in this view yet: click again")
            return {'CANCELLED'}
        context.area.tag_redraw()
        return {'FINISHED'}


def clear_report(context):
    """Nothing to clear: this tool keeps no report."""


def draw(layout, context):
    from . import chefs_tray
    chefs_tray.panel_drawn(context)        # the picker tray is up while this panel is open
    s = settings_of(context)
    col = layout.column(align=True)
    col.prop(s, "race", text="")
    row = col.row(align=True)
    row.prop(s, "pose", expand=True)
    row = layout.row(align=True)
    row.operator(ZK_OT_chefs_add.bl_idname, icon='ADD')
    obj = context.active_object             # active only: a panel draw never walks the selection
    if is_reference(obj) and obj.select_get():
        row.operator(ZK_OT_chefs_swap.bl_idname, icon='FILE_REFRESH')
    draw_pilot(layout, context)
    shown = shelf_shown(context.space_data)
    layout.operator(ZK_OT_chefs_shelf.bl_idname, icon='ASSET_MANAGER',
                    text="Hide Asset Shelf" if shown else "Show Asset Shelf")
    box = layout.box()
    box.label(text="Optional Asset Browser library", icon='ASSET_MANAGER')
    box.label(text="Setup copies the shipped .blend, textures and catalogs to Blender's user folder.")
    row = box.row(align=True)
    row.operator(ZK_OT_chefs_setup_library.bl_idname, icon='IMPORT')
    row.operator(ZK_OT_chefs_remove_library.bl_idname, icon='X')
    box.label(text="Remove deletes the preference entry; copied files remain.")
    if have_figures():
        text = "game models and textures" if have_textures() else "game models"
        layout.label(text=f"Figures: {text}, about 7,200 triangles", icon='CHECKMARK')
    else:
        box = layout.box()
        box.label(text="Simple figures (figure data file missing)", icon='INFO')



# ---------------------------------------------------------------------------
# Cockpit pilot (P2, user 2026-12-01)
# ---------------------------------------------------------------------------
# One seated figure on the FIRST cockpit (lowest Base Builder "order" among the cockpit parts, like BBE
# and the export order). An empty ("Pilot Rig") sits at the cockpit's origin with the cockpit's rotation
# (display type from the preferences, Plain Axes by default; Z up, Y the way the pilot faces: the cockpit's native +Z, the game's "At"); the cockpit and the figure are its children, so moving,
# turning or scaling the empty moves the cockpit and the pilot together. The cockpit is parented the way
# Ctrl+P does (parent inverse), so its own Location / Rotation / Scale fields keep their values and
# deleting the empty leaves it where it is. Its world matrix (what every exporter reads) is unchanged.
# The figure follows the seat, never the scale: a hidden seat marker is a child of the cockpit at the
# game's seat point (so the point moves with the cockpit's scale), and the figure copies the marker's
# location and rotation with a Limit Scale of exactly 1 in world space. No drivers (BBE: 9), no handler,
# no timer: constraints evaluate in C, only while a pilot exists. The figure's mesh is a copy of the
# seated figure turned into the cockpit's (Y-up) frame, with the game's character root on the seat point.

PILOT_TAG = "zk_sous_chef_pilot"           # on the seated figure (it also carries TAG: it is a Sous Chef)
RIG_TAG = "zk_sous_chef_pilot_rig"         # on the empty
SEAT_TAG = "zk_sous_chef_pilot_seat"       # on the hidden seat marker
RIG_COCKPIT = "zk_pilot_cockpit"           # the empty: the cockpit it holds (ID property)
RIG_FIGURE = "zk_pilot_figure"             # the empty: the figure's name (lookup without a scene walk)
RIG_PINV = "zk_pilot_cockpit_pinv"         # the empty: the cockpit's own parent inverse before seating (16 floats)

# The game's PLAYERPOSITION point per cockpit, in the cockpit's own (Y-up) axes, metres at scale 1.
# Values as BBE lists them (B_COK_D checked against the game by BBE); A, E and the C series to confirm in game.
SEATS = {
    "B_COK_A": (0.0, 0.58545, 4.079198),
    "B_COK_B": (0.0, -0.902641, 4.234156),
    "B_COK_D": (0.0, 0.390375, 1.951858),
    "B_COK_E": (0.0, 0.333333, 9.3561768),
}
for _i in range(1, 10):
    SEATS[f"B_COK_C{_i}"] = (0.0, 0.610473, 4.768588)

# Height of the game's character root above the feet in the seated figures (metres; the data file has the
# feet on z = 0). Measured from the sit animation's raw vertices x the figure's height fit (build script).
ROOT_Z = {"ANOMALY": 0.1682, "GEK": 0.1536, "KORVAX": 0.1772, "VYKEEN": 0.2039, "TRAVELLER": 0.1753,
          "AUTOPHAGE": 0.1774, "ARMOURED": 0.1704}
SIMPLE_ROOT_Z = 0.17


pilot_rev = [0]                            # bumped whenever a pilot is seated, swapped or removed (heads-up caches)


EMPTY_TYPES = (('PLAIN_AXES', "Plain Axes", ""), ('ARROWS', "Arrows", ""), ('SINGLE_ARROW', "Single Arrow", ""),
               ('CIRCLE', "Circle", ""), ('CUBE', "Cube", ""), ('SPHERE', "Sphere", ""), ('CONE', "Cone", ""))


def pilot_empty_type():
    """The Pilot Rig's empty display type from the preferences (Plain Axes by default)."""
    try:
        addon = bpy.context.preferences.addons.get(__package__)
        value = getattr(addon.preferences, "chefs_pilot_empty", 'PLAIN_AXES') if addon is not None else 'PLAIN_AXES'
    except Exception:
        value = 'PLAIN_AXES'
    return value if value in {e[0] for e in EMPTY_TYPES} else 'PLAIN_AXES'


def apply_empty_type(value=None):
    """Give every Pilot Rig in the open file the chosen display type (on a preference change only)."""
    value = value or pilot_empty_type()
    n = 0
    for obj in bpy.data.objects:
        if RIG_TAG in obj and obj.type == 'EMPTY' and obj.library is None:
            obj.empty_display_type = value
            n += 1
    return n


def cockpit_id(obj):
    return str(obj.get("ObjectID", "")).lstrip("^") if obj is not None else ""


def is_cockpit(obj):
    return cockpit_id(obj) in SEATS


def first_cockpit(scene):
    """The cockpit the game seats the pilot in: lowest "order" among the cockpit parts. One pass, on a button press."""
    best = None
    for obj in scene.objects:
        if "ObjectID" in obj and cockpit_id(obj) in SEATS:
            if best is None or obj.get("order", 0) < best.get("order", 0):
                best = obj
    return best


def is_pilot(obj):
    return obj is not None and PILOT_TAG in obj


def pilot_turn(source, race_id):
    """Figure axes (Z up) -> the cockpit's axes (Y up), facing the game's way, the character root on 0.
    source: the figure mesh's zk_source ("data" = the game models, else the built-in figures)."""
    import math
    from mathutils import Matrix
    turn = Matrix.Rotation(math.pi, 4, 'Y') @ Matrix.Rotation(-math.pi / 2, 4, 'X')
    if source == "data":
        root = ROOT_Z.get(race_id, SIMPLE_ROOT_Z)
    else:                                          # the built-in figures face -Y, the game models +Y
        turn = turn @ Matrix.Rotation(math.pi, 4, 'Z')
        root = SIMPLE_ROOT_Z
    return turn @ Matrix.Translation((0.0, 0.0, -root))


def _pilot_turn(mesh, race_id):
    return pilot_turn(mesh.get("zk_source"), race_id)


def seat_point(cockpit):
    """The game's seat point of this cockpit, in world space."""
    from mathutils import Vector
    return cockpit.matrix_world @ Vector(SEATS[cockpit_id(cockpit)])


def pilot_world(cockpit, race_id, source="data"):
    """World matrix of a figure mesh (figure axes) seated in this cockpit: where the pilot would be.
    Used for the drag ghost; the real pilot gets the same result through its constraints."""
    from mathutils import Matrix, Vector
    cw = cockpit.matrix_world
    seat = cw @ Vector(SEATS[cockpit_id(cockpit)])
    return Matrix.Translation(seat) @ cw.to_quaternion().to_matrix().to_4x4() @ pilot_turn(source, race_id)


def scale_ok(cockpit):
    sc = cockpit.matrix_world.to_scale()
    return min(sc) > 0 and max(sc) - min(sc) <= max(sc) * 1e-4


def rig_quick(scene):
    """The Pilot Rig by its stored name only (no scene walk): for panel and heads-up draws."""
    name = scene.ziggys_kitchen.sous_chefs.pilot_rig
    rig = scene.objects.get(name) if name else None
    return rig if rig is not None and RIG_TAG in rig else None


def pilot_figure(scene, rig):
    """The rig's figure by its stored name (no walk), or None."""
    if rig is None:
        return None
    fig = scene.objects.get(rig.get(RIG_FIGURE, ""))
    return fig if fig is not None and PILOT_TAG in fig else None


def toggle_pilot_hidden(scene):
    """Hide or show the pilot (the eye). Returns the new hidden state, or None without a pilot."""
    fig = pilot_figure(scene, pilot_rig(scene))
    if fig is None:
        return None
    hidden = not fig.hide_get()
    fig.hide_set(hidden)
    return hidden


# The pilot also carries the backpack (and, for the Autophage, its head tube and skirt) that the plain seated
# figures leave out: people build custom cockpits around it (user, 2026-12-01). Separate data file, made by
# zk_tools/sous_chef_figures/pilot_extras_a.py + _b.py: "<RACE>_<POSE>_v/_f/_uv/_m/_mats" (both poses) in each
# figure's own frame, plus the extra WebP textures as "tex:<file>" (written next to the figure textures once).
PILOT_EXTRAS_FILE = "sous_chefs_pilot_extras.npz"
PILOT_EXTRAS_VERSION = 2


def load_pilot_extras():
    """{key: array} from the pilot extras file (read once), or {} without it."""
    if "pilot_extras" not in _figure_cache:
        data = {}
        try:
            import numpy as np
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), PILOT_EXTRAS_FILE)
            with np.load(path) as z:
                for key in z.files:
                    data[key] = z[key]
        except Exception:
            data = {}
        _figure_cache["pilot_extras"] = data
    return _figure_cache["pilot_extras"]


def _ensure_extra_textures():
    """Write the extras' texture files into the figure texture folder (once; only missing or changed files)."""
    if _figure_cache.get("pilot_tex_done"):
        return
    folder = ensure_textures()
    if folder is not None:
        for key, arr in load_pilot_extras().items():
            if not key.startswith("tex:"):
                continue
            path = os.path.join(folder, key[4:])
            try:
                if not os.path.isfile(path) or os.path.getsize(path) != arr.nbytes:
                    with open(path, "wb") as f:
                        f.write(arr.tobytes())
            except OSError:
                pass
    _figure_cache["pilot_tex_done"] = True


EXTRAS_PLAIN = (0.30, 0.28, 0.25)          # extras without a game texture (the Autophage's hood ring and skirt)


def _extras_plain_material():
    name = "ZK Chef Pilot Extras"
    mat = _local(bpy.data.materials, name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = (*EXTRAS_PLAIN, 1.0)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = (*EXTRAS_PLAIN, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.85
    return mat


def _with_extras(base, race_id, pose=SEATED):
    """A new mesh: the figure of this pose plus the race's extras (backpack etc., same frame), or a plain copy without them."""
    import numpy as np
    ex = load_pilot_extras()
    k = f"{race_id}_{pose}"
    v = ex.get(k + "_v")
    nloops, npoly = len(base.loops), len(base.polygons)
    if v is None or base.get("zk_source") != "data" or not base.uv_layers or nloops != 3 * npoly:
        return base.copy(), False
    _ensure_extra_textures()
    co = np.empty(len(base.vertices) * 3)
    base.vertices.foreach_get("co", co)
    tris = np.empty(nloops, dtype=np.int64)
    base.loops.foreach_get("vertex_index", tris)
    uv = np.empty(nloops * 2)
    base.uv_layers[0].data.foreach_get("uv", uv)
    slots = np.empty(npoly, dtype=np.int64)
    base.polygons.foreach_get("material_index", slots)
    nv = len(base.vertices)
    V = np.concatenate([co.reshape(-1, 3), v.astype(float)])
    F = np.concatenate([tris.reshape(-1, 3), ex[k + "_f"].astype(np.int64) + nv])
    UV = np.concatenate([uv.reshape(-1, 2), ex[k + "_uv"].astype(float).reshape(-1, 2)])
    mats = list(base.materials)
    S = np.concatenate([slots, ex[k + "_m"].astype(np.int64) + len(mats)])
    mesh = bpy.data.meshes.new(base.name + " Pilot (new)")
    mesh.from_pydata(V.tolist(), [], F.tolist())
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    layer = mesh.uv_layers.new(name="UVMap")
    layer.data.foreach_set("uv", UV.ravel().tolist())
    for m in mats:
        mesh.materials.append(m)
    for key in ex[k + "_mats"]:
        key = str(key)
        mesh.materials.append(texture_material(race_id, key) if key.partition("|")[0] else _extras_plain_material())
    mesh.polygons.foreach_set("material_index", S.tolist())
    mesh.update()
    for prop in ("zk_source", "zk_data"):
        if prop in base:
            mesh[prop] = base[prop]
    return mesh, True


def pilot_mesh(race_id):
    """The pilot's mesh for this race: the shared seated figure plus its backpack and extras, turned and shifted
    once (_pilot_turn). Rebuilt (and swapped in place) when the seated figure or the extras changed."""
    base = shared_mesh(race_id, SEATED)
    name = base.name + " Pilot"
    key = f"{base.get('zk_source', '')}:{data_version(base)}:{len(base.vertices)}:x{PILOT_EXTRAS_VERSION}"
    mesh = _local(bpy.data.meshes, name)
    if mesh is not None and mesh.get("zk_pilot_of") == key:
        return mesh
    new = base.copy()                      # the shared seated figure already carries its backpack and extras
    new.transform(_pilot_turn(base, race_id))
    new["zk_pilot_of"] = key
    if mesh is not None:
        mesh.name = name + " (old)"
        if mesh.users:
            mesh.user_remap(new)
        bpy.data.meshes.remove(mesh)
    new.name = name
    return new


def pilot_rig(scene):
    """The scene's Pilot Rig empty, or None. Uses the stored pointer; walks the scene only when it is unset."""
    rig = scene.objects.get(scene.ziggys_kitchen.sous_chefs.pilot_rig)
    if rig is not None and RIG_TAG in rig:
        return rig
    for obj in scene.objects:
        if RIG_TAG in obj:
            return obj
    return None


def _rig_parts(rig):
    """(figures, seat markers) belonging to this rig."""
    figs = [o for o in rig.children if PILOT_TAG in o]
    seats = []
    cockpit = rig.get(RIG_COCKPIT)
    if cockpit is not None:
        seats = [o for o in cockpit.children if SEAT_TAG in o]
    return figs, seats


def _flat(m):
    return [m[i][j] for i in range(4) for j in range(4)]


def _matrix(values):
    from mathutils import Matrix
    return Matrix([values[i * 4:i * 4 + 4] for i in range(4)])


def remove_pilot(scene):
    """Take the pilot out: the cockpit goes back to its own parent (and parent inverse) where it stands now,
    and the empty, the seat marker and the figure are deleted. Returns True if there was one."""
    rig = pilot_rig(scene)
    if rig is None:
        return False
    figs, seats = _rig_parts(rig)
    doomed = set(figs) | set(seats) | {rig}
    parent = rig.parent
    for child in list(rig.children):
        if child in doomed:
            continue
        world = child.matrix_world.copy()
        child.parent = parent
        pinv = rig.get(RIG_PINV) if child == rig.get(RIG_COCKPIT) else None
        if pinv is not None and len(pinv) == 16:
            child.matrix_parent_inverse = _matrix(list(pinv))
        else:
            from mathutils import Matrix
            child.matrix_parent_inverse = parent.matrix_world.inverted() if parent is not None else Matrix()
        if parent is not None:
            child.matrix_basis = (parent.matrix_world @ child.matrix_parent_inverse).inverted() @ world
        else:
            child.matrix_basis = child.matrix_parent_inverse.inverted() @ world
    meshes = {o.data for o in figs if o.data is not None}
    bpy.data.batch_remove(doomed)
    for mesh in meshes:
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    scene.ziggys_kitchen.sous_chefs.pilot_rig = ""
    pilot_rev[0] += 1
    return True


def _remove_strays(scene):
    """Pilot figures and seat markers left without a rig (the empty was deleted by hand)."""
    doomed = [o for o in scene.objects if (PILOT_TAG in o or SEAT_TAG in o)
              and not (o.parent is not None and (RIG_TAG in o.parent or o.parent.parent is not None and RIG_TAG in o.parent.parent))]
    if doomed:
        bpy.data.batch_remove(doomed)
    return len(doomed)


def _check_scale(cockpit):
    sc = cockpit.matrix_world.to_scale()
    if min(sc) <= 0 or max(sc) - min(sc) > max(sc) * 1e-4:
        raise ValueError(f"{cockpit.name} needs a positive, uniform scale for a pilot")


def seat_pilot(context, race_id):
    """Put a seated race_id figure on the first cockpit (moving or replacing an existing pilot). Returns the figure."""
    import math
    from mathutils import Matrix
    scene = context.scene
    cockpit = first_cockpit(scene)
    if cockpit is None:
        raise ValueError("No corvette cockpit in the scene")
    _check_scale(cockpit)
    scene.ziggys_kitchen.sous_chefs.race = race_id
    rig = pilot_rig(scene)
    if rig is not None and rig.get(RIG_COCKPIT) == cockpit and cockpit.parent == rig:
        figs, seats = _rig_parts(rig)
        if figs and seats:                       # same cockpit: change the race only
            swap_references(figs, race_id, SEATED)
            for seat in seats:
                seat.location = SEATS[cockpit_id(cockpit)]
            _select(context, figs[0])
            return figs[0]
    if rig is not None:
        remove_pilot(scene)
    _remove_strays(scene)
    context.view_layer.update()
    cw = cockpit.matrix_world.copy()
    loc, rot, _scale = cw.decompose()
    turn = Matrix.Rotation(math.pi, 4, 'Y') @ Matrix.Rotation(-math.pi / 2, 4, 'X')   # Z up, Y the pilot's facing
    ew = Matrix.Translation(loc) @ rot.to_matrix().to_4x4() @ turn
    colls = list(cockpit.users_collection) or [scene.collection]
    parent = cockpit.parent

    rig = bpy.data.objects.new(f"Pilot Rig - {cockpit.name}", None)
    rig.empty_display_type = pilot_empty_type()
    rig.empty_display_size = 1.5
    rig[RIG_TAG] = True
    rig["excluded_from_nms_export"] = True
    rig["reference_only"] = True
    rig.hide_render = True
    for c in colls:
        c.objects.link(rig)
    if parent is not None:
        rig.parent = parent
        rig.matrix_parent_inverse = parent.matrix_world.inverted()
    rig.matrix_basis = ew
    rig[RIG_COCKPIT] = cockpit
    rig[RIG_PINV] = _flat(cockpit.matrix_parent_inverse)
    # Ctrl+P style: the cockpit keeps its Location / Rotation / Scale values and its world matrix.
    old_parent_world = (parent.matrix_world if parent is not None else Matrix()) @ cockpit.matrix_parent_inverse
    cockpit.parent = rig
    cockpit.matrix_parent_inverse = ew.inverted() @ old_parent_world

    seat = bpy.data.objects.new(f"Pilot Seat - {cockpit.name}", None)
    seat.empty_display_size = 0.05
    seat[SEAT_TAG] = True
    seat["excluded_from_nms_export"] = True
    seat["reference_only"] = True
    seat.hide_render = True
    seat.hide_select = True
    for c in colls:
        c.objects.link(seat)
    seat.parent = cockpit                        # identity parent inverse: the point is in the cockpit's own axes
    seat.location = SEATS[cockpit_id(cockpit)]
    seat.hide_set(True)

    label = RACE_BY_ID[race_id][1]
    fig = bpy.data.objects.new(f"{label} Pilot", pilot_mesh(race_id))
    tag_reference(fig, race_id, SEATED)
    fig[PILOT_TAG] = True
    _collection(scene).objects.link(fig)
    fig.parent = rig
    fig.lock_location = fig.lock_rotation = fig.lock_scale = (True, True, True)
    for kind in ('COPY_LOCATION', 'COPY_ROTATION'):
        con = fig.constraints.new(kind)
        con.name = "ZK Pilot " + ("Location" if kind == 'COPY_LOCATION' else "Rotation")
        con.target = seat
    con = fig.constraints.new('LIMIT_SCALE')
    con.name = "ZK Pilot Full Size"
    con.owner_space = 'WORLD'
    for axis in "xyz":
        setattr(con, f"use_min_{axis}", True)
        setattr(con, f"use_max_{axis}", True)
        setattr(con, f"min_{axis}", 1.0)
        setattr(con, f"max_{axis}", 1.0)
    rig[RIG_FIGURE] = fig.name
    scene.ziggys_kitchen.sous_chefs.pilot_rig = rig.name
    pilot_rev[0] += 1
    _select(context, fig)
    return fig


def _select(context, obj):
    for o in context.selected_objects:
        o.select_set(False)
    if obj.visible_get():
        obj.select_set(True)
    context.view_layer.objects.active = obj


class ZK_OT_chefs_pilot(bpy.types.Operator):
    bl_idname = "object.zk_chefs_pilot"
    bl_label = "Seat Pilot"
    bl_description = ("Seat the chosen race in the first cockpit. An empty at the cockpit's origin holds the "
                      "cockpit and the pilot; the pilot never scales")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = settings_of(context)
        try:
            fig = seat_pilot(context, s.race)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        rig = fig.parent
        cockpit = rig.get(RIG_COCKPIT) if rig is not None else None
        self.report({'INFO'}, f"{fig.name} seated in {cockpit.name if cockpit else 'the cockpit'}")
        return {'FINISHED'}


class ZK_OT_chefs_pilot_remove(bpy.types.Operator):
    bl_idname = "object.zk_chefs_pilot_remove"
    bl_label = "Remove Pilot"
    bl_description = "Take the pilot and its empty out; the cockpit stays where it is"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if not remove_pilot(context.scene):
            return {'CANCELLED'}
        return {'FINISHED'}


class ZK_OT_chefs_pilot_hide(bpy.types.Operator):
    bl_idname = "object.zk_chefs_pilot_hide"
    bl_label = "Hide / Show Pilot"
    bl_description = "Hide or show the pilot in the viewport (it stays seated)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if toggle_pilot_hidden(context.scene) is None:
            return {'CANCELLED'}
        return {'FINISHED'}


def draw_pilot(layout, context):
    """Pilot rows of the panel. Cheap: the stored pointer only, no scene walk."""
    rig = rig_quick(context.scene)
    box = layout.box()
    if rig is not None:
        cockpit = rig.get(RIG_COCKPIT)
        box.label(text=f"Pilot in {cockpit.name if cockpit is not None else '(cockpit gone)'}", icon='CHECKMARK')
        row = box.row(align=True)
        row.operator(ZK_OT_chefs_pilot.bl_idname, text="Seat Again", icon='FILE_REFRESH')
        fig = pilot_figure(context.scene, rig)
        hidden = fig is not None and fig.hide_get()
        row.operator(ZK_OT_chefs_pilot_hide.bl_idname, text="Show" if hidden else "Hide",
                     icon='HIDE_OFF' if hidden else 'HIDE_ON')
        row.operator(ZK_OT_chefs_pilot_remove.bl_idname, text="Remove", icon='X')
    else:
        box.operator(ZK_OT_chefs_pilot.bl_idname, text="Seat Pilot in First Cockpit", icon='OUTLINER_OB_ARMATURE')


property_classes = (ZK_PG_sous_chefs,)
classes = (ZK_OT_chefs_add, ZK_OT_chefs_swap, ZK_OT_chefs_pilot, ZK_OT_chefs_pilot_hide, ZK_OT_chefs_pilot_remove,
           ZK_OT_chefs_library, ZK_OT_chefs_setup_library, ZK_OT_chefs_remove_library, ZK_OT_chefs_shelf,
           VIEW3D_AST_zk_sous_chefs)


def register_properties():
    for cls in property_classes:
        bpy.utils.register_class(cls)


def unregister_properties():
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)


def register():
    from . import chefs_tray
    for cls in classes:
        bpy.utils.register_class(cls)
    chefs_tray.register()


def unregister():
    from . import chefs_tray
    chefs_tray.unregister()
    if bpy.app.timers.is_registered(_install_library_once):
        bpy.app.timers.unregister(_install_library_once)
    remove_library()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
