"""Teleport Chain step 5: casings (user, 2026-12-07; reworked 2026-12-09). Use as Casing with ONE part, placed
automatically (only the part selected) or copied from the user's placement round a node (node + part selected); the
clear zone rule (joined end caps excepted); no node at a bend; NOTHING ever scaled (user, 2026-12-09: NMS resets a
non-uniformly scaled part to 1x): pieces slide back at bends and end teleporters, Continuous fills with whole copies
that overlap. Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen).

The casing here is a stand-in for the user's example (TeleportNodeExample.blend): one 7.25 m tube, radius 1.5 m,
with a dome-like end cap 0.4 m inside each end, from -1.6 m along the node from the teleporter origin."""
import math
import os
import sys
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import cooking_twine as CT  # noqa: E402
    from ziggys_kitchen import twine_casing as TC  # noqa: E402
    import test_twine_chain_1204 as T  # noqa: E402
except Exception:
    zk = None

if zk is None:
    raise unittest.SkipTest("add-on not importable")

SOCK = T.SOCK
TUBE_AT = (-1.6,)
TUBE_LEN, TUBE_R, CAP_IN = 7.25, 1.5, 0.4


def tube_mesh(name="TUBE", length=TUBE_LEN, r=TUBE_R, seg=16, caps=True, half=False):
    """A tube along its own Z from 0 to `length`, with a flat cap disc CAP_IN inside each end (the dome)."""
    verts, faces = [], []
    angs = [2 * math.pi * i / seg for i in range(seg)]
    if half:
        angs = [a for a in angs if math.cos(a) > -1e-6]
    rings = (0.0, length)
    for z in rings:
        verts += [(r * math.cos(a), r * math.sin(a), z) for a in angs]
    n = len(angs)
    for i in range(n - (1 if half else 0)):
        j = (i + 1) % n
        faces.append((i, j, n + j, n + i))
    if caps:
        for z in (CAP_IN, length - CAP_IN):
            base = len(verts)
            verts += [(0.95 * r * math.cos(a), 0.95 * r * math.sin(a), z) for a in angs]
            faces.append(tuple(range(base, base + n)))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    return me


def part(scene, name, me, matrix, pid="CORRIDOR_WATER"):
    ob = bpy.data.objects.new(name, me)
    ob["ObjectID"] = pid
    scene.collection.objects.link(ob)
    ob.matrix_world = matrix
    return ob


def make_node(scene, mid=Vector((0, 0, 5)), t=Vector((1, 0, 0))):
    node = CT.aligned_maker((1, 1, 1), SOCK)[0](mid, t, 1)
    a = T.portal(scene, "N_A", (0, 0, 0))
    b = T.portal(scene, "N_B", (0, 0, 0))
    a.matrix_world, b.matrix_world = node[0], node[1]
    bpy.context.view_layer.update()
    e = CT.bind_group(bpy.context, [a, b], "N", turn=node[4])
    bpy.context.view_layer.update()
    return e, a, b, TC.node_frame(node[0], node[1], SOCK)


def casing_on(scene, frame, at=TUBE_AT, me=None, **kw):
    me = me or tube_mesh(**kw)
    return [part(scene, "C%d" % i, me, frame @ Matrix.Translation((0, 0, z))) for i, z in enumerate(at)]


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
        self.s.line_type, self.s.tele_chain, self.s.segment_length = 'TELEPORT', True, 10.0
        TC.clear_cache()

    def use(self, *obs):
        T.pick(self.sc, *obs)
        return bpy.ops.object.zk_twine_use_casing()

    def set_example(self):
        e, a, b, f = make_node(self.sc)
        parts = casing_on(self.sc, f)
        self.assertEqual(self.use(e, *parts), {'FINISHED'})
        return e, parts

    def template(self):
        return CT.casing_template(self.s)

    def assert_unscaled(self, pieces, k=1.0):
        """Every piece keeps the part's own uniform scale `k`: never scaled along one axis, never mirrored."""
        self.assertTrue(pieces)
        for p in pieces:
            sc = p.m.to_scale()
            for v in sc:
                self.assertAlmostEqual(v, k, places=4, msg=p.label)
            self.assertGreater(p.m.to_3x3().determinant(), 0.0, p.label)
            self.assertIsNotNone(TC.uniform_scale(p.m), p.label)

    def assert_clear(self, pieces, nodes):
        frames = TC.node_frames(nodes, SOCK)
        zc, zh = TC.zone_dims("U_MINIPORTAL")
        TC.check_run(pieces, [(f, zc, zh, i) for i, f in enumerate(frames, 1)])


