"""Corvette camera simulator (shown as "Kitchen Window").

Shows roughly what No Man's Sky's third-person corvette camera will see,
from where the U_PARAGON marker sits, so the marker can be placed for a
good view before the ship goes in game.

Opening the window remembers the viewport (view, camera, lens, clipping,
shading) and puts it all back when the window closes, whether the view is
committed or canceled.

The aim point starts at the ship's U_PARAGON part when there is one,
otherwise at the center of the ship's bounding box. It can be moved in all
six directions; Commit leaves (or places) U_PARAGON there.

With Charon Forge installed, a station hangar (any of its three
interiors, optionally with one of its six exteriors round it) is brought
in under the ship so the view is seen as it would be on a landing pad, and
the ship's footprint is checked against the pad and that hangar's roof.

When The Pass has a target save (or the Base Builder has a pinned save),
the player's own camera settings are read from it and shown in the report.

The camera model uses the game's CorvetteFollowCam values (GCCAMERAGLOBALS)
but how the game combines them is an educated guess until it is checked in
game; every value can be changed under Camera Model.

The tool's display name is set once, in TITLE; internal names use the key
"corvette_camera", so a rename is a one-line change.
"""

import json
import math
import re
import sys

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty
from mathutils import Matrix, Vector

from . import core, dpad

KEY = "corvette_camera"
TITLE = "Kitchen Window"           # display name: change it here only
PANEL_LABEL = TITLE                 # out of beta 0.11.18 (user, 2026-11-24)
ICON = 'VIEW_CAMERA'

PARAGON_ID = "U_PARAGON"
CAMERA_NAME = "Kitchen Window Camera"
STATE_PROP = "zk_kitchen_window_state"   # scene property: what to put back

# Space station hangar (Charon Forge interiors), measured from the
# station's origin. The runway runs along +Y from the open launch tube
# (-Y) to the back of the station (+Y, the core); its floor is at the
# origin's height. Four landing pads. Floor, pads, side walls and the back
# of the station are the same in all three interiors; only the roof differs.
STATION_PART = "INTERIOR"
EXTERIOR_PART = "EXTERIOR"
STATION_KIND = "ROUND"                     # default interior
INTERIOR_KINDS = [("ROUND", "Round", "The round hangar (arched roof)"),
                  ("SQUARE", "Square", "The square hangar (flat roof)"),
                  ("TRI", "Triangle", "The triangular hangar (peaked roof)")]
EXTERIOR_KINDS = [("NONE", "None", "No exterior: just the hangar"),
                  ("DISK", "Disk", "The disk exterior"),
                  ("EX", "Ex", "The EX exterior"),
                  ("OCT", "Octagon", "The octagonal exterior"),
                  ("SIMPLE", "Simple", "The simple exterior"),
                  ("TET", "Tetrahedron", "The tetrahedral exterior"),
                  ("TRI", "Triangle", "The triangular exterior")]
PAD_CENTRES = [Vector((0.0, y, 0.0)) for y in (409.75, 529.75, 649.75, 769.75)]
PAD_HALF = (47.0, 47.0)        # half width (X), half length (Y), metres
HANGAR_HALF_WIDTH = 60.0       # floor to the side walls
BACK_WALL_Y = 960.85           # where the back of the station starts, low down
FRONT_EDGE_Y = 24.5            # where the hangar floor meets the launch tube
STATION_HIDE = ("_CORE", "_CORE_FLOOR", "_CORE_ROOF")   # the main hall: not needed
STATION_ROOF = "_RUNWAY_ROOF"
# Clear height above the hangar floor at each distance from the centre line
# (x, height), metres: the lowest roof over the four pads, measured on Charon
# Forge 0.2.1's meshes (2026-11-18, rays up every 4 m along each pad). The
# narrow light slot along the centre line (up to 79-99 m) is left out. Past
# 47.5 m a 15 m ledge runs to the walls.
ROOF_PROFILES = {
    "ROUND": ((0, 59.4), (2.5, 59.4), (5, 58.3), (7.5, 57.6), (10, 57.5), (12.5, 57.4), (15, 57.0),
              (17.5, 56.5), (20, 55.7), (22.5, 54.7), (25, 53.6), (27.5, 52.1), (30, 50.4), (32.5, 48.4),
              (35, 45.9), (37.5, 43.2), (40, 39.6), (42.5, 35.4), (45, 29.4), (47.5, 18.3), (50, 15.3),
              (60, 15.3)),
    "SQUARE": ((0, 49.5), (2.5, 49.5), (5, 47.7), (32.5, 47.7), (35, 47.7), (37.5, 45.9), (40, 43.4),
               (42.5, 40.9), (45, 38.4), (47.5, 36.7), (50, 15.2), (60, 15.2)),
    "TRI": ((0, 87.1), (2.5, 87.1), (5, 83.1), (7.5, 79.2), (10, 75.2), (12.5, 71.7), (15, 67.8),
            (17.5, 63.8), (20, 59.9), (22.5, 55.9), (25, 51.9), (27.5, 48.0), (30, 44.0), (32.5, 40.1),
            (35, 36.2), (37.5, 32.3), (40, 28.3), (42.5, 24.2), (45, 20.4), (47.5, 17.4), (50, 15.2),
            (60, 15.2)),
}


def kind_label(kind, items=INTERIOR_KINDS):
    return next((label for key, label, _d in items if key == kind), kind)


def roof_at(kind, half_width):
    """Clear height (m) above the floor over a ship `half_width` either side
    of the center line: the lowest point of the roof over that width."""
    prof = ROOF_PROFILES.get(kind, ROOF_PROFILES[STATION_KIND])
    x = max(0.0, half_width)
    if x >= prof[-1][0]:
        return prof[-1][1]
    for (x0, h0), (x1, h1) in zip(prof, prof[1:]):
        if x0 <= x <= x1:
            here = h0 + (h1 - h0) * (x - x0) / (x1 - x0) if x1 > x0 else h1
            return min(here, min(h for px, h in prof if px <= x))
    return prof[-1][1]



# ---------------------------------------------------------------------------
# Ship and camera maths (no UI)
# ---------------------------------------------------------------------------

def ship_parts(scene):
    """The ship's parts: every NMS Base Builder object (with ObjectID), shown
    or not - the game sizes the ship from all of them - less the paragon
    marker, which is added separately where the view is aimed."""
    return [o for o in scene.objects
            if o.type == 'MESH' and o.get("ObjectID") and o.get("ObjectID") != PARAGON_ID]


def find_paragon(scene):
    for o in scene.objects:
        if o.get("ObjectID") == PARAGON_ID:
            return o
    return None


def ship_bounds(parts):
    """World bounding box (min, max) of the parts, or None."""
    lo = Vector((math.inf,) * 3)
    hi = Vector((-math.inf,) * 3)
    for o in parts:
        for c in o.bound_box:
            p = o.matrix_world @ Vector(c)
            lo = Vector(map(min, lo, p))
            hi = Vector(map(max, hi, p))
    return (lo, hi) if parts else None


SUMMARY_EVERY = 0.5     # s: the panel's "Ship: N parts, size" line is worked out at most this often
_summary = {"key": None, "t": -1.0e9, "value": None}
_clock = None           # tests: a stand-in for time.monotonic


def ship_summary(scene):
    """(part count, (lo, hi) or None, paragon name or None) for the panel,
    in one numpy pass and at most every SUMMARY_EVERY seconds (0.12.2: the
    panel walked every part's 8 box corners in Python on every redraw, which
    made the sidebar slow and left a gap when Solo Mode switched to it)."""
    import time
    import numpy as np
    now = (_clock or time.monotonic)()
    key = scene.as_pointer()
    if _summary["key"] == key and now - _summary["t"] < SUMMARY_EVERY:
        if not bpy.app.background and not bpy.app.timers.is_registered(_summary_redraw):
            bpy.app.timers.register(_summary_redraw, first_interval=SUMMARY_EVERY - (now - _summary["t"]) + 0.01)
        return _summary["value"]
    objs = scene.objects
    n = len(objs)
    ids = [o.get("ObjectID") for o in objs]
    paragon = next((objs[i].name for i, v in enumerate(ids) if v == PARAGON_ID), None)
    mask = np.fromiter((bool(v) and v != PARAGON_ID and o.type == 'MESH' for v, o in zip(ids, objs)),
                       dtype=bool, count=n)
    bounds = None
    if mask.any():
        mw = np.empty(n * 16, dtype=np.float32)
        objs.foreach_get("matrix_world", mw)
        bb = np.empty(n * 24, dtype=np.float32)
        objs.foreach_get("bound_box", bb)
        mw = mw.reshape(n, 4, 4)[mask].astype(np.float64)       # column-major: row k = column k
        bb = bb.reshape(n, 8, 3)[mask].astype(np.float64)
        world = np.einsum('nkj,nji->nki', bb, mw[:, :3, :3]) + mw[:, 3, None, :3]
        bounds = (Vector(world.min(axis=(0, 1))), Vector(world.max(axis=(0, 1))))
    value = (int(mask.sum()), bounds, paragon)
    _summary.update(key=key, t=now, value=value)
    return value


def _summary_redraw():
    try:
        core.tag_redraw()
    except Exception:       # noqa: BLE001
        pass
    return None


def nms_size(lo, hi):
    """Ship size in NMS axes: (width, height, length)."""
    d = hi - lo
    return (d.x, d.z, d.y)


def size_factors(size, settings):
    """Per axis (width, height, length): 0 at or below the camera's minimum
    ship size, 1 at or above its maximum (BuildableShipMin/MaxSizeForCamera).
    Each axis drives its own part of MaxSizeCameraOffset: width -> side,
    height -> up, length -> back."""
    out = []
    for v, a, b in zip(size, settings.size_min, settings.size_max):
        out.append(max(0.0, min(1.0, (v - a) / (b - a))) if b > a else 0.0)
    return out


def camera_pose(anchor, size, settings):
    """(eye, target, horizontal field of view in radians) for the follow
    camera. `anchor` is what it follows (see camera_anchor). Ships face
    Blender -Y (NMS forward), so behind is +Y."""
    s = settings.speed
    tw, th, tl = size_factors(size, settings)
    lerp = lambda a, b: a + (b - a) * s      # noqa: E731
    back = (lerp(settings.back_min, settings.back_max) + settings.size_offset[2] * tl) * settings.distance_scale
    up = (lerp(settings.up_min, settings.up_max) + settings.size_offset[1] * th) * settings.height_scale
    lift = lerp(settings.offset_y_slow, settings.offset_y) + settings.lift_extra
    target = anchor + Vector((0.0, -settings.offset_z_flat, lift))
    eye = anchor + Vector((settings.size_offset[0] * tw, back, lift + up))
    fov = math.radians(lerp(settings.fov_min, settings.fov_max))
    return eye, target, fov


