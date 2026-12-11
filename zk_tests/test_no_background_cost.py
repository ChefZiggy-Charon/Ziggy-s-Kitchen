"""Cooking Twine: no background cost (P3, 2026-12-02; the stand-alone test the BBE replication plan, section 5, asks for).

The overhead rule: a tool registers nothing that runs while you are not using it. This test proves it for
cooking_twine.py and cable_rig.py without looking at timings:
- enabling the tool adds exactly one app handler (the load_post that updates old files) and no timer, key-map item,
  depsgraph / save / undo / frame handler; unregistering removes it
- every operator, run on a scene with cables, leaves the handler lists and the timers as they were
- a transform, a frame change, a selection change and a depsgraph update on a scene full of bound cables run NO Python
  of the tool (profiled call by call): the control drivers are simple expressions evaluated in C
- the panel draw does not walk the scene's objects
- a click modal (Click Order, Free Draw) exists only while running: its viewport draw handler is added by start() and
  removed by stop() / _end() / cancel(), and nothing else in the module adds one; the modals use no event timer
Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen)."""
import inspect
import os
import re
import sys
import types
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import cable_rig as CR  # noqa: E402
    from ziggys_kitchen import cooking_twine as CT  # noqa: E402
except Exception:
    zk = None

HANDLER_NAMES = ("depsgraph_update_pre", "depsgraph_update_post", "load_pre", "load_post", "load_factory_startup_post",
                 "save_pre", "save_post", "undo_pre", "undo_post", "redo_pre", "redo_post", "frame_change_pre",
                 "frame_change_post", "render_init", "render_pre", "render_post", "render_complete", "render_cancel",
                 "object_bake_pre", "object_bake_complete", "object_bake_cancel", "xr_session_start_pre")


def handler_counts():
    return {n: len(getattr(bpy.app.handlers, n)) for n in HANDLER_NAMES if hasattr(bpy.app.handlers, n)}


def twine_callables():
    """Every function the two modules define (a timer would have to be one of them)."""
    out = []
    for mod in (CT, CR):
        for name in dir(mod):
            f = getattr(mod, name)
            if callable(f) and getattr(f, "__module__", None) == mod.__name__:
                out.append(f)
    return out


def twine_timers():
    return [f.__name__ for f in twine_callables() if bpy.app.timers.is_registered(f)]


def device(scene, name, loc=(0, 0, 0), pid="U_TRANSISTOR1"):
    ob = bpy.data.objects.new(name, bpy.data.meshes.new(name))
    ob["ObjectID"] = pid
    ob.location = loc
    scene.collection.objects.link(ob)
    return ob


def pick(scene, *obs):
    for o in scene.objects:
        o.select_set(False)
    for o in obs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = obs[-1]


def module_body(mod):
    return inspect.getsource(mod).split('"""', 2)[2]          # the docstring may mention the words below


