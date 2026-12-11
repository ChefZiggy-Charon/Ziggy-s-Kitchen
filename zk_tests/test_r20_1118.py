"""Round 20 (2026-11-18, 0.11.9): Balance Scale mirrored parts, Sieve's built-in
data, The Broom's Delete Room by selection and the eyedropper with nothing active.

Needs bpy (pip install bpy==5.3.*). ZK_ADDON=<folder> tests another copy of the add-on.
"""
import importlib
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import bpy
    from mathutils import Matrix, Vector
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))


def _part(pid, where=(0, 0, 0), scale=(1, 1, 1), key="ObjectID"):
    """An asymmetric fake part (an L shape) so mirroring shows."""
    me = bpy.data.meshes.new(pid)
    me.from_pydata([(0, 0, 0), (2, 0, 0), (2, 0.5, 0), (0.5, 0.5, 0), (0.5, 1, 0), (0, 1, 0)], [],
                   [(0, 1, 2, 3, 4, 5)])
    me.update()
    obj = bpy.data.objects.new(pid, me)
    obj[key] = pid
    bpy.context.scene.collection.objects.link(obj)
    obj.location = where
    obj.rotation_euler = (0.3, -0.2, 1.1)
    obj.scale = scale
    bpy.context.view_layer.update()
    return obj


def _world_verts(obj):
    M = obj.matrix_world
    return sorted(tuple(round(c, 4) for c in (M @ v.co)) for v in obj.data.vertices)


