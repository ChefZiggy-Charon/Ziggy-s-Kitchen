"""Cooking Twine: cables between device sockets (P3, 2026-12-02).

Roll Pipe and Repair (P5, 2026-12-07): Roll Pipe turns the selected supply pipes about their own axis, ends unmoved
(cable_rig.set_roll). Repair reattaches the loose ends of the selected cables to a socket of their type within Reach,
leaves ends alone where two sockets are about as near (stacked devices), and gives imported pipes their roll back.
Both work on a button press only.

A normal tool panel (last in the default order): Connect Selected, Route in Click Order, Route <cable type> (or Teleport
Chain for teleport cables, when that option is on), Free Draw, Subdivide, Disconnect, Delete Cables and Clean Up Ends. Each one is a single undo step (a click-order or free
draw run is one step for the whole run). Nothing runs between button presses: this module registers no depsgraph
handler, timer or key-map item (the overhead rule). The two modals (Click Order, Free Draw) are started by their
buttons, work on mouse clicks only, and while they run they draw a banner, a marker on the current device and a rubber
band (a viewport draw handler added when the modal starts and removed when it ends). The panel draw looks at the
active object only and never walks the scene.

Rules for the cable types (user, 2026-12-02): a teleport socket takes ONE cable (the others take any number); teleport
cables are never subdivided or segmented. Base teleporters have no length limit, so Teleport Chain is an OPTION (user,
2026-12-02, on 0.12.16), off by default: when it is on, a teleport cable may not be longer than Max Length and the
Teleport Chain button puts a two-teleporter node in where a cable would get longer (each node's two teleporters are
wired to each other with a power cable when Node Power, the lightning bolt beside the Teleport Chain button, is on;
since 2026-12-20 Node Power also runs a power cable alongside every teleport cable of the chain, socket to socket, so
it follows the Staggered / Zig-Zag pattern). Power, ByteBeat and pipe cables can be drawn in segments of a chosen
length (Segments).

Click Order and Free Draw (user, 2026-12-02, round 4): a click picks the socket NEAREST the click on the screen, so the
user chooses the side of a device (like a switch) by clicking near it; clicking the current device again picks the side
the next cable leaves from; a socket of any device within SNAP_PX of the click is snapped to (Free Draw: Alt turns it
off). While one of the two modals runs, the sockets under the mouse are marked (a look every HOVER_GAP s at most).

Node Power (user, 2026-12-02, round 5): the power cable between a node's two teleporters is an option (tele_power, off
by default; the bolt button): on a corvette the cable makes the teleporters lose ship power. Click Order does not apply
to teleport cables (they are made by Connect Selected or Teleport Chain), so its button is left out for that type.

Show Sockets and the Snap Offer (P4, 0.12.21) were removed (user, 2026-12-09: they did not change what the default
click snapping already does). twine_snap.py is no longer imported.

Heads-up alarm (user, 2026-12-09): a warning a click modal finds (a teleport cable over 10 m, a plan Draw Chain cannot
build, a casing in a clear zone) is also shown at the mouse as a red triangle with a short text (Hud.alarm). It is
drawn by the modal's own draw handler, so it costs nothing when no modal runs; while it shows, the viewport redraws on
every mouse move so the triangle follows the mouse.

Roll steps (user, 2026-12-09): Draw Chain's roll (mouse wheel, [ ], the buttons) turns by Blender's major Rotation
Increment (snap_step), and Roll Pipe's angle follows it until the user types a value.

Use as Casing (user, 2026-12-09): the casing is ONE part. Only the part selected: it is centered on each node's clear
zone, longest side along the line (twine_casing.auto_placement; roll it with the wheel in Draw Chain). A node selected
with it: every node gets the part where it sits round that node. Both are checked against the clear zone, and a part
scaled unevenly is refused (NMS resets it to 1x). Casing pieces are never scaled (twine_casing).

Old files (user, 2026-12-02): cable_rig.refresh_all gives every cable the current look and shape, and node empties
become tall single arrows. On file load, this refresh runs only when the add-on preference "Update Old Files on Open"
is enabled. It also runs explicitly at the start of Connect / Route / Click Order / Free Draw / Teleport Chain and
when the user presses Update Cable Looks.

Teleporter nodes (user, 2026-12-02): the two teleporters of a node are parented to one empty at their center (a
tall single-arrow empty that stands above the teleporters, so one click from above selects it; scale locked), so the node moves and turns as one object. Joining the meshes would lose each part's
ObjectID (the export reads it), and every socket stays on its own teleporter, where the cable ends are bound (their
drivers read the teleporter's WORLD transform, so a parent changes nothing). Select the empty to move the node;
Bind Together does the same for any selected devices (nodes made before this). An empty has no ObjectID, so the
exporters skip it.

Deleting (user, 2026-12-02): a cable's ends cannot be children of the cable (the cable follows its ends, so that would
be a dependency loop, and Blender leaves a deleted parent's children behind anyway), and a watcher on every update would
cost on every edit. So Delete Cables removes the selected cables and the ends no other cable uses, and Clean Up Ends
sweeps ends left behind by a delete made another way. Both run on a button press only.

The cables themselves are built by cable_rig.py (our one-driver rig, the props both Base Builders read, so a
cable made here opens and edits in plain Base Builder). Sockets come from twine_sockets.json through
cable_rig.sockets_for (typed power / teleport / ByteBeat / pipe, the garage door rule).

Control binding (plan 3.4, user 2026-12-01), a setting:
  BOUND (default)  the control's location is driven (three expression drivers, world-space transform variables of
                   the device, no Python script, so no "auto-run scripts" question): it follows the device when it
                   moves, turns or scales, and Base Builder's rig rebuild leaves it alone;
  LIGHT            the control is parented to the device (cheaper; Base Builder's own rig misreads a parented
                   control when it rebuilds, ours does not);
  FREE             like plain Base Builder: the control is dropped on the socket, the device's name is remembered
                   in `snapped_to`, nothing follows.
"""
import math
import time

import bpy
import numpy as np
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty, \
    PointerProperty, StringProperty
from mathutils import Matrix, Vector

from . import broom, cable_rig, core, dpad, twine_casing

KEY = "cooking_twine"
TITLE = "Cooking Twine"
ICON = 'CURVE_BEZCURVE'

LINE_TYPES = (
    ('POWER', "Power", "Power cable (dark blue)", 'LIGHT', 0),
    ('TELEPORT', "Teleport", "Teleport cable (green, like the teleporter's field)", 'FORCE_MAGNETIC', 1),
    ('BYTEBEAT', "ByteBeat", "ByteBeat cable (pink)", 'SOUND', 2),
    ('PIPE', "Pipe", "Supply pipe", 'MOD_FLUIDSIM', 3),
)
LINE_OF = {"POWER": "U_POWERLINE", "TELEPORT": "U_PORTALLINE", "BYTEBEAT": "U_BYTEBEATLINE", "PIPE": "U_PIPELINE"}
SOCKET_OF = {"POWER": "power", "TELEPORT": "teleport", "BYTEBEAT": "bytebeat", "PIPE": "pipe"}
BINDINGS = (
    ('BOUND', "Follow Device", "The cable ends follow their device when it moves, turns or scales (drivers; "
     "Base Builder keeps them when it rebuilds the cable)", 'DRIVER', 0),
    ('LIGHT', "Parent (Light)", "The cable ends are parented to the device: cheaper, but Base Builder's own cable "
     "rebuild misreads a parented end", 'CON_CHILDOF', 1),
    ('FREE', "Free", "Like plain Base Builder: the end sits on the socket and nothing follows the device",
     'UNLINKED', 2),
)
ROUTE_LABEL = {"POWER": "Route Power", "BYTEBEAT": "Route Byte Beat", "PIPE": "Route Piping",
               "TELEPORT": "Teleport Chain"}
TIE_DIGITS = 2       # distances equal to 1 cm count as a tie in Route Power
SNAP_PX = 28.0       # a click within this many pixels (x UI scale) of a socket lands on it (Click Order, Free Draw)
HOVER_GAP = 0.1      # s between two hover previews while a click modal runs


WHEELS = ('WHEELUPMOUSE', 'WHEELDOWNMOUSE')


def _modified(event):
    return bool(event.ctrl or event.shift or event.alt or getattr(event, "oskey", False))


def zoom_delta(context, event):
    """+1 (in) or -1 (out) for a wheel event: wheel up zooms in unless Invert Zoom Wheel is on."""
    delta = 1 if event.type == 'WHEELUPMOUSE' else -1
    try:
        if context.preferences.inputs.invert_zoom_wheel:
            delta = -delta
    except AttributeError:
        pass
    return delta


def wheel_zoom(modal, context, event):
    """Ctrl / Shift / Alt + wheel while Draw Chain or Roll Pipe runs: zoom the view here. Blender 5.3's standard
    key map zooms on the plain wheel only (blender_default.py km_view3d: view3d.zoom on WHEELIN / WHEELOUT, no
    modifier), and these modals take the plain wheel, so passing a modified wheel through did nothing (user,
    2026-12-10). Wheel up zooms in unless Invert Zoom Wheel is on. True when the view zoomed."""
    region = next((r for r in modal.area.regions if r.type == 'WINDOW'), None)
    delta = zoom_delta(context, event)
    try:
        with context.temp_override(window=context.window, area=modal.area, region=region):
            bpy.ops.view3d.zoom(delta=delta, mx=event.mouse_x, my=event.mouse_y, use_cursor_init=True)
    except (RuntimeError, TypeError, AttributeError, ReferenceError):
        return False
    return True


def snap_step(scene=None):
    """Blender's major Rotation Increment for snapping (tool settings), in degrees: one roll step in Draw Chain and
    Roll Pipe's angle until the user types one (user, 2026-12-09). 15 when it cannot be read."""
    try:
        v = math.degrees((scene or bpy.context.scene).tool_settings.snap_angle_increment_3d)
    except (AttributeError, TypeError, ReferenceError):
        return 15.0
    return v if v > 1e-3 else 15.0


def _roll_get(self):
    v = self.get("roll_user")
    return float(v) if v is not None else snap_step(self.id_data)


def _roll_set(self, value):
    self["roll_user"] = value


def _scale_cable(ob):
    """The active object when it is a cable whose thickness Scale Selected sets (not a teleport cable), else None."""
    pid = object_id(ob) if ob is not None else ""
    return ob if cable_rig.is_line(pid) and pid != "U_PORTALLINE" else None


def _scale_get(self):
    """Scale field: the active cable's X scale until a value is typed for it (user, 2026-12-09); another active cable
    brings its own back. With no cable active the typed value (else 1) shows. Reads the active object only."""
    cab = _scale_cable(bpy.context.active_object)
    typed = self.get("scale_user")
    if typed is not None and self.get("scale_user_for", "") == (cab.name if cab is not None else ""):
        return float(typed)
    if cab is not None:
        return cable_rig.thickness(cab)[0]
    return float(typed) if typed is not None else 1.0


def _scale_set(self, value):
    cab = _scale_cable(bpy.context.active_object)
    self["scale_user"] = value
    self["scale_user_for"] = cab.name if cab is not None else ""


TELE_PATTERNS = [
    ('ZIGZAG', "Zig-Zag", "All nodes turned the same: each cable between nodes crosses from one side to the other"),
    ('STAGGERED', "Staggered", "Every other node turned half way round the line: cables run along the line, on "
                               "alternating sides"),
]


class ZK_PG_twine_casing_piece(bpy.types.PropertyGroup):
    """One part of the recorded casing (Use as Casing) and where it sits in the node frame."""
    ob: PointerProperty(type=bpy.types.Object)
    rel: FloatVectorProperty(size=16)


class ZK_PG_cooking_twine(bpy.types.PropertyGroup):
    line_type: EnumProperty(name="Cable", items=LINE_TYPES, default='POWER',
                            description="The kind of cable Connect Selected makes")
    binding: EnumProperty(name="Ends", items=BINDINGS, default='BOUND',
                          description="What the cable ends do when their device is moved")
    segment: BoolProperty(name="Segments", default=False,
                          description="Draw power, ByteBeat and pipe cables in pieces no longer than the length "
                                      "beside it (equal pieces, joined by controls you can drag)")
    segment_length: FloatProperty(name="Length (m)", default=5.0, min=0.5, max=50.0, step=50, precision=1,
                                  description="The longest piece (Segments), or the longest teleport cable "
                                              "(Teleport Chain puts a node in where a cable would be longer). Teleport "
                                              "cables over 10 m are allowed, with a warning")
    tele_chain: BoolProperty(name="Teleport Chain", default=False,
                             description="Show the chain tools: runs longer than the length beside it get nodes "
                                         "(two teleporters back to back). Single cables are never refused for length")
    tele_align: BoolProperty(name="Align to Line", default=False,
                             description="Teleport Chain: tip each node so it stands along the line between the two "
                                         "teleporters, sockets to the left and right. Off: nodes stand upright. The "
                                         "two end teleporters are not moved either way")
    tele_pattern: EnumProperty(name="Pattern", items=TELE_PATTERNS, default='STAGGERED',
                               description="How aligned nodes are turned, one after the other")
    tele_power: BoolProperty(name="Node Power", default=False,
                             description="Teleport Chain: also wire the chain for power: a power cable between the two "
                                         "teleporters of each node, and one alongside every teleport cable, from "
                                         "node to node in the chain's pattern. Leave off on corvettes: these cables "
                                         "make the teleporters lose ship power")
    roll_angle: FloatProperty(name="Roll (deg)", min=-180.0, max=180.0, step=1500, precision=1,
                              get=_roll_get, set=_roll_set,
                              description="How far Roll Pipe turns, in degrees (negative turns the other way). Until "
                                          "you type a value it follows the major Rotation Increment of Blender's "
                                          "snapping")
    cable_scale: FloatProperty(name="Thickness", min=0.1, max=10.0, step=10, precision=2, get=_scale_get,
                               set=_scale_set,
                               description="The X and Y scale Scale Selected gives cables (always equal; the length "
                                           "is never touched). Until you type a value it shows the active cable's "
                                           "own thickness")
    casing: BoolProperty(name="Casing", default=False,
                         description="Teleport Chain and Draw Chain put a copy of the casing part (Use as Casing) "
                                     "round every node they make; not round the two end teleporters. Nothing may "
                                     "cross into a node's clear zone and nothing is ever scaled. Aligned runs: no "
                                     "node at a bend, and a piece that would run into a bend or an end teleporter "
                                     "slides back to overlap its neighbor, or is left out")
    casing_continuous: BoolProperty(name="Continuous", default=False,
                                    description="Aligned runs with a casing: fill the gaps between the node casings "
                                                "with whole, unscaled copies of the casing part, overlapping as much "
                                                "as the gap needs, and run each leg's casing to the bend's outer "
                                                "corner. Off: one casing per node")
    casing_pieces: CollectionProperty(type=ZK_PG_twine_casing_piece)
    casing_tele: StringProperty(default="U_MINIPORTAL")
    casing_length: FloatProperty(default=0.0)


def settings_of(context):
    return context.scene.ziggys_kitchen.cooking_twine


# ---------------------------------------------------------------- helpers

def object_id(ob):
    return str(ob.get("ObjectID", "")).lstrip("^")


def is_device(ob):
    """A placed part that has sockets in the data file (cables and controls are not devices)."""
    if ob is None or ob.get("SnapID") == cable_rig.CONTROL_SNAP_ID:
        return False
    pid = object_id(ob)
    return bool(pid) and not cable_rig.is_line(pid)


def device_sockets(doc, ob, kind, taken=None):
    """[(local_point Vector, label)] of a device for one cable type. `taken` (teleport only, see taken_sockets) is
    a set of (device name, socket tag): those sockets already have their one cable and are left out."""
    out = []
    for r in cable_rig.sockets_for(doc, object_id(ob), types=(SOCKET_OF[kind],)):
        p = Vector(r["p"])
        if taken and (ob.name, socket_tag(p)) in taken:
            continue
        out.append((p, r.get("label", "")))
    return out


