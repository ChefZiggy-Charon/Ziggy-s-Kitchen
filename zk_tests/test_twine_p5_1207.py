"""Cooking Twine P5 (2026-12-07): Roll Pipe and Repair.
- Roll Pipe: ends, length and axis unmoved, only Up turns; adds up; 360 = none; pipes only; kept by Subdivide,
  Split, the Sieve's split and a save / reload
- Repair: loose ends (free controls, as after an import) reattach by cable type and follow; attached ends are left
  alone; stacked devices are reported unless the end remembers one; teleport sockets take one cable; reach; joints
- roll given back to a pipe that carries its exported Up as its own rotation (what Base Builder's import leaves);
  with ZK_BB = a folder holding no_mans_sky_base_builder, the real Base Builder import is run
- nothing registered in the background
Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen)."""
import math
import os
import sys
import tempfile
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
    from ziggys_kitchen import sieve as SV  # noqa: E402
except Exception:
    zk = None


def update():
    bpy.context.view_layer.update()


def device(name, loc=(0, 0, 0), pid="U_TRANSISTOR1"):
    ob = bpy.data.objects.new(name, bpy.data.meshes.new(name))
    ob["ObjectID"] = pid
    ob.location = loc
    bpy.context.scene.collection.objects.link(ob)
    update()
    return ob


def pick(*obs):
    for o in bpy.context.scene.objects:
        o.select_set(False)
    for o in obs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = obs[-1]


def cable(a, b, pid="U_PIPELINE"):
    line, s, e = CR.connect(bpy.context.scene, pid, Vector(a), Vector(b))
    update()
    return line, s, e


def sock(dev, kind, i=0):
    p = CT.device_sockets(CR.load_sockets(), dev, kind)[i][0]
    return dev.matrix_world @ p


def axes(line):
    update()
    M = line.matrix_world
    return M.translation.copy(), M.col[1].to_3d(), M.col[2].to_3d()


def angle_about(axis, a, b):
    return math.degrees(math.atan2(a.cross(b).dot(axis.normalized()), a.dot(b)))


