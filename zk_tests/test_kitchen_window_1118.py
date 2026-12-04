"""Kitchen Window changes of 2026-11-18 (held):
- all Charon Forge station models: Round / Square / Triangle interior with its own
  roof profile, plus an optional exterior (Disk, Ex, Octagon, Simple, Tetrahedron,
  Triangle); swapping while the window is open
- Commit View button centred along the bottom of the D-pad (acts on release)
- outlying parts selectable from the panel (click, Shift+click), line to each
- the player's camera settings read from the save pinned in the kitchen

Charon Forge is faked (a station_library module whose import_part makes empties),
so no station .blend is needed. Skipped without bpy. ZK_ADDON=<folder> tests
another copy (default: the add-on).
"""
import importlib
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

try:
    import bpy  # noqa: F401
    from mathutils import Matrix, Vector
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
FAKE = "zk_fake.charon_forge.builder.station_library"


def _fake_charon():
    """A stand-in for Charon Forge's station_library: import_part makes one
    empty per section, named like the real objects, in a new collection."""
    mod = types.ModuleType(FAKE)
    mod.calls = []

    def import_part(context, part, kind, palette_index=-1, cursor=None):
        mod.calls.append((part, kind, tuple(cursor)))
        coll = bpy.data.collections.new(f"Space Station {part.title()} {kind}")
        context.scene.collection.children.link(coll)
        names = (["_CORE", "_CORE_FLOOR", "_CORE_ROOF", "_RUNWAY", "_RUNWAY_FLOOR", "_RUNWAY_ROOF"]
                 if part == "INTERIOR" else [""])
        objs = []
        for suffix in names:
            o = bpy.data.objects.new(f"STATION_{part}_{kind}{suffix}", None)
            coll.objects.link(o)
            o.location = Vector(cursor)
            objs.append(o)
        return coll, objs, 0

    def remove_station(collection):
        for o in list(collection.all_objects):
            bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.collections.remove(collection)

    mod.import_part = import_part
    mod.remove_station = remove_station
    return mod


