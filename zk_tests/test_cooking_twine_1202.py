"""Cooking Twine tool (P3, 2026-12-02): cooking_twine.py, the panel and its four operators.
- registered: last in the tool order, tooltip, operators, settings; nothing registered in the background
- Connect Selected picks the nearest free sockets and tags them; a second connect uses the next ones
- binding BOUND (drivers, no script): the control follows the device through move, turn, scale and a parent;
  LIGHT (parent) follows; FREE does not; the cable body follows its controls in every mode
- Route Power chains selected devices nearest-first; Subdivide and Disconnect work on cables and on controls
Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen)."""
import math
import os
import sys
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402
from mathutils import Euler, Matrix, Vector  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import cable_rig as CR  # noqa: E402
    from ziggys_kitchen import cooking_twine as CT  # noqa: E402
except Exception:
    zk = None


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


@unittest.skipIf(zk is None, "add-on not importable")
class CookingTwine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        zk.register()

    @classmethod
    def tearDownClass(cls):
        zk.unregister()

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        zk.register() if not hasattr(bpy.types.Scene, "ziggys_kitchen") else None
        self.sc = bpy.context.scene
        self.s = CT.settings_of(bpy.context)
        self.doc = CR.load_sockets()
        self.assertIsNotNone(self.doc)

    def world(self, ob, p):
        return ob.matrix_world @ Vector(p)

    # ---------------------------------------------------------------- registration
    def test_registered_last_with_tooltip(self):
        keys = list(zk.core.TOOLS)
        self.assertEqual(keys[-2:], ["cooking_twine", "fondant"])  # Fondant joined after Cooking Twine
        self.assertIn("cooking_twine", zk.core.TOOLTIPS)
        self.assertEqual(CT.TITLE, "Cooking Twine")
        for op in ("zk_twine_connect", "zk_twine_route", "zk_twine_subdivide", "zk_twine_disconnect"):
            self.assertTrue(hasattr(bpy.ops.object, op), op)
        self.assertTrue(hasattr(bpy.ops.view3d, "zk_twine_route_pick"))
        for cls in CT.classes:
            if cls.bl_idname == "view3d.zk_twine_snap_offer":
                continue                                             # a pure on / off switch: no data, no undo
            self.assertIn('UNDO', cls.bl_options)                    # one undo step each
        self.assertEqual(self.s.binding, 'BOUND')

    def test_registers_nothing_in_the_background(self):
        import inspect
        src = inspect.getsource(CT)
        body = src.split('"""', 2)[2]                                   # the docstring may mention them
        import re
        for word in ("timers.", "keymap", "depsgraph_update", "save_pre", "undo_post", "frame_change"):
            self.assertNotIn(word, body, word)
        # the one app handler is the load_post that updates old files (round 4)
        self.assertEqual(set(re.findall(r"handlers[.](\w+)", body)), {"persistent", "load_post"})
        # the banner's draw handler is added when a click modal starts and removed when it ends: added once, removed
        # in stop(), and only the Hud classes touch it
        self.assertEqual(body.count("draw_handler_add"), 2)       # Hud + ChainHud's ghosts
        self.assertEqual(body.count("draw_handler_remove"), 2)
        names = ("depsgraph_update_post", "depsgraph_update_pre", "load_post", "save_pre", "undo_post", "redo_post",
                 "frame_change_post")
        count = lambda: {n: len(getattr(bpy.app.handlers, n)) for n in names}      # noqa: E731
        with_it = count()
        timers = bpy.app.timers.is_registered
        CT.unregister()
        try:
            without = count()
            # the one handler the tool registers: a load_post that brings old files up to date (round 4)
            self.assertEqual(with_it["load_post"], without["load_post"] + 1)
            self.assertEqual({k: v for k, v in with_it.items() if k != "load_post"},
                             {k: v for k, v in without.items() if k != "load_post"})
        finally:
            CT.register()
        self.assertIn(CT._on_load_post, bpy.app.handlers.load_post)
        self.assertTrue(hasattr(CT._on_load_post, "_bpy_persistent"))
        self.assertFalse(any(timers(getattr(CT, n)) for n in dir(CT) if callable(getattr(CT, n))))

    # ---------------------------------------------------------------- connect
    def test_connect_uses_the_nearest_sockets_even_when_taken(self):
        a = device(self.sc, "TA", (0, 0, 0))
        b = device(self.sc, "TB", (4, 0, 0))
        pick(self.sc, a, b)
        for _ in range(2):                         # a socket takes any number of cables
            self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        lines = [o for o in self.sc.objects if CR.is_line(str(o.get("ObjectID", "")))]
        self.assertEqual(len(lines), 2)
        for ln in lines:
            s0, e0 = CR.line_controls(ln)
            # transistor sockets A (-0.354) and B (+0.354) on x: the nearest pair is B of TA and A of TB
            self.assertLess((s0.matrix_world.translation - self.world(a, (0.354171, 0.144809, 0.0))).length, 1e-4)
            self.assertLess((e0.matrix_world.translation - self.world(b, (-0.354171, 0.144809, 0.0))).length, 1e-4)
            self.assertEqual(s0["snapped_to"], "TA")
            self.assertEqual(e0["snapped_to"], "TB")
            self.assertEqual(ln["ObjectID"], "U_POWERLINE")

    def test_connect_needs_exactly_two_devices(self):
        a = device(self.sc, "TA")
        pick(self.sc, a)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'CANCELLED'})

    def test_part_without_sockets_is_refused(self):
        a = device(self.sc, "TA")
        w = device(self.sc, "W", (3, 0, 0), pid="F_WALL")
        pick(self.sc, a, w)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'CANCELLED'})

    def test_many_cables_get_unique_names_without_rescanning(self):
        a = device(self.sc, "TA")
        b = device(self.sc, "TB", (4, 0, 0))
        for _ in range(40):
            CT.make_cable(bpy.context, 'POWER', 'FREE', a, Vector((0.354171, 0.144809, 0.0)), b,
                          Vector((-0.354171, 0.144809, 0.0)))
        names = [o.name for o in self.sc.objects]
        self.assertEqual(len(names), len(set(names)))
        hint = CR._NAME_HINT.get("U_POWERLINE", 0)
        self.assertGreaterEqual(hint, 39)                                   # the next probe starts here, not at 1
        self.assertLessEqual(hint, 80)                                      # (Blender's own copy names take a few)
        self.assertEqual(CR._free_name("brand_new"), "brand_new")

    # ---------------------------------------------------------------- binding
    def _bound(self, mode):
        self.s.binding = mode
        parent = bpy.data.objects.new("Rig", None)
        self.sc.collection.objects.link(parent)
        a = device(self.sc, "TA", (0, 0, 0))
        b = device(self.sc, "TB", (4, 0, 0))
        pick(self.sc, a, b)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        line = next(o for o in self.sc.objects if CR.is_line(str(o.get("ObjectID", ""))))
        return parent, a, b, line

    def _check_follow(self, a, b, line, expect_follow=True):
        bpy.context.view_layer.update()
        s, e = CR.line_controls(line)
        wa = self.world(a, (0.354171, 0.144809, 0.0))
        wb = self.world(b, (-0.354171, 0.144809, 0.0))
        err_s = (s.matrix_world.translation - wa).length
        err_e = (e.matrix_world.translation - wb).length
        if expect_follow:
            self.assertLess(err_s, 1e-3)
            self.assertLess(err_e, 1e-3)
            # the cable body follows its controls
            pos, up, at = CR.exporter_vectors(line)
            self.assertLess((line.matrix_world.translation - s.matrix_world.translation).length, 1e-4)
            self.assertAlmostEqual(CR.line_length(line), (wb - wa).length, 3)
        else:
            self.assertGreater(err_s + err_e, 1e-2)

    def test_bound_follows_move_turn_scale_and_parent(self):
        parent, a, b, line = self._bound('BOUND')
        s, e = CR.line_controls(line)
        self.assertEqual(len(s.animation_data.drivers), 3)
        self.assertEqual(len(line.animation_data.drivers), 1)                 # still one driver on the cable
        for d in s.animation_data.drivers:
            self.assertNotIn("__", d.driver.expression)
            self.assertEqual(d.driver.type, 'SCRIPTED')
        self._check_follow(a, b, line)
        a.location = (1.0, -2.0, 0.5)
        self._check_follow(a, b, line)
        a.rotation_euler = Euler((0.3, -0.7, 1.9), 'XYZ')
        self._check_follow(a, b, line)
        b.scale = (1.5, 0.8, 1.2)
        b.rotation_euler = (0.2, 0.4, -2.5)
        self._check_follow(a, b, line)
        parent.location = (5, 3, 1)
        parent.rotation_euler = (0.5, 0.1, 0.9)
        parent.scale = (2, 2, 2)
        a.parent = parent
        b.parent = parent
        self._check_follow(a, b, line)

    def test_light_follows_through_the_parent(self):
        _p, a, b, line = self._bound('LIGHT')
        s, e = CR.line_controls(line)
        self.assertIs(s.parent, a)
        self.assertIs(e.parent, b)
        self.assertIsNone(s.animation_data and s.animation_data.drivers and len(s.animation_data.drivers) or None)
        self._check_follow(a, b, line)
        a.location = (1.0, -2.0, 0.5)
        a.rotation_euler = (0.3, -0.7, 1.9)
        b.scale = (1.5, 0.8, 1.2)
        self._check_follow(a, b, line)

    def test_free_stays_put(self):
        _p, a, b, line = self._bound('FREE')
        s, e = CR.line_controls(line)
        self.assertIsNone(s.parent)
        self.assertEqual(s["snapped_to"], "TA")                                  # remembered like plain Base Builder
        self._check_follow(a, b, line)
        a.location = (1.0, -2.0, 0.5)
        self._check_follow(a, b, line, expect_follow=False)

    # ---------------------------------------------------------------- route, subdivide, disconnect
    def test_route_power_chains_nearest_first(self):
        devs = [device(self.sc, "D%d" % i, (i * 3.0, 0, 0)) for i in range(4)]
        pick(self.sc, *devs[::-1])                              # active = D0
        bpy.context.view_layer.objects.active = devs[0]
        self.assertEqual(bpy.ops.object.zk_twine_route(), {'FINISHED'})
        lines = [o for o in self.sc.objects if CR.is_line(str(o.get("ObjectID", "")))]
        self.assertEqual(len(lines), 3)
        links = set()
        for ln in lines:
            s, e = CR.line_controls(ln)
            links.add(frozenset((s["snapped_to"], e["snapped_to"])))
        self.assertEqual(links, {frozenset(("D0", "D1")), frozenset(("D1", "D2")), frozenset(("D2", "D3"))})

    def test_route_power_ties_are_broken_by_name_and_reported(self):
        src = device(self.sc, "SRC", (0, 0, 0))
        left = device(self.sc, "LEFT", (-3, 0, 0))
        right = device(self.sc, "RIGHT", (3, 0, 0))
        pick(self.sc, left, right, src)                          # active = SRC
        self.assertEqual(bpy.ops.object.zk_twine_route(), {'FINISHED'})
        first = [o for o in self.sc.objects if CR.is_line(str(o.get("ObjectID", "")))]
        firsts = {CR.line_controls(o)[0]["snapped_to"] + ">" + CR.line_controls(o)[1]["snapped_to"] for o in first}
        self.assertIn("SRC>LEFT", firsts)                        # LEFT < RIGHT: the same answer every time
        self.assertIn("LEFT>RIGHT", firsts)

    # ---------------------------------------------------------------- click order
    def _modal(self, devices_by_click, start=None):
        """Drive ZK_OT_twine_route_pick.modal with stubbed hits: one left press per device in the list."""
        op = CT.ZK_OT_twine_route_pick
        reports = []
        fake = type("Fake", (), {})()
        fake.area = None
        fake.current = start
        fake.cur_p = None
        fake.made = 0
        fake.report = lambda kind, msg: reports.append(msg)
        fake._status = lambda context: None
        fake._hud = None
        fake._redraw = lambda: None
        fake._end = lambda context: None
        fake._click = lambda context, xy: op._click(fake, context, xy)
        fake._finish = lambda context: op._finish(fake, context)
        fake._inside = lambda event: (5, 5)
        fake._hover = lambda context, xy: None
        queue = list(devices_by_click)

        def pick_socket(context, area, xy, kind, taken, doc, snap=True):
            dev = queue.pop(0)
            if dev is None:
                return None, None, "", False
            socks = CT.device_sockets(doc, dev, kind, taken)
            return dev, (socks[0][0] if socks else None), "", False
        orig, CT.pick_socket = CT.pick_socket, pick_socket
        self.addCleanup(setattr, CT, "pick_socket", orig)
        ev = lambda t, v: type("E", (), {"type": t, "value": v})()          # noqa: E731
        ctx = bpy.context
        fake._hud = type("H", (), {"mouse": None, "marks": []})()
        self.assertEqual(op.modal(fake, ctx, ev('MOUSEMOVE', 'NOTHING')), {'PASS_THROUGH'})
        fake._hud = None
        n = len(queue)
        for _ in range(n):
            self.assertEqual(op.modal(fake, ctx, ev('LEFTMOUSE', 'PRESS')), {'RUNNING_MODAL'})
            self.assertEqual(op.modal(fake, ctx, ev('LEFTMOUSE', 'RELEASE')), {'RUNNING_MODAL'})   # no second click
        # right-click: the press is swallowed (so the release cannot open the context menu), the release ends the run
        self.assertEqual(op.modal(fake, ctx, ev('RIGHTMOUSE', 'PRESS')), {'RUNNING_MODAL'})
        return fake, op.modal(fake, ctx, ev('RIGHTMOUSE', 'RELEASE')), reports

    def test_click_order_connects_in_the_order_clicked(self):
        d = [device(self.sc, "D%d" % i, (i * 3.0, 0, 0)) for i in range(4)]
        order = [d[2], d[0], d[3], d[1]]                     # not nearest-first on purpose
        fake, done, _r = self._modal(order)
        self.assertEqual(done, {'FINISHED'})
        self.assertEqual(fake.made, 3)
        lines = [o for o in self.sc.objects if CR.is_line(str(o.get("ObjectID", "")))]
        links = {frozenset((CR.line_controls(o)[0]["snapped_to"], CR.line_controls(o)[1]["snapped_to"])) for o in lines}
        self.assertEqual(links, {frozenset(("D2", "D0")), frozenset(("D0", "D3")), frozenset(("D3", "D1"))})
        self.assertIs(bpy.context.view_layer.objects.active, d[1])      # the last one clicked

    def test_click_order_starts_from_the_active_device_and_ignores_misses(self):
        a = device(self.sc, "A", (0, 0, 0))
        b = device(self.sc, "B", (3, 0, 0))
        w = device(self.sc, "W", (6, 0, 0), pid="F_WALL")      # no power sockets: refused, run goes on
        fake, done, reports = self._modal([None, w, a, b], start=a)    # miss, no-socket part, itself, then B
        self.assertEqual(done, {'FINISHED'})
        self.assertEqual(fake.made, 1)
        self.assertTrue(any("no power sockets" in r for r in reports))

    def test_click_order_with_no_cable_made_cancels(self):
        a = device(self.sc, "A")
        fake, done, _r = self._modal([a])
        self.assertEqual(done, {'CANCELLED'})

    def test_click_outside_the_view_passes_through(self):
        op = CT.ZK_OT_twine_route_pick
        fake = type("Fake", (), {"_inside": lambda self, e: None, "_finish": lambda self, c: {'FINISHED'}})()
        ev = type("E", (), {"type": 'LEFTMOUSE', "value": 'PRESS'})()
        self.assertEqual(op.modal(fake, bpy.context, ev), {'PASS_THROUGH'})

    def test_subdivide_and_disconnect(self):
        _p, a, b, line = self._bound('BOUND')
        pick(self.sc, line)
        n_before = len([o for o in self.sc.objects if CR.is_line(str(o.get("ObjectID", "")))])
        self.assertEqual(bpy.ops.object.zk_twine_subdivide(), {'FINISHED'})
        lines = [o for o in self.sc.objects if CR.is_line(str(o.get("ObjectID", "")))]
        self.assertEqual(len(lines), n_before + 1)
        pick(self.sc, line)
        s, e = CR.line_controls(line)
        world_s = s.matrix_world.translation.copy()
        self.assertEqual(bpy.ops.object.zk_twine_disconnect(), {'FINISHED'})
        self.assertFalse(s.animation_data and len(s.animation_data.drivers))
        self.assertNotIn("snapped_to", s)
        self.assertNotIn("twine_socket", s)
        a.location = (9, 9, 9)
        bpy.context.view_layer.update()
        self.assertLess((s.matrix_world.translation - world_s).length, 1e-4)     # stays where it was

    def test_selecting_a_control_finds_its_cable(self):
        _p, a, b, line = self._bound('FREE')
        s, _e = CR.line_controls(line)
        pick(self.sc, s)
        self.assertEqual(bpy.ops.object.zk_twine_disconnect(), {'FINISHED'})


if __name__ == "__main__":
    unittest.main()
