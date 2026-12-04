"""Cooking Twine P4 (user, 2026-12-02): Show Sockets (every socket marked while Click Order / Free Draw run) and the
Snap Offer (BBE 18.3.5's endpoint-snap offer, run only while its panel button is on, twine_snap.py).
Overhead rule: while the Snap Offer is OFF nothing of it is registered; ON adds exactly one draw handler and one
key-map item and no timer, depsgraph handler or modal; it is OFF again after a file load and after unregister.
Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen)."""
import inspect
import os
import re
import sys
import time
import types
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Vector  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import cable_rig as CR  # noqa: E402
    from ziggys_kitchen import cooking_twine as CT  # noqa: E402
    from ziggys_kitchen import twine_snap as TS  # noqa: E402
except Exception:
    zk = None

HANDLER_NAMES = ("depsgraph_update_pre", "depsgraph_update_post", "load_pre", "load_post", "save_pre", "save_post",
                 "undo_pre", "undo_post", "redo_pre", "redo_post", "frame_change_pre", "frame_change_post")


def handler_counts():
    return {n: len(getattr(bpy.app.handlers, n)) for n in HANDLER_NAMES}


def device(scene, name, loc=(0, 0, 0), pid="U_TRANSISTOR1", update=True):
    ob = bpy.data.objects.new(name, bpy.data.meshes.new(name))
    ob["ObjectID"] = pid
    ob.location = loc
    scene.collection.objects.link(ob)
    if update:
        bpy.context.view_layer.update()
    return ob


def pick(scene, *obs):
    for o in scene.objects:
        o.select_set(False)
    for o in obs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = obs[-1]


class FakeKeys:
    """Stand-in for the add-on key config (background Blender has none): counts the items added and removed."""

    def __init__(self):
        self.items, self.removed = [], 0
        outer = self

        class Items:
            def new(self, idname, typ, value, head=False):
                it = types.SimpleNamespace(idname=idname, type=typ, value=value, head=head)
                outer.items.append(it)
                return it

            def remove(self, it):
                outer.items.remove(it)
                outer.removed += 1

        km = types.SimpleNamespace(keymap_items=Items())
        self.keymaps = types.SimpleNamespace(new=lambda name, space_type, region_type: km)
        self.addon = self


class FakeSpace:
    """Stand-in for SpaceView3D: counts draw handlers added and removed."""

    def __init__(self):
        self.live = []
        self.added = self.removed = 0

    def draw_handler_add(self, fn, args, region, kind):
        h = object()
        self.live.append(h)
        self.added += 1
        return h

    def draw_handler_remove(self, h, region):
        self.live.remove(h)
        self.removed += 1


