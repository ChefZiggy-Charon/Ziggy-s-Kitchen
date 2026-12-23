"""Fondant: which placed parts belong to a saved area, and what happened to them since (2026-12-22,
for the redo).

Nothing is written on the parts: a custom property could end up in an export. The area keeps a list
of what was placed for it (name, kind, place) and finds the parts again:
1. by place: the same kind of part where one was put, whatever it is called now. That survives
   renames, other collections and a base rebuilt from its save (all objects new). When the area's
   patch was moved together with its parts, so are the places;
2. by name, in the area's collection: it was moved by hand. (Not elsewhere: a rebuilt base hands
   out the same names again, to other parts.)
What is left over on the list was deleted, parts of the same kind left over in the area's collection
were added by hand. (A part renamed and moved counts as both: nothing is lost either way.)

A part the user moved, added or chose to keep, and a spot that was redone, stay marked as such on the
list (OWN), so every redo asks about them again. So does a deleted part's place.

While a preview shows what a redo would put there, the parts it would replace are hidden (veil).
Their names are kept with the area, in the same undo step and file as the hiding itself, so it can
always be taken back (unveil).

Background cost (overhead rule): the scene is searched only when a preview is planned and at a click.
The panel compares two short texts per area (changes).
"""

import json
from dataclasses import dataclass, field
from hashlib import blake2b

import bpy
import numpy as np
from mathutils import Matrix
from mathutils.kdtree import KDTree

from . import fondant_surface

SAME_PLACE = 0.002           # m: a part closer than this to where it was put has not been moved ...
SAME_TURN = 0.003            # ... nor when no axis changed by more than this (share of its length)
PLANNED, OWN = 0, 1          # marks on the list
LABELS = {"source": "Source", "axis": "Outward Axis", "turn": "Rotation", "scale": "Scale",
          "overlap": "Overlap", "fill": "Gap Fill", "overhang": "Overhang", "follow": "Follow Edges",
          "flip": "Side"}
EARLIER = "Placed by an earlier version"
veiled_now = set()           # names of the parts hidden now (The Pass still counts them as visible)
_plates = {}                 # (kind, axis) -> the outer face of that part at size 1
_stats = {"searches": 0}


# ------------------------------------------------------------------ the parts
def is_part(obj):
    return bool(obj.get("child_cache")) if "GroupID" in obj else bool(obj.get("ObjectID"))


def kind_of(obj):
    """What a part is: its ObjectID, or what a group is made of (every copy has a GroupID of its own)."""
    if "GroupID" in obj:
        return "group " + blake2b(str(obj.get("child_cache")).encode(), digest_size=8).hexdigest()
    return str(obj.get("ObjectID"))


def axes_of(axis):
    """The part's own (along, across, outward) as rows, for an Outward Axis like "+Z"."""
    rows = Matrix.Identity(3)
    outward = "XYZ".index(axis[1])
    normal = rows[outward] * (1 if axis[0] == "+" else -1)
    along = rows[(outward + 1) % 3]
    return Matrix((along, normal.cross(along), normal))


def plate_of(obj, axis, kind=None):
    """The outer face (fondant_surface.Plate) of a part's own mesh, at size 1; None without one."""
    key = kind or kind_of(obj), axis
    if key not in _plates:
        mesh = obj.data
        mesh.calc_loop_triangles()
        co, tri = np.empty(len(mesh.vertices) * 3, np.float64), np.empty(len(mesh.loop_triangles) * 3, np.int32)
        mesh.vertices.foreach_get("co", co)
        mesh.loop_triangles.foreach_get("vertices", tri)
        try:
            _plates[key] = fondant_surface.outer_plate(co.reshape(-1, 3) @ np.array(axes_of(axis)).T,
                                                       tri.reshape(-1, 3))
        except ValueError:
            _plates[key] = None
    return _plates[key]


def _faces(plate, axis, matrices):
    M = np.array(matrices, np.float64)[:, :3]
    rows = np.array(axes_of(axis))
    frame = M[:, :, :3] @ rows.T                   # columns: along, across, outward, in the world
    size = np.linalg.norm(frame, axis=1)
    frame = frame / np.maximum(size, 1e-12)[:, None]
    center = np.einsum("nij,j->ni", M[:, :, :3] @ rows.T, np.array(plate.center)) + M[:, :, 3]
    return fondant_surface.Faces(plate, {
        "center": center, "along": frame[:, :, 0], "across": frame[:, :, 1], "normal": frame[:, :, 2],
        "size": size[:, :2].min(1)})


