"""Model Monkey inside Ziggy's Kitchen (0.11.23; ported from the separate add-on's mm_tests\\test_model_monkey_addon.py).
Blender tests for model_monkey (needs bpy: pip install bpy==5.3.*; skipped without it).

Covers register/unregister, safe ZIP extraction and RAR preflight, reuse/nested archives,
and end-to-end imports of model packs and textures.
ZK_ADDON=<folder> tests another copy of Ziggy's Kitchen.
"""
import importlib
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

try:
    import bpy  # noqa: F401
except Exception:  # pragma: no cover
    bpy = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mm_3mf import make_3mf  # noqa: E402
from mm_rar import make_rar  # noqa: E402  (builds a .rar with no rar program)


def _has_7z_cli():
    if any(shutil.which(n) for n in ("7z", "7zz")):
        return True
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("ProgramW6432")):
        if base and os.path.isfile(os.path.join(base, "7-Zip", "7z.exe")):
            return True
    return False


HAVE_RAR_TOOL = _has_7z_cli()

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))

CUBE_OBJ = b"""mtllib cube.mtl
o Cube
v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
vt 0 0
vt 1 0
vt 1 1
vt 0 1
usemtl Hull_Mat
f 1/1 2/2 3/3 4/4
"""
CUBE_MTL = b"newmtl Hull_Mat\nKd 0.8 0.8 0.8\n"


