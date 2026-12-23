"""Teleport Chain (agreed plan, 2026-12-04). Step 1: how a chain places nodes, binds them and wires them; written
against 0.12.21 before any change. Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen)."""
import math
import os
import sys
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import cable_rig as CR  # noqa: E402
    from ziggys_kitchen import cooking_twine as CT  # noqa: E402
except Exception:
    zk = None

SOCK = Vector((0.0, 1.593752, -0.88916))          # U_MINIPORTAL's teleport socket (twine_sockets.json)
UPRIGHT = (math.pi / 2, 0.0, 0.0)                 # a Base Builder part standing up: local Y = world up


def portal(scene, name, loc, rot=UPRIGHT):
    ob = bpy.data.objects.new(name, bpy.data.meshes.new(name))
    ob["ObjectID"] = "U_MINIPORTAL"
    ob.location, ob.rotation_euler = loc, rot
    scene.collection.objects.link(ob)
    return ob


def pick(scene, *obs):
    for o in scene.objects:
        o.select_set(False)
    for o in obs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = obs[-1]


def teles(scene):
    return [o for o in scene.objects if o.get("ObjectID") == "U_PORTALLINE"]


@unittest.skipIf(zk is None, "add-on not importable")
class Base(unittest.TestCase):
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
        self.s.line_type, self.s.tele_chain, self.s.segment_length = 'TELEPORT', True, 9.5

    def chain(self, end=(40.0, 6.0, 0.0), start=(0.0, 0.0, 0.0)):
        a, b = portal(self.sc, "T0", start), portal(self.sc, "T1", end, (math.pi / 2, 0.0, math.pi))
        pick(self.sc, b, a)                                   # the active one starts
        bpy.context.view_layer.update()
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'FINISHED'})
        bpy.context.view_layer.update()
        return a, b

    def nodes(self):
        """[(first, second)] teleporters of each node, in chain order."""
        out = []
        i = 1
        while bpy.data.objects.get("T0_NODE%d_A" % i):
            out.append((bpy.data.objects["T0_NODE%d_A" % i], bpy.data.objects["T0_NODE%d_B" % i]))
            i += 1
        return out

    def cable_ends(self):
        """[(start world point, end world point, start device, end device)] of the teleport cables."""
        out = []
        for ln in teles(self.sc):
            a, b = CR.line_controls(ln)
            out.append((a.matrix_world.translation.copy(), b.matrix_world.translation.copy(),
                        a.get("snapped_to"), b.get("snapped_to")))
        return out


class Placement(Base):
    def test_nodes_are_upright_back_to_back_and_20_cm_apart(self):
        a, b = self.chain()
        u = Vector((40.0, 6.0, 0.0)).normalized()
        self.assertTrue(self.nodes())
        for na, nb in self.nodes():
            for d in (na, nb):
                self.assertLess((d.matrix_world.to_3x3() @ Vector((0, 1, 0)) - Vector((0, 0, 1))).length, 1e-5)
                self.assertLess((d.matrix_world.to_scale() - Vector((1, 1, 1))).length, 1e-5)
            gap = nb.matrix_world.translation - na.matrix_world.translation
            self.assertAlmostEqual(gap.length, CT.NODE_GAP, places=4)
            self.assertAlmostEqual(gap.z, 0.0, places=5)
            # the sockets are on the outer sides: the first looks back, the second on along the way
            for d, sign in ((na, -1), (nb, 1)):
                out = d.matrix_world @ SOCK - d.matrix_world.translation
                out.z = 0
                self.assertGreater(out.normalized().dot(u) * sign, 0.99)

    def test_each_node_is_bound_to_one_empty_with_an_upright_arrow(self):
        self.chain()
        for na, nb in self.nodes():
            e = na.parent
            self.assertEqual(nb.parent, e)
            self.assertTrue(e.get("twine_node"))
            self.assertEqual(e.empty_display_type, 'SINGLE_ARROW')
            self.assertLess((e.location - (na.matrix_world.translation + nb.matrix_world.translation) / 2).length, 1e-4)
            self.assertTrue(all(e.lock_scale))
            top = max((d.matrix_world.translation.z for d in (na, nb)))
            self.assertGreaterEqual(e.empty_display_size, max(CT.NODE_EMPTY_MIN, top - e.location.z) - 1e-5)

    def test_cables_run_from_the_start_to_the_end_through_every_node(self):
        a, b = self.chain()
        want = [a.name] + [d.name for n in self.nodes() for d in n] + [b.name]
        pairs = {(s, e) for _p, _q, s, e in self.cable_ends()}
        self.assertEqual(pairs, {(want[i], want[i + 1]) for i in range(0, len(want), 2)})
        for p, q, s, e in self.cable_ends():
            self.assertLess((p - bpy.data.objects[s].matrix_world @ SOCK).length, 1e-4)
            self.assertLess((q - bpy.data.objects[e].matrix_world @ SOCK).length, 1e-4)
            self.assertLessEqual((q - p).length, 9.5 + 1e-3)

    def test_the_selected_teleporters_are_not_moved(self):
        a, b = self.chain()
        self.assertLess((a.matrix_world.translation - Vector((0, 0, 0))).length, 1e-5)
        self.assertLess((b.matrix_world.translation - Vector((40, 6, 0))).length, 1e-5)
        self.assertIsNone(a.parent)
        self.assertIsNone(b.parent)

    def test_node_power_is_off_by_default_and_wires_each_node_when_on(self):
        self.chain()
        self.assertFalse([o for o in self.sc.objects if o.get("ObjectID") == "U_POWERLINE"])
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.setUp()
        self.s.tele_power = True
        self.chain()
        n = len(self.nodes())        # one per node, and one alongside each teleport cable (user, 2026-12-20)
        self.assertEqual(len([o for o in self.sc.objects if o.get("ObjectID") == "U_POWERLINE"]), 2 * n + 1)

    def test_ends_follow_a_moved_node(self):
        self.chain()
        na = self.nodes()[0][0]
        na.parent.location.z += 2.0
        bpy.context.view_layer.update()
        bpy.context.view_layer.update()
        hits = [q for _p, q, _s, e in self.cable_ends() if e == na.name]
        self.assertLess((hits[0] - na.matrix_world @ SOCK).length, 1e-3)


