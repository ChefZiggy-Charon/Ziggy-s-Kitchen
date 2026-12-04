"""Cooking Twine rig (P3, 2026-12-02): cable_rig.py.
- our rig (COPY_LOCATION + TRACK_TO + 1 scale driver) gives the same matrix_world, and so the same Base Builder
  export, as a copy of Base Builder 7.0.2's rig (3 location drivers + LOC_DIFF scale driver + TRACK_TO)
- props, locks, drivers per cable, Subdivide (divide / split), Disconnect, control copies without bindings
- the Sieve's own cable code reads and splits our cables
- socket data rule (garage doors) on the shipped twine_sockets.json
- importing / using the module registers nothing in the background
Needs bpy. ZK_ADDON = the add-on folder (named ziggys_kitchen) holding cable_rig.py; ZK_SOCKETS = twine_sockets.json."""
import importlib.util
import json
import math
import os
import random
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
    CR = None
    if ADDON and os.path.exists(os.path.join(ADDON, "cable_rig.py")):
        spec = importlib.util.spec_from_file_location("cable_rig_standalone", os.path.join(ADDON, "cable_rig.py"))
        CR = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(CR)


def _registrations():
    h = bpy.app.handlers
    names = ("depsgraph_update_post", "depsgraph_update_pre", "load_post", "load_pre", "save_pre", "undo_post",
             "redo_post", "frame_change_post")
    return {n: len(getattr(h, n)) for n in names}


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


def link(o, scene):
    scene.collection.objects.link(o)
    return o


def bb_rig(line, a, b):
    """A copy of Base Builder 7.0.2's rig (utils/constraints.py): the reference."""
    for i, ax in enumerate("xyz"):
        d = line.driver_add("location", i).driver
        v = d.variables.new()
        v.name = "l"
        v.targets[0].id = a
        v.targets[0].data_path = "location." + ax
        d.expression = "l"
    d = line.driver_add("scale", 2).driver
    v = d.variables.new()
    v.type = 'LOC_DIFF'
    v.name = "scale_z"
    v.targets[0].id = a
    v.targets[0].data_path = "location"
    v.targets[1].id = b
    v.targets[1].data_path = "location"
    d.expression = "scale_z"
    t = line.constraints.new('TRACK_TO')
    t.target = b
    t.track_axis = 'TRACK_Z'
    t.up_axis = 'UP_Y'


def _mesh():
    me = bpy.data.meshes.new("m")
    me.from_pydata([(0, 0, 0), (0.02, 0, 0), (0, 0.02, 1)], [], [(0, 1, 2)])
    return me


def drivers(o):
    return len(o.animation_data.drivers) if o.animation_data else 0


