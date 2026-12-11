"""Shared pieces every Ziggy's Kitchen tool can use.

- ZK_PT_main: the title bar at the top of the sidebar tab (no header, so
  Blender keeps it on top and it can't be collapsed or dragged): title, Solo
  Mode icon, forward-indicator eye, version.
- make_tool_panel: one sidebar panel per tool, with its icon in the header.
  Panels can be reordered by dragging their header grip (Blender saves the
  order with the file).
- Opening a tool's panel clears the other tools' reports and the selection.
- ZK_OT_focus / ZK_OT_view_all: frame one object, then zoom back out.
- Viewport overlay helpers (draw_tris, draw_lines, theme_color).
- deselect_all, snapshot_names, objects_from_names: selection helpers.
"""

import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty

CATEGORY = "Ziggy's Kitchen"
MAIN_PANEL = "ZK_PT_main"

# Tool modules by key, filled in by the package's register() in panel order.
TOOLS = {}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def deselect_all(view_layer):
    for o in view_layer.objects:
        if o is not None:  # removed objects linger until the view layer updates
            o.select_set(False)


def snapshot_names(collection_prop, objects):
    """Fill a CollectionProperty whose items have obj_name with these objects."""
    collection_prop.clear()
    for o in objects:
        collection_prop.add().obj_name = o.name


def objects_from_names(view_layer, items):
    """Look up items' obj_name in the view layer, skipping deleted objects."""
    objs = (view_layer.objects.get(i.obj_name) for i in items)
    return [o for o in objs if o is not None]


def tag_redraw(context=None):
    context = context or bpy.context
    screen = getattr(context, "screen", None)
    for area in getattr(screen, "areas", []):
        if area.type == 'VIEW_3D':
            area.tag_redraw()


# ---------------------------------------------------------------------------
# Switching between tools
# ---------------------------------------------------------------------------
# Each tool is its own sidebar panel (drag its header grip to reorder).
# Blender only calls a panel's draw() while it is open, and calls
# draw_header() whether it is open or not, so comparing the two tells us when
# a panel has just been opened. Opening a tool's panel clears the other
# tools' reports and the selection.

_open = {}       # (region, key) -> panel was open on the last redraw
_was_open = {}   # (region, key) -> value of _open before this redraw


def note_header(key, context):
    sync_solo_timer(context)
    region = context.region.as_pointer() if context.region else 0
    was = _open.get((region, key))
    _was_open[(region, key)] = was
    _open[(region, key)] = False
    if was:  # may be closing: redraw the viewport once this redraw is done
        bpy.app.timers.register(lambda: _after_header(key), first_interval=0.0)


def _after_header(key):
    if not is_open(key):
        tag_redraw()
    return None


def note_body(key, context):
    region = context.region.as_pointer() if context.region else 0
    _open[(region, key)] = True
    if _was_open.get((region, key)) is False:  # closed last time, open now
        _was_open[(region, key)] = True
        bpy.app.timers.register(lambda: switch_to(key), first_interval=0.0)
        if solo_on(context) and any(v for (r, k), v in _open.items() if r == region and k != key):
            solo_keep(key, region)


def is_open(key):
    """True while this tool's panel is open."""
    return any(v for (_region, k), v in _open.items() if k == key)


def switch_to(key, context=None):
    """Clear every other tool's report and the selection."""
    context = context or bpy.context
    for other, module in TOOLS.items():
        if other != key:
            module.clear_report(context)
    view_layer = getattr(context, "view_layer", None) or context.scene.view_layers[0]
    deselect_all(view_layer)
    tag_redraw(context)
    return None  # timers: don't repeat


INDENT_PX = 5   # tool panel contents sit this far in from the header, so headers stand out


def indented(layout, px=INDENT_PX):
    """A column `px` pixels (at UI scale 1, scales with it) in from the left
    of `layout`. A separator is 0.3 UI units (6 px) wide at factor 1."""
    row = layout.row(align=True)
    row.separator(factor=px / 6.0)
    return row.column()