def faces_of(objects, axes, default):
    """The outer faces of these parts where they are now. axes: {kind: Outward Axis}."""
    groups = {}
    for obj in objects:
        groups.setdefault(kind_of(obj), []).append(obj)
    made = []
    for kind, members in groups.items():
        axis = axes.get(kind, default)
        plate = plate_of(members[0], axis, kind)
        if plate is not None:
            made.append(_faces(plate, axis, [obj.matrix_world for obj in members]))
    return tuple(made)


# ------------------------------------------------------------------ the area's list
def signature(settings, kept):
    """The settings parts are placed with, as a short text to compare."""
    values = {}
    for name in kept:
        value = getattr(settings, name)
        if name == "source":
            value = None if value is None else [
                str(value.get("GroupID") or value.get("ObjectID")), str(value.get("UserData", "")),
                [round(k, 4) for k in value.scale]]
        elif isinstance(value, float):
            value = round(value, 4)
        values[name] = value
    return json.dumps(values)


def changes(area, kept):
    """What of the area's settings is no longer as its parts were placed: names for the panel."""
    if not area.placed_with:
        return []
    now = signature(area, kept)
    if now == area.placed_with:
        return []
    before, now = json.loads(area.placed_with), json.loads(now)
    if not before:
        return [EARLIER]
    return [LABELS[name] for name in kept if before.get(name) != now[name]]


@dataclass
class Record:
    """What was placed for an area."""
    map: str = ""            # the UV map it was planned from (fondant_uv.target_maps)
    patch: Matrix = None     # where the patch was
    kinds: list = field(default_factory=list)      # [kind, Outward Axis, UserData]
    parts: list = field(default_factory=list)      # [name, number of its kind, mark, 12 numbers]

    @property
    def axes(self):
        return {kind: axis for kind, axis, _color in self.kinds}

    def add(self, obj, axis, mark=PLANNED, color=None):
        k = [kind_of(obj), axis, str(obj.get("UserData", "")) if color is None else color]
        if k not in self.kinds:
            self.kinds.append(k)
        self.parts.append([obj.name, self.kinds.index(k), mark, _numbers(obj.matrix_world)])

    def matrix(self, part):
        v = part[3]
        return Matrix((v[:4], v[4:8], v[8:], (0, 0, 0, 1)))

    def write(self, area):
        area.placed = json.dumps({
            "map": self.map, "patch": [round(v, 6) for row in self.patch for v in row],
            "kinds": self.kinds, "parts": self.parts}, separators=(",", ":"))
        area.placed_count = len(self.parts)


def _numbers(matrix):
    return [round(v, 5) for row in matrix[:3] for v in row]


def as_placed(area, kept):
    """The settings the area's parts were placed with: {name: value}; {} when not known."""
    values = json.loads(area.placed_with or "{}")
    if values:
        values["source"] = area.placed_source or area.source
    return {name: value for name, value in values.items() if name in kept}


def read(area):
    """The area's Record, or None when nothing was placed for it."""
    if area is None or not area.placed:
        return None
    kept = json.loads(area.placed)
    v = kept["patch"]
    return Record(kept["map"], Matrix((v[:4], v[4:8], v[8:12], v[12:])), kept["kinds"], kept["parts"])


def earlier(area, name=None):
    """Collections of parts placed for this area before areas kept a list (test builds of
    2026-12-22): "Fondant <area>", "Fondant <area>.001" ... Only for areas picked back then: a name is
    used again once its area is removed, and the parts left behind are not the new area's."""
    name = f"Fondant {name or area.name}"
    if area.listed or area.placed_with or bpy.data.collections.get(name) is None:
        return []
    return [c for c in bpy.data.collections
            if c.name == name or (c.name.startswith(name + ".") and c.name[len(name) + 1:].isdigit())]


def adopt(scene, area):
    """Take parts placed before areas kept a list as this area's."""
    collections = earlier(area)
    here = set(scene.objects)
    parts = [obj for c in collections for obj in c.objects if obj in here and is_part(obj)]
    if not parts or area.patch is None:
        return False
    record = Record(patch=area.patch.matrix_world.copy())
    for obj in parts:
        record.add(obj, area.axis)
    record.write(area)
    area.placed_with, area.collection = "{}", collections[0]
    return True


@dataclass
class Found:
    """The parts of an area as they are now."""
    here: list = field(default_factory=list)       # where they were put
    own: list = field(default_factory=list)        # ... of which the user chose these (a spot, kept)
    moved: list = field(default_factory=list)
    added: list = field(default_factory=list)
    deleted: list = field(default_factory=list)    # entries of the list
    marks: dict = field(default_factory=dict)      # object name -> its entry
    recolored: int = 0

    @property
    def parts(self):
        return self.here + self.moved + self.added

    @property
    def by_hand(self):
        """What a redo asks about before it replaces it."""
        return self.moved + self.added + self.own


