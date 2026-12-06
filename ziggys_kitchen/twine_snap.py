"""Cooking Twine: Snap Offer (P4, 2026-12-02; BBE 18.3.5's endpoint snap, run only while the user has it on).

What BBE does (cable_edit.py, read 2026-12-02): when exactly ONE free cable end is selected, a gizmo group draws a
"Snap Endpoint" button beside the nearest matching socket within 0.18 m of the end; clicking it binds the end to that
socket. Nothing moves or snaps by itself. The candidate is cached by the end's position, and a depsgraph handler clears
the cache.

Ours (user, 2026-12-02: "like BBE, but only while Cooking Twine is open"): the same offer, behind an explicit On / Off
button in the Cooking Twine panel (Blender has no "panel open" event; The Cleaver's Start / Stop is the pattern).
OFF is the default and it is OFF again after a file load and after the add-on unregisters. While it is ON:
- ONE viewport draw handler paints the offer (a ring on the socket, a line from the end, the button);
- ONE key-map item (left press in "3D View", first in line) runs `view3d.zk_twine_snap_click`, which acts only when the
  press is on the button and otherwise returns PASS_THROUGH alone (never together with FINISHED / RUNNING_MODAL);
- NO depsgraph handler, timer or modal: the candidate is cached by the end's position and looked up again at most
  every RECOMPUTE_GAP s (a bounded extra redraw finishes the last move; nothing runs when nothing moves).
OFF: nothing of this module is registered but its two classes (the toggle and the click operator).

Like Click Order, the Select Circle tool starts on PRESS in its own key map, which runs before this item, so the
button cannot be clicked while that tool is active (the same open fact as the Sous Chefs tray)."""
import time

import bpy
from mathutils import Vector

from . import cable_rig, dpad

OFFER_RADIUS = 0.18        # m: BBE's distance for offering a socket to a free end
RECOMPUTE_GAP = 0.1        # s between two socket lookups while the end is being moved
BTN_W, BTN_H = 122.0, 25.0  # px at UI scale 1 (BBE's size)

_on = [False]
_handle = [None]
_keys = []
_cache = {"stamp": None, "t": 0.0, "hit": None}
_btns = {}                 # region pointer -> {"rect", "dev", "tag"}
_reach_cache = {}


def _ct():
    from . import cooking_twine
    return cooking_twine


def is_on():
    return _on[0]


# ---------------------------------------------------------------- install / remove

def _addon_keyconfig():
    wm = getattr(bpy.context, "window_manager", None)
    return wm.keyconfigs.addon if wm is not None else None


def set_on(on):
    """Add (on) or remove the draw handler and the key-map item. Idempotent; safe in background Blender."""
    on = bool(on)
    if not on:
        for km, item in list(_keys):
            try:
                km.keymap_items.remove(item)
            except (ReferenceError, RuntimeError, TypeError):
                pass
        _keys.clear()
        if _handle[0] is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(_handle[0], 'WINDOW')
            except (ValueError, RuntimeError):
                pass
            _handle[0] = None
        _on[0] = False
        reset()
        _redraw_all()
        return
    _on[0] = True
    if _handle[0] is None:
        _handle[0] = bpy.types.SpaceView3D.draw_handler_add(draw, (), 'WINDOW', 'POST_PIXEL')
    if not _keys:
        kc = _addon_keyconfig()
        if kc is not None:
            km = kc.keymaps.new(name="3D View", space_type='VIEW_3D', region_type='WINDOW')
            _keys.append((km, km.keymap_items.new(ZK_OT_twine_snap_click.bl_idname, 'LEFTMOUSE', 'PRESS', head=True)))
    _redraw_all()


def reset():
    _cache.update(stamp=None, t=0.0, hit=None, pending=False)
    _btns.clear()


def _redraw_all():
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()
    except (AttributeError, ReferenceError, RuntimeError):
        pass


# ---------------------------------------------------------------- finding the offer

def _kind_of(line):
    ct = _ct()
    pid = ct.object_id(line)
    for kind, lid in ct.LINE_OF.items():
        if lid == pid:
            return kind
    return None


