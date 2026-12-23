"""Node Power wires the chain (user, 2026-12-20): with Node Power on, Teleport Chain also runs a power cable alongside
every teleport cable (power socket to power socket, so it follows the Staggered / Zig-Zag pattern), besides the cable
between each node's two teleporters. Needs bpy; ZK_ADDON = the add-on folder (named ziggys_kitchen)."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_twine_chain_1204 import Base, pick, portal, teles, zk  # noqa: E402
import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

if zk is not None:
    from ziggys_kitchen import cable_rig as CR  # noqa: E402
    from ziggys_kitchen import cooking_twine as CT  # noqa: E402

PWR = Vector((0.0, 0.606372, -1.495064))          # U_MINIPORTAL's power socket (twine_sockets.json)


def powers(scene):
    return [o for o in scene.objects if o.get("ObjectID") == "U_POWERLINE"]


def ends(ln):
    a, b = CR.line_controls(ln)
    return a, b


class PowerChain(Base):
    def setUp(self):
        super().setUp()
        self.s.tele_power = True

    def chain_with(self, align=False, pattern='STAGGERED'):
        self.s.tele_align, self.s.tele_pattern = align, pattern
        return self.chain()

    def check(self, a, b):
        nodes = self.nodes()
        self.assertGreaterEqual(len(nodes), 3)
        order = [a] + [d for n in nodes for d in n] + [b]
        alongside = {(order[i].name, order[i + 1].name) for i in range(0, len(order), 2)}
        inside = {(na.name, nb.name) for na, nb in nodes}
        got = {}
        for ln in powers(self.sc):
            c0, c1 = ends(ln)
            got[(c0.get("snapped_to"), c1.get("snapped_to"))] = (ln, c0, c1)
            for c in (c0, c1):                                    # every end sits on its teleporter's power socket
                dev = bpy.data.objects[c["snapped_to"]]
                self.assertLess((c.matrix_world.translation - dev.matrix_world @ PWR).length, 1e-3)
        self.assertEqual(set(got), alongside | inside)
        self.assertEqual(len(powers(self.sc)), 2 * len(nodes) + 1)
        tele = {}
        for ln in teles(self.sc):
            c0, c1 = ends(ln)
            tele[(c0.get("snapped_to"), c1.get("snapped_to"))] = (c1.matrix_world.translation
                                                                  - c0.matrix_world.translation)
        self.assertEqual(set(tele), alongside)                    # the same pairs as the teleport cables
        for key in alongside:                                     # and the same way: the chain's pattern
            _ln, c0, c1 = got[key]
            d = c1.matrix_world.translation - c0.matrix_world.translation
            self.assertGreater(d.normalized().dot(tele[key].normalized()), 0.95, key)
        return got

    def test_upright_chain(self):
        self.check(*self.chain_with())

    def test_staggered_chain(self):
        self.check(*self.chain_with(True, 'STAGGERED'))

    def test_zigzag_chain(self):
        self.check(*self.chain_with(True, 'ZIGZAG'))

    def test_staggered_and_zigzag_power_runs_differ(self):
        # the starts are the same set of sockets; the far ends show the pattern (Zig-Zag crosses, Staggered not)
        a, b = self.chain_with(True, 'STAGGERED')
        st = sorted(tuple(round(v, 3) for c in ends(ln) for v in c.matrix_world.translation)   # both ends
                    for ln in powers(self.sc))
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.setUp()
        a, b = self.chain_with(True, 'ZIGZAG')
        zz = sorted(tuple(round(v, 3) for c in ends(ln) for v in c.matrix_world.translation)   # both ends
                    for ln in powers(self.sc))
        self.assertNotEqual(st, zz)

    def test_report_counts_power_cables(self):
        nodes, power = [object()] * 3, [(PWR, "POWER_A")]
        line = bpy.data.objects.new("L", bpy.data.meshes.new("L"))
        orig = CT.cable_rig.line_length
        CT.cable_rig.line_length = lambda ln: 9.0
        try:
            text = CT.chain_report(self.s, [line] * 4, nodes, power, 7)
        finally:
            CT.cable_rig.line_length = orig
        self.assertIn("7 power cables", text)

    def test_off_makes_no_power_cables(self):
        self.s.tele_power = False
        self.chain_with(True, 'STAGGERED')
        self.assertEqual(powers(self.sc), [])


if __name__ == "__main__":
    unittest.main()