@unittest.skipIf(CR is None, "cable_rig.py not found (set ZK_ADDON)")
class TwineRig(unittest.TestCase):
    def test_equivalent_to_bb_rig(self):
        rng = random.Random(3)
        worst = [0, 0, 0, 0]
        n = 0
        for _ in range(120):
            sc = reset()
            A = Vector([rng.uniform(-20, 20) for _ in range(3)])
            B = A + Vector([rng.uniform(-9, 9) for _ in range(3)])
            if (B - A).length < 0.05:
                continue
            a = link(bpy.data.objects.new("a", None), sc)
            a.location = A
            b = link(bpy.data.objects.new("b", None), sc)
            b.location = B
            ref = link(bpy.data.objects.new("ref", _mesh()), sc)
            bb_rig(ref, a, b)
            mine = link(bpy.data.objects.new("mine", _mesh()), sc)
            CR.rig(mine, a, b)
            bpy.context.view_layer.update()
            n += 1
            Mr, Mm = ref.matrix_world, mine.matrix_world
            worst[0] = max(worst[0], (Mr.translation - Mm.translation).length)
            worst[1] = max(worst[1], max(abs(Mr[i][2] - Mm[i][2]) for i in range(3)))
            worst[2] = max(worst[2], 1 - abs(Mr.to_quaternion().normalized().dot(Mm.to_quaternion().normalized())))
            pr, ur, ar = CR.exporter_vectors(ref)
            pm, um, am = CR.exporter_vectors(mine)
            worst[3] = max(worst[3], (pr - pm).length, (ur - um).length, (ar - am).length)
        self.assertGreater(n, 100)
        self.assertLess(worst[0], 1e-5)
        self.assertLess(worst[1], 1e-5)
        self.assertLess(worst[2], 1e-6)
        self.assertLess(worst[3], 1e-4)

    def test_rig_props_locks_and_driver_count(self):
        sc = reset()
        a = CR.new_control(sc, "a", (0, 0, 0))
        b = CR.new_control(sc, "b", (0, 0, 3))
        line = CR.make_line(sc, "U_POWERLINE", a, b)
        self.assertEqual(drivers(line), 1)              # BB's rig: 4
        self.assertEqual(len(line.constraints), 2)
        self.assertEqual((line["start_control"], line["end_control"]), (a.name, b.name))
        self.assertEqual((a["power_line"], b["power_line"]), (line.name, line.name))
        self.assertTrue(all(line.lock_location) and all(line.lock_rotation) and all(line.lock_scale))
        self.assertEqual((a["SnapID"], a["rig_item"]), ("POWER_CONTROL", True))
        self.assertNotIn("ObjectID", a)                  # controls are not exported
        self.assertEqual(line["ObjectID"], "U_POWERLINE")
        bpy.context.view_layer.update()
        self.assertAlmostEqual(CR.line_length(line), 3.0, places=5)
        b.location = (0, 4, 3)                           # moving a control moves the cable
        bpy.context.view_layer.update()
        self.assertAlmostEqual(CR.line_length(line), 5.0, places=5)
        self.assertEqual(CR.line_controls(line), (a, b))
        CR.unrig(line)
        self.assertEqual((drivers(line), len(line.constraints)), (0, 0))

    def test_connect_names_and_roundtrip(self):
        sc = reset()
        line, s, e = CR.connect(sc, "U_PIPELINE", (1, 2, 3), (4, 2, 3))
        bpy.context.view_layer.update()
        self.assertEqual(line["start_control"], s.name)
        self.assertEqual(line["end_control"], e.name)
        self.assertTrue(s.name.startswith(line.name))
        self.assertAlmostEqual(CR.line_length(line), 3.0, places=5)
        self.assertLess((line.matrix_world.translation - Vector((1, 2, 3))).length, 1e-5)

    def test_divide_and_split(self):
        sc = reset()
        line, a, b = CR.connect(sc, "U_POWERLINE", (0, 0, 0), (10, 0, 0))
        bpy.context.view_layer.update()
        new, mid = CR.divide(sc, line)
        bpy.context.view_layer.update()
        self.assertEqual(CR.line_controls(line), (a, mid))
        self.assertEqual(CR.line_controls(new), (mid, b))
        self.assertLess((mid.location - Vector((5, 0, 0))).length, 1e-6)
        self.assertAlmostEqual(CR.line_length(line) + CR.line_length(new), 10.0, places=4)
        self.assertEqual(new["ObjectID"], "U_POWERLINE")
        self.assertEqual(mid["power_line"], new.name)
        self.assertEqual(drivers(new), 1)
        # split: 0.4 / 0.6, a gap between the two cables
        sc = reset()
        line, a, b = CR.connect(sc, "U_POWERLINE", (0, 0, 0), (10, 0, 0))
        new, m1, m2 = CR.split(sc, line)
        bpy.context.view_layer.update()
        self.assertLess((m1.location - Vector((4, 0, 0))).length, 1e-6)
        self.assertLess((m2.location - Vector((6, 0, 0))).length, 1e-6)
        self.assertAlmostEqual(CR.line_length(line), 4.0, places=4)
        self.assertAlmostEqual(CR.line_length(new), 4.0, places=4)

    def test_new_control_copy_strips_binding(self):
        sc = reset()
        dev = link(bpy.data.objects.new("dev", None), sc)
        a = CR.new_control(sc, "a", (1, 1, 1))
        a["snapped_to"] = "dev"
        a["bbe_socket_key"] = "POWER_A"
        a.parent = dev
        d = a.driver_add("location", 0).driver
        d.expression = "1"
        c = CR.new_control(sc, "c", (2, 2, 2), like=a)
        self.assertNotIn("snapped_to", c)
        self.assertNotIn("bbe_socket_key", c)
        self.assertIsNone(c.parent)
        self.assertEqual(drivers(c), 0)
        self.assertEqual(c.data, a.data)                 # same shape
        self.assertEqual((c["SnapID"], c["rig_item"]), ("POWER_CONTROL", True))

    def test_disconnect_frees_controls_in_place(self):
        sc = reset()
        dev = link(bpy.data.objects.new("dev", None), sc)
        dev.location = (10, 0, 0)
        line, a, b = CR.connect(sc, "U_POWERLINE", (10, 1, 1), (10, 5, 1))
        a.parent = dev
        a.matrix_parent_inverse = dev.matrix_world.inverted()
        a["snapped_to"] = "dev"
        d = a.driver_add("location", 0).driver
        d.expression = "0"
        bpy.context.view_layer.update()
        w = a.matrix_world.translation.copy()
        CR.disconnect(line)
        bpy.context.view_layer.update()
        self.assertIsNone(a.parent)
        self.assertEqual(drivers(a), 0)
        self.assertNotIn("snapped_to", a)
        self.assertLess((a.matrix_world.translation - w).length, 1e-5)

    def test_sieve_reads_and_splits_our_cable(self):
        if zk is None:
            self.skipTest("add-on package not importable")
        from ziggys_kitchen import sieve
        sc = reset()
        line, a, b = CR.connect(sc, "U_POWERLINE", (0, 0, 0), (0, 0, 24))
        bpy.context.view_layer.update()
        self.assertEqual(sieve._line_controls(line), (a, b))
        self.assertAlmostEqual(sieve.line_length(line), 24.0, places=4)
        new = sieve.split_line(sc, line, 3)
        bpy.context.view_layer.update()
        self.assertEqual(len(new), 2)
        total = sieve.line_length(line) + sum(sieve.line_length(p) for p in new)
        self.assertAlmostEqual(total, 24.0, places=3)
        ca, cb = sieve._line_controls(new[-1])
        self.assertIs(cb, b)

    def test_nothing_registered(self):
        before = _registrations()
        sc = reset()
        before = _registrations()
        CR.connect(sc, "U_POWERLINE", (0, 0, 0), (1, 1, 1))
        self.assertEqual(_registrations(), before)
        self.assertFalse(hasattr(CR, "register"))

    def test_sockets_rule(self):
        path = os.environ.get("ZK_SOCKETS")
        if not path or not os.path.exists(path):
            self.skipTest("ZK_SOCKETS not set")
        doc = CR.load_sockets(path)
        self.assertEqual(doc["schema"], 1)
        self.assertEqual(len(doc["objects"]), 81)
        # garage doors: the generic ID offers only what every size has; sized IDs keep their own extras
        self.assertEqual(len(CR.sockets_for(doc, "F_GDOOR")), 2)
        self.assertEqual(len(CR.sockets_for(doc, "F_GDOORB0")), 4)
        self.assertEqual(len(CR.sockets_for(doc, "F_GDOORM0")), 2)
        self.assertEqual(len(CR.sockets_for(doc, "T_GDOOR")), 4)
        self.assertEqual(len(CR.sockets_for(doc, "B_GDOOR")), 4)
        ys = {round(r["p"][2], 3) for r in CR.sockets_for(doc, "F_GDOOR")}
        self.assertEqual(ys, {0.387, -0.387})
        # a single-variant object is returned whole; types filter; unknown IDs give nothing
        cube = CR.sockets_for(doc, "CUBEROOM")
        self.assertEqual(sorted(r["label"] for r in cube), ["POWER_A", "POWER_B", "POWER_C", "POWER_D"])
        self.assertEqual(CR.sockets_for(doc, "CUBEROOM", types=("teleport",)), [])
        self.assertEqual(CR.sockets_for(doc, "NOT_A_PART"), [])
        self.assertEqual(CR.sockets_for(None, "CUBEROOM"), [])
        # wall-side labels: Right A, Front B, Left C, Back D on the cube family
        for r in cube:
            self.assertEqual(r["label"], {"Right": "POWER_A", "Front": "POWER_B", "Left": "POWER_C",
                                          "Back": "POWER_D"}[r["side"]])
        # every socket has a type and a 3-vector
        for o in doc["objects"].values():
            for recs in o["variants"].values():
                for r in recs:
                    self.assertIn(r["type"], ("power", "teleport", "bytebeat", "pipe"))
                    self.assertEqual(len(r["p"]), 3)


if __name__ == "__main__":
    unittest.main()