# ---------------------------------------------------------------------------
# Solo Mode: one tool open at a time
# ---------------------------------------------------------------------------
# Blender has no Python access to a panel's open/closed state, but it is a
# flag on the panel itself (what Ctrl+click on a header sets). Solo Mode sets
# that flag on the other tools' panels, so nothing about the panels changes:
# same look, same order, dragging still works.
#
# Where the flag lives is read from Blender's own struct layout (its "DNA",
# written into every .blend; a tiny empty one is saved to the temp folder
# once). Before writing anything, the flags are checked against what Sieve
# &co. saw drawn (open panels draw their body); if they don't agree, Solo
# Mode does nothing rather than guess.

import ctypes
import os
import re
import struct
import tempfile

PNL_CLOSED = 1 << 2
_layout = None          # {"panels": offset in ARegion, "name": ..., "flag": ...} or False
_verified = None        # True / False once checked against what was drawn


def _parse_sdna(b):
    s0 = b.index(b"SDNANAME")
    i = s0 + 8

    def align(i):
        return s0 + ((i - s0 + 3) & ~3)

    def strings(i, n):
        out = []
        for _ in range(n):
            j = b.index(b"\0", i)
            out.append(b[i:j].decode())
            i = j + 1
        return out, i

    n = struct.unpack_from("<i", b, i)[0]
    names, i = strings(i + 4, n)
    i = align(i)
    n = struct.unpack_from("<i", b, i + 4)[0]
    types, i = strings(i + 8, n)
    i = align(i)
    tlen = struct.unpack_from(f"<{n}h", b, i + 4)
    i = align(i + 4 + 2 * n)
    ns = struct.unpack_from("<i", b, i + 4)[0]
    i += 8
    structs = {}
    for _ in range(ns):
        t, m = struct.unpack_from("<hh", b, i)
        i += 4
        mem = []
        for _ in range(m):
            mt, mn = struct.unpack_from("<hh", b, i)
            i += 4
            mem.append((types[mt], names[mn]))
        structs[types[t]] = mem
    return dict(zip(types, tlen)), structs


def _offsets(size, members):
    ptr = ctypes.sizeof(ctypes.c_void_p)
    out, off = {}, 0
    for t, n in members:
        count = 1
        for d in re.findall(r"\[(\d+)\]", n):
            count *= int(d)
        base = re.sub(r"\[.*", "", n)
        sz = (ptr if base.startswith(("*", "(*")) else size[t]) * count
        out[re.sub(r"[^A-Za-z0-9_]", "", base)] = (off, t)
        off += sz
    return out


def _struct_layout():
    global _layout
    if _layout is None:
        try:
            path = os.path.join(tempfile.gettempdir(), "zk_solo_dna.blend")
            bpy.data.libraries.write(path, set())
            with open(path, "rb") as f:
                size, structs = _parse_sdna(f.read())
            reg = _offsets(size, structs["ARegion"])
            pan = _offsets(size, structs["Panel"])
            assert reg["panels"][1] == "ListBase" and pan["flag"][1] == "short"
            assert pan["panelname"][1] == "char" and pan["next"][0] == 0
            _layout = {"panels": reg["panels"][0], "name": pan["panelname"][0], "flag": pan["flag"][0],
                       "sortorder": pan["sortorder"][0] if pan.get("sortorder", (0, ""))[1] == "int" else None}
        except Exception as e:      # unknown layout: Solo Mode stays off
            print("Ziggy's Kitchen: Solo Mode unavailable:", e)
            _layout = False
    return _layout


def _tool_panels_in(region):
    """(address, key) of each tool panel Blender holds for this region."""
    L = _struct_layout()
    if not L:
        return []
    ids = {cls.bl_idname: key for key, cls in zip(TOOLS, tool_panels)}
    out = []
    p = ctypes.c_void_p.from_address(region.as_pointer() + L["panels"]).value
    seen = 0
    while p and seen < 500:
        name = ctypes.string_at(p + L["name"], 64).split(b"\0")[0].decode("utf-8", "replace")
        if name in ids:
            out.append((p, ids[name]))
        p = ctypes.c_void_p.from_address(p).value
        seen += 1
    return out


def _closed(addr):
    return bool(ctypes.c_short.from_address(addr + _layout["flag"]).value & PNL_CLOSED)