class Geometry(Base):
    def test_box_and_ray_tests(self):
        tri = np.array([[[-5, -5, 0.0], [5, -5, 0.0], [0, 5, 0.0]]])
        self.assertTrue(TC.tri_box(tri, (1, 1, 1))[0])                    # a big triangle through the box
        self.assertFalse(TC.tri_box(tri + [0, 0, 2.0], (1, 1, 1))[0])
        skew = np.array([[[2.5, 0, -3], [2.5, 0, 3], [-0.6, 3.0, 0]]])      # boxes overlap, the triangle misses
        self.assertFalse(TC.tri_box(skew, (1, 1, 1))[0])
        self.assertTrue(TC.ray_hits(tri, (0, 0, 1), (0, 0, -1)))
        self.assertFalse(TC.ray_hits(tri, (0, 0, 1), (0, 0, 1)))

    def test_zone_is_box_b_with_the_chosen_depth(self):
        c, h = TC.zone_dims("U_MINIPORTAL")
        self.assertAlmostEqual(c.z - h.z, 0.25, places=5)
        self.assertAlmostEqual(c.z + h.z, 3.48, places=5)
        self.assertAlmostEqual(h.x, 1.18, places=5)
        self.assertAlmostEqual(h.y, 0.50, places=5)
        self.assertIsNone(TC.zone_dims("BASE_TELEPORTER"))

    def test_node_frame_is_the_aligned_turn(self):
        nd = CT.aligned_maker((1, 1, 1), SOCK, 'STAGGERED', 0.3)[0](Vector((3, 4, 5)), Vector((0, 1, 0)), 2)
        f = TC.node_frame(nd[0], nd[1], SOCK)
        self.assertLess(sum((f.to_3x3()[i] - nd[4][i]).length for i in range(3)), 1e-5)
        self.assertLess((f.translation - (nd[0].translation + nd[1].translation) / 2).length, 1e-6)