def _same_turn(a, b):
    a, b = np.array(a)[:3, :3], np.array(b)[:3, :3]
    return np.abs(a - b).max() <= SAME_TURN * max(np.abs(a).max(), 1e-9)


def find(scene, area, record):
    """The area's parts in the scene now (Found)."""
    _stats["searches"] += 1
    kinds = {kind for kind, _axis, _color in record.kinds}
    groups = any(kind.startswith("group ") for kind in kinds)
    there = {}
    for obj in scene.objects:
        if ("ObjectID" in obj or (groups and "GroupID" in obj)) and obj.type == 'MESH':
            kind = kind_of(obj)
            if kind in kinds:
                there.setdefault(kind, []).append(obj)
    trees = {}
    for kind, objects in there.items():
        trees[kind] = tree = KDTree(len(objects))
        for k, obj in enumerate(objects):
            tree.insert(obj.matrix_world.translation, k)
        tree.balance()
    own = set(area.collection.objects) if area.collection is not None else set()

    def by_place(shift):
        used, pairs = set(), {}
        for n, part in enumerate(record.parts):
            kind, place = record.kinds[part[1]][0], shift @ record.matrix(part)
            if kind not in trees:
                continue
            close = [there[kind][k] for _co, k, _away in
                     trees[kind].find_range(place.translation, SAME_PLACE)]
            close = [obj for obj in close if obj not in used and _same_turn(place, obj.matrix_world)]
            if close:
                pairs[n] = obj = min(close, key=lambda obj: (obj.name != part[0], obj not in own))
                used.add(obj)
        return used, pairs
    used, pairs = by_place(Matrix.Identity(4))
    moved_by = Matrix.Identity(4)
    if len(pairs) < len(record.parts) and area.patch is not None:
        shift = area.patch.matrix_world @ record.patch.inverted_safe()
        if max(abs(a - b) for row, one in zip(shift, Matrix.Identity(4)) for a, b in zip(row, one)) > 1e-4:
            along = by_place(shift)                # the whole model was moved, patch and parts
            if len(along[1]) > len(pairs):
                (used, pairs), moved_by = along, shift
    found = Found()
    for n, part in enumerate(record.parts):
        part = [*part[:3], _numbers(moved_by @ record.matrix(part))]       # (where it would be now)
        obj = pairs.get(n)
        if obj is not None:
            found.here.append(obj)
            if part[2] == OWN:
                found.own.append(obj)
            found.marks[obj.name] = part
            continue
        obj = scene.objects.get(part[0])
        if obj is not None and obj in own and obj not in used and (
                kind_of(obj) == record.kinds[part[1]][0]):
            used.add(obj)
            found.moved.append(obj)
            found.marks[obj.name] = part
        else:
            found.deleted.append(part)
    found.added = [obj for objects in there.values() for obj in objects if obj in own and obj not in used]
    found.recolored = sum(str(obj.get("UserData", "")) != record.kinds[found.marks[obj.name][1]][2]
                          for obj in found.here + found.moved)
    return found


def places_of(record, parts, objects):
    """The outer faces of deleted parts, where they were. objects: any parts to measure one from."""
    known = {kind_of(obj): obj for obj in objects}
    groups = {}
    for part in parts:
        groups.setdefault(part[1], []).append(record.matrix(part))
    made = []
    for k, matrices in groups.items():
        kind, axis, _color = record.kinds[k]
        plate = plate_of(known[kind], axis, kind) if kind in known else _plates.get((kind, axis))
        if plate is not None:
            made.append(_faces(plate, axis, matrices))
    return tuple(made)


# ------------------------------------------------------------------ hiding what a preview would replace
def veil(area, objects, view_layer):
    """Hide exactly these of the area's parts (and show any others hidden before)."""
    wanted = [obj for obj in objects if obj.name not in area.veiled.split("\n")]
    names = {obj.name for obj in objects}
    if area.veiled:
        if not wanted and names == set(area.veiled.split("\n")):
            return
        unveil(area, view_layer)
        wanted = objects
    hidden = []
    for obj in wanted:
        try:
            if not obj.hide_get(view_layer=view_layer):
                obj.hide_set(True, view_layer=view_layer)
                hidden.append(obj.name)
        except RuntimeError:                       # (not in this view layer)
            pass
    area.veiled = "\n".join(hidden)
    veiled_now.update(hidden)


def unveil(area, view_layer):
    if not area.veiled:
        return
    for name in area.veiled.split("\n"):
        obj = bpy.data.objects.get(name)
        if obj is not None:
            try:
                obj.hide_set(False, view_layer=view_layer)
            except RuntimeError:
                pass
        veiled_now.discard(name)
    area.veiled = ""


def clear_cache():
    _plates.clear()