def _ui_regions():
    """The sidebars of every 3D view, looked up fresh (never a stale pointer)."""
    wm = bpy.context.window_manager
    for win in getattr(wm, "windows", []):
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                for r in area.regions:
                    if r.type == 'UI':
                        yield area, r


_fails = 0               # consecutive disagreements; Solo turns off for the session after 3


def _verify():
    """Do the closed flags agree with which panels drew their contents?
    A single disagreement (a redraw caught half way, states left from the
    previous file) only skips that one change; three in a row turn Solo off."""
    global _verified, _fails
    if _verified:
        return True
    if _verified is False:
        return False
    checks = []
    for _area, r in _ui_regions():
        for addr, key in _tool_panels_in(r):
            state = _open.get((r.as_pointer(), key))
            if state is not None:
                checks.append(_closed(addr) == (not state))
    if len(checks) < 2:
        return False
    if all(checks):
        _verified = True
        _fails = 0
        return True
    _fails += 1
    if _fails >= 3:
        _verified = False
        print("Ziggy's Kitchen: Solo Mode can't read panel states in this Blender; it is off")
    return False


def solo_on(context):
    settings = getattr(getattr(context, "scene", None), "ziggys_kitchen", None)
    return bool(settings is not None and settings.solo_mode)


def sync_solo_timer(context=None):
    """Poll panel state only while Solo Mode is enabled for the active scene."""
    want = not bpy.app.background and solo_on(context or bpy.context)
    registered = bpy.app.timers.is_registered(_solo_tick)
    if want and not registered:
        _flags.clear()
        bpy.app.timers.register(_solo_tick, first_interval=1.0, persistent=True)
    elif not want and registered:
        bpy.app.timers.unregister(_solo_tick)
        _flags.clear()


def auto_file_updates():
    """Whether compatibility updates should modify old files on load."""
    addon = bpy.context.preferences.addons.get(__package__)
    prefs = getattr(addon, "preferences", None)
    return bool(getattr(prefs, "auto_file_updates", True))


def solo_available():
    return _layout is not False and _verified is not False


def _collapse_others(key, region_ptr=None):
    """Set the closed flag on every tool panel except `key`."""
    for area, r in _ui_regions():
        if region_ptr is not None and r.as_pointer() != region_ptr:
            continue
        changed = False
        for addr, k in _tool_panels_in(r):
            if k != key and not _closed(addr):
                f = ctypes.c_short.from_address(addr + _layout["flag"])
                f.value |= PNL_CLOSED
                _open[(r.as_pointer(), k)] = False
                changed = True
        if changed:
            _snapshot(r)
            area.tag_redraw()
            kick_realign()


# Blender notices a panel collapsing only when its closed flag changes DURING a
# redraw (interface_panel.cc: PANEL_WAS_CLOSED is read from the flag at the start
# of each layout), so the flag set above between redraws is never seen and the
# panels below don't move up. Usually the opened panel's own 0.3 s slide lines
# everything up anyway; when it has already finished (a slow panel: the Kitchen
# Window, 2026-11-29) a gap stayed. A panel appearing or disappearing always
# makes Blender line the panels up at once, so an empty, headerless panel is
# shown for one redraw after every collapse.
_realign = {"on": False}


class ZK_PT_realign(bpy.types.Panel):
    bl_idname = "ZK_PT_realign"
    bl_label = ""
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_options = {'HIDE_HEADER'}
    bl_order = 100000

    @classmethod
    def poll(cls, context):
        return _realign["on"]

    def draw(self, context):
        pass


def kick_realign():
    _realign["on"] = True
    if not bpy.app.timers.is_registered(_realign_off):
        bpy.app.timers.register(_realign_off, first_interval=0.1)


def _realign_off():
    _realign["on"] = False
    for _area, r in _ui_regions():
        r.tag_redraw()
    return None


def solo_keep(key, region_ptr=None):
    """Collapse every tool panel except `key` (in one sidebar, or all of
    them). Runs from a timer, after the redraw that showed the new panel."""
    def run():
        if _verify():
            _collapse_others(key, region_ptr)
        return None
    bpy.app.timers.register(run, first_interval=0.0)