def source(context):
    """(control, cable type, cable, far end world points) when exactly one free cable end is selected, else None.
    Free = not bound to a device (no `snapped_to`)."""
    if context.mode != 'OBJECT':
        return None
    ob = context.view_layer.objects.active
    if ob is None or ob.get("SnapID") != cable_rig.CONTROL_SNAP_ID or ob.get("snapped_to"):
        return None
    sel = context.selected_objects
    if len(sel) != 1 or sel[0] != ob:
        return None
    line = bpy.data.objects.get(str(ob.get("power_line", "")))
    if line is None:
        return None
    kind = _kind_of(line)
    if kind is None:
        return None
    a, b = cable_rig.line_controls(line)
    far = [e.matrix_world.translation.copy() for e in (a, b) if e is not None and e != ob]
    return ob, kind, line, far


def _reach(doc, pid, tag):
    """The farthest a device's socket of this type lies from its origin (local units), or None for no sockets."""
    key = (pid, tag)
    if key not in _reach_cache:
        pts = [Vector(r["p"]).length for r in cable_rig.sockets_for(doc, pid, types=(tag,))]
        _reach_cache[key] = max(pts) if pts else None
    return _reach_cache[key]


def find_socket(scene, kind, pos, far):
    """The matching socket nearest world point `pos` within OFFER_RADIUS, skipping a socket at the cable's far end
    (no zero-length cable): (device, local point, world point, label), or None. One pass over the scene's devices, with
    a cheap per-device reach test first. Runs only from the throttled draw and from a click on the button."""
    ct = _ct()
    doc = cable_rig.load_sockets()
    if doc is None:
        return None
    tag = ct.SOCKET_OF[kind]
    taken = ct.taken_sockets(scene, kind)
    limit = OFFER_RADIUS ** 2
    best = None
    for ob in scene.objects:
        if not ct.is_device(ob):
            continue
        reach = _reach(doc, ct.object_id(ob), tag)
        if reach is None:
            continue
        m = ob.matrix_world
        scale = max(m.col[0].xyz.length, m.col[1].xyz.length, m.col[2].xyz.length)
        if (m.translation - pos).length > reach * scale + OFFER_RADIUS or not ob.visible_get():
            continue
        for p, label in ct.device_sockets(doc, ob, kind, taken):
            w = m @ p
            d2 = (w - pos).length_squared
            if d2 < limit and all((w - f).length_squared > 1e-8 for f in far):
                best, limit = (ob, p, w, label), d2
    return best


def candidate(context, fresh=False):
    """(control, kind, device, local point, world point, label) for the selected free end, or None. Cached by the
    end's position; a stale answer is kept for at most RECOMPUTE_GAP s while the end is being dragged."""
    src = source(context)
    if src is None:
        _cache.update(stamp=None, hit=None)
        return None
    ctrl, kind, _line, far = src
    pos = ctrl.matrix_world.translation
    stamp = (ctrl.as_pointer(), round(pos.x, 4), round(pos.y, 4), round(pos.z, 4))
    now = time.monotonic()
    if not fresh and stamp == _cache["stamp"]:
        return _cache["hit"]
    if not fresh and _cache["stamp"] is not None and stamp[0] == _cache["stamp"][0] and now - _cache["t"] < RECOMPUTE_GAP:
        _cache["pending"] = True                              # moved, too soon to look again: draw asks for a redraw
        return _cache["hit"]
    found = find_socket(context.scene, kind, pos, far)
    hit = None if found is None else (ctrl, kind, found[0], found[1], found[2], found[3])
    _cache.update(stamp=stamp, t=now, hit=hit, pending=False)
    return hit


# ---------------------------------------------------------------- drawing

def button_rect(px, py, ui, width):
    """(x0, y0, x1, y1) of the button beside a socket at region point (px, py), kept inside the region."""
    w, h = BTN_W * ui, BTN_H * ui
    x0 = px + 20 * ui
    if x0 + w > width - 4 * ui:
        x0 = px - 20 * ui - w
    y0 = py - 32 * ui - h / 2
    return x0, y0, x0 + w, y0 + h


def draw():
    try:
        ctx = bpy.context
        region, rv3d = ctx.region, ctx.region_data
        if region is None or rv3d is None:
            return
        ptr = region.as_pointer()
        _btns.pop(ptr, None)
        hit = candidate(ctx)
        if _cache.get("pending"):
            ctx.area.tag_redraw()                             # one more look after the gap (bounded: 0.1 s)
        if hit is None:
            return
        paint(ctx, region, rv3d, hit, ptr)
    except (ReferenceError, AttributeError, TypeError):      # the area or an object went away mid-draw
        pass