class UseAsCasing(Base):
    def test_copied_placement_is_kept_one_part(self):
        e, parts = self.set_example()
        self.assertTrue(self.s.casing)
        self.assertEqual(len(self.s.casing_pieces), 1)
        self.assertAlmostEqual(self.s.casing_length, TUBE_LEN, places=3)
        tm = self.template()
        rel = tm.items[0][1]
        self.assertLess((rel.translation - Vector((0, 0, -1.6))).length, 1e-4)
        self.assertTrue(tm.parts[0][3])                                 # it surrounds the zone

    def test_automatic_placement_centers_the_longest_side_along_the_line(self):
        make_node(self.sc)                                              # a node in the scene, not selected
        me = tube_mesh()
        ob = part(self.sc, "Loose", me, Matrix.Translation((30, 7, 2)) @ Matrix.Rotation(1.0, 4, 'Y')
                  @ Matrix.Rotation(math.pi / 2, 4, 'X'))
        self.assertEqual(self.use(ob), {'FINISHED'})
        self.assertEqual(len(self.s.casing_pieces), 1)
        tm = self.template()
        rel = tm.items[0][1]
        zc, _zh = TC.zone_dims("U_MINIPORTAL")
        mid = rel @ Vector((0, 0, TUBE_LEN / 2))                        # the tube's middle in the node frame
        self.assertLess((mid - zc).length, 1e-4)
        axis = (rel.to_3x3() @ Vector((0, 0, 1))).normalized()          # its long side along the line
        self.assertGreater(abs(axis.z), 0.9999)
        self.assertAlmostEqual(self.s.casing_length, TUBE_LEN, places=3)
        self.assertIsNotNone(TC.uniform_scale(rel))
        self.assertEqual(self.s.casing_tele, "U_MINIPORTAL")

    def test_automatic_keeps_the_parts_uniform_scale(self):
        ob = part(self.sc, "Big", tube_mesh(), Matrix.Scale(1.2, 4))
        self.assertEqual(self.use(ob), {'FINISHED'})
        self.assertAlmostEqual(TC.uniform_scale(self.template().items[0][1]), 1.2, places=5)
        self.assertAlmostEqual(self.s.casing_length, TUBE_LEN * 1.2, places=3)

    def test_unevenly_scaled_or_mirrored_part_is_refused_both_ways(self):
        e, a, b, f = make_node(self.sc)
        stretched = part(self.sc, "Stretched", tube_mesh(), f @ Matrix.Translation((0, 0, -1.6))
                         @ Matrix.Diagonal((1.0, 1.0, 1.3, 1.0)))
        self.assertEqual(self.use(stretched), {'CANCELLED'})            # automatic
        self.assertEqual(self.use(e, stretched), {'CANCELLED'})         # copied
        mirrored = part(self.sc, "Mirrored", tube_mesh(), f @ Matrix.Translation((0, 0, -1.6))
                        @ Matrix.Diagonal((-1.0, 1.0, 1.0, 1.0)))
        self.assertEqual(self.use(e, mirrored), {'CANCELLED'})
        self.assertFalse(self.s.casing)

    def test_more_than_one_part_is_refused(self):
        e, a, b, f = make_node(self.sc)
        parts = casing_on(self.sc, f, at=(-5.8, -1.6, 3.2))
        self.assertEqual(self.use(e, *parts), {'CANCELLED'})
        self.assertEqual(self.use(*parts), {'CANCELLED'})
        self.assertFalse(self.s.casing)

    def test_also_with_the_two_teleporters_selected(self):
        e, a, b, f = make_node(self.sc)
        self.assertEqual(self.use(a, b, *casing_on(self.sc, f)), {'FINISHED'})

    def test_a_part_crossing_the_zone_is_refused_by_name(self):
        e, a, b, f = make_node(self.sc)
        cube = part(self.sc, "Crossbar", tube_mesh("bar", 0.1, 0.05, caps=False), f @ Matrix.Translation((0, 0, 1.0)))
        self.assertEqual(self.use(e, cube), {'CANCELLED'})              # copied: inside the zone
        self.assertEqual(self.use(cube), {'CANCELLED'})                 # automatic: centered on the zone
        low = casing_on(self.sc, f, at=(0.0,))                          # its lower cap at 0.4 m, in the zone
        self.assertEqual(self.use(e, *low), {'CANCELLED'})
        self.assertFalse(self.s.casing)

    def test_joined_caps_do_not_count(self):
        e, a, b, f = make_node(self.sc)
        self.assertEqual(self.use(e, *casing_on(self.sc, f)), {'FINISHED'})
        tm = self.template()
        zc, zh = tm.zone
        low = tm.placed(Matrix.Identity(4), 0, "low", shift=-4.4)[0]    # span -6.0..1.25: its upper cap 0.85
        TC.mark_joined([low])
        self.assertTrue(TC.crossing(low, Matrix.Identity(4), zc, zh))  # alone: its cap is in the zone
        main = tm.placed(Matrix.Identity(4), 0, "main")[0]               # -1.6..5.65 holds that end
        TC.mark_joined([low, main])
        self.assertTrue(low.joined[1])
        self.assertFalse(TC.crossing(low, Matrix.Identity(4), zc, zh))

    def test_unmeasured_teleporter_and_missing_parts(self):
        e, a, b, f = make_node(self.sc)
        self.assertEqual(self.use(e), {'CANCELLED'})                    # no part
        parts = casing_on(self.sc, f)
        self.assertEqual(self.use(e, *parts), {'FINISHED'})
        bpy.data.objects.remove(parts[0])
        with self.assertRaises(ValueError):
            self.template()
        self.s.casing = False
        self.assertIsNone(self.template())