# The draw calls above are the quick trigger. As a backstop (they can be missed,
# e.g. when Blender skips a redraw or a panel opens by keyboard), the closed
# flags themselves are watched: a tool panel that was closed and is now open
# collapses the others.

_flags = {}      # region pointer -> {key: closed}


def _snapshot(r):
    _flags[r.as_pointer()] = {k: _closed(a) for a, k in _tool_panels_in(r)}


def _solo_tick():
    try:
        context = bpy.context
        if not solo_on(context):
            _flags.clear()
            return None
        if not _struct_layout():
            return None             # layout unknown: Solo Mode is unavailable anyway
        for _area, r in _ui_regions():
            ptr = r.as_pointer()
            now = {k: _closed(a) for a, k in _tool_panels_in(r)}
            before = _flags.get(ptr)
            _flags[ptr] = now
            if before is None:
                continue
            opened = [k for k, closed in now.items() if not closed and before.get(k) is True]
            others = [k for k, closed in now.items() if not closed and k not in opened]
            if opened and (others or len(opened) > 1) and _verify():
                _collapse_others(opened[0], ptr)
    except Exception as e:          # never let the watcher die silently mid-session
        print("Ziggy's Kitchen: Solo watcher:", e)
    return 0.25


@bpy.app.handlers.persistent
def _on_load(_dummy=None):
    """A new file has new sidebars: forget what was seen in the old one."""
    global _verified, _fails
    _open.clear()
    _was_open.clear()
    _flags.clear()
    if _verified is not True:
        _verified, _fails = None, 0
    sync_solo_timer()


def _sortorder(addr):
    """Where the panel sits in the sidebar (lower = higher up), as dragged."""
    off = _layout.get("sortorder")
    return ctypes.c_int.from_address(addr + off).value if off is not None else None


def on_solo_mode(self, context):
    """Turning Solo on keeps the uppermost open tool (in the user's dragged
    order) and collapses the rest."""
    sync_solo_timer(context)
    if self.solo_mode and _struct_layout():
        order = list(TOOLS)
        for _area, r in _ui_regions():
            open_now = [(a, k) for a, k in _tool_panels_in(r) if not _closed(a)]
            if len(open_now) > 1:
                open_now.sort(key=lambda ak: (_sortorder(ak[0]) if _sortorder(ak[0]) is not None
                                              else order.index(ak[1]) if ak[1] in order else 99))
                solo_keep(open_now[0][1], r.as_pointer())
    _flags.clear()
    tag_redraw(context)


# One line per tool, shown when the mouse rests on the tool's icon in its panel
# header (user, 2026-11-30).
TOOLTIPS = {
    "the_pass": "A quick push to save for experienced users.",
    "model_monkey": "Quickly import 3D models with texture. Results are not guaranteed.",
    "sieve": "Visualize potential collision issues and identify known problems.",
    "balance_scale": "A diagnostic tool to find objects based on scale values.",
    "z_referee": "Find, fix or ignore possible Z-fighting instances before seeing them in-game.",
    "cleaver": "Create, save and reuse cutaway views to aid in large project work.",
    "chopping_board": "Split wall and floor type objects into smaller pieces to reduce thickness.",
    "mesh_curves": "Extract 3D curves from existing meshes for use with other tools.",
    "broom": "Create floors with or without walls and ceilings.",
    "corvette_camera": "Visualize and adjust 3rd Person flight Point of View.",
    "sous_chefs": "Add seated or standing scale reference figures for each race, or seat a pilot in the cockpit.",
    "cooking_twine": "Connect devices with power, teleport, ByteBeat or pipe cables that follow their sockets.",
    "fondant": "Cover a selected surface with copies of one part or combined group, with a coverage preview.",
}


def _tip_execute(self, context):
    self.report({'INFO'}, self.bl_description)
    return {'FINISHED'}