def taken_sockets(scene, kind):
    """The teleport sockets that already carry a cable, as {(device name, socket tag)}; None for the other kinds,
    whose sockets take any number of cables. A scan of the scene's controls, only ever run on a button press or a
    click."""
    if kind != 'TELEPORT':
        return None
    pid = LINE_OF[kind]
    out = set()
    for o in scene.objects:
        if o.get("SnapID") == cable_rig.CONTROL_SNAP_ID and o.get("snapped_to") and o.get("twine_socket"):
            line = bpy.data.objects.get(str(o.get("power_line", "")))
            if line is not None and object_id(line) == pid:
                out.add((str(o["snapped_to"]), str(o["twine_socket"])))
    return out


TELE_WARN = 10.0                      # m: the longest teleport cable recommended in game; longer is allowed, with a warning


def over_length(kind, d):
    """Is a teleport cable of length `d` over the recommended length? A warning only: the cable is still made."""
    return kind == 'TELEPORT' and d > TELE_WARN + LENGTH_TOL


def long_note(d):
    return "%.1f m is over the recommended %.0f m for a teleport cable" % (d, TELE_WARN)


def free_draw_alarm(op, context, xy, sock):
    """Free Draw: the alarm at the mouse while a teleport cable from the run's last point would be over 10 m (one look
    with the throttled hover)."""
    h = getattr(op, "_hud", None)
    if h is None:
        return
    h.alarm = ""
    if getattr(op, "start", None) is None or settings_of(context).line_type != 'TELEPORT':
        return
    w = world_of(*sock) if sock is not None else free_point(context, op.area, xy, near=op.start[0])
    d = (w - op.start[0]).length
    if over_length('TELEPORT', d):
        h.alarm = alarm_length(d)


def alarm_length(d):
    """The alarm text at the mouse for a teleport cable of length d."""
    return "%.1f m: over %.0f m" % (d, TELE_WARN)


def alarm_short(msg, most=46):
    """A plan error cut down for the alarm at the mouse: its first clause, at most `most` characters."""
    t = msg.split(":")[0].strip()
    return t if len(t) <= most else t[:most - 1].rstrip() + "\u2026"


def segment_limit(s, kind):
    """The longest cable to draw for the panel settings; 0 = no limit. Teleport cables are never segmented."""
    return s.segment_length if (s.segment and kind != 'TELEPORT') else 0.0


def no_socket_message(doc, dev, kind, taken):
    if taken is not None and device_sockets(doc, dev, kind):
        return "%s's teleport socket already has a cable (a teleport socket takes one): Disconnect it first" % dev.name
    return "%s has no %s sockets" % (dev.name, SOCKET_OF[kind])


def socket_tag(p):
    return "%.4f,%.4f,%.4f" % (p[0], p[1], p[2])


def world_of(ob, p):
    return ob.matrix_world @ p


def closest_pair(a, b, a_socks, b_socks):
    """The sockets of a and b that are nearest each other in the world: (dist, pa, la, pb, lb), or None when one has
    none. A socket takes any number of cables, so nothing is excluded for being in use."""
    best = None
    for pa, la in a_socks:
        wa = world_of(a, pa)
        for pb, lb in b_socks:
            d = (wa - world_of(b, pb)).length
            if best is None or d < best[0]:
                best = (d, pa, la, pb, lb)
    return best


# ---------------------------------------------------------------- binding

def _driver(ctrl, axis, local, device):
    """Drive ctrl.location[axis] with the world position of the device-space point `local`: the device's world
    location + R(world Euler XYZ) @ (world scale * local). Only simple-expression functions, so Blender needs no
    script permission; the device may sit under any parent."""
    fc = ctrl.driver_add("location", axis)
    d = fc.driver
    d.type = 'SCRIPTED'
    names = {}
    for name, kind in (("px", 'LOC_' + "XYZ"[axis]), ("a", 'ROT_X'), ("b", 'ROT_Y'), ("c", 'ROT_Z'),
                       ("sx", 'SCALE_X'), ("sy", 'SCALE_Y'), ("sz", 'SCALE_Z')):
        v = d.variables.new()
        v.name = name
        v.type = 'TRANSFORMS'
        t = v.targets[0]
        t.id = device
        t.transform_type = kind
        t.transform_space = 'WORLD_SPACE'
        t.rotation_mode = 'XYZ'
        names[name] = v
    qx, qy, qz = ("%.6f" % x for x in local)
    ca, sa, cb, sb, cc, sc = "cos(a)", "sin(a)", "cos(b)", "sin(b)", "cos(c)", "sin(c)"
    rows = (
        (f"{cb}*{cc}", f"({sa}*{sb}*{cc}-{ca}*{sc})", f"({ca}*{sb}*{cc}+{sa}*{sc})"),
        (f"{cb}*{sc}", f"({sa}*{sb}*{sc}+{ca}*{cc})", f"({ca}*{sb}*{sc}-{sa}*{cc})"),
        (f"(-{sb})", f"{sa}*{cb}", f"{ca}*{cb}"),
    )[axis]
    d.expression = f"px+{rows[0]}*sx*({qx})+{rows[1]}*sy*({qy})+{rows[2]}*sz*({qz})"


def bind(ctrl, device, local, mode):
    """Put the control on `device`'s socket `local` (device space) and tie it by `mode`."""
    world = world_of(device, local)          # `ctrl` is a fresh control from cable_rig.connect: free already
    if mode == 'LIGHT':
        ctrl.parent = device
        ctrl.matrix_parent_inverse = device.matrix_world.inverted()
        ctrl.location = world                # parent * inverse = identity now, so local = world
    else:
        ctrl.location = world
        if mode == 'BOUND':
            for axis in range(3):
                _driver(ctrl, axis, local, device)
    ctrl["snapped_to"] = device.name
    ctrl["twine_socket"] = socket_tag(local)
    return ctrl


def like_cable(scene, kind):
    """An existing cable of the wanted type to copy (keeps its mesh, collections and UserData), or None."""
    pid = LINE_OF[kind]
    for o in scene.objects:
        if object_id(o) == pid:
            return o
    return None


def make_cables(context, kind, mode, a, pa, b, pb, max_len=0.0, start_ctrl=None):
    """A run of cables (one when `max_len` is 0 or the run is short) from socket pa of device a to socket pb of device
    b. Either device may be None: then pa / pb is a world point and that end is a free control. `start_ctrl` is an
    existing control to start from (a chain). Returns (lines, controls): the joining controls are shared, free and
    can be dragged."""
    scene = context.scene
    wa = world_of(a, pa) if a is not None else Vector(pa)
    wb = world_of(b, pb) if b is not None else Vector(pb)
    lines, ctrls = cable_rig.connect_segments(scene, LINE_OF[kind], wa, wb, max_len, like=like_cable(scene, kind),
                                              start=start_ctrl)
    if a is not None and start_ctrl is None:
        bind(ctrls[0], a, pa, mode)
    if b is not None:
        bind(ctrls[-1], b, pb, mode)
    return lines, ctrls


def make_cable(context, kind, mode, a, pa, b, pb, max_len=0.0):
    """make_cables, returning the first cable."""
    return make_cables(context, kind, mode, a, pa, b, pb, max_len)[0][0]


def total_length(lines):
    return sum(cable_rig.line_length(ln) for ln in lines)


def _update(context):
    context.view_layer.update()


# ---------------------------------------------------------------- operators

def _devices(context):
    return [o for o in context.selected_objects if is_device(o)]


def _doc():
    return cable_rig.load_sockets()


class ZK_OT_twine_connect(bpy.types.Operator):
    bl_idname = "object.zk_twine_connect"
    bl_label = "Connect Selected"
    bl_description = "Connect two selected devices with a cable between their nearest sockets. Teleport cables with " \
                     "Teleport Chain on: the two teleporters are chained (the active one is the start), with nodes " \
                     "where a cable would be longer than the Length"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        s = settings_of(context)
        if s.line_type == 'TELEPORT' and s.tele_chain:                # user, 2026-12-09: Connect Selected chains
            return ZK_OT_twine_tele_chain.execute(self, context)
        doc = _doc()
        if doc is None:
            self.report({'ERROR'}, "twine_sockets.json is missing: reinstall the add-on")
            return {'CANCELLED'}
        refresh_all()
        devs = _devices(context)
        if len(devs) != 2:
            self.report({'WARNING'}, "Select exactly two devices (found %d)" % len(devs))
            return {'CANCELLED'}
        a, b = devs
        kind = s.line_type
        taken = taken_sockets(context.scene, kind)
        sa, sb = device_sockets(doc, a, kind, taken), device_sockets(doc, b, kind, taken)
        for dev, socks in ((a, sa), (b, sb)):
            if not socks:
                self.report({'WARNING'}, no_socket_message(doc, dev, kind, taken))
                return {'CANCELLED'}
        d, pa, la, pb, lb = closest_pair(a, b, sa, sb)
        lines, _c = make_cables(context, kind, s.binding, a, pa, b, pb, max_len=segment_limit(s, kind))
        _update(context)
        self.report({'INFO'}, "%s: %s %s to %s %s, %.2f m%s" % (
            lines[0].name, a.name, la or "socket", b.name, lb or "socket", total_length(lines),
            "" if len(lines) == 1 else " in %d pieces" % len(lines)))
        if over_length(kind, d):
            self.report({'WARNING'}, long_note(d))
        return {'FINISHED'}


class ZK_OT_twine_route(bpy.types.Operator):
    bl_idname = "object.zk_twine_route"
    bl_label = "Route Cables"
    bl_description = "Chain the selected devices with the chosen cable type (Power, ByteBeat or pipe), starting at " \
                     "the active one and always going to the nearest device not yet reached"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        s = settings_of(context)
        doc = _doc()
        if doc is None:
            self.report({'ERROR'}, "twine_sockets.json is missing: reinstall the add-on")
            return {'CANCELLED'}
        refresh_all()
        kind = s.line_type
        if kind == 'TELEPORT':
            self.report({'WARNING'}, "Teleport cables are chained with Teleport Chain")
            return {'CANCELLED'}
        devs = [d for d in _devices(context) if device_sockets(doc, d, kind)]
        if len(devs) < 2:
            self.report({'WARNING'}, "Select two or more devices that have %s sockets" % SOCKET_OF[kind])
            return {'CANCELLED'}
        active = context.view_layer.objects.active
        cur = active if active in devs else devs[0]
        todo = [d for d in devs if d != cur]
        made, ties, limit = 0, 0, segment_limit(s, kind)
        while todo:
            here = cur.matrix_world.translation
            dist = {d.name: round((d.matrix_world.translation - here).length, TIE_DIGITS) for d in todo}
            todo.sort(key=lambda d: (dist[d.name], d.name))                # equal distances: by name, always
            if len(todo) > 1 and dist[todo[0].name] == dist[todo[1].name]:
                ties += 1
            nxt = todo.pop(0)
            _d, pa, _la, pb, _lb = closest_pair(cur, nxt, device_sockets(doc, cur, kind), device_sockets(doc, nxt, kind))
            made += len(make_cables(context, kind, s.binding, cur, pa, nxt, pb, max_len=limit)[0])
            cur = nxt
        _update(context)
        self.report({'INFO'}, "Routed %d %s cable%s%s" % (
            made, SOCKET_OF[kind], "" if made == 1 else "s",
            "; %d step%s had devices at the same distance (chose by name)" % (ties, "" if ties == 1 else "s")
            if ties else ""))
        return {'FINISHED'}


PICK_RADIUS = 30.0     # px (x UI scale): a click this near a device's origin picks it when no ray hits one
def device_of(ob):
    """The device a hit object belongs to (walking up the parents), or None."""
    for _ in range(8):
        if ob is None:
            return None
        if is_device(ob):
            return ob
        ob = ob.parent
    return None


def pick_device(context, area, xy):
    """The device under window-region point `xy` in `area`: a ray through the scene first (skipping cables, controls
    and anything else that is no device), else the device whose origin is nearest the point within PICK_RADIUS."""
    from bpy_extras import view3d_utils
    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
    rv3d = area.spaces.active.region_3d
    if region is None or rv3d is None:
        return None
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, xy)
    vec = view3d_utils.region_2d_to_vector_3d(region, rv3d, xy)
    graph = context.view_layer.depsgraph
    for _ in range(8):
        hit, loc, _n, _i, ob, _m = context.scene.ray_cast(graph, origin, vec)
        if not hit:
            break
        dev = device_of(ob)
        if dev is not None:
            return dev
        origin = loc + vec.normalized() * 1e-3                  # a cable or control in the way: keep going
    best, best_d = None, PICK_RADIUS * context.preferences.system.ui_scale
    for ob in context.scene.objects:
        if not is_device(ob):
            continue
        p = view3d_utils.location_3d_to_region_2d(region, rv3d, ob.matrix_world.translation)
        if p is not None and (p - Vector(xy)).length < best_d:
            best, best_d = ob, (p - Vector(xy)).length
    return best


def nearest_socket(region, rv3d, dev, socks, xy):
    """(pixels, local point, label) of the socket of `dev` that is nearest the window-region point `xy` on the screen
    (a socket behind the view is skipped), or None. Picking by screen distance is what lets the user choose the side of
    a device by where they click."""
    from bpy_extras import view3d_utils
    best = None
    mouse = Vector(xy)
    for p, label in socks:
        q = view3d_utils.location_3d_to_region_2d(region, rv3d, world_of(dev, p))
        if q is None:
            continue
        d = (q - mouse).length
        if best is None or d < best[0]:
            best = (d, p, label)
    return best


def snap_socket(context, area, xy, kind, taken, doc):
    """The socket of this cable type, on ANY device, nearest the window-region point `xy` within SNAP_PX x UI scale:
    (pixels, device, local point, label), or None. A pass over the scene's objects, so it runs on a click or a
    throttled hover of a click modal, never in the background."""
    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
    rv3d = area.spaces.active.region_3d
    if region is None or rv3d is None:
        return None
    limit = SNAP_PX * max(context.preferences.system.ui_scale, 0.5)
    best = None
    for ob in context.scene.objects:
        if not is_device(ob) or not ob.visible_get():
            continue
        socks = device_sockets(doc, ob, kind, taken)
        if not socks:
            continue
        hit = nearest_socket(region, rv3d, ob, socks, xy)
        if hit is not None and hit[0] <= limit and (best is None or hit[0] < best[0]):
            best = (hit[0], ob, hit[1], hit[2])
    return best


def pick_socket(context, area, xy, kind, taken, doc, snap=True):
    """What a click at `xy` means for a cable end (user, 2026-12-02: choose the side of a device by clicking near it,
    like a switch; snap to a socket when close): (device, local socket point, label, snapped). The device under the
    mouse gives its socket nearest the click on the screen; a socket of any device within SNAP_PX of the click that
    is nearer than that wins (snapped True), also where the ray found nothing. (None, None, "", False) when there is
    nothing there; (device, None, "", False) when the device has no free socket of this type."""
    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
    rv3d = area.spaces.active.region_3d
    dev = pick_device(context, area, xy)
    cand = None
    if dev is not None:
        socks = device_sockets(doc, dev, kind, taken)
        hit = nearest_socket(region, rv3d, dev, socks, xy) if socks else None
        if hit is not None:
            cand = (hit[0], dev, hit[1], hit[2], False)
    if snap:
        near = snap_socket(context, area, xy, kind, taken, doc)
        if near is not None and (cand is None or near[0] < cand[0] - 0.5):
            cand = near + (True,)
    if cand is not None:
        return cand[1], cand[2], cand[3], cand[4]
    return dev, None, "", False