def _world_normal(obj):
    M = obj.matrix_world
    # Blender keeps outward faces outward on a mirrored object: the shown normal is M^-T n
    n = (M.to_3x3().inverted().transposed() @ obj.data.polygons[0].normal).normalized()
    return tuple(round(c, 4) for c in n)


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class Round20(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.bs = importlib.import_module(ADDON.name + ".balance_scale")
        cls.sv = importlib.import_module(ADDON.name + ".sieve")
        cls.br = importlib.import_module(ADDON.name + ".broom")
        cls.cb = importlib.import_module(ADDON.name + ".chopping_board")

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def setUp(self):
        bpy.ops.wm.read_homefile(use_empty=True)

    # ------------------------------------------------------- Balance Scale
    def test_mirror_ids(self):
        m = self.bs.mirror_part_id
        self.assertEqual(m("B_STR_I_NE"), "B_STR_I_NW")
        self.assertEqual(m("B_COK_E"), "B_COK_W")
        self.assertEqual(m("B_WNG_E"), "B_WNG_E_R")
        self.assertEqual(m("B_WNG_E_R"), "B_WNG_E")
        self.assertEqual(m("B_WNG_R"), "B_WNG_R_R")
        self.assertIsNone(m("B_WNG_P_T"))
        self.assertIsNone(m("S_FLOOR"))

    def test_no_ignore_sign(self):
        s = bpy.context.scene.ziggys_kitchen.balance_scale
        self.assertFalse(hasattr(s, "use_abs"))
        # -3 counts as 3 for the threshold
        self.assertTrue(self.bs.passes((-3, -3, -3), 2.0, 'ALL'))

    def test_flag_and_fix_twin(self):
        a = _part("B_STR_I_NE", (5, 1, 2), (-1.5, 1.5, 1.5))
        b = _part("S_FLOOR", (9, 0, 0), (1, 1, 1))
        before = _world_verts(a)
        normal = _world_normal(a)
        s = bpy.context.scene.ziggys_kitchen.balance_scale
        s.threshold = 100.0
        self.assertEqual(bpy.ops.object.zk_balance_find(), {'FINISHED'})
        rows = {i.obj_name: i for i in s.results}
        self.assertIn(a.name, rows)                       # flagged whatever the threshold
        self.assertNotIn(b.name, rows)
        self.assertTrue(rows[a.name].negative)
        self.assertEqual((rows[a.name].mirror_how, rows[a.name].mirror_to), ('TWIN', "B_STR_I_NW"))
        self.assertEqual(s.results[0].obj_name, a.name)   # mirrored rows first
        self.assertEqual(bpy.ops.object.zk_balance_unmirror(index=0), {'FINISHED'})
        bpy.context.view_layer.update()
        self.assertEqual(a["ObjectID"], "B_STR_I_NW")
        self.assertTrue(a.name.startswith("B_STR_I_NW"))
        self.assertTrue(all(v > 0 for v in a.scale))
        self.assertGreater(a.matrix_world.to_3x3().determinant(), 0)
        self.assertEqual(_world_verts(a), before)         # looks the same in Blender
        self.assertEqual(_world_normal(a), normal)        # faces still face the same way
        self.assertEqual(len(s.results), 0)               # no longer flagged

    def test_fix_same_turn_object_and_charon(self):
        same = _part("S_FLOOR", (0, 0, 0), (1, -2, 2))
        turn = _part("B_COK_E", (3, 0, 0), (-1, -1, 1))
        plain = _part("cube", (6, 0, 0), (1, 1, -1))
        del plain["ObjectID"]
        cf = _part("B_STR_I_NE", (9, 0, 0), (-1, 1, 1), key="nms_id")
        tri = _part("C_TRIFLOOR", (12, 0, 0), (-1, 1, 1))
        objs = (same, turn, plain, cf, tri)
        snap = [_world_verts(o) for o in objs]
        known = {"B_COK_W": {}, "B_STR_I_NW": {}, "S_FLOOR": {}}
        self.assertEqual(self.bs.unmirror(same, known), 'SAME')
        self.assertEqual(self.bs.unmirror(turn, known), 'TURN')
        self.assertEqual(self.bs.unmirror(plain, known), 'OBJECT')
        self.assertEqual(self.bs.unmirror(cf, known), 'TWIN')
        self.assertEqual(self.bs.unmirror(tri, known), 'SAME')     # C_TRIFLOOR has no twin
        bpy.context.view_layer.update()
        for o, before in zip(objs, snap):
            self.assertTrue(all(v > 0 for v in o.scale), o.name)
            self.assertEqual(_world_verts(o), before, o.name)
        self.assertEqual(turn["ObjectID"], "B_COK_E")               # a half turn keeps the part
        self.assertEqual(turn.data.name, "B_COK_E")                 # and its mesh
        self.assertEqual(cf["nms_id"], "B_STR_I_NW")
        # the triangle gets the Base Builder's 180 degree correction: its matrix
        # differs from a plain reflection by Rz(180)
        self.assertIsNone(self.bs.unmirror(same, known))           # nothing left to do

    def test_shared_mesh_not_changed(self):
        a = _part("B_COK_E", (0, 0, 0), (-1, 1, 1))
        b = bpy.data.objects.new("other", a.data)
        b["ObjectID"] = "B_COK_E"
        bpy.context.scene.collection.objects.link(b)
        v = [tuple(x.co) for x in a.data.vertices]
        self.bs.unmirror(a, None)
        self.assertEqual([tuple(x.co) for x in b.data.vertices], v)
        self.assertIsNot(a.data, b.data)

    # --------------------------------------------------------------- Sieve
    def test_sieve_builtin_data(self):
        s = bpy.context.scene.ziggys_kitchen.sieve
        self.assertEqual(s.data_dir, "")
        path = self.sv.find_data("collision_catalog.json")
        self.assertIsNotNone(path)
        if not os.path.isdir(self.sv.DEV_DIR):
            self.assertEqual(os.path.dirname(path), self.sv.BUILTIN_DIR)
        self.assertGreater(len(self.sv.catalog()["objects"]), 1000)
        self.assertTrue(self.sv.profiles())
        # a Data Folder without the files falls back to the built-in copy
        with tempfile.TemporaryDirectory() as d:
            s.data_dir = d
            self.assertIsNotNone(self.sv.find_data("collision_catalog.json"))
            # one with a file uses it
            with open(os.path.join(d, "known_issues.json"), "w") as f:
                f.write('{"parts": {"X_TEST": {"note": "t", "min_scale": 0}}}')
            self.assertEqual(list(self.sv.known_issues(bpy.context)), ["X_TEST"])
            s.data_dir = ""

    def test_sieve_known_saved_outside_addon(self):
        own = tempfile.mkdtemp()
        self.sv._own[:] = [own]
        dev, self.sv.DEV_DIR = self.sv.DEV_DIR, os.path.join(own, "no_dev")   # never write the live research data
        self.sv._cache.clear()
        try:
            table = self.sv.known_issues(bpy.context)
            table["X_NEW"] = {"note": "n", "min_scale": 0}
            self.sv.save_known(bpy.context, table)
            self.assertTrue(os.path.isfile(os.path.join(own, "known_issues.json")))
            self.assertIn("X_NEW", self.sv.known_issues(bpy.context))
            with open(os.path.join(self.sv.BUILTIN_DIR, "known_issues.json")) as f:
                self.assertNotIn("X_NEW", f.read())
        finally:
            self.sv.DEV_DIR = dev
            self.sv._own[:] = []
            self.sv._cache.clear()

    # ----------------------------------------------------------- The Broom
    def test_broom_beta_and_no_active(self):
        self.assertEqual(self.br.PANEL_LABEL, "The Broom")             # out of beta since 0.11.18
        self.assertIsNone(self.cb.part_type(None))
        bpy.context.view_layer.objects.active = None
        self.assertFalse(bpy.ops.object.zk_broom_pick.poll())
        self.assertFalse(bpy.ops.object.zk_broom_delete_room.poll())

    def test_broom_delete_selected_room(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        tb = importlib.import_module("test_broom_room")
        for pid, kind in (("C_FLOOR", "floor"), ("C_WALL", "wall")):
            tb.make_part(pid, kind)
        s = bpy.context.scene.ziggys_kitchen.broom
        s.family = 'C'
        s.size_x, s.size_y = 2, 1
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        empty = self.br.target_room(bpy.context)
        coll_name = self.br.room_collection(empty).name
        coll = bpy.data.collections[coll_name]
        bpy.ops.object.zk_broom_new_room()                # not editing any more
        part = [o for o in coll.objects if self.br.part_type(o)][0]
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        part.select_set(True)
        bpy.context.view_layer.objects.active = part
        self.assertIs(self.br.room_to_delete(bpy.context), empty)
        self.assertEqual(bpy.ops.object.zk_broom_delete_room('EXEC_DEFAULT'), {'FINISHED'})
        self.assertIsNone(bpy.data.collections.get(coll_name))
        self.assertFalse(s.preview)                       # nothing left drawn
        # parts deleted by hand: the panel says so and Delete Room still clears the rest
        s.preview = True
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        empty = self.br.target_room(bpy.context)
        coll = self.br.room_collection(empty)
        for o in [o for o in coll.objects if self.br.part_type(o)]:
            bpy.data.objects.remove(o, do_unlink=True)
        self.assertEqual(self.br.room_part_count(empty), 0)
        self.assertEqual(bpy.ops.object.zk_broom_delete_room('EXEC_DEFAULT'), {'FINISHED'})
        self.assertEqual([o for o in bpy.data.objects if "Broom Room" in o.name], [])


if __name__ == "__main__":
    unittest.main()