def _tip_operator(key, text):
    """One small operator per tool with an EMPTY label and the tooltip as its
    description: Blender's tooltip then shows that one line only (user, 2026-11-30).
    A label adds a header line above it ("About This Tool"); an empty description
    makes Blender add "(undocumented operator)" (wm_operator_type.cc, 0.12.4)."""
    return type(f"ZK_OT_tool_tip_{key}", (bpy.types.Operator,), {
        "__doc__": text,
        "bl_idname": f"wm.zk_tool_tip_{key}",
        "bl_label": "",
        "bl_description": text,
        "bl_options": {'INTERNAL'},
        "execute": _tip_execute,
    })


TIP_OPERATORS = {key: _tip_operator(key, text) for key, text in TOOLTIPS.items()}


def tool_icon(layout, module):
    """The tool's icon in its panel header, with the tool's tooltip."""
    op = TIP_OPERATORS.get(module.KEY)
    if op is not None:
        layout.operator(op.bl_idname, text="", icon=module.ICON, emboss=False)
    else:
        layout.label(text="", icon=module.ICON)


def make_tool_panel(module, order):
    """A sidebar panel for one tool module, with its icon in the header.
    Everything the tool draws is indented under the header."""
    info = getattr(module, "HEADER_INFO", None)
    label = getattr(module, "PANEL_LABEL", module.TITLE)

    def draw_header(self, context):
        note_header(module.KEY, context)
        # The tool's icon carries its tooltip (2026-11-30): Blender shows no tooltip
        # for a panel header itself (bl_description is only used for popovers)
        if info is None:
            tool_icon(self.layout, module)
            return
        # Blender draws bl_label after the header layout, so a button right after
        # the title means drawing the title here (bl_label is then empty)
        row = self.layout.row(align=True)
        tool_icon(row, module)
        row.label(text=label)
        row.operator(info, text="", icon='INFO', emboss=False)

    def draw(self, context):
        note_body(module.KEY, context)
        module.draw(indented(self.layout), context)

    attrs = {}
    if hasattr(module, "poll"):   # e.g. expert tools hidden until turned on in the preferences
        attrs["poll"] = classmethod(lambda cls, context: module.poll(context))
    if hasattr(module, "draw_header_buttons"):   # buttons on the right of the header (seen when collapsed)
        attrs["draw_header_preset"] = lambda self, context: module.draw_header_buttons(self.layout, context)
    return type(f"ZK_PT_{module.KEY}", (bpy.types.Panel,), {
        **attrs,
        "bl_label": "" if info is not None else label,
        "zk_title": label,                       # the tool's title whatever bl_label holds
        "bl_description": TOOLTIPS.get(module.KEY, ""),
        "bl_idname": f"ZK_PT_{module.KEY}",
        "bl_space_type": 'VIEW_3D',
        "bl_region_type": 'UI',
        "bl_category": CATEGORY,
        "bl_order": order,
        "bl_options": {'DEFAULT_CLOSED'},
        "draw_header": draw_header,
        "draw": draw,
    })


# ---------------------------------------------------------------------------
# Overlay drawing helpers
# ---------------------------------------------------------------------------

def _shader():
    import gpu
    for name in ('UNIFORM_COLOR', '3D_UNIFORM_COLOR'):
        try:
            return gpu.shader.from_builtin(name)
        except (ValueError, TypeError):
            continue
    return None


def theme_color(name, alpha=1.0, fallback=(1.0, 0.55, 0.1)):
    """A 3D viewport theme color (e.g. 'object_active') with alpha."""
    try:
        c = getattr(bpy.context.preferences.themes[0].view_3d, name)
        return (c[0], c[1], c[2], alpha)
    except (AttributeError, IndexError):
        return (*fallback, alpha)


def draw_tris(points, color, depth=True):
    if not points:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    shader = _shader()
    if shader is None:
        return
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('LESS_EQUAL' if depth else 'NONE')
    shader.bind()
    shader.uniform_float("color", color)
    batch_for_shader(shader, 'TRIS', {"pos": points}).draw(shader)
    gpu.state.depth_test_set('NONE')
    gpu.state.blend_set('NONE')