class Hud:
    """The banner, the marker on the current point and the rubber band shown while a click modal runs. The viewport
    draw handler is added by start() when the modal begins and removed by stop() when it ends (also on cancel), so
    nothing is drawn or kept between runs."""

    def __init__(self, area, kind):
        self.area = area
        self.kind = kind
        self.title = ""
        self.lines = []
        self.anchor = None          # world point of the current device / start
        self.mouse = None           # region coordinates
        self.marks = []             # [(world point, hot)]: the sockets under the mouse, the one a click would use is hot
        self.alarm = ""             # a short warning shown at the mouse with a red triangle, or ""
        self.handle = None

    def accent(self):
        st = cable_rig.STYLE.get(LINE_OF.get(self.kind, ""))
        return st[1] if st else (0.9, 0.9, 0.9, 1.0)

    def start(self):
        self.handle = bpy.types.SpaceView3D.draw_handler_add(self.draw, (), 'WINDOW', 'POST_PIXEL')

    def stop(self):
        if self.handle is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(self.handle, 'WINDOW')
            except (ValueError, RuntimeError):
                pass
            self.handle = None

    def draw(self):
        try:
            ctx = bpy.context
            if ctx.area != self.area:
                return
            ui = max(ctx.preferences.system.ui_scale, 0.5)
            self.paint(ctx.region, ctx.region_data, ui)
            self.paint_alarm(ui)
        except (ReferenceError, AttributeError, TypeError):    # the area or the operator went away mid-draw
            pass

    def paint_alarm(self, ui):
        """The alarm at the mouse (user, 2026-12-09): a red warning triangle and its short text, beside the cursor."""
        if not self.alarm or self.mouse is None:
            return
        x, y = self.mouse[0] + 16.0 * ui, self.mouse[1] + 12.0 * ui
        s = 24.0 * ui
        dpad._fill([(x - 2.5 * ui, y - 2.0 * ui), (x + s + 2.5 * ui, y - 2.0 * ui), (x + s / 2.0, y + s * 0.9 + 3.0 * ui)],
                   (0.0, 0.0, 0.0, 0.85))
        dpad._fill([(x, y), (x + s, y), (x + s / 2.0, y + s * 0.9)], (0.93, 0.13, 0.1, 1.0))
        dpad._text(x + s / 2.0, y + 3.5 * ui, "!", (1.0, 1.0, 1.0, 1.0), 15.0 * ui, centre=True)
        size = 13.0 * ui
        tx = x + s + 8.0 * ui
        w = len(self.alarm) * size * 0.56 + 12.0 * ui
        dpad._fill(dpad._rrect(tx - 5.0 * ui, y - 1.0 * ui, tx + w, y + size * 1.45, 4.0 * ui), (0.07, 0.08, 0.09, 0.9))
        dpad._text(tx + 1.0 * ui, y + 4.0 * ui, self.alarm, (1.0, 0.42, 0.36, 1.0), size)

    def paint(self, region, rv3d, ui):
        from bpy_extras import view3d_utils
        col = self.accent()
        size = 15.0 * ui
        lines = [self.title] + list(self.lines)
        w = max(len(t) for t in lines) * size * 0.56 + 36 * ui
        h = (len(lines) + 0.5) * size * 1.45
        cx, top = region.width / 2.0, region.height - 52.0 * ui
        x0, x1 = cx - w / 2.0, cx + w / 2.0
        dpad._fill(dpad._rrect(x0, top - h, x1, top, 8 * ui), (0.07, 0.08, 0.09, 0.9))
        dpad._fill(dpad._rrect(x0, top - h, x0 + 7 * ui, top, 3 * ui), col)
        y = top - size * 1.55
        for n, t in enumerate(lines):
            dpad._text(x0 + 20 * ui, y, t, (1.0, 1.0, 1.0, 1.0) if n == 0 else (0.82, 0.84, 0.88, 1.0),
                       size * (1.15 if n == 0 else 1.0))
            y -= size * 1.45
        if rv3d is not None:
            for w, hot in self.marks:
                q = view3d_utils.location_3d_to_region_2d(region, rv3d, w)
                if q is not None:
                    if hot:
                        dpad._fill(_ring(q.x, q.y, 11 * ui, 3 * ui), (1.0, 1.0, 1.0, 1.0))
                        dpad._fill(_ring(q.x, q.y, 14 * ui, 2 * ui), col)
                    else:
                        dpad._fill(_ring(q.x, q.y, 5 * ui, 5 * ui, 12), (1.0, 1.0, 1.0, 0.55))
        if self.anchor is not None and rv3d is not None:
            p = view3d_utils.location_3d_to_region_2d(region, rv3d, self.anchor)
            if p is not None:
                dpad._fill(_ring(p.x, p.y, 15 * ui, 3 * ui), col)
                if self.mouse is not None:
                    dpad._fill(_bar(p.x, p.y, self.mouse[0], self.mouse[1], 2 * ui), (col[0], col[1], col[2], 0.85))



def _ring(cx, cy, r, width, n=32):
    out = []
    for i in range(n):
        a, b = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
        p = [(cx + r * math.cos(a), cy + r * math.sin(a)), (cx + r * math.cos(b), cy + r * math.sin(b)),
             (cx + (r - width) * math.cos(b), cy + (r - width) * math.sin(b)),
             (cx + (r - width) * math.cos(a), cy + (r - width) * math.sin(a))]
        out += [p[0], p[1], p[2], p[0], p[2], p[3]]
    return out


def _bar(x0, y0, x1, y1, width):
    dx, dy = x1 - x0, y1 - y0
    d = math.hypot(dx, dy)
    if d < 1e-6:
        return []
    nx, ny = -dy / d * width / 2, dx / d * width / 2
    a, b, c, e = (x0 + nx, y0 + ny), (x0 - nx, y0 - ny), (x1 - nx, y1 - ny), (x1 + nx, y1 + ny)
    return [a, b, c, a, c, e]


class _RunModal:
    """What the click modals share: the banner, the cursor, status text, the window-to-region mouse, and finishing on
    a right-click RELEASE (the press is swallowed: finishing on the press let the release open the viewport's
    context menu, which looked like the right-click had done something else)."""
    area = None
    _hud = None

    def _begin(self, context, title, lines):
        self.area = context.area
        self._hud = Hud(self.area, settings_of(context).line_type)
        self._hud.title, self._hud.lines = title, lines
        self._hud.start()
        try:
            context.window.cursor_modal_set('CROSSHAIR')
        except (AttributeError, TypeError, RuntimeError):
            pass
        self._redraw()

    def _end(self, context):
        if self._hud is not None:
            self._hud.stop()
            self._hud = None
        try:
            context.window.cursor_modal_restore()
        except (AttributeError, TypeError, RuntimeError):
            pass
        context.workspace.status_text_set(None)
        self._redraw()

    def _redraw(self):
        try:
            if self.area is not None:
                self.area.tag_redraw()
        except ReferenceError:
            pass

    def _xy(self, event):
        """The mouse in the 3D view's main region (it can lie outside the region)."""
        region = next((r for r in self.area.regions if r.type == 'WINDOW'), None)
        return event.mouse_x - region.x, event.mouse_y - region.y, region

    def _inside(self, event):
        x, y, region = self._xy(event)
        return (x, y) if (0 <= x < region.width and 0 <= y < region.height) else None

    def cancel(self, context):          # Blender ended the modal itself (file load, window closed)
        self._end(context)

    _hover_t = 0.0
    _hover_xy = None

    def _hover(self, context, xy):
        """The socket marks under the mouse (only while a click modal runs): at most one look every HOVER_GAP seconds
        and only after the mouse has moved a few pixels."""
        h = self._hud
        if h is None or not hasattr(self, "_marks_at"):
            return
        if xy is None:
            h.marks = []
            return
        now = time.monotonic()
        if now - self._hover_t < HOVER_GAP:
            return
        if self._hover_xy is not None and (Vector(xy) - Vector(self._hover_xy)).length < 4.0:
            return
        self._hover_t, self._hover_xy = now, xy
        h.marks = self._marks_at(context, xy)

    def modal(self, context, event):
        try:
            if event.type == 'RIGHTMOUSE':
                return {'RUNNING_MODAL'} if event.value != 'RELEASE' else self._finish(context)
            if event.type in ('ESC', 'RET', 'NUMPAD_ENTER') and event.value == 'PRESS':
                return self._finish(context)
            if event.type == 'MOUSEMOVE' and self._hud is not None:
                self._hud.mouse = self._inside(event)
                self._hover(context, self._hud.mouse)
                self._redraw()
                return {'PASS_THROUGH'}
            if event.type == 'LEFTMOUSE':
                xy = self._inside(event) if hasattr(self, "_pick") else None
                if xy is None and hasattr(self, "_pick"):
                    return {'PASS_THROUGH'}                    # a click on the sidebar or a header is not ours
                if event.value == 'PRESS':
                    self._pick(context, xy)
                return {'RUNNING_MODAL'}                       # press and release both stay with us
        except ReferenceError:                                 # the area went away
            return self._finish(context)
        return {'PASS_THROUGH'}                                # navigation, hover and everything else


class ZK_OT_twine_route_pick(_RunModal, bpy.types.Operator):
    bl_idname = "view3d.zk_twine_route_pick"
    bl_label = "Route in Click Order"
    bl_description = "Click devices in the order you want: each click connects the previous device to it with the " \
                     "chosen cable, at the socket nearest your click (it snaps when you are close), so you choose " \
                     "the side. Click the current device again to choose the side the next cable leaves from. " \
                     "Right-click, Enter or Esc ends; Ctrl+Z undoes the whole run"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        if cable_rig.load_sockets() is None:
            self.report({'ERROR'}, "twine_sockets.json is missing: reinstall the add-on")
            return {'CANCELLED'}
        active = context.view_layer.objects.active
        self.current = active if active is not None and active.select_get() and is_device(active) else None
        self.cur_p = None            # the socket the next cable leaves from (None: the one nearest the next click)
        self.made = 0
        refresh_all()
        self._begin(context, "", [])
        self._status(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _status(self, context):
        kind = dict((i[0], i[1]) for i in LINE_TYPES)[settings_of(context).line_type]
        h = self._hud
        if h is not None:
            h.title = "ROUTE IN CLICK ORDER  -  %s" % kind
            h.lines = ["%s: %s" % ("From" if self.current is not None else "Start",
                                    self.current.name if self.current is not None else "click the first device"),
                       "Click near the socket you want (it snaps when close)   |   %d cable%s made" % (
                           self.made, "" if self.made == 1 else "s"),
                       "Click the device again to choose which side the next cable leaves from",
                       "Right-click, Enter or Esc to finish"]
            if self.current is None:
                h.anchor = None
            elif self.cur_p is not None:
                h.anchor = world_of(self.current, self.cur_p)
            else:
                h.anchor = self.current.matrix_world.translation.copy()
        context.workspace.status_text_set("%s cable click order: click the next device   (right-click / Enter / Esc to "
                                          "finish)" % kind)
        self._redraw()

    def _marks_at(self, context, xy):
        """The sockets of the device under the mouse (small) and the one a click would use (ring)."""
        s = settings_of(context)
        doc = cable_rig.load_sockets()
        kind = s.line_type
        taken = taken_sockets(context.scene, kind)
        dev, p, _l, _snapped = pick_socket(context, self.area, xy, kind, taken, doc)
        if dev is None or p is None:
            return []
        return [(world_of(dev, q), q == p) for q, _lq in device_sockets(doc, dev, kind, taken)]

    def modal(self, context, event):
        if event.type == 'LEFTMOUSE':
            try:
                xy = self._inside(event)
            except ReferenceError:
                return self._finish(context)
            if xy is None:
                return {'PASS_THROUGH'}                        # a click on the sidebar or a header is not ours
            if event.value == 'PRESS':
                self._click(context, xy)
            return {'RUNNING_MODAL'}                           # press and release both stay with us
        return _RunModal.modal(self, context, event)

    def _click(self, context, xy):
        s = settings_of(context)
        doc = cable_rig.load_sockets()
        kind = s.line_type
        taken = taken_sockets(context.scene, kind)
        dev, pb, _lb, snapped = pick_socket(context, self.area, xy, kind, taken, doc)
        if dev is None:
            self.report({'INFO'}, "No device there")
            return
        if pb is None:
            self.report({'WARNING'}, no_socket_message(doc, dev, kind, taken))
            return
        if dev == self.current:
            self.cur_p = pb                                    # clicking the current device again: this side leaves
            self._status(context)
            return
        pa = None
        if self.current is not None:
            prev = device_sockets(doc, self.current, kind, taken)
            if not prev:
                self.report({'WARNING'}, no_socket_message(doc, self.current, kind, taken))
                return
            if self.cur_p is not None and any(q == self.cur_p for q, _lq in prev):
                pa = self.cur_p
            else:
                wb = world_of(dev, pb)
                pa = min(prev, key=lambda sl: (world_of(self.current, sl[0]) - wb).length)[0]
            d = (world_of(self.current, pa) - world_of(dev, pb)).length
            if over_length(kind, d):
                self.report({'WARNING'}, long_note(d))
            lines, _c = make_cables(context, kind, s.binding, self.current, pa, dev, pb, max_len=segment_limit(s, kind))
            self.made += len(lines)
            _update(context)
        for o in context.view_layer.objects:
            o.select_set(False)
        dev.select_set(True)
        context.view_layer.objects.active = dev
        self.cur_p = pb if self.current is None else None     # the first click picks the side; after that, nearest
        self.current = dev
        self._status(context)

    def _finish(self, context):
        self._end(context)
        if self.made:
            self.report({'INFO'}, "Routed %d cable%s in click order" % (self.made, "" if self.made == 1 else "s"))
            return {'FINISHED'}
        return {'CANCELLED'}


def free_point(context, area, xy, near=None):
    """Where a Free Draw click lands when it is not on a socket (snapping is done by snap_socket, before this is asked):
    the first surface the ray hits (cables and controls are skipped), else the plane through `near` (the run's
    start) or the 3D cursor, facing the view. One ray per click, never on mouse move."""
    from bpy_extras import view3d_utils
    from mathutils import geometry
    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
    rv3d = area.spaces.active.region_3d
    scene = context.scene
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, xy)
    vec = view3d_utils.region_2d_to_vector_3d(region, rv3d, xy)
    graph = context.view_layer.depsgraph
    for _ in range(8):
        hit, loc, _n, _i, ob, _m = scene.ray_cast(graph, origin, vec)
        if not hit:
            break
        if ob is not None and (cable_rig.is_line(object_id(ob)) or ob.get("SnapID") == cable_rig.CONTROL_SNAP_ID):
            origin = loc + vec.normalized() * 1e-3
            continue
        return Vector(loc)
    co = Vector(near) if near is not None else Vector(scene.cursor.location)
    normal = rv3d.view_rotation @ Vector((0.0, 0.0, -1.0))
    hit = geometry.intersect_line_plane(origin, origin + vec * 1000.0, co, normal)
    return Vector(hit) if hit is not None else co