class Limit(Base):
    """The Length is an overall limit while Teleport Chain is on."""

    def test_connect_selected_chains_with_the_toggle_on(self):
        # user, 2026-12-09: with Teleport Chain on, Connect Selected chains (it used to make one long cable)
        a, b = portal(self.sc, "T0", (0, 0, 0)), portal(self.sc, "T1", (30, 0, 0))
        pick(self.sc, a, b)
        self.assertEqual(bpy.ops.object.zk_twine_connect(), {'FINISHED'})
        self.assertGreater(len(teles(self.sc)), 1)
        self.assertLessEqual(max(CT.cable_rig.line_length(x) for x in teles(self.sc)), self.s.segment_length + 1e-3)

    def test_the_warning_starts_over_10_m_whatever_the_length_field(self):
        self.assertFalse(CT.over_length('TELEPORT', 10.0))
        self.assertTrue(CT.over_length('TELEPORT', 10.1))
        self.assertFalse(CT.over_length('POWER', 30.0))


def upright_m3():
    return Matrix.Rotation(math.pi / 2, 3, 'X')


def lengths(p0, nodes, target):
    pts = [p0] + [x for n in nodes for x in (n[2], n[3])] + [target]
    return [(pts[i + 1] - pts[i]).length for i in range(0, len(pts), 2)]


RUNS = [((40, 6, 0), 9.5), ((11, 0, 0), 9.5), ((60, 0, 0), 5.0), ((25, 25, 12), 9.5), ((10, 0, 30), 8.0),
        ((-33, 14, -7), 7.3), ((0.5, 0, 40), 9.5), ((200, 0, 0), 50.0)]


class EvenSpacing(Base):
    def test_every_cable_is_the_same_length_with_the_fewest_nodes(self):
        p0 = Vector((1, 2, 3))
        for end, mx in RUNS:
            tgt = p0 + Vector(end)
            nodes = CT.tele_chain_plan(p0, tgt, mx, upright_m3(), SOCK)
            ls = lengths(p0, nodes, tgt)
            self.assertLess(max(ls) - min(ls), 1e-4, (end, mx, ls))
            self.assertLessEqual(max(ls), mx + 1e-4)
            n = len(nodes) - 1                                   # one node fewer must not fit
            if nodes:
                span = nodes[0][3] - nodes[0][2]
                self.assertGreater(((tgt - p0) - span * n).length / (n + 1), mx, (end, mx))

    def test_a_run_that_just_fits_has_no_node(self):
        self.assertEqual(CT.tele_chain_plan(Vector(), Vector((9.5, 0, 0)), 9.5, upright_m3(), SOCK), [])
        self.assertEqual(CT.tele_align_plan(Vector(), Vector((9.5, 0, 0)), 9.5, (1, 1, 1), SOCK), [])

    def test_operator_cables_are_even(self):
        self.chain()
        ls = [(q - p).length for p, q, _s, _e in self.cable_ends()]
        self.assertLess(max(ls) - min(ls), 1e-3, ls)