@unittest.skipIf(zk is None, "add-on not importable")
class P5(unittest.TestCase):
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

    def assertVec(self, a, b, tol=1e-5):
        self.assertLess((Vector(a) - Vector(b)).length, tol, "%s != %s" % (tuple(a), tuple(b)))

    # ---------------------------------------------------------------- Roll Pipe
    def test_roll_turns_up_only(self):
        for end in ((4, 2, 1), (1, 1, 5), (-3, 0, -1)):
            line, s, e = cable((1, 1, 1), end)
            p0, y0, z0 = axes(line)
            s0, e0 = s.location.copy(), e.location.copy()
            pick(line)
            self.assertEqual(bpy.ops.object.zk_twine_roll(angle=30), {'FINISHED'})
            p, y, z = axes(line)
            self.assertVec(p, p0)
            self.assertVec(z, z0)
            self.assertVec(s.location, s0)
            self.assertVec(e.location, e0)
            self.assertAlmostEqual(angle_about(z0, y0, y), 30, places=3)
            self.assertAlmostEqual(y.length, 1, places=5)

    def test_roll_adds_up_and_full_turn_removes(self):
        line, s, e = cable((0, 0, 0), (3, 1, 0))
        y0 = axes(line)[1]
        pick(s)                                                  # an end selects its pipe
        for _ in range(3):
            bpy.ops.object.zk_twine_roll(angle=90)
        self.assertAlmostEqual(CR.get_roll(line), -90, places=3)
        bpy.ops.object.zk_twine_roll(angle=90)
        self.assertNotIn(CR.ROLL_NAME, line.constraints)
        self.assertVec(axes(line)[1], y0)

    def test_roll_follows_moved_end(self):
        line, s, e = cable((0, 0, 0), (3, 0, 0))
        CR.set_roll(line, 45)
        e.location = (0, 4, 1)
        p, y, z = axes(line)
        self.assertVec(z, (0, 4, 1), 1e-4)
        CR.set_roll(line, 0)
        self.assertAlmostEqual(angle_about(z, axes(line)[1], y), 45, places=3)

    def test_roll_pipes_only(self):
        line, _s, _e = cable((0, 0, 0), (3, 0, 0), "U_POWERLINE")
        pick(line)
        self.assertEqual(bpy.ops.object.zk_twine_roll(angle=90), {'CANCELLED'})
        self.assertNotIn(CR.ROLL_NAME, line.constraints)

    def test_subdivide_and_split_keep_roll(self):
        for fn in (CR.divide, CR.split):
            line, _s, _e = cable((0, 0, 0), (6, 2, 1))
            CR.set_roll(line, 60)
            y0 = axes(line)[1]
            new = fn(bpy.context.scene, line)[0]
            for ob in (line, new):
                self.assertAlmostEqual(CR.get_roll(ob), 60, places=3)
                self.assertVec(axes(ob)[1], y0, 1e-4)

    def test_new_cable_does_not_copy_a_roll(self):
        line, _s, _e = cable((0, 0, 0), (6, 0, 0))
        CR.set_roll(line, 60)
        s, e = (CR.new_control(bpy.context.scene, n, p) for n, p in (("a", (0, 2, 0)), ("b", (6, 2, 0))))
        new = CR.make_line(bpy.context.scene, "U_PIPELINE", s, e, like=line)
        self.assertEqual(CR.get_roll(new), 0)

    def test_sieve_split_keeps_roll(self):
        line, _s, _e = cable((0, 0, 0), (9, 3, 1))
        CR.set_roll(line, -45)
        y0 = axes(line)[1]
        new = SV.split_line(bpy.context.scene, line, 3)
        for ob in [line] + new:
            self.assertAlmostEqual(CR.get_roll(ob), -45, places=3)
            self.assertVec(axes(ob)[1], y0, 1e-4)

    # ---------------------------------------------------------------- Repair
    def loose(self, pid="U_PIPELINE", kind="PIPE", dev_pid="U_EXTRACTOR_S", off=0.0):
        a = device("A", (0, 0, 0), dev_pid)
        b = device("B", (8, 0, 0), dev_pid)
        wa, wb = sock(a, kind), sock(b, kind)
        line, s, e = cable(wa + Vector((off, 0, 0)), wb + Vector((0, off, 0)), pid)
        return a, b, line, s, e

    def repair(self, *obs, **kw):
        pick(*obs)
        update()
        return CT.repair_cables(bpy.context, CT.selected_cables(bpy.context), kw.get("mode", 'BOUND'),
                                kw.get("reach", CT.REPAIR_REACH))

    def check_follows(self, kind, dev, ctrl):
        dev.location.z += 2.5
        update()
        self.assertVec(ctrl.matrix_world.translation, sock(dev, kind), 1e-4)

    def test_repair_loose_ends_of_every_type(self):
        for pid, kind, dev_pid in (("U_POWERLINE", "POWER", "U_TRANSISTOR1"),
                                   ("U_PIPELINE", "PIPE", "U_EXTRACTOR_S"),
                                   ("U_PORTALLINE", "TELEPORT", "U_MINIPORTAL"),
                                   ("U_BYTEBEATLINE", "BYTEBEAT", "BYTEBEAT")):
            for off in (0.0, 0.1):                 # on the socket but not tied (an import), and 10 cm off
                bpy.ops.wm.read_factory_settings(use_empty=True)
                a, b, line, s, e = self.loose(pid, kind, dev_pid, off)
                r = self.repair(line)
                self.assertEqual((r["bound"], r["ambiguous"], r["missing"]), (2, [], []), (pid, off, r))
                self.assertEqual((s["snapped_to"], e["snapped_to"]), ("A", "B"))
                self.check_follows(kind, a, s)
                self.check_follows(kind, b, e)

    def test_repair_leaves_attached_ends_alone(self):
        for mode in ('BOUND', 'LIGHT', 'FREE'):
            bpy.ops.wm.read_factory_settings(use_empty=True)
            _a, _b, line, _s, _e = self.loose()
            self.assertEqual(self.repair(line, mode=mode)["bound"], 2)
            r = self.repair(line, mode=mode)
            self.assertEqual((r["bound"], r["attached"]), (0, 2), mode)

    def test_repair_after_save_and_reload(self):
        a, b, line, s, e = self.loose()
        CR.set_roll(line, 30)
        name = line.name
        path = os.path.join(tempfile.mkdtemp(), "p5.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        line = bpy.data.objects[name]
        self.assertAlmostEqual(CR.get_roll(line), 30, places=3)
        pick(line)
        self.assertEqual(bpy.ops.object.zk_twine_repair(), {'FINISHED'})
        a = bpy.data.objects["A"]
        s = bpy.data.objects[line["start_control"]]
        self.assertEqual(s["snapped_to"], "A")
        self.check_follows("PIPE", a, s)
        name = s.name
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        s = bpy.data.objects[name]
        self.check_follows("PIPE", bpy.data.objects["A"], s)

    def test_repair_end_pulled_off_its_device(self):
        a, _b, line, s, _e = self.loose()
        self.repair(line)
        s.animation_data_clear()
        s.location += Vector((0, 0, 0.1))
        self.assertEqual(self.repair(line)["bound"], 1)
        self.check_follows("PIPE", a, s)

    def test_repair_stacked_devices(self):
        a, _b, line, s, _e = self.loose()
        device("A2", (0, 0, 0), "U_EXTRACTOR_S")
        here = s.location.copy()
        r = self.repair(line)
        self.assertEqual((r["bound"], r["ambiguous"]), (1, [line.name]))
        self.assertNotIn("snapped_to", s)
        self.assertVec(s.location, here)
        s["snapped_to"] = "A"                                     # what plain Base Builder's connect remembers
        r = self.repair(line)
        self.assertEqual((r["bound"], r["ambiguous"]), (1, []))
        self.assertEqual(s["snapped_to"], "A")
        self.check_follows("PIPE", a, s)

    def test_repair_hidden_device_is_not_a_candidate(self):
        _a, _b, line, s, _e = self.loose()
        device("A2", (0, 0, 0), "U_EXTRACTOR_S").hide_set(True)
        r = self.repair(line)
        self.assertEqual((r["bound"], r["ambiguous"]), (2, []))
        self.assertEqual(s["snapped_to"], "A")

    def test_repair_reach_and_joints(self):
        _a, _b, line, s, e = self.loose(off=0.5)
        r = self.repair(line)
        self.assertEqual((r["bound"], r["missing"]), (0, [line.name, line.name]))
        self.assertEqual(self.repair(line, reach=0.6)["bound"], 2)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        _a, _b, line, s, e = self.loose()
        new, mid = CR.divide(bpy.context.scene, line)
        r = self.repair(line, new)
        self.assertEqual((r["bound"], r["missing"]), (2, []))
        self.assertNotIn("snapped_to", mid)

    def test_repair_teleport_socket_takes_one(self):
        a, _b, line, _s, _e = self.loose("U_PORTALLINE", "TELEPORT", "U_MINIPORTAL")
        self.repair(line)
        c = device("C", (0, 8, 0), "U_MINIPORTAL")
        other, s2, _e2 = cable(sock(a, "TELEPORT"), sock(c, "TELEPORT"), "U_PORTALLINE")
        r = self.repair(other)
        self.assertEqual((r["bound"], r["taken"]), (1, [other.name]))
        self.assertNotIn("snapped_to", s2)

    def test_repair_never_makes_a_zero_length_cable(self):
        a = device("A", (0, 0, 0), "U_EXTRACTOR_S")
        w = sock(a, "PIPE")
        line, _s, _e = cable(w + Vector((0.05, 0, 0)), w - Vector((0.05, 0, 0)))
        self.assertEqual(self.repair(line)["bound"], 1)
        self.assertGreater(CR.line_length(line), 0.01)

    def test_repair_operator_with_nothing_selected(self):
        self.assertEqual(bpy.ops.object.zk_twine_repair(), {'CANCELLED'})

    # ---------------------------------------------------------------- imported roll
    def as_imported(self, line):
        """Leave the line as Base Builder's import does: its rotation holds the exported Up, then it is rigged again."""
        update()
        M = line.matrix_world.copy()
        _l, rot, _s = M.decompose()
        line.constraints.remove(line.constraints[CR.ROLL_NAME]) if CR.ROLL_NAME in line.constraints else None
        line.rotation_euler = rot.to_euler()
        update()

    def test_imported_roll_is_given_back(self):
        for roll in (90.0, -30.0, 179.0):
            line, _s, _e = cable((1, 0, 0), (4, 2, 3))
            CR.set_roll(line, roll)
            y0 = axes(line)[1]
            self.as_imported(line)
            r = self.repair(line)
            self.assertEqual(r["rolled"], 1)
            self.assertVec(axes(line)[1], y0, 1e-4)

    def test_imported_roll_turned_back_to_none_stays_none(self):
        line, _s, _e = cable((1, 0, 0), (4, 2, 3))
        CR.set_roll(line, 70)
        self.as_imported(line)
        pick(line)
        bpy.ops.object.zk_twine_roll(angle=-70)
        self.assertAlmostEqual(CR.get_roll(line), 0, places=3)
        self.assertEqual(self.repair(line)["rolled"], 0)
        self.assertAlmostEqual(CR.get_roll(line), 0, places=3)

    def test_imported_roll_survives_ends_being_moved_by_repair(self):
        _a, _b, line, _s, _e = self.loose(off=0.1)
        CR.set_roll(line, 70)
        self.as_imported(line)
        r = self.repair(line)
        self.assertEqual((r["bound"], r["rolled"]), (2, 1))
        self.assertAlmostEqual(CR.get_roll(line), 70, places=2)

    def test_own_pipes_never_gain_a_roll(self):
        for end in ((0, 0, 4), (0, 0, -4), (4, 0, 0), (0, 4, 0), (1, 2, 3)):
            line, _s, _e = cable((0, 0, 0), end)
            self.assertEqual(self.repair(line)["rolled"], 0, end)
            self.assertEqual(CR.get_roll(line), 0)

    # ---------------------------------------------------------------- overhead
    def test_nothing_in_the_background(self):
        h = bpy.app.handlers
        count = lambda: [len(getattr(h, n)) for n in ("depsgraph_update_post", "load_post", "undo_post", "save_pre")]
        before = count()
        _a, _b, line, _s, _e = self.loose()
        pick(line)
        bpy.ops.object.zk_twine_roll(angle=45)
        bpy.ops.object.zk_twine_repair()
        self.assertEqual(count(), before)


BB = os.environ.get("ZK_BB")


@unittest.skipIf(zk is None or not BB, "set ZK_BB to run Base Builder's own import")
class RealBaseBuilder(unittest.TestCase):
    def tearDown(self):
        zk.unregister()

    def test_export_import_repair(self):
        sys.path.insert(0, BB)
        import no_mans_sky_base_builder  # noqa: F401
        from no_mans_sky_base_builder.builder import get_builder
        from no_mans_sky_base_builder.builder.builder import Builder
        Builder.get_obj_path = lambda self, oid: None          # no draco in the pip wheel: cube meshes

        def fresh():
            bpy.ops.wm.read_factory_settings(use_empty=True)
            if not hasattr(bpy.types.Scene, "ziggys_kitchen"):
                zk.register()
            builder = get_builder()
            builder.clear_caches()
            return builder

        def pipe(data):
            return next(o for o in data["Objects"] if "PIPELINE" in o["ObjectID"])

        def devices():
            for name, at in (("A", (0, 0, 0)), ("B", (8, 3, 2))):
                d = device(name, at, "U_EXTRACTOR_S")
                d["Timestamp"], d["UserData"] = 0, 0
            return bpy.data.objects["A"], bpy.data.objects["B"]

        builder = fresh()
        a, b = devices()
        line, _s, _e = cable(sock(a, "PIPE"), sock(b, "PIPE"))
        CR.set_roll(line, 70)
        update()
        data = builder.serialise()
        want = pipe(data)
        builder = fresh()
        builder.deserialise_from_data(dict(data, Objects=[want]))
        devices()
        line = next(o for o in bpy.context.scene.objects if CT.object_id(o) == "U_PIPELINE")
        update()
        lost = pipe(builder.serialise())
        r = self.repair_one(line)
        self.assertEqual((r["bound"], r["rolled"]), (2, 1), r)
        got = pipe(builder.serialise())
        for key in ("Position", "Up", "At"):
            self.assertLess(max(abs(x - y) for x, y in zip(want[key], got[key])), 1e-4, (key, want[key], got[key]))
        print("\nUp drift without Repair: %.3f" % max(abs(x - y) for x, y in zip(want["Up"], lost["Up"])))

    def repair_one(self, line):
        pick(line)
        return CT.repair_cables(bpy.context, [line], 'BOUND')


if __name__ == "__main__":
    unittest.main()