def draw_shaded_mesh(positions, brightness, tris, color, depth=True):
    """A smooth-shaded, see-through solid. positions: vertex points;
    brightness: one 0..1 factor per vertex; tris: index triples wound to
    face out. Drawn in `color` scaled by each vertex's brightness."""
    if not tris:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    shader = None
    for name in ('SMOOTH_COLOR', '3D_SMOOTH_COLOR'):
        try:
            shader = gpu.shader.from_builtin(name)
            break
        except (ValueError, TypeError):
            continue
    if shader is None:
        return
    colors = [(color[0] * k, color[1] * k, color[2] * k, color[3]) for k in brightness]
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('LESS_EQUAL' if depth else 'NONE')
    gpu.state.face_culling_set('BACK')  # only the outside faces: no muddy overlap
    shader.bind()
    batch_for_shader(shader, 'TRIS', {"pos": positions, "color": colors}, indices=tris).draw(shader)
    gpu.state.face_culling_set('NONE')
    gpu.state.depth_test_set('NONE')
    gpu.state.blend_set('NONE')


def draw_lines(points, color, width=2.0, depth=True):
    if not points:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    shader = _shader()
    if shader is None:
        return
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('LESS_EQUAL' if depth else 'NONE')
    gpu.state.line_width_set(width)
    shader.bind()
    shader.uniform_float("color", color)
    batch_for_shader(shader, 'LINES', {"pos": points}).draw(shader)
    gpu.state.line_width_set(1.0)
    gpu.state.depth_test_set('NONE')
    gpu.state.blend_set('NONE')


def box_edges(obj):
    """The 12 edges of an object's world bounding box, as line point pairs."""
    from mathutils import Vector
    c = [obj.matrix_world @ Vector(p) for p in obj.bound_box]
    pairs = ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
             (0, 4), (1, 5), (2, 6), (3, 7))
    return [p for a, b in pairs for p in (c[a], c[b])]


# ---------------------------------------------------------------------------
# Results lists: multi-select rows
# ---------------------------------------------------------------------------
# A tool with a results list gives its result items a `selected` BoolProperty
# and provides:
#   results_of(context)        -> the CollectionProperty of results
#   row_objects(item)          -> names of the objects a row stands for
#   after_pick(context, index) -> optional, runs after rows are picked
#   draw_row_menu(layout, context, index) -> right-click menu entries
# Row action buttons call row_targets(), so an icon on a selected row acts on
# every selected row, and an icon on an unselected row acts on that row only.

_anchor = {}  # tool key -> last clicked row, for Shift+click ranges


def row_targets(results, index):
    """Rows an action on row `index` applies to."""
    if 0 <= index < len(results) and results[index].selected:
        return [i for i, item in enumerate(results) if item.selected]
    return [index] if 0 <= index < len(results) else []


def selected_count(results):
    return sum(1 for item in results if item.selected)