def tiny_png():
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"\x00\xff\x00\x00"
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy==5.3.*)")
class ModelMonkeyAddon(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        if not (ADDON / "model_monkey.py").exists():
            raise unittest.SkipTest("Model Monkey is part of Ziggy's Kitchen from 0.11.23")
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.mod = sys.modules[f"{ADDON.name}.model_monkey"]

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def make_zip(self, name, entries):
        p = self.dir / name
        with zipfile.ZipFile(p, "w") as z:
            for k, v in entries.items():
                z.writestr(k, v)
        return str(p)

    # -- registration -------------------------------------------------
    def test_registered(self):
        self.assertTrue(hasattr(bpy.ops.import_scene, "zk_model_monkey"))
        panels = [c for c in bpy.types.Panel.__subclasses__() if getattr(c, "bl_label", "") == "Model Monkey"]
        self.assertTrue(panels, "Model Monkey panel in the Ziggy's Kitchen tab")
        self.assertEqual(panels[0].bl_category, "Ziggy's Kitchen")

    # -- safe_extract -------------------------------------------------
    def test_path_traversal_skipped(self):
        z = self.make_zip("evil.zip", {"ok/a.txt": b"a", "../escape.txt": b"x",
                                       "/abs.txt": b"x", "C:/win.txt": b"x",
                                       "sub/../../up.txt": b"x"})
        notes = []
        dest = self.dir / "out"
        self.mod.safe_extract(z, str(dest), notes)
        self.assertTrue((dest / "ok" / "a.txt").exists())
        self.assertFalse((self.dir / "escape.txt").exists())
        self.assertFalse((self.dir / "up.txt").exists())
        self.assertEqual(sorted(p.name for p in dest.rglob("*") if p.is_file()), ["a.txt"])
        self.assertTrue(any("unsafe" in n for n in notes))

    def test_junk_files_not_extracted(self):
        z = self.make_zip("j.zip", {"__MACOSX/._a": b"x", "m/.DS_Store": b"x", "m/Thumbs.db": b"x", "m/a.obj": b"o"})
        dest = self.dir / "out"
        self.mod.safe_extract(z, str(dest), [])
        self.assertEqual(sorted(p.name for p in dest.rglob("*") if p.is_file()), ["a.obj"])

    def test_zip_bomb_limit(self):
        z = self.make_zip("b.zip", {"a.bin": b"x" * 100})
        old = self.mod.MAX_UNCOMPRESSED
        self.mod.MAX_UNCOMPRESSED = 10
        try:
            with self.assertRaises(ValueError):
                self.mod.safe_extract(z, str(self.dir / "out"), [])
        finally:
            self.mod.MAX_UNCOMPRESSED = old

    def test_zip_entry_cap_checked_before_zipfile_parses_directory(self):
        z = self.make_zip("many.zip", {"one.bin": b"x"})
        with mock.patch.object(self.mod, "MAX_ARCHIVE_ENTRIES", 0), \
                mock.patch.object(self.mod.zipfile, "ZipFile") as zip_file:
            with self.assertRaises(ValueError):
                self.mod.safe_extract(z, str(self.dir / "out"), [])
            zip_file.assert_not_called()

    # -- prepare_job --------------------------------------------------
    def test_prepare_job_scans_models_largest_first_and_reuses(self):
        z = self.make_zip("pack.zip", {"a/small.obj": b"o", "b/big.obj": b"o" * 50, "t.png": tiny_png()})
        prefs = self.mod._DefaultPrefs()
        job = self.mod.prepare_job(z, prefs, [])
        self.assertEqual([m.rel for m in job.models], ["b/big.obj", "a/small.obj"])
        self.assertFalse(job.reused)
        job2 = self.mod.prepare_job(z, prefs, [])
        self.assertTrue(job2.reused)
        self.assertEqual(job.extract_dir, job2.extract_dir)

    def test_nested_zip_unpacked(self):
        inner = self.make_zip("inner.zip", {"m.obj": b"o"})
        data = Path(inner).read_bytes()
        os.remove(inner)
        outer = self.make_zip("outer.zip", {"inner.zip": data})
        job = self.mod.prepare_job(outer, self.mod._DefaultPrefs(), [])
        self.assertEqual(len(job.models), 1)

    def test_bad_zip_raises(self):
        p = self.dir / "bad.zip"
        p.write_bytes(b"not a zip")
        with self.assertRaises(zipfile.BadZipFile):
            self.mod.prepare_job(str(p), self.mod._DefaultPrefs(), [])

    # -- end to end ---------------------------------------------------
    def test_import_obj_with_texture(self):
        z = self.make_zip("hull_pack.zip", {"cube.obj": CUBE_OBJ, "cube.mtl": CUBE_MTL,
                                            "tex/Hull_BaseColor.png": tiny_png()})
        bpy.ops.wm.read_factory_settings(use_empty=True)
        r = bpy.ops.import_scene.zk_model_monkey(filepath=z)
        self.assertEqual(r, {'FINISHED'})
        mats = [m for m in bpy.data.materials if m.name.startswith("Hull_Mat")]
        self.assertTrue(mats)
        imgs = [n.image for n in mats[0].node_tree.nodes if n.type == 'TEX_IMAGE' and n.image]
        self.assertTrue(any("Hull_BaseColor" in i.name for i in imgs), [i.name for i in imgs])

    def _two_mat_zip(self, name, mats, files):
        obj = ["o P"]
        verts = ["v 0 0 0", "v 1 0 0", "v 0 1 0", "v 1 1 0"]
        lines = verts[:]
        for i, m in enumerate(mats):
            lines += ["usemtl %s" % m, "f 1 2 3", "f 2 4 3"]
        mtl = "".join("newmtl %s\nKd 0.5 0.5 0.5\n" % m for m in mats)
        entries = {"P.obj": ("mtllib P.mtl\n" + "\n".join(lines)).encode(), "P.mtl": mtl.encode()}
        entries.update({f: tiny_png() + (b'\0' * 2000 if 'E.' in f else b'') for f in files})   # emission files under 1.5 kB are treated as black
        return self.make_zip(name, entries)

    @staticmethod
    def _linked(mat):
        p = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        return {k for k in ("Base Color", "Metallic", "Roughness", "Normal", "Emission Color") if p.inputs[k].is_linked}

    def test_loose_file_names_and_leftover_pairing(self):
        """Material 'Skin' owns skin_Name.png + skinE.png (no type words); the 'eta' maps then fill its metal/rough/normal."""
        z = self._two_mat_zip("loose.zip", ["Skin", "Panel"],
                              ["t/skin_Anakin.png", "t/skinE.png", "t/eta_m.png", "t/eta_r.png", "t/eta_nm.png",
                               "t/Panel_BaseColor.png"])
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=z), {'FINISHED'})
        self.assertEqual(self._linked(bpy.data.materials["Skin"]),
                         {"Base Color", "Metallic", "Roughness", "Normal", "Emission Color"})
        self.assertEqual(self._linked(bpy.data.materials["Panel"]), {"Base Color"})

    def test_leftover_pairing_can_be_switched_off(self):
        z = self._two_mat_zip("loose_off.zip", ["Skin", "Panel"],
                              ["t/skin_Anakin.png", "t/eta_m.png", "t/eta_r.png", "t/eta_nm.png",
                               "t/Panel_BaseColor.png"])
        bpy.ops.wm.read_factory_settings(use_empty=True)
        prefs = self.mod._DefaultPrefs()
        prefs.pair_leftover_sets = False
        job = self.mod.prepare_job(z, prefs, [])
        self.mod.import_models(bpy.context, job, job.models[:1], prefs)
        self.assertEqual(self._linked(bpy.data.materials["Skin"]), {"Base Color"})

    def test_glassy_material_not_given_leftover_set(self):
        z = self._two_mat_zip("glass.zip", ["Hull", "Cockpit_Glass"],
                              ["t/Hull_BaseColor.png", "t/dull_metal_metallic.png", "t/dull_metal_roughness.png"])
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=z), {'FINISHED'})
        self.assertFalse({"Metallic", "Roughness"} & self._linked(bpy.data.materials["Cockpit_Glass"]))

    @staticmethod
    def _gray_png(v):
        def chunk(t, d):
            c = struct.pack(">I", len(d)) + t + d
            return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        raw = b"\x00" + bytes([v, v, v]) * 4 + b"\x00" + bytes([v, v, v]) * 4
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 2, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

    def test_solid_black_opacity_map_is_skipped(self):
        """A blank (all black) Opacity export would make the whole object invisible."""
        for value, expect_alpha in ((0, False), (255, True)):
            z = self.make_zip("op%d.zip" % value, {"cube.obj": CUBE_OBJ, "cube.mtl": CUBE_MTL,
                                                  "tex/Hull_BaseColor.png": tiny_png(),
                                                  "tex/Hull_Opacity.png": self._gray_png(value)})
            bpy.ops.wm.read_factory_settings(use_empty=True)
            self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=z), {'FINISHED'})
            self.assertEqual("Alpha" in self._linked_all(bpy.data.materials["Hull_Mat"]), expect_alpha, value)

    @staticmethod
    def _linked_all(mat):
        p = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        return {i.name for i in p.inputs if i.is_linked}

    def test_single_atlas_shared_by_every_material(self):
        z = self._two_mat_zip("atlas.zip", ["Wing", "Rudder"], ["maps/ColorMap_BaseColor.png"])
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=z), {'FINISHED'})
        for name in ("Wing", "Rudder"):
            self.assertIn("Base Color", self._linked_all(bpy.data.materials[name]))

    def test_atlas_not_shared_when_a_material_matched(self):
        z = self._two_mat_zip("atlas2.zip", ["Wing", "Rudder"], ["maps/Wing_BaseColor.png"])
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=z), {'FINISHED'})
        self.assertIn("Base Color", self._linked_all(bpy.data.materials["Wing"]))
        self.assertNotIn("Base Color", self._linked_all(bpy.data.materials["Rudder"]))

    # -- .3mf -----------------------------------------------------------
    def test_import_3mf_with_texture_colours_and_uvs(self):
        z = self.make_zip("pack3mf.zip", {"model.3mf": make_3mf(png=tiny_png())})
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=z), {'FINISHED'})
        (ob,) = [o for o in bpy.data.objects if o.type == 'MESH']
        self.assertEqual(ob.name, "Plate")
        self.assertEqual(len(ob.data.polygons), 3)
        self.assertEqual({m.name for m in ob.data.materials}, {"Hull Plate", "Blue paint"})
        tex = bpy.data.materials["Hull Plate"]
        node = next(n for n in tex.node_tree.nodes if n.type == 'TEX_IMAGE')
        self.assertEqual(node.image.name, "Hull Plate.png")
        self.assertEqual(node.extension, "REPEAT")
        self.assertTrue(any(l.is_linked for l in [next(n for n in tex.node_tree.nodes if n.type == 'BSDF_PRINCIPLED').inputs["Base Color"]]))
        uvs = [tuple(round(c, 3) for c in d.uv) for d in ob.data.uv_layers[0].data]
        self.assertEqual(uvs[:3], [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)])
        self.assertAlmostEqual(max(v.co.x for v in ob.data.vertices), 0.06, places=4)    # mm -> metres
        idx = [p.material_index for p in ob.data.polygons]
        self.assertEqual(idx[0], idx[1])
        self.assertNotEqual(idx[0], idx[2])

    def test_3mf_wins_over_stl_with_same_name(self):
        z = self.make_zip("both.zip", {"ship.3mf": make_3mf(png=tiny_png()), "ship.stl": b"solid x\nendsolid x\n"})
        job = self.mod.prepare_job(z, self.mod._DefaultPrefs(), [])
        self.assertEqual([os.path.basename(m.path) for m in job.models], ["ship.3mf"])

    def test_3mf_without_meshes_is_reported(self):
        z = self.make_zip("empty3mf.zip", {"m.3mf": make_3mf(png=None, with_texture=False, body="<resources/><build/>")})
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.zk_model_monkey(filepath=z)
        self.assertFalse(bpy.data.objects)

    def test_no_deprecation_warning_on_import(self):
        """Blender 5.x deprecates Material.use_nodes (even reading it warns): the add-on must not touch it."""
        import warnings
        z = self.make_zip("dep.zip", {"cube.obj": CUBE_OBJ, "cube.mtl": CUBE_MTL,
                                      "tex/Hull_BaseColor.png": tiny_png()})
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=z), {'FINISHED'})
        self.assertEqual([str(w.message) for w in caught if "use_nodes" in str(w.message)], [])

    def test_ensure_nodes_helper(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        m = bpy.data.materials.new("x")
        self.assertIsNotNone(self.mod._ensure_nodes(m))

    # -- last folder used by the file dialog --------------------------
    def test_last_dir_remembered_and_used(self):
        prefs = self.mod._DefaultPrefs()
        self.assertEqual(self.mod.last_dir(prefs), "")
        z = self.make_zip("lastdir.zip", {"readme.txt": b"x"})
        self.mod.remember_dir(prefs, z)
        self.assertEqual(os.path.realpath(prefs.last_dir), os.path.realpath(str(self.dir)))
        self.assertEqual(os.path.realpath(self.mod.last_dir(prefs)), os.path.realpath(str(self.dir)))

    def test_last_dir_falls_back_to_session_value_and_ignores_missing_folder(self):
        class NoPrefs:          # a preferences object that can't store it
            last_dir = ""
        self.mod._LAST_DIR = ""
        z = self.make_zip("sess.zip", {"a.txt": b"x"})
        self.mod.remember_dir(NoPrefs(), z)
        self.assertEqual(os.path.realpath(self.mod.last_dir(NoPrefs())), os.path.realpath(str(self.dir)))
        gone = self.dir / "gone"
        gone.mkdir()
        stale = type("P", (), {"last_dir": str(gone)})()
        self.mod._LAST_DIR = ""
        gone.rmdir()
        self.assertEqual(self.mod.last_dir(stale), "")

    def test_import_remembers_folder_unless_told_not_to(self):
        z = self.make_zip("rem.zip", {"readme.txt": b"x"})           # no model: still remembered
        self.mod._LAST_DIR = ""
        prefs = self.mod.get_prefs()
        try:
            prefs.last_dir = ""
        except Exception:
            pass
        bpy.ops.import_scene.zk_model_monkey(filepath=z, remember_dir=False)
        self.assertEqual(self.mod._LAST_DIR, "")
        bpy.ops.import_scene.zk_model_monkey(filepath=z)
        self.assertEqual(os.path.realpath(self.mod._LAST_DIR), os.path.realpath(str(self.dir)))

    def test_watch_folder_removed(self):
        """User 2026-11-25 (0.11.24): no watch-folder mechanics."""
        self.assertFalse(hasattr(self.mod, "watch_tick"))
        self.assertNotIn("watch_enabled", self.mod.KEPT)
        self.assertNotIn("watch_dir", self.mod.ZK_PG_mm_prefs.__annotations__)

    def test_picker_select_all(self):
        """User 2026-11-25 (0.11.24): the model picker has a Select All tick box."""
        objs = {"a/One.obj": CUBE_OBJ, "a/One.mtl": CUBE_MTL, "b/Two.obj": CUBE_OBJ, "b/Two.mtl": CUBE_MTL,
                "c/Three.obj": CUBE_OBJ, "c/Three.mtl": CUBE_MTL}
        z = self.make_zip("many.zip", objs)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        job = self.mod.prepare_job(z, self.mod._DefaultPrefs(), [])
        self.assertEqual(len(job.models), 3)
        self.assertIn("select_all", self.mod.ZK_OT_mm_pick_models.__annotations__)
        fake = type("P", (), {})()
        fake.items = [type("I", (), {"selected": i == 0})() for i in range(3)]
        self.assertFalse(self.mod._all_ticked(fake))
        self.mod._tick_all(fake, True)
        self.assertTrue(self.mod._all_ticked(fake))
        self.mod._tick_all(fake, False)
        self.assertFalse(any(it.selected for it in fake.items))
        # through the operator: every item unticked, Select All ticks them all, all three import
        self.mod._PENDING["t1"] = (job, [])
        items = [{"name": m.rel, "relpath": m.rel, "size": 1, "selected": False} for m in job.models]
        r = bpy.ops.object.zk_mm_pick_models('EXEC_DEFAULT', token="t1", items=items, select_all=True)
        self.assertEqual(r, {'FINISHED'})
        self.assertEqual(len([o for o in bpy.data.objects if o.type == 'MESH']), 3)

    def test_colour_variant_names_and_lone_atlas_for_bare_parts(self):
        """sams-lightcycle.zip (2026-11-25): textures 'LightCycleSam_color_BLUE_light.png' (type word
        before a colour variant) + 'NormalMap_(3).png' (no name), an FBX with no materials and parts
        named body / brake / LightCycleSam_WHEEL: every part gets the one textured material."""
        obj = (b"o body\nv 0 0 0\nv 1 0 0\nv 1 1 0\nvt 0 0\nvt 1 0\nvt 1 1\nf 1/1 2/2 3/3\n"
               b"o LightCycleSam_WHEEL\nv 0 0 1\nv 1 0 1\nv 1 1 1\nf 4/1 5/2 6/3\n")
        z = self.make_zip("cycle.zip", {"source/sam lightcycle1.obj": obj,
                                        "textures/LightCycleSam_color_BLUE_light.png": tiny_png() + b"\0" * 500,
                                        "textures/LightCycleSam_color_BLUE_light1.png": tiny_png(),
                                        "textures/NormalMap_(3).png": tiny_png()})
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=z), {'FINISHED'})
        meshes = [o for o in bpy.data.objects if o.type == 'MESH']
        self.assertEqual(len(meshes), 2)
        for o in meshes:
            mats = [s.material for s in o.material_slots if s.material]
            self.assertTrue(mats, o.name)
            imgs = {n.image.name for n in mats[0].node_tree.nodes if n.type == 'TEX_IMAGE' and n.image}
            self.assertIn("LightCycleSam_color_BLUE_light.png", imgs, o.name)
            self.assertIn("NormalMap_(3).png", imgs, o.name)

    def test_invoke_without_file_opens_dialog_in_last_folder(self):
        self.mod._LAST_DIR = str(self.dir)
        seen = {}
        wm = bpy.context.window_manager
        orig = type(wm).fileselect_add if hasattr(type(wm), "fileselect_add") else None
        op = self.mod.IMPORT_SCENE_OT_zk_model_monkey
        inst = type("Fake", (), {})()
        inst.files, inst.directory, inst.filepath, inst.remember_dir = [], "", "", True
        inst._zip_paths = lambda: []

        class FakeWM:
            def fileselect_add(self, operator):
                seen["filepath"] = operator.filepath
                seen["directory"] = operator.directory

        class Ctx:
            window_manager = FakeWM()
            preferences = bpy.context.preferences
        result = op.invoke(inst, Ctx(), None)
        self.assertEqual(result, {'RUNNING_MODAL'})
        self.assertEqual(os.path.realpath(seen["directory"]), os.path.realpath(str(self.dir)))
        self.assertTrue(seen["filepath"].startswith(str(self.dir)))

    # -- result counters, metallic, Unity maps, no-model hints -------
    def _import(self, entries, prefs=None):
        z = self.make_zip("p.zip", entries)
        prefs = prefs or self.mod._DefaultPrefs()
        job = self.mod.prepare_job(z, prefs, [])
        bpy.ops.wm.read_factory_settings(use_empty=True)
        lines, stats = self.mod.import_models(bpy.context, job, job.models[:1], prefs)
        return lines, stats

    def test_counter_counts_textured_materials(self):
        lines, stats = self._import({"cube.obj": CUBE_OBJ, "cube.mtl": CUBE_MTL,
                                     "tex/Hull_BaseColor.png": tiny_png()})
        self.assertEqual((stats["materials"], stats["textured"]), (1, 1))

    def test_counter_counts_relinked_textures(self):
        mtl = b"newmtl Other_Name\nKd 0.8 0.8 0.8\nmap_Kd missing/dir/atlas.png\n"
        obj = CUBE_OBJ.replace(b"Hull_Mat", b"Other_Name")
        lines, stats = self._import({"cube.obj": obj, "cube.mtl": mtl, "tex/atlas.png": tiny_png()})
        self.assertEqual((stats["materials"], stats["textured"]), (1, 1), "\n".join(lines))

    def test_counter_untextured(self):
        lines, stats = self._import({"cube.obj": CUBE_OBJ, "cube.mtl": CUBE_MTL})
        self.assertEqual((stats["materials"], stats["textured"]), (1, 0))

    def _metal_of(self, name="Hull_Mat"):
        m = bpy.data.materials[name]
        p = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        return p.inputs["Metallic"]

    def test_metallic_one_reset_when_textured_without_metal_map(self):
        mtl = CUBE_MTL + b"Pm 1.0\n"
        lines, _ = self._import({"cube.obj": CUBE_OBJ, "cube.mtl": mtl, "tex/Hull_BaseColor.png": tiny_png()})
        self.assertEqual(self._metal_of().default_value, 0.0, "\n".join(lines))
        self.assertTrue(any("metallic was 1.0" in l for l in lines))

    def test_metallic_kept_with_metal_map_or_pref_off_or_untextured(self):
        mtl = CUBE_MTL + b"Pm 1.0\n"
        self._import({"cube.obj": CUBE_OBJ, "cube.mtl": mtl, "tex/Hull_BaseColor.png": tiny_png(),
                      "tex/Hull_Metallic.png": tiny_png()})
        self.assertTrue(self._metal_of().is_linked or self._metal_of().default_value == 1.0)
        off = self.mod._DefaultPrefs()
        off.fix_metallic = False
        self._import({"cube.obj": CUBE_OBJ, "cube.mtl": mtl, "tex/Hull_BaseColor.png": tiny_png()}, off)
        self.assertEqual(self._metal_of().default_value, 1.0)
        self._import({"cube.obj": CUBE_OBJ, "cube.mtl": mtl})
        self.assertEqual(self._metal_of().default_value, 1.0)       # nothing textured: author's value

    def test_unity_metallic_smoothness_wiring(self):
        self._import({"cube.obj": CUBE_OBJ, "cube.mtl": CUBE_MTL,
                      "tex/Hull_AlbedoTransparency.png": tiny_png(),
                      "tex/Hull_MetallicSmoothness.png": tiny_png()})
        m = bpy.data.materials["Hull_Mat"]
        p = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        metal_src = p.inputs["Metallic"].links[0].from_node
        self.assertEqual(metal_src.type, 'SEPARATE_COLOR')
        self.assertEqual(p.inputs["Metallic"].links[0].from_socket.name, "Red")
        inv = p.inputs["Roughness"].links[0].from_node
        self.assertEqual(inv.type, 'INVERT')
        self.assertEqual(inv.inputs["Color"].links[0].from_socket.name, "Alpha")
        self.assertEqual(inv.inputs["Color"].links[0].from_node.image.alpha_mode, 'STRAIGHT')

    # -- .rar support ---------------------------------------------------
    def _rar_pack(self):
        return make_rar({"cube.obj": CUBE_OBJ.encode() if isinstance(CUBE_OBJ, str) else CUBE_OBJ,
                         "cube.mtl": CUBE_MTL.encode() if isinstance(CUBE_MTL, str) else CUBE_MTL,
                         "tex/Hull_BaseColor.png": tiny_png()})

    def _write_rar(self, name, data=None):
        p = self.dir / name
        p.write_bytes(data if data is not None else self._rar_pack())
        return str(p)

    def _listing(self, members):
        records = []
        for name, fields in members:
            records.append("\n".join(["Path = " + name] + [f"{k} = {v}" for k, v in fields.items()]))
        return "Path = pack.rar\nType = Rar5\nPhysical Size = 10\n\n----------\n" + "\n\n".join(records) + "\n"

    def _preflight_with_listing(self, listing):
        def fake_popen(command, stdout, **_kwargs):
            stdout.write(listing.encode("utf-8"))

            class Done:
                returncode = 0

                def poll(self):
                    return self.returncode

            return Done()

        return mock.patch.object(self.mod.subprocess, "Popen", side_effect=fake_popen)

    def test_rar_preflight_accepts_safe_member(self):
        listing = self._listing([("models/cube.obj", {"Size": "10", "Attributes": "A", "Folder": "-"})])
        with self._preflight_with_listing(listing):
            self.mod._rar_preflight("7z", "pack.rar", self.mod._ExtractBudget())

    def test_rar_preflight_rejects_traversal_and_absolute_paths(self):
        for name in ("../escape.obj", "/absolute.obj", "C:/drive.obj"):
            listing = self._listing([(name, {"Size": "1", "Attributes": "A", "Folder": "-"})])
            with self.subTest(name=name), self._preflight_with_listing(listing):
                with self.assertRaises(ValueError):
                    self.mod._rar_preflight("7z", "pack.rar", self.mod._ExtractBudget())

    def test_rar_preflight_rejects_links_and_unknown_member_types(self):
        listings = (
            self._listing([("link", {"Size": "1", "Attributes": "A_ lrwxrwxrwx", "Folder": "-",
                                      "Symbolic Link": "target"})]),
            self._listing([("unknown", {"Size": "1", "Folder": "-"})]),
        )
        for listing in listings:
            with self.subTest(listing=listing), self._preflight_with_listing(listing):
                with self.assertRaises(ValueError):
                    self.mod._rar_preflight("7z", "pack.rar", self.mod._ExtractBudget())

    def test_rar_preflight_enforces_entry_and_size_limits(self):
        listing = self._listing([("large.bin", {"Size": "10", "Attributes": "A", "Folder": "-"})])
        with mock.patch.object(self.mod, "MAX_FILE_BYTES", 9), self._preflight_with_listing(listing):
            with self.assertRaises(ValueError):
                self.mod._rar_preflight("7z", "pack.rar", self.mod._ExtractBudget())
        with mock.patch.object(self.mod, "MAX_ARCHIVE_ENTRIES", 0), self._preflight_with_listing(listing):
            with self.assertRaises(ValueError):
                self.mod._rar_preflight("7z", "pack.rar", self.mod._ExtractBudget())
        pair = self._listing([
            ("first.bin", {"Size": "6", "Attributes": "A", "Folder": "-"}),
            ("second.bin", {"Size": "6", "Attributes": "A", "Folder": "-"}),
        ])
        with mock.patch.object(self.mod, "MAX_FILE_BYTES", 10), \
                mock.patch.object(self.mod, "MAX_UNCOMPRESSED", 10), self._preflight_with_listing(pair):
            with self.assertRaises(ValueError):
                self.mod._rar_preflight("7z", "pack.rar", self.mod._ExtractBudget())

    def test_rar_tools_only_returns_preflight_supported_cli(self):
        self.assertTrue(all(kind == "7z" for kind, _exe in self.mod.rar_tools()))

    @unittest.skipUnless(HAVE_RAR_TOOL, "no 7z/7zz CLI available for .rar extraction")
    def test_rar_7z_tools_extract(self):
        rar = self._write_rar("t.rar")
        for kind, exe in self.mod.rar_tools():
            with self.subTest(tool=kind):
                dest = self.dir / ("out_" + kind)
                real = self.mod.rar_tools
                self.mod.rar_tools = lambda kind=kind, exe=exe: [(kind, exe)]
                try:
                    self.mod.safe_extract(rar, str(dest), [])
                finally:
                    self.mod.rar_tools = real
                self.assertTrue((dest / "tex" / "Hull_BaseColor.png").exists())

    @unittest.skipUnless(HAVE_RAR_TOOL, "no 7z/7zz CLI available for .rar extraction")
    def test_rar_unsafe_and_junk_entries_skipped(self):
        rar = self._write_rar("evil.rar", make_rar({"ok/a.txt": b"a", "../escape.txt": b"x",
                                                    "Thumbs.db": b"x", "__MACOSX/b": b"x"}))
        dest = self.dir / "out"
        try:
            self.mod.safe_extract(rar, str(dest), [])
        except ValueError:
            pass            # a tool may refuse the whole archive; that is also safe
        self.assertFalse((self.dir / "escape.txt").exists())
        self.assertFalse((dest / "Thumbs.db").exists())
        self.assertFalse((dest / "__MACOSX").exists())
        self.assertEqual(list(self.dir.glob("mm_rar_*")), [])     # temp folder cleaned up

    @unittest.skipUnless(HAVE_RAR_TOOL, "no 7z/7zz CLI available for .rar extraction")
    def test_import_rar_with_texture(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=self._write_rar("hull_pack.rar")), {'FINISHED'})
        mats = [m for m in bpy.data.materials if m.name.startswith("Hull_Mat")]
        imgs = [n.image for n in mats[0].node_tree.nodes if n.type == 'TEX_IMAGE' and n.image]
        self.assertTrue(any("Hull_BaseColor" in i.name for i in imgs), [i.name for i in imgs])

    @unittest.skipUnless(HAVE_RAR_TOOL, "no 7z/7zz CLI available for .rar extraction")
    def test_rar_inside_zip(self):
        z = self.make_zip("wrapper.zip", {"source/pack.rar": self._rar_pack(), "readme.txt": b"hi"})
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=z), {'FINISHED'})
        self.assertTrue(bpy.data.objects)

    @unittest.skipUnless(HAVE_RAR_TOOL and shutil.which("false"), "needs a real 7z/7zz CLI and /bin/false")
    def test_rar_falls_back_to_next_tool(self):
        real_tools = self.mod.rar_tools()
        real = self.mod.rar_tools
        self.mod.rar_tools = lambda: [("7z", shutil.which("false"))] + real_tools
        try:
            dest = self.dir / "fb"
            self.mod.safe_extract(self._write_rar("fb.rar"), str(dest), [])
        finally:
            self.mod.rar_tools = real
        self.assertTrue((dest / "cube.obj").exists())

    def test_rar_without_a_tool_explains(self):
        real = self.mod.rar_tools
        self.mod.rar_tools = lambda: []
        try:
            with self.assertRaises(ValueError) as cm:
                self.mod.safe_extract(self._write_rar("n.rar"), str(self.dir / "o"), [])
            self.assertIn("7-Zip", str(cm.exception))
            bpy.ops.wm.read_factory_settings(use_empty=True)
            with self.assertRaises(RuntimeError) as cm2:      # a reported ERROR surfaces as RuntimeError in headless Blender
                bpy.ops.import_scene.zk_model_monkey(filepath=self._write_rar("m.rar"))
            self.assertIn("7-Zip", str(cm2.exception))
        finally:
            self.mod.rar_tools = real

    @unittest.skipUnless(HAVE_RAR_TOOL, "no 7z/7zz CLI available for .rar extraction")
    def test_damaged_rar_reports_instead_of_crashing(self):
        with self.assertRaises(ValueError):
            self.mod.safe_extract(self._write_rar("bad.rar", b"Rar!\x1a\x07\x00 not really"), str(self.dir / "o"), [])

    def test_operator_accepts_rar_and_zip_only(self):
        prop = self.mod.IMPORT_SCENE_OT_zk_model_monkey.__annotations__["filter_glob"]
        self.assertEqual(prop.keywords["default"], "*.zip;*.rar")

    def test_no_model_hint(self):
        for entries, word in [({"src/ship.rar": b"x", "t.png": tiny_png()}, ".rar"),
                              ({"ship.ALO": b"x"}, ".alo")]:
            z = self.make_zip("h%s.zip" % word[1:], entries)
            job = self.mod.prepare_job(z, self.mod._DefaultPrefs(), [])
            hint = self.mod.no_model_hint(job.extract_dir)
            self.assertIn(word, hint)
        z = self.make_zip("plain.zip", {"readme.txt": b"x"})
        job = self.mod.prepare_job(z, self.mod._DefaultPrefs(), [])
        self.assertEqual(self.mod.no_model_hint(job.extract_dir), "")

    def test_no_models_cancelled(self):
        z = self.make_zip("empty.zip", {"readme.txt": b"hi"})
        self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=z), {'CANCELLED'})


if __name__ == "__main__":
    unittest.main()
