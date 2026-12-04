"""Tests for ziggys_kitchen/mm_threemf.py (pure Python, no Blender)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
sys.path.insert(0, str(ADDON))
sys.path.insert(0, str(HERE))
try:
    import mm_threemf as t3  # noqa: E402
except ImportError:      # the live add-on does not have it until the release that adds it
    t3 = None
from mm_3mf import make_3mf  # noqa: E402


@unittest.skipIf(t3 is None, "threemf.py not in this add-on version")
class ThreeMF(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, **kw):
        p = self.dir / "m.3mf"
        p.write_bytes(make_3mf(png=b"png", **kw))
        return t3.read_3mf(str(p)), str(p)

    def test_instance_units_and_component_transform(self):
        pkg, _ = self.read()
        self.assertEqual(pkg["unit_scale"], 0.001)
        inst = pkg["instances"][0]
        self.assertEqual(inst["name"], "Plate")
        xs = sorted({round(v[0], 6) for v in inst["vertices"]})
        self.assertEqual(xs, [0.05, 0.06])               # 50 mm component offset, 10 mm wide, in metres

    def test_item_transform_and_units(self):
        pkg, _ = self.read(unit="meter", item_transform="2 0 0 0 2 0 0 0 2 0 0 0")
        xs = sorted({round(v[0], 6) for v in pkg["instances"][0]["vertices"]})
        self.assertEqual(xs, [100.0, 120.0])             # (0..10 + 50) * 2, metres

    def test_degenerate_triangle_dropped_and_materials_resolved(self):
        pkg, _ = self.read()
        inst = pkg["instances"][0]
        self.assertEqual(len(inst["triangles"]), 3)      # the v1 == v2 triangle is gone
        kinds = [k[0] if k else None for k in inst["keys"]]
        self.assertEqual(kinds, ["tex", "tex", "base"])
        base = pkg["materials"][inst["keys"][2]]
        self.assertEqual(base["name"], "Blue paint")
        self.assertAlmostEqual(base["color"][3], 128 / 255, places=2)
        self.assertEqual(base["color"][0], 0.0)

    def test_uvs_per_corner_and_tiling(self):
        pkg, _ = self.read()
        inst = pkg["instances"][0]
        self.assertEqual(inst["uvs"][:6], [0.0, 0.0, 1.0, 0.0, 1.0, 1.0])
        self.assertEqual(inst["uvs"][6:12], [0.0, 0.0, 1.0, 1.0, 0.0, 1.0])
        tex = pkg["materials"][inst["keys"][0]]
        self.assertEqual(tex["name"], "Hull Plate")
        self.assertEqual(tex["tile"], "REPEAT")
        self.assertEqual(tex["texture"], "3D/Texture/Hull%20Plate.png")

    def test_extract_textures(self):
        pkg, path = self.read()
        out = t3.extract_textures(path, [pkg["materials"][pkg["instances"][0]["keys"][0]]["texture"]], str(self.dir / "o"))
        (f,) = out.values()
        self.assertTrue(f.endswith("Hull Plate.png"))
        self.assertEqual(Path(f).read_bytes(), b"png")

    def test_extract_textures_refuses_escape(self):
        p = self.dir / "e.3mf"
        p.write_bytes(make_3mf(png=b"x", extra_parts={"../evil.png": b"x"}))
        out = t3.extract_textures(str(p), ["../evil.png"], str(self.dir / "o"))
        self.assertEqual(out, {})
        self.assertFalse((self.dir / "evil.png").exists())

    def test_missing_texture_is_a_warning(self):
        p = self.dir / "w.3mf"
        p.write_bytes(make_3mf(png=None))                 # texture2d points at a part that is not there
        pkg = t3.read_3mf(str(p))
        self.assertTrue(any("not in the package" in w for w in pkg["warnings"]))
        self.assertEqual(len(pkg["instances"]), 1)

    def test_doctype_refused(self):
        p = self.dir / "x.3mf"
        p.write_bytes(make_3mf(png=b"x", body='<!DOCTYPE lol [<!ENTITY a "aaaa">]><resources/><build/>'))
        with self.assertRaises(t3.ThreeMFError):
            t3.read_3mf(str(p))

    def test_not_a_zip(self):
        p = self.dir / "n.3mf"
        p.write_bytes(b"nope")
        with self.assertRaises(t3.ThreeMFError):
            t3.read_3mf(str(p))

    def test_compose_matches_manual(self):
        a = (1, 0, 0, 0, 1, 0, 0, 0, 1, 5, 0, 0)         # +5 in x
        b = (2, 0, 0, 0, 2, 0, 0, 0, 2, 0, 0, 0)         # scale 2
        c = t3.compose(a, b)                              # a first: (x+5)*2
        self.assertEqual(c[0], 2)
        self.assertEqual(c[9], 10)

    def test_production_extension_component_in_other_part(self):
        sub = ('<?xml version="1.0"?><model unit="millimeter" xmlns="%s"><resources><object id="1" name="Sub" type="model">'
               '<mesh><vertices><vertex x="0" y="0" z="0"/><vertex x="1" y="0" z="0"/><vertex x="0" y="1" z="0"/></vertices>'
               '<triangles><triangle v1="0" v2="1" v3="2"/></triangles></mesh></object></resources><build/></model>') % "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
        body = ('<resources><object id="5" type="model"><components>'
                '<component xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" '
                'objectid="1" p:path="/3D/Objects/sub.model"/></components></object></resources><build><item objectid="5"/></build>')
        p = self.dir / "p.3mf"
        p.write_bytes(make_3mf(png=None, with_texture=False, body=body, extra_parts={"3D/Objects/sub.model": sub}))
        pkg = t3.read_3mf(str(p))
        self.assertEqual([i["name"] for i in pkg["instances"]], ["Sub"])


if __name__ == "__main__":
    unittest.main()
