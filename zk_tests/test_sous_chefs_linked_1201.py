"""Sous Chefs with figures linked from another file (user, 2026-12-01, 0.12.9): a file holding a
figure mesh LINKED from an asset library (e.g. the 0.12.8 library, dragged in with Link) made
Add Sous Chef and Add Figures to Asset Browser fail: shared_mesh found the linked mesh by name,
took it for an old figure and tried to rename it ("attribute name from Mesh is read-only").
Only local data may be reused or replaced; linked data is left alone."""
import os
import shutil
import sys
import tempfile
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import sous_chefs as S  # noqa: E402
except Exception:
    zk = None


@unittest.skipIf(zk is None, "add-on not importable")
class LinkedFigures(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        try:
            zk.unregister()
        except Exception:
            pass

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        try:
            zk.unregister()
        except Exception:
            pass
        zk.register()
        S.forget_figures()
        self.tmp = tempfile.mkdtemp()
        self._real_dir = S.library_dir
        S.library_dir = lambda: os.path.join(self.tmp, "assets")
        # an "old library": 0.12.8-style untextured figure meshes, a material and the collection
        lib = os.path.join(self.tmp, "old_library.blend")
        ids = set()
        for race, pose in (('KORVAX', S.STANDING), ('GEK', S.SEATED)):
            me = bpy.data.meshes.new(S.mesh_name(race, pose))
            me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 2)], [], [(0, 1, 2)])
            me["zk_source"] = "data"
            me["zk_data"] = 1
            me.materials.append(S.material_for(race))
            ob = bpy.data.objects.new("Sous Chef old " + race, me)
            ob[S.TAG] = f"{race}_{pose}"
            ids.add(ob)
        coll = bpy.data.collections.new(S.COLLECTION)
        ids.add(coll)
        bpy.data.libraries.write(lib, ids, fake_user=True)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        zk.unregister()
        zk.register()
        S.forget_figures()
        with bpy.data.libraries.load(lib, link=True) as (src, dst):
            dst.objects = list(src.objects)
            dst.collections = list(src.collections)
        for ob in dst.objects:
            bpy.context.scene.collection.objects.link(ob)
        self.linked = {m.name: m for m in bpy.data.meshes if m.library}
        self.assertEqual(len(self.linked), 2)

    def tearDown(self):
        S.library_dir = self._real_dir
        S.forget_figures()
        libs = bpy.context.preferences.filepaths.asset_libraries
        for l in list(libs):
            if l.path.startswith(self.tmp):
                libs.remove(l)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _add(self, race, pose):
        s = bpy.context.scene.ziggys_kitchen.sous_chefs
        s.race, s.pose = race, pose
        return bpy.ops.object.zk_chefs_add()

    def test_add_with_a_linked_old_figure_of_the_same_name(self):
        self.assertEqual(self._add('KORVAX', S.STANDING), {'FINISHED'})
        obj = bpy.context.active_object
        self.assertIn(S.TAG, obj)
        self.assertIsNone(obj.data.library)                      # a local mesh of its own
        self.assertEqual(obj.data.name, S.mesh_name('KORVAX', S.STANDING))
        self.assertEqual(S.data_version(obj.data), S.DATA_VERSION)
        self.assertIsNone(obj.users_collection[0].library)       # not the linked collection
        # the linked figure is untouched and still there
        old = self.linked[S.mesh_name('KORVAX', S.STANDING)]
        self.assertEqual(old.get("zk_data"), 1)
        self.assertGreater(old.users, 0)
        # a second add reuses the new local mesh
        self.assertEqual(self._add('KORVAX', S.STANDING), {'FINISHED'})
        self.assertIs(bpy.context.active_object.data, obj.data)

    def test_library_button_with_linked_old_figures(self):
        self.assertEqual(bpy.ops.object.zk_chefs_library(), {'FINISHED'})
        self.assertTrue(os.path.isfile(os.path.join(S.library_dir(), S.ASSET_FILE)))
        self.assertEqual(len([m for m in bpy.data.meshes if m.library]), 2)

    def test_materials_are_local(self):
        self._add('GEK', S.SEATED)
        for m in bpy.context.active_object.data.materials:
            self.assertIsNone(m.library, m.name)


if __name__ == "__main__":
    unittest.main()
