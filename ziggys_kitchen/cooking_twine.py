"""Cooking Twine: cables between device sockets (P3, 2026-12-02).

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
wired to each other with a power cable when Node Power, the lightning bolt beside the Teleport Chain button, is on). Power, ByteBeat and pipe cables can be drawn in segments of a chosen
length (Segments).

Click Order and Free Draw (user, 2026-12-02, round 4): a click picks the socket NEAREST the click on the screen, so the
user chooses the side of a device (like a switch) by clicking near it; clicking the current device again picks the side
the next cable leaves from; a socket of any device within SNAP_PX of the click is snapped to (Free Draw: Alt turns it
off). While one of the two modals runs, the sockets under the mouse are marked (a look every HOVER_GAP s at most).

Node Power (user, 2026-12-02, round 5): the power cable between a node's two teleporters is an option (tele_power, off
by default; the bolt button): on a corvette the cable makes the teleporters lose ship power. Click Order does not apply
to teleport cables (they are made by Connect Selected or Teleport Chain), so its button is left out for that type.

Old files (user, 2026-12-02): cable_rig.refresh_all gives every cable the current look and shape, and node empties
become tall single arrows. It runs once per file load (a load_post handler: one pass over the objects, nothing between
loads), at the start of Connect / Route / Click Order / Free Draw / Teleport Chain, and on the Update Cable Looks button.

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
from bpy.props import BoolProperty, EnumProperty, FloatProperty
from mathutils import Matrix, Vector

from . import cable_rig, dpad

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
                                              "(Teleport Chain puts a node in where a cable would be longer)")
    tele_chain: BoolProperty(name="Teleport Chain", default=False,
                             description="Limit teleport cables to the length beside it and chain longer runs with "
                                         "nodes (two teleporters back to back). Off: a teleport cable can be any "
                                         "length, as base teleporters allow")
    tele_power: BoolProperty(name="Node Power", default=False,
                             description="Teleport Chain: also wire a power cable between the two teleporters of each "
                                         "node. Leave off on corvettes: that cable makes the teleporters lose ship "
                                         "power")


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
    bl_description = "Connect two selected devices with a cable between their nearest sockets"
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
        if kind == 'TELEPORT' and s.tele_chain and d > s.segment_length + 1e-6:
            self.report({'WARNING'}, "That teleport cable would be %.1f m, longer than the Length of %.1f m: use "
                                     "Teleport Chain" % (d, s.segment_length))
            return {'CANCELLED'}
        lines, _c = make_cables(context, kind, s.binding, a, pa, b, pb, max_len=segment_limit(s, kind))
        _update(context)
        self.report({'INFO'}, "%s: %s %s to %s %s, %.2f m%s" % (
            lines[0].name, a.name, la or "socket", b.name, lb or "socket", total_length(lines),
            "" if len(lines) == 1 else " in %d pieces" % len(lines)))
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
            self.paint(ctx.region, ctx.region_data, max(ctx.preferences.system.ui_scale, 0.5))
        except (ReferenceError, AttributeError, TypeError):    # the area or the operator went away mid-draw
            pass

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
            if kind == 'TELEPORT' and s.tele_chain and d > s.segment_length + 1e-6:
                self.report({'WARNING'}, "%.1f m is longer than the Length of %.1f m: use Teleport Chain" %
                            (d, s.segment_length))
                return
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
        # a snapped end is bound to its device's socket; a free one is a free control. The start of a run joins the
        # first cable only (later cables start from the control the last one left).
        first = c0 is None and dev0 is not None
        lines, ctrls = make_cables(context, kind, s.binding, dev0 if first else None, p0 if first else w0,
                                   dev, p if dev is not None else world, max_len=segment_limit(s, kind), start_ctrl=c0)
        self.made += len(lines)
        self.start = (world, ctrls[-1], dev, p)
        _update(context)
        self._status(context)

    def _finish(self, context):
        self._end(context)
        if self.made:
            self.report({'INFO'}, "Drew %d cable%s" % (self.made, "" if self.made == 1 else "s"))
            return {'FINISHED'}
        return {'CANCELLED'}


NODE_GAP = 0.20        # m between the origins of the two teleporters of a node
MIN_CABLE = 0.30       # the shortest cable Teleport Chain leaves between a node and the next thing


def tele_chain_plan(p0, target, max_len, m3, sock, gap=NODE_GAP):
    """Where the nodes of a teleport chain go. p0 / target: world points of the first and last teleport sockets. m3:
    the 3x3 (turn and scale) of the teleporter being copied; sock: its teleport socket in its own space. A node is two
    copies of the teleporter facing each other `gap` apart, turned about the vertical so that their sockets are on the
    outer sides, along the way to the target: the cable arrives at the first socket and the next leaves the second.
    Greedy, as asked: a cable runs the full max_len, then a node, and so on; the last cable is the short one (never
    longer than max_len). Returns [(matrix of the first, matrix of the second, entry socket, exit socket)] or raises
    ValueError when a node does not fit."""
    nodes, cur, target = [], Vector(p0), Vector(target)
    rz = lambda a: Matrix.Rotation(a, 3, 'Z')            # noqa: E731
    for _ in range(500):
        d = target - cur
        r = d.length
        if r <= max_len + 1e-9:
            return nodes
        u = Vector((d.x, d.y, 0.0))
        u = u.normalized() if u.length > 1e-6 else Vector((1.0, 0.0, 0.0))
        h = m3 @ sock
        if math.hypot(h.x, h.y) < 1e-6:
            raise ValueError("The teleporter's socket is straight above its origin: cannot place a node")
        a3 = rz(math.atan2(-u.y, -u.x) - math.atan2(h.y, h.x)) @ m3
        b3 = rz(math.pi) @ a3
        sa, sb = a3 @ sock, b3 @ sock
        span = u * gap + sb - sa
        t = min(max_len, r - span.length - MIN_CABLE)
        if t < 0.1:
            raise ValueError("The teleporters are too close together for a node (a node is %.1f m long)" % span.length)
        q = cur + d.normalized() * t
        oa = q - sa
        nodes.append((Matrix.Translation(oa) @ a3.to_4x4(), Matrix.Translation(oa + u * gap) @ b3.to_4x4(), q,
                      q + span))
        cur = q + span
        if (target - cur).length >= r - 1e-6:
            raise ValueError("A node does not bring the chain closer: raise the Length")
    raise ValueError("Too many nodes: raise the Length")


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


class ZK_OT_twine_tele_chain(bpy.types.Operator):
    bl_idname = "object.zk_twine_tele_chain"
    bl_label = "Teleport Chain"
    bl_description = "Chain two selected teleporters (the active one is the start) with teleport cables no longer than " \
                     "the Length: where a cable would get longer, a node of two teleporters facing each other " \
                     "(origins 20 cm apart, bound to one empty) is put in; with the lightning bolt on, the node's two " \
                     "power terminals are wired to each other"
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
        try:
            nodes = tele_chain_plan(world_of(start, pa), world_of(end, pb), s.segment_length,
                                    start.matrix_world.to_3x3(), pa)
        except ValueError as e:
            self.report({'WARNING'}, str(e))
            return {'CANCELLED'}
        power = device_sockets(doc, start, 'POWER') if s.tele_power else []   # Node Power: a cable between a node's terminals
        cur, cur_p, cables, links = start, pa, 0, 0
        for i, (ma, mb, _q, _x) in enumerate(nodes, 1):
            na = copy_teleporter(start, "%s_NODE%d_A" % (start.name, i), ma)
            nb = copy_teleporter(start, "%s_NODE%d_B" % (start.name, i), mb)
            bind_group(context, [na, nb], "%s_NODE%d" % (start.name, i))      # one object: move and turn together
            cables += len(make_cables(context, 'TELEPORT', s.binding, cur, cur_p, na, pa)[0])
            if power:
                links += len(make_cables(context, 'POWER', s.binding, na, power[0][0], nb, power[0][0])[0])
            cur, cur_p = nb, pa
        cables += len(make_cables(context, 'TELEPORT', s.binding, cur, cur_p, end, pb)[0])
        _update(context)
        self.report({'INFO'}, "Teleport chain: %d cable%s, %d node%s (longest cable %.1f m)%s" % (
            cables, "" if cables == 1 else "s", len(nodes), "" if len(nodes) == 1 else "s", s.segment_length,
            "" if not nodes or not s.tele_power else ", %d power link%s" % (links, "" if links == 1 else "s") if power
            else ", no power socket to wire the nodes"))
        return {'FINISHED'}


NODE_EMPTY_MIN = 1.5      # m: the shortest node arrow
NODE_EMPTY_ABOVE = 0.75   # m: how far the node arrow stands above the tallest teleporter in it


def node_arrow_size(devs, center_z):
    """The length of a node's single arrow (user, 2026-12-02: the node empty must be selectable from above in one
    click, so it stands taller than the teleporters): from the node's center to NODE_EMPTY_ABOVE above the highest
    point of any of its devices (world bound box), at least NODE_EMPTY_MIN."""
    top = center_z
    for d in devs:
        mw = d.matrix_world
        for c in d.bound_box:
            top = max(top, (mw @ Vector(c)).z)
    return max(NODE_EMPTY_MIN, top - center_z + NODE_EMPTY_ABOVE)


def style_node(e, devs, center_z=None):
    """A node empty as a tall single arrow (scale stays locked: the arrow's length is its display size). `center_z`:
    the empty's height in the world (its matrix is not up to date on a new empty)."""
    e.empty_display_type = 'SINGLE_ARROW'
    e.empty_display_size = node_arrow_size(devs, e.matrix_world.translation.z if center_z is None else center_z)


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
    return cable_rig.refresh_all(force=force), refresh_nodes()


@bpy.app.handlers.persistent
def _on_load_post(*_args):
    """Old files get the new cable styles (user, 2026-12-02): one refresh per file load (one pass over the objects, a
    mesh swap for a cable whose shape is out of date). A failure must never stop a file from loading."""
    try:
        refresh_all()
    except Exception as e:                      # noqa: BLE001
        print("Cooking Twine: refresh on load failed:", e)


def bind_group(context, devs, name):
    """Parent `devs` to a new arrows empty at their center, keeping every world transform, so they move and turn as
    one. Sockets and the cable ends bound to them are untouched (a bound end reads the device's world transform).
    An empty left childless by the move is removed. Returns the empty."""
    scene = context.scene
    center = sum((Vector(d.matrix_world.translation) for d in devs), Vector()) / len(devs)
    inv = Matrix.Translation(-center)
    old = {d.parent for d in devs if d.parent is not None and d.parent.get("twine_node")}
    e = bpy.data.objects.new(cable_rig._free_name(name), None)
    e.location = center
    e.lock_scale = (True, True, True)                 # a scaled node would scale the parts
    e["twine_node"] = True
    for col in (list(devs[0].users_collection) or [scene.collection]):
        col.objects.link(e)
    style_node(e, devs, center.z)                     # a tall single arrow, so one click from above selects the node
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
            col.operator(ZK_OT_twine_tele_chain.bl_idname, icon='FORCE_MAGNETIC')
    else:
        col.operator(ZK_OT_twine_route.bl_idname, text=ROUTE_LABEL[s.line_type], icon='CURVE_PATH')
    col.operator(ZK_OT_twine_draw.bl_idname, icon='GREASEPENCIL')
    row = layout.row(align=True)
    sub = row.row(align=True)
    sub.enabled = not tele                                            # teleport cables are not subdivided
    sub.operator(ZK_OT_twine_subdivide.bl_idname, icon='MOD_SUBSURF')
    row.operator(ZK_OT_twine_disconnect.bl_idname, icon='UNLINKED')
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
        elif pid:
            doc = cable_rig.load_sockets()
            n = len(cable_rig.sockets_for(doc, pid)) if doc else 0
            layout.label(text="%s: %d socket%s" % (ob.name, n, "" if n == 1 else "s"), icon='INFO')


property_classes = (ZK_PG_cooking_twine,)
classes = (ZK_OT_twine_connect, ZK_OT_twine_route, ZK_OT_twine_route_pick, ZK_OT_twine_draw, ZK_OT_twine_tele_chain,
           ZK_OT_twine_subdivide, ZK_OT_twine_disconnect, ZK_OT_twine_delete, ZK_OT_twine_cleanup,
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