def reach_ahead(lo, aim):
    """How far the paragon sits ahead of the ship's nose (Blender -Y), m."""
    return max(0.0, lo.y - aim.y)


def camera_anchor(lo, hi, aim, settings):
    """What the camera follows: the center of the ship's bounds as the game
    sees them (see landed_bounds), or the paragon itself. `lo`/`hi` are the
    ship's own bounds, without the paragon.

    Fits all eight Chonkster test shots (2026-11-13) within ~1%: paragon
    inside or behind the ship changes nothing; paragon 20/50 m ahead of the
    nose and an ordinary part 10 m ahead / 20 m behind move the camera as
    the bounds center and the ship's length say."""
    if settings.follow != 'BOUNDS':
        return aim.copy()
    blo, bhi = landed_bounds(lo, hi, aim)
    return (blo + bhi) / 2


def camera_size(lo, hi, aim):
    """(width, height, length) the camera scales with: the landed bounds."""
    blo, bhi = landed_bounds(lo, hi, aim)
    return (bhi.x - blo.x, bhi.z - blo.z, bhi.y - blo.y)


def landed_bounds(lo, hi, aim):
    """The ship's bounds as the game sees them: every part, and the paragon
    to the side, above or below, or ahead of the nose. In game a paragon
    behind the ship changed nothing (20 and 50 m: view and place on the pad
    identical), while an ordinary part 20 m behind moved the camera back, so
    along the ship the paragon only counts ahead."""
    blo = Vector((min(lo.x, aim.x), min(lo.y, aim.y), min(lo.z, aim.z)))
    bhi = Vector((max(hi.x, aim.x), hi.y, max(hi.z, aim.z)))
    return blo, bhi


def pad_bounds(lo, hi, aim):
    """The ship as it sits on the pad: placed along and across the pad as
    landed_bounds says, but standing on its own parts. In game a paragon
    50 m below a small ship didn't lift the ship off the pad; the camera
    (which follows the bounds with the paragon) dropped below the hangar
    floor instead (2026-11-14 screenshots)."""
    blo, bhi = landed_bounds(lo, hi, aim)
    return Vector((blo.x, blo.y, lo.z)), Vector((bhi.x, bhi.y, hi.z))


def landing(lo, hi, pad_index, kind=STATION_KIND):
    """How the ship sits in the hangar. The game centers the ship's bounds
    (all parts) on the pad, so parts far from the hull push the hull off
    center, and a long ship reaches the back of the station. The roof is
    checked against the ship's box at its full width (`kind`'s profile).

    Returns a dict of measurements in meters (positive = a problem)."""
    half = (hi - lo) / 2
    roof = roof_at(kind, half.x)
    pad = PAD_CENTRES[pad_index]
    back_room = BACK_WALL_Y - pad.y
    front_room = pad.y - FRONT_EDGE_Y
    return {
        "front": max(0.0, half.y - front_room),
        "front_room": front_room,
        "pad_over_x": max(0.0, half.x - PAD_HALF[0]),
        "pad_over_y": max(0.0, half.y - PAD_HALF[1]),
        "walls": max(0.0, half.x - HANGAR_HALF_WIDTH),
        "roof": max(0.0, (hi.z - lo.z) - roof),
        "roof_height": roof,
        "back": max(0.0, half.y - back_room),
        "back_room": back_room,
    }


def landing_messages(fit):
    """[(level, text)] for a landing; level is 'bad', 'warn' or 'ok'."""
    out = []
    if fit["back"] > 0:
        if fit["back"] > 0.25 * fit["back_room"]:
            out.append(('bad', f"Reaches {fit['back']:.0f} m past the back of the station: may never land"))
        else:
            out.append(('bad', f"Passes {fit['back']:.0f} m through the back of the station while landing"))
    if fit["front"] > 0:
        out.append(('bad', f"Sticks {fit['front']:.0f} m out of the hangar into the launch tube"))
    if fit["walls"] > 0:
        out.append(('bad', f"Wider than the hangar: {fit['walls']:.1f} m into each side wall"))
    if fit["roof"] > 0:
        out.append(('bad', f"Taller than the hangar: {fit['roof']:.1f} m into the roof "
                           f"({fit['roof_height']:.0f} m clear over the ship's width)"))
    if fit["pad_over_x"] or fit["pad_over_y"]:
        out.append(('warn', f"Overhangs the pad by {max(fit['pad_over_x'], fit['pad_over_y']):.1f} m"))
    if not out:
        out.append(('ok', "Lands cleanly on the pad"))
    return out


def pad_summary(lo, hi, kind=STATION_KIND):
    """Worst level for each of the four pads: ['ok' | 'warn' | 'bad', ...]."""
    order = {'ok': 0, 'warn': 1, 'bad': 2}
    return [max((lvl for lvl, _t in landing_messages(landing(lo, hi, i, kind))), key=order.get)
            for i in range(len(PAD_CENTRES))]


def pivot_radius(lo, hi):
    """The ship turns about the pad's center after landing (it lands facing
    in, then turns to face out). Radius its bounds sweep, in meters."""
    half = (hi - lo) / 2
    return math.hypot(half.x, half.y)


