"""Ziggy's Kitchen: diagnostic, repair and building tools for No Man's Sky bases.

Adds a "Ziggy's Kitchen" tab to the 3D Viewport sidebar (press N).
Model Monkey (0.11.23, formerly its own add-on) also adds
File > Import > Model Pack (.zip, .rar).
Each tool lives in its own module and gets its own sidebar panel; drag a
panel's header to reorder. All settings live under
``scene.ziggys_kitchen``.
"""

import importlib
import sys

import bpy
from bpy.props import BoolProperty, BoolVectorProperty, EnumProperty, FloatProperty, PointerProperty

# When Blender reinstalls or re-enables the add-on in the same session it
# re-runs this file but would keep the old tool modules in memory. Reload
# them (core first) so an update takes effect without restarting Blender.
for _name in ("core", "dpad", "forward", "balance_scale", "z_referee", "chopping_board", "mesh_curves",
              "kitchen_window", "sieve", "the_pass", "broom", "cleaver", "cable_rig", "cooking_twine", "sous_chefs", "fondant", "fondant_uv",
              "fondant_area", "fondant_edges", "fondant_surface", "fondant_mix", "fondant_solid", "fondant_link", "fondant_pick",
              "fondant_spot", "fondant_preview", "mm_texmatch", "mm_threemf", "model_monkey"):
    _mod = sys.modules.get(f"{__package__}.{_name}")
    if _mod is not None:
        importlib.reload(_mod)

from . import (balance_scale, broom, cable_rig, chopping_board, cleaver, cooking_twine, core, fondant_preview, forward,  # noqa: E402
               kitchen_window, mesh_curves, model_monkey, sieve, sous_chefs, the_pass, z_referee)

# Legacy add-on metadata (ignored when installed as an extension).
bl_info = {
    "name": "Ziggy's Kitchen",
    "author": "ChefZiggy",
    "version": (0, 11, 1),
    "blender": (4, 2, 0),
    "location": "3D Viewport > Sidebar (N) > Ziggy's Kitchen",
    "description": "Diagnostic, repair and building tools for No Man's Sky bases",
    "category": "Object",
}

# Tool modules in their default order. Each provides KEY, TITLE, ICON,
# draw(layout, context), clear_report(context), register_properties(),
# register() and their unregister counterparts.
# The Pass comes first (it used to sit right under the title); it is hidden
# until turned on in the preferences (its poll). Default order set by the user
# 2026-11-25 (0.11.23); a .blend keeps any order dragged in it.
# Sous Chefs (0.12.5) and Cooking Twine (0.12.15): at the bottom, in that order (user, 2026-12-01).
TOOLS = (the_pass, model_monkey, sieve, balance_scale, z_referee, cleaver, chopping_board, mesh_curves, broom,
         kitchen_window, sous_chefs, cooking_twine, fondant_preview)


class ZK_PG_settings(bpy.types.PropertyGroup):
    """All Ziggy's Kitchen settings: scene.ziggys_kitchen.<tool>"""
    balance_scale: PointerProperty(type=balance_scale.ZK_PG_balance_scale)
    z_referee: PointerProperty(type=z_referee.ZK_PG_z_referee)
    chopping_board: PointerProperty(type=chopping_board.ZK_PG_chopping_board)
    mesh_curves: PointerProperty(type=mesh_curves.ZK_PG_mesh_curves)
    corvette_camera: PointerProperty(type=kitchen_window.ZK_PG_corvette_camera)
    sieve: PointerProperty(type=sieve.ZK_PG_sieve)
    the_pass: PointerProperty(type=the_pass.ZK_PG_the_pass)
    broom: PointerProperty(type=broom.ZK_PG_broom)
    cleaver: PointerProperty(type=cleaver.ZK_PG_cleaver)
    sous_chefs: PointerProperty(type=sous_chefs.ZK_PG_sous_chefs)
    cooking_twine: PointerProperty(type=cooking_twine.ZK_PG_cooking_twine)

    fondant: PointerProperty(type=fondant_preview.ZK_PG_fondant)

    # Forward indicator
    show_forward: BoolProperty(
        name="Show Forward",
        description="Show or hide a fighter pointing the way No Man's Sky treats as forward (-Y)",
        default=False, update=forward.on_toggle)
    # Solo Mode: one tool panel at a time
    solo_mode: BoolProperty(
        name="Solo Mode", default=False, update=core.on_solo_mode,
        description="Keep one tool open at a time: opening a tool collapses the others "
                    "and stops what they were doing")


# Blender drops an extension's preferences when it is updated (0.11.17 lost The
# Pass that way), so they are also kept in a small file in the extension's own
# user folder, which survives updates, and put back after register.
PREFS_FILE = "preferences.json"
KEPT_PREFS = ("show_the_pass", "auto_file_updates", "cleaver_fold_delay", "cleaver_cut_renders",
              "cleaver_def_axes", "cleaver_def_snap", "cleaver_def_story_height", "cleaver_def_show_planes",
              "cleaver_def_opacity", "cleaver_def_shy", "chefs_pilot_empty")   # plus Model Monkey's (model_monkey.KEPT) under "model_monkey"