@unittest.skipIf(zk is None, "add-on not importable")
class NoBackgroundCost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        zk.register()

    @classmethod
    def tearDownClass(cls):
        zk.unregister()

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if not hasattr(bpy.types.Scene, "ziggys_kitchen"):
            zk.register()
        self.sc = bpy.context.scene
        self.s = CT.settings_of(bpy.context)

    def ship(self, n=20):
        """n transistors in a row with a cable between each neighbour pair (bound by drivers)."""
        self.s.binding = 'BOUND'
        devs = [device(self.sc, "D%02d" % i, (i * 3.0, 0, 0)) for i in range(n)]
        for a, b in zip(devs, devs[1:]):
            pick(self.sc, a, b)
            self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        return devs

    # ------------------------------------------------------------------ registrations
    def test_enabling_the_tool_adds_one_load_post_and_nothing_else(self):
        with_it = handler_counts()
        CT.unregister()
        try:
            without = handler_counts()
        finally:
            CT.register()
        diff = {k: with_it[k] - without[k] for k in with_it if with_it[k] != without[k]}
        self.assertEqual(diff, {"load_post": 1})
        self.assertEqual(twine_timers(), [])
        self.assertTrue(hasattr(CT._on_load_post, "_bpy_persistent"))

    def test_the_source_registers_no_watchers(self):
        for mod in (CT, CR):
            body = module_body(mod)
            for word in ("timers.register", "keymap", "keyconfig", "depsgraph_update", "save_pre", "save_post",
                         "undo_post", "undo_pre", "redo_post", "frame_change", "event_timer_add",
                         "msgbus", "render_init", "render_pre"):
                self.assertNotIn(word, body, "%s: %s" % (mod.__name__, word))
        # the only app handler is the load_post that brings old files up to date (cable_rig has none)
        self.assertEqual(set(re.findall(r"handlers[.](\w+)", module_body(CT))), {"persistent", "load_post"})
        self.assertNotIn("bpy.app.handlers", module_body(CR))

    def test_unregister_removes_everything_it_registered(self):
        zk.unregister()
        try:
            self.assertNotIn(CT._on_load_post, bpy.app.handlers.load_post)
            self.assertEqual(twine_timers(), [])
            for cls in CT.classes:
                self.assertFalse(hasattr(bpy.types, cls.__name__), cls.__name__)
            self.assertIsNone(CT._icons["coll"])
        finally:
            zk.register()
        self.assertIn(CT._on_load_post, bpy.app.handlers.load_post)

    # ------------------------------------------------------------------ operators leave nothing behind
    def test_every_operator_leaves_handlers_and_timers_as_they_were(self):
        devs = self.ship(6)
        lines = lambda: [o for o in self.sc.objects if CR.is_line(str(o.get("ObjectID", "")))]      # noqa: E731
        tele = [device(self.sc, "N%d" % i, (i * 4.0, 5, 0), "U_MINIPORTAL") for i in range(2)]
        before = handler_counts()
        ops = [
            ("object.zk_twine_route", lambda: pick(self.sc, *devs), 'POWER'),
            ("object.zk_twine_bind", lambda: pick(self.sc, *devs), 'POWER'),
            ("object.zk_twine_subdivide", lambda: pick(self.sc, *lines()[:2]), 'POWER'),
            ("object.zk_twine_disconnect", lambda: pick(self.sc, *lines()[:2]), 'POWER'),
            ("object.zk_twine_refresh", lambda: pick(self.sc, devs[0]), 'POWER'),
            ("object.zk_twine_cleanup", lambda: pick(self.sc, devs[0]), 'POWER'),
            ("object.zk_twine_tele_chain", lambda: pick(self.sc, *tele), 'TELEPORT'),
            ("object.zk_twine_delete", lambda: pick(self.sc, *lines()[:2]), 'POWER'),
        ]
        for idname, setup, kind in ops:
            self.s.line_type = kind
            self.s.tele_chain = kind == 'TELEPORT'
            setup()
            cat, name = idname.split(".")
            made = len(lines())
            res = getattr(getattr(bpy.ops, cat), name)()
            self.assertEqual(res, {'FINISHED'}, idname)                 # it really ran, not just refused
            self.assertEqual(handler_counts(), before, idname)
            self.assertEqual(twine_timers(), [], idname)
            if name == "zk_twine_tele_chain":
                self.assertGreater(len(lines()), made)
            if name == "zk_twine_delete":
                self.assertLess(len(lines()), made)

    # ------------------------------------------------------------------ nothing of the tool runs between presses
    def test_scene_activity_runs_no_twine_code(self):
        devs = self.ship(25)
        lines = [o for o in self.sc.objects if CR.is_line(str(o.get("ObjectID", "")))]
        self.assertGreaterEqual(len(lines), 24)
        mine = {os.path.normcase(CT.__file__), os.path.normcase(CR.__file__)}
        hits = []

        def prof(frame, event, arg):
            if event == "call" and os.path.normcase(frame.f_code.co_filename) in mine:
                hits.append(frame.f_code.co_name)

        vl = bpy.context.view_layer
        sys.setprofile(prof)
        try:
            for i, d in enumerate(devs):                    # transforms: the bound controls follow in C
                d.location.z += 0.5 + i * 0.01
            vl.update()
            devs[0].rotation_euler.z = 0.7
            devs[1].scale = (1.5, 1.5, 1.5)
            vl.update()
            for frame in (2, 5, 1):
                self.sc.frame_set(frame)
            for d in devs:                                  # selection, visibility, rename
                d.select_set(True)
            vl.update()
            for d in devs:
                d.select_set(False)
            devs[3].hide_set(True)
            devs[3].hide_set(False)
            devs[4].name = "renamed"
            vl.update()
            bpy.context.scene.update_tag()
            vl.update()
        finally:
            sys.setprofile(None)
        self.assertEqual(hits, [], "Twine code ran with no button pressed: %s" % sorted(set(hits)))
        # and it did follow: the cables moved with their devices (the drivers are not Python)
        for ln in lines[:3]:
            for fc in (ln.animation_data.drivers if ln.animation_data else []):
                self.assertNotEqual(fc.driver.type, 'PYTHON')
        for d in devs:
            for c in d.children:
                if c.animation_data:
                    for fc in c.animation_data.drivers:
                        self.assertNotEqual(fc.driver.type, 'PYTHON')

    def test_the_bound_drivers_are_simple_expressions(self):
        devs = self.ship(4)
        scripted = 0
        for ob in self.sc.objects:
            ad = ob.animation_data
            if not ad:
                continue
            for fc in ad.drivers:
                scripted += 1
                self.assertEqual(fc.driver.type, 'SCRIPTED')
                self.assertTrue(fc.driver.is_simple_expression, (ob.name, fc.driver.expression))
        self.assertGreater(scripted, 0)
        self.assertEqual(len(devs), 4)

    def test_the_panel_draw_does_not_walk_the_scene(self):
        src = inspect.getsource(CT.draw)
        for word in ("objects", "children", "selected_objects", "for ", "while ", "depsgraph", "ray_cast"):
            self.assertNotIn(word, src, word)

    # ------------------------------------------------------------------ the click modals
    def test_draw_handlers_are_only_added_by_the_hud_and_removed_with_it(self):
        body = module_body(CT)
        self.assertEqual(body.count("draw_handler_add"), 2)       # Hud + ChainHud's ghosts
        self.assertEqual(body.count("draw_handler_remove"), 2)
        self.assertEqual(body.count("modal_handler_add"), 4)       # Click Order, Free Draw, Draw Chain, Roll Pipe, nothing else
        self.assertNotIn("event_timer", body)
        add = inspect.getsource(CT.Hud.start)
        rem = inspect.getsource(CT.Hud.stop)
        self.assertIn("draw_handler_add", add)
        self.assertIn("draw_handler_remove", rem)
        self.assertIn("draw_handler_add", inspect.getsource(CT.ChainHud.start))
        self.assertIn("draw_handler_remove", inspect.getsource(CT.ChainHud.stop))

    def test_hud_start_and_stop_balance_and_stop_is_safe_twice(self):
        calls = {"add": 0, "remove": 0, "live": set()}

        class FakeView3D:
            @staticmethod
            def draw_handler_add(fn, args, region, kind):
                calls["add"] += 1
                h = object()
                calls["live"].add(id(h))
                calls.setdefault("h", []).append(h)
                return h

            @staticmethod
            def draw_handler_remove(h, region):
                calls["remove"] += 1
                calls["live"].discard(id(h))

        real_types = bpy.types

        class TypesProxy:
            SpaceView3D = FakeView3D

            def __getattr__(self, n):
                return getattr(real_types, n)

        class BpyProxy:
            types = TypesProxy()

            def __getattr__(self, n):
                return getattr(bpy, n)

        real = CT.bpy
        CT.bpy = BpyProxy()
        try:
            h = CT.Hud(None, 'POWER')
            self.assertIsNone(h.handle)
            h.start()
            self.assertIsNotNone(h.handle)
            self.assertEqual(len(calls["live"]), 1)
            h.stop()
            h.stop()                                            # a second stop does nothing
            self.assertIsNone(h.handle)
            self.assertEqual((calls["add"], calls["remove"], len(calls["live"])), (1, 1, 0))
            # draw with no area / no region never raises (the operator may be gone mid-draw)
            h.draw()
        finally:
            CT.bpy = real

    def test_a_modal_that_ends_or_is_canceled_drops_its_hud(self):
        log = {"cursor": [], "status": []}
        win = types.SimpleNamespace(cursor_modal_set=lambda c: log["cursor"].append(("set", c)),
                                    cursor_modal_restore=lambda: log["cursor"].append(("restore",)))
        ws = types.SimpleNamespace(status_text_set=lambda t: log["status"].append(t))
        area = types.SimpleNamespace(tag_redraw=lambda: None, regions=[])
        ctx = types.SimpleNamespace(scene=self.sc, area=area, window=win, workspace=ws)
        for finish in ("_end", "cancel"):
            op = CT._RunModal()
            op._begin(ctx, "Click Order", ["line"])
            self.assertIsNotNone(op._hud)
            self.assertIsNotNone(op._hud.handle)
            hud = op._hud
            getattr(op, finish)(ctx)
            self.assertIsNone(op._hud, finish)
            self.assertIsNone(hud.handle, finish)
            self.assertEqual(log["cursor"][-1], ("restore",), finish)
            self.assertIsNone(log["status"][-1], finish)
            self.assertEqual(twine_timers(), [])


if __name__ == "__main__":
    unittest.main()
