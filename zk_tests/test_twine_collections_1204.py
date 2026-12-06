"""Cooking Twine (HELD 2026-12-04): per-type cable collections; Free Draw teleport socket. Needs bpy."""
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


def line_objs(scene):
    return [o for o in scene.objects if o.get("ObjectID") in CR.COLLECTION_NAMES]


@unittest.skipIf(zk is None, "add-on not importable")
class Collections(unittest.TestCase):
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

    def where(self, ob):
        return [c.get(CR.COLLECTION_TAG) for c in ob.users_collection]

    def assert_filed(self, line):
        oid = line["ObjectID"]
        for ob in (line,) + CR.line_controls(line):
            self.assertEqual(self.where(ob), [oid], ob.name)

    def test_each_type_gets_its_own_collection_with_its_ends(self):
        for oid in CR.COLLECTION_NAMES:
            for y in (0.0, 1.0):
                CR.connect(self.sc, oid, (0, y, 0), (3, y, 0))
        names = sorted(c.name for c in self.sc.collection.children)
        self.assertEqual(names, ["ZK ByteBeat", "ZK Piping", "ZK Power", "ZK Teleport"])
        for ln in line_objs(self.sc):
            self.assert_filed(ln)

    def test_divide_and_copy_stay_filed_and_renamed_collection_is_reused(self):
        line = CR.connect(self.sc, "U_POWERLINE", (0, 0, 0), (4, 0, 0))[0]
        line.users_collection[0].name = "My power"
        CR.divide(self.sc, line)
        CR.connect(self.sc, "U_POWERLINE", (0, 1, 0), (4, 1, 0), like=line)
        self.assertEqual([c.name for c in self.sc.collection.children], ["My power"])
        for ln in line_objs(self.sc):
            self.assert_filed(ln)

    def test_sort_moves_old_cables_but_leaves_hidden_ones(self):
        loose = CR.connect(self.sc, "U_PIPELINE", (0, 0, 0), (3, 0, 0))[0]
        away = CR.connect(self.sc, "U_PIPELINE", (0, 2, 0), (3, 2, 0))[0]
        old = bpy.data.collections.new("old ship")
        self.sc.collection.children.link(old)
        for ln, col in ((loose, self.sc.collection), (away, old)):
            for ob in (ln,) + CR.line_controls(ln):
                ob.users_collection[0].objects.unlink(ob)
                col.objects.link(ob)
        bpy.context.view_layer.layer_collection.children["old ship"].hide_viewport = True
        CT.refresh_all()
        self.assert_filed(loose)
        self.assertEqual([c.name for c in away.users_collection], ["old ship"])

    def draw(self, points):
        op = CT.ZK_OT_twine_draw
        f = type("F", (), {})()
        f.start, f.made, f._hud = None, 0, None
        f._status = f._dots = lambda context: None
        f.report = lambda kind, msg: None
        for p, sock in points:
            op._add_point(f, bpy.context, p, sock)
        return f

    def socket(self, name, x):
        d = portal(self.sc, name, (x, 0, 0))
        bpy.context.view_layer.update()
        return d.matrix_world @ SOCK, (d, SOCK)

    def test_free_draw_teleport_run_ends_on_a_socket(self):
        s = CT.settings_of(bpy.context)
        s.line_type, s.tele_chain = 'TELEPORT', False
        a, b = self.socket("A", 0), self.socket("B", 5)
        f = self.draw([a, b])
        self.assertIsNone(f.start)
        self.draw_more = self.draw([a, b, (Vector((9, 0, 0)), None)])
        for dev in ("A", "B"):
            ends = [o for o in self.sc.objects if o.get("snapped_to") == dev]
            for e in ends:
                used = [ln for ln in line_objs(self.sc) if e in CR.line_controls(ln)]
                self.assertEqual(len(used), 1, e.name)

    def test_free_draw_other_kinds_go_on_from_a_socket(self):
        s = CT.settings_of(bpy.context)
        s.line_type, s.segment = 'POWER', False
        a, b = self.socket("A", 0), self.socket("B", 5)
        self.assertIsNotNone(self.draw([a, b]).start)

    def test_pass_new_ship_does_not_hide_the_cable_collections(self):
        from ziggys_kitchen import the_pass as TP
        line = CR.connect(self.sc, "U_POWERLINE", (0, 0, 0), (3, 0, 0))[0]
        ends = CR.line_controls(line)
        was = TP.base_builder
        TP.base_builder = lambda: None
        try:
            TP.import_ship(bpy.context, "next", [], 'NEW')
        finally:
            TP.base_builder = was
        for ob in (line,) + ends:
            self.assertEqual([c.name for c in ob.users_collection], ["Pass \u00b7 previous ship"])
        self.assertFalse(bpy.context.view_layer.layer_collection.children["ZK Power"].hide_viewport)


if __name__ == "__main__":
    unittest.main()