_restoring = False


def _prefs_path():
    import os
    try:
        folder = bpy.utils.extension_path_user(__package__, create=True)
    except Exception:           # not installed as an extension (legacy add-on, tests)
        folder = bpy.utils.user_resource('CONFIG', path="ziggys_kitchen", create=True)
    return os.path.join(folder, PREFS_FILE)


def _plain(v):
    """A preference value as JSON can keep it (vectors become lists)."""
    return v if isinstance(v, (bool, int, float, str)) else list(v)


def _save_prefs(self=None, context=None):
    import json
    if _restoring:
        return
    addon = bpy.context.preferences.addons.get(__package__)
    prefs = addon.preferences if addon is not None else None
    if prefs is None:
        return
    try:
        kept = {k: _plain(getattr(prefs, k)) for k in KEPT_PREFS if hasattr(prefs, k)}
        kept["model_monkey"] = model_monkey.prefs_dict(prefs.model_monkey)
        with open(_prefs_path(), "w", encoding="utf-8") as f:
            json.dump(kept, f)
    except Exception as e:      # noqa: BLE001 preferences still work for this session
        print("Ziggy's Kitchen: could not keep the preferences:", e)


def _restore_prefs():
    """Timer: put the kept preferences back once Blender has made the add-on's entry."""
    import json
    import os
    addon = bpy.context.preferences.addons.get(__package__)
    if addon is None or addon.preferences is None:
        _restore_prefs.tries += 1
        return 0.5 if _restore_prefs.tries < 20 else None
    global _restoring
    path = _prefs_path()
    if os.path.exists(path):
        _restoring = True
        try:
            with open(path, encoding="utf-8") as f:
                kept = json.load(f)
            for k in KEPT_PREFS:
                if k in kept and _plain(getattr(addon.preferences, k)) != kept[k]:
                    try:
                        setattr(addon.preferences, k, kept[k])
                    except (TypeError, ValueError) as e:
                        print("Ziggy's Kitchen: kept preference", k, "not restored:", e)
            if isinstance(kept.get("model_monkey"), dict):
                model_monkey.apply_prefs(addon.preferences.model_monkey, kept["model_monkey"])
        except Exception as e:  # noqa: BLE001
            print("Ziggy's Kitchen: could not read the kept preferences:", e)
        finally:
            _restoring = False
    cleaver.read_prefs()
    return None


_restore_prefs.tries = 0


def _on_chefs_pref(self, context):
    _save_prefs(self, context)
    if not _restoring:
        sous_chefs.apply_empty_type(self.chefs_pilot_empty)


def _on_cleaver_pref(self, context):
    _save_prefs(self, context)
    cleaver.read_prefs()