class Planning(Base):
    def plan(self, path, continuous=False, max_len=10.0, pattern='STAGGERED', roll=0.0, ends=True, stagger=False):
        tm = self.template()
        node, _r, height, shortest = CT.aligned_maker((1, 1, 1), SOCK, pattern, roll, CT.NODE_GAP, 5.442)
        pts = [Vector(p) for p in path]
        sb = [pts[0] - (pts[1] - pts[0]).normalized() * 1.0, pts[0] + (pts[1] - pts[0]).normalized() * 0.6] \
            if ends else []
        eb = [pts[-1] + (pts[-2] - pts[-1]).normalized() * 0.6] if ends else []
        nodes, pieces = TC.plan_cased_run(pts, max_len, node, height, shortest, tm, SOCK, sb, eb, continuous,
                                          stagger=stagger)
        return tm, pts, nodes, pieces, height

    def along(self, p, a, t):
        return [(p.m @ Vector(c) - a).dot(t) for c in TC._corners(p)]

    def test_straight_run_cables_within_the_length_and_nothing_in_any_zone(self):
        self.set_example()
        for pattern in ('STAGGERED', 'ZIGZAG'):
            tm, pts, nodes, pieces, h = self.plan([(0, 0, 3), (60, 0, 3)], pattern=pattern)
            self.assertTrue(nodes)
            self.assertLessEqual(max(CT.cable_lengths(pts[0], nodes, pts[-1])), 10.0 + 1e-4)
            self.assertEqual(len(pieces), len(nodes))
            self.assert_clear(pieces, nodes)
            t = Vector((1, 0, 0))
            lo = min(min(self.along(p, pts[0], t)) for p in pieces)
            hi = max(max(self.along(p, pts[0], t)) for p in pieces)
            self.assertGreaterEqual(lo, 0.6 + TC.END_CLEAR - 1e-4)       # clear of the start teleporter's body
            self.assertLessEqual(hi, 60 - 0.6 - TC.END_CLEAR + 1e-4)
            self.assert_unscaled(pieces)

    def test_bend_has_no_node_and_casings_stop_at_the_outer_corner(self):
        self.set_example()
        path = [(0, 0, 3), (40, 0, 3), (40, 30, 3)]
        tm, pts, nodes, pieces, h = self.plan(path)
        mids = [(n[2] + n[3]) / 2 for n in nodes]
        for m in mids:
            self.assertGreater((m - pts[1]).length, TC.ZONE_ROOM)
        self.assertLessEqual(max(CT.cable_lengths(pts[0], nodes, pts[-1])), 10.0 + 1e-4)
        over = tm.radius * math.tan(math.pi / 4)
        t0 = Vector((1, 0, 0))
        leg0 = [p for p in pieces if abs(p.world_axis().dot(t0)) > 0.9]
        self.assertLessEqual(max(max(self.along(p, pts[0], t0)) for p in leg0), 40 + over + 1e-4)
        self.assert_clear(pieces, nodes)
        self.assert_unscaled(pieces)

    def test_continuous_covers_each_leg_without_gaps(self):
        self.set_example()
        path = [(0, 0, 3), (45, 0, 3), (45, 38, 3)]
        tm, pts, nodes, pieces, h = self.plan(path, continuous=True, max_len=10.0)
        _tm, _p, _n, alone, _h = self.plan(path, continuous=False, max_len=10.0)
        self.assertGreaterEqual(len(pieces), len(alone))
        self.assert_clear(pieces, nodes)
        for k, (a, b) in enumerate(zip(pts, pts[1:])):
            t = (b - a).normalized()
            spans = sorted((min(z), max(z)) for z in (self.along(p, a, t) for p in pieces
                                                       if abs(p.world_axis().dot(t)) > 0.99))
            self.assertTrue(spans)
            at = spans[0][1]
            for s0, s1 in spans[1:]:
                self.assertLessEqual(s0, at + 0.06, (k, s0, at))
                at = max(at, s1)
        self.assert_unscaled(pieces)
        # a long Length leaves gaps between node casings that Continuous fills with whole, overlapping copies
        tm, pts, nodes, pieces, h = self.plan([(0, 0, 3), (80, 0, 3)], continuous=True, max_len=25.0)
        fills = [p for p in pieces if p.node is None]
        self.assertTrue(fills)
        self.assert_unscaled(pieces)
        self.assert_clear(pieces, nodes)
        t = Vector((1, 0, 0))
        spans = sorted((min(z), max(z)) for z in (self.along(p, pts[0], t) for p in pieces))
        for s0, s1 in spans:
            self.assertAlmostEqual(s1 - s0, TUBE_LEN, places=3)          # every piece whole
        for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
            self.assertLessEqual(b0, a1 + 1e-4)                          # touching or overlapping: no gap

    def test_no_piece_is_ever_scaled_unevenly(self):
        """user, 2026-12-09: straight, bent and Continuous runs, both patterns, a part at 1x and one at 1.25x."""
        for k in (1.0, 1.25):
            self.setUp()
            e, a, b, f = make_node(self.sc)
            ob = part(self.sc, "P", tube_mesh(), f @ Matrix.Translation((0, 0, -1.6 * k)) @ Matrix.Scale(k, 4))
            self.assertEqual(self.use(e, ob), {'FINISHED'})
            for pattern in ('STAGGERED', 'ZIGZAG'):
                for path in ([(0, 0, 3), (70, 0, 3)], [(0, 0, 3), (40, 0, 3), (40, 35, 3)],
                             [(0, 0, 3), (30, 0, 3), (30, 30, 3), (0, 45, 3)]):
                    for cont in (False, True):
                        for ml in (10.0, 22.0):
                            try:
                                _tm, _pts, nodes, pieces, _h = self.plan(path, continuous=cont, max_len=ml,
                                                                         pattern=pattern,
                                                                         stagger=pattern == 'STAGGERED')
                            except ValueError:
                                continue                                 # refused plans build nothing
                            self.assert_unscaled(pieces, k)
                            self.assert_clear(pieces, nodes)

    def test_a_piece_at_a_limit_slides_back_whole_or_is_refused(self):
        self.set_example()
        tm = self.template()                                            # the tube spans -1.6..5.65 in its frame
        I = Matrix.Identity(4)
        p = tm.placed(I, 1, "n", clip=(-10.0, 4.0))[0]                  # runs 1.65 past the limit: slid back
        z = [(p.m @ Vector(c)).z for c in TC._corners(p)]
        self.assertAlmostEqual(max(z), 4.0, places=4)
        self.assertAlmostEqual(max(z) - min(z), TUBE_LEN, places=4)
        p = tm.placed(I, 1, "n", clip=(0.0, 10.0))[0]                   # the other way
        z = [(p.m @ Vector(c)).z for c in TC._corners(p)]
        self.assertAlmostEqual(min(z), 0.0, places=4)
        self.assert_unscaled([p])
        with self.assertRaises(ValueError):                             # no room for the whole piece
            tm.placed(I, 1, "n", clip=(-1.0, 5.0))
        self.assertEqual(tm.placed(I, None, "fill", clip=(-1.0, 5.0)), [])   # a fill is just left out

    def test_short_gap_gets_one_centered_copy(self):
        self.set_example()
        tm = self.template()
        lim = [(0.0, 100.0)]
        cover = [[(10.0, 10.0 + TUBE_LEN), (20.0, 20.0 + TUBE_LEN)]]     # a 2.75 m gap between them
        t = Vector((1, 0, 0))
        node, _r, height, shortest = CT.aligned_maker((1, 1, 1), SOCK, 'ZIGZAG', 0.0, CT.NODE_GAP, 5.442)
        nd = node(Vector((50, 0, 3)), t, 1)
        fr = TC.node_frame(nd[0], nd[1], SOCK)
        out = TC._fills(tm, [Vector((0, 0, 3)), Vector((100, 0, 3))], [t], lim, cover, [(0, 13.0), (0, 23.0)],
                        [fr, fr], [], node, SOCK, [])
        self.assertEqual(len(out), 1)
        z = self.along(out[0], Vector((0, 0, 3)), t)
        self.assertAlmostEqual((min(z) + max(z)) / 2, (10.0 + TUBE_LEN + 20.0) / 2, places=3)
        self.assert_unscaled(out)

    def test_too_short_for_the_casing_is_explained(self):
        self.set_example()
        with self.assertRaises(ValueError) as cm:
            self.plan([(0, 0, 3), (60, 0, 3)], max_len=3.0)
        self.assertIn("casing", str(cm.exception))

    def test_roll_turns_the_casing_with_the_node(self):
        self.set_example()
        tm, pts, nodes, pieces, h = self.plan([(0, 0, 3), (30, 0, 3)], roll=math.radians(30))
        f = TC.node_frame(nodes[0][0], nodes[0][1], SOCK)
        mine = [p for p in pieces if p.node == 1]
        rel = f.inverted() @ mine[0].m
        self.assertLess(sum((rel.to_3x3()[i] - Matrix.Identity(3)[i]).length for i in range(3)), 1e-4)


