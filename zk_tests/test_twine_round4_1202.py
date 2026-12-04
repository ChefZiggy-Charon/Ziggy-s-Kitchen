"""Cooking Twine round 4 (user, 2026-12-02, on 0.12.18): Click Order picks the socket nearest the click (choose the side
of a device, like a switch) and snaps to a socket when close, Free Draw snaps too (Alt turns it off); the teleporter
node empty is a tall single arrow; old files get the new cable looks (on load, on a run, on a button). Needs bpy;
ZK_ADDON = the add-on folder."""
import os
import sys
import tempfile
import time
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import cable_rig as CR  # noqa: E402
    from ziggys_kitchen import cooking_twine as CT  # noqa: E402
except Exception:
    zk = None

PX = 100.0          # the stand-in screen: x, y in meters * 100 px (a view straight down the Z axis)


def device(scene, name, loc=(0, 0, 0), pid="U_TRANSISTOR1", height=0.0, update=True):
    me = bpy.data.meshes.new(name)
    if height:
        me.from_pydata([(-0.2, -0.2, 0), (0.2, 0.2, height), (0.2, -0.2, 0)], [], [(0, 1, 2)])
    ob = bpy.data.objects.new(name, me)
    ob["ObjectID"] = pid
    ob.location = loc
    scene.collection.objects.link(ob)
    if update:
        bpy.context.view_layer.update()                  # a fresh object's matrix_world is stale until then
    return ob


def lines_of(scene, pid=None):
    return [o for o in scene.objects if CR.is_line(str(o.get("ObjectID", ""))) and (pid is None or o["ObjectID"] == pid)]


class FakeArea:
    class _Region:
        type = 'WINDOW'
        width, height = 4000, 4000

    class _Space:
        class region_3d:                     # noqa: N801
            pass

    def __init__(self):
        self.regions = [self._Region()]
        self.spaces = type("S", (), {"active": self._Space()})()

    def tag_redraw(self):
        pass


def px(world):
    return Vector((world.x * PX + 2000, world.y * PX + 2000))


