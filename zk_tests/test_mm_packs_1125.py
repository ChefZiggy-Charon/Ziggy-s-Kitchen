"""Texture matching against the real model zips in Test_Data\\3D_ModelZips (no Blender).

Each zip's file listing (and any nested zip's) is mirrored as empty files, then texmatch scans it.
Add a zip to the folder and it is picked up automatically. Skipped when the folder is missing.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
sys.path.insert(0, str(ADDON))
import mm_testdata as td  # noqa: E402
try:
    import mm_texmatch as tm  # noqa: E402
except ImportError:     # the installed add-on has Model Monkey only from 0.11.23
    raise unittest.SkipTest("mm_texmatch.py not in this add-on version")

# Packs whose model is in a format Blender can't import, or sits inside a .rar: Model Monkey
# can only report these. Listed so a new pack with no model is noticed, not silently ignored.
NO_IMPORTABLE_MODEL = {"ARC-40b.zip": "Alamo .alo model, .dds textures"}

# Packs where no texture NAME says what it is, so texmatch finds no set. Textures there reach the
# material only through the model's own image references (test_model_zips_import.py checks that).
NO_TEXTURE_SET = {"battlestar-galactica-viper-mark-2.zip": "one image, skin.png",
                  "denis-villeneuve-dune-ornithopter-uv-rigged.zip": "one image, DV_sandy.png",
                  "trade-federation-landing-ship-star-wars20251229-1-4ec90e.zip":
                      "textures live inside tflc.3mf and are named by part (HULL1.png); the 3MF links them itself"}


@unittest.skipUnless(td.zips(), "no zips in %s" % td.DATA_DIR)
class ModelZipTextures(unittest.TestCase):
    def analyse(self, zp):
        entries = td.listing(zp)
        with tempfile.TemporaryDirectory() as root:
            td.fake_tree(entries, root)
            files, images = tm.scan_textures(root)
            sets = tm.build_sets(files)
        return entries, files, images, sets

    def test_every_zip_opens_and_has_images(self):
        for zp in td.zips():
            with self.subTest(zip=zp.name):
                entries, _f, images, _s = self.analyse(zp)
                self.assertTrue(entries, "empty zip")
                self.assertTrue(images or any(td.ext(n) == ".dds" for n, _ in entries),
                                "no image files found by texmatch")

    def test_texture_sets_found_unless_known(self):
        for zp in td.zips():
            with self.subTest(zip=zp.name):
                _e, files, images, sets = self.analyse(zp)
                if zp.name in NO_TEXTURE_SET:
                    self.assertFalse(sets, "now finds a set: remove from NO_TEXTURE_SET")
                else:
                    self.assertTrue(sets, "no usable texture set among %d images (%d classified): if "
                                          "the model references its textures itself, add the pack to "
                                          "NO_TEXTURE_SET with the reason" % (len(images), len(files)))

    def test_set_slots_are_sane(self):
        valid = set(v[0] for v in tm.KEYWORDS.values())
        for zp in td.zips():
            with self.subTest(zip=zp.name):
                for s in self.analyse(zp)[3]:
                    self.assertTrue(set(s.slots) <= valid)
                    self.assertTrue(s.usable())

    def test_importable_model_present_unless_known(self):
        for zp in td.zips():
            with self.subTest(zip=zp.name):
                entries = td.listing(zp)
                models = [n for n, _ in entries if td.ext(n) in td.MODEL_EXTS]
                if zp.name in NO_IMPORTABLE_MODEL:
                    self.assertFalse(models, "now has a model: remove from NO_IMPORTABLE_MODEL")
                else:
                    self.assertTrue(models, "no importable model; if the model is in .rar/.alo etc, "
                                            "add it to NO_IMPORTABLE_MODEL with the reason")


if __name__ == "__main__":
    unittest.main()
