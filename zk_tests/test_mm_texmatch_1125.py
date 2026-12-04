"""Tests for ziggys_kitchen/mm_texmatch.py (pure Python, no Blender)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
sys.path.insert(0, str(ADDON))
try:
    import mm_texmatch as tm  # noqa: E402
except ImportError:     # the installed add-on has Model Monkey only from 0.11.23
    raise unittest.SkipTest("mm_texmatch.py not in this add-on version")


def touch(root, rel, data=b"x"):
    p = Path(root, rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


class Tokenize(unittest.TestCase):
    def test_camel_and_separators(self):
        self.assertEqual(tm.tokenize("Hull_BaseColor"), ["hull", "base", "color"])
        self.assertEqual(tm.tokenize("HullNormalMap"), ["hull", "normal", "map"])

    def test_atomic_flags(self):
        self.assertIn("srgb", tm.tokenize("hull_sRGB"))
        self.assertIn("4k", tm.tokenize("hull_4K_albedo"))
        self.assertNotIn("4k", tm.tokenize("hull4k_albedo"))  # glued to a word: not a resolution

    def test_norm_drops_digits_stop_words_and_plurals(self):
        self.assertEqual(tm.norm_tokens(("blasters", "mat", "01", "2k")), ("blaster",))
        self.assertEqual(tm.norm_tokens(("glass",)), ("glass",))  # 'ss' not stemmed


class Classify(unittest.TestCase):
    def slot(self, stem):
        r = tm.classify(stem)
        return r and r[0]

    def test_common_names(self):
        for stem, slot in [("Hull_BaseColor", "base"), ("hull_albedo", "base"),
                           ("hull_Normal", "normal"), ("hull_roughness", "rough"),
                           ("hull_metallic", "metal"), ("hull_AO", "ao"),
                           ("hull_emissive", "emit"), ("hull_opacity", "opacity"),
                           ("hull_ORM", "orm"), ("hull_MetallicRoughness", "mr")]:
            self.assertEqual(self.slot(stem), slot, stem)

    def test_prefix_returned(self):
        slot, rank, prefix, flip = tm.classify("Hull_Panel_Albedo")
        self.assertEqual(prefix, ["hull", "panel"])

    def test_normal_flip_flags(self):
        self.assertTrue(tm.classify("hull_normal_dx")[3])
        self.assertFalse(tm.classify("hull_normal_gl")[3])
        self.assertTrue(tm.classify("hull_NormalDX")[3])
        self.assertIsNone(tm.classify("hull_normal")[3])

    def test_trailing_flags_and_numbers_ignored(self):
        self.assertEqual(self.slot("hull_albedo_4k"), "base")
        self.assertEqual(self.slot("hull_albedo_1001"), "base")

    def test_unknown_name(self):
        self.assertIsNone(tm.classify("holiday_photo"))

    def test_rank_prefers_basecolor_over_diffuse(self):
        self.assertLess(tm.classify("a_basecolor")[1], tm.classify("a_diffuse")[1])


class Conventions(unittest.TestCase):
    """Naming conventions from common sources that must keep working (Sketchfab, Substance, Unity, UDIM)."""
    CASES = {
        "base": ["Hull_BaseColor", "Hull_albedo", "Hull_diffuse", "Hull_Diff", "T_Hull_BC", "Hull_AlbedoTransparency",
                 "Hull_Base_Colour", "Hull_AlbedoMap", "Hull_BaseColor.1001", "Hull_1001_BaseColor", "Hull_diffuse_4k", "00_BaseColor_Merged"],
        "normal": ["Hull_normal", "Hull_Normal_OpenGL", "Hull_nrm", "Hull_NormalMap", "Hull_normalGL", "Hull_Normal_DX"],
        "rough": ["Hull_Roughness", "Hull_Rough"],
        "metal": ["Hull_Metallic", "Hull_Metalic"],
        "orm": ["T_Hull_ORM", "Hull_ARM"],
        "ao": ["T_Hull_AO", "Hull_Occlusion", "Hull_Ambient_Occlusion"],
        "emit": ["Hull_Emissive", "Hull_Emission", "Hull_Glow", "Hull_Illum"],
        "opacity": ["Hull_Opacity", "Hull_Alpha"],
        "mr": ["Hull_MetalRough"],
        "ms": ["Hull_MetallicSmoothness", "Hull_MetalSmoothness"],
    }

    def test_conventions(self):
        for slot, stems in self.CASES.items():
            for stem in stems:
                with self.subTest(stem=stem):
                    hit = tm.classify(stem)
                    self.assertIsNotNone(hit, stem)
                    self.assertEqual(hit[0], slot)

    def test_udim_tile_number_not_part_of_identity(self):
        self.assertEqual(tm.classify("Hull_1001_BaseColor")[2], ["hull", "1001"])
        self.assertEqual(tm.norm_tokens(tm.classify("Hull_1001_BaseColor")[2]), ("hull",))


class ShortSuffixes(unittest.TestCase):
    """Single-letter suffixes (T_Hull_N ...), bare base-colour names, 'Merged', 'Metalic', Unity packs."""

    def scan(self, names):
        with tempfile.TemporaryDirectory() as r:
            for n in names:
                touch(r, n)
            files, _ = tm.scan_textures(r)
            sets = tm.build_sets(files)
            return {f.rel: f.slot for f in files}, sets

    def test_unreal_style_letters(self):
        slots, sets = self.scan(["T_Hull_D.png", "T_Hull_N.png", "T_Hull_R.png", "T_Hull_M.png", "T_Hull_E.png"])
        self.assertEqual(slots, {"T_Hull_D.png": "base", "T_Hull_N.png": "normal", "T_Hull_R.png": "rough",
                                 "T_Hull_M.png": "metal", "T_Hull_E.png": "emit"})
        self.assertEqual(len(sets), 1)

    def test_bare_name_is_base_next_to_n(self):          # ARC-40b: RV_ARC40B.dds + RV_ARC40B_N.dds
        slots, sets = self.scan(["RV_ARC40B.dds", "RV_ARC40B_N.dds", "p_particle_yvaw.dds"])
        self.assertEqual(slots, {"RV_ARC40B.dds": "base", "RV_ARC40B_N.dds": "normal"})
        self.assertEqual(len(sets), 1)

    def test_bare_name_stays_unclassified_alone(self):
        slots, sets = self.scan(["skin.png"])
        self.assertEqual((slots, sets), ({}, []))

    def test_left_right_pair_is_not_roughness(self):
        slots, sets = self.scan(["Panel_L.png", "Panel_R.png"])
        self.assertEqual((slots, sets), ({}, []))

    def test_lone_letter_not_accepted(self):
        for name in ("Hull_N.png", "Hull_D.png", "Hull_R.png"):
            self.assertEqual(self.scan([name])[0], {}, name)

    def test_letter_next_to_strict_names(self):
        slots, _ = self.scan(["Hull_BaseColor.png", "Hull_R.png"])
        self.assertEqual(slots["Hull_R.png"], "rough")

    def test_letters_in_different_folders_do_not_mix(self):
        slots, _ = self.scan(["a/Hull_N.png", "b/Hull_D.png"])
        self.assertEqual(slots, {})

    def test_merged_and_misspelt_names(self):             # serenity.zip
        slots, sets = self.scan(["textures/00_BaseColor_Merged.jpeg", "textures/00_Normal_Merged.jpeg",
                                 "textures/00_Metalic_merged.jpeg", "textures/00_Roughness_Merged.jpeg",
                                 "textures/00_Mixed_AO_Merged.jpeg", "textures/00_Emissive_merged.jpeg"])
        self.assertEqual(sorted(slots.values()), ["ao", "base", "emit", "metal", "normal", "rough"])
        self.assertEqual(len(sets), 1)                    # 'Mixed' / 'Merged' are not part of the identity

    def test_unity_metallic_smoothness(self):
        self.assertEqual(tm.classify("Hull_MetallicSmoothness")[0], "ms")
        slots, sets = self.scan(["Hull_AlbedoTransparency.png", "Hull_MetallicSmoothness.png"])
        self.assertEqual(slots["Hull_MetallicSmoothness.png"], "ms")
        self.assertTrue(sets[0].usable())


class Scan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_preview_dirs_excluded_and_non_images_skipped(self):
        touch(self.root, "tex/hull_albedo.png")
        touch(self.root, "Renders/hull_albedo.png")
        touch(self.root, "tex/readme.txt")
        files, imgs = tm.scan_textures(self.root)
        self.assertEqual([f.rel for f in files], ["tex/hull_albedo.png"])
        self.assertEqual(len(imgs), 1)

    def test_unclassified_images_still_listed(self):
        touch(self.root, "tex/logo.png")
        files, imgs = tm.scan_textures(self.root)
        self.assertEqual(files, [])
        self.assertEqual(len(imgs), 1)

    def test_dir_tokens_skip_generic_folders(self):
        touch(self.root, "Wing/Textures/4K/albedo.png")
        files, _ = tm.scan_textures(self.root)
        self.assertEqual(files[0].dir_tokens, ("wing",))

    def test_specgloss_folder_flagged(self):
        touch(self.root, "Wing/SpecularGlossiness/wing_diffuse.png")
        files, _ = tm.scan_textures(self.root)
        self.assertTrue(files[0].specgloss_path)


class SetsAndMatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.tmp.name
        for rel in ["tex/Hull_BaseColor.png", "tex/Hull_Normal.png", "tex/Hull_Roughness.png",
                    "tex/Wing_BaseColor.png", "tex/Wing_Normal.png"]:
            touch(r, rel)
        files, self.imgs = tm.scan_textures(r)
        self.sets = tm.build_sets(files)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sets_grouped_by_prefix(self):
        self.assertEqual(sorted(s.label() for s in self.sets), ["hull", "wing"])

    def test_match_by_material_name(self):
        s, score = tm.match_material("Hull_Mat", [], self.sets)
        self.assertEqual(s.label(), "hull")
        self.assertGreater(score, 0.5)

    def test_numbered_duplicate_and_plural(self):
        s, _ = tm.match_material("Wings.001", [], self.sets)
        self.assertEqual(s.label(), "wing")

    def test_no_match_returns_none(self):
        s, score = tm.match_material("Cockpit_Glass", [], self.sets)
        self.assertIsNone(s)
        self.assertEqual(score, 0)

    def test_extra_names_help(self):
        s, _ = tm.match_material("Material.003", ["Hull"], self.sets)
        self.assertEqual(s.label(), "hull")

    def test_best_picks_larger_file_on_tie(self):
        with tempfile.TemporaryDirectory() as r:
            touch(r, "a/hull_albedo.png", b"x")
            touch(r, "b/hull_albedo.png", b"xxxxxxxx")
            files, _ = tm.scan_textures(r)
            sets = tm.build_sets(files)
            self.assertEqual(len(sets), 1)
            self.assertEqual(sets[0].best("base").rel, "b/hull_albedo.png")

    def test_unusable_set_dropped(self):
        with tempfile.TemporaryDirectory() as r:
            touch(r, "hull_height.png")
            files, _ = tm.scan_textures(r)
            self.assertEqual(tm.build_sets(files), [])


class LooseAndDuplicates(unittest.TestCase):
    def paths(self, *names):
        return ["/p/" + n for n in names]

    def test_loose_base_and_short_suffix(self):
        t = tm.loose_set("Skin", self.paths("skin_Anakin_Skywalker.png", "skinE.png", "eta2_m.png"))
        self.assertEqual(t.best("base").rel, "skin_Anakin_Skywalker.png")
        self.assertIn("emit", t.slots)
        self.assertNotIn("metal", t.slots)

    def test_loose_needs_all_name_tokens_and_length(self):
        self.assertIsNone(tm.loose_set("Skin", self.paths("hand_skin.png")))
        self.assertIsNone(tm.loose_set("a", self.paths("a.png")))
        self.assertIsNone(tm.loose_set("Scimitar_transRed", self.paths("Scimitar_rear.png")))

    def test_loose_skips_taken(self):
        p = self.paths("skin_x.png")
        self.assertIsNone(tm.loose_set("Skin", p, taken=set(p)))

    def test_duplicate_sets_collapse(self):
        with tempfile.TemporaryDirectory() as r:
            for d, ext in (("textures", "jpeg"), ("src/nested", "jpg")):
                for n in ("00_BaseColor_Merged", "00_Normal_Merged"):
                    touch(r, "%s/%s.%s" % (d, n, ext))
            files, _ = tm.scan_textures(r)
            sets = tm.build_sets(files)
            self.assertEqual(len(sets), 1)
            self.assertIn("nested", sets[0].dir)


class NumberedSets(unittest.TestCase):
    def test_numbered_generic_names_stay_separate(self):
        with tempfile.TemporaryDirectory() as r:
            for n in (2, 3):
                for t in ("Base_Color", "Roughness", "Metallic"):
                    touch(r, "textures/Material__%d_%s.png" % (n, t))
            files, _ = tm.scan_textures(r)
            sets = tm.build_sets(files)
            self.assertEqual(sorted(x.nums for x in sets), [("2",), ("3",)])
            s, _ = tm.match_material("Material #2", [], sets)
            self.assertEqual(s.nums, ("2",))
            s, _ = tm.match_material("Material #3", [], sets)
            self.assertEqual(s.nums, ("3",))
            self.assertIsNone(tm.match_material("Material #41", [], sets)[0])

    def test_digits_inside_a_name_do_not_split_a_set(self):
        with tempfile.TemporaryDirectory() as r:
            for n in ("r2_metal", "r2_rough", "r2_nm"):
                touch(r, n + ".png")
            files, _ = tm.scan_textures(r)
            self.assertEqual(len(tm.build_sets(files)), 1)

    def test_relink_lookup_ignores_space_vs_underscore(self):
        idx = tm.name_index(["/p/textures/energy_beam_alpha.jpg"])
        self.assertEqual(tm.index_lookup(idx, "C:/x/../energy beam alpha.jpg"), ["/p/textures/energy_beam_alpha.jpg"])
        self.assertEqual(tm.index_lookup(idx, "ENERGY-BEAM-ALPHA"), ["/p/textures/energy_beam_alpha.jpg"])
        self.assertEqual(tm.index_lookup(idx, "nothing.png"), [])


class Relink(unittest.TestCase):
    def test_name_index_and_nearest(self):
        paths = ["/z/a/tex/x.png", "/z/b/tex/x.png"]
        idx = tm.name_index(paths)
        self.assertEqual(idx["x.png"], paths)
        self.assertEqual(idx["x"], paths)
        self.assertEqual(tm.pick_nearest(paths, "/z/b/model"), "/z/b/tex/x.png")
        self.assertIsNone(tm.pick_nearest([], "/z"))
        self.assertEqual(tm.pick_nearest(paths[:1], ""), paths[0])


if __name__ == "__main__":
    unittest.main()


class VariantsAfterTheTypeWord(unittest.TestCase):
    """sams-lightcycle (0.11.24): 'LightCycleSam_color_BLUE_light' is a colour map in a blue variant."""

    def test_classify(self):
        self.assertEqual(tm.classify("LightCycleSam_color_BLUE_light")[:3], ("base", 2, ["light", "cycle", "sam"]))
        self.assertEqual(tm.classify("Hull_Normal_dark_2")[0], "normal")
        self.assertEqual(tm.classify("Hull_color")[:2], ("base", 1))       # the plain map still ranks first
        self.assertIsNone(tm.classify("Panel_blue"))                          # no type word: still nothing
        self.assertIsNone(tm.classify("Blue_Light"))

    def test_unnamed_normal_joins_the_only_named_set(self):
        with tempfile.TemporaryDirectory() as root:
            for n in ("LightCycleSam_color_BLUE_light.png", "NormalMap_(3).png"):
                open(os.path.join(root, n), "wb").close()
            files, _imgs = tm.scan_textures(root)
            sets = tm.build_sets(files)
        self.assertEqual(len(sets), 1)
        self.assertEqual(set(sets[0].slots), {"base", "normal"})

    def test_unnamed_set_kept_apart_when_it_overlaps(self):
        with tempfile.TemporaryDirectory() as root:
            for n in ("Hull_basecolor.png", "Hull_normal.png", "NormalMap.png"):
                open(os.path.join(root, n), "wb").close()
            files, _imgs = tm.scan_textures(root)
            sets = tm.build_sets(files)
        self.assertEqual(len(sets), 2)
