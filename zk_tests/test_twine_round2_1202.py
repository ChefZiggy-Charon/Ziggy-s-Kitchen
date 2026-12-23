"""Cooking Twine round 2 (user, 2026-12-02, on 0.12.16): power is dark blue and teleport the field green; power and
ByteBeat as thick as the teleport cable; the pipe has a (procedural) texture; older files' shapes and materials are
refreshed; Teleport Chain is an option (off: no length limit); a chain's nodes get a power cable between their two
terminals; Delete Cables / Clean Up Ends remove the ends of deleted cables. Needs bpy; ZK_ADDON = the add-on folder."""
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


def controls_of(scene):
    return [o for o in scene.objects if o.get("SnapID") == CR.CONTROL_SNAP_ID]


def width(me):
    xs = [v.co.x for v in me.vertices]
    ys = [v.co.y for v in me.vertices]
    return max(max(xs) - min(xs), max(ys) - min(ys))


@unittest.skipIf(zk is None, "add-on not importable")
class TwineRound2(unittest.TestCase):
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

    def _minis(self, *locs):
        out = [device(self.sc, "T%d" % i, loc, pid="U_MINIPORTAL") for i, loc in enumerate(locs)]
        bpy.context.view_layer.update()                   # matrix_world is stale on a new object until this
        return out

    def _cable(self, pid, a=(0, 0, 0), b=(3, 0, 0)):
        return CR.connect(self.sc, pid, a, b)[0]

    # ------------------------------------------------------------ colors
    def test_power_is_dark_blue_and_teleport_is_the_field_green(self):
        pw = tuple(self._cable("U_POWERLINE").data.materials[0].diffuse_color)[:3]
        tp = tuple(self._cable("U_PORTALLINE").data.materials[0].diffuse_color)[:3]
        old_teleport_blue = (0.10, 0.35, 1.00)
        self.assertGreater(pw[2], pw[0] * 3)                                   # blue
        self.assertGreater(pw[2], pw[1] * 3)
        lum = lambda c: 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]          # noqa: E731
        self.assertLess(lum(pw), lum(old_teleport_blue) * 0.5)                  # darker than the teleport blue was
        self.assertGreater(tp[1], 0.3)                                          # green, teal-leaning (round 3: darker)
        self.assertGreater(tp[1], tp[0] * 3)
        self.assertGreater(tp[2], tp[0])
        self.assertGreater(tp[1], tp[2])

    def test_the_banner_accent_follows_the_new_colors(self):
        self.assertEqual(CT.Hud(None, 'POWER').accent(), CR.STYLE["U_POWERLINE"][1])
        self.assertEqual(CT.Hud(None, 'TELEPORT').accent(), CR.STYLE["U_PORTALLINE"][1])

    # ------------------------------------------------------------ thickness
    def test_power_and_bytebeat_are_about_as_thick_as_teleport(self):
        w = {pid: width(self._cable(pid).data) for pid in ("U_POWERLINE", "U_PORTALLINE", "U_BYTEBEATLINE")}
        for pid in ("U_POWERLINE", "U_BYTEBEATLINE"):
            self.assertGreater(w[pid], w["U_PORTALLINE"] * 0.9, (pid, w))
            self.assertLess(w[pid], w["U_PORTALLINE"] * 1.3, (pid, w))
        self.assertGreater(w["U_POWERLINE"], 0.11)

    def test_older_shapes_and_materials_are_refreshed_in_place(self):
        # a 0.12.16 file: thin power mesh without a version tag, the old green material, a cable using both
        me = bpy.data.meshes.new("twine_shape_U_POWERLINE")
        me.from_pydata([(0.04, 0, 0), (0, 0.04, 0), (-0.04, 0, 0), (0, -0.04, 0)] * 2, [], [])
        old = bpy.data.materials.new("ZK Cable Power")
        old.diffuse_color = (0.10, 0.80, 0.20, 1.0)
        me.materials.append(old)
        cable = bpy.data.objects.new("old_cable", me)
        cable["ObjectID"] = "U_POWERLINE"
        self.sc.collection.objects.link(cable)
        self.assertLess(width(me), 0.1)
        new = CR.connect(self.sc, "U_POWERLINE", (0, 0, 0), (2, 0, 0), like=cable)[0]
        self.assertIs(new.data, me)                                            # copies share the mesh: one update serves all
        self.assertGreater(width(cable.data), 0.11)                            # the old cable is thicker now
        for got, want in zip(old.diffuse_color[:3], CR.STYLE["U_POWERLINE"][1][:3]):
            self.assertAlmostEqual(got, want, places=5)
        self.assertEqual(old["zk_look"], CR.LOOK_VERSION)
        n = len(me.vertices)
        CR.connect(self.sc, "U_POWERLINE", (0, 0, 0), (2, 0, 0))
        self.assertEqual(len(me.vertices), n)                                  # current ones are left alone

    # ------------------------------------------------------------ pipe texture
    def test_the_pipe_has_a_procedural_metal_texture_on_the_base_color(self):
        mat = self._cable("U_PIPELINE").data.materials[0]
        nt = mat.node_tree
        bsdf = nt.nodes["Principled BSDF"]
        kinds = {n.bl_idname for n in nt.nodes}
        self.assertIn("ShaderNodeTexNoise", kinds)
        self.assertIn("ShaderNodeBump", kinds)
        src = bsdf.inputs["Base Color"].links[0].from_node
        self.assertEqual(src.bl_idname, "ShaderNodeValToRGB")                  # the noise through a steel color ramp
        self.assertTrue(bsdf.inputs["Normal"].links)                           # bump
        self.assertTrue(bsdf.inputs["Roughness"].links)
        self.assertGreater(bsdf.inputs["Metallic"].default_value, 0.5)
        # refreshing twice does not pile up nodes
        count = len(nt.nodes)
        mat["zk_look"] = 0
        CR.style_material("U_PIPELINE")
        self.assertEqual(len(nt.nodes), count)

    def test_a_grey_pipe_from_an_old_file_gets_the_texture(self):
        old = bpy.data.materials.new("ZK Pipe")
        old.use_nodes = True
        self.assertNotIn("ShaderNodeTexNoise", {n.bl_idname for n in old.node_tree.nodes})
        self._cable("U_PIPELINE")
        self.assertIn("ShaderNodeTexNoise", {n.bl_idname for n in old.node_tree.nodes})

    # ------------------------------------------------------------ Teleport Chain is an option
    def test_teleport_chain_option_is_off_by_default_and_a_long_cable_is_allowed(self):
        self.assertFalse(self.s.tele_chain)
        a, b = self._minis((0, 0, 0), (40, 0, 0))
        self.s.line_type = 'TELEPORT'
        pick(self.sc, a, b)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})      # base teleporters have no limit
        self.assertGreater(CR.line_length(lines_of(self.sc, "U_PORTALLINE")[0]), 30.0)

    def test_teleport_chain_option_off_never_refuses_a_cable(self):
        # user, 2026-12-09: with the option ON, Connect Selected chains instead (test_twine_chain_1204)
        a, b = self._minis((0, 0, 0), (40, 0, 0))
        self.s.line_type, self.s.tele_chain, self.s.segment_length = 'TELEPORT', False, 9.5
        pick(self.sc, a, b)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        self.assertEqual(len(lines_of(self.sc)), 1)

    def test_click_order_follows_the_option(self):
        a, b = self._minis((0, 0, 0), (40, 0, 0))
        self.s.line_type = 'TELEPORT'
        op = CT.ZK_OT_twine_route_pick
        for on, made in ((True, 1), (False, 1)):
            self.s.tele_chain, self.s.segment_length = on, 9.5
            for ln in lines_of(self.sc):
                bpy.data.objects.remove(ln)
            for c in controls_of(self.sc):
                bpy.data.objects.remove(c)
            reports = []
            fake = type("Fake", (), {})()
            fake.current, fake.made, fake.cur_p, fake.area = a, 0, None, None
            fake.report = lambda kind, msg: reports.append(msg)
            fake._status = lambda context: None
            sock = CT.device_sockets(CR.load_sockets(), b, 'TELEPORT')[0][0]
            orig, CT.pick_socket = CT.pick_socket, lambda *args, **kw: (b, sock, "", False)
            try:
                op._click(fake, bpy.context, (1, 1))
            finally:
                CT.pick_socket = orig
            self.assertEqual(fake.made, made, (on, reports))
            self.assertEqual(len(lines_of(self.sc)), made)
            self.assertTrue(any("over the recommended" in r for r in reports))

    # ------------------------------------------------------------ chain nodes are wired
    def test_each_chain_node_gets_a_power_cable_between_its_two_terminals(self):
        a, b = self._minis((0, 0, 0), (40, 6, 0))
        self.s.tele_power = True                          # Node Power on (round 5: it is an option, off by default)
        self.s.line_type, self.s.tele_chain, self.s.segment_length, self.s.binding = 'TELEPORT', True, 9.5, 'BOUND'
        pick(self.sc, b, a)
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'FINISHED'})
        nodes = sorted((o for o in self.sc.objects if o.name.startswith("T0_NODE") and o.get("ObjectID")),
                       key=lambda o: o.name)
        power = lines_of(self.sc, "U_POWERLINE")
        self.assertEqual(len(power), 2 * (len(nodes) // 2) + 1)   # + one alongside each teleport cable (2026-12-20)
        doc = CR.load_sockets()
        pw = Vector(CR.sockets_for(doc, "U_MINIPORTAL", types=("power",))[0]["p"])
        bound = {}
        for ln in power:
            c0, c1 = CR.line_controls(ln)
            bound[(c0["snapped_to"], c1["snapped_to"])] = ln
        for i in range(0, len(nodes), 2):
            key = (nodes[i].name, nodes[i + 1].name)
            self.assertIn(key, bound)                                         # A to B of the same node
            ln = bound[key]
            c0, c1 = CR.line_controls(ln)
            self.assertLess((c0.matrix_world.translation - nodes[i].matrix_world @ pw).length, 1e-3)
            self.assertLess((c1.matrix_world.translation - nodes[i + 1].matrix_world @ pw).length, 1e-3)
        # the node teleporters turn: B is A turned half way round, so its terminal is on the far side
        self.assertGreater((nodes[0].matrix_world @ pw - nodes[1].matrix_world @ pw).length, 0.5)

    def test_a_short_chain_has_no_nodes_and_no_power_links(self):
        a, b = self._minis((0, 0, 0), (5, 0, 0))
        self.s.line_type, self.s.tele_chain, self.s.segment_length = 'TELEPORT', True, 9.5
        pick(self.sc, b, a)
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'FINISHED'})
        self.assertFalse(lines_of(self.sc, "U_POWERLINE"))

    # ------------------------------------------------------------ nodes move and turn as one
    def _chain(self, binding='BOUND'):
        a, b = self._minis((0, 0, 0), (40, 6, 0))
        self.s.tele_power = True                          # Node Power on (round 5)
        self.s.line_type, self.s.tele_chain, self.s.segment_length, self.s.binding = 'TELEPORT', True, 9.5, binding
        pick(self.sc, b, a)
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'FINISHED'})
        bpy.context.view_layer.update()
        return a, b

    def _ends_on_sockets(self, tol=1e-3):
        """Every bound cable end sits on its device's socket in the world."""
        n = 0
        for c in controls_of(self.sc):
            dev = bpy.data.objects.get(str(c.get("snapped_to", "")))
            if dev is None:
                continue
            p = Vector(map(float, str(c["twine_socket"]).split(",")))
            self.assertLess((c.matrix_world.translation - dev.matrix_world @ p).length, tol, (c.name, dev.name))
            n += 1
        return n

    def test_each_chain_node_is_two_teleporters_under_one_empty(self):
        self._chain()
        empties = [o for o in self.sc.objects if o.get("twine_node")]
        nodes = sorted((o for o in self.sc.objects if o.name.startswith("T0_NODE") and o.get("ObjectID")),
                       key=lambda o: o.name)
        self.assertEqual(len(empties), len(nodes) // 2)
        self.assertGreaterEqual(len(empties), 3)
        for e in empties:
            kids = [o for o in self.sc.objects if o.parent == e]
            self.assertEqual(len(kids), 2)
            self.assertTrue(all(k["ObjectID"] == "U_MINIPORTAL" for k in kids))
            mid = (kids[0].matrix_world.translation + kids[1].matrix_world.translation) / 2
            self.assertLess((e.matrix_world.translation - mid).length, 1e-4)         # at the node's center
            self.assertEqual(e.empty_display_type, 'SINGLE_ARROW')              # round 4: tall, one click from above
            self.assertTrue(all(e.lock_scale))
            self.assertIsNone(e.get("ObjectID"))                                        # exporters skip it
            self.assertAlmostEqual((kids[0].matrix_world.translation - kids[1].matrix_world.translation).length,
                                   CT.NODE_GAP, places=3)                               # binding did not move them
        self.assertFalse([o for o in nodes if o.parent is None])

    def _move_node_check(self, binding):
        self._chain(binding)
        e = sorted((o for o in self.sc.objects if o.get("twine_node")), key=lambda o: o.name)[1]
        a, b = sorted((o for o in self.sc.objects if o.parent == e), key=lambda o: o.name)
        link = next(ln for ln in lines_of(self.sc, "U_POWERLINE")
                    if {CR.line_controls(ln)[0]["snapped_to"], CR.line_controls(ln)[1]["snapped_to"]} == {a.name, b.name})
        before = (CR.line_length(link), (a.matrix_world.translation - b.matrix_world.translation).length)
        pa, pb = Vector(a.matrix_world.translation), Vector(b.matrix_world.translation)
        e.location = e.location + Vector((3.0, -2.0, 1.0))
        e.rotation_euler = (0.0, 0.0, 1.2)
        bpy.context.view_layer.update()
        self.assertGreater((a.matrix_world.translation - pa).length, 1.0)              # both moved ...
        self.assertGreater((b.matrix_world.translation - pb).length, 1.0)
        after = (CR.line_length(link), (a.matrix_world.translation - b.matrix_world.translation).length)
        self.assertAlmostEqual(before[0], after[0], places=3)                          # ... rigidly
        self.assertAlmostEqual(before[1], after[1], places=4)
        self.assertGreaterEqual(self._ends_on_sockets(), 8)                            # every end still on its socket
        # turning: the socket of A swings round the center with the node
        pw = Vector(CR.sockets_for(CR.load_sockets(), "U_MINIPORTAL", types=("power",))[0]["p"])
        self.assertLess((CR.line_controls(link)[0].matrix_world.translation
                         - (a.matrix_world @ pw if CR.line_controls(link)[0]["snapped_to"] == a.name
                            else b.matrix_world @ pw)).length, 1e-3)

    def test_moving_and_turning_a_node_keeps_the_cable_ends_on_the_sockets_bound(self):
        self._move_node_check('BOUND')

    def test_moving_and_turning_a_node_keeps_the_cable_ends_on_the_sockets_light(self):
        self._move_node_check('LIGHT')

    def test_bind_together_binds_existing_teleporters_and_keeps_their_cables(self):
        a, b, c = self._minis((0, 0, 0), (5, 0, 0), (0, 9, 0))
        self.s.line_type, self.s.binding = 'POWER', 'BOUND'
        pick(self.sc, a, c)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        pick(self.sc, b, a)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        bpy.context.view_layer.update()
        wa, wb = a.matrix_world.copy(), b.matrix_world.copy()
        pick(self.sc, a, b)
        self.assertEqual(bpy.ops.object.zk_twine_bind(), {'FINISHED'})
        bpy.context.view_layer.update()
        self.assertIsNotNone(a.parent)
        self.assertIs(a.parent, b.parent)
        e = a.parent
        self.assertTrue(e.get("twine_node"))
        for got, want in ((a.matrix_world, wa), (b.matrix_world, wb)):                  # nothing jumped
            self.assertLess(max(abs(got[i][j] - want[i][j]) for i in range(4) for j in range(4)), 1e-4)
        self.assertIsNone(c.parent)                                                      # c was not selected
        e.location = e.location + Vector((0, 0, 4.0))
        bpy.context.view_layer.update()
        self.assertAlmostEqual(a.matrix_world.translation.z, 4.0, places=4)
        self.assertAlmostEqual(b.matrix_world.translation.z, 4.0, places=4)
        self.assertGreaterEqual(self._ends_on_sockets(), 4)
        # binding them again into a new empty removes the old, childless one
        pick(self.sc, a, b)
        self.assertEqual(bpy.ops.object.zk_twine_bind(), {'FINISHED'})
        self.assertEqual(len([o for o in self.sc.objects if o.get("twine_node")]), 1)

    def test_bind_together_needs_two_devices(self):
        a = self._minis((0, 0, 0))[0]
        pick(self.sc, a)
        self.assertEqual(bpy.ops.object.zk_twine_bind(), {'CANCELLED'})
        self.assertIsNone(a.parent)
        cls = CT.ZK_OT_twine_bind
        self.assertIn('UNDO', cls.bl_options)
        self.assertIn(cls, CT.classes)

    # ------------------------------------------------------------ deleting cables
    def test_delete_cables_removes_the_cable_and_both_ends(self):
        line = self._cable("U_POWERLINE")
        a, b = CR.line_controls(line)
        other = self._cable("U_PIPELINE", (0, 5, 0), (3, 5, 0))
        pick(self.sc, line)
        self.assertEqual(bpy.ops.object.zk_twine_delete(), {'FINISHED'})
        names = {o.name for o in self.sc.objects}
        self.assertEqual(len(lines_of(self.sc)), 1)                            # the other cable stays
        self.assertEqual(len(controls_of(self.sc)), 2)                         # and its two ends
        self.assertIn(other.name, names)

    def test_delete_cables_by_a_selected_end(self):
        line = self._cable("U_POWERLINE")
        a, b = CR.line_controls(line)
        pick(self.sc, a)
        self.assertEqual(bpy.ops.object.zk_twine_delete(), {'FINISHED'})
        self.assertFalse(lines_of(self.sc))
        self.assertFalse(controls_of(self.sc))

    def test_delete_keeps_an_end_another_cable_still_uses(self):
        self.s.line_type, self.s.segment, self.s.segment_length = 'POWER', True, 2.0
        lines, ctrls = CR.connect_segments(self.sc, "U_POWERLINE", (0, 0, 0), (6, 0, 0), 2.0)
        self.assertEqual(len(lines), 3)
        self.assertEqual(len(controls_of(self.sc)), 4)
        pick(self.sc, lines[0])
        self.assertEqual(bpy.ops.object.zk_twine_delete(), {'FINISHED'})
        self.assertEqual(len(lines_of(self.sc)), 2)
        left = {c.name for c in controls_of(self.sc)}
        self.assertEqual(left, {ctrls[1].name, ctrls[2].name, ctrls[3].name})   # the first end went, the joint stayed
        pick(self.sc, *lines_of(self.sc))
        self.assertEqual(bpy.ops.object.zk_twine_delete(), {'FINISHED'})
        self.assertFalse(controls_of(self.sc))

    def test_delete_with_nothing_cable_selected_is_refused(self):
        d = device(self.sc, "D", (0, 0, 0))
        pick(self.sc, d)
        self.assertEqual(bpy.ops.object.zk_twine_delete(), {'CANCELLED'})
        self.assertIn("D", self.sc.objects)

    def test_clean_up_ends_removes_what_a_plain_delete_left(self):
        line = self._cable("U_POWERLINE")
        live = self._cable("U_PIPELINE", (0, 5, 0), (3, 5, 0))
        a_name, b_name = [c.name for c in CR.line_controls(line)]
        free = CR.new_control(self.sc, "my_marker", (9, 9, 9))                  # a control that never belonged to a cable
        bpy.data.objects.remove(line)                                         # Blender's own delete leaves the ends
        self.assertEqual(len(controls_of(self.sc)), 5)
        self.assertEqual(bpy.ops.object.zk_twine_cleanup(), {'FINISHED'})
        left = {c.name for c in controls_of(self.sc)}
        self.assertNotIn(a_name, left)
        self.assertNotIn(b_name, left)
        self.assertEqual(len(left), 3)                                         # the live cable's two + the marker
        self.assertIn(free.name, left)
        self.assertIn(live.name, {o.name for o in self.sc.objects})
        for c in CR.line_controls(live):
            self.assertIn(c.name, left)
        self.assertEqual(bpy.ops.object.zk_twine_cleanup(), {'FINISHED'})      # nothing more to do, no harm

    def test_delete_and_cleanup_are_one_undo_step_operators(self):
        for cls in (CT.ZK_OT_twine_delete, CT.ZK_OT_twine_cleanup):
            self.assertIn('UNDO', cls.bl_options)
            self.assertIn(cls, CT.classes)

    def test_delete_many_cables_is_one_call_and_fast(self):
        import time
        lines = [CR.connect(self.sc, "U_POWERLINE", (i, 0, 0), (i, 3, 0))[0] for i in range(300)]
        pick(self.sc, *lines)
        t = time.time()
        self.assertEqual(bpy.ops.object.zk_twine_delete(), {'FINISHED'})
        self.assertLess(time.time() - t, 5.0)
        self.assertFalse(lines_of(self.sc))
        self.assertFalse(controls_of(self.sc))


if __name__ == "__main__":
    unittest.main()
