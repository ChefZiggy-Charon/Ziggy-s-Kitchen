"""Cooking Twine round 3 (user, 2026-12-02, on 0.12.17): new cables never copy another cable's mesh (a Base Builder
cable's connector ends came along); the pipe is two parallel round tubes with a collar every 0.25 m; ByteBeat and
teleport are darker. Needs bpy; ZK_ADDON = the add-on folder."""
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
except Exception:
    zk = None


def zs(me):
    return sorted({round(v.co.z, 5) for v in me.vertices})


@unittest.skipIf(zk is None, "add-on not importable")
class TwineRound3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        zk.register()

    @classmethod
    def tearDownClass(cls):
        zk.unregister()

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.sc = bpy.context.scene

    def _bb_cable(self, pid):
        """A stand-in for Base Builder's cable in the user's scene: its own mesh with connector-like ends."""
        me = bpy.data.meshes.new("bb_cable_mesh")
        me.from_pydata([(0.2, 0, 0), (0, 0.2, 0), (-0.2, 0, 0), (0, -0.2, 0)] * 2 + [(0.3, 0.3, 1.2)], [], [])
        ob = bpy.data.objects.new("bb_" + pid, me)
        ob["ObjectID"] = pid
        self.sc.collection.objects.link(ob)
        return ob

    # ------------------------------------------------------------ no connectors
    def test_a_new_cable_never_keeps_the_copied_cables_mesh(self):
        for pid in CR.LINE_IDS:
            bb = self._bb_cable(pid)
            line, _a, _b = CR.connect(self.sc, pid, (0, 0, 0), (3, 0, 0), like=bb)
            self.assertIsNot(line.data, bb.data, pid)
            self.assertTrue(line.data.name.startswith("twine_shape_%s" % pid), (pid, line.data.name))
            self.assertTrue(all(m is not None for m in line.data.materials), pid)
            self.assertEqual(line["ObjectID"], pid)                    # still a part Base Builder exports

    def test_segments_with_a_copied_cable_use_our_shape_too(self):
        bb = self._bb_cable("U_POWERLINE")
        lines, _c = CR.connect_segments(self.sc, "U_POWERLINE", (0, 0, 0), (9, 0, 0), 3.0, like=bb)
        self.assertEqual(len(lines), 3)
        for ln in lines:
            self.assertIs(ln.data, lines[0].data)
            self.assertIsNot(ln.data, bb.data)

    def test_subdivide_and_split_keep_our_shape(self):
        line, _a, _b = CR.connect(self.sc, "U_POWERLINE", (0, 0, 0), (4, 0, 0))
        new, _m = CR.divide(self.sc, line)
        self.assertIs(new.data, line.data)
        new2, _m1, _m2 = CR.split(self.sc, new)
        self.assertTrue(new2.data.name.startswith("twine_shape_U_POWERLINE"))

    def test_power_is_a_round_line_as_thick_as_teleport(self):
        p = CR.connect(self.sc, "U_POWERLINE", (0, 0, 0), (3, 0, 0))[0].data
        t = CR.connect(self.sc, "U_PORTALLINE", (0, 1, 0), (3, 1, 0))[0].data
        wp = max(v.co.x for v in p.vertices) - min(v.co.x for v in p.vertices)
        wt = max(v.co.x for v in t.vertices) - min(v.co.x for v in t.vertices)
        self.assertAlmostEqual(wp, wt, delta=0.01)
        self.assertEqual([round(c, 2) for c in p.materials[0].diffuse_color[:3]], [0.02, 0.09, 0.52])

    # ------------------------------------------------------------ pipe
    def test_the_pipe_is_two_parallel_round_tubes(self):
        me = CR.connect(self.sc, "U_PIPELINE", (0, 0, 0), (2.0, 0, 0))[0].data
        r = CR.PIPE_TUBE_R
        # the tube walls: vertices at the tube radius from either center, at the ends
        hits = {1: 0, -1: 0}
        for v in me.vertices:
            for s in (1, -1):
                d = math.hypot(v.co.x - s * CR.PIPE_TUBE_X, v.co.y)
                if abs(d - r) < 1e-6:
                    hits[s] += 1
        self.assertGreaterEqual(hits[1], 32)
        self.assertEqual(hits[1], hits[-1])
        # round: the tube's section has 16 sides, not a flat chamfered band of 8 corners
        ring = [v for v in me.vertices if abs(v.co.z) < 1e-6 and abs(math.hypot(v.co.x - CR.PIPE_TUBE_X, v.co.y) - r) < 1e-6]
        self.assertEqual(len(ring), 16)
        xs = [v.co.x for v in me.vertices]
        self.assertAlmostEqual(max(xs) - min(xs), 2 * (CR.PIPE_TUBE_X + CR.PIPE_COLLAR_R), delta=1e-4)
        self.assertLess(max(xs) - min(xs), 0.45)

    def test_a_collar_every_quarter_meter(self):
        for length, spans in ((1.0, 4), (2.0, 8), (3.0, 12), (9.5, 38)):
            line = CR.connect(self.sc, "U_PIPELINE", (0, 0, 0), (length, 0, 0))[0]
            zset = zs(line.data)
            # collar rings sit at k / spans; every k has a ring of vertices at (k/spans +- half thickness)
            t = CR.PIPE_COLLAR_WIDTH / length
            for k in range(1, spans):
                z = k / spans
                self.assertTrue(any(abs(zz - (z - t / 2)) < 1e-4 for zz in zset), (length, k))
            collars = [z for z in zset if z not in (0.0, 1.0)]
            self.assertEqual(len(collars), 2 * (spans - 1) + 2, length)       # inner collars, plus the two end collars' inner faces
            # the real spacing between collar centers, in meters
            self.assertAlmostEqual(length / spans, 0.25, delta=0.0001)
            self.assertAlmostEqual(line.data.vertices[0].co.z, 0.0)

    def test_the_collar_thickness_stays_about_two_centimeters(self):
        for length in (0.5, 2.0, 9.0):
            line = CR.connect(self.sc, "U_PIPELINE", (0, 0, 0), (length, 0, 0))[0]
            n = CR.pipe_count(length)
            if n > 1:
                near = sorted({round(v.co.z, 6) for v in line.data.vertices if abs(v.co.z - 1.0 / n) < 0.2 / n})
                self.assertEqual(len(near), 2, (length, near))
                width_m = (near[1] - near[0]) * n * CR.PIPE_COLLAR_EVERY
                self.assertAlmostEqual(width_m, CR.PIPE_COLLAR_WIDTH, delta=0.002)

    def test_short_pipes_get_at_least_one_span_and_shapes_are_shared_per_count(self):
        a = CR.connect(self.sc, "U_PIPELINE", (0, 0, 0), (0.1, 0, 0))[0]
        b = CR.connect(self.sc, "U_PIPELINE", (0, 1, 0), (0.2, 1, 0))[0]
        c = CR.connect(self.sc, "U_PIPELINE", (0, 2, 0), (2.0, 2, 0))[0]
        d = CR.connect(self.sc, "U_PIPELINE", (0, 3, 0), (2.05, 3, 0))[0]
        self.assertIs(a.data, b.data)
        self.assertIs(c.data, d.data)
        self.assertIsNot(a.data, c.data)

    def test_divide_refits_the_first_half(self):
        line = CR.connect(self.sc, "U_PIPELINE", (0, 0, 0), (4.0, 0, 0))[0]
        long_mesh = line.data
        new, _m = CR.divide(self.sc, line)
        self.assertIsNot(line.data, long_mesh)                      # 2 m now: its own count
        self.assertIs(line.data, new.data)
        self.assertEqual(CR.pipe_count(2.0), 8)

    def test_the_pipe_keeps_its_metal_texture(self):
        mat = CR.connect(self.sc, "U_PIPELINE", (0, 0, 0), (2, 0, 0))[0].data.materials[0]
        self.assertTrue(any(n.name == "ZK Grain" for n in mat.node_tree.nodes))

    def test_a_0_12_17_pipe_mesh_is_rebuilt_as_the_new_shape(self):
        me = bpy.data.meshes.new("twine_shape_U_PIPELINE")
        me.from_pydata([(0.1, 0, 0), (0, 0.1, 0), (-0.1, 0, 0)], [], [(0, 1, 2)])
        me["zk_shape"] = 2
        CR.refresh_shape("U_PIPELINE")
        self.assertEqual(me["zk_shape"], CR.SHAPE_VERSION)
        self.assertGreater(len(me.vertices), 100)

    # ------------------------------------------------------------ colors
    def test_bytebeat_and_teleport_are_darker_than_before(self):
        def lum(c):
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        self.assertLess(lum(CR.STYLE["U_PORTALLINE"][1]), lum((0.10, 0.85, 0.55)) * 0.7)
        self.assertLess(lum(CR.STYLE["U_BYTEBEATLINE"][1]), lum((1.00, 0.25, 0.65)) * 0.7)
        for pid in ("U_PORTALLINE", "U_BYTEBEATLINE"):
            self.assertLessEqual(CR.STYLE[pid][2], 0.3)               # less glow too, so Material Preview stays dark

    def test_older_look_is_refreshed_to_the_new_colors(self):
        old = bpy.data.materials.new("ZK Cable ByteBeat")
        old.diffuse_color = (1.0, 0.25, 0.65, 1.0)
        old["zk_look"] = 2
        CR.connect(self.sc, "U_BYTEBEATLINE", (0, 0, 0), (2, 0, 0))
        for got, want in zip(old.diffuse_color[:3], CR.STYLE["U_BYTEBEATLINE"][1][:3]):
            self.assertAlmostEqual(got, want, places=5)

    # ------------------------------------------------------------ rig unchanged
    def test_the_rig_and_exporter_values_are_unchanged(self):
        line, a, b = CR.connect(self.sc, "U_PIPELINE", (0, 0, 0), (3, 0, 0))
        bpy.context.view_layer.update()
        self.assertAlmostEqual(CR.line_length(line), 3.0, places=5)
        self.assertEqual(line["start_control"], a.name)
        self.assertEqual(len(line.animation_data.drivers), 1)


if __name__ == "__main__":
    unittest.main()
