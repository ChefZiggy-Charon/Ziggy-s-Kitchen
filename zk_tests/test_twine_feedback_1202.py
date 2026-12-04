"""Cooking Twine feedback round (user, 2026-12-02, on 0.12.15): cable colors and shapes, Segments, teleport sockets
take one cable and are never subdivided, Teleport Chain with nodes, Route <type> labels, the Click Order / Free Draw
banner and right-click ending, Free Draw. Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen)."""
import math
import os
import sys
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
    from ziggys_kitchen import dpad  # noqa: E402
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


def lines_of(scene, pid=None):
    return [o for o in scene.objects if CR.is_line(str(o.get("ObjectID", ""))) and (pid is None or o["ObjectID"] == pid)]


@unittest.skipIf(zk is None, "add-on not importable")
class TwineFeedback(unittest.TestCase):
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

    # ------------------------------------------------------------ colors and shapes
    def test_each_cable_type_has_its_own_color_and_shape(self):
        want = {"U_POWERLINE": (0.02, 0.09, 0.52), "U_PORTALLINE": (0.02, 0.40, 0.24),     # round 3: darker teleport / ByteBeat
                "U_BYTEBEATLINE": (0.55, 0.07, 0.33), "U_PIPELINE": (0.60, 0.65, 0.72)}
        meshes = {}
        for pid in want:
            line, _a, _b = CR.connect(self.sc, pid, (0, 0, 0), (3, 0, 0))
            mats = [m for m in line.data.materials if m is not None]
            self.assertEqual(len(mats), 1, pid)
            c = tuple(mats[0].diffuse_color)[:3]
            self.assertTrue(all(abs(c[i] - want[pid][i]) < 0.12 for i in range(3)), (pid, c))
            meshes[pid] = len(line.data.vertices)
        self.assertEqual(len(set(c for c in [tuple(m.diffuse_color) for m in bpy.data.materials])), 4)
        self.assertGreater(meshes["U_PIPELINE"], meshes["U_POWERLINE"])         # the pipe is a band with collars
        self.assertNotEqual(meshes["U_BYTEBEATLINE"], meshes["U_POWERLINE"])

    def test_a_copied_white_cable_gets_the_color_on_its_own_mesh(self):
        white = bpy.data.objects.new("white", bpy.data.meshes.new("white"))
        white["ObjectID"] = "U_POWERLINE"
        self.sc.collection.objects.link(white)
        a, b = CR.new_control(self.sc, "a", (0, 0, 0)), CR.new_control(self.sc, "b", (2, 0, 0))
        line = CR.make_line(self.sc, "U_POWERLINE", a, b, like=white)
        self.assertTrue(any(m is not None for m in line.data.materials))
        self.assertFalse(any(m is not None for m in white.data.materials))      # the user's cable is left alone

    # ------------------------------------------------------------ segments
    def test_segments_make_equal_pieces_no_longer_than_the_length(self):
        for n, (dist, mx) in enumerate(((10.0, 3.0), (10.0, 20.0), (9.0, 3.0))):
            a = device(self.sc, "A%d" % n, (0, n * 5, 0))
            b = device(self.sc, "B%d" % n, (dist, n * 5, 0))
            pick(self.sc, a, b)
            self.s.segment, self.s.segment_length = True, mx
            before = len(lines_of(self.sc))
            self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
            new = lines_of(self.sc)[before:]
            self.assertEqual(len(new), CR.segment_count(dist - 0.708, mx), (dist, mx))   # sockets sit 0.354 m inside
            for ln in new:
                self.assertLessEqual(CR.line_length(ln), mx + 1e-4)
            tot = sum(CR.line_length(ln) for ln in new)
            self.assertAlmostEqual(tot, dist - 0.708, places=3)
        # off: one cable whatever the length
        self.s.segment = False
        a, b = device(self.sc, "Ax", (0, 50, 0)), device(self.sc, "Bx", (12, 50, 0))
        pick(self.sc, a, b)
        before = len(lines_of(self.sc))
        bpy.ops.object.zk_twine_connect()
        self.assertEqual(len(lines_of(self.sc)) - before, 1)

    def test_segments_share_their_joining_controls_and_bind_only_the_ends(self):
        a, b = device(self.sc, "A", (0, 0, 0)), device(self.sc, "B", (11, 0, 0))
        pick(self.sc, a, b)
        self.s.segment, self.s.segment_length = True, 4.0
        bpy.ops.object.zk_twine_connect()
        lines = sorted(lines_of(self.sc), key=lambda o: o.name)
        ctrls = [CR.line_controls(ln) for ln in lines]
        for (s0, e0), (s1, e1) in zip(ctrls, ctrls[1:]):
            self.assertTrue(e0 == s1 or e1 == s0)
        bound = [c for pair in ctrls for c in pair if c.get("snapped_to")]
        self.assertEqual({c["snapped_to"] for c in bound}, {"A", "B"})
        self.assertEqual(len({c.name for c in bound}), 2)
        for ln in lines:                                    # each piece is a cable Subdivide can still cut
            self.assertIsNotNone(CR.line_controls(ln)[0])

    # ------------------------------------------------------------ teleporters
    def _minis(self, *locs):
        return [device(self.sc, "T%d" % i, loc, pid="U_MINIPORTAL") for i, loc in enumerate(locs)]

    def test_a_teleport_socket_takes_one_cable(self):
        a, b, c = self._minis((0, 0, 0), (5, 0, 0), (0, 5, 0))
        self.s.line_type = 'TELEPORT'
        pick(self.sc, a, b)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        pick(self.sc, a, b)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'CANCELLED'})          # both sockets taken
        pick(self.sc, a, c)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'CANCELLED'})          # a's socket is taken
        pick(self.sc, c, device(self.sc, "T9", (0, 9, 0), pid="U_MINIPORTAL"))
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})           # two free ones work
        # Disconnect gives the sockets back
        pick(self.sc, lines_of(self.sc, "U_PORTALLINE")[0])
        self.assertEqual(bpy.ops.object.zk_twine_disconnect(), {'FINISHED'})
        pick(self.sc, a, b)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        # power sockets on the same devices still take any number
        self.s.line_type = 'POWER'
        for _ in range(2):
            pick(self.sc, a, b)
            self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})

    def test_teleport_cables_are_not_subdivided_or_segmented(self):
        a, b = self._minis((0, 0, 0), (5, 0, 0))
        self.s.line_type, self.s.segment, self.s.segment_length = 'TELEPORT', True, 1.0
        self.s.tele_chain = True                                                  # the length rule is an option since round 2
        pick(self.sc, a, b)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'CANCELLED'})          # 5 m (less the sockets) > the 1 m limit
        self.s.segment_length = 9.5
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        self.assertEqual(len(lines_of(self.sc, "U_PORTALLINE")), 1)                # Segments never cuts a teleport cable
        pick(self.sc, lines_of(self.sc, "U_PORTALLINE")[0])
        self.assertEqual(bpy.ops.object.zk_twine_subdivide(), {'CANCELLED'})
        self.assertEqual(len(lines_of(self.sc, "U_PORTALLINE")), 1)

    def test_teleport_chain_plan_keeps_every_cable_within_the_limit(self):
        from mathutils import Matrix
        sock = Vector((0.0, 1.594, -0.889))
        for dist, mx in ((30.0, 9.5), (11.0, 9.5), (60.0, 5.0), (25.0, 20.0)):
            p0, tgt = Vector((0, 0, 1.0)), Vector((dist, 4.0, 1.0))
            nodes = CT.tele_chain_plan(p0, tgt, mx, Matrix.Identity(3), sock)
            pts = [p0] + [x for n in nodes for x in (n[2], n[3])] + [tgt]
            lens = [(pts[i + 1] - pts[i]).length for i in range(0, len(pts) - 1, 2)]
            self.assertTrue(all(l <= mx + 1e-6 for l in lens), (dist, mx, lens))
            self.assertTrue(all(l >= CT.MIN_CABLE - 1e-6 for l in lens), lens)
            for (ma, mb, entry, exit_) in nodes:
                self.assertAlmostEqual((ma.translation - mb.translation).length, CT.NODE_GAP, places=4)
                self.assertLess((ma @ sock - entry).length, 1e-4)                 # the cable meets the first teleporter's socket
                self.assertLess((mb @ sock - exit_).length, 1e-4)
        self.assertEqual(len(CT.tele_chain_plan(Vector((0, 0, 0)), Vector((8, 0, 0)), 9.5, Matrix.Identity(3), sock)), 0)
        with self.assertRaises(ValueError):
            CT.tele_chain_plan(Vector((0, 0, 0)), Vector((3.6, 0, 0)), 2.0, Matrix.Identity(3), sock)   # too close for a node

    def test_teleport_chain_operator_builds_nodes_and_cables(self):
        a, b = self._minis((0, 0, 0), (40, 6, 0))
        self.s.line_type, self.s.segment_length, self.s.binding = 'TELEPORT', 9.5, 'BOUND'
        pick(self.sc, b, a)                                                      # the active one starts
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'FINISHED'})
        nodes = [o for o in self.sc.objects if o.name.startswith("T0_NODE") and o.get("ObjectID")]   # not the node empties
        self.assertGreaterEqual(len(nodes), 4)
        self.assertEqual(len(nodes) % 2, 0)
        self.assertTrue(all(o["ObjectID"] == "U_MINIPORTAL" for o in nodes))
        lines = lines_of(self.sc, "U_PORTALLINE")
        self.assertEqual(len(lines), len(nodes) // 2 + 1)
        for ln in lines:
            self.assertLessEqual(CR.line_length(ln), 9.5 + 1e-3)
        pairs = sorted(nodes, key=lambda o: o.name)
        for i in range(0, len(pairs), 2):                                         # the two of a node, 20 cm apart
            self.assertAlmostEqual((pairs[i].matrix_world.translation - pairs[i + 1].matrix_world.translation).length,
                                   CT.NODE_GAP, places=3)
        # every teleporter socket carries exactly one cable
        use = {}
        for ln in lines:
            for c in CR.line_controls(ln):
                use[(c["snapped_to"], c["twine_socket"])] = use.get((c["snapped_to"], c["twine_socket"]), 0) + 1
        self.assertEqual(set(use.values()), {1})
        self.assertEqual(len(use), 2 * len(lines))
        # the chain's two ends are the selected teleporters
        self.assertIn("T0", {k[0] for k in use})
        self.assertIn("T1", {k[0] for k in use})
        # a second chain from the same teleporters is refused (their sockets are used)
        pick(self.sc, b, a)
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'CANCELLED'})

    def test_teleport_chain_short_run_is_one_cable(self):
        a, b = self._minis((0, 0, 0), (5, 0, 0))
        self.s.line_type, self.s.segment_length = 'TELEPORT', 9.5
        pick(self.sc, b, a)
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'FINISHED'})
        self.assertEqual(len(lines_of(self.sc, "U_PORTALLINE")), 1)
        self.assertFalse([o for o in self.sc.objects if "_NODE" in o.name])

    # ------------------------------------------------------------ route labels and kinds
    def test_route_labels_follow_the_cable_type(self):
        self.assertEqual(CT.ROUTE_LABEL["POWER"], "Route Power")
        self.assertEqual(CT.ROUTE_LABEL["BYTEBEAT"], "Route Byte Beat")
        self.assertEqual(CT.ROUTE_LABEL["PIPE"], "Route Piping")
        self.assertEqual(CT.ROUTE_LABEL["TELEPORT"], "Teleport Chain")

    def test_route_pipe_and_bytebeat_use_their_own_sockets(self):
        pipes = [device(self.sc, "P%d" % i, (i * 6.0, 0, 0), pid="U_EXTRACTOR_S") for i in range(3)]
        self.s.line_type = 'PIPE'
        pick(self.sc, *pipes)
        self.assertEqual(bpy.ops.object.zk_twine_route(), {'FINISHED'})
        self.assertEqual(len(lines_of(self.sc, "U_PIPELINE")), 2)
        self.assertEqual(len(lines_of(self.sc, "U_POWERLINE")), 0)
        beats = [device(self.sc, "B%d" % i, (i * 6.0, 20, 0), pid="BYTEBEAT") for i in range(2)]
        self.s.line_type = 'BYTEBEAT'
        pick(self.sc, *beats)
        self.assertEqual(bpy.ops.object.zk_twine_route(), {'FINISHED'})
        self.assertEqual(len(lines_of(self.sc, "U_BYTEBEATLINE")), 1)
        self.s.line_type = 'TELEPORT'
        pick(self.sc, *pipes)
        self.assertEqual(bpy.ops.object.zk_twine_route(), {'CANCELLED'})

    def test_route_uses_segments(self):
        devs = [device(self.sc, "D%d" % i, (i * 13.0, 0, 0)) for i in range(3)]
        self.s.segment, self.s.segment_length = True, 4.0
        pick(self.sc, *devs)
        bpy.ops.object.zk_twine_route()
        for ln in lines_of(self.sc):
            self.assertLessEqual(CR.line_length(ln), 4.0 + 1e-4)
        self.assertGreater(len(lines_of(self.sc)), 6)

    # ------------------------------------------------------------ banner and modal
    def test_banner_paints_text_marker_and_rubber_band(self):
        fills, texts = [], []
        saved = (dpad._fill, dpad._text)
        dpad._fill = lambda tris, col: fills.append((len(tris), tuple(col)))
        dpad._text = lambda x, y, msg, col, size, centre=False: texts.append(msg)
        try:
            h = CT.Hud(None, 'PIPE')
            h.title, h.lines = "ROUTE IN CLICK ORDER  -  Pipe", ["From: A", "Right-click, Enter or Esc to finish"]
            h.anchor, h.mouse = Vector((1, 2, 3)), (200.0, 100.0)
            region = type("R", (), {"width": 1000, "height": 700})()
            from bpy_extras import view3d_utils as VU
            saved_p = VU.location_3d_to_region_2d
            VU.location_3d_to_region_2d = lambda r, v, p: Vector((300.0, 300.0))
            try:
                h.paint(region, object(), 1.0)
            finally:
                VU.location_3d_to_region_2d = saved_p
            self.assertIn("ROUTE IN CLICK ORDER  -  Pipe", texts)
            self.assertTrue(any("Right-click" in t for t in texts))
            self.assertGreaterEqual(len(fills), 4)                    # panel, stripe, ring, rubber band
            self.assertTrue(any(c[0] > 0.5 and c[1] > 0.5 for _n, c in fills))      # the pipe's grey accent
        finally:
            dpad._fill, dpad._text = saved

    def test_banner_draw_handler_is_added_and_removed(self):
        h = CT.Hud(None, 'POWER')
        h.start()
        self.assertIsNotNone(h.handle)
        h.stop()
        self.assertIsNone(h.handle)
        h.stop()                                                      # twice is harmless

    def test_right_click_press_is_swallowed_and_release_finishes(self):
        op = CT.ZK_OT_twine_route_pick
        ended = []
        fake = type("F", (), {})()
        fake._hud, fake._redraw = None, lambda: None
        fake._finish = lambda context: ended.append(1) or {'FINISHED'}
        ev = lambda t, v: type("E", (), {"type": t, "value": v})()    # noqa: E731
        self.assertEqual(op.modal(fake, bpy.context, ev('RIGHTMOUSE', 'PRESS')), {'RUNNING_MODAL'})
        self.assertEqual(ended, [])
        self.assertEqual(op.modal(fake, bpy.context, ev('RIGHTMOUSE', 'RELEASE')), {'FINISHED'})
        self.assertEqual(op.modal(fake, bpy.context, ev('ESC', 'PRESS')), {'FINISHED'})
        self.assertEqual(op.modal(fake, bpy.context, ev('RET', 'PRESS')), {'FINISHED'})
        self.assertEqual(len(ended), 3)

    # ------------------------------------------------------------ free draw
    def _draw_op(self):
        op = CT.ZK_OT_twine_draw
        fake = type("F", (), {})()
        fake.start, fake.made, fake._hud = None, 0, None
        fake._status = lambda context: None
        fake._dots = lambda context: None
        fake.report = lambda kind, msg: None
        fake._add_point = lambda context, w: op._add_point(fake, context, w)
        return op, fake

    def test_free_draw_two_points_then_the_run_goes_on(self):
        op, f = self._draw_op()
        ctx = bpy.context
        self.s.line_type, self.s.segment = 'PIPE', False
        f._add_point(ctx, Vector((0, 0, 0)))
        self.assertEqual(lines_of(self.sc), [])
        f._add_point(ctx, Vector((3, 0, 0)))
        f._add_point(ctx, Vector((3, 4, 0)))                                # the run goes on from the last end
        lines = lines_of(self.sc, "U_PIPELINE")
        self.assertEqual(len(lines), 2)
        self.assertEqual(f.made, 2)
        (s0, e0), (s1, e1) = [CR.line_controls(ln) for ln in sorted(lines, key=lambda o: o.name)]
        self.assertTrue(e0 == s1 or e1 == s0)                               # one shared control, no stray duplicate
        self.assertEqual(len([o for o in self.sc.objects if o.get("SnapID") == CR.CONTROL_SNAP_ID]), 3)
        self.assertAlmostEqual(sum(CR.line_length(ln) for ln in lines), 7.0, places=4)

    def test_free_draw_never_snaps_or_binds_even_on_a_socket(self):
        op, f = self._draw_op()
        ctx = bpy.context
        a = device(self.sc, "A", (0, 0, 0))
        on_socket = a.matrix_world @ Vector((0.354171, 0.144809, 0.0))
        self.s.line_type, self.s.binding = 'POWER', 'BOUND'
        f._add_point(ctx, on_socket)
        f._add_point(ctx, Vector((5, 0, 0)))
        (ln,) = lines_of(self.sc, "U_POWERLINE")
        for c in CR.line_controls(ln):
            self.assertNotIn("snapped_to", c)
            self.assertNotIn("twine_socket", c)
            self.assertFalse(c.animation_data and len(c.animation_data.drivers))
            self.assertIsNone(c.parent)
        self.assertLess((CR.line_controls(ln)[0].matrix_world.translation - on_socket).length, 1e-4)   # exactly where clicked
        a.location = (0, 9, 0)
        bpy.context.view_layer.update()
        self.assertLess((CR.line_controls(ln)[0].matrix_world.translation - on_socket).length, 1e-4)   # and stays put

    def test_free_draw_uses_segments(self):
        op, f = self._draw_op()
        self.s.line_type, self.s.segment, self.s.segment_length = 'POWER', True, 2.0
        f._add_point(bpy.context, Vector((0, 0, 0)))
        f._add_point(bpy.context, Vector((9, 0, 0)))
        lines = lines_of(self.sc, "U_POWERLINE")
        self.assertEqual(len(lines), 5)
        for ln in lines:
            self.assertLessEqual(CR.line_length(ln), 2.0 + 1e-4)

    def test_free_draw_teleport_has_no_limit(self):
        op, f = self._draw_op()
        self.s.line_type, self.s.segment_length = 'TELEPORT', 4.0
        f._add_point(bpy.context, Vector((0, 0, 0)))
        f._add_point(bpy.context, Vector((9, 0, 0)))
        (ln,) = lines_of(self.sc, "U_PORTALLINE")                           # decorative: one cable, 9 m
        self.assertAlmostEqual(CR.line_length(ln), 9.0, places=4)

    def test_free_point_itself_does_not_snap(self):
        """Round 4 (user, 2026-12-02): Free Draw snaps to sockets when close, but in _pick (snap_socket), not in the
        surface / plane point free_point returns."""
        import inspect
        src = inspect.getsource(CT.free_point)
        self.assertNotIn("device_sockets", src)
        self.assertNotIn("snapped", src)
        self.assertTrue(hasattr(CT, "SNAP_PX"))

    def test_panel_operators_are_registered_with_undo(self):
        for n in ("zk_twine_tele_chain",):
            self.assertTrue(hasattr(bpy.ops.object, n))
        self.assertTrue(hasattr(bpy.ops.view3d, "zk_twine_draw"))
        for cls in (CT.ZK_OT_twine_draw, CT.ZK_OT_twine_tele_chain):
            self.assertIn('UNDO', cls.bl_options)
            self.assertIn(cls, CT.classes)


if __name__ == "__main__":
    unittest.main()
