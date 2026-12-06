"""Sous Chefs asset library that ships with the add-on: an explicit panel action copies the shipped
library, unpacks its textures and registers it in Blender. Enabling the add-on does none of these."""
import hashlib
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import sous_chefs as S  # noqa: E402
except Exception:
    zk = None


def _md5(path):
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def _ours(libs, folder):
    want = os.path.normcase(os.path.normpath(folder))
    return [l for l in libs if os.path.normcase(os.path.normpath(l.path)) == want]


@unittest.skipIf(zk is None, "add-on not importable")
class ShippedAssetLibrary(unittest.TestCase):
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
        self.root = tempfile.mkdtemp()
        self.lib = os.path.join(self.root, "assets")
        self._real_dir = S.library_dir
        S.library_dir = lambda: self.lib
        self.libs = bpy.context.preferences.filepaths.asset_libraries

    def tearDown(self):
        for l in _ours(self.libs, self.lib):
            self.libs.remove(l)
        S.library_dir = self._real_dir
        S.forget_figures()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_shipped_file_is_current_and_complete(self):
        src = S.shipped_asset_file()
        self.assertTrue(os.path.isfile(src), "build it with zk_tools/sous_chef_figures/build_asset_file.py")
        stamp = (f"{_md5(S.figures_path())[:8]}:{_md5(S.texture_archive())[:8]}:"
                 f"{_md5(os.path.join(os.path.dirname(S.__file__), S.PILOT_EXTRAS_FILE))[:8]}")
        with zipfile.ZipFile(S.texture_archive()) as zf:
            packed = {os.path.basename(n) for n in zf.namelist()}
        packed |= {k[4:] for k in S.load_pilot_extras() if k.startswith("tex:")}
        with bpy.data.libraries.load(src, assets_only=True, relative=True) as (s, d):
            d.objects = list(s.objects)
        self.assertEqual(len(d.objects), 14)
        cats = {c[0] for c in S.CATALOGS.values()}
        for o in d.objects:
            self.assertEqual(o.get("zk_asset_source"), stamp,
                             "shipped asset file is stale: rerun build_asset_file.py")
            self.assertIn(o.asset_data.catalog_id, cats)
            self.assertIn(S.TAG, o)
            self.assertTrue(o["excluded_from_nms_export"])
            self.assertIsNotNone(o.preview)
        imgs = [i for i in bpy.data.images if i.library is None]
        self.assertGreater(len(imgs), 20)
        for i in imgs:
            name = os.path.basename(i.filepath)
            self.assertIn(name, packed, i.filepath)

    def test_install_copies_unpacks_and_adds_once(self):
        r = S.install_library()
        self.assertIsNone(r["skipped"], r)
        self.assertTrue(r["copied"])
        self.assertTrue(r["added"])
        dst = os.path.join(self.lib, S.ASSET_FILE)
        self.assertEqual(_md5(dst), _md5(S.shipped_asset_file()))
        self.assertTrue(os.path.isfile(os.path.join(self.lib, S.CATALOG_FILE)))
        with open(os.path.join(self.lib, S.CATALOG_FILE), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("Sous Chefs/Seated", text)
        self.assertIn("VERSION 1", text)
        tex = os.path.join(self.lib, S.TEXTURE_DIR)
        self.assertGreater(len([n for n in os.listdir(tex) if n.endswith(".webp")]), 20)
        self.assertEqual(len(_ours(self.libs, self.lib)), 1)
        self.assertEqual(_ours(self.libs, self.lib)[0].name, S.LIBRARY_NAME)
        # second run (next start-up): nothing copied, nothing added
        mtime = os.stat(dst).st_mtime_ns
        r2 = S.install_library()
        self.assertFalse(r2["copied"])
        self.assertFalse(r2["added"])
        self.assertEqual(os.stat(dst).st_mtime_ns, mtime)
        self.assertEqual(len(_ours(self.libs, self.lib)), 1)

    def test_changed_shipped_file_is_copied_again(self):
        S.install_library()
        dst = os.path.join(self.lib, S.ASSET_FILE)
        with open(dst, "ab") as f:                   # an older / different copy in the folder
            f.write(b"x")
        with open(os.path.join(self.lib, S._ASSET_STAMP), "w") as f:
            f.write("old")
        self.assertTrue(S.install_library()["copied"])
        self.assertEqual(_md5(dst), _md5(S.shipped_asset_file()))

    def test_dragged_figure_finds_its_textures(self):
        """Append (what an Asset Browser drop does by default) into a saved file elsewhere: the
        relative texture paths are rebased and the images load."""
        S.install_library()
        bpy.ops.wm.read_factory_settings(use_empty=True)
        other = tempfile.mkdtemp()
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(other, "ship.blend"))
        p = os.path.join(self.lib, S.ASSET_FILE)
        bpy.ops.wm.append(filepath=p + "/Object/Sous Chef Gek Seated", directory=p + "/Object/",
                          filename="Sous Chef Gek Seated")
        obj = bpy.data.objects.get("Sous Chef Gek Seated")
        self.assertIsNotNone(obj)
        self.assertIn(S.TAG, obj)
        self.assertTrue(bpy.data.images)
        for img in bpy.data.images:
            self.assertTrue(os.path.isfile(bpy.path.abspath(img.filepath)), img.filepath)
            self.assertGreater(img.size[0], 0, img.filepath)
        shutil.rmtree(other, ignore_errors=True)

    def test_no_shipped_file_does_nothing(self):
        real = S.shipped_asset_file
        S.shipped_asset_file = lambda: os.path.join(self.root, "missing.blend")
        try:
            r = S.install_library()
        finally:
            S.shipped_asset_file = real
        self.assertEqual(r["skipped"], "no shipped asset file")
        self.assertEqual(_ours(self.libs, self.lib), [])

    def test_setup_is_explicit_and_removal_keeps_copied_files(self):
        self.assertFalse(bpy.app.timers.is_registered(S._install_library_once))
        self.assertEqual(_ours(self.libs, self.lib), [])
        zk.unregister()
        zk.register()
        self.assertFalse(bpy.app.timers.is_registered(S._install_library_once))
        self.assertEqual(_ours(self.libs, self.lib), [])

        result = bpy.ops.object.zk_chefs_setup_library()
        self.assertIn('FINISHED', result)
        dst = os.path.join(self.lib, S.ASSET_FILE)
        self.assertTrue(os.path.isfile(dst))
        self.assertEqual(len(_ours(self.libs, self.lib)), 1)

        result = bpy.ops.object.zk_chefs_remove_library()
        self.assertIn('FINISHED', result)
        self.assertEqual(_ours(self.libs, self.lib), [])
        self.assertTrue(os.path.isfile(dst), "removing the preference entry must leave copied files in place")

        # Disabling the add-on removes its entry but leaves its copied library files.
        S.install_library()
        zk.unregister()
        self.assertEqual(_ours(self.libs, self.lib), [])
        self.assertTrue(os.path.isfile(dst))
        zk.register()

    def test_user_library_elsewhere_is_left_alone(self):
        other = os.path.join(self.root, "mine")
        os.makedirs(other)
        self.libs.new(name="Mine", directory=other)
        S.install_library()
        S.remove_library()
        self.assertEqual(len(_ours(self.libs, other)), 1)
        self.libs.remove(_ours(self.libs, other)[0])


if __name__ == "__main__":
    unittest.main()
