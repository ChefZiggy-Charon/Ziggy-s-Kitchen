"""2026-11-30 user round (UI): tool tooltips on the header icons; preferences
(Enable The Pass (Quick Save), The Cleaver's own section, its defaults, Cut
Final Renders there only); Sieve "Collision Map" labels, click hint only with
found parts and right above them, top part folds while the report is in the
panel; The Cleaver "i", Snap + Story Height on one line, story / stories;
Balance Scale sorting and select-all at the top. Needs bpy.
ZK_ADDON=<folder> tests another copy."""
import importlib
import os
import sys
import types
import unittest
from pathlib import Path

try:
    import bpy  # noqa: F401
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))


class StubLayout:
    def __init__(self):
        self.calls = []
        self.active = self.enabled = self.alert = True
        self.scale_y = 1.0

    def __getattr__(self, name):
        def f(*a, **k):
            self.calls.append((name, a, k))
            if name == "panel":
                return self, self
            return self
        return f


def texts(lay):
    return [k.get("text") for _n, _a, k in lay.calls if k.get("text")]


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy==5.3.*)")
class UiRound1130(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        m = lambda n: sys.modules[f"{ADDON.name}.{n}"]     # noqa: E731
        cls.core, cls.sieve, cls.c, cls.bs = m("core"), m("sieve"), m("cleaver"), m("balance_scale")

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    # --- tooltips ---------------------------------------------------------
    def test_every_tool_has_a_tooltip_on_its_icon(self):
        self.assertEqual(len(self.core.tool_panels), 12)
        for panel in self.core.tool_panels:
            key = panel.bl_idname[len("ZK_PT_"):]
            tip = self.core.TOOLTIPS[key]
            self.assertTrue(tip.endswith("."), key)
            self.assertEqual(panel.bl_description, tip)
            lay = StubLayout()
            panel.draw_header(types.SimpleNamespace(layout=lay), bpy.context)
            first = next(c for c in lay.calls if c[0] in ("label", "operator"))
            self.assertEqual(first[0], "operator", key)
            self.assertEqual(first[1][0], f"wm.zk_tool_tip_{key}")
            rna = getattr(bpy.ops.wm, f"zk_tool_tip_{key}").get_rna_type()
            self.assertEqual(rna.name, "")                       # no header line above the tip
            self.assertEqual(rna.description, tip)               # the tooltip's only line (no "undocumented")
        self.assertIn("without walls", self.core.TOOLTIPS["broom"])
        self.assertTrue(self.core.TOOLTIPS["the_pass"].startswith("A quick push to save"))

    # --- preferences ------------------------------------------------------
    def test_preferences(self):
        ap = self.zk.ZK_AP_preferences
        self.assertEqual(ap.bl_rna.properties["show_the_pass"].name, "Enable The Pass (Quick Save)")
        for k in ("cleaver_cut_renders", "cleaver_def_axes", "cleaver_def_snap", "cleaver_def_story_height",
                  "cleaver_def_show_planes", "cleaver_def_opacity", "cleaver_def_shy"):
            self.assertIn(k, ap.bl_rna.properties.keys())
            self.assertIn(k, self.zk.KEPT_PREFS)
        self.assertAlmostEqual(ap.bl_rna.properties["cleaver_def_opacity"].default, 0.001)
        fake = types.SimpleNamespace(**{k: ap.bl_rna.properties[k].default for k in self.zk.KEPT_PREFS
                                        if k not in ("cleaver_def_axes",)},
                                     cleaver_def_axes=(True, True, True), model_monkey=types.SimpleNamespace(
                                         draw=lambda box: None))
        lay = StubLayout()
        ap.draw(types.SimpleNamespace(layout=lay, **vars(fake)), bpy.context)
        t = texts(lay)
        self.assertIn("Model Monkey", t)
        self.assertIn("The Cleaver", t)
        self.assertLess(t.index("Model Monkey"), t.index("The Cleaver"))
        props = [a[1] for n, a, k in lay.calls if n == "prop"]
        self.assertIn("cleaver_cut_renders", props)
        ops = [a[0] for n, a, k in lay.calls if n == "operator"]
        self.assertIn("wm.zk_cleaver_apply_defaults", ops)
        # vectors are kept in preferences.json as lists
        self.assertEqual(self.zk._plain(bpy.context.scene.ziggys_kitchen.cleaver.axes), [True, True, True])

    # --- The Cleaver ------------------------------------------------------
    def test_cleaver_panel(self):
        s = bpy.context.scene.ziggys_kitchen.cleaver
        lay = StubLayout()
        self.c.draw(lay, bpy.context)
        props = [(a[1], k) for n, a, k in lay.calls if n == "prop"]
        names = [p for p, _k in props]
        self.assertNotIn("cut_renders", names)          # preferences only
        i = names.index("snap")
        self.assertEqual(names[i + 1], "storey_height")  # same row
        self.assertEqual(props[i][1].get("text"), "Snap Z to Stories")
        self.assertEqual(props[i + 1][1].get("text"), "")
        rna = s.bl_rna.properties
        self.assertEqual(rna["snap"].name, "Snap Z to Stories")
        self.assertEqual(rna["storey_height"].name, "Story Height")
        for p in rna:
            self.assertNotIn("storey", (p.name + p.description).lower())

    def test_cleaver_info(self):
        panel = next(p for p in self.core.tool_panels if p.zk_title == "The Cleaver")
        self.assertEqual(panel.bl_label, "")
        lay = StubLayout()
        panel.draw_header(types.SimpleNamespace(layout=lay), bpy.context)
        ops = [a[0] for n, a, k in lay.calls if n == "operator"]
        self.assertEqual(ops, ["wm.zk_tool_tip_cleaver", "object.zk_cleaver_info"])
        self.assertEqual(self.c.ZK_OT_cleaver_info.description(bpy.context, None),
                         "Adds to system load. May cause lag with Material Preview on.")

    def test_cleaver_defaults(self):
        s = bpy.context.scene.ziggys_kitchen.cleaver
        prefs = types.SimpleNamespace(cleaver_def_axes=(True, False, True), cleaver_def_snap=True,
                                      cleaver_def_story_height=4.0, cleaver_def_show_planes=False,
                                      cleaver_def_opacity=0.25, cleaver_def_shy=True, cleaver_cut_renders=False)
        old = self.c._prefs
        try:
            self.c._prefs = lambda: prefs
            # a saved file keeps its own values
            s["defaults_checked"] = False
            s["snap"] = False
            self.c.defaults_once()
            if bpy.data.filepath or bpy.data.is_dirty:
                self.assertFalse(s.snap)
            else:
                self.assertTrue(s.snap)                   # a new file takes the defaults
            self.assertTrue(s.defaults_checked)
            # Apply to This File
            self.assertTrue(self.c.apply_defaults(s, prefs))
            self.assertEqual(tuple(s.axes), (True, False, True))
            self.assertTrue(s.snap)
            self.assertAlmostEqual(s.storey_height, 4.0)
            self.assertFalse(s.show_planes)
            self.assertAlmostEqual(s.plane_opacity, 0.25)
            self.assertTrue(s.auto_fold)
        finally:
            self.c._prefs = old
            s["axes"] = [True, True, True]
            s["snap"] = False
            s["storey_height"] = 3.33
            s["show_planes"] = True
            s["plane_opacity"] = 0.001
            s["auto_fold"] = False

    def test_cut_renders_preference(self):
        old = self.c._prefs
        try:
            self.c._prefs = lambda: types.SimpleNamespace(cleaver_cut_renders=True)
            self.assertTrue(self.c.cut_renders())
            self.c._state["dirty"] = False
            self.assertTrue(self.c.cut_renders())
            self.assertFalse(self.c._state["dirty"])       # unchanged: no new material walk
            self.c._prefs = lambda: types.SimpleNamespace(cleaver_cut_renders=False)
            self.assertFalse(self.c.cut_renders())
        finally:
            self.c._prefs = old
            self.c._state["cut_renders"] = False

    # --- Sieve ------------------------------------------------------------
    def _sieve_draw(self, built):
        old = self.sieve.collision_objects
        self.sieve.collision_objects = (lambda scene: [{}]) if built else (lambda scene: [])
        try:
            lay = StubLayout()
            self.sieve.draw(lay, bpy.context)
        finally:
            self.sieve.collision_objects = old
        return lay

    def test_sieve_labels_and_hint(self):
        s = bpy.context.scene.ziggys_kitchen.sieve
        s.missing.clear()
        s.report_ready = False
        s.show_hud = True
        s.built = False
        t = texts(self._sieve_draw(False))
        self.assertIn("Show Collision Map", t)
        s.built = True
        t = texts(self._sieve_draw(True))
        self.assertIn("Rebuild Collision Map", t)
        self.assertNotIn(self.sieve.CLICK_HINT, t)        # nothing found: no hint
        item = s.missing.add()
        item.kind, item.obj_name, item.note = "known", "Part.001", "a note"
        s.show_hud = False
        lay = self._sieve_draw(True)
        t = texts(lay)
        i = t.index(self.sieve.CLICK_HINT)
        self.assertTrue(t[i + 1].startswith("Known problem parts"))   # right above the found list
        s.missing.clear()
        s.built = False

    def test_sieve_report_fold(self):
        """The fold sits on the Move Report row and folds only the report's top
        (size / hangar fits); the buttons always show (user, 2026-11-30, after 0.12.4)."""
        s = bpy.context.scene.ziggys_kitchen.sieve
        s.report_ready, s.show_hud, s.built = True, False, False
        try:
            for open_ in (True, False):
                s.report_open = open_
                lay = self._sieve_draw(False)
                self.assertNotIn("ZK_sieve_top", [a[0] for n, a, k in lay.calls if n == "panel"])   # old fold gone
                t = texts(lay)
                self.assertIn("Show Collision Map", t)                         # buttons stay
                calls = lay.calls
                i = next(j for j, c in enumerate(calls) if c[0] == "operator"
                         and c[1][0] == self.sieve.ZK_OT_sieve_report_place.bl_idname)
                fold = calls[i - 1]
                self.assertEqual((fold[0], fold[1][1]), ("prop", "report_open"))
                self.assertEqual(fold[2]["icon"], 'TRIA_DOWN' if open_ else 'TRIA_RIGHT')
                sized = any((k.get("text") or "").startswith("Collision ") and "w x" in (k.get("text") or "")
                            for n, a, k in calls)
                self.assertEqual(sized, open_)
            s.show_hud = True
            lay = self._sieve_draw(False)
            self.assertNotIn("report_open", [a[1] for n, a, k in lay.calls if n == "prop" and len(a) > 1])
        finally:
            s.report_ready, s.report_open = False, True
        self.assertEqual(self.sieve.ZK_OT_sieve_build.bl_label, "Show Collision Map")

    # --- Balance Scale ----------------------------------------------------
    def test_balance_sort_and_select_all_on_top(self):
        scene = bpy.context.scene
        made = []
        for name, sc in (("bs_b", 3.0), ("bs_a", 5.0), ("bs_c", 4.0)):
            ob = bpy.data.objects.new(name, None)
            scene.collection.objects.link(ob)
            ob.scale = (sc, sc, sc)
            made.append(ob)
        st = scene.ziggys_kitchen.balance_scale
        try:
            st.threshold, st.compare, st.selected_only = 2.5, 'ABOVE', False
            st.live = True
            st.sort_by, st.sort_reverse = 'NAME', False
            self.bs.run_filter(bpy.context)
            names = [i.obj_name for i in st.results if i.obj_name.startswith("bs_")]
            self.assertEqual(names, ["bs_a", "bs_b", "bs_c"])
            st.sort_by = 'SCALE'                        # update re-sorts
            names = [i.obj_name for i in st.results if i.obj_name.startswith("bs_")]
            self.assertEqual(names, ["bs_b", "bs_c", "bs_a"])
            st.sort_reverse = True
            names = [i.obj_name for i in st.results if i.obj_name.startswith("bs_")]
            self.assertEqual(names, ["bs_a", "bs_c", "bs_b"])
            st.results[0].selected = True
            lay = StubLayout()
            self.bs.draw(lay, bpy.context)
            calls = lay.calls
            clear = next(i for i, c in enumerate(calls) if c[0] == "operator" and c[1][0] == "object.zk_balance_clear")
            nxt = [c for c in calls[clear + 1:] if c[0] in ("operator", "label", "prop")]
            self.assertEqual(nxt[0][1][0], "object.zk_select_rows")        # select all right below Clear
            self.assertIn("selected", nxt[1][2]["text"])
            self.assertEqual(nxt[2][1][1], "sort_by")
            ops = [c[1][0] for c in calls if c[0] == "operator"]
            self.assertEqual(ops.count("object.zk_select_rows"), 1)         # not at the bottom any more
        finally:
            st.live = False
            st.results.clear()
            st.sort_by, st.sort_reverse = 'NAME', False
            for ob in made:
                bpy.data.objects.remove(ob)


if __name__ == "__main__":
    unittest.main()
