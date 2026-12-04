"""Real Blender imports of the model zips in Test_Data\\3D_ModelZips (needs bpy; skipped without it).

Each zip is copied to a temp folder and imported with File > Import > Model Monkey's operator.
The check is the outcome in Blender: the import finishes, and the base colour of a material is
fed by an image (named when the pack is known). Run in the cloud container (the device's
Python 3.10 can't install bpy), with the zips staged: MM_TESTDATA=<folder with the zips>.

Big packs (>50 MB) only run with MM_TEST_ALL=1. Packs not listed in CASES are imported and
must at least finish with an image on some base colour; add them to CASES with what is expected.
"""
import importlib
import os
import shutil
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mm_testdata as td  # noqa: E402

try:
    import bpy
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
BIG = 50 * 1024 * 1024
FINISHED, CANCELLED = {'FINISHED'}, {'CANCELLED'}

# zip name -> (operator result, a base-colour image name that must appear, or None)
CASES = {
    "sams-lightcycle.zip": (FINISHED, "LightCycleSam_color_BLUE_light"),          # colour variant name, no FBX materials (0.11.24)
    "ballista.zip": (FINISHED, "lowpoly_DefaultMaterial_BaseColor"),              # fbx + textures matched by name
    "denis-villeneuve-dune-ornithopter-uv-rigged.zip": (FINISHED, "DV_sandy"),   # fbx references one atlas
    "battlestar-galactica-viper-mark-2.zip": (FINISHED, "skin"),                  # .blend with its own image
    "belbullab-22-starfighter-soulless-one.zip": (FINISHED, "Belbullab22_Body"),  # zip inside zip
    "darth-mauls-sith-infiltrator-scimitar.zip": (FINISHED, "Scimitar_rear"),     # zip inside zip
    "decepticon-battle-ship-transformers-human-allian.zip": (FINISHED, "Fighter_Diffuse"),
    "ARC-40b.zip": (CANCELLED, None),          # .alo model: nothing Blender can import
    "corvette-f3-by-rm.zip": (FINISHED, None),  # FBX + OBJ: the model picker opens, nothing imports until chosen (own test below)
    "serenity.zip": (FINISHED, "erged_diffuse"),  # same maps twice (textures/ + nested zip): one set (>50 MB: MM_TEST_ALL)
    # the same models in two formats (Sketchfab "source" download vs glTF)
    "space-ship.zip": (FINISHED, "blinn3SG_albedo"),          # fbx in nested zip
    "space_ship.zip": (FINISHED, "blinn3SG_baseColor"),       # glTF
    "swbf2custom_-_anakins_eta-2_actis_interceptor.zip": (FINISHED, "Skin_baseColor"),   # glTF
    "swbf2custom-anakins-eta-2-actis-interceptor.zip": (FINISHED, "skin_Anakin_Skywalker"),   # OBJ without its .mtl
}

# Packs where only some materials can be textured; the import must finish but need not wire a base colour.
PARTIAL = {}
MULTI_MODEL = {"corvette-f3-by-rm.zip"}   # two models in the pack: the operator opens the picker instead of importing

PAIRS = [("space-ship.zip", "space_ship.zip"),
         ("swbf2custom-anakins-eta-2-actis-interceptor.zip", "swbf2custom_-_anakins_eta-2_actis_interceptor.zip")]
SLOTS = ("Base Color", "Metallic", "Roughness", "Normal", "Emission Color")


def mm_first_image_name(mod, principled):
    hit = mod._first_image(principled.inputs["Base Color"])
    return hit.image.name if hit is not None and hit.image is not None else ""