class Building(Base):
    def chain(self, align=True, continuous=False):
        self.set_example()
        self.s.tele_align, self.s.casing_continuous = align, continuous
        a = T.portal(self.sc, "T0", (100, 0, 0))
        b = T.portal(self.sc, "T1", (150, 0, 0), (math.pi / 2, 0, math.pi))
        T.pick(self.sc, b, a)
        bpy.context.view_layer.update()
        return bpy.ops.object.zk_twine_tele_chain()

    def test_button_builds_nodes_with_casings_parented_to_their_node(self):
        self.assertEqual(self.chain(), {'FINISHED'})
        bpy.context.view_layer.update()
        made = [o for o in self.sc.objects if o.get("zk_casing")]
        nodes = [o for o in self.sc.objects if o.type == 'EMPTY' and o.get("twine_node") and o.name != "N"]
        self.assertTrue(nodes)
        self.assertEqual(len(made), len(nodes))
        self.assertTrue(all(o.parent in nodes for o in made))
        for o in made:
            for v in o.matrix_world.to_scale():
                self.assertAlmostEqual(v, 1.0, places=4)
        for o in made:
            self.assertEqual(o.data.name, "TUBE")                        # a copy sharing the part's mesh
            self.assertEqual(o["ObjectID"], "CORRIDOR_WATER")
        lines = [o for o in self.sc.objects if o.get("ObjectID") == "U_PORTALLINE"]
        self.assertTrue(lines)

    def test_upright_nodes_get_one_whole_casing_each(self):
        self.assertEqual(self.chain(align=False), {'FINISHED'})
        made = [o for o in self.sc.objects if o.get("zk_casing")]
        nodes = [o for o in self.sc.objects if o.type == 'EMPTY' and o.get("twine_node") and o.name != "N"]
        self.assertEqual(len(made), len(nodes))
        for o in made:
            for v in o.matrix_world.to_scale():
                self.assertAlmostEqual(v, 1.0, places=4)

    def test_casing_on_without_one_set_is_refused(self):
        self.s.casing, self.s.tele_align = True, True
        a = T.portal(self.sc, "T0", (0, 0, 0))
        b = T.portal(self.sc, "T1", (50, 0, 0), (math.pi / 2, 0, math.pi))
        T.pick(self.sc, b, a)
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'CANCELLED'})
        self.assertFalse([o for o in self.sc.objects if o.get("twine_node")])

    def test_casing_off_is_unchanged(self):
        self.set_example()
        self.s.casing, self.s.tele_align = False, True
        a = T.portal(self.sc, "T0", (100, 0, 0))
        b = T.portal(self.sc, "T1", (150, 0, 0), (math.pi / 2, 0, math.pi))
        T.pick(self.sc, b, a)
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'FINISHED'})
        self.assertFalse([o for o in self.sc.objects if o.get("zk_casing")])