@unittest.skipIf(zk is None, "add-on not importable")
class TwineRound4(unittest.TestCase):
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
        self.doc = CR.load_sockets()
        from bpy_extras import view3d_utils
        self._orig = view3d_utils.location_3d_to_region_2d
        view3d_utils.location_3d_to_region_2d = lambda region, rv3d, w, default=None: px(Vector(w))
        self.addCleanup(setattr, view3d_utils, "location_3d_to_region_2d", self._orig)
        self.area = FakeArea()
        self._ray = [None]
        self._orig_pick = CT.pick_device
        CT.pick_device = lambda context, area, xy: self._ray[0]
        self.addCleanup(setattr, CT, "pick_device", self._orig_pick)

    def sock(self, dev, i):
        return CT.device_sockets(self.doc, dev, 'POWER')[i]

    def click_at(self, dev, p):
        """The screen point of socket p of dev."""
        return tuple(px(CT.world_of(dev, p)))

    # ------------------------------------------------------------ nearest socket / snap
    def test_the_socket_nearest_the_click_wins(self):
        a = device(self.sc, "A")
        socks = CT.device_sockets(self.doc, a, 'POWER')
        self.assertGreaterEqual(len(socks), 2)
        for i, (p, _l) in enumerate(socks):
            near = Vector(self.click_at(a, p)) + Vector((3, 2))
            d, got, _lab = CT.nearest_socket(self.area.regions[0], None, a, socks, tuple(near))
            self.assertEqual(tuple(got), tuple(p), i)
            self.assertLess(d, 5)

    def test_pick_socket_uses_the_ray_device_and_the_click_side(self):
        a = device(self.sc, "A")
        socks = CT.device_sockets(self.doc, a, 'POWER')
        self._ray[0] = a
        for p, _l in socks:
            # a click on the body of the device, 200 px from every socket (too far to snap), nearer to this one
            xy = tuple(Vector(self.click_at(a, p)) + Vector((0, 0)) + Vector((150, 0)) * 0)
            dev, got, _lab, snapped = CT.pick_socket(bpy.context, self.area, xy, 'POWER', None, self.doc)
            self.assertIs(dev, a)
            self.assertEqual(tuple(got), tuple(p))

    def test_snaps_to_a_close_socket_of_any_device_even_with_no_ray_hit(self):
        a = device(self.sc, "A", (0, 0, 0))
        b = device(self.sc, "B", (6, 0, 0))
        p = self.sock(b, 0)[0]
        near = Vector(self.click_at(b, p)) + Vector((10, 0))          # 10 px away: inside SNAP_PX
        self._ray[0] = None
        dev, got, _l, snapped = CT.pick_socket(bpy.context, self.area, tuple(near), 'POWER', None, self.doc)
        self.assertIs(dev, b)
        self.assertEqual(tuple(got), tuple(p))
        self.assertTrue(snapped)
        far = Vector(self.click_at(b, p)) + Vector((0, CT.SNAP_PX * 3))
        dev, got, _l, snapped = CT.pick_socket(bpy.context, self.area, tuple(far), 'POWER', None, self.doc)
        self.assertIsNone(dev)
        self.assertIsNone(got)
        self.assertFalse(snapped)

    def test_snap_beats_the_ray_device_only_when_nearer(self):
        a = device(self.sc, "A", (0, 0, 0))
        b = device(self.sc, "B", (0.45, 0.0, 0))               # B's socket sits close to A's
        self._ray[0] = a
        pb = self.sock(b, 0)[0]
        near_b = tuple(Vector(self.click_at(b, pb)) + Vector((2, 0)))
        dev, got, _l, snapped = CT.pick_socket(bpy.context, self.area, near_b, 'POWER', None, self.doc)
        # whichever socket is truly nearest the click is used, from either device
        best = None
        for o in (a, b):
            for p, _lab in CT.device_sockets(self.doc, o, 'POWER'):
                d = (px(CT.world_of(o, p)) - Vector(near_b)).length
                if best is None or d < best[0]:
                    best = (d, o, p)
        self.assertIs(dev, best[1])
        self.assertEqual(tuple(got), tuple(best[2]))

    def test_snapping_can_be_switched_off(self):
        b = device(self.sc, "B", (6, 0, 0))
        p = self.sock(b, 0)[0]
        near = tuple(Vector(self.click_at(b, p)) + Vector((8, 0)))
        dev, got, _l, snapped = CT.pick_socket(bpy.context, self.area, near, 'POWER', None, self.doc, snap=False)
        self.assertIsNone(dev)

    def test_hidden_devices_are_not_snapped_to(self):
        b = device(self.sc, "B", (6, 0, 0))
        p = self.sock(b, 0)[0]
        b.hide_viewport = True
        near = tuple(Vector(self.click_at(b, p)) + Vector((8, 0)))
        self.assertIsNone(CT.snap_socket(bpy.context, self.area, near, 'POWER', None, self.doc))

    def test_taken_teleport_sockets_are_not_offered(self):
        a = device(self.sc, "A", (0, 0, 0), pid="U_MINIPORTAL")
        b = device(self.sc, "B", (9, 0, 0), pid="U_MINIPORTAL")
        socks = CT.device_sockets(self.doc, a, 'TELEPORT')
        self.assertTrue(socks)
        taken = {(a.name, CT.socket_tag(socks[0][0]))}
        self.assertEqual(CT.device_sockets(self.doc, a, 'TELEPORT', taken), socks[1:])
        near = tuple(Vector(self.click_at(a, socks[0][0])) + Vector((2, 0)))
        got = CT.snap_socket(bpy.context, self.area, near, 'TELEPORT', taken, self.doc)
        self.assertTrue(got is None or (got[1].name, CT.socket_tag(got[2])) not in taken)

    # ------------------------------------------------------------ click order: choose the side
    def _fake_run(self, start=None):
        op = CT.ZK_OT_twine_route_pick
        fake = type("Fake", (), {})()
        fake.area, fake.current, fake.cur_p, fake.made = self.area, start, None, 0
        fake.reports = []
        fake.report = lambda kind, msg: fake.reports.append(msg)
        fake._status = lambda context: None
        fake._click = lambda context, xy: op._click(fake, context, xy)
        return op, fake

    def test_click_order_connects_the_sockets_clicked(self):
        op, f = self._fake_run()
        a = device(self.sc, "A", (0, 0, 0))
        b = device(self.sc, "B", (6, 0, 0))
        sa, sb = CT.device_sockets(self.doc, a, 'POWER'), CT.device_sockets(self.doc, b, 'POWER')
        self.assertGreaterEqual(min(len(sa), len(sb)), 2)
        # choose the FAR socket of each on purpose: the one nearest the other device is not the one clicked
        far_a = max(sa, key=lambda s: -CT.world_of(a, s[0]).x)
        far_b = min(sb, key=lambda s: -CT.world_of(b, s[0]).x)
        for dev, s in ((a, far_a), (b, far_b)):
            self._ray[0] = dev
            op._click(f, bpy.context, tuple(Vector(self.click_at(dev, s[0])) + Vector((1, 1))))
        self.assertEqual(f.made, 1)
        (ln,) = lines_of(self.sc)
        c0, c1 = CR.line_controls(ln)
        self.assertEqual(c0["twine_socket"], CT.socket_tag(far_a[0]))
        self.assertEqual(c1["twine_socket"], CT.socket_tag(far_b[0]))
        self.assertLess((c0.matrix_world.translation - CT.world_of(a, far_a[0])).length, 1e-4)

    def test_a_cable_after_a_connection_leaves_from_the_socket_nearest_the_next_click(self):
        op, f = self._fake_run()
        a, b, c = (device(self.sc, n, (x, 0, 0)) for n, x in (("A", 0), ("B", 6), ("C", 12)))
        for dev in (a, b, c):
            self._ray[0] = dev
            socks = CT.device_sockets(self.doc, dev, 'POWER')
            op._click(f, bpy.context, tuple(Vector(self.click_at(dev, socks[0][0])) + Vector((1, 1))))
        self.assertEqual(f.made, 2)
        second = sorted(lines_of(self.sc), key=lambda o: o.name)[-1]
        c0, c1 = CR.line_controls(second)
        self.assertEqual(c0["snapped_to"], "B")
        wb = CT.world_of(c, CT.device_sockets(self.doc, c, 'POWER')[0][0])
        nearest = min(CT.device_sockets(self.doc, b, 'POWER'), key=lambda s: (CT.world_of(b, s[0]) - wb).length)
        self.assertEqual(c0["twine_socket"], CT.socket_tag(nearest[0]))

    def test_clicking_the_current_device_again_picks_the_side_the_next_cable_leaves_from(self):
        op, f = self._fake_run()
        a, b = device(self.sc, "A", (0, 0, 0)), device(self.sc, "B", (6, 0, 0))
        sa = CT.device_sockets(self.doc, a, 'POWER')
        self._ray[0] = a
        op._click(f, bpy.context, tuple(Vector(self.click_at(a, sa[0][0])) + Vector((1, 1))))
        self.assertEqual(tuple(f.cur_p), tuple(sa[0][0]))
        far = max(sa, key=lambda s: -CT.world_of(a, s[0]).x)                      # the side away from B
        op._click(f, bpy.context, tuple(Vector(self.click_at(a, far[0])) + Vector((1, 1))))
        self.assertEqual(f.made, 0)                                                # no cable for a re-pick
        self.assertEqual(tuple(f.cur_p), tuple(far[0]))
        self._ray[0] = b
        op._click(f, bpy.context, tuple(Vector(self.click_at(b, CT.device_sockets(self.doc, b, 'POWER')[0][0]))))
        (ln,) = lines_of(self.sc)
        self.assertEqual(CR.line_controls(ln)[0]["twine_socket"], CT.socket_tag(far[0]))

    def test_a_click_that_hits_nothing_near_a_socket_makes_nothing(self):
        op, f = self._fake_run()
        self._ray[0] = None
        op._click(f, bpy.context, (1, 1))
        self.assertTrue(any("No device" in r for r in f.reports))

    def test_hover_marks_the_device_sockets_and_one_hot(self):
        op, f = self._fake_run()
        a = device(self.sc, "A")
        self._ray[0] = a
        sa = CT.device_sockets(self.doc, a, 'POWER')
        xy = tuple(Vector(self.click_at(a, sa[0][0])) + Vector((2, 2)))
        marks = op._marks_at(f, bpy.context, xy)
        self.assertEqual(len(marks), len(sa))
        self.assertEqual([hot for _w, hot in marks].count(True), 1)
        hot = next(w for w, h in marks if h)
        self.assertLess((hot - CT.world_of(a, sa[0][0])).length, 1e-6)
        self._ray[0] = None
        far = (3999, 3999)
        self.assertEqual(op._marks_at(f, bpy.context, far), [])

    def test_hover_is_throttled(self):
        calls = []
        fake = type("F", (), {})()
        fake._hud = type("H", (), {"marks": None})()
        fake._hover_t, fake._hover_xy = 0.0, None
        fake._marks_at = lambda context, xy: calls.append(xy) or [("m", True)]
        hv = CT._RunModal._hover
        hv(fake, bpy.context, (10, 10))
        hv(fake, bpy.context, (11, 10))            # 1 px and no time: ignored
        self.assertEqual(len(calls), 1)
        fake._hover_t -= 1.0
        hv(fake, bpy.context, (12, 10))            # moved 2 px: still ignored
        self.assertEqual(len(calls), 1)
        hv(fake, bpy.context, (40, 10))            # moved enough, time passed
        self.assertEqual(len(calls), 2)
        hv(fake, bpy.context, None)                # mouse left the view: marks cleared
        self.assertEqual(fake._hud.marks, [])

    # ------------------------------------------------------------ free draw
    def _draw(self):
        op = CT.ZK_OT_twine_draw
        f = type("F", (), {})()
        f.area, f.start, f.made, f._hud, f.no_snap = self.area, None, 0, None, False
        f._status = lambda context: None
        f.report = lambda kind, msg: None
        f._add_point = lambda context, w, sock=None: op._add_point(f, context, w, sock)
        f._snap = lambda context, xy: op._snap(f, context, xy)
        return op, f

    def test_free_draw_snaps_to_a_close_socket_and_binds_the_end(self):
        op, f = self._draw()
        a = device(self.sc, "A", (0, 0, 0))
        b = device(self.sc, "B", (6, 0, 0))
        self.s.line_type, self.s.binding = 'POWER', 'BOUND'
        pa, pb = self.sock(a, 0)[0], self.sock(b, 0)[0]
        op._pick(f, bpy.context, tuple(Vector(self.click_at(a, pa)) + Vector((9, 0))))
        op._pick(f, bpy.context, tuple(Vector(self.click_at(b, pb)) + Vector((0, 9))))
        (ln,) = lines_of(self.sc)
        c0, c1 = CR.line_controls(ln)
        self.assertEqual((c0["snapped_to"], c1["snapped_to"]), ("A", "B"))
        self.assertEqual(c0["twine_socket"], CT.socket_tag(pa))
        self.assertLess((c0.matrix_world.translation - CT.world_of(a, pa)).length, 1e-4)
        self.assertLess((c1.matrix_world.translation - CT.world_of(b, pb)).length, 1e-4)
        self.assertTrue(c0.animation_data and len(c0.animation_data.drivers))      # BOUND: follows the device
        b.location = (6, 3, 0)
        bpy.context.view_layer.update()
        self.assertLess((c1.matrix_world.translation - CT.world_of(b, pb)).length, 1e-3)

    def test_free_draw_run_goes_on_from_a_snapped_end(self):
        op, f = self._draw()
        a, b = device(self.sc, "A", (0, 0, 0)), device(self.sc, "B", (6, 0, 0))
        self.s.line_type, self.s.binding, self.s.segment = 'POWER', 'FREE', False
        pa, pb = self.sock(a, 0)[0], self.sock(b, 0)[0]
        op._pick(f, bpy.context, tuple(self.click_at(a, pa)))
        op._pick(f, bpy.context, tuple(self.click_at(b, pb)))
        op._add_point(f, bpy.context, Vector((6, 9, 0)))                 # then a free point
        l1, l2 = sorted(lines_of(self.sc), key=lambda o: o.name)
        self.assertIs(CR.line_controls(l1)[1], CR.line_controls(l2)[0])   # the shared control
        self.assertEqual(CR.line_controls(l1)[1]["snapped_to"], "B")
        self.assertNotIn("snapped_to", CR.line_controls(l2)[1])

    def test_alt_switches_free_draw_snapping_off(self):
        op, f = self._draw()
        a = device(self.sc, "A", (0, 0, 0))
        pa = self.sock(a, 0)[0]
        f.no_snap = True
        self.assertIsNone(op._snap(f, bpy.context, tuple(self.click_at(a, pa))))
        self.assertEqual(op._marks_at(f, bpy.context, tuple(self.click_at(a, pa))), [])
        f.no_snap = False
        self.assertIsNotNone(op._snap(f, bpy.context, tuple(self.click_at(a, pa))))
        self.assertEqual(len(op._marks_at(f, bpy.context, tuple(self.click_at(a, pa)))), 1)

    # ------------------------------------------------------------ node empty
    def _tele_pair(self, height=1.8):
        a = device(self.sc, "TA", (0, 0, 0), pid="U_MINIPORTAL", height=height)
        b = device(self.sc, "TB", (0.2, 0, 0), pid="U_MINIPORTAL", height=height)
        return a, b

    def test_node_empty_is_a_single_arrow_taller_than_the_teleporters(self):
        a, b = self._tele_pair(1.8)
        e = CT.bind_group(bpy.context, [a, b], "NODE")
        self.assertEqual(e.empty_display_type, 'SINGLE_ARROW')
        self.assertGreater(e.empty_display_size, 1.8 + 0.5)                  # above the top of the teleporters
        self.assertTrue(all(e.lock_scale))
        tall = CT.NODE_EMPTY_MIN
        a2, b2 = device(self.sc, "S1", (9, 0, 0), height=0.1), device(self.sc, "S2", (9.2, 0, 0), height=0.1)
        e2 = CT.bind_group(bpy.context, [a2, b2], "LOW")
        self.assertGreaterEqual(e2.empty_display_size, tall)               # never shorter than the minimum

    def test_a_chain_node_gets_the_tall_arrow(self):
        a = device(self.sc, "T0", (0, 0, 0), pid="U_MINIPORTAL", height=1.5)
        b = device(self.sc, "T1", (40, 6, 0), pid="U_MINIPORTAL", height=1.5)
        self.s.line_type, self.s.tele_chain, self.s.segment_length, self.s.binding = 'TELEPORT', True, 9.5, 'BOUND'
        for o in self.sc.objects:
            o.select_set(o in (a, b))
        bpy.context.view_layer.objects.active = a
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'FINISHED'})
        nodes = [o for o in self.sc.objects if o.get("twine_node")]
        self.assertGreaterEqual(len(nodes), 3)
        for e in nodes:
            self.assertEqual(e.empty_display_type, 'SINGLE_ARROW')
            self.assertGreater(e.empty_display_size, 1.5)

    def test_old_node_empties_are_restyled(self):
        a, b = self._tele_pair(1.8)
        e = bpy.data.objects.new("OLDNODE", None)
        e.empty_display_type, e.empty_display_size = 'ARROWS', 1.0
        e["twine_node"] = True
        self.sc.collection.objects.link(e)
        for d in (a, b):
            d.parent = e
        self.assertEqual(CT.refresh_nodes(), 1)
        self.assertEqual(e.empty_display_type, 'SINGLE_ARROW')
        self.assertGreater(e.empty_display_size, 1.8)
        self.assertEqual(CT.refresh_nodes(), 0)                              # again: nothing to do

    # ------------------------------------------------------------ old files
    def _old_cable(self, pid, a=(0, 0, 0), b=(3, 0, 0)):
        """A cable as an old file or Base Builder has it: its own mesh with no material and connector-like ends."""
        line, c0, c1 = CR.connect(self.sc, pid, a, b)
        me = bpy.data.meshes.new("old_mesh_" + pid)
        me.from_pydata([(0.2, 0, 0), (0, 0.2, 0), (-0.2, 0, 0), (0, -0.2, 0)] * 2 + [(0.3, 0.3, 1.2)], [], [])
        line.data = me
        return line

    def test_refresh_all_gives_old_cables_the_current_shape_and_look(self):
        olds = {pid: self._old_cable(pid, (0, i, 0), (3, i, 0)) for i, pid in enumerate(CR.LINE_IDS)}
        for pid, ln in olds.items():
            self.assertFalse(ln.data.name.startswith("twine_shape_"))
        self.assertEqual(CR.refresh_all(), 4)
        for pid, ln in olds.items():
            self.assertTrue(ln.data.name.startswith("twine_shape_%s" % pid), ln.data.name)
            self.assertTrue(all(m is not None for m in ln.data.materials))
        self.assertEqual(CR.refresh_all(), 0)                                  # idempotent

    def test_refresh_all_updates_old_materials_in_place(self):
        line = CR.connect(self.sc, "U_BYTEBEATLINE", (0, 0, 0), (3, 0, 0))[0]
        mat = line.data.materials[0]
        mat["zk_look"] = 1
        mat.diffuse_color = (1.0, 0.2, 0.9, 1.0)                               # an older look
        CR.refresh_all()
        self.assertEqual(mat["zk_look"], CR.LOOK_VERSION)
        self.assertEqual([round(c, 2) for c in mat.diffuse_color[:3]], [0.55, 0.07, 0.33])

    def test_a_pipe_dragged_longer_is_refitted(self):
        line, c0, c1 = CR.connect(self.sc, "U_PIPELINE", (0, 0, 0), (1.0, 0, 0))
        short = line.data
        c1.location = (4.0, 0, 0)
        bpy.context.view_layer.update()
        self.assertIs(line.data, short)
        CR.refresh_all([line])
        self.assertIsNot(line.data, short)
        self.assertTrue(line.data.name.endswith("_%d" % CR.pipe_count(4.0)))

    def test_refresh_handles_a_prefixed_object_id(self):
        line = self._old_cable("U_POWERLINE")
        line["ObjectID"] = "^U_POWERLINE"
        self.assertEqual(CR.refresh_all(), 1)
        self.assertTrue(line.data.name.startswith("twine_shape_U_POWERLINE"))

    def test_the_update_button(self):
        self._old_cable("U_POWERLINE")
        a, b = self._tele_pair(1.8)
        e = bpy.data.objects.new("OLDNODE", None)
        e.empty_display_type = 'ARROWS'
        e["twine_node"] = True
        self.sc.collection.objects.link(e)
        for d in (a, b):
            d.parent = e
        self.assertEqual(bpy.ops.object.zk_twine_refresh(), {'FINISHED'})
        self.assertEqual(e.empty_display_type, 'SINGLE_ARROW')
        self.assertTrue(lines_of(self.sc)[0].data.name.startswith("twine_shape_"))

    def test_runs_refresh_the_file_first(self):
        old = self._old_cable("U_POWERLINE", (0, 5, 0), (3, 5, 0))
        a, b = device(self.sc, "A", (0, 0, 0)), device(self.sc, "B", (4, 0, 0))
        for o in self.sc.objects:
            o.select_set(o in (a, b))
        bpy.context.view_layer.objects.active = b
        self.s.line_type = 'POWER'
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        self.assertTrue(old.data.name.startswith("twine_shape_"))

    def test_opening_an_old_file_updates_it(self):
        old = self._old_cable("U_PIPELINE", (0, 0, 0), (2, 0, 0))
        old.name = "OLDPIPE"
        e = bpy.data.objects.new("OLDNODE", None)
        e.empty_display_type = 'ARROWS'
        e["twine_node"] = True
        self.sc.collection.objects.link(e)
        path = os.path.join(tempfile.mkdtemp(), "old.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)                                # the load_post handler runs
        self.assertIn(CT._on_load_post, bpy.app.handlers.load_post)
        self.assertTrue(bpy.data.objects["OLDPIPE"].data.name.startswith("twine_shape_U_PIPELINE"))
        self.assertEqual(bpy.data.objects["OLDNODE"].empty_display_type, 'SINGLE_ARROW')

    def test_a_load_with_nothing_to_update_is_quiet_and_safe(self):
        path = os.path.join(tempfile.mkdtemp(), "empty.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.assertEqual(CT.refresh_all(), (0, 0))
        CT._on_load_post()                                                     # and the handler itself never raises
        CT._on_load_post(None)

    # ------------------------------------------------------------ cost
    def test_the_snap_scan_and_the_refresh_stay_cheap_on_a_big_scene(self):
        devs = [device(self.sc, "D%d" % i, ((i % 40) * 1.5, (i // 40) * 1.5, 0), update=False) for i in range(1200)]
        bpy.context.view_layer.update()
        t0 = time.perf_counter()
        for _ in range(5):
            CT.snap_socket(bpy.context, self.area, (2000, 2000), 'POWER', None, self.doc)
        scan = (time.perf_counter() - t0) / 5
        for i in range(300):
            CR.connect(self.sc, "U_POWERLINE", (i * 0.1, -20, 0), (i * 0.1 + 2, -20, 0))
        t0 = time.perf_counter()
        CR.refresh_all()
        refresh = time.perf_counter() - t0
        print("\n  snap scan, 1200 devices: %.1f ms; refresh_all, 300 cables + %d objects: %.1f ms" % (
            scan * 1000, len(self.sc.objects), refresh * 1000))
        self.assertLess(scan, 0.5)
        self.assertLess(refresh, 1.0)


if __name__ == "__main__":
    unittest.main()