class Aligned(Base):
    def plan(self, end, mx, pattern):
        p0 = Vector((1, 2, 3))
        return p0, p0 + Vector(end), CT.tele_align_plan(p0, p0 + Vector(end), mx, (1, 1, 1), SOCK, pattern)

    def test_nodes_lie_on_the_line_with_level_sockets_across_it(self):
        for end, mx in RUNS:
            for pattern in ('ZIGZAG', 'STAGGERED'):
                p0, tgt, nodes = self.plan(end, mx, pattern)
                t = (tgt - p0).normalized()
                self.assertLessEqual(max(lengths(p0, nodes, tgt)), mx + 1e-4)
                mids = [p0] + [(n[2] + n[3]) / 2 for n in nodes] + [tgt]
                steps = [(b - a).length for a, b in zip(mids, mids[1:])]
                self.assertLess(max(steps) - min(steps), 1e-4, steps)
                for m in mids:
                    self.assertLess((m - p0).cross(t).length, 1e-4)
                for i, (ma, mb, entry, exit_, turn) in enumerate(nodes, 1):
                    for m, sock in ((ma, entry), (mb, exit_)):
                        self.assertLess((m.to_3x3() @ Vector((0, 1, 0)) - t).length, 1e-5)      # up on the line
                        self.assertAlmostEqual(m.to_3x3().determinant(), 1.0, places=5)         # never mirrored
                        self.assertLess((m @ SOCK - sock).length, 1e-4)
                    across = exit_ - entry
                    self.assertAlmostEqual(across.length, CT.NODE_GAP + 2 * abs(SOCK.z), places=4)
                    self.assertAlmostEqual(across.dot(t), 0.0, places=4)
                    self.assertAlmostEqual(across.z, 0.0, places=4)                             # level
                    self.assertAlmostEqual((ma.translation - mb.translation).length, CT.NODE_GAP, places=4)
                    self.assertLess((turn.col[2] - t).length, 1e-5)

    def test_zigzag_keeps_the_sides_and_staggered_alternates_them(self):
        for pattern in ('ZIGZAG', 'STAGGERED'):
            p0, tgt, nodes = self.plan((45, 0, 0), 9.5, pattern)
            sides = [1 if n[2].y > p0.y else -1 for n in nodes]             # +Y is left of a run along +X
            want = [1] * len(nodes) if pattern == 'ZIGZAG' else [1 if i % 2 == 0 else -1 for i in range(len(nodes))]
            self.assertEqual(sides, want)
            for a, b in zip(nodes, nodes[1:]):
                cross = abs(b[2].y - a[3].y)
                if pattern == 'ZIGZAG':
                    self.assertAlmostEqual(cross, CT.NODE_GAP + 2 * abs(SOCK.z), places=4)  # side to side
                else:
                    self.assertAlmostEqual(cross, 0.0, places=4)                            # along the line

    def test_nodes_never_run_into_each_other(self):
        with self.assertRaises(ValueError):
            CT.tele_align_plan(Vector(), Vector((12, 0, 0)), 2.0, (1, 1, 1), SOCK)

    def test_a_tall_teleporter_keeps_nodes_its_height_apart(self):
        a, b = portal(self.sc, "T0", (0, 0, 0)), portal(self.sc, "T1", (30, 0, 0))
        for ob in (a, b):                                # the real part is about 5.4 m tall
            ob.data.from_pydata([(-1, 0, -1), (1, 5.44, -1), (1, 0, 1)], [], [(0, 1, 2)])
        pick(self.sc, b, a)
        bpy.context.view_layer.update()
        self.s.tele_align, self.s.segment_length = True, 4.0        # would need nodes under 5.44 m apart
        before = len(self.sc.objects)
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'CANCELLED'})
        self.assertEqual(len(self.sc.objects), before)              # nothing half built
        self.s.segment_length = 9.5
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'FINISHED'})

    def test_operator_binds_tilted_nodes_and_leaves_the_ends_upright(self):
        self.s.tele_align = True
        for binding in ('BOUND', 'LIGHT'):
            for pattern in ('ZIGZAG', 'STAGGERED'):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                self.setUp()
                self.s.tele_align, self.s.tele_pattern, self.s.binding = True, pattern, binding
                a, b = self.chain((30.0, 18.0, 12.0))
                t = None
                for d in (a, b):
                    self.assertLess((d.matrix_world.to_3x3() @ Vector((0, 1, 0)) - Vector((0, 0, 1))).length, 1e-5)
                self.assertTrue(self.nodes())
                for na, nb in self.nodes():
                    e = na.parent
                    t = (e.matrix_world.to_3x3() @ Vector((0, 0, 1))).normalized()
                    for d in (na, nb):
                        self.assertLess((d.matrix_world.to_3x3() @ Vector((0, 1, 0)) - t).length, 1e-4)
                    self.assertLess((e.matrix_world.translation
                                     - (na.matrix_world.translation + nb.matrix_world.translation) / 2).length, 1e-4)
                self.check_ends(binding)
                # move AND roll a node, and turn a second way: the ends stay on the sockets
                e = self.nodes()[0][0].parent
                e.location += Vector((1.0, -2.0, 0.5))
                e.matrix_basis = (Matrix.Translation(e.location) @ e.rotation_euler.to_matrix().to_4x4()
                                  @ Matrix.Rotation(1.1, 4, 'Z') @ Matrix.Rotation(0.4, 4, 'X'))
                bpy.context.view_layer.update()
                bpy.context.view_layer.update()
                self.check_ends(binding)

    def check_ends(self, binding):
        for p, q, s, e in self.cable_ends():
            for point, dev in ((p, s), (q, e)):
                self.assertLess((point - bpy.data.objects[dev].matrix_world @ SOCK).length, 2e-3, (binding, dev))

    def test_the_arrow_reaches_past_the_node_along_the_line_and_a_reload_keeps_it(self):
        import tempfile
        self.s.tele_align = True
        self.chain((40.0, 0.0, 0.0))
        e = self.nodes()[0][0].parent
        before = (e.empty_display_size, tuple(e.rotation_euler))
        self.assertEqual(CT.refresh_nodes(), 0)
        path = os.path.join(tempfile.mkdtemp(), "a.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        e = bpy.data.objects["T0_NODE1"]
        self.assertAlmostEqual(e.empty_display_size, before[0], places=5)
        line = (bpy.data.objects["T1"].matrix_world @ SOCK - bpy.data.objects["T0"].matrix_world @ SOCK).normalized()
        self.assertLess((e.matrix_world.to_3x3() @ Vector((0, 0, 1)) - line).length, 1e-4)

    def test_arrow_size_is_measured_along_its_axis(self):
        box = portal(self.sc, "box", (0, 0, 0), (0, 0, 0))
        box.data.from_pydata([(0, 0, 0), (6, 0, 0), (0, 1, 2)], [], [(0, 1, 2)])
        bpy.context.view_layer.update()
        self.assertAlmostEqual(CT.node_arrow_size([box], Vector(), Vector((1, 0, 0))), 6 + CT.NODE_EMPTY_ABOVE, places=4)
        self.assertAlmostEqual(CT.node_arrow_size([box], Vector(), Vector((0, 0, 1))), 2 + CT.NODE_EMPTY_ABOVE, places=4)


class FreeDrawLimit(Base):
    def _fake(self):
        fake = type("F", (), {})()
        fake.start, fake.made, fake.warned = None, 0, []
        fake._status = fake._dots = lambda context: None
        fake.report = lambda kind, msg: fake.warned.append(msg)
        return fake

    def draw(self, f, *points):
        for p in points:
            CT.ZK_OT_twine_draw._add_point(f, bpy.context, Vector(p))

    def test_free_draw_warns_over_10_m_and_still_makes_the_cable(self):
        f = self._fake()
        self.draw(f, (0, 0, 0), (12, 0, 0))
        self.assertEqual(len(teles(self.sc)), 1)
        self.assertIn("over the recommended 10 m", f.warned[0])

    def test_toggle_off_or_other_cables_have_no_limit(self):
        self.s.tele_chain = False
        self.draw(self._fake(), (0, 0, 0), (60, 0, 0))
        self.assertEqual(len(teles(self.sc)), 1)
        self.s.tele_chain, self.s.line_type, self.s.segment = True, 'POWER', False
        self.draw(self._fake(), (0, 5, 0), (60, 5, 0))
        self.assertEqual(len([o for o in self.sc.objects if o.get("ObjectID") == "U_POWERLINE"]), 1)


class Panel(Base):
    def shown(self):
        names = []

        class Layout:
            enabled = True

            def column(self, **k):
                return self
            row = column

            def prop(self, data, name, **k):
                names.append(name)

            def operator(self, *a, **k):
                return type("Props", (), {})()                   # Blender returns the operator's properties
            label = operator
        CT.draw(Layout(), bpy.context)
        return names

    def test_align_and_pattern_show_only_when_they_apply(self):
        self.s.tele_align = False
        self.assertIn("tele_align", self.shown())
        self.assertNotIn("tele_pattern", self.shown())
        self.s.tele_align = True
        self.assertIn("tele_pattern", self.shown())
        self.s.tele_chain = False
        self.assertNotIn("tele_align", self.shown())
        self.s.tele_chain, self.s.line_type = True, 'POWER'
        self.assertNotIn("tele_align", self.shown())


if __name__ == "__main__":
    unittest.main()