def _stub_blf_gpu():
    """Headless bpy segfaults on blf/gpu: stub them for draw code."""
    blf = types.ModuleType("blf")
    blf.size = blf.color = blf.position = blf.draw = lambda *a, **k: None
    blf.dimensions = lambda font, text: (len(text) * 6.0, 10.0)
    return blf


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class KitchenWindow1118(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.kw = sys.modules[f"{ADDON.name}.kitchen_window"]
        cls.dp = sys.modules[f"{ADDON.name}.dpad"]
        cls.tp = sys.modules[f"{ADDON.name}.the_pass"]

    @classmethod
    def tearDownClass(cls):
        sys.modules.pop(FAKE, None)
        cls.zk.unregister()

    def setUp(self):
        sc = bpy.context.scene
        if self.kw.is_open(bpy.context):
            self.kw.close_window(bpy.context, commit=False)
        for o in list(sc.objects):
            bpy.data.objects.remove(o, do_unlink=True)
        for c in list(bpy.data.collections):
            bpy.data.collections.remove(c)
        sys.modules[FAKE] = self.fake = _fake_charon()
        s = self.kw._settings(bpy.context)
        s.station, s.exterior, s.show_hangar, s.show_dpad, s.show_hud = 'ROUND', 'NONE', True, True, True
        tp = sc.ziggys_kitchen.the_pass
        tp.account = tp.files = tp.base_type = tp.save_root = ""
        tp.slot = 0
        self.kw._game_checked[:] = [0.0, None, None]
        self.kw._game_cache.clear()

    def tearDown(self):
        sys.modules.pop(FAKE, None)

    def ship(self, far=None):
        """A 10 x 20 x 4 m box of parts (and one far part)."""
        for i, (x, y) in enumerate(((-5, -10), (5, -10), (-5, 10), (5, 10), (0, 0))):
            me = bpy.data.meshes.new("p")
            me.from_pydata([(-0.5, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 4), (-0.5, 0.5, 4)], [], [(0, 1, 2, 3)])
            o = bpy.data.objects.new(f"Part{i}", me)
            o["ObjectID"] = "C_WALL"
            o.location = (x, y, 0)
            bpy.context.scene.collection.objects.link(o)
        if far is not None:
            me = bpy.data.meshes.new("f")
            me.from_pydata([(-0.5, -0.5, 0), (0.5, -0.5, 0), (0, 0.5, 1)], [], [(0, 1, 2)])
            o = bpy.data.objects.new("FarPart", me)
            o["ObjectID"] = "C_WALL"
            o.location = far
            bpy.context.scene.collection.objects.link(o)
        bpy.context.view_layer.update()

    # --- stations ---------------------------------------------------------

    def test_roof_profiles(self):
        kw = self.kw
        self.assertAlmostEqual(kw.roof_at("ROUND", 0), 59.4)
        self.assertAlmostEqual(kw.roof_at("SQUARE", 20), 47.7)
        self.assertAlmostEqual(kw.roof_at("TRI", 10), 75.2)
        self.assertAlmostEqual(kw.roof_at("TRI", 11.25), (75.2 + 71.7) / 2, places=3)
        self.assertAlmostEqual(kw.roof_at("ROUND", 80), 15.3)
        for kind, prof in kw.ROOF_PROFILES.items():           # never rises going outwards
            hs = [kw.roof_at(kind, x / 4) for x in range(0, 250)]
            self.assertTrue(all(b <= a + 1e-9 for a, b in zip(hs, hs[1:])), kind)

    def test_roof_check_per_hangar(self):
        kw = self.kw
        lo, hi = Vector((-10, -20, 0)), Vector((10, 20, 55))     # 20 m wide, 55 m tall
        self.assertEqual(kw.landing(lo, hi, 1, "ROUND")["roof"], 0.0)       # 55.7 m clear at 10 m
        self.assertAlmostEqual(kw.landing(lo, hi, 1, "SQUARE")["roof"], 55 - 47.7, places=3)
        self.assertEqual(kw.landing(lo, hi, 1, "TRI")["roof"], 0.0)
        msgs = kw.landing_messages(kw.landing(lo, hi, 1, "SQUARE"))
        self.assertTrue(any("into the roof" in t and "48 m clear" in t for _l, t in msgs), msgs)
        self.assertEqual(kw.pad_summary(lo, hi, "SQUARE"), ['bad'] * 4)

    def test_open_with_interior_and_exterior_then_swap(self):
        kw, s = self.kw, self.kw._settings(bpy.context)
        self.ship()
        s.station, s.exterior = 'SQUARE', 'DISK'
        kw.open_window(bpy.context, s)
        st = kw._state(bpy.context.scene)
        self.assertEqual([c[:2] for c in self.fake.calls], [("INTERIOR", "SQUARE"), ("EXTERIOR", "DISK")])
        self.assertEqual(self.fake.calls[0][2], self.fake.calls[1][2])            # same origin
        self.assertEqual((st["station"], st["exterior_kind"]), ("SQUARE", "DISK"))
        self.assertTrue(bpy.data.collections.get(st["hangar"]) and bpy.data.collections.get(st["exterior"]))
        lines = [t for _l, t in kw.report_lines(st, s)]
        self.assertIn("Hangar  Square, Disk exterior", lines)
        # moving the paragon moves both
        ext = bpy.data.objects["STATION_EXTERIOR_DISK"]
        before = ext.location.copy()
        s.pad = '3'
        self.assertNotEqual(tuple(ext.location), tuple(before))
        self.assertEqual(tuple(ext.location), tuple(bpy.data.objects["STATION_INTERIOR_SQUARE_RUNWAY"].location))
        # swap interior only: exterior stays
        s.station = 'TRI'
        st = kw._state(bpy.context.scene)
        self.assertEqual(self.fake.calls[-1][:2], ("INTERIOR", "TRI"))
        self.assertIsNone(bpy.data.collections.get("Space Station Interior SQUARE"))
        self.assertIsNotNone(bpy.data.objects.get("STATION_EXTERIOR_DISK"))
        # exterior off
        s.exterior = 'NONE'
        st = kw._state(bpy.context.scene)
        self.assertIsNone(st["exterior"])
        self.assertIsNone(bpy.data.objects.get("STATION_EXTERIOR_DISK"))
        s.exterior = 'OCT'
        self.assertIsNotNone(bpy.data.objects.get("STATION_EXTERIOR_OCT"))
        kw.close_window(bpy.context, commit=False)
        self.assertFalse([c for c in bpy.data.collections if c.name.startswith("Space Station")])
        self.assertIsNone(bpy.data.objects.get("STATION_EXTERIOR_OCT"))

    def test_without_charon_checks_still_use_hangar(self):
        sys.modules.pop(FAKE, None)
        kw, s = self.kw, self.kw._settings(bpy.context)
        self.ship()
        s.station = 'TRI'
        kw.open_window(bpy.context, s)
        st = kw._state(bpy.context.scene)
        self.assertIsNone(st["hangar"])
        self.assertIn("Hangar  Triangle (checks only: not brought in)", [t for _l, t in kw.report_lines(st, s)])
        s.station = 'SQUARE'          # no Charon: nothing to swap, no error
        kw.close_window(bpy.context, commit=False)

    # --- outlying parts ---------------------------------------------------

    def test_outliers_selectable(self):
        kw, s = self.kw, self.kw._settings(bpy.context)
        self.ship(far=(0, 80, 0))
        kw.open_window(bpy.context, s)
        st = kw._state(bpy.context.scene)
        self.assertEqual(st["outliers"][0][0], "FarPart")
        lo, hi = kw.pad_bounds(Vector(st["ship_min"]), Vector(st["ship_max"]), Vector(s.aim))
        self.assertTrue(kw.outliers_shown(st, lo, hi))
        lines = [t for _l, t in kw.report_lines(st, s)]
        hit = [t for t in lines if t.startswith("Outlying parts")]
        self.assertTrue(hit and "listed under Outlying Parts in the panel" in hit[0], lines)
        self.assertFalse(any(t.strip().startswith("FarPart") for t in lines))   # names only in the panel
        bpy.ops.view3d.zk_kw_select_outlier('EXEC_DEFAULT', name="FarPart")
        self.assertEqual([o.name for o in bpy.context.selected_objects], ["FarPart"])
        other = st["outliers"][1][0]
        bpy.ops.view3d.zk_kw_select_outlier('EXEC_DEFAULT', name=other, extend=True)
        self.assertEqual({o.name for o in bpy.context.selected_objects}, {"FarPart", other})
        bpy.ops.view3d.zk_kw_select_outlier('EXEC_DEFAULT', name="FarPart", extend=True)   # toggle off
        self.assertEqual({o.name for o in bpy.context.selected_objects}, {other})
        bpy.ops.view3d.zk_kw_select_outlier('EXEC_DEFAULT', name="")                      # all
        self.assertEqual({o.name for o in bpy.context.selected_objects}, {n for n, _d in st["outliers"]})
        picked = kw.picked_outliers(bpy.context.scene, st)
        self.assertEqual(len(picked), len(st["outliers"]))
        # hidden part can't be selected: reported, not an error
        bpy.data.objects["FarPart"].hide_set(True)
        done, hidden = kw.select_outliers(bpy.context, ["FarPart"])
        self.assertEqual((done, hidden), (0, 1))
        kw.close_window(bpy.context, commit=False)

    def test_outliers_panel_draws(self):
        kw, s = self.kw, self.kw._settings(bpy.context)
        self.ship(far=(0, 80, 0))
        kw.open_window(bpy.context, s)
        st = kw._state(bpy.context.scene)
        drawn = []

        class L:
            def __getattr__(self, name):
                def f(*a, **k):
                    drawn.append((name, k.get("text")))
                    if name == "panel":
                        return L(), L()
                    return L() if name in ("row", "column", "box") else NS(name="")
                return f
        kw._draw_outliers(L(), bpy.context, st, s)
        texts = [t for _n, t in drawn if t]
        self.assertIn("Outlying Parts (3)", texts)
        self.assertTrue(any(t.startswith("FarPart") for t in texts))
        self.assertIn("Select All", texts)
        kw.close_window(bpy.context, commit=False)

    # --- D-pad Commit View ------------------------------------------------

    def test_dpad_commit_layout(self):
        dp = self.dp
        pad = dp.DPad({'COMMIT': "COMMIT VIEW", 'FILL': "FILL", 'VIEW': "3PV"})
        self.assertEqual(pad.height, dp.H + dp.COMMIT_ROW)
        pad.last = (100.0, 50.0, 1.0)
        self.assertEqual(pad.hit(100 + dp.W / 2, 50 + dp.COMMIT_ROW / 2), 'COMMIT')       # bottom centre
        self.assertEqual(pad.hit(100 + 8, 50 + dp.COMMIT_ROW / 2), 'PLATE')              # beside it
        cx, cy = 100 + dp.CROSS_C[0], 50 + dp.COMMIT_ROW + dp.CROSS_C[1]
        self.assertEqual(pad.hit(cx, cy), 'CENTER')                                     # cross moved up
        self.assertEqual(pad.hit(cx, cy - dp.ARM + 5), 'DOWN')
        self.assertEqual(pad.hit(100 + dp.W - 10, 50 + pad.height - 8), 'VIEW')
        self.assertEqual(pad.hit(100 + 20, 50 + pad.height - 8), 'BAR')
        # without a COMMIT label the pad is as before
        old = dp.DPad({'VIEW': "3PV"})
        old.last = (100.0, 50.0, 1.0)
        self.assertEqual(old.height, dp.H)
        self.assertEqual(old.hit(100 + dp.CROSS_C[0], 50 + dp.CROSS_C[1]), 'CENTER')
        # kept on screen with its new height
        x, y = pad.origin((0, 0), (0, 0, 500, 150), 1.0)
        self.assertEqual(y, 0)
        self.assertEqual(self.kw._pad.labels.get('COMMIT'), "COMMIT VIEW")

    def test_dpad_commit_acts_on_release(self):
        kw, s = self.kw, self.kw._settings(bpy.context)
        self.ship()
        par = bpy.data.objects.new("Paragon", None)
        par["ObjectID"] = "U_PARAGON"
        bpy.context.scene.collection.objects.link(par)
        kw.open_window(bpy.context, s)
        s.aim = (1.0, 2.0, 3.0)
        pad = kw._pad
        pad.last = (100.0, 50.0, 1.0)
        bx, by = 100 + self.dp.W / 2, 50 + self.dp.COMMIT_ROW / 2
        region = NS(x=0, y=0, width=1000, height=800, type='WINDOW')
        op = NS()
        orig = kw._pad_region
        kw._pad_region = lambda c, e: region
        try:
            ev = lambda t, v, x=bx, y=by: NS(type=t, value=v, mouse_x=x, mouse_y=y)  # noqa: E731
            r = kw.ZK_OT_kw_pad._handle(op, bpy.context, ev('LEFTMOUSE', 'PRESS'))
            self.assertEqual(r, {'RUNNING_MODAL'})
            self.assertTrue(kw.is_open(bpy.context))          # not on press
            self.assertEqual(pad.pressed, 'COMMIT')
            # dragged off before release: nothing happens
            kw.ZK_OT_kw_pad._handle(op, bpy.context, ev('LEFTMOUSE', 'RELEASE', bx + 200, by + 200))
            self.assertTrue(kw.is_open(bpy.context))
            self.assertIsNone(pad.pressed)
            kw.ZK_OT_kw_pad._handle(op, bpy.context, ev('LEFTMOUSE', 'PRESS'))
            kw.ZK_OT_kw_pad._handle(op, bpy.context, ev('LEFTMOUSE', 'RELEASE'))
            self.assertFalse(kw.is_open(bpy.context))
            self.assertEqual(tuple(round(v, 3) for v in par.matrix_world.translation), (1.0, 2.0, 3.0))
        finally:
            kw._pad_region = orig

    def test_dpad_draws(self):
        """Draw code runs with gpu/blf stubbed; the commit pill is drawn last."""
        dp = self.dp
        fills, texts = [], []
        of, ot = dp._fill, dp._text
        dp._fill = lambda tris, colour: fills.append((tris, colour))
        dp._text = lambda x, y, msg, colour, size, centre=False: texts.append((x, y, msg))
        try:
            pad = dp.DPad(dict(self.kw.PAD_LABELS))
            pad.draw((10, 10), (0, 0, 800, 600), 1.0, step_text="step 1 m")
        finally:
            dp._fill, dp._text = of, ot
        commit = [t for t in texts if t[2] == "COMMIT VIEW"][0]
        self.assertAlmostEqual(commit[0], 10 + dp.W / 2)
        self.assertAlmostEqual(commit[1], 10 + dp.COMMIT_ROW / 2)
        back = [t for t in texts if t[2] == "Back"][0]
        self.assertGreater(back[1], 10 + dp.COMMIT_ROW)      # captions stay above the commit row

    # --- the player's camera settings -------------------------------------

    def _account(self, root, third_person=False, compressed=True):
        acc = root / "st_76561190000000001"
        acc.mkdir(parents=True)
        save = {"F2P": 4746, "8>q": "Win|Final", "XTp": "Main",
                "<h0": {"Pk4": "Test", "kPF": True, "wb:": False, "Wh<": third_person, "j3Y": {"yGF": 75.0}},
                "vLc": {"6f=": {"F?0": []}}}
        text = json.dumps(save, separators=(",", ":"))
        data = self.tp.pack_text(text + "\0") if compressed else (text + "\0").encode()
        (acc / "save.hg").write_bytes(data)
        (acc / "save2.hg").write_bytes(data)
        account = {"F2P": 4098, "B89": {"rfa": 7, "mTk": True, "53F": 180, "XvB": 75}}
        (acc / "accountdata.hg").write_bytes(json.dumps(account).encode() + b"\0")
        return acc

    def _target(self, root, acc):
        tp = bpy.context.scene.ziggys_kitchen.the_pass
        tp.save_root, tp.account, tp.slot, tp.base_type = str(root), acc.name, 1, "PlayerShipBase"

    def test_game_camera_from_pass_target(self):
        kw, s = self.kw, self.kw._settings(bpy.context)
        try:
            self.tp.lz4_module()
        except Exception:
            self.skipTest("lz4 not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(kw.game_camera(bpy.context))           # nothing pinned
            acc = self._account(root / "NMS", third_person=False)
            steam = root / "Steam"
            gfx = steam / "steamapps" / "common" / "No Man's Sky" / "Binaries" / "SETTINGS"
            gfx.mkdir(parents=True)
            (gfx / "TKGRAPHICSSETTINGS.MXML").write_text(
                '<Data template="TkGraphicsSettings">\n  <Property name="FoVOnFoot" value="80" />\n'
                '  <Property name="FoVInShip" value="100.000000" />\n</Data>\n', encoding="utf-8")
            os.environ["ZK_STEAM_ROOT"] = str(steam)
            try:
                self._target(root / "NMS", acc)
                cam = kw.game_camera(bpy.context)
            finally:
                os.environ.pop("ZK_STEAM_ROOT")
            self.assertEqual(cam["source"], "The Pass target, slot 1")
            self.assertIs(cam["third_person_ship"], False)
            self.assertIs(cam["third_person_foot"], True)
            self.assertEqual((cam["camera_shake"], cam["head_bob"], cam["motion_blur"]), (7, True, 180))
            self.assertEqual((cam["flight_fov"], cam["foot_fov"]), (100.0, 80.0))
            self.assertIsNone(cam["error"])
            lines = kw.game_camera_lines(cam, s)
            texts = [t for _l, t in lines]
            self.assertTrue(texts[0].startswith("Your settings (The Pass target, slot 1): ship camera first person"))
            self.assertIn("camera shake 7", texts[0])
            self.assertTrue(any("Your Flight FoV 100" in t for t in texts))
            self.assertTrue(any(l == 'warn' and "first person" in t for l, t in lines))
            # in the report too
            self.ship()
            kw.open_window(bpy.context, s)
            st = kw._state(bpy.context.scene)
            rep = [t for _l, t in kw.report_lines(st, s, cam)]
            self.assertTrue(any(t.startswith("Your settings") for t in rep))
            kw.close_window(bpy.context, commit=False)

    def test_game_camera_uncompressed_and_no_fov(self):
        kw, s = self.kw, self.kw._settings(bpy.context)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            acc = self._account(root / "NMS", third_person=True, compressed=False)
            os.environ["ZK_STEAM_ROOT"] = str(root / "nowhere")
            try:
                self._target(root / "NMS", acc)
                cam = kw.game_camera(bpy.context)
            finally:
                os.environ.pop("ZK_STEAM_ROOT")
            self.assertIs(cam["third_person_ship"], True)
            texts = [(l, t) for l, t in kw.game_camera_lines(cam, s)]
            self.assertFalse(any(l == 'warn' for l, _t in texts), texts)
            if kw.graphics_settings_file() is None:
                self.assertTrue(any("Flight FoV isn't in the save" in t for _l, t in texts))

    def test_game_camera_from_base_builder_pin(self):
        kw = self.kw
        with tempfile.TemporaryDirectory() as tmp:
            acc = self._account(Path(tmp), third_person=True, compressed=False)
            sc = bpy.context.scene
            fake_ctx = NS(scene=NS(ziggys_kitchen=sc.ziggys_kitchen, nms_save_data=NS(
                pinned_base_check=True, pinned_base_save_1=str(acc / "save.hg"),
                pinned_base_save_2=str(acc / "save2.hg"))))
            pin = kw.pinned_save(fake_ctx)
            self.assertEqual(pin[0], "Base Builder pin")
            self.assertEqual(pin[2], acc)


if __name__ == "__main__":
    unittest.main()
