"""Tests for zk_tools (hold.py, release.py, shiplib.py). No Blender needed.

Each test builds a throwaway NMS_DEV tree in a temp folder; the real folders are
never touched.
"""
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "zk_tools"))

import hold as hold_mod  # noqa: E402
import release as rel  # noqa: E402
import shiplib  # noqa: E402
from zklib import Paths, ToolError, md5, read_version  # noqa: E402


def make_tree(root: Path, version="0.11.4") -> Paths:
    p = Paths(root)
    p.addon.mkdir(parents=True)
    (p.addon / "blender_manifest.toml").write_text(
        f'schema_version = "1.0.0"\nid = "ziggys_kitchen"\nversion = "{version}"\n', encoding="utf-8")
    (p.addon / "sieve.py").write_text("A = 1\n", encoding="utf-8")
    (p.addon / "core.py").write_text("B = 1\n", encoding="utf-8")
    (p.addon / "parts_table.json").write_text("{}", encoding="utf-8")
    (p.addon / "__pycache__").mkdir()
    (p.addon / "__pycache__" / "x.pyc").write_bytes(b"x")
    p.staging.mkdir(parents=True)
    p.held_md.write_text("Nothing held. (Last release: 0.11.4.)\n", encoding="utf-8")
    return p


class HoldRelease(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.p = make_tree(self.root)
        self.work = self.root / "work"
        self.work.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def edit(self, name, text):
        f = self.work / name
        f.write_text(text, encoding="utf-8")
        return f

    def test_hold_then_release(self):
        e = hold_mod.hold(self.edit("sieve.py", "A = 2\n"), "t1", "change A", self.p)
        self.assertEqual(e["base_kind"], "addon")
        self.assertIn("sieve.py", self.p.held_md.read_text())
        # add-on untouched by hold
        self.assertEqual((self.p.addon / "sieve.py").read_text(), "A = 1\n")
        pl = rel.plan(self.p, None, False)
        self.assertEqual((pl["old"], pl["new"]), ("0.11.4", "0.11.5"))
        r = rel.apply(self.p, pl)
        self.assertEqual((self.p.addon / "sieve.py").read_text(), "A = 2\n")
        self.assertEqual(read_version(self.p.manifest), "0.11.5")
        with zipfile.ZipFile(r["zip"]) as z:
            names = sorted(z.namelist())
        self.assertEqual(names, ["blender_manifest.toml", "core.py", "parts_table.json", "sieve.py"])
        self.assertEqual(json.loads(self.p.held_json.read_text()), [])
        self.assertTrue(self.p.held_md.read_text().startswith("Nothing held. (Last release: 0.11.5.)"))
        self.assertTrue((self.p.to_delete / "released_0.11.5" / "sieve.py").exists())
        self.assertFalse((self.p.held_dir / "sieve.py").exists())

    def test_second_task_builds_on_held_copy(self):
        hold_mod.hold(self.edit("sieve.py", "A = 2\n"), "t1", "first", self.p)
        e2 = hold_mod.hold(self.edit("sieve.py", "A = 2\nC = 3\n"), "t2", "second", self.p)
        self.assertEqual(e2["base_kind"], "held")
        pl = rel.plan(self.p, None, False)  # base check uses the FIRST entry: still passes
        self.assertEqual(pl["files"], ["sieve.py"])

    def test_addon_changed_since_hold_stops(self):
        hold_mod.hold(self.edit("sieve.py", "A = 2\n"), "t1", "x", self.p)
        (self.p.addon / "sieve.py").write_text("A = 9\n", encoding="utf-8")  # another release
        with self.assertRaises(ToolError) as cm:
            rel.plan(self.p, None, False)
        self.assertIn("merge first", str(cm.exception))

    def test_held_file_changed_unrecorded_stops(self):
        hold_mod.hold(self.edit("core.py", "B = 2\n"), "t1", "x", self.p)
        (self.p.held_dir / "core.py").write_text("B = 3\n", encoding="utf-8")
        with self.assertRaises(ToolError):
            rel.plan(self.p, None, False)

    def test_stray_and_manual_held(self):
        self.p.held_dir.mkdir(parents=True)
        (self.p.held_dir / "dpad.py").write_text("x", encoding="utf-8")
        with self.assertRaises(ToolError):
            rel.plan(self.p, None, True)
        self.p.held_md.write_text("# Held\n- sieve.py ...\n", encoding="utf-8")
        with self.assertRaises(ToolError) as cm:
            rel.plan(self.p, None, True)
        self.assertIn("held.json is missing", str(cm.exception))

    def test_nothing_held(self):
        with self.assertRaises(ToolError):
            rel.plan(self.p, None, False)
        pl = rel.plan(self.p, "0.12.0", True)
        self.assertEqual(pl["new"], "0.12.0")

    def test_new_file_and_existing_zip(self):
        e = hold_mod.hold(self.edit("tenderizer.py", "T = 1\n"), "t", "new tool", self.p)
        self.assertEqual(e["base_kind"], "new")
        self.p.zip_for("0.11.5").write_bytes(b"")
        with self.assertRaises(ToolError):
            rel.plan(self.p, None, False)

    def test_cli_dry_run_writes_nothing(self):
        hold_mod.hold(self.edit("sieve.py", "A = 2\n"), "t1", "x", self.p)
        before = md5(self.p.manifest)
        self.assertEqual(rel.main(["--nms-dev", str(self.root)]), 0)
        self.assertEqual(md5(self.p.manifest), before)
        self.assertFalse(self.p.zip_for("0.11.5").exists())


class ShipLib(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        objs = [
            {"Timestamp": 1, "ObjectID": "^B_HAB_A", "UserData": 0, "Position": [0, 0, 0], "Up": [0, 2, 0], "At": [0, 0, 1]},
            {"Timestamp": 1, "ObjectID": "^U_POWERLINE", "UserData": 0, "Position": [0, 1, 0], "Up": [0, 1, 0], "At": [0, 0, 45.6]},
            {"Timestamp": 1, "ObjectID": "^U_PARAGON", "UserData": 0, "Position": [0, 0, 0], "Up": [0, 1, 0], "At": [0, 0, 1]},
        ]
        self.objs = objs
        hdr = {"BaseVersion": 8, "Name": "Src", "LastUpdateTimestamp": 1, "Objects": objs}
        (self.d / "src.json").write_text(json.dumps(hdr, indent=2).replace("\n", "\r\n"), encoding="utf-8", newline="")
        with zipfile.ZipFile(self.d / "src.nmsship", "w") as z:
            z.writestr("objects.json", ("\ufeff" + json.dumps(objs, indent=2).replace("\n", "\r\n")).encode())
            z.writestr("so.json", json.dumps({"Name": "Src", "Seed": [True, "0x1"]}, indent=2))
            z.writestr("ccd.json", json.dumps({"SelectedPreset": "^"}, indent=2))

    def tearDown(self):
        self.tmp.cleanup()

    def test_json_roundtrip_and_style(self):
        s = shiplib.read_ship(self.d / "src.json")
        self.assertEqual(s.name, "Src")
        shiplib.set_scale(s.objects[0], 1.0)
        out = shiplib.write_ship(s, self.d / "v.json", name="V")
        raw = out.read_bytes()
        self.assertIn(b"\r\n", raw)
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        data = json.loads(raw)
        self.assertEqual(list(data)[:2], ["BaseVersion", "Name"])
        self.assertEqual(data["Name"], "V")
        self.assertAlmostEqual(shiplib.scale(data["Objects"][0]), 1.0)
        self.assertNotEqual(data["LastUpdateTimestamp"], 1)

    def test_nmsship_roundtrip_and_census(self):
        s = shiplib.read_ship(self.d / "src.nmsship")
        c = shiplib.census(s)
        self.assertEqual(c, {"parts": 3, "lines": [45.6], "enlarged": 1, "shrunk": 0, "paragon": True})
        out = shiplib.write_ship(s, self.d / "v.nmsship", name="V ship")
        with zipfile.ZipFile(out) as z:
            self.assertTrue(z.read("objects.json").startswith(b"\xef\xbb\xbf"))
            self.assertEqual(json.loads(z.read("so.json"))["Name"], "V ship")
        with self.assertRaises(FileExistsError):
            shiplib.write_ship(s, out)


if __name__ == "__main__":
    unittest.main()