class ZK_OT_twine_draw(_RunModal, bpy.types.Operator):
    bl_idname = "view3d.zk_twine_draw"
    bl_label = "Free Draw"
    bl_description = "Draw the chosen cable or pipe between any two points: click the start, click the end (the run " \
                     "goes on from the end; N starts a new run). A click near a socket of this cable type snaps to " \
                     "it and connects to that device (hold Alt to switch snapping off); otherwise it lands on the " \
                     "surface under the mouse, else in the air at the run's depth. Segments apply. " \
                     "Right-click, Enter or Esc ends"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        if cable_rig.load_sockets() is None:
            self.report({'ERROR'}, "twine_sockets.json is missing: reinstall the add-on")
            return {'CANCELLED'}
        self.start = None             # (world point, control, device, socket) of the run's last point
        self.no_snap = False
        self.made = 0
        refresh_all()
        self._begin(context, "", [])
        self._status(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _status(self, context):
        kind = dict((i[0], i[1]) for i in LINE_TYPES)[settings_of(context).line_type]
        h = self._hud
        if h is not None:
            h.title = "FREE DRAW  -  %s" % kind
            h.lines = ["Click the %s" % ("start point" if self.start is None else "next point"),
                       "N: new run   |   Alt: no snapping   |   %d cable%s made" % (self.made, "" if self.made == 1
                                                                                    else "s"),
                       "Right-click, Enter or Esc to finish"]
            h.anchor = self.start[0] if self.start is not None else None
        context.workspace.status_text_set("Free draw %s: click points   (N new run, right-click / Enter / Esc to "
                                          "finish)" % kind)
        self._redraw()

    def modal(self, context, event):
        self.no_snap = bool(event.alt)
        if event.type == 'N' and event.value == 'PRESS':
            self.start = None
            self._status(context)
            return {'RUNNING_MODAL'}
        return _RunModal.modal(self, context, event)

    def _snap(self, context, xy):
        """(device, local socket point) within SNAP_PX of `xy`, or None (also when Alt is held)."""
        if self.no_snap:
            return None
        s = settings_of(context)
        doc = cable_rig.load_sockets()
        near = snap_socket(context, self.area, xy, s.line_type, taken_sockets(context.scene, s.line_type), doc)
        return None if near is None else (near[1], near[2])

    def _marks_at(self, context, xy):
        sock = self._snap(context, xy)
        free_draw_alarm(self, context, xy, sock)
        return [] if sock is None else [(world_of(sock[0], sock[1]), True)]

    def _pick(self, context, xy):
        sock = self._snap(context, xy)
        if sock is not None:
            self._add_point(context, world_of(*sock), sock)
        else:
            self._add_point(context, free_point(context, self.area, xy,
                                                near=self.start[0] if self.start is not None else None))

    def _add_point(self, context, world, sock=None):
        s = settings_of(context)
        kind = s.line_type
        dev, p = sock if sock is not None else (None, None)
        if self.start is None:
            self.start = (world, None, dev, p)
            self._status(context)
            return
        w0, c0, dev0, p0 = self.start
        if (world - w0).length < 0.02:
            self.report({'INFO'}, "Too short: click somewhere else")
            return
        if over_length(kind, (world - w0).length):
            self.report({'WARNING'}, long_note((world - w0).length))
        # a snapped end is bound to its device's socket; a free one is a free control. The start of a run joins the
        # first cable only (later cables start from the control the last one left).
        first = c0 is None and dev0 is not None
        lines, ctrls = make_cables(context, kind, s.binding, dev0 if first else None, p0 if first else w0,
                                   dev, p if dev is not None else world, max_len=segment_limit(s, kind), start_ctrl=c0)
        self.made += len(lines)
        self.start = (world, ctrls[-1], dev, p)
        if kind == 'TELEPORT' and dev is not None:
            self.start = None                       # that socket is full now: the run ends here
        _update(context)
        if getattr(self, "_hud", None) is not None:
            self._hud.alarm = ""
        self._status(context)

    def _finish(self, context):
        self._end(context)
        if self.made:
            self.report({'INFO'}, "Drew %d cable%s" % (self.made, "" if self.made == 1 else "s"))
            return {'FINISHED'}
        return {'CANCELLED'}


NODE_GAP = 0.20        # m between the origins of the two teleporters of a node
MIN_CABLE = 0.30       # the shortest cable Teleport Chain leaves between a node and the next thing
MAX_NODES = 500
LENGTH_TOL = 1e-5      # m: slack for single-precision world positions


def tele_chain_plan(p0, target, max_len, m3, sock, gap=NODE_GAP):
    """Where the nodes of an upright teleport chain go. p0 / target: world points of the first and last teleport
    sockets. m3: the 3x3 (turn and scale) of the teleporter being copied; sock: its teleport socket in its own space. A
    node is two copies of the teleporter facing each other `gap` apart, turned about the vertical so that their sockets
    are on the outer sides, along the way to the target: the cable arrives at the first socket and the next leaves the
    second. Even spacing (user, 2026-12-04): the fewest nodes for which no cable is longer than max_len, and every cable
    the same length. Returns [(matrix of the first, matrix of the second, entry socket, exit socket)] or raises
    ValueError when the nodes do not fit."""
    p0, target = Vector(p0), Vector(target)
    d = target - p0
    if d.length <= max_len + LENGTH_TOL:
        return []
    u = Vector((d.x, d.y, 0.0))
    u = u.normalized() if u.length > 1e-6 else Vector((1.0, 0.0, 0.0))
    h = m3 @ sock
    if math.hypot(h.x, h.y) < 1e-6:
        raise ValueError("The teleporter's socket is straight above its origin: cannot place a node")
    rz = lambda a: Matrix.Rotation(a, 3, 'Z')            # noqa: E731
    a3 = rz(math.atan2(-u.y, -u.x) - math.atan2(h.y, h.x)) @ m3
    b3 = rz(math.pi) @ a3
    sa, sb = a3 @ sock, b3 @ sock
    span = u * gap + sb - sa                              # from a node's entry socket to its exit socket
    for n in range(1, MAX_NODES + 1):
        step = (d - span * n) / (n + 1)                   # the cable, the same for all n + 1 of them
        if step.dot(d) <= 0.0 or step.length < MIN_CABLE:
            raise ValueError("The teleporters are too close together for a node (a node is %.1f m long)" % span.length)
        if step.length <= max_len + LENGTH_TOL:
            break
    else:
        raise ValueError("Too many nodes: raise the Length")
    nodes = []
    for i in range(1, n + 1):
        q = p0 + step * i + span * (i - 1)
        oa = q - sa
        nodes.append((Matrix.Translation(oa) @ a3.to_4x4(), Matrix.Translation(oa + u * gap) @ b3.to_4x4(), q,
                      q + span))
    return nodes


def tele_align_plan(p0, target, max_len, scale, sock, pattern='STAGGERED', gap=NODE_GAP, body=0.0):
    """Where the nodes of an aligned teleport chain go (user, 2026-12-04). The teleporter's up axis (local Y) lies on
    the line from p0 to target and the two sockets of a node face across it, level: the first (entry) on the left of
    the way, the second on the right. STAGGERED turns every other node half way round the line. The middle of a node's
    two sockets is on the line, and these middles divide it evenly: the fewest nodes for which no cable is longer than
    max_len. `scale`: the copied teleporter's world scale; `body`: its height, which nodes keep between them. Returns
    [(matrix of the first, matrix of the second, entry socket, exit socket, 3x3 turn of the node: Z along the line)]
    or raises ValueError."""
    return plan_aligned_run([p0, target], max_len, scale, sock, pattern, 0.0, gap, body)


def aligned_maker(scale, sock, pattern='STAGGERED', roll=0.0, gap=NODE_GAP, body=0.0):
    """What plan_aligned_run needs to make nodes: (node(mid, t, index), reach, height, shortest). node() makes the
    index-th node of a run (from 1) with its sockets' middle at `mid` and its axis along `t`."""
    up = Vector((0.0, 1.0, 0.0))                          # a Base Builder part's own up
    out = Vector((sock[0], 0.0, sock[2]))
    if out.length < 1e-6:
        raise ValueError("The teleporter's socket is straight above its origin: cannot place a node")
    reach = out.length * scale[0] + gap / 2.0             # how far a node's socket is from the line
    out.normalize()
    own = Matrix((out, up, out.cross(up)))                # rows: takes (out, up, third) to the world axes
    size = Matrix.Diagonal(Vector(scale))
    height = sock[1] * scale[1]
    shortest = max(body, 2.0 * abs(height) + MIN_CABLE)              # closer than this and the node bodies run into each other

    def node(mid, t, index):                              # the index-th node of the run (from 1), its middle at `mid`
        left = Vector((0.0, 0.0, 1.0)).cross(t)
        left = left.normalized() if left.length > 1e-6 else Vector((0.0, 1.0, 0.0))   # a vertical line
        if roll:
            left = Matrix.Rotation(roll, 3, t) @ left
        side = -left if (pattern == 'STAGGERED' and index % 2 == 0) else left

        def frame(o):                                     # a teleporter with its up on the line, its socket towards o
            return Matrix((o, t, o.cross(t))).transposed() @ own @ size

        a3, b3 = frame(side), frame(-side)
        origin = mid - t * height
        oa, ob = origin + side * (gap / 2), origin - side * (gap / 2)
        turn = Matrix((side, t.cross(side), t)).transposed()
        return (Matrix.Translation(oa) @ a3.to_4x4(), Matrix.Translation(ob) @ b3.to_4x4(), oa + a3 @ sock,
                ob + b3 @ sock, turn)

    return node, reach, height, shortest


def plan_aligned_run(points, max_len, scale, sock, pattern='STAGGERED', roll=0.0, gap=NODE_GAP, body=0.0):
    """tele_align_plan along a path: points[0] / points[-1] are the end teleporters' sockets, the points between are
    bends. A bend gets a node whose middle is on the point and whose axis is half way between the two legs; each leg is
    then spaced evenly on its own. `roll` (radians) turns every node about its axis from the level default. The
    pattern alternates along the whole run. Returns the nodes in order, as tele_align_plan does."""
    pts = [Vector(p) for p in points]
    legs = [b - a for a, b in zip(pts, pts[1:])]
    if len(legs) == 1 and legs[0].length <= max_len + LENGTH_TOL:
        return []
    node, reach, height, shortest = aligned_maker(scale, sock, pattern, roll, gap, body)

    if any(d.length < 1e-3 for d in legs):
        raise ValueError("Two points are on top of each other")
    result, leave = [], pts[0]
    for k, d in enumerate(legs):
        t = d.normalized()
        bend = k + 1 < len(legs)
        if bend:
            mid_axis = t + legs[k + 1].normalized()
            if mid_axis.length < 1e-3:
                raise ValueError("The run doubles back on itself at a bend")
            mid_axis.normalize()
        n = max(0 if len(legs) > 1 else 1, math.ceil(d.length / (max_len + 2.0 * reach)) - 2)   # no fewer can fit
        while True:
            if n > MAX_NODES:
                raise ValueError("Too many nodes: raise the Length")
            if d.length / (n + 1) < shortest - LENGTH_TOL:
                raise ValueError("Aligned nodes would be less than %.1f m apart: raise the Length or move the "
                                 "points apart" % shortest)
            first = len(result) + 1
            nodes = [node(pts[k] + d * (i / (n + 1)), t, first + i - 1) for i in range(1, n + 1)]
            if bend:
                nodes.append(node(pts[k + 1], mid_axis, first + n))
            chain = [leave] + [x for nd in nodes for x in (nd[2], nd[3])] + ([] if bend else [pts[-1]])
            if max((chain[i + 1] - chain[i]).length for i in range(0, len(chain) - 1, 2)) <= max_len + LENGTH_TOL:
                break
            n += 1
        result += nodes
        if nodes:
            leave = nodes[-1][3]
    return result


def upright_node(mid, u, m3, sock, gap=NODE_GAP):
    """One upright node whose two sockets have their middle at `mid`, looking back and on along the level direction
    `u` (as tele_chain_plan builds them): (matrix a, matrix b, entry socket, exit socket)."""
    h = m3 @ sock
    if math.hypot(h.x, h.y) < 1e-6:
        raise ValueError("The teleporter's socket is straight above its origin: cannot place a node")
    a3 = Matrix.Rotation(math.atan2(-u.y, -u.x) - math.atan2(h.y, h.x), 3, 'Z') @ m3
    b3 = Matrix.Rotation(math.pi, 3, 'Z') @ a3
    sa, sb = a3 @ sock, b3 @ sock
    span = u * gap + sb - sa
    entry = Vector(mid) - span / 2.0
    oa = entry - sa
    return Matrix.Translation(oa) @ a3.to_4x4(), Matrix.Translation(oa + u * gap) @ b3.to_4x4(), entry, entry + span


def _level(v):
    u = Vector((v.x, v.y, 0.0))
    return u.normalized() if u.length > 1e-6 else Vector()


def last_heading(points):
    """The level direction of travel where a path ends: the last leg that is not straight up or down."""
    for a, b in reversed(list(zip(points, points[1:]))):
        u = _level(Vector(b) - Vector(a))
        if u.length:
            return u
    return Vector((1.0, 0.0, 0.0))


def facing(m3, sock, direction):
    """`m3` turned about the vertical so that the teleport socket `sock` looks along the level `direction`."""
    h = m3 @ sock
    return Matrix.Rotation(math.atan2(direction.y, direction.x) - math.atan2(h.y, h.x), 3, 'Z') @ m3


def plan_upright_run(points, max_len, m3, sock, gap=NODE_GAP):
    """tele_chain_plan along a path (see plan_aligned_run): a node at each bend, turned half way between the legs,
    each leg then spaced evenly on its own."""
    pts = [Vector(p) for p in points]
    if len(pts) == 2:
        return tele_chain_plan(pts[0], pts[1], max_len, m3, sock, gap)
    legs = [b - a for a, b in zip(pts, pts[1:])]
    if any(d.length < 1e-3 for d in legs):
        raise ValueError("Two points are on top of each other")
    bends = []
    for k in range(len(legs) - 1):
        a, b = _level(legs[k]), _level(legs[k + 1])
        u = a + b
        if u.length < 1e-3:
            if a.length > 1e-3 and b.length > 1e-3:
                raise ValueError("The run doubles back on itself at a bend")
            u = a if a.length > 1e-3 else Vector((1.0, 0.0, 0.0))
        bends.append(upright_node(pts[k + 1], u.normalized(), m3, sock, gap))
    result = []
    for k, d in enumerate(legs):
        leave = pts[0] if k == 0 else bends[k - 1][3]
        arrive = pts[-1] if k == len(legs) - 1 else bends[k][2]
        if (arrive - leave).dot(d.normalized()) < MIN_CABLE:
            raise ValueError("Two points are too close together for the nodes between them")
        result += tele_chain_plan(leave, arrive, max_len, m3, sock, gap)
        if k < len(bends):
            result.append(bends[k])
    return result


def cable_lengths(p0, nodes, target):
    """The length of every teleport cable of a planned run."""
    pts = [Vector(p0)] + [x for n in nodes for x in (n[2], n[3])] + [Vector(target)]
    return [(pts[i + 1] - pts[i]).length for i in range(0, len(pts), 2)]


def copy_teleporter(src, name, matrix):
    """A teleporter like `src` (same part, shared mesh and collections) at `matrix`."""
    n = src.copy()
    n.animation_data_clear()
    for con in list(n.constraints):
        n.constraints.remove(con)
    n.parent = None
    for k in cable_rig.CONTROL_BINDING_PROPS:
        if k in n:
            del n[k]
    n.name = cable_rig._free_name(name)
    for col in (list(src.users_collection) or [bpy.context.scene.collection]):
        col.objects.link(n)
    n.matrix_world = matrix
    return n


def casing_template(s, teleporter=None):
    """The recorded casing (twine_casing.Template), or None when Casing is off. Raises ValueError when no casing is
    set, a part of it was deleted, or the chain's teleporter is not the kind the casing was measured on."""
    if not s.casing:
        return None
    if not len(s.casing_pieces):
        raise ValueError("Casing is on but no casing is set: select a part (and a node, to copy how it sits), then "
                         "Use as Casing")
    if teleporter is not None and object_id(teleporter) != s.casing_tele:
        raise ValueError("The casing was set on a %s node; this chain copies %s" % (s.casing_tele,
                                                                                    object_id(teleporter)))
    items = []
    for it in s.casing_pieces:
        ob = it.ob
        if ob is None or not ob.users_scene:
            raise ValueError("The casing part was deleted: select a part, then Use as Casing again")
        items.append((ob, Matrix([tuple(it.rel[i * 4:i * 4 + 4]) for i in range(4)])))
    return twine_casing.Template(items, s.casing_tele)


def body_points(ob, matrix=None):
    """World corners of a teleporter's bound box (at `matrix`, or where it stands) and its origin."""
    mw = ob.matrix_world if matrix is None else matrix
    return [mw @ Vector(c) for c in ob.bound_box] + [mw.translation.copy()]


def plan_casing(s, template_ob, sock, path, nodes, align_args, start_body, end_body):
    """Nodes and casing pieces for a run when Casing is on: (nodes, pieces). Aligned runs are replanned with the
    casing's rules (twine_casing.plan_cased_run); upright nodes keep their places and get one casing each."""
    tmpl = casing_template(s, template_ob)
    if tmpl is None:
        return nodes, []
    if s.tele_align:
        node, _reach, height, shortest = aligned_maker(*align_args)
        return twine_casing.plan_cased_run(path, s.segment_length, node, height, shortest, tmpl, sock, start_body,
                                           end_body, s.casing_continuous, stagger=s.tele_pattern == 'STAGGERED')
    return nodes, twine_casing.upright_casing(tmpl, nodes, sock)


class ZK_OT_twine_tele_chain(bpy.types.Operator):
    bl_idname = "object.zk_twine_tele_chain"
    bl_label = "Teleport Chain"
    bl_description = "Chain two selected teleporters (the active one is the start) with teleport cables no longer than " \
                     "the Length: the fewest nodes that fit, evenly spaced. A node is two teleporters facing each " \
                     "other (origins 20 cm apart, bound to one empty); Align to Line tips the nodes along the run. " \
                     "With the lightning bolt on, a node's two power terminals are wired to each other"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        s = settings_of(context)
        doc = _doc()
        if doc is None:
            self.report({'ERROR'}, "twine_sockets.json is missing: reinstall the add-on")
            return {'CANCELLED'}
        refresh_all()
        devs = _devices(context)
        if len(devs) != 2:
            self.report({'WARNING'}, "Select the two teleporters to chain (found %d devices)" % len(devs))
            return {'CANCELLED'}
        active = context.view_layer.objects.active
        start = active if active in devs else devs[0]
        end = devs[1] if devs[0] == start else devs[0]
        taken = taken_sockets(context.scene, 'TELEPORT')
        ss, es = device_sockets(doc, start, 'TELEPORT', taken), device_sockets(doc, end, 'TELEPORT', taken)
        for dev, socks in ((start, ss), (end, es)):
            if not socks:
                self.report({'WARNING'}, no_socket_message(doc, dev, 'TELEPORT', taken))
                return {'CANCELLED'}
        pa, pb = ss[0][0], es[0][0]
        wa, wb = world_of(start, pa), world_of(end, pb)
        try:
            if s.tele_align:
                scale = start.matrix_world.to_scale()
                tall = [c[1] for c in start.bound_box]                    # its own up is local Y
                nodes = tele_align_plan(wa, wb, s.segment_length, scale, pa, s.tele_pattern,
                                        body=(max(tall) - min(tall)) * scale[1])
            else:
                nodes = tele_chain_plan(wa, wb, s.segment_length, start.matrix_world.to_3x3(), pa)
            casing = []
            if s.casing:
                twine_casing.clear_cache()
                scale = start.matrix_world.to_scale()
                tall = [c[1] for c in start.bound_box]
                nodes, casing = plan_casing(s, start, pa, [wa, wb], nodes,
                                            (scale, pa, s.tele_pattern, 0.0, NODE_GAP,
                                             (max(tall) - min(tall)) * scale[1]),
                                            body_points(start), body_points(end))
        except ValueError as e:
            self.report({'WARNING'}, str(e))
            return {'CANCELLED'}
        cased = []
        made, power, links = build_chain(context, s, doc, start, start, pa, end, pb, nodes, casing, cased)
        _update(context)
        report_chain(self, s, made, nodes, power, links, cased)
        return {'FINISHED'}


class ZK_OT_twine_use_casing(bpy.types.Operator):
    bl_idname = "object.zk_twine_use_casing"
    bl_label = "Use as Casing"
    bl_description = "Select one part, then press: with Casing on, Teleport Chain and Draw Chain put a copy of it " \
                     "round every node they make, centered on the node with its longest side along the line. To " \
                     "place it yourself, put it round one node and select the node too: every node gets it the " \
                     "same way. Refused when the part crosses the node's clear zone or is scaled unevenly"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        s = settings_of(context)
        doc = _doc()
        if doc is None:
            self.report({'ERROR'}, "twine_sockets.json is missing: reinstall the add-on")
            return {'CANCELLED'}
        sel = list(context.selected_objects)
        teles = [o for o in sel if is_device(o) and device_sockets(doc, o, 'TELEPORT')]
        empties = [o for o in sel if o.type == 'EMPTY' and o.get("twine_node")]
        for t in teles:
            if t.parent is not None and t.parent.get("twine_node") and t.parent not in empties:
                empties.append(t.parent)
        if len(empties) > 1:
            self.report({'WARNING'}, "Select one part, and at most one node (found %d nodes)" % len(empties))
            return {'CANCELLED'}
        if empties:
            pair = [o for o in bpy.data.objects if o.parent == empties[0] and is_device(o)
                    and device_sockets(doc, o, 'TELEPORT')]
        else:
            pair = teles
        pair = sorted(pair, key=lambda o: o.name)
        used = set(pair) | set(empties) | set(teles)
        parts = [o for o in sel if o not in used and o.type == 'MESH' and not cable_rig.is_line(object_id(o))
                 and o.get("SnapID") != cable_rig.CONTROL_SNAP_ID]
        if len(parts) != 1:
            self.report({'WARNING'}, "Select one part to use as the casing (found %d)" % len(parts)
                        if parts else "Select the part to use as the casing")
            return {'CANCELLED'}
        ob = parts[0]
        twine_casing.clear_cache()
        try:
            if pair or empties:                             # copy the placement round the selected node
                if len(pair) != 2:
                    raise ValueError("Select one node: its empty, or its two teleporters (found %d teleporters)"
                                     % len(pair))
                if twine_casing.uniform_scale(ob.matrix_world) is None:
                    raise ValueError("%s is scaled more along one axis than another (or mirrored): in game it "
                                     "would go back to 1x. Use a part with an even scale" % ob.name)
                sock = device_sockets(doc, pair[0], 'TELEPORT')[0][0]
                frame = twine_casing.node_frame(pair[0].matrix_world, pair[1].matrix_world, sock)
                tele, rel, how = object_id(pair[0]), frame.inverted() @ ob.matrix_world, "as placed"
            else:                                           # automatic: centered, longest side along the line
                tele = s.casing_tele or "U_MINIPORTAL"
                if twine_casing.zone_dims(tele) is None:
                    tele = "U_MINIPORTAL"
                rel, how = twine_casing.auto_placement(ob, tele), "centered on each node"
            tmpl = twine_casing.Template([(ob, rel)], tele)
            err = twine_casing.check_template(tmpl)
        except ValueError as e:
            err = str(e)
        if err:
            self.report({'WARNING'}, "Not set: " + err)
            return {'CANCELLED'}
        s.casing_pieces.clear()
        it = s.casing_pieces.add()
        it.ob = ob
        it.rel = [rel[i][j] for i in range(4) for j in range(4)]
        s.casing_tele, s.casing_length, s.casing = tele, tmpl.length, True
        self.report({'INFO'}, "Casing set: %s, %.1f m along the line, %s. Casing is on" % (ob.name, tmpl.length, how))
        return {'FINISHED'}


def file_node(scene, objects):
    """Move a node's empty and teleporters into the ZK Teleport collection."""
    col = cable_rig.cable_collection(scene, LINE_OF['TELEPORT'])
    mine = {scene.collection, *scene.collection.children_recursive}
    for ob in objects:
        old = list(ob.users_collection)
        if col not in old:
            col.objects.link(ob)
        for c in old:
            if c != col and c in mine:
                c.objects.unlink(ob)


def build_chain(context, s, doc, template, start, pa, end, pb, nodes, casing=(), cased=None):
    """Make the planned nodes (copies of `template`) and the cables from `start`'s socket pa to `end`'s socket pb, and
    the planned casing pieces (twine_casing.Piece; a node's parented to its empty), added to `cased`. Returns
    (teleport cables, power sockets, power cables made).
    Node Power (s.tele_power): a power cable between a node's two terminals, and (user, 2026-12-20) one alongside
    every teleport cable of the chain, from the power socket of the teleporter it leaves to that of the one it
    reaches, so the power run follows the Staggered / Zig-Zag pattern. A start or end device without a power
    socket only loses its own power cable."""
    empties = []
    power = device_sockets(doc, template, 'POWER') if s.tele_power else []   # Node Power
    tele = device_sockets(doc, template, 'TELEPORT')[0][0]
    cur, cur_p, links = start, pa, 0
    made = []
    psock, copies = {}, set()                              # copies: names of the node teleporters made here

    def power_of(dev):
        """The device's power socket (the first), or None."""
        if dev.name not in psock:
            got = power if dev.name in copies else device_sockets(doc, dev, 'POWER')
            psock[dev.name] = got[0][0] if got else None
        return psock[dev.name]

    def wire(a, b):
        """Node Power: a power cable from a's power socket to b's, alongside the teleport cable."""
        nonlocal links
        qa, qb = power_of(a), power_of(b)
        if qa is not None and qb is not None:
            links += len(make_cables(context, 'POWER', s.binding, a, qa, b, qb)[0])

    for i, (ma, mb, _q, _x, *turn) in enumerate(nodes, 1):
        na = copy_teleporter(template, "%s_NODE%d_A" % (start.name, i), ma)
        nb = copy_teleporter(template, "%s_NODE%d_B" % (start.name, i), mb)
        e = bind_group(context, [na, nb], "%s_NODE%d" % (start.name, i),   # one object: move and turn together
                       turn=turn[0] if turn else None)
        file_node(context.scene, (e, na, nb))
        empties.append(e)
        copies.update((na.name, nb.name))
        made += make_cables(context, 'TELEPORT', s.binding, cur, cur_p, na, tele)[0]
        if power:
            wire(cur, na)                                  # alongside the teleport cable into the node
            links += len(make_cables(context, 'POWER', s.binding, na, power[0][0], nb, power[0][0])[0])
        cur, cur_p = nb, tele
    made += make_cables(context, 'TELEPORT', s.binding, cur, cur_p, end, pb)[0]
    if power and nodes:
        wire(cur, end)                                     # alongside the last teleport cable
    if casing:
        got = twine_casing.make_pieces(casing, empties)
        if cased is not None:
            cased += got
    return made, power, links


def chain_report(s, made, nodes, power, links, cased=None):
    cables, longest = len(made), max(cable_rig.line_length(ln) for ln in made)
    note = ". Warning: " + long_note(longest) if over_length('TELEPORT', longest) else ""
    if cased:
        note = ", %d casing part%s" % (len(cased), "" if len(cased) == 1 else "s") + note
    return "Teleport chain: %d cable%s, %d node%s (longest cable %.1f m)%s" % (
        cables, "" if cables == 1 else "s", len(nodes), "" if len(nodes) == 1 else "s", longest,
        "" if not nodes or not s.tele_power else ", %d power cable%s" % (links, "" if links == 1 else "s") if power
        else ", no power socket to wire the nodes") + note


def report_chain(op, s, made, nodes, power, links, cased=None):
    longest = max(cable_rig.line_length(ln) for ln in made)
    op.report({'WARNING'} if over_length('TELEPORT', longest) else {'INFO'},
              chain_report(s, made, nodes, power, links, cased))


# ---------------------------------------------------------------- Draw Chain (step 4)

ROLL_STEP = 15                       # degrees per roll step when Blender's Rotation Increment cannot be read
TELEPORTER_ID = "U_MINIPORTAL"       # what Draw Chain adds to a scene with no teleporter
_stats = {"scans": 0, "plans": 0}    # work counters (overhead tests)


def chain_buttons(width, height, ui, lines):
    """The heads-up roll buttons under a banner of `lines` text lines: [(key, x0, y0, x1, y1)] in region pixels."""
    size = 15.0 * ui
    y1 = height - 52.0 * ui - (lines + 0.5) * size * 1.45 - 6.0 * ui
    y0 = y1 - 30.0 * ui
    out, x = [], width / 2.0 - 170.0 * ui
    for key, w in (("minus", 110.0), ("level", 112.0), ("plus", 110.0)):
        out.append((key, x, y0, x + w * ui, y1))
        x += (w + 4.0) * ui
    return out


GHOST_ALPHA = 0.45


def ghost_geometry(mesh, color):
    """(positions, colors) as (3 x triangles, 3 / 4) arrays for the see-through teleporter preview: the mesh in its own
    space, each face shaded by its normal so the shape reads without scene lights."""
    import numpy as np
    mesh.calc_loop_triangles()
    n = len(mesh.loop_triangles)
    verts = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", verts)
    index = np.empty(n * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", index)
    normal = np.empty(n * 3, dtype=np.float32)
    mesh.loop_triangles.foreach_get("normal", normal)
    pos = verts.reshape(-1, 3)[index]
    shade = 0.55 + 0.45 * np.abs(normal.reshape(-1, 3) @ np.array((0.35, 0.55, 0.76), dtype=np.float32))
    cols = np.empty((n * 3, 4), dtype=np.float32)
    cols[:, :3] = np.repeat(shade, 3)[:, None] * np.array(color[:3], dtype=np.float32)
    cols[:, 3] = GHOST_ALPHA
    return pos, cols


def ghost_matrices(plan):
    """Every teleporter Enter would make for a plan: new end teleporters and both halves of each node."""
    if plan is None:
        return []
    out = [m for m in (plan[k] for k in ("new_start", "new_end", "turn_start", "turn_end")) if m is not None]
    for node in plan["nodes"]:
        out += [node[0], node[1]]
    return out


class ChainHud(Hud):
    """The Draw Chain banner plus the planned run (cables and nodes) and, for aligned nodes, the roll buttons."""

    def __init__(self, area):
        super().__init__(area, 'TELEPORT')
        self.segments = []           # [(world a, world b)] planned cables
        self.points = []             # world socket-level points of the clicks (and the one under the mouse)
        self.nodes = []              # world middles of the planned nodes
        self.roll = None             # degrees, or None: no roll buttons (upright nodes)
        self.step = float(ROLL_STEP) # degrees per roll step (Blender's major Rotation Increment)
        self.ghosts = []             # world matrices of the teleporters the run would make
        self.ghost_mesh = None       # name of the mesh they show
        self._batch = None           # (mesh name, GPU batch): built once per mesh
        self._view_handle = None

    def start(self):
        super().start()
        self._view_handle = bpy.types.SpaceView3D.draw_handler_add(self.draw_ghosts, (), 'WINDOW', 'POST_VIEW')

    def stop(self):
        super().stop()
        if self._view_handle is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(self._view_handle, 'WINDOW')
            except (ValueError, RuntimeError):
                pass
            self._view_handle = None
        self._batch = None

    def draw_ghosts(self):
        try:
            if bpy.context.area != self.area or not self.ghosts:
                return
            mesh = bpy.data.meshes.get(self.ghost_mesh or "")
            if mesh is None:
                return
            import gpu
            from gpu_extras.batch import batch_for_shader
            shader = gpu.shader.from_builtin('SMOOTH_COLOR')
            if self._batch is None or self._batch[0] != mesh.name:
                pos, cols = ghost_geometry(mesh, self.accent())
                self._batch = (mesh.name, batch_for_shader(shader, 'TRIS', {"pos": pos, "color": cols}))
            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE')           # visible through the ship
            gpu.state.face_culling_set('BACK')
            try:
                shader.bind()
                for m in self.ghosts:
                    with gpu.matrix.push_pop():
                        gpu.matrix.multiply_matrix(m)
                        self._batch[1].draw(shader)
            finally:
                gpu.state.face_culling_set('NONE')
                gpu.state.blend_set('NONE')
        except (ReferenceError, AttributeError, TypeError, ValueError):   # the area or mesh went away mid-draw
            pass

    def paint(self, region, rv3d, ui):
        from bpy_extras import view3d_utils
        super().paint(region, rv3d, ui)
        col = self.accent()

        def flat(w):
            return view3d_utils.location_3d_to_region_2d(region, rv3d, w)

        if rv3d is not None:
            for a, b in self.segments:
                p, q = flat(a), flat(b)
                if p is not None and q is not None:
                    dpad._fill(_bar(p.x, p.y, q.x, q.y, 2.5 * ui), (col[0], col[1], col[2], 0.9))
            for w in self.nodes:
                q = flat(w)
                if q is not None:
                    dpad._fill(_ring(q.x, q.y, 6 * ui, 2 * ui, 16), (1.0, 1.0, 1.0, 0.9))
            for w in self.points:
                q = flat(w)
                if q is not None:
                    dpad._fill(_ring(q.x, q.y, 9 * ui, 3 * ui, 20), col)
        if self.roll is not None:
            labels = {"minus": "Roll -%g\u00b0" % round(self.step, 1), "level": "Roll %g\u00b0" % round(self.roll, 1),
                      "plus": "Roll +%g\u00b0" % round(self.step, 1)}
            for key, x0, y0, x1, y1 in chain_buttons(region.width, region.height, ui, 1 + len(self.lines)):
                dpad._fill(dpad._rrect(x0, y0, x1, y1, 6 * ui), (0.16, 0.17, 0.2, 0.95))
                dpad._text(x0 + 14 * ui, y0 + 9 * ui, labels[key], (1.0, 1.0, 1.0, 1.0), 14.0 * ui)


class ZK_OT_twine_chain_draw(_RunModal, bpy.types.Operator):
    bl_idname = "view3d.zk_twine_chain_draw"
    bl_label = "Draw Chain"
    bl_description = "Draw a teleport chain: click the start (a teleporter, or any spot for a new one), any bends, " \
                     "then the end. Both end teleporters turn to face the line (one is added if the scene has none). A node goes at each bend and each leg is spaced evenly within the Length. Clicking " \
                     "an existing teleporter as the end builds the run; for an end in open space, Enter " \
                     "or right-click builds it (one undo step), Backspace removes the last point, Esc cancels"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        if not self._setup(context):
            return {'CANCELLED'}
        self.area = context.area
        self._hud = ChainHud(self.area)
        self._hud.start()
        try:
            context.window.cursor_modal_set('CROSSHAIR')
        except (AttributeError, TypeError, RuntimeError):
            pass
        self._refresh(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _setup(self, context):
        """One pass over the scene when the tool starts: the teleporters, and which one to copy."""
        doc = cable_rig.load_sockets()
        if doc is None:
            self.report({'ERROR'}, "twine_sockets.json is missing: reinstall the add-on")
            return False
        refresh_all()
        _stats["scans"] += 1
        taken = taken_sockets(context.scene, 'TELEPORT')
        self.teles = {}                      # name: free teleport socket (local), or None when it has its cable
        for ob in context.scene.objects:
            if is_device(ob) and ob.visible_get() and device_sockets(doc, ob, 'TELEPORT'):
                free = device_sockets(doc, ob, 'TELEPORT', taken)
                self.teles[ob.name] = free[0][0] if free else None
        self.temp = None                     # a teleporter made only to be copied, removed when the tool ends
        active = context.view_layer.objects.active
        if self.teles:
            spare = [n for n in self.teles if bpy.data.objects[n].parent is None]
            self.fallback = active.name if active is not None and active.name in self.teles else (spare or
                                                                                                 list(self.teles))[0]
        else:
            new = broom._from_builder(context, TELEPORTER_ID)
            if new is None:
                self.report({'WARNING'}, "Draw Chain needs the Base Builder to add a teleporter: or place one first")
                return False
            context.view_layer.update()
            new.hide_set(True)
            self.temp = self.fallback = new.name
        self.clicks = []                     # [(stand point, teleporter name or None)]
        self.tentative = None                # the same, under the mouse
        self.roll = 0.0
        self.no_snap = False
        self.plan = None
        self.error = ""
        return True

    def _end(self, context):
        _RunModal._end(self, context)
        temp = bpy.data.objects.get(self.temp or "")
        self.temp = None
        if temp is not None:
            bpy.data.objects.remove(temp)

    # ---- planning (pure: nothing is made until Enter)

    def _template(self, clicks):
        for _p, name in (clicks[:1] + clicks[-1:]):
            if name is not None:
                return bpy.data.objects[name]
        return bpy.data.objects[self.fallback]

    def _plan(self, context, clicks):
        """What Enter would build for `clicks`: a dict, or raises ValueError."""
        _stats["plans"] += 1
        s = settings_of(context)
        doc = cable_rig.load_sockets()
        template = self._template(clicks)
        sock = device_sockets(doc, template, 'TELEPORT')[0][0]
        scale = template.matrix_world.to_scale()
        standing = Matrix.Rotation(math.pi / 2, 3, 'X') @ Matrix.Diagonal(scale)
        lift = Vector((0.0, 0.0, (standing @ sock).z))
        (first, first_name), (last, last_name) = clicks[0], clicks[-1]
        bends = [p + lift for p, _n in clicks[1:-1]]
        stops = [first + lift] + bends + [last + lift]
        # both end teleporters stand with their socket towards the cable, so their openings look down the line. A new
        # one is made upright; one already in the scene is turned where it stands, unless it belongs to something
        towards = (-last_heading(stops[::-1]), -last_heading(stops))          # (from the start, from the end)
        ends = []
        for (point, name), way in zip((clicks[0], clicks[-1]), towards):
            new = turn = None
            if name is None:
                new = Matrix.Translation(point) @ facing(standing, sock, way).to_4x4()
                ends.append((new @ sock, new, turn))
                continue
            ob = bpy.data.objects[name]
            mw = ob.matrix_world
            if ob.parent is None:
                turn = Matrix.Translation(mw.translation) @ facing(mw.to_3x3(), self.teles[name], way).to_4x4()
                ends.append((turn @ self.teles[name], new, turn))
            else:
                ends.append((world_of(ob, self.teles[name]), new, turn))
        (p0, new_start, turn_start), (p1, new_end, turn_end) = ends
        m3 = (new_start or turn_start or bpy.data.objects[first_name].matrix_world).to_3x3()
        path = [p0] + bends + [p1]
        if s.tele_align:
            tall = [c[1] for c in template.bound_box]
            nodes = plan_aligned_run(path, s.segment_length, scale, sock, s.tele_pattern, math.radians(self.roll),
                                     body=(max(tall) - min(tall)) * scale[1])
        else:
            nodes = plan_upright_run(path, s.segment_length, m3, sock)
        casing = []
        if s.casing:
            def body(name, new, turn):
                if new is not None:
                    return body_points(template, new)
                return body_points(bpy.data.objects[name], turn)
            tall = [c[1] for c in template.bound_box]
            nodes, casing = plan_casing(s, template, sock, path, nodes,
                                        (scale, sock, s.tele_pattern, math.radians(self.roll), NODE_GAP,
                                         (max(tall) - min(tall)) * scale[1]),
                                        body(first_name, new_start, turn_start), body(last_name, new_end, turn_end))
        ls = cable_lengths(p0, nodes, p1)
        if max(ls) > s.segment_length + 1e-3:
            raise ValueError("A cable would be %.1f m: move the points apart or raise the Length" % max(ls))
        return {"template": template, "sock": sock, "start": first_name, "end": last_name, "new_start": new_start,
                "new_end": new_end, "turn_start": turn_start, "turn_end": turn_end, "p0": p0, "p1": p1, "nodes": nodes, "longest": max(ls), "path": path,
                "casing": casing}

    def _refresh(self, context):
        """Replan for the clicks plus the point under the mouse and update the banner and preview."""
        clicks = list(self.clicks)
        if self.tentative is not None and not (clicks and clicks[-1][1] is not None and len(clicks) > 1):
            clicks.append(self.tentative)
        self.plan, self.error = None, ""
        if len(clicks) > 1:
            try:
                self.plan = self._plan(context, clicks)
            except (ValueError, KeyError) as e:
                self.error = str(e)
        h = self._hud
        if h is None:
            return
        s = settings_of(context)
        p = self.plan
        h.title = "DRAW CHAIN  -  %s nodes" % ("aligned" if s.tele_align else "upright")
        if p is not None:
            state = "Nodes: %d   |   longest cable %.1f m (limit %.1f m)" % (len(p["nodes"]), p["longest"],
                                                                            s.segment_length)
            if p["casing"]:
                state += "   |   casing parts: %d" % len(p["casing"])
            if over_length('TELEPORT', p["longest"]):
                state += "   |   OVER the recommended 10 m"
        elif self.error:
            state = self.error
        else:
            state = "Click the start: a teleporter, or any spot" if not self.clicks else "Click a bend or the end"
        h.lines = [state, "Teleporter or Enter / right-click: build   |   Backspace: remove point   |   Esc: cancel"]
        h.roll = self.roll if s.tele_align else None
        h.step = snap_step(context.scene)
        h.alarm = ""
        if p is not None and over_length('TELEPORT', p["longest"]):
            h.alarm = alarm_length(p["longest"])
        elif self.error:
            h.alarm = alarm_short(self.error)
        h.segments, h.nodes, h.points = [], [], []
        h.ghosts = ghost_matrices(p)
        if p is not None:
            h.ghost_mesh = p["template"].data.name
            pts = [p["p0"]] + [x for n in p["nodes"] for x in (n[2], n[3])] + [p["p1"]]
            h.segments = [(pts[i], pts[i + 1]) for i in range(0, len(pts), 2)]
            h.nodes = [(n[2] + n[3]) / 2.0 for n in p["nodes"]]
            h.points = p["path"]
        elif clicks:
            h.points = [c[0] for c in clicks]
        context.workspace.status_text_set("Draw Chain: click start, bends, end   (Enter build, Backspace remove "
                                          "point, wheel or [ ] roll, Alt no snapping, Esc cancel)")
        self._redraw()

    # ---- input

    def _teleporter_at(self, context, xy):
        """The teleporter a click at `xy` means: one whose socket or origin is near it on screen, else one the ray
        hits. Looks only at the teleporters found when the tool started."""
        from bpy_extras import view3d_utils
        region = next((r for r in self.area.regions if r.type == 'WINDOW'), None)
        rv3d = self.area.spaces.active.region_3d
        ui = max(context.preferences.system.ui_scale, 0.5)
        mouse, best = Vector(xy), None
        for name, sock in self.teles.items():
            ob = bpy.data.objects.get(name)
            if ob is None:
                continue
            spots = [(ob.matrix_world.translation, PICK_RADIUS * ui)]
            if sock is not None:
                spots.append((world_of(ob, sock), SNAP_PX * ui))
            for w, limit in spots:
                q = view3d_utils.location_3d_to_region_2d(region, rv3d, w)
                if q is not None and (q - mouse).length <= limit and (best is None or (q - mouse).length < best[0]):
                    best = ((q - mouse).length, name)
        if best is not None:
            return best[1]
        origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, xy)
        vec = view3d_utils.region_2d_to_vector_3d(region, rv3d, xy)
        hit, _loc, _n, _i, ob, _m = context.scene.ray_cast(context.view_layer.depsgraph, origin, vec)
        dev = device_of(ob) if hit else None
        return dev.name if dev is not None and dev.name in self.teles else None

    def _target(self, context, xy):
        """(stand point, teleporter name or None) for the mouse at `xy`."""
        name = None if self.no_snap else self._teleporter_at(context, xy)
        if name is not None:
            return bpy.data.objects[name].matrix_world.translation.copy(), name
        return free_point(context, self.area, xy, near=self.clicks[-1][0] if self.clicks else None), None

    def _add(self, context, point, name=None):
        if len(self.clicks) > 1 and self.clicks[-1][1] is not None:
            self.report({'INFO'}, "The run already ends on %s: Backspace to take it back" % self.clicks[-1][1])
            return
        if name is not None:
            if self.teles.get(name) is None:
                self.report({'WARNING'}, "%s's teleport socket already has a cable: Disconnect it first" % name)
                return
            if any(n == name for _p, n in self.clicks):
                return
        if self.clicks and (Vector(point) - self.clicks[-1][0]).length < 0.5:
            self.report({'INFO'}, "Too close to the last point")
            return
        self.clicks.append((Vector(point), name))
        self.tentative = None
        self._refresh(context)

    def _button_rects(self, context):
        if not settings_of(context).tele_align or self.area is None:
            return []
        region = next((r for r in self.area.regions if r.type == 'WINDOW'), None)
        ui = max(context.preferences.system.ui_scale, 0.5)
        lines = 1 + (len(self._hud.lines) if self._hud is not None else 2)
        return chain_buttons(region.width, region.height, ui, lines)

    def _over_buttons(self, context, xy):
        """True on or between the roll buttons and the banner above them."""
        rects = self._button_rects(context)
        return bool(rects) and rects[0][1] <= xy[0] <= rects[-1][3] and xy[1] >= rects[0][2]

    def _press_button(self, context, xy):
        """A click on a roll button; True when it was one."""
        for key, x0, y0, x1, y1 in self._button_rects(context):
            if x0 <= xy[0] <= x1 and y0 <= xy[1] <= y1:
                step = snap_step(context.scene)
                self._roll(context, {"minus": -step, "plus": step, "level": -self.roll}[key])
                return True
        return False

    def _roll(self, context, degrees):
        self.roll = (self.roll + degrees + 180.0) % 360.0 - 180.0
        if abs(self.roll) < 1e-6:
            self.roll = 0.0
        self._refresh(context)

    def modal(self, context, event):
        try:
            self.no_snap = bool(getattr(event, "alt", False))
            kind, press = event.type, event.value == 'PRESS'
            if kind == 'ESC' and press:
                self._end(context)
                return {'CANCELLED'}
            if kind == 'RIGHTMOUSE':
                return {'RUNNING_MODAL'} if event.value != 'RELEASE' else self._finish(context)
            if kind in ('RET', 'NUMPAD_ENTER') and press:
                return self._finish(context)
            if kind in ('BACK_SPACE', 'LEFT_BRACKET', 'RIGHT_BRACKET'):
                if press and kind == 'BACK_SPACE' and self.clicks:
                    self.clicks.pop()
                    self.tentative = None
                    self._refresh(context)
                elif press and kind != 'BACK_SPACE' and settings_of(context).tele_align:
                    step = snap_step(context.scene)
                    self._roll(context, step if kind == 'RIGHT_BRACKET' else -step)
                return {'RUNNING_MODAL'}
            if kind in WHEELS and settings_of(context).tele_align and not _modified(event) \
                    and self._inside(event) is not None:
                if press:                                      # user, 2026-12-09: the wheel rolls the preview
                    step = snap_step(context.scene)
                    self._roll(context, step if kind == 'WHEELUPMOUSE' else -step)
                return {'RUNNING_MODAL'}
            if kind in WHEELS and _modified(event) and self._inside(event) is not None:
                if press:                                      # a modifier zooms (user, 2026-12-10)
                    wheel_zoom(self, context, event)
                return {'RUNNING_MODAL'}                       # upright nodes or the sidebar: Blender's zoom / scroll
            if kind in ('DEL', 'X') or (kind == 'Z' and getattr(event, "ctrl", False)):
                return {'RUNNING_MODAL'}                      # no deleting or undo under a running draw
            if kind == 'MOUSEMOVE':
                xy = self._inside(event)
                if self._hud is not None:
                    self._hud.mouse = xy
                    if self._hud.alarm:
                        self._redraw()                         # the alarm follows the mouse
                self._move(context, xy)
                return {'PASS_THROUGH'}
            if kind == 'LEFTMOUSE':
                xy = self._inside(event)
                if xy is None:
                    return {'PASS_THROUGH'}                    # the sidebar or a header
                if press and not self._press_button(context, xy):
                    before = len(self.clicks)
                    self._add(context, *self._target(context, xy))
                    if before and len(self.clicks) > before and self.clicks[-1][1] is not None:
                        return self._finish(context)       # landing on a teleporter ends the run
                return {'RUNNING_MODAL'}
        except ReferenceError:                                 # the area went away
            self._end(context)
            return {'CANCELLED'}
        return {'PASS_THROUGH'}

    def _move(self, context, xy):
        """The preview under the mouse: at most once every HOVER_GAP seconds, after a few pixels of movement."""
        now = time.monotonic()
        if xy is None or now - self._hover_t < HOVER_GAP:
            return
        if self._hover_xy is not None and (Vector(xy) - Vector(self._hover_xy)).length < 4.0:
            return
        self._hover_t, self._hover_xy = now, xy
        if self._over_buttons(context, xy):
            if len(self.clicks) > 1 and self.tentative is not None:
                self.tentative = None                      # show the clicked run while rolling it
                self._refresh(context)
            return
        target = self._target(context, xy)
        if target[1] is not None and (self.teles.get(target[1]) is None or
                                      any(n == target[1] for _p, n in self.clicks)):
            target = None
        self.tentative = target
        self._refresh(context)

    def _finish(self, context):
        """Build the clicked run (not the point under the mouse). A run that cannot be built keeps the tool open."""
        if len(self.clicks) < 2:
            if not self.clicks:
                self._end(context)
                return {'CANCELLED'}
            self.report({'WARNING'}, "Click an end point first (Esc cancels)")
            return {'RUNNING_MODAL'}
        try:
            p = self._plan(context, self.clicks)
        except (ValueError, KeyError) as e:
            self.report({'WARNING'}, str(e))
            return {'RUNNING_MODAL'}
        s = settings_of(context)
        doc = cable_rig.load_sockets()
        template, sock = p["template"], p["sock"]
        ends = []
        for key, new, point in (("start", p["new_start"], "START"), ("end", p["new_end"], "END")):
            if p[key] is not None:
                ob = bpy.data.objects[p[key]]
                if p["turn_" + key] is not None:
                    ob.matrix_world = p["turn_" + key]
                ends.append((ob, self.teles[p[key]]))
            else:
                ends.append((copy_teleporter(template, "%s_%s" % (template.name, point), new), sock))
        _update(context)
        (start, pa), (end, pb) = ends
        cased = []
        made, power, links = build_chain(context, s, doc, template, start, pa, end, pb, p["nodes"], p["casing"], cased)
        _update(context)
        self._end(context)
        report_chain(self, s, made, p["nodes"], power, links, cased)
        return {'FINISHED'}


NODE_EMPTY_MIN = 1.5      # m: the shortest node arrow
NODE_EMPTY_ABOVE = 0.75   # m: how far the node arrow stands above the tallest teleporter in it


def node_arrow_size(devs, center, axis):
    """The length of a node's single arrow (user, 2026-12-02: the node empty must be selectable from above in one
    click, so it reaches past the teleporters): from the node's center along `axis` (the arrow's own direction: up for
    an upright node, the line for an aligned one) to NODE_EMPTY_ABOVE past the farthest point of any of its devices
    (world bound box), at least NODE_EMPTY_MIN."""
    top = 0.0
    for d in devs:
        mw = d.matrix_world
        for c in d.bound_box:
            top = max(top, (mw @ Vector(c) - center).dot(axis))
    return max(NODE_EMPTY_MIN, top + NODE_EMPTY_ABOVE)


def style_node(e, devs, center=None, axis=None):
    """A node empty as a tall single arrow (scale stays locked: the arrow's length is its display size). `center` and
    `axis`: the empty's place and local Z in the world (its matrix is not up to date on a new empty)."""
    if center is None:
        center = e.matrix_world.translation.copy()
    if axis is None:
        axis = (e.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
    e.empty_display_type = 'SINGLE_ARROW'
    e.empty_display_size = node_arrow_size(devs, center, axis)


def refresh_nodes(objects=None):
    """Restyle the node empties of older files (a short ARROWS empty) as tall single arrows. One pass; returns how
    many were changed."""
    objs = list(bpy.data.objects if objects is None else objects)
    nodes = [o for o in objs if o.type == 'EMPTY' and o.get("twine_node")]
    if not nodes:
        return 0
    kids = {}
    for o in objs:
        if o.parent is not None and o.parent.get("twine_node"):
            kids.setdefault(o.parent.name, []).append(o)
    n = 0
    for e in nodes:
        old = (e.empty_display_type, e.empty_display_size)
        style_node(e, kids.get(e.name, []))
        n += old != (e.empty_display_type, e.empty_display_size)
    return n


def refresh_all(force=False):
    """Bring the file's cables and node empties up to the current look (see cable_rig.refresh_all). Runs when a file
    is loaded and at the start of every Cooking Twine run; a pass over the objects, nothing kept. `force` (the Update
    Cable Looks button) applies the looks again whatever the version. Returns (cables changed, node empties
    changed)."""
    changed = cable_rig.refresh_all(force=force)
    cable_rig.sort_all()
    return changed, refresh_nodes()


@bpy.app.handlers.persistent
def _on_load_post(*_args):
    """When Update Old Files on Open is enabled, refresh old cable styles and sort cable collections. A failure must
    never stop a file from loading."""
    if not core.auto_file_updates():
        return
    try:
        refresh_all()
    except Exception as e:                      # noqa: BLE001
        print("Cooking Twine: refresh on load failed:", e)


def bind_group(context, devs, name, turn=None):
    """Parent `devs` to a new arrows empty at their center, keeping every world transform, so they move and turn as
    one. `turn` (3x3) turns the empty, for a node that lies along a line: its arrow (local Z) follows. Sockets and the cable ends bound to them are untouched (a bound end reads the device's world transform).
    An empty left childless by the move is removed. Returns the empty."""
    scene = context.scene
    center = sum((Vector(d.matrix_world.translation) for d in devs), Vector()) / len(devs)
    turn = Matrix.Identity(3) if turn is None else turn
    inv = (Matrix.Translation(center) @ turn.to_4x4()).inverted()
    old = {d.parent for d in devs if d.parent is not None and d.parent.get("twine_node")}
    e = bpy.data.objects.new(cable_rig._free_name(name), None)
    e.location = center
    e.rotation_euler = turn.to_euler()
    e.lock_scale = (True, True, True)                 # a scaled node would scale the parts
    e["twine_node"] = True
    for col in (list(devs[0].users_collection) or [scene.collection]):
        col.objects.link(e)
    style_node(e, devs, center, turn.col[2].copy())  # a tall single arrow, so one click from above selects the node
    for d in devs:
        mw = d.matrix_world.copy()
        d.parent = e
        d.matrix_parent_inverse = inv
        d.matrix_basis = mw
    gone = [o for o in old if not any(c.parent == o for c in bpy.data.objects)]
    if gone:
        bpy.data.batch_remove(gone)
    return e


class ZK_OT_twine_bind(bpy.types.Operator):
    bl_idname = "object.zk_twine_bind"
    bl_label = "Bind Together"
    bl_description = "Parent the selected devices (for example the two teleporters of a node) to one empty at their " \
                     "center so they move and turn as one: select the empty to move them. Sockets and cable ends are " \
                     "kept"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        devs = _devices(context)
        if len(devs) < 2:
            self.report({'WARNING'}, "Select two or more devices to bind (found %d)" % len(devs))
            return {'CANCELLED'}
        active = context.view_layer.objects.active
        first = active if active in devs else devs[0]
        e = bind_group(context, devs, "%s_NODE" % first.name)
        _update(context)
        self.report({'INFO'}, "Bound %d devices to %s: select it to move them together" % (len(devs), e.name))
        return {'FINISHED'}


def selected_cables(context):
    out = []
    for o in context.selected_objects:
        if cable_rig.is_line(object_id(o)):
            out.append(o)
        elif o.get("power_line") and o.get("SnapID") == cable_rig.CONTROL_SNAP_ID:
            line = bpy.data.objects.get(str(o["power_line"]))
            if line is not None and line not in out:
                out.append(line)
    return out


class ZK_OT_twine_subdivide(bpy.types.Operator):
    bl_idname = "object.zk_twine_subdivide"
    bl_label = "Subdivide"
    bl_description = "Cut each selected cable in two at its middle, with a control to drag (Base Builder's Subdivide)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        lines = [ln for ln in selected_cables(context) if cable_rig.line_controls(ln)[0] is not None]
        tele = [ln for ln in lines if object_id(ln) == "U_PORTALLINE"]
        lines = [ln for ln in lines if ln not in tele]               # teleport cables are never subdivided
        if not lines:
            self.report({'WARNING'}, "Teleport cables are not subdivided" if tele else "Select cables made with controls")
            return {'CANCELLED'}
        for ln in lines:
            cable_rig.divide(context.scene, ln)
        _update(context)
        self.report({'INFO'}, "Subdivided %d cable%s%s" % (len(lines), "" if len(lines) == 1 else "s",
                                                           " (teleport cables skipped)" if tele else ""))
        return {'FINISHED'}


class ZK_OT_twine_disconnect(bpy.types.Operator):
    bl_idname = "object.zk_twine_disconnect"
    bl_label = "Disconnect"
    bl_description = "Free the ends of the selected cables from their devices (the ends stay where they are)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        lines = [ln for ln in selected_cables(context) if cable_rig.line_controls(ln)[0] is not None]
        if not lines:
            self.report({'WARNING'}, "Select cables made with controls")
            return {'CANCELLED'}
        for ln in lines:
            for c in cable_rig.disconnect(ln):
                if c is not None and "twine_socket" in c:
                    del c["twine_socket"]
        _update(context)
        self.report({'INFO'}, "Freed %d cable%s" % (len(lines), "" if len(lines) == 1 else "s"))
        return {'FINISHED'}


# ---------------------------------------------------------------- Roll Pipe and Repair (P5)

REPAIR_REACH = 0.18      # m: the farthest socket Repair takes a loose end to (the Snap Offer's radius)
REPAIR_TIE = 0.01        # m: two sockets this close to equally near are ambiguous
ON_SOCKET = 0.005        # m: an attached end this near a socket is left alone


def roll_pipes(context):
    """The selected supply pipes Roll Pipe can turn: made with controls and a rig (TRACK_TO)."""
    return [ln for ln in selected_cables(context)
            if object_id(ln) == "U_PIPELINE" and cable_rig.line_controls(ln)[0] is not None
            and any(c.type == 'TRACK_TO' for c in ln.constraints)]


class ZK_OT_twine_roll(_RunModal, bpy.types.Operator):
    bl_idname = "object.zk_twine_roll"
    bl_label = "Roll Pipe"
    bl_description = "Turn the two tubes of each selected supply pipe about the line between its ends (the ends do " \
                     "not move). Press, then roll the mouse wheel in the viewport (each notch turns by the Roll " \
                     "field); click, right-click or Enter keeps, Esc puts the pipes back"
    bl_options = {'REGISTER', 'UNDO'}

    angle: FloatProperty(name="Roll (deg)", default=90.0, min=-180.0, max=180.0, step=1500, precision=1)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):                     # scripts, the redo panel: turn by `angle` in one go
        pipes = roll_pipes(context)
        if not pipes:
            self.report({'WARNING'}, "Select supply pipes made with controls")
            return {'CANCELLED'}
        _update(context)
        for ln in pipes:
            cable_rig.restore_roll(ln)               # an imported pipe turns on from the roll it came in with
            cable_rig.set_roll(ln, cable_rig.get_roll(ln) + self.angle)
        _update(context)
        self.report({'INFO'}, "Rolled %d pipe%s by %g degrees" % (len(pipes), "" if len(pipes) == 1 else "s",
                                                                  round(self.angle, 1)))
        return {'FINISHED'}

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)
        pipes = roll_pipes(context)
        if not pipes:
            self.report({'WARNING'}, "Select supply pipes made with controls")
            return {'CANCELLED'}
        _update(context)
        self.pipes, self.start, self.total, self.armed = pipes, {}, 0.0, False
        for ln in pipes:
            cable_rig.restore_roll(ln)               # an imported pipe turns on from the roll it came in with
            self.start[ln.name] = cable_rig.get_roll(ln)
        self._begin(context, "ROLL PIPE  -  %d pipe%s" % (len(pipes), "" if len(pipes) == 1 else "s"), [])
        self._status(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _status(self, context):
        step = settings_of(context).roll_angle
        if self._hud is not None:
            self._hud.lines = ["Mouse wheel: roll by %g deg a notch   |   rolled %g deg" % (round(step, 1),
                                                                                              round(self.total, 1)),
                               "Click, right-click or Enter keeps   |   Esc puts the pipes back"]
        context.workspace.status_text_set("Roll Pipe: mouse wheel rolls (%g deg a notch), click / right-click / Enter "
                                          "keeps, Esc cancels" % round(step, 1))
        self._redraw()

    def _turn(self, context, step):
        self.total += step
        for name in list(self.start):
            ln = bpy.data.objects.get(name)
            if ln is not None:
                cable_rig.set_roll(ln, self.start[name] + self.total)
        _update(context)
        self._status(context)

    def _keep(self, context):
        self._end(context)
        net = (self.total + 180.0) % 360.0 - 180.0   # what the redo panel's angle must be to turn the same
        if abs(net) < 1e-4:
            for name, roll in self.start.items():    # whole turns: nothing changed
                ln = bpy.data.objects.get(name)
                if ln is not None:
                    cable_rig.set_roll(ln, roll)
            return {'CANCELLED'}
        self.angle = net
        n = len(self.pipes)
        self.report({'INFO'}, "Rolled %d pipe%s by %g degrees" % (n, "" if n == 1 else "s", round(net, 1)))
        return {'FINISHED'}

    def _restore(self, context):
        for name, roll in self.start.items():
            ln = bpy.data.objects.get(name)
            if ln is not None:
                cable_rig.set_roll(ln, roll)
        _update(context)
        self._end(context)
        return {'CANCELLED'}

    def modal(self, context, event):
        try:
            kind, press = event.type, event.value == 'PRESS'
            if kind == 'ESC' and press:
                return self._restore(context)
            if kind in ('RET', 'NUMPAD_ENTER') and press:
                return self._keep(context)
            if kind == 'RIGHTMOUSE':
                return {'RUNNING_MODAL'} if event.value != 'RELEASE' else self._keep(context)
            if kind == 'LEFTMOUSE':
                if self._inside(event) is None:
                    return {'PASS_THROUGH'}                    # the sidebar or a header is not ours
                if press:
                    self.armed = True
                    return {'RUNNING_MODAL'}
                return self._keep(context) if self.armed else {'RUNNING_MODAL'}   # keep on RELEASE: no stray select
            if kind in WHEELS and self._inside(event) is not None:
                if press and _modified(event):                 # a modifier zooms (user, 2026-12-10)
                    wheel_zoom(self, context, event)
                elif press:
                    step = settings_of(context).roll_angle
                    self._turn(context, step if kind == 'WHEELUPMOUSE' else -step)
                return {'RUNNING_MODAL'}                       # the sidebar: Blender's scroll
            if kind in ('DEL', 'X') or (kind == 'Z' and getattr(event, "ctrl", False)):
                return {'RUNNING_MODAL'}                       # no deleting or undo under a running roll
        except ReferenceError:                                 # the area went away
            return self._restore(context)
        return {'PASS_THROUGH'}                                # navigation and everything else

    def cancel(self, context):                                 # Blender ended it (file load, window closed)
        self._end(context)


class ZK_OT_twine_scale(bpy.types.Operator):
    bl_idname = "object.zk_twine_scale"
    bl_label = "Scale Selected"
    bl_description = "Give the selected power, ByteBeat and pipe cables the thickness in the field: their X and Y " \
                     "scale, always equal. Their length is never touched. Teleport cables are left alone (the " \
                     "game does not show them)"
    bl_options = {'REGISTER', 'UNDO'}

    value: FloatProperty(name="Thickness", default=1.0, min=0.1, max=10.0, step=10, precision=2)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        lines = selected_cables(context)
        todo = [ln for ln in lines if _scale_cable(ln) is not None]
        skipped = len(lines) - len(todo)
        if not todo:
            self.report({'WARNING'}, "Select power, ByteBeat or pipe cables (teleport cables are left alone)")
            return {'CANCELLED'}
        for ln in todo:
            cable_rig.set_thickness(ln, self.value)
        _update(context)
        text = "Scaled %d cable%s to %.2f" % (len(todo), "" if len(todo) == 1 else "s", self.value)
        if skipped:
            text += "; %d teleport cable%s left alone" % (skipped, "" if skipped == 1 else "s")
        self.report({'INFO'}, text)
        return {'FINISHED'}


def _is_tied(ctrl):
    ad = ctrl.animation_data
    return ctrl.parent is not None or len(ctrl.constraints) > 0 or (ad is not None and len(ad.drivers) > 0)


def repair_cables(context, lines, mode, reach=REPAIR_REACH):
    """Reattach the loose ends of `lines` to sockets of their cable's type. An end is left alone when it is already
    attached (tied and on a socket), when two sockets are about as near (the device it remembers wins first), when
    the socket is a taken teleport socket or when it is where the cable's other end is. Returns a dict: bound,
    attached, rolled (counts) and ambiguous, taken, missing (cable names)."""
    scene = context.scene
    _update(context)
    doc = cable_rig.load_sockets()
    out = {"bound": 0, "attached": 0, "rolled": 0, "ambiguous": [], "taken": [], "missing": []}
    kind_of = {pid: kind for kind, pid in LINE_OF.items()}
    for ln in lines:                                 # before any end moves: the imported Up fits the imported axis
        if object_id(ln) == "U_PIPELINE" and cable_rig.restore_roll(ln):
            out["rolled"] += 1
    _update(context)
    ends, users = {}, {}
    for ln in lines:
        kind = kind_of.get(object_id(ln))
        a, b = cable_rig.line_controls(ln)
        if kind is None or a is None:
            continue
        for c, other in ((a, b), (b, a)):
            ends.setdefault((c, kind), []).append((ln, other))
    for o in bpy.data.objects:                       # how many cables each control joins (a run's joint has two)
        if cable_rig.is_line(object_id(o)):
            for name in (o.get("start_control"), o.get("end_control")):
                users[name] = users.get(name, 0) + 1
    devices = [o for o in scene.objects if is_device(o) and o.visible_get()]
    sockets, used, moved = {}, {}, {}             # per kind; teleport sockets taken; ends moved in this run
    for (ctrl, kind), cables in ends.items():
        if ctrl in moved:                            # one control under cables of two types: placed once
            continue
        if kind not in sockets:
            found = [(d, p, world_of(d, p)) for d in devices for p, _label in device_sockets(doc, d, kind)]
            sockets[kind] = (found, np.array([w for _d, _p, w in found], dtype=float).reshape(-1, 3))
        found, points = sockets[kind]
        here = ctrl.matrix_world.translation.copy()
        dist = np.linalg.norm(points - np.array(here), axis=1) if found else np.empty(0)
        near = [(float(dist[i]), found[i]) for i in np.nonzero(dist <= max(reach, ON_SOCKET))[0]]
        name = cables[0][0].name
        if near and min(d for d, _ in near) <= ON_SOCKET:
            kept = ctrl.get("snapped_to") and any(
                d <= ON_SOCKET and s[0].name == ctrl.get("snapped_to") for d, s in near)
            if _is_tied(ctrl) or (mode == 'FREE' and kept):
                out["attached"] += 1
                continue
        near = [(d, s) for d, s in near if d <= reach]
        if not near:
            if users.get(ctrl.name, 0) < 2:          # a loose joint between two cables is normal
                out["missing"].append(name)
            continue
        remembered = [(d, s) for d, s in near if s[0].name == ctrl.get("snapped_to")]
        near = remembered or near
        near.sort(key=lambda item: item[0])
        if len([1 for d, _ in near if d <= near[0][0] + REPAIR_TIE]) > 1:
            out["ambiguous"].append(name)
            continue
        device, local, world = near[0][1]
        if kind not in used:
            used[kind] = taken_sockets(scene, kind)   # one scene pass per run (None but for teleport)
        taken = used[kind]
        tag = (device.name, socket_tag(local))
        if taken and tag in taken and not (ctrl.get("snapped_to") == tag[0] and ctrl.get("twine_socket") == tag[1]):
            out["taken"].append(name)
            continue
        if any((moved.get(other, other.matrix_world.translation) - world).length < 1e-4 for _ln, other in cables):
            out["missing"].append(name)
            continue
        cable_rig.free_control(ctrl)
        if "twine_socket" in ctrl:
            del ctrl["twine_socket"]
        bind(ctrl, device, local, mode)
        out["bound"] += 1
        moved[ctrl] = world                          # matrix_world is stale until the update after the loop
        if taken is not None:
            taken.add(tag)
    for ln in lines:
        if ln.data is not None and ln.data.name.startswith("twine_shape_"):
            cable_rig.fit_shape(ln)                  # a moved end changes a pipe's collar count (our shapes only)
    _update(context)
    return out


def _names(names):
    names = sorted(set(names))
    return ", ".join(names[:3]) + (" and %d more" % (len(names) - 3) if len(names) > 3 else "")


class ZK_OT_twine_repair(bpy.types.Operator):
    bl_idname = "object.zk_twine_repair"
    bl_label = "Repair"
    bl_description = "Reattach the loose ends of the selected cables to the nearest socket of their type within " \
                     "Reach, and give imported pipes their roll back. An end between stacked or overlapping devices " \
                     "is left alone and reported"
    bl_options = {'REGISTER', 'UNDO'}

    reach: FloatProperty(name="Reach (m)", default=REPAIR_REACH, min=0.01, max=2.0, step=1, precision=2,
                         description="The farthest socket a loose end is moved to")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        lines = [ln for ln in selected_cables(context) if cable_rig.line_controls(ln)[0] is not None]
        if not lines:
            self.report({'WARNING'}, "Select cables made with controls")
            return {'CANCELLED'}
        if not cable_rig.load_sockets():
            self.report({'ERROR'}, "The socket data file is missing")
            return {'CANCELLED'}
        r = repair_cables(context, lines, settings_of(context).binding, self.reach)
        text = ["Reattached %d end%s (%d already attached)" % (r["bound"], "" if r["bound"] == 1 else "s",
                                                               r["attached"])]
        if r["rolled"]:
            text.append("restored the roll of %d pipe%s" % (r["rolled"], "" if r["rolled"] == 1 else "s"))
        for key, why in (("ambiguous", "left alone, overlapping sockets"), ("taken", "teleport socket already used"),
                         ("missing", "no socket in reach")):
            if r[key]:
                text.append("%s: %s" % (why, _names(r[key])))
        problems = r["ambiguous"] or r["taken"] or r["missing"]
        self.report({'WARNING'} if problems else {'INFO'}, "; ".join(text))
        return {'FINISHED'}


def ends_in_use(skip_names):
    """Names of the control objects that a cable not in `skip_names` still uses (one pass over the objects; button
    presses only)."""
    used = set()
    for o in bpy.data.objects:
        if o.name not in skip_names and cable_rig.is_line(object_id(o)):
            used.add(str(o.get("start_control", "")))
            used.add(str(o.get("end_control", "")))
    return used


def orphan_ends():
    """Controls that were a cable's ends (they carry `power_line`) and that no cable uses any more: what is left behind
    when a cable is deleted in Blender's own way."""
    used, ends = set(), []
    for o in bpy.data.objects:
        if o.get("SnapID") == cable_rig.CONTROL_SNAP_ID:
            if o.get("rig_item") and o.get("power_line") is not None:
                ends.append(o)
        elif cable_rig.is_line(object_id(o)):
            used.add(str(o.get("start_control", "")))
            used.add(str(o.get("end_control", "")))
    return [o for o in ends if o.name not in used]


def _remove(objs):
    objs = [o for o in objs if o is not None]
    if objs:
        bpy.data.batch_remove(objs)                  # one call: removing many one by one is quadratic
    return len(objs)


class ZK_OT_twine_delete(bpy.types.Operator):
    bl_idname = "object.zk_twine_delete"
    bl_label = "Delete Cables"
    bl_description = "Delete the selected cables (or the cables of selected ends) together with their ends, keeping an " \
                     "end another cable still uses"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        lines = selected_cables(context)
        if not lines:
            self.report({'WARNING'}, "Select cables made with controls")
            return {'CANCELLED'}
        names = {ln.name for ln in lines}
        ends = {}
        for ln in lines:
            for c in cable_rig.line_controls(ln):
                if c is not None:
                    ends[c.name] = c
        keep = ends_in_use(names)                    # a joining end of a segmented run stays while a neighbor needs it
        gone = [c for n, c in ends.items() if n not in keep]
        _remove(list(lines) + gone)
        self.report({'INFO'}, "Deleted %d cable%s and %d end%s" % (len(lines), "" if len(lines) == 1 else "s",
                                                                   len(gone), "" if len(gone) == 1 else "s"))
        return {'FINISHED'}


class ZK_OT_twine_cleanup(bpy.types.Operator):
    bl_idname = "object.zk_twine_cleanup"
    bl_label = "Clean Up Ends"
    bl_description = "Delete cable ends that no cable uses any more (left behind when a cable was deleted with Blender's " \
                     "own Delete)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        n = _remove(orphan_ends())
        self.report({'INFO'}, "Removed %d leftover end%s" % (n, "" if n == 1 else "s") if n else "No leftover ends")
        return {'FINISHED'}


# ---------------------------------------------------------------- panel

class ZK_OT_twine_refresh(bpy.types.Operator):
    bl_idname = "object.zk_twine_refresh"
    bl_label = "Update Cable Looks"
    bl_description = "Give every cable and pipe in this file the current look and shape (old files and cables copied " \
                     "from Base Builder), and every teleporter node its tall arrow. Runs by itself when a file is " \
                     "opened"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        cables, nodes = refresh_all(force=True)
        self.report({'INFO'}, "Updated %d cable%s and %d node%s" % (cables, "" if cables == 1 else "s", nodes,
                                                                     "" if nodes == 1 else "s"))
        return {'FINISHED'}


_BOLT = [(0.62, 1.0), (0.18, 0.44), (0.44, 0.44), (0.34, 0.0), (0.82, 0.60), (0.56, 0.60), (0.74, 1.0)]
_icons = {"coll": None}


def _bolt_pixels(n=32, ss=4):
    """RGBA floats of a yellow lightning bolt with a dark edge on a clear background (a software fill, no GPU)."""
    def inside(px, py, poly):
        hit = False
        j = len(poly) - 1
        for i in range(len(poly)):
            (xi, yi), (xj, yj) = poly[i], poly[j]
            if (yi > py) != (yj > py) and px < (xj - xi) * (py - yi) / (yj - yi) + xi:
                hit = not hit
            j = i
        return hit

    grow = [(0.5 + (x - 0.5) * 1.12, 0.5 + (y - 0.5) * 1.07) for x, y in _BOLT]       # the dark edge
    out = []
    for y in range(n):
        for x in range(n):
            a = e = 0
            for sy in range(ss):
                for sx in range(ss):
                    px = (x + (sx + 0.5) / ss) / n * 0.9 + 0.05
                    py = (y + (sy + 0.5) / ss) / n * 0.9 + 0.05
                    a += inside(px, py, _BOLT)
                    e += inside(px, py, grow)
            k = ss * ss
            if e:
                f = a / k
                out += [1.0 * f + 0.12 * (1 - f), 0.82 * f + 0.10 * (1 - f), 0.10 * f + 0.05 * (1 - f), e / k]
            else:
                out += [0.0, 0.0, 0.0, 0.0]
    return out


def _png_bytes(pixels, n=32):
    """A small RGBA PNG (bytes) from the float pixel list (rows bottom to top, as previews want them)."""
    import struct
    import zlib
    raw = bytearray()
    for y in range(n - 1, -1, -1):
        raw.append(0)
        for x in range(n):
            i = (y * n + x) * 4
            raw.extend(min(max(int(v * 255 + 0.5), 0), 255) for v in pixels[i:i + 4])

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def bolt_icon():
    """The preview icon id of the lightning bolt (a small PNG file in the temp folder, loaded as a preview: pixels set
    straight on a preview left a blank button in 0.11.28), or 0 when it can't be made (no GPU in background Blender).
    Made once, on the first panel draw."""
    coll = _icons["coll"]
    if coll is None:
        try:
            import os
            import tempfile
            import bpy.utils.previews as previews
            folder = os.path.join(tempfile.gettempdir(), "zk_twine_icons")
            os.makedirs(folder, exist_ok=True)
            coll = previews.new()
            path = os.path.join(folder, "bolt.png")
            with open(path, "wb") as f:
                f.write(_png_bytes(_bolt_pixels()))
            coll.load("bolt", path, 'IMAGE')
        except Exception as e:        # noqa: BLE001 (no previews or no temp folder)
            print("Cooking Twine: the bolt icon was not made:", e)
            coll = {}
        _icons["coll"] = coll
    try:
        return coll["bolt"].icon_id if coll else 0
    except (KeyError, AttributeError):
        return 0


def clear_report(context):
    """Nothing to clear: this tool keeps no report."""


def draw(layout, context):
    s = settings_of(context)
    tele = s.line_type == 'TELEPORT'
    col = layout.column(align=True)
    col.prop(s, "line_type", text="")
    col.prop(s, "binding", text="")
    row = layout.row(align=True)
    if tele:
        row.prop(s, "tele_chain", text="Teleport Chain", toggle=True)    # the length rule and the chain are an option
        sub = row.row(align=True)
        sub.enabled = s.tele_chain
        sub.prop(s, "segment_length", text="")                           # the longest teleport cable
        bolt = bolt_icon()
        if bolt:
            row.prop(s, "tele_power", text="", toggle=True, icon_value=bolt)
        else:
            row.prop(s, "tele_power", text="", toggle=True, icon='LIGHT')   # Node Power: the lightning bolt
        if s.tele_chain:
            col = layout.column(align=True)
            col.prop(s, "tele_align", text="Align to Line", toggle=True)
            if s.tele_align:
                col.row(align=True).prop(s, "tele_pattern", expand=True)
            row = col.row(align=True)
            row.prop(s, "casing", text="Casing", toggle=True, icon='MESH_CYLINDER')
            sub = row.row(align=True)
            sub.enabled = s.casing and s.tele_align                  # continuous runs follow the line
            sub.prop(s, "casing_continuous", text="Continuous", toggle=True)
            col.operator(ZK_OT_twine_use_casing.bl_idname, icon='MOD_SOLIDIFY')
            if s.casing:
                n = len(s.casing_pieces)
                first = s.casing_pieces[0].ob if n else None
                text = ("Casing: %s, %.1f m" % (first.name, s.casing_length) if n == 1 and first is not None
                        else "Casing: %d parts, %.1f m" % (n, s.casing_length) if n else "No casing set")
                col.label(text=text, icon='INFO' if n else 'ERROR')
            if over_length('TELEPORT', s.segment_length):
                layout.label(text="Length is over the recommended 10 m", icon='ERROR')
    else:
        row.prop(s, "segment", text="Segments", toggle=True)
        sub = row.row(align=True)
        sub.enabled = s.segment
        sub.prop(s, "segment_length", text="")
    col = layout.column(align=True)
    col.operator(ZK_OT_twine_connect.bl_idname, icon='LINKED')
    if not tele:                                                     # click order does not apply to teleport cables
        col.operator(ZK_OT_twine_route_pick.bl_idname, icon='RESTRICT_SELECT_OFF')
    if tele:
        if s.tele_chain:
            col.operator(ZK_OT_twine_chain_draw.bl_idname, icon='CURVE_PATH')
    else:
        col.operator(ZK_OT_twine_route.bl_idname, text=ROUTE_LABEL[s.line_type], icon='CURVE_PATH')
    col.operator(ZK_OT_twine_draw.bl_idname, icon='GREASEPENCIL')
    row = layout.row(align=True)
    row.operator(ZK_OT_twine_scale.bl_idname, icon='FIXED_SIZE').value = s.cable_scale
    row.prop(s, "cable_scale", text="")
    row = layout.row(align=True)
    sub = row.row(align=True)
    sub.enabled = not tele                                            # teleport cables are not subdivided
    sub.operator(ZK_OT_twine_subdivide.bl_idname, icon='MOD_SUBSURF')
    row.operator(ZK_OT_twine_disconnect.bl_idname, icon='UNLINKED')
    row.operator(ZK_OT_twine_repair.bl_idname, icon='TOOL_SETTINGS')
    active = context.active_object
    if s.line_type == 'PIPE' or (active is not None and object_id(active) == "U_PIPELINE"):
        row = layout.row(align=True)
        row.operator(ZK_OT_twine_roll.bl_idname, icon='DRIVER_ROTATIONAL_DIFFERENCE').angle = s.roll_angle
        row.prop(s, "roll_angle", text="")
    row = layout.row(align=True)
    row.operator(ZK_OT_twine_delete.bl_idname, icon='TRASH')
    row.operator(ZK_OT_twine_cleanup.bl_idname, icon='BRUSH_DATA')
    row = layout.row(align=True)
    row.operator(ZK_OT_twine_bind.bl_idname, icon='CONSTRAINT')
    row.operator(ZK_OT_twine_refresh.bl_idname, icon='FILE_REFRESH')
    ob = context.active_object                # the active object only: a panel draw never walks the scene
    if ob is not None:
        pid = object_id(ob)
        if cable_rig.is_line(pid):
            a, b = cable_rig.line_controls(ob)
            if a is not None:
                layout.label(text="%s: %.2f m" % (ob.name, cable_rig.line_length(ob)), icon='INFO')
            tx, ty = cable_rig.thickness(ob)
            if abs(tx - ty) > 1e-4:
                layout.label(text="X %.2f, Y %.2f: Scale Selected makes them equal" % (tx, ty), icon='INFO')
        elif pid:
            doc = cable_rig.load_sockets()
            n = len(cable_rig.sockets_for(doc, pid)) if doc else 0
            layout.label(text="%s: %d socket%s" % (ob.name, n, "" if n == 1 else "s"), icon='INFO')


property_classes = (ZK_PG_twine_casing_piece, ZK_PG_cooking_twine)
classes = (ZK_OT_twine_connect, ZK_OT_twine_route, ZK_OT_twine_route_pick, ZK_OT_twine_draw, ZK_OT_twine_tele_chain,
           ZK_OT_twine_chain_draw, ZK_OT_twine_use_casing,
           ZK_OT_twine_subdivide, ZK_OT_twine_disconnect, ZK_OT_twine_roll, ZK_OT_twine_scale, ZK_OT_twine_repair, ZK_OT_twine_delete, ZK_OT_twine_cleanup,
           ZK_OT_twine_bind, ZK_OT_twine_refresh)


def register_properties():
    for cls in property_classes:
        bpy.utils.register_class(cls)


def unregister_properties():
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)


def unregister():
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    coll = _icons["coll"]
    _icons["coll"] = None
    if coll:
        try:
            import bpy.utils.previews as previews
            previews.remove(coll)
        except Exception:             # noqa: BLE001
            pass
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