class DrawChain(Base):
    def test_draw_chain_with_a_bend_builds_cased_nodes_off_the_bend(self):
        import test_twine_chain_draw_1204 as D
        e, parts = self.set_example()
        self.s.tele_align, self.s.casing_continuous = True, True
        T.portal(self.sc, "T0", (100, 0, 0))
        bpy.context.view_layer.update()
        f = D.fake_tool()
        self.assertTrue(f._setup(bpy.context))
        for point, name in (((100, 0, 0), "T0"), ((140, 0, 0), None), ((140, 30, 0), None)):
            f._add(bpy.context, Vector(point), name)
        plan = f.plan
        self.assertIsNotNone(plan, f.error)
        self.assertTrue(plan["casing"])
        bend = plan["path"][1]
        for nd in plan["nodes"]:
            self.assertGreater(((nd[2] + nd[3]) / 2 - bend).length, TC.ZONE_ROOM)
        self.assertEqual(f.modal(bpy.context, D.event('RET')), {'FINISHED'})
        made = [o for o in self.sc.objects if o.get("zk_casing")]
        self.assertEqual(len(made), len(plan["casing"]))
        self.assertIn("casing", f.said[-1])


class Overhead(Base):
    def test_meshes_are_read_once_and_far_pieces_skip_the_triangle_test(self):
        self.set_example()
        tm = self.template()
        node, _r, height, shortest = CT.aligned_maker((1, 1, 1), SOCK, 'STAGGERED', 0.0, CT.NODE_GAP, 5.442)
        before = dict(TC._stats)
        nodes, pieces = TC.plan_cased_run([Vector((0, 0, 0)), Vector((200, 0, 0))], 10.0, node, height, shortest, tm,
                                          SOCK, continuous=True)
        self.assertEqual(TC._stats["mesh_reads"], before["mesh_reads"])  # cached by Use as Casing
        tests = TC._stats["zone_tests"] - before["zone_tests"]
        tris = TC._stats["tri_tests"] - before["tri_tests"]
        per = len(TC.triangles(pieces[0].src))
        self.assertLess(tris / per, tests / 3)                          # most pairs end at the sphere check
        self.assertGreater(len(nodes), 15)

    def test_no_handlers_or_timers_added(self):
        h = (len(bpy.app.handlers.depsgraph_update_post), len(bpy.app.handlers.load_post))
        self.set_example()
        self.assertEqual(h, (len(bpy.app.handlers.depsgraph_update_post), len(bpy.app.handlers.load_post)))


if __name__ == "__main__":
    unittest.main()