@unittest.skipIf(zk is None, "add-on not importable")
class TwineP4(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        zk.register()

    @classmethod
    def tearDownClass(cls):
        TS.set_on(False)
        zk.unregister()

    def setUp(self):
        TS.set_on(False)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if not hasattr(bpy.types.Scene, "ziggys_kitchen"):
            zk.register()
        self.sc = bpy.context.scene
        self.s = CT.settings_of(bpy.context)
        self.doc = CR.load_sockets()
        TS.reset()
        TS._reach_cache.clear()

    def tearDown(self):
        TS.set_on(False)

    # --------------------------------------------------------------- helpers
    def free_end(self, pos=(0, 0, 0), far=(8, 0, 0), kind='POWER'):
        """A cable between two free points; returns (cable, control at pos, control at far)."""
        lines, ctrls = CT.make_cables(bpy.context, kind, 'FREE', None, Vector(pos), None, Vector(far))
        bpy.context.view_layer.update()
        return lines[0], ctrls[0], ctrls[-1]

    def ctx(self):
        """A context-like object for source() / candidate() with the real scene and selection."""
        return types.SimpleNamespace(mode='OBJECT', view_layer=bpy.context.view_layer, scene=self.sc,
                                     selected_objects=list(bpy.context.selected_objects))

    def sock_world(self, dev, i=0, kind='POWER'):
        p = CT.device_sockets(self.doc, dev, kind)[i][0]
        return CT.world_of(dev, p), p

    # --------------------------------------------------------------- Show Sockets
    def test_show_sockets_defaults_off(self):
        self.assertFalse(self.s.show_sockets)

    def test_project_points_keeps_only_what_is_on_screen(self):
        persp = np.eye(4)                                       # w = 1: x, y in -1..1 map to the region
        world = np.array([[0.0, 0.0, 0.0], [0.5, 0.5, 0.0], [5.0, 0.0, 0.0], [0.0, 0.0, 0.0]])
        pts = CT.project_points(world, persp, 200.0, 100.0)
        self.assertEqual(pts.shape, (3, 2))                     # (5, 0) is far outside; the other three are in
        self.assertTrue(np.allclose(pts[0], (100, 50)))
        self.assertTrue(np.allclose(pts[1], (150, 75)))
        behind = np.eye(4)
        behind[3, 3] = -1.0                                     # w < 0: behind the view
        self.assertEqual(len(CT.project_points(np.zeros((2, 3)), behind, 200.0, 100.0)), 0)
        self.assertIsNone(CT.project_points(np.zeros((0, 3)), persp, 200.0, 100.0))

    def test_all_socket_points_counts_visible_devices_and_skips_taken_teleport_sockets(self):
        a = device(self.sc, "A", (0, 0, 0))
        b = device(self.sc, "B", (9, 0, 0))
        n = len(CT.device_sockets(self.doc, a, 'POWER'))
        pts = CT.all_socket_points(bpy.context, 'POWER')
        self.assertEqual(pts.shape, (2 * n, 3))
        w0, _p = self.sock_world(a, 0)
        self.assertTrue(any(np.allclose(r, tuple(w0), atol=1e-5) for r in pts))
        b.hide_set(True)
        self.assertEqual(CT.all_socket_points(bpy.context, 'POWER').shape, (n, 3))
        b.hide_set(False)
        t1 = device(self.sc, "T1", (0, 6, 0), "U_MINIPORTAL")
        t2 = device(self.sc, "T2", (9, 6, 0), "U_MINIPORTAL")
        self.assertEqual(len(CT.all_socket_points(bpy.context, 'TELEPORT')), 2)
        pa, pb = CT.device_sockets(self.doc, t1, 'TELEPORT')[0][0], CT.device_sockets(self.doc, t2, 'TELEPORT')[0][0]
        CT.make_cables(bpy.context, 'TELEPORT', 'FREE', t1, pa, t2, pb)
        self.assertEqual(len(CT.all_socket_points(bpy.context, 'TELEPORT')), 0)      # a teleport socket takes one

    def test_show_sockets_is_capped(self):
        for i in range(40):
            device(self.sc, "C%02d" % i, (i * 4.0, 0, 0), update=False)
        bpy.context.view_layer.update()
        old = CT.MAX_DOTS
        CT.MAX_DOTS = 25
        try:
            self.assertEqual(len(CT.all_socket_points(bpy.context, 'POWER')), 25)
        finally:
            CT.MAX_DOTS = old

    def _modal_ctx(self):
        log = {"status": []}
        win = types.SimpleNamespace(cursor_modal_set=lambda c: None, cursor_modal_restore=lambda: None)
        ws = types.SimpleNamespace(status_text_set=lambda t: log["status"].append(t))
        area = types.SimpleNamespace(tag_redraw=lambda: None, regions=[])
        return types.SimpleNamespace(scene=self.sc, area=area, window=win, workspace=ws, view_layer=bpy.context.view_layer)

    def test_a_click_modal_marks_every_socket_only_when_asked(self):
        device(self.sc, "A", (0, 0, 0))
        device(self.sc, "B", (9, 0, 0))
        ctx = self._modal_ctx()
        for on in (False, True):
            self.s.show_sockets = on
            op = CT._RunModal()
            op._begin(ctx, "t", [])
            try:
                if on:
                    self.assertEqual(op._hud.dots.shape[1], 3)
                    self.assertGreater(len(op._hud.dots), 3)
                else:
                    self.assertIsNone(op._hud.dots)
            finally:
                op._end(ctx)
        self.assertIsNone(op._hud)

    def test_the_dots_are_drawn_as_one_batch_with_two_triangles_each(self):
        calls = []
        real = CT.dpad._fill
        CT.dpad._fill = lambda tris, colour: calls.append((len(tris), colour))
        try:
            h = CT.Hud(None, 'POWER')
            h.dots = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [900.0, 0.0, 0.0]])
            rv3d = types.SimpleNamespace(perspective_matrix=np.array([[0.01, 0, 0, 0], [0, 0.01, 0, 0], [0, 0, 0, 1],
                                                                       [0, 0, 0, 1.0]]))
            region = types.SimpleNamespace(width=400.0, height=300.0)
            h._paint_dots(region, rv3d, (1, 0, 0, 1), 1.0)
        finally:
            CT.dpad._fill = real
        self.assertEqual(len(calls), 1)                         # one batch
        self.assertEqual(calls[0][0], 2 * 6)                    # two points on screen x 6 vertices (the third is off)

    def test_a_teleport_cable_in_free_draw_refreshes_the_markers(self):
        t1 = device(self.sc, "T1", (0, 0, 0), "U_MINIPORTAL")
        t2 = device(self.sc, "T2", (9, 0, 0), "U_MINIPORTAL")
        self.s.show_sockets, self.s.line_type = True, 'TELEPORT'
        ctx = self._modal_ctx()
        op = CT.ZK_OT_twine_draw
        fake = CT._RunModal()
        fake._begin(ctx, "t", [])
        self.assertEqual(len(fake._hud.dots), 2)
        fake.start, fake.made = None, 0
        fake._status = lambda c: None
        fake.report = lambda k, m: None
        w1, p1 = self.sock_world(t1, 0, 'TELEPORT')
        w2, p2 = self.sock_world(t2, 0, 'TELEPORT')
        op._add_point(fake, bpy.context, w1, (t1, p1))
        op._add_point(fake, bpy.context, w2, (t2, p2))
        self.assertEqual(fake.made, 1)
        self.assertEqual(len(fake._hud.dots), 0)
        fake._end(ctx)

    # --------------------------------------------------------------- Snap Offer: what is offered
    def test_only_one_free_selected_end_gets_an_offer(self):
        dev = device(self.sc, "D", (0, 0, 0))
        line, a, b = self.free_end((0.0, 0.0, 0.0), (8, 0, 0))
        pick(self.sc, a)
        self.assertIsNotNone(TS.source(self.ctx()))
        pick(self.sc, a, b)
        self.assertIsNone(TS.source(self.ctx()), "two ends selected")
        pick(self.sc, line)
        self.assertIsNone(TS.source(self.ctx()), "a cable is not an end")
        pick(self.sc, dev)
        self.assertIsNone(TS.source(self.ctx()), "a device is not an end")
        pick(self.sc, a)
        a["snapped_to"] = "D"
        self.assertIsNone(TS.source(self.ctx()), "a bound end is not free")
        del a["snapped_to"]
        ctx = self.ctx()
        ctx.mode = 'EDIT_MESH'
        self.assertIsNone(TS.source(ctx), "Object Mode only")

    def test_the_nearest_socket_within_18_cm_is_offered(self):
        dev = device(self.sc, "D", (0, 0, 0))
        w, _p = self.sock_world(dev, 0)
        line, a, b = self.free_end(tuple(w + Vector((0.10, 0.05, 0.0))), (8, 8, 0))
        pick(self.sc, a)
        hit = TS.candidate(self.ctx(), fresh=True)
        self.assertIsNotNone(hit)
        self.assertIs(hit[2], dev)
        self.assertLess((hit[4] - w).length, 1e-5)
        a.location = w + Vector((0.5, 0.0, 0.0))                  # 50 cm away: too far
        bpy.context.view_layer.update()
        self.assertIsNone(TS.candidate(self.ctx(), fresh=True))

    def test_the_nearer_of_two_sockets_wins(self):
        d1 = device(self.sc, "D1", (0, 0, 0))
        w1, _ = self.sock_world(d1, 0)
        d2 = device(self.sc, "D2", tuple(w1 + Vector((0.12, 0.0, 0.0))))
        line, a, b = self.free_end(tuple(w1 + Vector((0.01, 0.0, 0.0))), (8, 8, 0))
        pick(self.sc, a)
        hit = TS.candidate(self.ctx(), fresh=True)
        self.assertIs(hit[2], d1)
        self.assertLessEqual((hit[4] - a.matrix_world.translation).length, 0.0101)
        self.assertIsNotNone(d2)

    def test_the_socket_at_the_cables_far_end_is_not_offered(self):
        dev = device(self.sc, "D", (0, 0, 0))
        w, _p = self.sock_world(dev, 0)
        line, a, b = self.free_end(tuple(w + Vector((0.05, 0.0, 0.0))), tuple(w))     # far end sits ON the socket
        pick(self.sc, a)
        hit = TS.candidate(self.ctx(), fresh=True)
        self.assertTrue(hit is None or (hit[4] - w).length > 1e-3)

    def test_hidden_devices_and_other_cable_types_are_not_offered(self):
        dev = device(self.sc, "D", (0, 0, 0))
        w, _p = self.sock_world(dev, 0)
        line, a, b = self.free_end(tuple(w + Vector((0.05, 0, 0))), (8, 8, 0))
        pick(self.sc, a)
        self.assertIsNotNone(TS.candidate(self.ctx(), fresh=True))
        dev.hide_set(True)
        self.assertIsNone(TS.candidate(self.ctx(), fresh=True))
        dev.hide_set(False)
        pick(self.sc, a)
        bpy.context.view_layer.update()
        tele = device(self.sc, "T", (20, 0, 0), "U_MINIPORTAL")
        wt, _ = self.sock_world(tele, 0, 'TELEPORT')
        a.location = wt + Vector((0.05, 0, 0))                   # a POWER end beside a teleport socket: no offer
        bpy.context.view_layer.update()
        pick(self.sc, a)
        hit = TS.candidate(self.ctx(), fresh=True)
        if hit is not None:                                      # only ever one of the miniportal's POWER sockets
            powers = [tuple(p) for p, _l in CT.device_sockets(self.doc, hit[2], 'POWER')]
            self.assertIn(tuple(hit[3]), powers)

    def test_a_taken_teleport_socket_is_not_offered(self):
        t1 = device(self.sc, "T1", (0, 0, 0), "U_MINIPORTAL")
        t2 = device(self.sc, "T2", (9, 0, 0), "U_MINIPORTAL")
        p1 = CT.device_sockets(self.doc, t1, 'TELEPORT')[0][0]
        p2 = CT.device_sockets(self.doc, t2, 'TELEPORT')[0][0]
        CT.make_cables(bpy.context, 'TELEPORT', 'FREE', t1, p1, t2, p2)
        w1 = CT.world_of(t1, p1)
        line, a, b = self.free_end(tuple(w1 + Vector((0.05, 0, 0))), (30, 30, 0), kind='TELEPORT')
        pick(self.sc, a)
        self.assertIsNone(TS.candidate(self.ctx(), fresh=True))

    # --------------------------------------------------------------- caching and throttling
    def test_the_candidate_is_cached_by_the_ends_position_and_throttled_while_it_moves(self):
        dev = device(self.sc, "D", (0, 0, 0))
        w, _p = self.sock_world(dev, 0)
        line, a, b = self.free_end(tuple(w + Vector((0.05, 0, 0))), (8, 8, 0))
        pick(self.sc, a)
        calls = []
        real = TS.find_socket
        TS.find_socket = lambda *args: (calls.append(1), real(*args))[1]
        try:
            h1 = TS.candidate(self.ctx())
            h2 = TS.candidate(self.ctx())
            self.assertEqual(len(calls), 1, "same position: no second look")
            self.assertIs(h1, h2)
            a.location += Vector((0.01, 0, 0))
            bpy.context.view_layer.update()
            self.assertIs(TS.candidate(self.ctx()), h1)               # moved, but inside the gap: the old answer
            self.assertEqual(len(calls), 1)
            self.assertTrue(TS._cache["pending"])
            TS._cache["t"] -= TS.RECOMPUTE_GAP + 0.01
            TS.candidate(self.ctx())                                  # the gap is over: a new look
            self.assertEqual(len(calls), 2)
            self.assertFalse(TS._cache["pending"])
            TS.candidate(self.ctx(), fresh=True)
            self.assertEqual(len(calls), 3, "fresh always looks")
        finally:
            TS.find_socket = real

    def test_selecting_nothing_clears_the_cache(self):
        dev = device(self.sc, "D", (0, 0, 0))
        w, _p = self.sock_world(dev, 0)
        line, a, b = self.free_end(tuple(w + Vector((0.05, 0, 0))), (8, 8, 0))
        pick(self.sc, a)
        self.assertIsNotNone(TS.candidate(self.ctx()))
        pick(self.sc, dev)
        self.assertIsNone(TS.candidate(self.ctx()))
        self.assertIsNone(TS._cache["hit"])

    def test_the_socket_lookup_only_opens_devices_that_can_be_in_reach(self):
        n = 0
        for ix in range(40):
            for iy in range(30):
                device(self.sc, "G%d_%d" % (ix, iy), (ix * 6.0, iy * 6.0, 0), update=False)
                n += 1
        bpy.context.view_layer.update()
        dev = self.sc.objects["G10_10"]
        w, _p = self.sock_world(dev, 0)
        line, a, b = self.free_end(tuple(w + Vector((0.05, 0, 0))), (300, 300, 0))
        pick(self.sc, a)
        opened = []
        real = CT.device_sockets
        CT.device_sockets = lambda *args, **kw: (opened.append(args[1].name), real(*args, **kw))[1]
        try:
            t0 = time.perf_counter()
            hit = TS.candidate(self.ctx(), fresh=True)
            dt = time.perf_counter() - t0
        finally:
            CT.device_sockets = real
        self.assertEqual(n, 1200)
        self.assertIsNotNone(hit)
        self.assertLessEqual(len(opened), 4, opened)              # a count, not a time (the rule): 1,200 devices, a few opened
        print("\nP4 bench: socket lookup on %d devices: %.1f ms, %d device(s) opened" % (n, dt * 1000, len(opened)))
        t0 = time.perf_counter()
        pts = CT.all_socket_points(bpy.context, 'POWER')
        dt2 = time.perf_counter() - t0
        t0 = time.perf_counter()
        persp = np.eye(4)
        CT.project_points(pts, persp, 4000.0, 4000.0)
        dt3 = time.perf_counter() - t0
        print("P4 bench: Show Sockets on %d devices: %d markers, gather %.1f ms, project %.2f ms" %
              (n, len(pts), dt2 * 1000, dt3 * 1000))

    # --------------------------------------------------------------- snapping
    def _snap(self, mode):
        self.s.binding = mode
        dev = device(self.sc, "D", (1.0, 2.0, 0.0))
        w, p = self.sock_world(dev, 1)
        line, a, b = self.free_end(tuple(w + Vector((0.08, 0.0, 0.02))), (8, 8, 0))
        pick(self.sc, a)
        hit = TS.candidate(self.ctx(), fresh=True)
        self.assertIsNotNone(hit)
        TS.snap_end(bpy.context, hit)
        return dev, w, p, a, b

    def _check_snap(self, mode):
        dev, w, p, a, b = self._snap(mode)
        self.assertLess((a.matrix_world.translation - w).length, 1e-5, mode)
        self.assertEqual(a["snapped_to"], "D", mode)
        self.assertEqual(a["twine_socket"], CT.socket_tag(p), mode)
        if mode == 'LIGHT':
            self.assertIs(a.parent, dev)
        if mode == 'BOUND':
            self.assertEqual(len(a.animation_data.drivers), 3)
            dev.location.x += 2.0                              # the end follows the device
            bpy.context.view_layer.update()
            self.assertLess((a.matrix_world.translation - (w + Vector((2.0, 0, 0)))).length, 1e-3)
        if mode == 'FREE':
            self.assertFalse(a.animation_data and a.animation_data.drivers)
            self.assertIsNone(a.parent)
        self.assertIsNone(TS.source(self.ctx()), "snapped: it is no longer a free end")

    def test_snap_binds_follow_device(self):
        self._check_snap('BOUND')

    def test_snap_binds_parent_light(self):
        self._check_snap('LIGHT')

    def test_snap_binds_free(self):
        self._check_snap('FREE')

    def test_the_snapped_cable_follows_the_socket(self):
        dev, w, p, a, b = self._snap('BOUND')
        line = bpy.data.objects[str(a["power_line"])]
        self.assertAlmostEqual(CR.line_length(line), (b.matrix_world.translation - w).length, places=3)

    # --------------------------------------------------------------- the click operator
    def _click_setup(self):
        dev = device(self.sc, "D", (0, 0, 0))
        w, p = self.sock_world(dev, 0)
        line, a, b = self.free_end(tuple(w + Vector((0.05, 0, 0))), (8, 8, 0))
        pick(self.sc, a)
        hit = TS.candidate(self.ctx(), fresh=True)
        region = types.SimpleNamespace(type='WINDOW', as_pointer=lambda: 7)
        ctx = types.SimpleNamespace(area=types.SimpleNamespace(type='VIEW_3D'), region=region, scene=self.sc,
                                    view_layer=bpy.context.view_layer, mode='OBJECT',
                                    selected_objects=list(bpy.context.selected_objects))
        TS._btns[7] = {"rect": (100.0, 100.0, 220.0, 125.0), "dev": "D", "tag": CT.socket_tag(p)}
        fake = types.SimpleNamespace(report=lambda kind, msg: None)
        return dev, a, hit, ctx, fake

    @staticmethod
    def ev(x, y, typ='LEFTMOUSE', value='PRESS'):
        return types.SimpleNamespace(type=typ, value=value, mouse_region_x=x, mouse_region_y=y)

    def test_a_press_on_the_button_snaps_and_is_taken(self):
        dev, a, hit, ctx, fake = self._click_setup()
        self.assertFalse(TS.ZK_OT_twine_snap_click.poll(ctx))              # the offer is not on yet
        TS._on[0] = True
        try:
            self.assertTrue(TS.ZK_OT_twine_snap_click.poll(ctx))
            res = TS.ZK_OT_twine_snap_click.invoke(fake, ctx, self.ev(150, 110))
        finally:
            TS._on[0] = False
        self.assertEqual(res, {'FINISHED'})
        self.assertEqual(a["snapped_to"], "D")

    def test_a_press_anywhere_else_passes_through_alone(self):
        dev, a, hit, ctx, fake = self._click_setup()
        for ev in (self.ev(10, 10), self.ev(150, 300), self.ev(150, 110, 'LEFTMOUSE', 'RELEASE'),
                   self.ev(150, 110, 'MOUSEMOVE', 'NOTHING')):
            res = TS.ZK_OT_twine_snap_click.invoke(fake, ctx, ev)
            self.assertEqual(res, {'PASS_THROUGH'}, "never PASS_THROUGH together with FINISHED / RUNNING_MODAL")
        self.assertFalse(a.get("snapped_to"))
        ctx.region = types.SimpleNamespace(type='WINDOW', as_pointer=lambda: 99)         # another 3D view
        TS._on[0] = True
        try:
            self.assertFalse(TS.ZK_OT_twine_snap_click.poll(ctx))          # nothing drawn in that view: not ours
        finally:
            TS._on[0] = False

    def test_an_out_of_date_offer_is_refused_not_applied(self):
        dev, a, hit, ctx, fake = self._click_setup()
        a.location += Vector((3.0, 0, 0))                                  # the end moved away since the draw
        bpy.context.view_layer.update()
        ctx.selected_objects = list(bpy.context.selected_objects)
        msgs = []
        fake.report = lambda kind, msg: msgs.append(kind)
        res = TS.ZK_OT_twine_snap_click.invoke(fake, ctx, self.ev(150, 110))
        self.assertEqual(res, {'CANCELLED'})
        self.assertEqual(msgs, [{'WARNING'}])
        self.assertFalse(a.get("snapped_to"))

    def test_the_button_stays_inside_the_region(self):
        x0, y0, x1, y1 = TS.button_rect(100.0, 200.0, 1.0, 1000.0)
        self.assertAlmostEqual(x0, 120.0)
        x0, y0, x1, y1 = TS.button_rect(990.0, 200.0, 1.0, 1000.0)       # no room on the right: flips to the left
        self.assertLess(x1, 990.0)
        self.assertGreater(x1 - x0, 100.0)

    # --------------------------------------------------------------- nothing left behind
    def _fakes(self):
        sp, keys = FakeSpace(), FakeKeys()
        real_bpy = TS.bpy

        class TypesProxy:
            SpaceView3D = sp

            def __getattr__(self, n):
                return getattr(real_bpy.types, n)

        class BpyProxy:
            types = TypesProxy()

            def __getattr__(self, n):
                return getattr(real_bpy, n)

        TS.bpy = BpyProxy()
        real_kc = TS._addon_keyconfig
        TS._addon_keyconfig = lambda: keys
        self.addCleanup(setattr, TS, "bpy", real_bpy)
        self.addCleanup(setattr, TS, "_addon_keyconfig", real_kc)
        return sp, keys

    def test_off_registers_nothing_on_adds_one_draw_handler_and_one_key_item_off_removes_them(self):
        sp, keys = self._fakes()
        before, timers = handler_counts(), []
        self.assertFalse(TS.is_on())
        self.assertEqual((sp.added, len(keys.items)), (0, 0))
        TS.set_on(True)
        TS.set_on(True)                                                   # idempotent
        self.assertTrue(TS.is_on())
        self.assertEqual((len(sp.live), len(keys.items)), (1, 1))
        it = keys.items[0]
        self.assertEqual((it.idname, it.type, it.value, it.head), ("view3d.zk_twine_snap_click", 'LEFTMOUSE', 'PRESS', True))
        self.assertEqual(handler_counts(), before, "no app handler")
        TS.set_on(False)
        TS.set_on(False)
        self.assertEqual((len(sp.live), len(keys.items), sp.added, sp.removed), (0, 0, 1, 1))
        self.assertEqual(keys.removed, 1)
        self.assertFalse(TS.is_on())
        self.assertEqual(handler_counts(), before)
        self.assertEqual([f for f in dir(TS) if callable(getattr(TS, f)) and bpy.app.timers.is_registered(getattr(TS, f))],
                         timers)

    def test_the_toggle_operator_flips_it(self):
        sp, keys = self._fakes()
        self.assertEqual(bpy.ops.view3d.zk_twine_snap_offer(), {'FINISHED'})
        self.assertTrue(TS.is_on())
        self.assertEqual(len(sp.live), 1)
        self.assertEqual(bpy.ops.view3d.zk_twine_snap_offer(), {'FINISHED'})
        self.assertFalse(TS.is_on())
        self.assertEqual((len(sp.live), len(keys.items)), (0, 0))

    def test_a_file_load_turns_it_off(self):
        sp, keys = self._fakes()
        TS.set_on(True)
        CT._on_load_post()
        self.assertFalse(TS.is_on())
        self.assertEqual((len(sp.live), len(keys.items)), (0, 0))
        self.assertTrue(hasattr(CT._on_load_post, "_bpy_persistent"))

    def test_a_real_file_open_turns_it_off(self):
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "p4_open.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        sp, keys = self._fakes()
        TS.set_on(True)
        self.assertEqual(len(sp.live), 1)
        bpy.ops.wm.open_mainfile(filepath=path)                          # fires the persistent load_post handler
        self.assertFalse(TS.is_on())
        self.assertEqual((len(sp.live), len(keys.items)), (0, 0))
        self.assertIn(CT._on_load_post, bpy.app.handlers.load_post)       # and the handler survived the open

    def test_the_offer_paints_and_records_its_button(self):
        from bpy_extras import view3d_utils
        dev = device(self.sc, "D", (0, 0, 0))
        w, _p = self.sock_world(dev, 0)
        line, a, b = self.free_end(tuple(w + Vector((0.05, 0, 0))), (8, 8, 0))
        pick(self.sc, a)
        hit = TS.candidate(self.ctx(), fresh=True)
        fills, texts = [], []
        real = (CT.dpad._fill, CT.dpad._text, view3d_utils.location_3d_to_region_2d)
        CT.dpad._fill = lambda tris, col: fills.append(len(tris))
        CT.dpad._text = lambda x, y, msg, col, size, centre=False: texts.append(msg)
        view3d_utils.location_3d_to_region_2d = lambda region, rv3d, wp, default=None: Vector((300.0, 200.0))
        try:
            ctx = types.SimpleNamespace(preferences=bpy.context.preferences)
            TS.paint(ctx, types.SimpleNamespace(width=1000.0, height=800.0), None, hit, 5)
        finally:
            CT.dpad._fill, CT.dpad._text, view3d_utils.location_3d_to_region_2d = real
        self.assertEqual(texts, ["Snap Endpoint"])
        self.assertGreaterEqual(len(fills), 5)                           # line, two rings, button, button edge
        x0, y0, x1, y1 = TS._btns[5]["rect"]
        self.assertEqual(TS._btns[5]["dev"], "D")
        self.assertTrue(x0 > 300.0 and y1 < 200.0)                         # beside the socket, below it

    def test_unregister_turns_it_off(self):
        sp, keys = self._fakes()
        TS.set_on(True)
        zk.unregister()
        try:
            self.assertFalse(TS.is_on())
            self.assertEqual((len(sp.live), len(keys.items)), (0, 0))
            for cls in TS.classes:
                self.assertFalse(hasattr(bpy.types, cls.__name__), cls.__name__)
        finally:
            zk.register()

    def test_drawing_outside_a_view_is_safe(self):
        TS.draw()                                                         # no region: returns quietly

    def test_the_source_has_no_watchers(self):
        body = inspect.getsource(TS).split('"""', 2)[2]
        for word in ("timers.register", "event_timer", "depsgraph_update", "load_post", "save_pre", "undo_post",
                     "msgbus", "modal_handler_add", "bpy.app.handlers", "frame_change"):
            self.assertNotIn(word, body, word)
        self.assertEqual(body.count("draw_handler_add"), 1)
        self.assertEqual(body.count("draw_handler_remove"), 1)
        self.assertEqual(body.count("keymap_items.new"), 1)
        self.assertEqual(body.count("keymap_items.remove"), 1)
        # the click operator never returns PASS_THROUGH together with another result
        self.assertEqual(len(re.findall(r"\{'PASS_THROUGH'[,}]", body)), len(re.findall(r"'PASS_THROUGH'", body)))

    def test_the_panel_draw_stays_free_of_scene_walks_and_shows_the_two_controls(self):
        src = inspect.getsource(CT.draw)
        self.assertIn("show_sockets", src)
        self.assertIn("twine_snap", src)
        for word in ("objects", "children", "selected_objects", "for ", "while ", "depsgraph", "ray_cast"):
            self.assertNotIn(word, src, word)

    def test_a_scene_full_of_activity_runs_no_snap_code_while_it_is_off(self):
        dev = device(self.sc, "D", (0, 0, 0))
        line, a, b = self.free_end((0.1, 0, 0), (8, 8, 0))
        mine = os.path.normcase(TS.__file__)
        hits = []

        def prof(frame, event, arg):
            if event == "call" and os.path.normcase(frame.f_code.co_filename) == mine:
                hits.append(frame.f_code.co_name)

        vl = bpy.context.view_layer
        sys.setprofile(prof)
        try:
            pick(self.sc, a)
            a.location.z += 1.0
            vl.update()
            self.sc.frame_set(3)
            pick(self.sc, dev)
            vl.update()
            self.sc.update_tag()
            vl.update()
        finally:
            sys.setprofile(None)
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