def hull_centre(parts):
    """A robust middle of the ship: the median of the parts' centers, which
    a few far-off parts don't drag about."""
    if not parts:
        return None
    cs = []
    for o in parts:
        mw = o.matrix_world
        c = sum((mw @ Vector(b) for b in o.bound_box), Vector()) / 8
        cs.append(c)
    return Vector([sorted(c[i] for c in cs)[len(cs) // 2] for i in range(3)])


def outliers(parts, centre, count=3):
    """The parts furthest from the ship's middle: (name, distance)."""
    far = []
    for o in parts:
        mw = o.matrix_world
        d = max((mw @ Vector(b) - centre).length for b in o.bound_box)
        far.append((d, o.name))
    far.sort(reverse=True)
    return [(n, d) for d, n in far[:count]]


# ---------------------------------------------------------------------------
# Remembering and restoring the viewport
# ---------------------------------------------------------------------------

def _view3d(context):
    """(area, space, region_3d) of the 3D viewport to use."""
    area = context.area if context.area and context.area.type == 'VIEW_3D' else None
    if area is None and context.screen:
        area = next((a for a in context.screen.areas if a.type == 'VIEW_3D'), None)
    if area is None:
        return None, None, None
    space = area.spaces.active
    return area, space, space.region_3d


def capture_view(context):
    """Everything about the viewport the window changes, as plain data."""
    area, space, rv3d = _view3d(context)
    state = {"scene_camera": context.scene.camera.name if context.scene.camera else None}
    if rv3d is not None:
        state.update({
            "area": area.as_pointer(),
            "view_location": list(rv3d.view_location),
            "view_rotation": list(rv3d.view_rotation),
            "view_distance": rv3d.view_distance,
            "view_perspective": rv3d.view_perspective,
            "view_camera_zoom": rv3d.view_camera_zoom,
            "view_camera_offset": list(rv3d.view_camera_offset),
            "lens": space.lens,
            "clip_start": space.clip_start,
            "clip_end": space.clip_end,
            "shading": space.shading.type,
            "lock_camera": space.lock_camera,
        })
    return state


def restore_view(context, state):
    scene = context.scene
    cam_name = state.get("scene_camera")
    scene.camera = bpy.data.objects.get(cam_name) if cam_name else None
    if "area" not in state or context.screen is None:
        return
    area = next((a for a in context.screen.areas if a.as_pointer() == state["area"]), None)
    if area is None:
        area = next((a for a in context.screen.areas if a.type == 'VIEW_3D'), None)
    if area is None:
        return
    space = area.spaces.active
    rv3d = space.region_3d
    space.lens = state["lens"]
    space.clip_start = state["clip_start"]
    space.clip_end = state["clip_end"]
    space.shading.type = state["shading"]
    space.lock_camera = state["lock_camera"]
    rv3d.view_perspective = state["view_perspective"]
    rv3d.view_location = state["view_location"]
    rv3d.view_rotation = state["view_rotation"]
    rv3d.view_distance = state["view_distance"]
    rv3d.view_camera_zoom = state["view_camera_zoom"]
    rv3d.view_camera_offset = state["view_camera_offset"]
    area.tag_redraw()


# ---------------------------------------------------------------------------
# Station hangar (through Charon Forge, when installed)
# ---------------------------------------------------------------------------

def charon_station_library():
    """Charon Forge's station module, or None when it isn't installed."""
    for name, mod in list(sys.modules.items()):
        if name.endswith("charon_forge.builder.station_library") and hasattr(mod, "import_part"):
            return mod
    return None


def import_hangar(context, origin, show_roof, kind=STATION_KIND):
    """Bring in the station interior `kind` with the station's origin at
    `origin`. Returns the collection's name, or None."""
    lib = charon_station_library()
    if lib is None:
        return None
    collection, objects, _missing = lib.import_part(
        context, STATION_PART, kind, cursor=tuple(origin))
    for obj in objects:
        if obj.name.endswith(STATION_HIDE):
            obj.hide_set(True)
        elif obj.name.endswith(STATION_ROOF):
            obj.hide_set(not show_roof)
    return collection.name


def import_exterior(context, origin, kind):
    """Bring in the station exterior `kind` round the hangar (same origin).
    Returns the collection's name, or None ('NONE' or no Charon Forge)."""
    lib = charon_station_library()
    if lib is None or kind in (None, "", "NONE"):
        return None
    collection, _objects, _missing = lib.import_part(
        context, EXTERIOR_PART, kind, cursor=tuple(origin))
    return collection.name


def bring_in_station(context, state, settings, origin):
    """Import the chosen interior (and exterior) at `origin`, recording them
    in `state`. Failures are printed, not raised: the window still opens."""
    state["hangar_origin"] = list(origin)
    try:
        state["hangar"] = import_hangar(context, origin, settings.show_roof, settings.station)
        state["station"] = settings.station
    except Exception as exc:                      # noqa: BLE001
        print(f"{TITLE}: could not bring in the station hangar: {exc!r}")
    try:
        state["exterior"] = import_exterior(context, origin, settings.exterior)
    except Exception as exc:                      # noqa: BLE001
        print(f"{TITLE}: could not bring in the station exterior: {exc!r}")


def remove_hangar(name):
    collection = bpy.data.collections.get(name) if name else None
    if collection is None:
        return
    lib = charon_station_library()
    if lib is not None and hasattr(lib, "remove_station"):
        try:
            lib.remove_station(collection)
            return
        except Exception as exc:                      # noqa: BLE001
            print(f"{TITLE}: Charon Forge could not remove the hangar ({exc!r}); removing it directly")
    for obj in list(collection.all_objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.collections.remove(collection)


# ---------------------------------------------------------------------------
# The player's own camera settings, from the save pinned in the kitchen
# ---------------------------------------------------------------------------
# Where they live (checked on the user's Steam saves, 2026-11-18):
#  - the slot's save, CommonStateData near the top (first block):
#    UsesThirdPersonShipCam "Wh<", UsesThirdPersonCharacterCam "kPF",
#    UsesThirdPersonVehicleCam "wb:"
#  - accountdata.hg in the account folder (plain JSON + \0 on Steam), under
#    UserSettingsData "B89": CamerShakeStrength "rfa", HeadBob "mTk",
#    MotionBlurAmount "53F"
#  - the PC field of view (Flight / On Foot FoV) is not in the save: it is in
#    the game's Binaries/SETTINGS/TKGRAPHICSSETTINGS.MXML, found through
#    Steam's libraryfolders.vdf when it can be.
# All of it is read-only and shown in the report; the camera model is not
# changed by it (the screenshots matched FoV 95 whatever the Flight FoV).
GAME_FLAGS = {"third_person_ship": ("Wh<", "UsesThirdPersonShipCam"),
              "third_person_foot": ("kPF", "UsesThirdPersonCharacterCam"),
              "third_person_vehicle": ("wb:", "UsesThirdPersonVehicleCam")}
ACCOUNT_VALUES = {"camera_shake": ("rfa", "CamerShakeStrength"),
                  "head_bob": ("mTk", "HeadBob"),
                  "motion_blur": ("53F", "MotionBlurAmount")}
NMS_STEAM_APP = "No Man's Sky"
_game_cache = {}      # key (paths + mtimes) -> settings dict
_game_checked = [0.0, None, None]   # [time, scene pointer, result]: the report redraws often
GAME_RECHECK = 2.0    # seconds between looks at the files


def pinned_save(context):
    """(label, [slot files], account folder) of the save pinned in the
    kitchen: The Pass's target first, else the Base Builder's pin. None
    when nothing is pinned."""
    from pathlib import Path
    try:
        from . import the_pass
        s = the_pass._settings(context)
        if the_pass.has_target(s):
            files = [f for f in the_pass.target_files(s) if f.exists()]
            if files:
                return f"The Pass target, slot {s.slot}", files, files[0].parent
    except Exception:                                  # noqa: BLE001
        pass
    pin = getattr(context.scene, "nms_save_data", None)
    if pin is not None and getattr(pin, "pinned_base_check", False):
        paths = [Path(p) for p in (getattr(pin, "pinned_base_save_1", ""), getattr(pin, "pinned_base_save_2", ""))
                 if p and p != "None"]
        paths = [p for p in paths if p.suffix == ".hg" and p.exists()]
        if paths:
            return "Base Builder pin", paths, paths[0].parent
    return None


def _flag(text, keys):
    for k in keys:
        m = re.search(r'"' + re.escape(k) + r'"\s*:\s*(true|false)', text)
        if m:
            return m.group(1) == "true"
    return None


def _read_save_flags(path):
    """The third-person flags from the top of a save (one block, usually)."""
    from . import the_pass
    out = {k: None for k in GAME_FLAGS}
    buf = ""
    with open(path, "rb") as f:
        head = f.read(4)
        f.seek(0)
        if head and int.from_bytes(head, "little") == the_pass.MAGIC:
            blocks = the_pass._stream_blocks(f)
        else:                                          # an uncompressed save
            blocks = iter([f.read(1 << 20)])
        for block in blocks:
            buf += block.decode("utf-8", "replace")
            for name, keys in GAME_FLAGS.items():
                if out[name] is None:
                    out[name] = _flag(buf, keys)
            if all(v is not None for v in out.values()) or len(buf) > 4 * the_pass.CHUNK:
                break
    return out


def _read_account(path):
    """UserSettingsData values from accountdata.hg."""
    from . import the_pass
    from pathlib import Path
    raw = Path(path).read_bytes()
    if len(raw) >= 4 and int.from_bytes(raw[:4], "little") == the_pass.MAGIC:
        import io
        raw = b"".join(the_pass._stream_blocks(io.BytesIO(raw)))
    data = json.loads(raw.rstrip(b"\0").decode("utf-8", "replace"))
    us = data.get("B89") or data.get("UserSettingsData") or {}
    return {name: next((us[k] for k in keys if k in us), None) for name, keys in ACCOUNT_VALUES.items()}


def _steam_roots():
    from pathlib import Path
    import os
    roots = [Path("C:/Program Files (x86)/Steam"), Path("C:/Program Files/Steam"),
             Path.home() / "Library/Application Support/Steam", Path.home() / ".steam/steam",
             Path.home() / ".local/share/Steam"]
    if os.environ.get("ZK_STEAM_ROOT"):
        roots.insert(0, Path(os.environ["ZK_STEAM_ROOT"]))
    return [r for r in roots if r.is_dir()]


def graphics_settings_file():
    """Path of the game's TKGRAPHICSSETTINGS.MXML, or None."""
    from pathlib import Path
    for root in _steam_roots():
        libs = [root]
        try:
            vdf = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
            libs += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s*"([^"]+)"', vdf)]
        except OSError:
            pass
        for lib in libs:
            f = lib / "steamapps" / "common" / NMS_STEAM_APP / "Binaries" / "SETTINGS" / "TKGRAPHICSSETTINGS.MXML"
            if f.is_file():
                return f
    return None


def _read_fov(path):
    """{"flight_fov", "foot_fov"} from TKGRAPHICSSETTINGS.MXML."""
    from pathlib import Path
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    out = {"flight_fov": None, "foot_fov": None}
    for name, value in re.findall(r'name="(FoV\w*)"\s+value="([-\d.]+)"', text, re.I):
        low = name.lower()
        key = "flight_fov" if "ship" in low or "flight" in low else "foot_fov" if "foot" in low else None
        if key:
            out[key] = float(value)
    return out


def _mtime(p):
    try:
        return p.stat().st_mtime
    except OSError:
        return None


def game_camera(context):
    """The player's camera settings from the pinned save, cached until a
    file changes. None when nothing is pinned; values the files don't hold
    are None. "error" says why something couldn't be read."""
    pin = pinned_save(context)
    if pin is None:
        return None
    label, files, account = pin
    save = max(files, key=lambda f: _mtime(f) or 0)
    acc = account / "accountdata.hg"
    gfx = graphics_settings_file()
    key = (str(save), _mtime(save), str(acc), _mtime(acc), str(gfx), _mtime(gfx) if gfx else None)
    if key in _game_cache:
        return _game_cache[key]
    out = {"source": label, "save": save.name, "error": None}
    out.update({k: None for k in list(GAME_FLAGS) + list(ACCOUNT_VALUES) + ["flight_fov", "foot_fov"]})
    try:
        out.update(_read_save_flags(save))
    except Exception as exc:                           # noqa: BLE001
        out["error"] = f"save: {exc}"
    if acc.exists():
        try:
            out.update(_read_account(acc))
        except Exception as exc:                       # noqa: BLE001
            out["error"] = f"accountdata.hg: {exc}"
    if gfx is not None:
        try:
            out.update(_read_fov(gfx))
        except Exception as exc:                       # noqa: BLE001
            out["error"] = f"graphics settings: {exc}"
    _game_cache.clear()
    _game_cache[key] = out
    return out


def game_camera_soon(context):
    """game_camera, looked up at most every GAME_RECHECK seconds."""
    import time
    now, scene = time.monotonic(), context.scene.as_pointer()
    if _game_checked[1] != scene or now - _game_checked[0] > GAME_RECHECK:
        try:
            cam = game_camera(context)
        except Exception as exc:                       # noqa: BLE001
            cam = None
            print(f"{TITLE}: could not read the game's camera settings: {exc!r}")
        _game_checked[:] = [now, scene, cam]
    return _game_checked[2]


def game_camera_lines(cam, settings):
    """[(level, text)] for the report from game_camera()."""
    if cam is None:
        return []
    def onoff(v, yes, no):
        return "?" if v is None else yes if v else no
    lines = [('info', f"Your settings ({cam['source']}): ship camera "
                      f"{onoff(cam['third_person_ship'], 'third person', 'first person')}"
                      + (f", camera shake {cam['camera_shake']}" if cam['camera_shake'] is not None else "")
                      + (f", motion blur {cam['motion_blur']}" if cam['motion_blur'] is not None else ""))]
    if cam["flight_fov"] is not None:
        lines.append(('info', f"Your Flight FoV {cam['flight_fov']:g} (the corvette camera showed "
                              f"{settings.fov_min:g} in every screenshot, so the model keeps it)"))
    else:
        lines.append(('info', "Flight FoV isn't in the save (it is in the game's graphics settings, not found)"))
    if cam["third_person_ship"] is False:
        lines.append(('warn', "This save flies in first person: switch the ship camera to third person "
                              "in game to see this view"))
    if cam["error"]:
        lines.append(('warn', f"Couldn't read all camera settings ({cam['error']})"))
    return lines


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------

def _state(scene):
    raw = scene.get(STATE_PROP)
    return json.loads(raw) if raw else None


def is_open(context):
    return _state(context.scene) is not None


def _settings(context):
    return getattr(context.scene.ziggys_kitchen, KEY)


def update_view(context):
    """Point the window's camera from the current aim and settings."""
    state = _state(context.scene)
    if state is None:
        return
    settings = _settings(context)
    cam = bpy.data.objects.get(CAMERA_NAME)
    if cam is None:
        return
    lo, hi = Vector(state["ship_min"]), Vector(state["ship_max"])
    aim = Vector(settings.aim)
    eye, target, fov = camera_pose(camera_anchor(lo, hi, aim, settings), camera_size(lo, hi, aim), settings)
    direction = target - eye
    cam.matrix_world = Matrix.Translation(eye) @ direction.to_track_quat('-Z', 'Y').to_matrix().to_4x4()
    cam.data.angle = fov
    if state.get("hangar") or state.get("exterior"):
        blo, bhi = pad_bounds(lo, hi, aim)
        _move_hangar(_station_names(state), _hangar_origin(blo, bhi, int(settings.pad)), state)
    core.tag_redraw(context)


def _station_names(state):
    return [n for n in (state.get("hangar"), state.get("exterior")) if n]


def _hangar_origin(blo, bhi, pad_index):
    """Station origin that puts the chosen pad's center under the middle of
    the ship's bounds, its floor under the lowest part."""
    c = (blo + bhi) / 2
    return Vector((c.x, c.y, blo.z)) - PAD_CENTRES[pad_index]


def _move_hangar(names, origin, state):
    """Keep the hangar (and exterior) where the ship would land."""
    shift = origin - Vector(state["hangar_origin"])
    if shift.length < 1e-6:
        return
    for name in names:
        collection = bpy.data.collections.get(name)
        if collection is None:
            continue
        for obj in collection.all_objects:
            if obj.parent is None:
                obj.location += shift
    state["hangar_origin"] = list(origin)
    bpy.context.scene[STATE_PROP] = json.dumps(state)


def _on_settings_changed(_self, context):
    update_view(context)


def _on_station_changed(_self, context):
    """A different interior or exterior picked while the window is open:
    swap the station in place."""
    state = _state(context.scene)
    if state is None or charon_station_library() is None:
        return
    settings = _settings(context)
    if state.get("station", STATION_KIND) != settings.station or state.get("hangar") is None:
        remove_hangar(state.get("hangar"))
        state["hangar"] = None
    want_ext = None if settings.exterior == "NONE" else settings.exterior
    if state.get("exterior_kind") != want_ext:
        remove_hangar(state.get("exterior"))
        state["exterior"] = None
    origin = Vector(state.get("hangar_origin") or (0.0, 0.0, 0.0))
    if state.get("hangar_origin") is None:
        lo, hi = Vector(state["ship_min"]), Vector(state["ship_max"])
        blo, bhi = pad_bounds(lo, hi, Vector(settings.aim))
        origin = _hangar_origin(blo, bhi, int(settings.pad))
    if settings.show_hangar:
        if state.get("hangar") is None:
            try:
                state["hangar"] = import_hangar(context, origin, settings.show_roof, settings.station)
                state["station"] = settings.station
            except Exception as exc:              # noqa: BLE001
                print(f"{TITLE}: could not bring in the station hangar: {exc!r}")
        if state.get("exterior") is None and want_ext:
            try:
                state["exterior"] = import_exterior(context, origin, want_ext)
            except Exception as exc:              # noqa: BLE001
                print(f"{TITLE}: could not bring in the station exterior: {exc!r}")
    state["exterior_kind"] = want_ext if state.get("exterior") else None
    state["hangar_origin"] = list(origin)
    context.scene[STATE_PROP] = json.dumps(state)
    update_view(context)


def open_window(context, settings):
    """Start: remember the view, find or suggest the aim, set up the camera
    (and hangar). Returns a message."""
    scene = context.scene
    parts = ship_parts(scene)
    if not parts:
        raise RuntimeError("No ship parts found (objects with an ObjectID)")
    lo, hi = ship_bounds(parts)
    paragon = find_paragon(scene)
    if paragon is not None:
        aim = paragon.matrix_world.translation.copy()
        how = f"aimed at {paragon.name}"
    else:
        aim = (lo + hi) / 2
        how = "no U_PARAGON yet: aimed at the ship's center"

    state = capture_view(context)
    state.update({"ship_min": list(lo), "ship_max": list(hi),
                  "paragon": paragon.name if paragon else None,
                  "start_aim": list(aim), "hangar": None})

    cam_data = bpy.data.cameras.new(CAMERA_NAME)
    cam_data.sensor_fit = 'HORIZONTAL'
    cam_data.clip_start = 0.1
    cam_data.clip_end = 5000.0
    cam = bpy.data.objects.new(CAMERA_NAME, cam_data)
    scene.collection.objects.link(cam)
    cam.hide_select = True
    scene.camera = cam

    centre = hull_centre(parts)
    state["hull_centre"] = list(centre)
    state["outliers"] = outliers(parts, centre)
    state["station"] = settings.station
    if settings.show_hangar and charon_station_library() is not None:
        blo, bhi = pad_bounds(lo, hi, aim)
        bring_in_station(context, state, settings, _hangar_origin(blo, bhi, int(settings.pad)))
        state["exterior_kind"] = settings.exterior if state.get("exterior") else None

    scene[STATE_PROP] = json.dumps(state)
    settings.aim = aim
    update_view(context)

    area, space, rv3d = _view3d(context)
    if rv3d is not None:
        rv3d.view_perspective = 'CAMERA'
        rv3d.view_camera_zoom = 0.0
        rv3d.view_camera_offset = (0.0, 0.0)
        space.lock_camera = False
        space.clip_end = max(space.clip_end, 5000.0)
    return how


def close_window(context, commit):
    """Finish: optionally leave U_PARAGON at the aim, then put everything back.
    Returns a message."""
    scene = context.scene
    state = _state(scene)
    if state is None:
        return "Not open"
    settings = _settings(context)
    msg = "Canceled: view restored"
    if commit:
        msg = place_paragon(context, Vector(settings.aim), state.get("paragon"))

    cam = bpy.data.objects.get(CAMERA_NAME)
    if cam is not None:
        data = cam.data
        bpy.data.objects.remove(cam, do_unlink=True)
        if data is not None and data.users == 0:
            bpy.data.cameras.remove(data)
    remove_hangar(state.get("hangar"))
    remove_hangar(state.get("exterior"))
    del scene[STATE_PROP]
    restore_view(context, state)
    core.tag_redraw(context)
    return msg


def place_paragon(context, aim, name):
    """Move the existing U_PARAGON to `aim`, or add one there with the NMS
    Base Builder."""
    paragon = bpy.data.objects.get(name) if name else find_paragon(context.scene)
    if paragon is not None:
        mw = paragon.matrix_world.copy()
        mw.translation = aim
        paragon.matrix_world = mw
        return f"Moved {paragon.name} to {_fmt(aim)}"
    if not hasattr(bpy.ops.object, "list_build_operator"):
        raise RuntimeError("Placing U_PARAGON needs the NMS Base Builder add-on")
    core.deselect_all(context.view_layer)
    context.view_layer.objects.active = None
    before = set(bpy.data.objects)
    result = bpy.ops.object.list_build_operator(part_id=PARAGON_ID)
    if 'FINISHED' not in result:
        raise RuntimeError("The Base Builder could not add U_PARAGON")
    new = [o for o in bpy.data.objects if o not in before and o.get("ObjectID") == PARAGON_ID]
    paragon = new[0] if new else context.view_layer.objects.active
    if paragon is None:
        raise RuntimeError("U_PARAGON was not created")
    mw = paragon.matrix_world.copy()
    mw.translation = aim
    paragon.matrix_world = mw
    return f"Placed {paragon.name} at {_fmt(aim)}"


def _fmt(v):
    return "(" + ", ".join(f"{c:.2f}" for c in v) + ")"


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

class ZK_PG_corvette_camera(bpy.types.PropertyGroup):
    aim: FloatVectorProperty(
        name="Paragon", subtype='TRANSLATION', unit='LENGTH', size=3,
        description="Where U_PARAGON goes: the point the corvette camera follows",
        update=_on_settings_changed)
    step: FloatProperty(
        name="Step", description="How far each arrow button moves the paragon",
        default=1.0, min=0.01, soft_max=10.0, unit='LENGTH')
    speed: FloatProperty(
        name="Flight Speed", subtype='FACTOR', min=0.0, max=1.0, default=0.0,
        description="Slow (0) to full speed (1): the camera pulls back, rises and widens with speed",
        update=_on_settings_changed)
    pad: EnumProperty(
        name="Pad", description="Which of the hangar's four landing pads the ship lands on "
        "(pad 1 is nearest the launch tube, pad 4 nearest the back of the station)",
        items=[(str(i), f"Pad {i + 1}", f"Landing pad {i + 1}") for i in range(4)],
        default='1', update=_on_settings_changed)
    follow: EnumProperty(
        name="Camera Follows",
        items=[('BOUNDS', "Ship Center", "The middle of the ship's bounds (all parts, the paragon too). "
                "Matches in-game screenshots: raising the paragon 10 m raised the view about 1.3 m"),
               ('PARAGON', "Paragon", "The U_PARAGON part itself")],
        default='BOUNDS', update=_on_settings_changed)
    distance_scale: FloatProperty(
        name="Distance Scale", min=0.1, max=2.0, default=0.78,
        description="Scales the camera's back distance (calibrated from in-game screenshots)",
        update=_on_settings_changed)
    height_scale: FloatProperty(
        name="Height Scale", min=0.0, max=3.0, default=0.5,
        description="Scales the camera's height above the aim (calibrated from in-game screenshots)",
        update=_on_settings_changed)
    lift_extra: FloatProperty(
        name="Extra Aim Lift", default=4.4, soft_min=-10.0, soft_max=10.0, unit='LENGTH',
        description="Raises the point the camera looks at (calibrated from in-game screenshots)",
        update=_on_settings_changed)
    show_dpad: BoolProperty(
        name="D-pad", description="Show the on-screen D-pad (drag it by its top bar)",
        default=True, update=lambda self, ctx: core.tag_redraw(ctx))
    show_hud: BoolProperty(
        name="Heads-up", description="Show the readings and warnings in the viewport",
        default=True, update=lambda self, ctx: core.tag_redraw(ctx))
    show_hangar: BoolProperty(
        name="Station Hangar",
        description="Bring in a space station hangar (Charon Forge) and land the ship on its pad",
        default=True)
    station: EnumProperty(
        name="Hangar", items=INTERIOR_KINDS, default=STATION_KIND,
        description="Which Charon Forge station interior to land in. Floor, pads and walls are the "
                    "same in all three; the roof differs (its height is checked over the ship's width)",
        update=_on_station_changed)
    exterior: EnumProperty(
        name="Exterior", items=EXTERIOR_KINDS, default="NONE",
        description="A Charon Forge station exterior round the hangar: shows what the camera sees "
                    "when it ends up outside the hangar (e.g. below the floor)",
        update=_on_station_changed)
    show_roof: BoolProperty(
        name="Hangar Roof", description="Show the hangar's roof (it can block a high camera)",
        default=False, update=lambda self, ctx: _toggle_roof(ctx, self.show_roof))
    show_overlay: BoolProperty(
        name="Pad Outline", description="Draw the pad and the ship's footprint",
        default=True, update=lambda self, ctx: core.tag_redraw(ctx))

    # Camera model (CorvetteFollowCam, GCCAMERAGLOBALS)
    back_min: FloatProperty(name="Back (slow)", default=28.0, unit='LENGTH', update=_on_settings_changed)
    back_max: FloatProperty(name="Back (fast)", default=40.0, unit='LENGTH', update=_on_settings_changed)
    up_min: FloatProperty(name="Up (slow)", default=2.0, unit='LENGTH', update=_on_settings_changed)
    up_max: FloatProperty(name="Up (fast)", default=10.0, unit='LENGTH', update=_on_settings_changed)
    offset_y_slow: FloatProperty(name="Aim Lift (slow)", default=2.0, unit='LENGTH', update=_on_settings_changed)
    offset_y: FloatProperty(name="Aim Lift", default=8.0, unit='LENGTH', update=_on_settings_changed)
    offset_z_flat: FloatProperty(name="Aim Ahead", default=4.0, unit='LENGTH', update=_on_settings_changed)
    fov_min: FloatProperty(name="FoV (slow)", default=95.0, min=10.0, max=170.0, update=_on_settings_changed,
                           description="Horizontal. Screenshots match the game's 95, not the Flight FoV option")
    fov_max: FloatProperty(name="FoV (fast)", default=115.0, min=10.0, max=170.0, update=_on_settings_changed)
    size_min: FloatVectorProperty(name="Min Ship Size", size=3, default=(6.0, 4.0, 10.0),
                                  description="Width, height, length (NMS axes)", update=_on_settings_changed)
    size_max: FloatVectorProperty(name="Max Ship Size", size=3, default=(48.0, 20.0, 48.0),
                                  description="Width, height, length (NMS axes)", update=_on_settings_changed)
    size_offset: FloatVectorProperty(name="Max Size Offset", size=3, default=(0.0, 5.0, 18.0),
                                     description="Extra side, up and back distance for the largest ships",
                                     update=_on_settings_changed)


def _toggle_roof(context, shown):
    state = _state(context.scene)
    collection = bpy.data.collections.get(state["hangar"]) if state and state.get("hangar") else None
    if collection is None:
        return
    for obj in collection.all_objects:
        if obj.name.endswith(STATION_ROOF):
            obj.hide_set(not shown)


def clear_report(context):
    """Switching to another tool closes the window and restores the view."""
    if is_open(context):
        close_window(context, commit=False)


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class ZK_OT_kw_open(bpy.types.Operator):
    """Remember the current view and look through the corvette's third-person
    camera, aimed at U_PARAGON (or a suggested spot)"""
    bl_idname = "view3d.zk_kw_open"
    bl_label = "Open Kitchen Window"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and not is_open(context)

    def execute(self, context):
        settings = _settings(context)
        try:
            how = open_window(context, settings)
        except RuntimeError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        if settings.show_dpad:
            ensure_pad(context, restart=True)
        self.report({'INFO'}, f"{TITLE}: {how}")
        return {'FINISHED'}


STEPS = (0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0)
# seen from behind (the camera looks along -Y), screen right is -X
DIRECTIONS = {'LEFT': (1, 0, 0), 'RIGHT': (-1, 0, 0), 'FORWARD': (0, -1, 0),
              'BACK': (0, 1, 0), 'UP': (0, 0, 1), 'DOWN': (0, 0, -1)}


def nudge(context, direction):
    settings = _settings(context)
    settings.aim = Vector(settings.aim) + Vector(DIRECTIONS[direction]) * settings.step


def reset_aim(context):
    state = _state(context.scene)
    if state is not None:
        _settings(context).aim = state["start_aim"]


def _window_area(context):
    """The Kitchen Window's own 3D viewport (the one it opened in), or the
    first 3D viewport on the screen."""
    state = _state(context.scene) or {}
    areas = [a for a in (context.screen.areas if context.screen else ()) if a.type == 'VIEW_3D']
    for a in areas:
        if a.as_pointer() == state.get("area"):
            return a
    return areas[0] if areas else None


def third_person_view(context):
    """Back to the game camera's view, however the viewport was moved
    (orbit, pan, zoom, numpad views, fly/walk, view selected...)."""
    global _fill_job
    _fill_job = None
    cam = bpy.data.objects.get(CAMERA_NAME)
    if cam is None:
        return False
    context.scene.camera = cam
    update_view(context)    # also undoes any move of the camera itself (Lock Camera to View)
    area = _window_area(context)
    if area is None:
        return True
    space = area.spaces.active
    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
    space.lock_camera = False
    for rv3d in [space.region_3d] + list(getattr(space, "region_quadviews", []) or []):
        if rv3d.view_perspective != 'CAMERA' and region is not None and not bpy.app.background \
                and getattr(context, "window", None) is not None:
            try:
                with context.temp_override(area=area, region=region, space_data=space):
                    bpy.ops.view3d.view_camera()
            except RuntimeError:
                pass
        rv3d.view_perspective = 'CAMERA'   # in case the operator couldn't run
        rv3d.view_camera_zoom = 0.0
        rv3d.view_camera_offset = (0.0, 0.0)
        break
    area.tag_redraw()
    core.tag_redraw(context)
    return True


class ZK_OT_kw_nudge(bpy.types.Operator):
    """Move the paragon (and so the view) one step"""
    bl_idname = "view3d.zk_kw_nudge"
    bl_label = "Move View"
    bl_options = {'INTERNAL'}

    direction: EnumProperty(items=[
        ('LEFT', "Left", "Move the paragon to the ship's left as seen from behind (+X)"),
        ('RIGHT', "Right", "Move the paragon to the ship's right as seen from behind (-X)"),
        ('FORWARD', "Forward", "Move the paragon towards the nose (-Y)"),
        ('BACK', "Back", "Move the paragon towards the tail (+Y)"),
        ('UP', "Up", "Move the paragon up (+Z)"),
        ('DOWN', "Down", "Move the paragon down (-Z)"),
    ])

    @classmethod
    def description(cls, context, properties):
        return {'LEFT': "Move the paragon to the ship's left as seen from behind (+X)",
                'RIGHT': "Move the paragon to the ship's right as seen from behind (-X)",
                'FORWARD': "Move the paragon towards the nose (-Y, NMS forward)",
                'BACK': "Move the paragon towards the tail (+Y)",
                'UP': "Move the paragon up (+Z)", 'DOWN': "Move the paragon down (-Z)"}[properties.direction]

    @classmethod
    def poll(cls, context):
        return is_open(context)

    def execute(self, context):
        nudge(context, self.direction)
        return {'FINISHED'}


class ZK_OT_kw_reset(bpy.types.Operator):
    """Put the paragon back where it was when the window opened"""
    bl_idname = "view3d.zk_kw_reset"
    bl_label = "Reset Aim"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return is_open(context)

    def execute(self, context):
        reset_aim(context)
        return {'FINISHED'}


class ZK_OT_kw_view(bpy.types.Operator):
    """Back to the third-person view (after orbiting or zooming the viewport)"""
    bl_idname = "view3d.zk_kw_view"
    bl_label = "3PV"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return is_open(context)

    def execute(self, context):
        return {'FINISHED'} if third_person_view(context) else {'CANCELLED'}


# Fill: zoom the camera view so the game screen fills the viewport. The
# frame's size on screen goes with Blender's zoom factor
# ((sqrt 2 + zoom / 50)^2 / 4) and its centre with the camera offset times
# that factor; the first guess uses Blender's own constants, then the
# frame actually drawn is measured (draw_hud) and the zoom and offset
# corrected until it sits within a pixel or two.
FILL_MARGIN = 3.0       # px left round the frame so its edge stays visible
FILL_TRIES = 6
_fill_job = None        # {"area": pointer, "tries": n, "ax", "ay"} while fitting


def _zoom_to_fac(zoom):
    return (math.sqrt(2.0) + zoom / 50.0) ** 2 / 4.0


def _fac_to_zoom(fac):
    return max(-30.0, min(600.0, 50.0 * (2.0 * math.sqrt(max(fac, 1e-6)) - math.sqrt(2.0))))


def _frame_aspect(scene):
    r = scene.render
    return (r.resolution_x * r.pixel_aspect_x) / max(1e-6, r.resolution_y * r.pixel_aspect_y)


def _fill_target(context, area, region, aspect):
    """(center x, center y, width) the frame should have, in region pixels:
    as large as fits in the part of the viewport no panel covers."""
    x0, y0, x1, y1 = _clear_bounds(context, region, area)
    w = max(10.0, min(x1 - x0, (y1 - y0) * aspect) - 2 * FILL_MARGIN)
    return (x0 + x1) / 2, (y0 + y1) / 2, w


def fill_screen(context):
    """Third-person view, zoomed so the game screen fills the viewport."""
    global _fill_job
    if not third_person_view(context):
        return False
    area = _window_area(context)
    region = next((r for r in area.regions if r.type == 'WINDOW'), None) if area else None
    if region is None:
        return True
    rv3d = area.spaces.active.region_3d
    cx, cy, w = _fill_target(context, area, region, _frame_aspect(context.scene))
    # first guess (horizontal sensor fit: frame width = region width * fac / 1.25)
    fac = w * 1.25 / max(1, region.width)
    ax, ay = -2.0 * region.width, -2.0 * region.height
    rv3d.view_camera_zoom = _fac_to_zoom(fac)
    fac = _zoom_to_fac(rv3d.view_camera_zoom)
    rv3d.view_camera_offset = ((cx - region.width / 2) / (ax * fac), (cy - region.height / 2) / (ay * fac))
    _fill_job = {"area": area.as_pointer(), "tries": 0, "ax": ax, "ay": ay}
    area.tag_redraw()
    return True


def _fill_check(context, area, region, rv3d, rect):
    """From draw_hud: compare the frame as drawn (x0, y0, x1, y1) with where
    it should be and, if it is off, correct it on a timer (not mid-draw)."""
    global _fill_job
    job = _fill_job
    if job is None or area is None or area.as_pointer() != job["area"]:
        return
    x0, y0, x1, y1 = rect
    w, h = x1 - x0, y1 - y0
    if w < 1 or h < 1:
        _fill_job = None
        return
    cx, cy, tw = _fill_target(context, area, region, w / h)
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    if (abs(w - tw) < 1.5 and abs(mx - cx) < 1.5 and abs(my - cy) < 1.5) or job["tries"] >= FILL_TRIES:
        _fill_job = None
        return
    job["tries"] += 1
    fac = _zoom_to_fac(rv3d.view_camera_zoom)
    ox, oy = rv3d.view_camera_offset
    # learn how far the centre moves per unit of offset (scaled by fac)
    if abs(ox * fac) > 1e-4 and abs(mx - region.width / 2) > 0.5:
        job["ax"] = (mx - region.width / 2) / (ox * fac)
    if abs(oy * fac) > 1e-4 and abs(my - region.height / 2) > 0.5:
        job["ay"] = (my - region.height / 2) / (oy * fac)
    new_zoom = _fac_to_zoom(fac * tw / w)
    new_fac = _zoom_to_fac(new_zoom)
    new_off = ((cx - region.width / 2) / (job["ax"] * new_fac), (cy - region.height / 2) / (job["ay"] * new_fac))
    pointer = job["area"]

    def apply():
        global _fill_job
        for win in bpy.context.window_manager.windows:
            for a in win.screen.areas:
                if a.as_pointer() == pointer and a.type == 'VIEW_3D':
                    r3 = a.spaces.active.region_3d
                    if r3.view_perspective == 'CAMERA':
                        r3.view_camera_zoom = new_zoom
                        r3.view_camera_offset = new_off
                        a.tag_redraw()
                        return None
        _fill_job = None
        return None
    bpy.app.timers.register(apply, first_interval=0.0)


class ZK_OT_kw_fill(bpy.types.Operator):
    """Third-person view, zoomed so the game screen fills the viewport (seen at the size the game shows it, the perspective looks as it does in game). 3PV goes back to the normal size"""
    bl_idname = "view3d.zk_kw_fill"
    bl_label = "Fill"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return is_open(context)

    def execute(self, context):
        return {'FINISHED'} if fill_screen(context) else {'CANCELLED'}


PAD_LABELS = {'UP': "Forward", 'DOWN': "Back", 'FACE_TOP': "Raise", 'FACE_BOTTOM': "Lower",
              'CENTER': "R", 'VIEW': "3PV", 'FILL': "FILL", 'COMMIT': "COMMIT VIEW"}
PAD_ACTIONS = {'UP': 'FORWARD', 'DOWN': 'BACK', 'LEFT': 'LEFT', 'RIGHT': 'RIGHT',
               'FACE_TOP': 'UP', 'FACE_BOTTOM': 'DOWN'}
_pad = dpad.DPad(PAD_LABELS)
_pad_running = False
_pad_gen = 0        # each start bumps it; an older modal that sees a newer one ends itself


def _pad_region(context, event):
    """The window region of the Kitchen Window's viewport when the mouse is
    over it (and not over its sidebar or toolbar), else None."""
    state = _state(context.scene)
    if state is None or context.screen is None:
        return None
    for area in context.screen.areas:
        if area.type != 'VIEW_3D' or ("area" in state and area.as_pointer() != state["area"]):
            continue
        inside = lambda r: r.x <= event.mouse_x < r.x + r.width and r.y <= event.mouse_y < r.y + r.height  # noqa: E731
        if any(r.type in {'UI', 'TOOLS', 'HEADER', 'TOOL_HEADER'} and r.width > 1 and inside(r) for r in area.regions):
            return None
        for r in area.regions:
            if r.type == 'WINDOW' and inside(r):
                return r
    return None


class ZK_OT_kw_pad(bpy.types.Operator):
    """Runs the on-screen D-pad while the window is open"""
    bl_idname = "view3d.zk_kw_pad"
    bl_label = "Kitchen Window D-pad"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        global _pad_running, _pad_gen
        _pad_gen += 1
        self.gen = _pad_gen
        _pad_running = True
        _pad.pos = None
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _done(self):
        global _pad_running
        _pad_running = False
        _pad.hover = _pad.pressed = _pad.dragging = None
        return {'FINISHED'}

    def modal(self, context, event):
        if getattr(self, "gen", -1) != _pad_gen:
            return {'FINISHED'}          # a newer D-pad took over
        if not is_open(context):
            return self._done()
        try:
            return self._handle(context, event)
        except Exception as exc:     # noqa: BLE001  keep the pad alive whatever happens
            import traceback
            traceback.print_exc()
            self.report({'WARNING'}, f"{TITLE} D-pad: {exc}")
            _pad.pressed = _pad.dragging = None
            return {'PASS_THROUGH'}

    def _handle(self, context, event):
        settings = _settings(context)
        if not settings.show_dpad:
            _pad.hover = _pad.pressed = _pad.dragging = None
            return {'PASS_THROUGH'}
        region = _pad_region(context, event)
        if _pad.dragging is not None:
            if event.type == 'MOUSEMOVE' and region is not None:
                _pad.drag_to(event.mouse_x - region.x, event.mouse_y - region.y)
                core.tag_redraw(context)
                return {'RUNNING_MODAL'}
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                _pad.dragging = None
                return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and _pad.pressed is not None:
            # Commit acts on release over the button, so a slip can be dragged off it
            key = _pad.hit(event.mouse_x - region.x, event.mouse_y - region.y) if region is not None else None
            was = _pad.pressed
            _pad.pressed = None
            core.tag_redraw(context)
            if was == 'COMMIT' and key == 'COMMIT':
                commit_view(context)
                return {'RUNNING_MODAL'}
            return {'PASS_THROUGH'} if key is None else {'RUNNING_MODAL'}
        if region is None:
            if _pad.hover is not None:
                _pad.hover = None
                core.tag_redraw(context)
            return {'PASS_THROUGH'}
        mx, my = event.mouse_x - region.x, event.mouse_y - region.y
        key = _pad.hit(mx, my)
        if event.type == 'MOUSEMOVE':
            new = key if key not in (None, 'PLATE', 'BAR') else None
            if new != _pad.hover:
                _pad.hover = new
                core.tag_redraw(context)
            return {'PASS_THROUGH'}
        if key is None:
            return {'PASS_THROUGH'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if key in ('BAR', 'PLATE'):
                _pad.start_drag(mx, my)
            elif key == 'VIEW':
                third_person_view(context)
            elif key == 'FILL':
                fill_screen(context)
            elif key == 'COMMIT':
                _pad.pressed = key          # commits on release (see above)
            elif key == 'CENTER':
                _pad.pressed = key
                reset_aim(context)
            else:
                _pad.pressed = key
                nudge(context, PAD_ACTIONS[key])
            core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            _pad.pressed = None
            core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            i = min(range(len(STEPS)), key=lambda k: abs(STEPS[k] - settings.step))
            i = min(i + 1, len(STEPS) - 1) if event.type == 'WHEELUPMOUSE' else max(i - 1, 0)
            settings.step = STEPS[i]
            core.tag_redraw(context)
            return {'RUNNING_MODAL'}
        if event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE'}:
            return {'RUNNING_MODAL'}   # keep clicks on the pad off the scene
        return {'PASS_THROUGH'}


def ensure_pad(context, restart=False):
    if (restart or not _pad_running) and context.window is not None:
        try:
            bpy.ops.view3d.zk_kw_pad('INVOKE_DEFAULT')
        except RuntimeError as exc:
            print(f"{TITLE}: D-pad could not start: {exc}")


class ZK_OT_kw_dpad(bpy.types.Operator):
    """Show or hide the on-screen D-pad (drag it by its top bar; scroll over it to change the step)"""
    bl_idname = "view3d.zk_kw_dpad"
    bl_label = "D-pad"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return is_open(context)

    def execute(self, context):
        settings = _settings(context)
        settings.show_dpad = not settings.show_dpad
        if settings.show_dpad:
            _pad.pos = None
            ensure_pad(context, restart=True)
        core.tag_redraw(context)
        return {'FINISHED'}


def select_outliers(context, names, extend=False):
    """Select the outlying parts `names` (all of them with an empty list);
    extend toggles them in the current selection. Returns (selected, hidden)."""
    state = _state(context.scene) or {}
    listed = [n for n, _d in state.get("outliers", [])]
    names = names or listed
    objs = [context.scene.objects.get(n) for n in names]
    objs = [o for o in objs if o is not None]
    if not extend:
        core.deselect_all(context.view_layer)
    hidden, done = 0, 0
    toggle = extend and len(objs) == 1
    for o in objs:
        if not o.visible_get(view_layer=context.view_layer):
            hidden += 1
            continue
        o.select_set(not o.select_get() if toggle else True)
        done += 1
    if objs and objs[0].select_get():
        context.view_layer.objects.active = objs[0]
    core.tag_redraw(context)
    return done, hidden


class ZK_OT_kw_select_outlier(bpy.types.Operator):
    """Select this outlying part (Shift+click adds it to or takes it out of the selection). Its line from the ship's middle shows where it is"""
    bl_idname = "view3d.zk_kw_select_outlier"
    bl_label = "Select Outlying Part"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    name: bpy.props.StringProperty(options={'HIDDEN'})
    extend: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        if not properties.name:
            return "Select every outlying part listed"
        return ("Select this outlying part (Shift+click adds it to or takes it out of the selection). "
                "A line from the ship's middle shows where it is")

    @classmethod
    def poll(cls, context):
        return is_open(context)

    def invoke(self, context, event):
        self.extend = event.shift or event.ctrl
        return self.execute(context)

    def execute(self, context):
        done, hidden = select_outliers(context, [self.name] if self.name else [], self.extend)
        if hidden:
            self.report({'WARNING'}, f"{hidden} hidden part{'s' if hidden != 1 else ''} can't be selected: show "
                                     "them first")
        return {'FINISHED'}


class ZK_OT_kw_frame_outliers(bpy.types.Operator):
    """Zoom the viewport to the selected outlying parts (3PV goes back to the game view)"""
    bl_idname = "view3d.zk_kw_frame_outliers"
    bl_label = "Frame Outlying Parts"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return is_open(context)

    def execute(self, context):
        state = _state(context.scene) or {}
        listed = {n for n, _d in state.get("outliers", [])}
        if not any(o.name in listed for o in context.selected_objects):
            select_outliers(context, [])
        area = _window_area(context)
        region = next((r for r in area.regions if r.type == 'WINDOW'), None) if area else None
        if region is None or bpy.app.background:
            return {'FINISHED'}
        global _fill_job
        _fill_job = None
        with context.temp_override(area=area, region=region, space_data=area.spaces.active):
            bpy.ops.view3d.view_selected()
        return {'FINISHED'}


def commit_view(context):
    """Commit from the D-pad: leave the paragon here and close (as the panel's Commit View)."""
    try:
        return bpy.ops.view3d.zk_kw_close('EXEC_DEFAULT', commit=True)
    except RuntimeError as exc:
        print(f"{TITLE}: Commit View failed: {exc}")
        return {'CANCELLED'}


class ZK_OT_kw_report_place(bpy.types.Operator):
    """Show the readings and warnings in the viewport or in this panel"""
    bl_idname = "view3d.zk_kw_report_place"
    bl_label = "Move Report"

    def execute(self, context):
        s = _settings(context)
        s.show_hud = not s.show_hud
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_kw_close(bpy.types.Operator):
    """Close the window and return to your working view"""
    bl_idname = "view3d.zk_kw_close"
    bl_label = "Close Kitchen Window"
    bl_options = {'REGISTER', 'UNDO'}

    commit: BoolProperty(default=False, options={'HIDDEN'})

    @classmethod
    def description(cls, context, properties):
        return ("Leave U_PARAGON here (placing one with the Base Builder if there is none) "
                "and return to your working view") if properties.commit else \
            "Change nothing and return to your working view"

    @classmethod
    def poll(cls, context):
        return is_open(context)

    def execute(self, context):
        try:
            msg = close_window(context, self.commit)
        except RuntimeError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, f"{TITLE}: {msg}")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Overlay: pad, footprint, paragon
# ---------------------------------------------------------------------------

_draw_handle = None


def draw_overlay():
    context = bpy.context
    scene = getattr(context, "scene", None)
    if scene is None or STATE_PROP not in scene:
        return
    settings = _settings(context)
    state = _state(scene)
    _draw_outlier_lines(scene, state)
    if not settings.show_overlay:
        return
    aim = Vector(settings.aim)
    lo, hi = pad_bounds(Vector(state["ship_min"]), Vector(state["ship_max"]), aim)
    c = (lo + hi) / 2
    z = lo.z + 0.05
    px, py = PAD_HALF

    def rect(x0, x1, y0, y1):
        q = [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
        return [p for i in range(4) for p in (q[i], q[(i + 1) % 4])]

    fit = landing(lo, hi, int(settings.pad), settings.station)
    bad = fit["walls"] or fit["roof"] or fit["back"] or fit["front"]
    over = fit["pad_over_x"] or fit["pad_over_y"]
    colour = (1.0, 0.25, 0.2, 0.95) if bad else (1.0, 0.75, 0.2, 0.9) if over else (0.3, 1.0, 0.4, 0.9)
    core.draw_lines(rect(c.x - px, c.x + px, c.y - py, c.y + py), (0.3, 0.9, 1.0, 0.8), 2.0, depth=False)
    core.draw_lines(rect(lo.x, hi.x, lo.y, hi.y), colour, 2.0, depth=False)
    # hangar side walls and the back of the station
    w, back = HANGAR_HALF_WIDTH, c.y + fit["back_room"]
    core.draw_lines([(c.x - w, c.y - 150, z), (c.x - w, back, z), (c.x + w, c.y - 150, z), (c.x + w, back, z),
                     (c.x - w, back, z), (c.x + w, back, z)], (1.0, 0.4, 0.9, 0.6), 1.5, depth=False)
    r = pivot_radius(lo, hi)
    ring = [(c.x + r * math.cos(a * math.pi / 32), c.y + r * math.sin(a * math.pi / 32), z) for a in range(64)]
    core.draw_lines([p for i in range(0, 64, 2) for p in (ring[i], ring[i + 1])], (0.8, 0.6, 1.0, 0.5), 1.0, depth=False)
    s = 1.5
    cross = [(aim.x - s, aim.y, aim.z), (aim.x + s, aim.y, aim.z), (aim.x, aim.y - s, aim.z),
             (aim.x, aim.y + s, aim.z), (aim.x, aim.y, aim.z - s), (aim.x, aim.y, aim.z + s)]
    core.draw_lines(cross, (1.0, 1.0, 1.0, 1.0), 3.0, depth=False)
    _labels[:] = [
        ((c.x - px, c.y - py, z), f"Pad {int(settings.pad) + 1} ({px * 2:.0f} m)", (0.3, 0.9, 1.0, 1.0)),
        ((lo.x, hi.y, z), "Ship footprint (all parts)", colour),
        ((aim.x, aim.y, aim.z + s), "Paragon", (1.0, 1.0, 1.0, 1.0)),
        ((c.x + w, c.y - 140, z), "Hangar wall", (1.0, 0.4, 0.9, 1.0)),
        ((c.x, back, z), "Back of station", (1.0, 0.4, 0.9, 1.0)),
        ((c.x + r, c.y, z), "Turn sweep", (0.8, 0.6, 1.0, 1.0)),
    ]


_labels = []        # [(world point, text, colour)] filled by draw_overlay
_outlier_labels = []   # the same for the selected outlying parts (drawn even with the outline off)


def picked_outliers(scene, state):
    """[(center, name, distance)] of the listed outlying parts now selected."""
    out = []
    for name, d in state.get("outliers", []):
        obj = scene.objects.get(name)
        if obj is not None and obj.select_get():
            mw = obj.matrix_world
            out.append((sum((mw @ Vector(b) for b in obj.bound_box), Vector()) / 8, name, d))
    return out


def _draw_outlier_lines(scene, state):
    """A line from the hull's middle to each selected outlying part, so it
    can be found from the game view."""
    picked = picked_outliers(scene, state)
    hull = Vector(state.get("hull_centre") or (0.0, 0.0, 0.0))
    if picked:
        core.draw_lines([p for q, _n, _d in picked for p in (tuple(hull), tuple(q))],
                        (1.0, 0.55, 0.1, 0.95), 2.5, depth=False)
    _outlier_labels[:] = [((q.x, q.y, q.z), f"{n}  {d:.0f} m", (1.0, 0.65, 0.2, 1.0)) for q, n, d in picked]


def _hud_origin(context, region, ui):
    """Top-left corner for the readout: right of the toolbar and below the
    header and Blender's own viewport text, when those overlap the view."""
    x = 20 * ui
    top = region.height
    area = getattr(context, "area", None)
    overlap = context.preferences.system.use_region_overlap
    if area is not None and overlap:
        for r in area.regions:
            if r.type == 'TOOLS' and r.width > 1 and r.x <= region.x + 2:
                x = max(x, r.width + 12 * ui)
            if r.type in {'HEADER', 'TOOL_HEADER'} and r.height > 1 and r.y >= region.y + region.height - r.height - 2:
                top -= r.height
    # Blender's text (view name, collection, messages) takes ~3 lines
    return x, top - 78 * ui
_hud_handle = None


def draw_hud():
    """Labels on the outlines and a heads-up block of readings (POST_PIXEL)."""
    import blf
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    context = bpy.context
    scene = getattr(context, "scene", None)
    region, rv3d = context.region, context.region_data
    if scene is None or STATE_PROP not in scene or region is None or rv3d is None:
        return
    settings = _settings(context)
    state = _state(scene)
    font = 0
    ui = max(context.preferences.system.ui_scale, 0.5)
    size = int(12 * ui)
    blf.size(font, size)

    def text(x, y, msg, colour):
        blf.color(font, 0.0, 0.0, 0.0, 0.8)
        blf.position(font, x + 1, y - 1, 0)
        blf.draw(font, msg)
        blf.color(font, *colour)
        blf.position(font, x, y, 0)
        blf.draw(font, msg)

    frame_corner = None
    for point, msg, colour in _outlier_labels + (_labels if settings.show_overlay else []):
        xy = location_3d_to_region_2d(region, rv3d, point)
        if xy is not None:
            text(xy.x + 4, xy.y + 4, msg, colour)
    # the game's screen: the camera frame
    cam = bpy.data.objects.get(CAMERA_NAME)
    if cam is not None and rv3d.view_perspective == 'CAMERA':
        frame = [cam.matrix_world @ v for v in cam.data.view_frame(scene=scene)]
        pts = [location_3d_to_region_2d(region, rv3d, v) for v in frame]
        pts = [q for q in pts if q is not None]
        if len(pts) == 4:
            x0, x1 = min(q.x for q in pts), max(q.x for q in pts)
            y0, y1 = min(q.y for q in pts), max(q.y for q in pts)
            if settings.show_overlay:
                text(x0 + 6, y1 - size - 6, "Game screen", (1.0, 1.0, 1.0, 0.9))
            frame_corner = (x1, y0)
            _fill_check(context, getattr(context, "area", None), region, rv3d, (x0, y0, x1, y1))

    if not settings.show_hud:
        _draw_pad(context, region, settings, state, frame_corner, ui)
        return
    colours = {'title': (1.0, 1.0, 1.0, 1.0), 'info': (0.9, 0.9, 0.9, 1.0), 'ok': (0.45, 1.0, 0.5, 1.0),
               'warn': (1.0, 0.8, 0.3, 1.0), 'bad': (1.0, 0.35, 0.3, 1.0)}
    lines = [(msg, colours[level]) for level, msg in report_lines(state, settings, game_camera_soon(context))]
    x, y = _hud_origin(context, region, ui)
    step = size * 1.45
    for msg, colour in lines:
        text(x, y, msg, colour)
        y -= step
    _draw_pad(context, region, settings, state, frame_corner, ui)


def report_lines(state, settings, game=None):
    """[(level, text)]: everything the report says, the same in the viewport
    (heads-up) and in the panel. level: title, info, ok, warn or bad.
    `game`: the player's camera settings (game_camera), if a save is pinned."""
    aim = Vector(settings.aim)
    slo, shi = Vector(state["ship_min"]), Vector(state["ship_max"])
    lo, hi = pad_bounds(slo, shi, aim)
    w, h, length = nms_size(lo, hi)
    anchor = camera_anchor(slo, shi, aim, settings)
    eye, target, fov = camera_pose(anchor, camera_size(slo, shi, aim), settings)
    fit = landing(lo, hi, int(settings.pad), settings.station)
    lines = [
        ('title', TITLE),
        ('info', f"Paragon  {aim.x:.2f}, {aim.y:.2f}, {aim.z:.2f} m   step {settings.step:g} m"),
        ('info', f"Camera follows {'ship center' if settings.follow == 'BOUNDS' else 'paragon'}  "
                 f"{anchor.x:.2f}, {anchor.y:.2f}, {anchor.z:.2f} m"),
        ('info', f"Camera  {eye.y - anchor.y:.1f} m back, {eye.z - lo.z:.1f} m above the floor   "
                 f"FoV {math.degrees(fov):.0f}   speed {settings.speed:.2f}"),
    ]
    lines += game_camera_lines(game, settings)
    lines += [
        ('info', f"Ship  {w:.1f} x {length:.1f} x {h:.1f} m (all parts)   turn sweep {pivot_radius(lo, hi):.0f} m"),
        ('info', f"Hangar  {kind_label(settings.station)}"
                 + (f", {kind_label(state['exterior_kind'], EXTERIOR_KINDS)} exterior"
                    if state.get("exterior_kind") else "")
                 + ("" if state.get("hangar") else " (checks only: not brought in)")),
    ]
    if settings.follow == 'BOUNDS':
        ahead = reach_ahead(slo, aim)
        side_or_up = not (slo.x - 1e-3 <= aim.x <= shi.x + 1e-3 and slo.z - 1e-3 <= aim.z <= shi.z + 1e-3)
        base_eye, _t, _f = camera_pose(camera_anchor(slo, shi, (slo + shi) / 2, settings), nms_size(slo, shi), settings)
        if ahead > 0 or side_or_up:
            shift = eye - base_eye
            lines.append(('ok', f"Paragon outside the ship: view moved {abs(shift.y):.1f} m "
                                f"{'closer' if shift.y < 0 else 'back'}, {shift.z:+.1f} m up, {shift.x:+.1f} m side"))
        else:
            where = "behind" if aim.y > shi.y else "inside"
            lines.append(('warn', f"Paragon {where} the ship: the game ignores it here, the view doesn't change"))
    if aim.z < lo.z:
        lines.append(('warn', f"Paragon {lo.z - aim.z:.1f} m below the hangar floor: the ship still stands on "
                              "its own parts, so the floor stays above the paragon (as in game)"))
    if eye.z < lo.z:
        lines.append(('warn', f"Camera {lo.z - eye.z:.1f} m below the hangar floor: in game it looks up from "
                              "outside the station"))
    for level, msg in landing_messages(fit):
        lines.append((level, f"Pad {int(settings.pad) + 1}: {msg}"))
    lines.append(('info', f"Turns on the pad: sweeps {pivot_radius(lo, hi):.0f} m radius (walls don't block)"))
    for level, msg in extra_report(state, lo, hi, settings):
        lines.append(('warn' if level == 'warn' else 'info', msg))
    summary = pad_summary(lo, hi, settings.station)
    lines.append((max(summary, key={'ok': 0, 'warn': 1, 'bad': 2}.get),
                  "Pads  " + "   ".join(f"{i + 1}:{ {'ok': 'ok', 'warn': 'overhang', 'bad': 'PROBLEM'}[lv]}"
                                        for i, lv in enumerate(summary))))
    return lines


def _wrap(text, width=46):
    words, out, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return out + ([cur] if cur else [])


def outliers_shown(state, blo, bhi):
    """Whether the outlying parts matter: they shift the hull on the pad."""
    hull = Vector(state.get("hull_centre") or (blo + bhi) / 2)
    shift = ((blo + bhi) / 2 - hull)
    return bool(state.get("outliers")) and abs(shift.y) > max(5.0, 0.15 * (bhi.y - blo.y))


def extra_report(state, blo, bhi, settings):
    """[(level, text)] beyond the landing messages: outlying parts and the
    camera's size limit. Shown in the heads-up or the panel, not both."""
    out = []
    hull = Vector(state.get("hull_centre") or (blo + bhi) / 2)
    shift = ((blo + bhi) / 2 - hull)
    if abs(shift.y) > max(5.0, 0.15 * (bhi.y - blo.y)):
        side = "forward" if shift.y > 0 else "back"   # bounds centred on the pad, hull lands off it
        n = len(state.get("outliers", []))
        out.append(('warn', f"Outlying parts shift the hull {abs(shift.y):.1f} m {side} on the pad"
                            + (f" ({n} listed under Outlying Parts in the panel)" if n else "")))
    if any(sz > m + 1e-3 for sz, m in zip(nms_size(blo, bhi), settings.size_max)):
        out.append(('note', "Past the camera's max ship size: it stops pulling back"))
    return out


def _draw_pad(context, region, settings, state, frame_corner, ui):
    """The D-pad, by default just outside the lower-right corner of the game
    screen (the camera frame); only in the window's own viewport."""
    if not settings.show_dpad:
        return
    area = getattr(context, "area", None)
    if area is not None and "area" in state and area.as_pointer() != state["area"]:
        return
    bounds = _clear_bounds(context, region)
    if frame_corner is not None:
        default = (frame_corner[0] + 10 * ui, frame_corner[1])
    elif _pad.last is not None:
        default = _pad.last[:2]          # out of camera view: stay where it was
    else:
        default = (bounds[2] - (dpad.W + 30) * ui, bounds[1] + 30 * ui)
    _pad.draw(default, bounds, ui, step_text=f"step {settings.step:g} m")


def _clear_bounds(context, region, area=None):
    """(x0, y0, x1, y1) of the viewport not covered by the toolbar, the
    sidebar or the headers (they overlap it when region overlap is on), so
    the pad is never drawn, or clicked, under a panel."""
    x0, y0, x1, y1 = 0.0, 0.0, float(region.width), float(region.height)
    if area is None:
        area = getattr(context, "area", None)
    if area is None or not context.preferences.system.use_region_overlap:
        return x0, y0, x1, y1
    for r in area.regions:
        if r.width <= 1 or r.height <= 1:
            continue
        if r.type == 'TOOLS' and r.x <= region.x + 2:
            x0 = max(x0, r.x + r.width - region.x)
        elif r.type == 'UI' and r.x + r.width >= region.x + region.width - 2:
            x1 = min(x1, r.x - region.x)
        elif r.type in {'HEADER', 'TOOL_HEADER'} and r.y >= region.y + region.height / 2:
            y1 = min(y1, r.y - region.y)
    return x0, y0, x1, y1


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def draw(layout, context):
    settings = _settings(context)
    scene = context.scene
    state = _state(scene)

    if state is None:
        count, bounds, paragon = ship_summary(scene)
        box = layout.box().column(align=True)
        if count and bounds is not None:
            w, h, length = nms_size(*bounds)
            box.label(text=f"Ship: {count} parts, {w:.1f} x {length:.1f} x {h:.1f} m", icon='MESH_DATA')
        else:
            box.label(text="No ship parts in the scene", icon='ERROR')
        box.label(text=f"Paragon: {paragon}" if paragon else "No U_PARAGON yet: one will be suggested",
                  icon='CHECKMARK' if paragon else 'INFO')
        charon = charon_station_library() is not None
        row = layout.row()
        row.enabled = charon
        row.prop(settings, "show_hangar")
        _draw_station(layout, settings, charon)
        if not charon:
            layout.label(text="Station models need Charon Forge", icon='INFO')
        col = layout.column()
        col.scale_y = 1.3
        col.operator(ZK_OT_kw_open.bl_idname, icon=ICON)
        return

    row = layout.row(align=True)
    row.scale_y = 1.3
    row.operator(ZK_OT_kw_dpad.bl_idname, icon='VIEW_PAN', depress=settings.show_dpad)
    row.operator(ZK_OT_kw_view.bl_idname, text="3PV", icon='VIEW_CAMERA')
    row.operator(ZK_OT_kw_fill.bl_idname, text="Fill", icon='FULLSCREEN_ENTER')
    col = layout.column(align=True)
    col.prop(settings, "aim")
    layout.prop(settings, "step")
    layout.prop(settings, "follow")
    layout.prop(settings, "speed", slider=True)

    # landing checks: the game centres the ship's bounds (all parts) on the pad
    _draw_station(layout, settings, charon_station_library() is not None and settings.show_hangar)
    layout.prop(settings, "pad")
    row = layout.row(align=True)
    row.prop(settings, "show_overlay", toggle=True)
    if state.get("hangar"):
        row.prop(settings, "show_roof", toggle=True)
    layout.operator(ZK_OT_kw_report_place.bl_idname, icon='INFO',
                    text="Move Report to Panel" if settings.show_hud else "Move Report to Viewport")
    if not settings.show_hud:
        _draw_report(layout, state, settings, game_camera_soon(context))
    _draw_outliers(layout, context, state, settings)

    _draw_model(layout, settings)

    row = layout.row(align=True)
    row.scale_y = 1.3
    op = row.operator(ZK_OT_kw_close.bl_idname, text="Commit View", icon='CHECKMARK')
    op.commit = True
    op = row.operator(ZK_OT_kw_close.bl_idname, text="Cancel", icon='X')
    op.commit = False


def _draw_station(layout, settings, charon):
    """Hangar (interior) and exterior pickers. The hangar choice also sets
    the roof the landing check uses, so it works without Charon Forge."""
    col = layout.column(align=True)
    col.prop(settings, "station")
    row = col.row()
    row.enabled = charon
    row.prop(settings, "exterior")


def _draw_outliers(layout, context, state, settings):
    """Outlying parts as a selectable list (click = select, Shift+click =
    add / remove), collapsed by default. Only when they shift the hull."""
    names = [(n, d) for n, d in state.get("outliers", [])]
    lo, hi = pad_bounds(Vector(state["ship_min"]), Vector(state["ship_max"]), Vector(settings.aim))
    if not names or not outliers_shown(state, lo, hi):
        return
    header, body = layout.panel("ZK_kw_outliers", default_closed=True)
    header.label(text=f"Outlying Parts ({len(names)})", icon='RESTRICT_SELECT_OFF')
    if not body:
        return
    col = body.column(align=True)
    for name, d in names:
        obj = context.scene.objects.get(name)
        row = col.row(align=True)
        if obj is None:
            row.label(text=f"{name}: gone", icon='GHOST_DISABLED')
            continue
        op = row.operator(ZK_OT_kw_select_outlier.bl_idname, text=f"{name}   {d:.0f} m",
                          icon='RESTRICT_SELECT_OFF', depress=obj.select_get())
        op.name = name
    row = body.row(align=True)
    op = row.operator(ZK_OT_kw_select_outlier.bl_idname, text="Select All", icon='SELECT_EXTEND')
    op.name = ""
    row.operator(ZK_OT_kw_frame_outliers.bl_idname, text="Frame", icon='ZOOM_SELECTED')


def _draw_report(layout, state, settings, game=None):
    """The same report as the heads-up, in the panel (long lines wrapped)."""
    box = layout.box().column(align=True)
    icons = {'title': 'NONE', 'info': 'NONE', 'ok': 'CHECKMARK', 'warn': 'INFO', 'bad': 'ERROR'}
    for level, text in report_lines(state, settings, game)[1:]:      # the panel already says which tool
        for i, part in enumerate(_wrap(text)):
            r = box.row()
            r.alert = level == 'bad'
            r.label(text=part, icon=icons[level] if i == 0 or icons[level] == 'NONE' else 'BLANK1')


def _draw_model(layout, settings):
    header, body = layout.panel("ZK_kw_model", default_closed=True)
    header.label(text="Camera Model", icon='SETTINGS')
    if body:
        body.label(text="Game values; how they combine is a best guess")
        c = body.column(align=True)
        for name in ("back_min", "back_max", "up_min", "up_max", "offset_y_slow", "offset_y",
                     "offset_z_flat", "fov_min", "fov_max"):
            c.prop(settings, name)
        body.label(text="Calibration (from in-game screenshots)")
        c = body.column(align=True)
        for name in ("distance_scale", "height_scale", "lift_extra"):
            c.prop(settings, name)
        body.prop(settings, "size_min")
        body.prop(settings, "size_max")
        body.prop(settings, "size_offset")


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

property_classes = (ZK_PG_corvette_camera,)
classes = (ZK_OT_kw_open, ZK_OT_kw_nudge, ZK_OT_kw_reset, ZK_OT_kw_view, ZK_OT_kw_fill, ZK_OT_kw_pad, ZK_OT_kw_dpad,
           ZK_OT_kw_close, ZK_OT_kw_report_place, ZK_OT_kw_select_outlier, ZK_OT_kw_frame_outliers)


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
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(draw_overlay, (), 'WINDOW', 'POST_VIEW')
        global _hud_handle
        _hud_handle = bpy.types.SpaceView3D.draw_handler_add(draw_hud, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    global _draw_handle, _hud_handle
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, 'WINDOW')
        _draw_handle = None
    if _hud_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_hud_handle, 'WINDOW')
        _hud_handle = None
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