class ZK_AP_preferences(bpy.types.AddonPreferences):
    """Add-on preferences: expert tools are off until turned on here."""
    bl_idname = __package__

    show_the_pass: BoolProperty(
        name="Enable The Pass (Quick Save)", default=False, update=_save_prefs,
        description="Show The Pass: push the ship straight into a No Man's Sky save. "
                    "Writes save files (with backups); for experienced builders")
    auto_file_updates: BoolProperty(
        name="Update Old Files on Open", default=True, update=_save_prefs,
        description="On file open, update old cable looks and apply one-time Cleaver and Sieve setting migrations. "
                    "Turn off to defer these scene changes; Cleaver still recovers an interrupted cut")
    model_monkey: PointerProperty(type=model_monkey.ZK_PG_mm_prefs)
    # The Cleaver (user, 2026-11-30: its own section; defaults for its options; Cut
    # Final Renders lives here only)
    cleaver_fold_delay: FloatProperty(
        name="Shy Mode Delay", default=0.5, min=0.0, soft_max=3.0, subtype='TIME_ABSOLUTE',
        unit='TIME_ABSOLUTE', update=_save_prefs,
        description="Seconds the slider tray stays open after the mouse leaves it, when Shy Mode is on")
    cleaver_cut_renders: BoolProperty(
        name="Cut Final Renders", default=False, update=_on_cleaver_pref,
        description="Also cut F12 renders (else renders show the whole ship). Keeps the cut materials "
                    "ready while a cut is on, which adds to the system load")
    cleaver_def_axes: BoolVectorProperty(
        name="Axes", size=3, default=(True, True, True), update=_save_prefs,
        description="Which axes cut in a new file")
    cleaver_def_snap: BoolProperty(
        name="Snap Z to Stories", default=False, update=_save_prefs,
        description="Z handles snap to story lines in a new file")
    cleaver_def_story_height: FloatProperty(
        name="Story Height", default=3.33, min=0.5, soft_max=10.0, subtype='DISTANCE', unit='LENGTH',
        update=_save_prefs, description="Height of one story in a new file")
    cleaver_def_show_planes: BoolProperty(
        name="Show Cut Planes", default=True, update=_save_prefs,
        description="Show the cut planes in a new file")
    cleaver_def_opacity: FloatProperty(
        name="Opacity", default=0.001, min=0.0, max=1.0, precision=3, subtype='FACTOR', update=_save_prefs,
        description="Cut-plane opacity in a new file")
    cleaver_def_shy: BoolProperty(
        name="Shy Mode", default=False, update=_save_prefs,
        description="The slider tray folds away while the mouse is elsewhere, in a new file")

    # Sous Chefs (user, 2026-12-01): the Pilot Rig empty's look
    chefs_pilot_empty: EnumProperty(
        name="Pilot Rig Empty", items=sous_chefs.EMPTY_TYPES, default='PLAIN_AXES', update=_on_chefs_pref,
        description="How the empty that holds the cockpit and its pilot is drawn")

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "show_the_pass")
        col.label(text="The Pass writes to your save files. Backups are made before every push.", icon='INFO')
        box = self.layout.box()
        box.label(text="Existing .blend files", icon='FILE_REFRESH')
        box.prop(self, "auto_file_updates")
        box.label(text="Refreshes old cable looks and applies one-time Cleaver and Sieve updates.")
        box.label(text="Turn it off before opening a file to defer those scene changes.")
        box.label(text="Snap Offer is always turned off on file load; interrupted cuts are recovered.")
        box = self.layout.box()
        box.label(text="Model Monkey", icon=model_monkey.ICON)
        self.model_monkey.draw(box)
        box = self.layout.box()
        box.label(text="The Cleaver", icon=cleaver.ICON)
        col = box.column()
        col.prop(self, "cleaver_cut_renders")
        col.prop(self, "cleaver_fold_delay")
        col.separator()
        col.label(text="Defaults for new files")
        row = col.row(align=True)
        for i, axis in enumerate("XYZ"):
            row.prop(self, "cleaver_def_axes", index=i, text=axis, toggle=True)
        row = col.row(align=True)
        row.prop(self, "cleaver_def_snap")
        sub = row.row(align=True)
        sub.prop(self, "cleaver_def_story_height")
        row = col.row(align=True)
        row.prop(self, "cleaver_def_show_planes")
        sub = row.row(align=True)
        sub.active = self.cleaver_def_show_planes
        sub.prop(self, "cleaver_def_opacity", slider=True)
        col.prop(self, "cleaver_def_shy")
        row = col.row(align=True)
        row.operator(cleaver.ZK_OT_cleaver_apply_defaults.bl_idname, icon='IMPORT')
        row.operator(cleaver.ZK_OT_cleaver_take_defaults.bl_idname, icon='EXPORT')
        box = self.layout.box()
        box.label(text="Sous Chefs", icon=sous_chefs.ICON)
        box.prop(self, "chefs_pilot_empty")


def _version():
    """Version from blender_manifest.toml. (Blender removes bl_info from
    extensions, so it can't be read at register time.)"""
    import os
    try:
        import tomllib
        with open(os.path.join(os.path.dirname(__file__), "blender_manifest.toml"), "rb") as f:
            return tomllib.load(f)["version"]
    except Exception:
        info = globals().get("bl_info")
        return ".".join(map(str, info["version"])) if info else "?"


def register():
    core.VERSION = _version() + " public beta"      # 0.12.0: public beta release
    core.TOOLS.clear()
    for tool in TOOLS:
        core.TOOLS[tool.KEY] = tool
    model_monkey.SAVE_HOOK = _save_prefs
    model_monkey.register_prefs()
    bpy.utils.register_class(ZK_AP_preferences)
    core.register()
    for tool in TOOLS:
        tool.register_properties()
    bpy.utils.register_class(ZK_PG_settings)
    bpy.types.Scene.ziggys_kitchen = PointerProperty(type=ZK_PG_settings)
    for tool in TOOLS:
        tool.register()
    forward.register()
    core.sync_solo_timer()
    if not bpy.app.background:
        bpy.app.timers.register(_restore_prefs, first_interval=0.2)


def unregister():
    forward.unregister()
    for tool in reversed(TOOLS):
        tool.unregister()
    del bpy.types.Scene.ziggys_kitchen
    bpy.utils.unregister_class(ZK_PG_settings)
    for tool in reversed(TOOLS):
        tool.unregister_properties()
    core.unregister()
    bpy.utils.unregister_class(ZK_AP_preferences)
    model_monkey.unregister_prefs()
    model_monkey.SAVE_HOOK = None


if __name__ == "__main__":
    register()