def paint(ctx, region, rv3d, hit, ptr):
    from bpy_extras import view3d_utils
    ctrl, kind, dev, p, world, _label = hit
    ct = _ct()
    ui = max(ctx.preferences.system.ui_scale, 0.5)
    q = view3d_utils.location_3d_to_region_2d(region, rv3d, world)
    if q is None:
        return
    st = cable_rig.STYLE.get(ct.LINE_OF.get(kind, ""))
    col = st[1] if st else (0.9, 0.9, 0.9, 1.0)
    e = view3d_utils.location_3d_to_region_2d(region, rv3d, ctrl.matrix_world.translation)
    if e is not None:
        dpad._fill(ct._bar(e.x, e.y, q.x, q.y, 2 * ui), (col[0], col[1], col[2], 0.85))
    dpad._fill(ct._ring(q.x, q.y, 11 * ui, 3 * ui), (1.0, 1.0, 1.0, 1.0))
    dpad._fill(ct._ring(q.x, q.y, 14 * ui, 2 * ui), col)
    x0, y0, x1, y1 = button_rect(q.x, q.y, ui, region.width)
    dpad._fill(dpad._rrect(x0, y0, x1, y1, 5 * ui), (0.07, 0.08, 0.09, 0.92))
    dpad._fill(dpad._rrect(x0, y0, x0 + 5 * ui, y1, 2 * ui), col)
    dpad._text((x0 + x1) / 2 + 2 * ui, (y0 + y1) / 2, "Snap Endpoint", (1.0, 1.0, 1.0, 1.0), 13 * ui, centre=True)
    _btns[ptr] = {"rect": (x0, y0, x1, y1), "dev": dev.name, "tag": ct.socket_tag(p)}


# ---------------------------------------------------------------- operators

def snap_end(context, hit):
    """Bind the free end to the offered socket with the panel's Ends setting, as Connect does."""
    ct = _ct()
    ctrl, _kind, dev, p, _world, _label = hit
    ct.bind(ctrl, dev, p, ct.settings_of(context).binding)
    context.view_layer.update()
    reset()


class ZK_OT_twine_snap_offer(bpy.types.Operator):
    bl_idname = "view3d.zk_twine_snap_offer"
    bl_label = "Snap Offer"
    bl_description = ("Turn the snap offer on or off. On: select ONE free cable end and a Snap Endpoint button "
                      "appears beside the matching socket within 18 cm; click it to attach the end. Off by default "
                      "and off again after a file load; nothing runs while it is off")
    bl_options = {'REGISTER'}

    def execute(self, context):
        set_on(not _on[0])
        self.report({'INFO'}, "Snap Offer on: select one free cable end" if _on[0] else "Snap Offer off")
        return {'FINISHED'}


class ZK_OT_twine_snap_click(bpy.types.Operator):
    """Runs on a left press in a 3D view while the Snap Offer is on; acts only on a press on the button."""
    bl_idname = "view3d.zk_twine_snap_click"
    bl_label = "Snap Endpoint"
    bl_description = "Attach the selected free cable end to the nearby socket"
    bl_options = {'INTERNAL', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (_on[0] and context.area is not None and context.area.type == 'VIEW_3D'
                and context.region is not None and context.region.type == 'WINDOW'
                and context.region.as_pointer() in _btns)

    def invoke(self, context, event):
        b = _btns.get(context.region.as_pointer())
        if b is None or event.type != 'LEFTMOUSE' or event.value != 'PRESS':
            return {'PASS_THROUGH'}
        x0, y0, x1, y1 = b["rect"]
        if not (x0 <= event.mouse_region_x <= x1 and y0 <= event.mouse_region_y <= y1):
            return {'PASS_THROUGH'}                            # not on the button: Blender gets the click
        hit = candidate(context, fresh=True)
        if hit is None or (hit[2].name, _ct().socket_tag(hit[3])) != (b["dev"], b["tag"]):
            self.report({'WARNING'}, "The offer is out of date: move the end and try again")
            reset()
            return {'CANCELLED'}
        snap_end(context, hit)
        self.report({'INFO'}, "Snapped to %s" % hit[2].name)
        return {'FINISHED'}


classes = (ZK_OT_twine_snap_offer, ZK_OT_twine_snap_click)