class ZK_OT_pick_row(bpy.types.Operator):
    """Click: select this row and frame it. Ctrl+click: add or remove it.
    Shift+click: select every row from the last one clicked"""
    bl_idname = "object.zk_pick_row"
    bl_label = "Select Row"
    bl_options = {'REGISTER', 'UNDO'}

    tool: StringProperty(options={'HIDDEN'})
    index: IntProperty(options={'HIDDEN'})
    mode: EnumProperty(items=[('SET', "Set", ""), ('TOGGLE', "Toggle", ""), ('RANGE', "Range", "")],
                       default='SET', options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        self.mode = 'RANGE' if event.shift else ('TOGGLE' if event.ctrl else 'SET')
        return self.execute(context)

    def execute(self, context):
        module = TOOLS.get(self.tool)
        if module is None:
            return {'CANCELLED'}
        results = module.results_of(context)
        if not 0 <= self.index < len(results):
            return {'CANCELLED'}
        if self.mode == 'TOGGLE':
            results[self.index].selected = not results[self.index].selected
            _anchor[self.tool] = self.index
        elif self.mode == 'RANGE':
            a = _anchor.get(self.tool, self.index)
            lo, hi = sorted((a, self.index))
            for i, item in enumerate(results):
                item.selected = lo <= i <= hi
        else:
            for i, item in enumerate(results):
                item.selected = i == self.index
            _anchor[self.tool] = self.index
        sync_viewport_selection(context, module, focus_index=self.index)
        if hasattr(module, "after_pick"):
            module.after_pick(context, self.index)
        if self.mode == 'SET' and context.area and context.area.type == 'VIEW_3D':
            bpy.ops.view3d.view_selected()
        return {'FINISHED'}


def sync_viewport_selection(context, module, focus_index=-1):
    """Select in the viewport the objects of every selected row."""
    results = module.results_of(context)
    view_layer = context.view_layer
    deselect_all(view_layer)
    active = None
    for i, item in enumerate(results):
        if not item.selected:
            continue
        for name in module.row_objects(item):
            obj = view_layer.objects.get(name)
            if obj is not None:
                obj.select_set(True)
                if i == focus_index and active is None:
                    active = obj
    if active is not None:
        view_layer.objects.active = active


class ZK_OT_select_rows(bpy.types.Operator):
    """Select every row in this results list, or none"""
    bl_idname = "object.zk_select_rows"
    bl_label = "Select All Rows"
    bl_options = {'REGISTER', 'UNDO'}

    tool: StringProperty(options={'HIDDEN'})
    state: EnumProperty(items=[('ALL', "All", ""), ('NONE', "None", ""), ('INVERT', "Invert", "")],
                        default='ALL')

    def execute(self, context):
        module = TOOLS.get(self.tool)
        if module is None:
            return {'CANCELLED'}
        for item in module.results_of(context):
            item.selected = {'ALL': True, 'NONE': False}.get(self.state, not item.selected)
        sync_viewport_selection(context, module)
        return {'FINISHED'}


def draw_select_toggle(layout, tool, results):
    """The select-all / select-none toggle shown under a results list."""
    n = selected_count(results)
    all_on = n == len(results) and n > 0
    op = layout.operator(ZK_OT_select_rows.bl_idname, text="",
                         icon='CHECKBOX_HLT' if all_on else 'CHECKBOX_DEHLT')
    op.tool, op.state = tool, ('NONE' if all_on else 'ALL')


def draw_pick(layout, tool, index, item, text, icon='OBJECT_DATA'):
    """A results-row button: pressed in when the row is selected."""
    op = layout.operator(ZK_OT_pick_row.bl_idname, text=text, emboss=item.selected,
                         depress=item.selected,
                         icon='RESTRICT_SELECT_OFF' if item.selected else icon)
    op.tool, op.index = tool, index


def draw_row_context_menu(self, context):
    """Right-click on any results row: that tool's actions for the row (and
    every selected row with it)."""
    op = getattr(context, "button_operator", None)
    if op is None or op.bl_rna.identifier != ZK_OT_pick_row.bl_rna.identifier:
        return
    module = TOOLS.get(op.tool)
    if module is None or not hasattr(module, "draw_row_menu"):
        return
    layout = self.layout
    layout.separator()
    results = module.results_of(context)
    n = len(row_targets(results, op.index))
    layout.label(text=f"{module.TITLE}: {n} row{'s' if n != 1 else ''}", icon=module.ICON)
    module.draw_row_menu(layout, context, op.index)
    layout.separator()
    for state, label, icon in (('ALL', "Select All Rows", 'CHECKBOX_HLT'),
                               ('NONE', "Select No Rows", 'CHECKBOX_DEHLT'),
                               ('INVERT', "Invert Row Selection", 'ARROW_LEFTRIGHT')):
        o = layout.operator(ZK_OT_select_rows.bl_idname, text=label, icon=icon)
        o.tool, o.state = op.tool, state


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class ZK_OT_focus(bpy.types.Operator):
    """Select this object and frame it in the viewport"""
    bl_idname = "object.zk_focus"
    bl_label = "Focus Object"
    bl_options = {'REGISTER', 'UNDO'}

    obj_name: StringProperty()

    def execute(self, context):
        obj = context.view_layer.objects.get(self.obj_name)
        if obj is None:
            self.report({'WARNING'}, f"'{self.obj_name}' no longer exists - run the scan again")
            return {'CANCELLED'}
        deselect_all(context.view_layer)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        if context.area and context.area.type == 'VIEW_3D':
            bpy.ops.view3d.view_selected()
        return {'FINISHED'}


class ZK_OT_view_all(bpy.types.Operator):
    """Zoom the viewport back out to show the whole scene"""
    bl_idname = "view3d.zk_view_all"
    bl_label = "Return to Full View"

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def execute(self, context):
        bpy.ops.view3d.view_all(center=False)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

class ZK_PT_main(bpy.types.Panel):
    """Title bar at the top of the tab: title, Solo Mode, forward eye, version.
    It has no header (HIDE_HEADER), so it has no collapse arrow, can't be
    dragged, and Blender keeps header-less panels above every other panel.
    Not a tool: Solo Mode never touches it."""
    bl_label = "Ziggy's Kitchen"
    bl_idname = MAIN_PANEL
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_order = 0
    bl_options = {'HIDE_HEADER'}

    def draw(self, context):
        settings = context.scene.ziggys_kitchen
        width = _sidebar_width(context)
        row = self.layout.row(align=True)
        row.label(text=TITLE, icon='TOOL_SETTINGS')
        sub = row.row(align=True)
        sub.enabled = solo_available()
        sub.prop(settings, "solo_mode", text="", icon='OUTLINER')
        # the forward eye matters least: when the sidebar is narrow it goes
        # (after the version, before the Solo icon)
        if width >= EYE_MIN_WIDTH:
            row.prop(settings, "show_forward", text="", icon='HIDE_OFF')
        # the version gives way first when the sidebar is narrow
        if width >= VERSION_MIN_WIDTH:
            ver = row.row()
            ver.alignment = 'RIGHT'
            ver.enabled = False
            ver.label(text=VERSION)


def _sidebar_width(context):
    """Sidebar width in pixels at UI scale 1 (large if unknown)."""
    region = context.region
    ui = max(context.preferences.system.ui_scale, 0.5)
    return region.width / ui if region is not None else 10_000


def draw_context_menu(self, context):
    """Adds 'Return to Full View' to the viewport right-click menu."""
    layout = self.layout
    layout.separator()
    layout.operator(ZK_OT_view_all.bl_idname, icon='FULLSCREEN_EXIT')


VERSION = "?"  # set by __init__.register()
TITLE = "Ziggy's Kitchen"
VERSION_MIN_WIDTH = 300   # sidebar width (px at UI scale 1) below which the version is hidden
EYE_MIN_WIDTH = 200       # ... and below which the forward eye is hidden (Solo icon always stays)

classes = (ZK_OT_focus, ZK_OT_view_all, ZK_OT_pick_row, ZK_OT_select_rows, ZK_PT_main, ZK_PT_realign)
tool_panels = []
CONTEXT_MENUS = ("VIEW3D_MT_object_context_menu",)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    for cls in TIP_OPERATORS.values():
        bpy.utils.register_class(cls)
    tool_panels[:] = [make_tool_panel(m, n + 1) for n, m in enumerate(TOOLS.values())]
    for cls in tool_panels:
        bpy.utils.register_class(cls)
    for name in CONTEXT_MENUS:
        getattr(bpy.types, name).append(draw_context_menu)
    bpy.types.UI_MT_button_context_menu.append(draw_row_context_menu)
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)
    # __init__ calls sync_solo_timer after the scene settings property is installed.


def unregister():
    if bpy.app.timers.is_registered(_solo_tick):
        bpy.app.timers.unregister(_solo_tick)
    if bpy.app.timers.is_registered(_realign_off):
        bpy.app.timers.unregister(_realign_off)
    _realign["on"] = False
    for h in list(bpy.app.handlers.load_post):
        if getattr(h, "__name__", "") == "_on_load" and getattr(h, "__module__", "") == __name__:
            bpy.app.handlers.load_post.remove(h)
    _flags.clear()
    bpy.types.UI_MT_button_context_menu.remove(draw_row_context_menu)
    _anchor.clear()
    for name in CONTEXT_MENUS:
        getattr(bpy.types, name).remove(draw_context_menu)
    for cls in reversed(tool_panels):
        bpy.utils.unregister_class(cls)
    tool_panels.clear()
    _open.clear()
    _was_open.clear()
    for cls in TIP_OPERATORS.values():
        bpy.utils.unregister_class(cls)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
