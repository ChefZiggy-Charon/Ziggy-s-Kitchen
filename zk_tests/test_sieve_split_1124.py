"""Sieve - Split Long Cables (2026-11-24): power lines, bytebeat cables and supply
pipes longer than Max Piece are cut into equal pieces end to end; teleport cables
are left alone. Plain lines (Charon Forge / no controls), Base Builder rigged lines
(controls + drivers + TRACK_TO), parented lines, Selected Only, collision and the
cable report after a split, cut points, the panel.

Needs bpy (pip install bpy==5.3.*). ZK_ADDON=<folder> tests another copy of the add-on.
"""
import importlib
import math
import os
import sys
import unittest
from pathlib import Path

try:
    import bpy
    from mathutils import Matrix, Vector
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))


class StubLayout:
    def __init__(self):
        self.calls = []
        self.active = True
        self.enabled = True

    def panel(self, *a, **k):
        return self, None

    def __getattr__(self, name):
        def f(*a, **k):
            self.calls.append((name, a, k))
            return self
        return f


def _line_mesh():
    me = bpy.data.meshes.get("zk_test_line")
    if me is None:
        me = bpy.data.meshes.new("zk_test_line")
        h = 0.05
        v = [(x, y, z) for x in (-h, h) for y in (-h, h) for z in (0.0, 1.0)]
        me.from_pydata(v, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    return me


def _line(pid, start, vec, key="ObjectID"):
    """A line part the way the builders place one: origin at the start, own Z = the run."""
    vec = Vector(vec)
    o = bpy.data.objects.new(pid, _line_mesh())
    o[key] = pid
    o["UserData"] = 7
    bpy.context.scene.collection.objects.link(o)
    rot = vec.normalized().to_track_quat('Z', 'Y').to_matrix().to_4x4()
    o.matrix_world = Matrix.Translation(start) @ rot @ Matrix.Diagonal((1, 1, vec.length, 1))
    bpy.context.view_layer.update()
    return o


def _control(name, loc):
    me = bpy.data.meshes.get("zk_test_ctrl") or bpy.data.meshes.new("zk_test_ctrl")
    c = bpy.data.objects.new(name, me)
    c["rig_item"] = True
    c["SnapID"] = "POWER_CONTROL"
    c.location = loc
    bpy.context.scene.collection.objects.link(c)
    return c


def _ends(o):
    M = o.matrix_world
    return M.translation.copy(), M.translation + M.col[2].to_3d()


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class SplitCables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.sv = sys.modules[f"{ADDON.name}.sieve"]

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def setUp(self):
        if bpy.context.scene.ziggys_kitchen.sieve.built:
            bpy.ops.object.zk_sieve_clear()
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        self.s = bpy.context.scene.ziggys_kitchen.sieve
        self.s.split_max = 10.0
        self.s.split_selected = False
        self.s.split_preview = False
        self.s.scope = 'ALL'

    def assertVec(self, a, b, places=4):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, places=places)

    def lines(self, pid=None):
        return [o for o in bpy.context.scene.objects
                if self.sv.is_line(self.sv.part_id(o) or "") and (pid is None or self.sv.part_id(o) == pid)]


    def test_counts(self):
        f = self.sv.split_pieces
        self.assertEqual([f(10.0, 10), f(10.0005, 10), f(10.1, 10), f(20.0, 10), f(23.0, 10), f(4, 10)],
                         [1, 1, 2, 2, 3, 1])
        self.assertTrue(self.sv.splittable("U_POWERLINE"))
        self.assertTrue(self.sv.splittable("U_PIPELINE"))
        self.assertTrue(self.sv.splittable("U_BYTEBEATLINE"))
        self.assertFalse(self.sv.splittable("U_PORTALLINE"))

    def test_plain_line_split_end_to_end(self):
        S, A = Vector((1, 2, 3)), Vector((3, -22, 4))           # 22.56 m, mostly forward
        line = _line("U_POWERLINE", S, A, key="nms_id")           # Charon Forge style
        mesh = line.data
        r = bpy.ops.object.zk_sieve_split_cables()
        self.assertEqual(r, {'FINISHED'})
        pieces = self.lines()
        self.assertEqual(len(pieces), 3)
        ends = sorted((_ends(o) for o in pieces), key=lambda e: (e[0] - S).length)
        self.assertVec(ends[0][0], S)
        self.assertVec(ends[-1][1], S + A)
        for (a0, a1), (b0, _b1) in zip(ends, ends[1:]):
            self.assertVec(a1, b0)                               # end to end, no gap
        for o in pieces:
            self.assertAlmostEqual(self.sv.line_length(o), A.length / 3, places=4)
            self.assertIs(o.data, mesh)
            self.assertEqual(o["nms_id"], "U_POWERLINE")
            self.assertEqual(o["UserData"], 7)
            self.assertTrue(o.select_get())
            # the width axes are untouched
            self.assertAlmostEqual(o.matrix_world.col[0].to_3d().length, 1.0, places=5)

    def test_teleport_left_alone_and_short_lines(self):
        _line("U_PORTALLINE", (0, 0, 0), (0, -30, 0))
        _line("U_POWERLINE", (5, 0, 0), (0, -9.5, 0))
        _line("U_PIPELINE", (10, 0, 0), (0, 0, 25))
        todo, skipped = self.sv.split_plan(bpy.context)
        self.assertEqual([(self.sv.part_id(p), n) for p, n in todo], [("U_PIPELINE", 3)])
        self.assertEqual([self.sv.part_id(p) for p in skipped], ["U_PORTALLINE"])
        bpy.ops.object.zk_sieve_split_cables()
        self.assertEqual(len(self.lines("U_PORTALLINE")), 1)
        self.assertEqual(len(self.lines("U_POWERLINE")), 1)
        self.assertEqual(len(self.lines("U_PIPELINE")), 3)
        r = bpy.ops.object.zk_sieve_split_cables()
        self.assertEqual(r, {'CANCELLED'})                      # nothing left to split

    def test_max_piece_setting(self):
        _line("U_BYTEBEATLINE", (0, 0, 0), (12, 0, 0))
        self.s.split_max = 5.0
        bpy.ops.object.zk_sieve_split_cables()
        pieces = self.lines()
        self.assertEqual(len(pieces), 3)
        self.assertTrue(all(abs(self.sv.line_length(o) - 4.0) < 1e-4 for o in pieces))

    def test_selected_only(self):
        a = _line("U_POWERLINE", (0, 0, 0), (0, -30, 0))
        b = _line("U_POWERLINE", (4, 0, 0), (0, -30, 0))
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        b.select_set(True)
        self.s.split_selected = True
        todo, _ = self.sv.split_plan(bpy.context)
        self.assertEqual([p.name for p, _n in todo], [b.name])
        bpy.ops.object.zk_sieve_split_cables()
        self.assertAlmostEqual(self.sv.line_length(a), 30.0, places=4)
        self.assertEqual(len(self.lines()), 4)

    def test_parented_line(self):
        parent = bpy.data.objects.new("ShipRoot", None)
        bpy.context.scene.collection.objects.link(parent)
        parent.matrix_world = Matrix.Translation((5, 5, 0)) @ Matrix.Rotation(0.7, 4, 'Z')
        bpy.context.view_layer.update()
        S, A = Vector((2, 0, 1)), Vector((0, -25, 0))
        line = _line("U_POWERLINE", S, A)
        mw = line.matrix_world.copy()
        line.parent = parent
        line.matrix_parent_inverse = parent.matrix_world.inverted()
        line.matrix_world = mw
        bpy.context.view_layer.update()
        bpy.ops.object.zk_sieve_split_cables()
        pieces = self.lines()
        self.assertEqual(len(pieces), 3)
        self.assertTrue(all(o.parent == parent for o in pieces))
        ends = sorted((_ends(o) for o in pieces), key=lambda e: (e[0] - S).length)
        self.assertVec(ends[0][0], S)
        self.assertVec(ends[-1][1], S + A)

    def test_rigged_line(self):
        """A Base Builder line: drivers from the controls and a TRACK_TO."""
        start = _control("U_POWERLINE_START", (0, 0, 2))
        end = _control("U_POWERLINE_END", (0, -26, 8))
        line = _line("U_POWERLINE", (0, 0, 2), (0, -26, 6))
        self.sv._rig(line, start, end)
        start["power_line"] = end["power_line"] = line.name
        line.lock_location = line.lock_rotation = line.lock_scale = (True, True, True)
        bpy.context.view_layer.update()
        run = Vector((0, -26, 6))
        self.assertAlmostEqual(self.sv.line_length(line), run.length, places=3)
        bpy.ops.object.zk_sieve_split_cables()
        bpy.context.view_layer.update()
        pieces = self.lines()
        self.assertEqual(len(pieces), 3)
        mids = [o for o in bpy.data.objects if "_MID_" in o.name]
        self.assertEqual(len(mids), 2)
        self.assertTrue(all(m.get("SnapID") == "POWER_CONTROL" for m in mids))
        # chained: start -> mid1 -> mid2 -> end
        by_start = {o["start_control"]: o for o in pieces}
        self.assertIn(start.name, by_start)
        chain, cur = [], start.name
        while cur in by_start:
            o = by_start[cur]
            chain.append(o)
            cur = o["end_control"]
        self.assertEqual(len(chain), 3)
        self.assertEqual(cur, end.name)
        self.assertIs(chain[0], line)                        # the original is the first piece
        self.assertEqual(end["power_line"], chain[-1].name)
        self.assertEqual(start["power_line"], line.name)
        for i, o in enumerate(chain):
            a, b = _ends(o)
            self.assertVec(a, Vector((0, 0, 2)) + run * (i / 3), places=3)
            self.assertVec(b, Vector((0, 0, 2)) + run * ((i + 1) / 3), places=3)
            self.assertEqual(len(o.constraints), 1)
            self.assertEqual(len(o.animation_data.drivers), 4)
            self.assertTrue(all(v.targets[0].id is not None for fc in o.animation_data.drivers
                                for v in fc.driver.variables))
        # the rig still works: moving the end control drags only the last piece
        end.location = (0, -26, 14)
        bpy.context.view_layer.update()
        a, b = _ends(chain[-1])
        self.assertVec(b, (0, -26, 14), places=3)
        self.assertVec(_ends(chain[0])[1], Vector((0, 0, 2)) + run / 3, places=3)

    def _bbe_bind(self, control, device, point):
        """Base Builder Extended's cable_connections.bind (18.2.48): the control's
        location follows a socket on the device through matrix drivers."""
        control["snapped_to"] = device.name
        control["bbe_socket_key"] = "POWER_A"
        control["bbe_cable_kind"] = "U_POWERLINE"
        control.location = device.matrix_world @ Vector(point)
        for axis in range(3):
            d = control.driver_add("location", axis).driver
            d.type = 'SCRIPTED'
            for col in range(4):
                v = d.variables.new()
                v.name = "m" + str(col)
                v.targets[0].id = device
                v.targets[0].data_path = f"matrix_world[{col}][{axis}]"
            d.expression = "+".join(f"m{col}*{float(val)!r}" for col, val in enumerate((*point, 1)))

    def test_bbe_bound_controls(self):
        """User report 2026-11-25: with Base Builder Extended's wiring the split made
        duplicate cables (middle controls copied the start's device binding)."""
        dev_a = _line("U_GENERATOR_S", (0, 0, 0), (0, 0, 1))      # any part with an ObjectID
        dev_b = _line("U_BATTERY_S", (0, -24, 6), (0, 0, 1))
        start = bpy.data.objects.new("U_POWERLINE_START", None)   # BBE controls are empties
        end = bpy.data.objects.new("U_POWERLINE_END", None)
        col = bpy.data.collections.new("Electrical Connections")
        col["bbe_cable_kind"] = "U_POWERLINE"
        bpy.context.scene.collection.children.link(col)
        for c in (start, end):
            c["rig_item"] = True
            c["SnapID"] = "POWER_CONTROL"
            col.objects.link(c)
        self._bbe_bind(start, dev_a, (0.0, 0.0, 0.5))
        self._bbe_bind(end, dev_b, (0.0, 0.0, 0.5))
        bpy.context.view_layer.update()
        a, b = start.matrix_world.translation.copy(), end.matrix_world.translation.copy()
        line = _line("U_POWERLINE", a, b - a)
        line.users_collection[0].objects.unlink(line)
        col.objects.link(line)
        self.sv._rig(line, start, end)
        bpy.context.view_layer.update()
        self.assertEqual(self.sv.split_plan(bpy.context)[0][0][1], 3)
        bpy.ops.object.zk_sieve_split_cables()
        bpy.context.view_layer.update()
        pieces = self.lines("U_POWERLINE")
        self.assertEqual(len(pieces), 3)
        by_start = {o["start_control"]: o for o in pieces}
        chain, cur = [], start.name
        while cur in by_start:
            chain.append(by_start[cur])
            cur = chain[-1]["end_control"]
        self.assertEqual(cur, end.name)
        for i, o in enumerate(chain):
            p0, p1 = _ends(o)
            self.assertVec(p0, a.lerp(b, i / 3), places=3)
            self.assertVec(p1, a.lerp(b, (i + 1) / 3), places=3)
            self.assertIn(col, o.users_collection)
        mids = [o for o in bpy.data.objects if "_MID_" in o.name]
        self.assertEqual(len(mids), 2)
        for m in mids:
            self.assertFalse(m.animation_data and m.animation_data.drivers)
            self.assertNotIn("bbe_socket_key", m)
            self.assertNotIn("snapped_to", m)
            self.assertTrue(m.get("bbe_junction"))
            self.assertIsNone(m.parent)
            self.assertIn(col, m.users_collection)
        # the device still drags its own end: moving dev_b moves only the last piece's end
        dev_b.location.x += 2.0
        bpy.context.view_layer.update()
        self.assertVec(_ends(chain[-1])[1], b + Vector((2.0, 0, 0)), places=3)
        self.assertVec(_ends(chain[0])[1], a.lerp(b, 1 / 3), places=3)

    def test_collision_and_report_follow(self):
        _line("U_POWERLINE", (0, 0, 0), (0, -45, 0))
        _line("U_POWERLINE", (3, 0, 0), (0, 0, 3))               # short, untouched
        r = bpy.ops.object.zk_sieve_build()
        self.assertEqual(r, {'FINISHED'})
        bad = [i for i in self.s.missing if i.kind == "cable"]
        self.assertEqual(len(bad), 1)
        bpy.ops.object.zk_sieve_split_cables()
        pieces = self.lines()
        self.assertEqual(len(pieces), 6)                          # 45 m -> 5 x 9 m, + the short one
        for p in pieces:
            self.assertTrue(self.sv.collision_objects(bpy.context.scene, p.name), p.name)
        self.assertFalse([i for i in self.s.missing if i.kind == "cable"])
        # 9 m pieces along the ship stay on the report as "to shorten" (5 m is the tested-clean length)
        self.assertEqual(len([i for i in self.s.missing if i.kind == "cable_warn"]), 5)

    def test_cut_points_and_panel(self):
        line = _line("U_POWERLINE", (0, 0, 0), (0, -30, 0))
        _line("U_PORTALLINE", (4, 0, 0), (0, -30, 0))
        pts = self.sv.cut_points(line, 3)
        self.assertVec(pts[0], (0, -10, 0))
        self.assertVec(pts[1], (0, -20, 0))
        layout = StubLayout()
        self.sv.draw(layout, bpy.context)
        ops = [c for c in layout.calls if c[0] == "operator" and c[1] and c[1][0] == "object.zk_sieve_split_cables"]
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0][2]["text"], "Split 1 Cable into 3 Pieces")
        labels = " ".join(c[2].get("text", "") for c in layout.calls if c[0] == "label")
        self.assertIn("1 teleport cable over 10.0 m left alone", labels)
        props = [c[1][1] for c in layout.calls if c[0] == "prop" and len(c[1]) > 1]
        self.assertIn("split_max", props)
        self.assertIn("split_preview", props)
        # no cables: no box
        for o in self.lines():
            bpy.data.objects.remove(o)
        layout = StubLayout()
        self.sv.draw(layout, bpy.context)
        self.assertFalse([c for c in layout.calls if c[0] == "operator" and c[1]
                          and c[1][0] == "object.zk_sieve_split_cables"])

    def test_draw_cuts_stubbed_gpu(self):
        """Headless bpy has no GPU: stub gpu / gpu_extras and check what would be drawn."""
        import types
        drawn = []

        class Shader:
            def bind(self):
                pass

            def uniform_float(self, *a):
                pass

        class Batch:
            def __init__(self, pts):
                self.pts = pts

            def draw(self, shader):
                drawn.append(self.pts)

        gpu = types.ModuleType("gpu")
        gpu.shader = types.SimpleNamespace(from_builtin=lambda name: Shader())
        gpu.state = types.SimpleNamespace(depth_test_set=lambda *a: None, blend_set=lambda *a: None,
                                          point_size_set=lambda *a: None)
        extras = types.ModuleType("gpu_extras")
        batch = types.ModuleType("gpu_extras.batch")
        batch.batch_for_shader = lambda shader, kind, data: Batch(data["pos"])
        saved = {k: sys.modules.get(k) for k in ("gpu", "gpu_extras", "gpu_extras.batch")}
        sys.modules.update({"gpu": gpu, "gpu_extras": extras, "gpu_extras.batch": batch})
        try:
            _line("U_POWERLINE", (0, 0, 0), (0, -30, 0))
            self.sv.draw_cuts()
            self.assertEqual(drawn, [])                   # Show Cuts off
            self.s.split_preview = True
            self.sv.draw_cuts()
            self.assertEqual(len(drawn), 2)               # outline + dot
            self.assertEqual(len(drawn[0]), 2)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v

    def test_undo_friendly_rerun_preview_off(self):
        _line("U_POWERLINE", (0, 0, 0), (0, -30, 0))
        self.s.split_preview = True
        bpy.ops.object.zk_sieve_split_cables()
        self.assertFalse(self.s.split_preview)


if __name__ == "__main__":
    unittest.main()