def base_color_images(mod):
    names = []
    for m in bpy.data.materials:
        if m.node_tree is None:
            continue
        for n in m.node_tree.nodes:
            if n.type == 'BSDF_PRINCIPLED':
                hit = mod._first_image(n.inputs["Base Color"])
                if hit is not None and hit.image is not None:
                    names.append(os.path.splitext(hit.image.name)[0])
    return names


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy==5.3.*)")
@unittest.skipUnless(td.zips(), "no zips in %s" % td.DATA_DIR)
class ModelZipImports(unittest.TestCase):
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

    def import_zip(self, zp):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with tempfile.TemporaryDirectory() as tmp:
            dst = shutil.copy(zp, tmp)
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                result = bpy.ops.import_scene.zk_model_monkey(filepath=dst)
            names = base_color_images(self.mod)
            dep = [str(w.message) for w in caught if "use_nodes" in str(w.message)]
        return result, names, dep

    def test_each_zip(self):
        for zp in td.zips():
            if zp.stat().st_size > BIG and not os.environ.get("MM_TEST_ALL"):
                continue
            with self.subTest(zip=zp.name):
                result, names, dep = self.import_zip(zp)
                want_result, want_img = CASES.get(zp.name, (FINISHED, None))
                self.assertEqual(result, want_result)
                self.assertEqual(dep, [], "deprecation warning from the add-on")
                if want_result == FINISHED and zp.name in MULTI_MODEL:
                    continue
                if want_result == FINISHED:
                    self.assertTrue(bpy.data.objects, "no objects imported")
                    if zp.name not in PARTIAL:
                        self.assertTrue(names, "no material has an image on its base colour")
                    if want_img:
                        self.assertTrue(any(want_img in n for n in names), (want_img, names))
                else:
                    self.assertFalse(bpy.data.objects)

    def test_fbx_pack_metallic_not_left_at_one(self):
        """Blender's FBX importer leaves Metallic at 1.0; a textured material with no metal map must not keep it."""
        zps = [z for z in td.zips() if z.name == "denis-villeneuve-dune-ornithopter-uv-rigged.zip"]
        if not zps:
            self.skipTest("pack not available")
        result, names, _dep = self.import_zip(zps[0])
        self.assertEqual(result, FINISHED)
        for m in bpy.data.materials:
            p = next((n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
            if p is None or not any(n.type == 'TEX_IMAGE' and n.image for n in m.node_tree.nodes):
                continue
            sock = p.inputs["Metallic"]
            self.assertTrue(sock.is_linked or sock.default_value < 0.999, m.name)

    def test_counter_matches_wired_textures(self):
        """The summary used to say '0/0 materials textured' when textures came via relinking."""
        zps = [z for z in td.zips() if z.name == "belbullab-22-starfighter-soulless-one.zip"]
        if not zps:
            self.skipTest("pack not available")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with tempfile.TemporaryDirectory() as tmp:
            dst = shutil.copy(zps[0], tmp)
            prefs = self.mod._DefaultPrefs()
            job = self.mod.prepare_job(dst, prefs, [])
            _lines, stats = self.mod.import_models(bpy.context, job, job.models[:1], prefs)
        self.assertGreaterEqual(stats["materials"], 3)
        self.assertGreaterEqual(stats["textured"], 3)

    def wired_slots(self, zp):
        """{material name without .001: set of Principled inputs fed by an image}"""
        self.import_zip(zp)
        out = {}
        for m in bpy.data.materials:
            p = next((n for n in (m.node_tree.nodes if m.node_tree else []) if n.type == 'BSDF_PRINCIPLED'), None)
            if p is None:
                continue
            key = m.name.split(".0")[0]
            out[key] = {s for s in SLOTS if p.inputs[s].is_linked and self.mod._first_image(p.inputs[s]) is not None}
        return out

    def _pair(self, a, b):
        have = {z.name: z for z in td.zips()}
        if a not in have or b not in have:
            self.skipTest("pair not available")
        return self.wired_slots(have[a]), self.wired_slots(have[b])

    def test_space_ship_same_in_both_formats(self):
        fbx, gltf = self._pair(*PAIRS[0])
        self.assertEqual(set(SLOTS), fbx["blinn3SG"])
        self.assertEqual(fbx, gltf)

    def test_anakin_eta2_same_in_both_formats(self):
        """The OBJ pack has no .mtl and sloppy names. Skin and astromech must end up like the glTF ones;
        its glass and engines have no maps of their own in that pack."""
        obj, gltf = self._pair(*PAIRS[1])
        for name in ("Skin", "astromech"):
            self.assertEqual(obj[name], gltf[name], name)
        self.assertEqual(obj["Skin"], {"Base Color", "Metallic", "Roughness", "Normal", "Emission Color"})

    def test_scimitar_red_glass_not_given_metal(self):
        zps = [z for z in td.zips() if z.name == "darth-mauls-sith-infiltrator-scimitar.zip"]
        if not zps:
            self.skipTest("pack not available")
        self.import_zip(zps[0])
        p = next(n for n in bpy.data.materials["Scimitar_transRed"].node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        self.assertFalse(p.inputs["Metallic"].is_linked or p.inputs["Roughness"].is_linked)

    def test_anakin_eta2_gltf_textures_counted(self):
        """1.0.3 reported '0/2 materials textured' for this pack, though Blender's glTF import had wired them."""
        zps = [z for z in td.zips() if z.name == PAIRS[1][1]]
        if not zps:
            self.skipTest("pack not available")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with tempfile.TemporaryDirectory() as tmp:
            dst = shutil.copy(zps[0], tmp)
            prefs = self.mod._DefaultPrefs()
            job = self.mod.prepare_job(dst, prefs, [])
            _lines, stats = self.mod.import_models(bpy.context, job, job.models[:1], prefs)
        self.assertEqual((stats["materials"], stats["textured"]), (4, 3))   # glass has no texture
        slots = {k: v for k, v in
                 ((m.name, {s for s in SLOTS if next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
                            .inputs[s].is_linked}) for m in bpy.data.materials)}
        self.assertTrue({"Base Color", "Metallic", "Roughness", "Normal"} <= slots["Skin"], slots)

    def test_podracer_every_material_gets_its_maps_and_nothing_is_magenta(self):
        """Two Material__N texture sets for 'Material #2/#4/#41', an FBX '..' path and an empty map path."""
        zps = [z for z in td.zips() if z.name == "ben-quadinaros-podracer.zip"]
        if not zps:
            self.skipTest("pack not available")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with tempfile.TemporaryDirectory() as tmp:
            dst = shutil.copy(zps[0], tmp)
            bpy.ops.import_scene.zk_model_monkey(filepath=dst)
            want = {"Base Color", "Metallic", "Roughness", "Normal"}
            for name in ("Material #2", "Material #4"):
                p = next(n for n in bpy.data.materials[name].node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
                self.assertEqual({k for k in want if p.inputs[k].is_linked}, want, name)
            for m in bpy.data.materials:
                for n in m.node_tree.nodes:
                    if n.type == 'TEX_IMAGE' and any(o.is_linked for o in n.outputs) and n.image:
                        self.assertTrue(os.path.isfile(bpy.path.abspath(n.image.filepath)), (m.name, n.image.name))

    def _slots(self, mat_name):
        m = bpy.data.materials[mat_name]
        p = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        return {i.name for i in p.inputs if i.is_linked}, p

    def test_borderlands_hull_not_made_invisible_by_blank_opacity(self):
        zps = [z for z in td.zips() if z.name == "borderlands-style-space-ship.zip"]
        if not zps:
            self.skipTest("pack not available")
        self.import_zip(zps[0])
        got, _ = self._slots("fuselaje")
        self.assertNotIn("Alpha", got)
        self.assertTrue({"Base Color", "Metallic", "Roughness", "Normal", "Emission Color"} <= got, got)

    def test_epsteins_yacht_single_atlas_on_every_material(self):
        zps = [z for z in td.zips() if z.name == "epsteins-yacht-the-expanse.zip"]
        if not zps:
            self.skipTest("pack not available")
        self.import_zip(zps[0])
        self.assertEqual(len(bpy.data.materials), 8)
        for m in bpy.data.materials:
            self.assertIn("Base Color", self._slots(m.name)[0], m.name)

    def test_space_ship_2_hull_keeps_its_own_texture(self):
        """Material.007 refers to vaisseau_color.png; the solar-cell set belongs to the ring (Material.002)."""
        zps = [z for z in td.zips() if z.name == "space-ship (2).zip"]
        if not zps:
            self.skipTest("pack not available")
        self.import_zip(zps[0])
        _got, p = self._slots("Material.007")
        self.assertIn("vaisseau", mm_first_image_name(self.mod, p))
        self.assertNotIn("SolarCells", mm_first_image_name(self.mod, p))
        self.assertIn("Base Color", self._slots("Material.002")[0])

    def test_trade_federation_3mf_textures_and_colours(self):
        """The pack holds tflc.stl (no UVs) and tflc.3mf (14 textured parts + 10 plain colours, in mm)."""
        zps = [z for z in td.zips() if z.name.startswith("trade-federation-landing-ship")]
        if not zps:
            self.skipTest("pack not available")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with tempfile.TemporaryDirectory() as tmp:
            dst = shutil.copy(zps[0], tmp)
            prefs = self.mod._DefaultPrefs()
            job = self.mod.prepare_job(dst, prefs, [])
            self.assertEqual([os.path.splitext(m.path)[1] for m in job.models], [".3mf"])      # the .stl is dropped
            _lines, stats = self.mod.import_models(bpy.context, job, job.models, prefs)
            self.assertEqual((stats["materials"], stats["textured"]), (24, 14))
            self.assertGreaterEqual(sum(1 for o in bpy.data.objects if o.data.uv_layers), 2)   # the textured meshes
            dims = max(max(o.dimensions) for o in bpy.data.objects)
            self.assertAlmostEqual(dims, 0.2, delta=0.02)    # a 200 mm print model: units (mm) and the nested scale transforms apply
            for m in bpy.data.materials:
                for n in m.node_tree.nodes:
                    if n.type == 'TEX_IMAGE':
                        self.assertTrue(os.path.isfile(bpy.path.abspath(n.image.filepath)), n.image.name)

    def test_corvette_f3_obj_textured_when_fbx_is_unreadable(self):
        """The pack's FBX is version 6100 (Blender cannot read it); choosing every model must still texture the OBJ."""
        zps = [z for z in td.zips() if z.name == "corvette-f3-by-rm.zip"]
        if not zps:
            self.skipTest("pack not available")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with tempfile.TemporaryDirectory() as tmp:
            dst = shutil.copy(zps[0], tmp)
            prefs = self.mod._DefaultPrefs()
            job = self.mod.prepare_job(dst, prefs, [])
            lines, stats = self.mod.import_models(bpy.context, job, job.models, prefs)
        self.assertTrue(any("IMPORT FAILED" in l for l in lines))
        self.assertEqual((stats["materials"], stats["textured"]), (1, 1))
        self.assertTrue(any("diffuse" in n for n in base_color_images(self.mod)))

    def test_reimport_reuses_extraction(self):
        zps = [z for z in td.zips() if z.name == "ballista.zip"]
        if not zps:
            self.skipTest("ballista.zip not available")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with tempfile.TemporaryDirectory() as tmp:
            dst = shutil.copy(zps[0], tmp)
            self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=dst), FINISHED)
            folders = [p for p in Path(tmp).iterdir() if p.is_dir()]
            self.assertEqual(len(folders), 1)
            self.assertEqual(bpy.ops.import_scene.zk_model_monkey(filepath=dst), FINISHED)
            self.assertEqual(len([p for p in Path(tmp).iterdir() if p.is_dir()]), 1)  # no ballista_2


if __name__ == "__main__":
    unittest.main()
