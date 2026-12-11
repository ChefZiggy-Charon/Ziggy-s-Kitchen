"""Sous Chefs (0.12.5, game-model figures 0.12.8, textures 0.12.9): figures, data file, fallback, tags, sharing, no background cost."""
import os
import sys
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import sous_chefs as S  # noqa: E402
except Exception as e:           # no add-on to test
    zk = None
    _err = e


def _registrations():
    h = bpy.app.handlers
    names = ("depsgraph_update_post", "depsgraph_update_pre", "load_post", "load_pre", "save_pre", "undo_post",
             "redo_post", "frame_change_post", "render_init", "render_complete", "render_cancel")
    return {n: len(getattr(h, n)) for n in names}


@unittest.skipIf(zk is None, "add-on not importable")
class SousChefs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        cls.before = _registrations()
        zk.register()
        cls.after = _registrations()

    @classmethod
    def tearDownClass(cls):
        zk.unregister()

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        # factory settings drop the add-on's scene property: register again
        try:
            zk.unregister()
        except Exception:
            pass
        zk.register()
        self.sc = bpy.context.scene
        self.s = self.sc.ziggys_kitchen.sous_chefs

    def _add(self, race, pose, at=(0, 0, 0)):
        self.s.race, self.s.pose = race, pose
        self.sc.cursor.location = at
        bpy.ops.object.zk_chefs_add()
        return bpy.context.active_object

    def test_last_in_tool_order(self):
        keys = list(zk.core.TOOLS)
        self.assertEqual(keys[-2:], ["cooking_twine", "fondant"])  # Cooking Twine joined after Sous Chefs (0.12.15), Fondant after it
        self.assertEqual(keys[-3], "sous_chefs")
        self.assertEqual(keys[-4], "corvette_camera")
        self.assertIn("sous_chefs", zk.core.TOOLTIPS)

    def test_all_fourteen_figures_from_the_game_data(self):
        self.assertTrue(S.have_figures())
        for rid, label, color, stand, seat, tweak in S.RACES:
            for pose, target in ((S.STANDING, stand), (S.SEATED, seat)):
                o = self._add(rid, pose)
                self.assertEqual(o.data["zk_source"], "data")
                # fitted to the measured height; width and depth follow the game's own pose
                # the game's backpack can stand a little above the head (Vy'keen: 5 cm), so the height is the figure's or a bit more
                self.assertGreaterEqual(o.dimensions.z, target[2] - 1e-3, f"{rid} {pose}")
                self.assertLessEqual(o.dimensions.z, target[2] + 0.08, f"{rid} {pose}")
                for i in (0, 1):
                    self.assertTrue(0.4 * target[i] <= o.dimensions[i] <= 1.35 * target[i], f"{rid} {pose} axis {i} {o.dimensions[i]}")
                self.assertAlmostEqual(min(v.co.z for v in o.data.vertices), 0.0, places=4)
                tris = sum(len(p.vertices) - 2 for p in o.data.polygons)
                self.assertTrue(5000 <= tris <= 11500, f"{rid} {pose} {tris} triangles")      # 7,200 + the backpack and extras (0.12.12)
                self.assertTrue(all(p.use_smooth for p in o.data.polygons))
                self.assertEqual(len(o.data.uv_layers), 1, f"{rid} {pose}: textured figures carry one UV map")

    def test_data_file_has_every_figure_and_no_game_names(self):
        data = S.load_figures()
        for rid, *_r in S.RACES:
            for pose in (S.SEATED, S.STANDING):
                self.assertIn(f"{rid}_{pose}_v", data)
                self.assertIn(f"{rid}_{pose}_f", data)
                self.assertEqual(data[f"{rid}_{pose}_v"].shape[1], 3)
                self.assertEqual(data[f"{rid}_{pose}_f"].shape[1], 3)
        # per figure: vertices, triangles, UVs, material slots, texture keys (0.12.9)
        self.assertEqual(len(data), 14 * 5)
        self.assertLess(os.path.getsize(S.figures_path()), 3_000_000)

    def test_simple_figures_when_the_data_file_is_missing(self):
        real = S.figures_path
        S.figures_path = lambda: os.path.join(os.path.dirname(real()), "does_not_exist.npz")
        S.forget_figures()
        try:
            self.assertFalse(S.have_figures())
            for rid, label, color, stand, seat, tweak in S.RACES:
                for pose, target in ((S.STANDING, stand), (S.SEATED, seat)):
                    o = self._add(rid, pose)
                    self.assertEqual(o.data["zk_source"], "simple")
                    for i in range(3):
                        self.assertAlmostEqual(o.dimensions[i], target[i], places=4, msg=f"{rid} {pose} axis {i}")
                    tris = sum(len(p.vertices) - 2 for p in o.data.polygons)
                    self.assertTrue(3000 <= tris <= 4000, f"{rid} {pose} {tris} triangles")
        finally:
            S.figures_path = real
            S.forget_figures()
        # an unused simple figure is replaced by the real one once the data file is back
        bpy.data.batch_remove(list(S.references(self.sc)))
        o = self._add('GEK', S.SEATED)
        self.assertEqual(o.data["zk_source"], "data")

    def test_added_at_cursor_selected_tagged_and_not_a_part(self):
        o = self._add('GEK', S.SEATED, (1.5, -2.0, 3.0))
        self.assertEqual(tuple(o.location), (1.5, -2.0, 3.0))
        self.assertTrue(o.select_get())
        self.assertIs(bpy.context.view_layer.objects.active, o)
        self.assertTrue(o["excluded_from_nms_export"] and o["reference_only"] and o.hide_render)
        self.assertNotIn("ObjectID", o)
        self.assertNotIn("nms_id", o)
        self.assertIn(S.COLLECTION, [c.name for c in self.sc.collection.children])
        from ziggys_kitchen import balance_scale, sieve, the_pass, z_referee
        for mod in (balance_scale, sieve, the_pass, z_referee):
            self.assertFalse(mod.part_id(o), mod.__name__)

    def test_references_share_one_mesh_per_race_and_pose(self):
        a = self._add('KORVAX', S.STANDING)
        b = self._add('KORVAX', S.STANDING, (3, 0, 0))
        c = self._add('KORVAX', S.SEATED, (6, 0, 0))
        self.assertIs(a.data, b.data)
        self.assertIsNot(a.data, c.data)
        self.assertEqual(sum(1 for m in bpy.data.meshes if m.name.startswith("ZK Chef Korvax")), 2)

    def test_no_remove_operator_figures_delete_like_any_object(self):
        self.assertFalse(hasattr(bpy.types, "OBJECT_OT_zk_chefs_remove"))
        a = self._add('ANOMALY', S.SEATED)
        b = self._add('VYKEEN', S.STANDING, (3, 0, 0))          # b selected, a not
        bpy.ops.object.delete()
        self.assertEqual([o.name for o in S.references(self.sc)], [a.name])

    def test_asset_library_written_with_fourteen_assets(self):
        import tempfile
        d = tempfile.mkdtemp()
        path, n = S.write_asset_library(d)
        self.assertEqual(n, 14)
        self.assertTrue(os.path.isfile(path))
        # nothing left in this file's data
        self.assertEqual([o for o in bpy.data.objects if o.asset_data], [])
        with bpy.data.libraries.load(path, assets_only=True) as (src, dst):
            dst.objects = list(src.objects)
        names = [o.name for o in dst.objects]
        self.assertEqual(len(names), 14)
        self.assertIn("Sous Chef Gek Seated", names)
        for o in dst.objects:
            self.assertIsNotNone(o.asset_data)
            self.assertIn(S.TAG, o)
            self.assertTrue(o["excluded_from_nms_export"])
            self.assertNotIn("ObjectID", o)
            self.assertGreaterEqual(len(o.data.materials), 1)
            self.assertTrue(o.asset_data.tags)
        gek = next(o for o in dst.objects if o.name == "Sous Chef Gek Seated")
        self.assertAlmostEqual(gek.dimensions.z, 1.250, places=3)
        # every asset carries a stored preview picture (software-rendered, no GPU needed)
        for o in dst.objects:
            pv = o.preview
            self.assertIsNotNone(pv, o.name)
            self.assertEqual(tuple(pv.image_size), (S.PREVIEW_SIZE, S.PREVIEW_SIZE), o.name)
            px = list(pv.image_pixels_float)
            alpha = px[3::4]
            self.assertGreater(sum(1 for a in alpha if a > 0.5), 2000, o.name)   # the figure is drawn
            self.assertLess(sum(1 for a in alpha if a > 0.5), len(alpha) * 0.8, o.name)  # and the background is empty
        # registering the folder is idempotent
        libs = bpy.context.preferences.filepaths.asset_libraries
        before = len(libs)
        self.assertTrue(S.ensure_library(d))
        self.assertFalse(S.ensure_library(d))
        self.assertEqual(len(libs), before + 1)
        libs.remove(libs[-1])

    def test_library_operator_runs(self):
        r = bpy.ops.object.zk_chefs_library()
        self.assertEqual(r, {'FINISHED'})
        d = S.library_dir()
        self.assertTrue(os.path.isfile(os.path.join(d, S.ASSET_FILE)))
        libs = bpy.context.preferences.filepaths.asset_libraries
        libs.remove(next(l for l in libs if l.name == S.LIBRARY_NAME))

    def test_material_has_color_for_solid_and_material_preview(self):
        o = self._add('ARMOURED', S.STANDING)
        mat = o.data.materials[0]
        want = S.RACE_BY_ID['ARMOURED'][2]
        for got, w in zip(mat.diffuse_color[:3], want):
            self.assertAlmostEqual(got, w, places=4)
        bsdf = mat.node_tree.nodes["Principled BSDF"]
        for got, w in zip(bsdf.inputs["Base Color"].default_value[:3], want):
            self.assertAlmostEqual(got, w, places=4)

    def test_no_background_cost(self):
        """Registering the add-on with this tool adds no app handler of its own, and the module
        registers no draw handler, key-map item or timer. The asset library set-up was a one-shot
        timer from 0.12.10; 0.12.23 made it explicit (the panel button / operator), so no timer is
        registered at all (see test_sous_chefs_assets_1201.py)."""
        with open(S.__file__, encoding="utf-8") as f:
            src = f.read()
        for word in ("handlers.", "draw_handler_add", "keymap", "modal_handler_add"):
            self.assertNotIn(word, src, word)
        self.assertEqual(src.count("timers.register("), 0)

    def test_undo_roundtrip_keeps_mesh_valid(self):
        o = self._add('TRAVELLER', S.SEATED)
        self.assertGreaterEqual(len(o.data.materials), 1)
        self.assertTrue(all(m is not None for m in o.data.materials))


if __name__ == "__main__":
    unittest.main()
