"""Sous Chefs textures (0.12.9): UVs, the game's color + normal textures, unpacking, fallback, old figures."""
import os
import sys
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


@unittest.skipIf(zk is None, "add-on not importable")
class SousChefTextures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        zk.register()

    @classmethod
    def tearDownClass(cls):
        zk.unregister()

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        try:
            zk.unregister()
        except Exception:
            pass
        zk.register()
        S.forget_figures()
        self.sc = bpy.context.scene
        self.s = self.sc.ziggys_kitchen.sous_chefs

    def _add(self, race, pose, at=(0, 0, 0)):
        self.s.race, self.s.pose = race, pose
        self.sc.cursor.location = at
        bpy.ops.object.zk_chefs_add()
        return bpy.context.active_object

    def test_data_has_uvs_slots_and_texture_keys_for_every_figure(self):
        data = S.load_figures()
        with zipfile.ZipFile(S.texture_archive()) as zf:
            shipped = set(zf.namelist())
        for rid, *_r in S.RACES:
            for pose in (S.SEATED, S.STANDING):
                k = f"{rid}_{pose}"
                nt = len(data[k + "_f"])
                self.assertEqual(data[k + "_uv"].shape, (3 * nt, 2), k)
                self.assertEqual(len(data[k + "_m"]), nt, k)
                keys = [str(x) for x in data[k + "_mats"]]
                self.assertEqual(int(data[k + "_m"].max()), len(keys) - 1, k)
                for key in keys:
                    for f in key.split("|"):
                        if f:
                            self.assertIn(f, shipped, f"{k}: {f}")

    def test_every_figure_textured_with_color_and_normal_maps(self):
        self.assertTrue(S.have_textures())
        for rid, label, color, *_r in S.RACES:
            for pose in (S.SEATED, S.STANDING):
                o = self._add(rid, pose)
                me = o.data
                self.assertEqual(me["zk_data"], S.DATA_VERSION)
                self.assertEqual(len(me.uv_layers), 1)
                self.assertGreaterEqual(len(me.materials), 5, f"{rid} {pose}")
                used = {p.material_index for p in me.polygons}
                self.assertEqual(used, set(range(len(me.materials))), f"{rid} {pose}: every slot used")
                colors = normals = 0
                for mat in me.materials:
                    # Solid view keeps the race's flat color
                    for got, w in zip(mat.diffuse_color[:3], color):
                        self.assertAlmostEqual(got, w, places=4)
                    for n in mat.node_tree.nodes:
                        if n.type == 'TEX_IMAGE':
                            self.assertGreater(n.image.size[0], 0, n.image.name)
                            if n.image.colorspace_settings.name == 'Non-Color':
                                normals += 1
                                self.assertTrue(any(l.to_node.type == 'NORMAL_MAP' for l in n.outputs[0].links))
                            else:
                                colors += 1
                                self.assertTrue(any(l.to_socket.name == "Base Color" for l in n.outputs[0].links))
                self.assertGreaterEqual(colors, len(me.materials) - 1, f"{rid} {pose}")
                self.assertGreaterEqual(normals, len(me.materials) - 1, f"{rid} {pose}")

    def test_unpacked_once_into_the_user_folder_and_again_when_the_archive_changes(self):
        self._add('GEK', S.SEATED)
        folder = S.textures_dir()
        marker = os.path.join(folder, S._MARKER)
        self.assertTrue(os.path.isfile(marker))
        self.assertTrue(os.path.isfile(os.path.join(folder, "gekshirt_base.webp")))
        t0 = os.path.getmtime(marker)
        S.forget_figures()
        self.assertEqual(S.ensure_textures(), folder)
        self.assertEqual(os.path.getmtime(marker), t0)          # unchanged archive: nothing written
        with open(marker, "w") as f:
            f.write("older archive")
        S.forget_figures()
        S.ensure_textures()
        with zipfile.ZipFile(S.texture_archive()) as zf:
            self.assertEqual(open(marker).read(), S._archive_stamp(zf, os.path.getsize(S.texture_archive())))

    def test_race_color_when_the_texture_archive_is_missing(self):
        real = S.texture_archive
        S.texture_archive = lambda: os.path.join(os.path.dirname(real()), "nope.zip")
        S.forget_figures()
        try:
            self.assertFalse(S.have_textures())
            o = self._add('TRAVELLER', S.STANDING)
            self.assertEqual(o.data["zk_source"], "data")
            for mat in o.data.materials:
                self.assertFalse([n for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE'])
                want = S.RACE_BY_ID['TRAVELLER'][2]
                for got, w in zip(mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value[:3], want):
                    self.assertAlmostEqual(got, w, places=4)
        finally:
            S.texture_archive = real
            S.forget_figures()

    def test_old_untextured_figures_are_replaced_in_place(self):
        # a 0.12.8-style figure already in the file, used by two references
        data = S.load_figures()
        name = S.mesh_name('VYKEEN', S.SEATED)
        old = bpy.data.meshes.new(name)
        old.from_pydata(data["VYKEEN_SEATED_v"].astype(float).tolist(), [], data["VYKEEN_SEATED_f"].astype(int).tolist())
        old["zk_source"] = "data"
        coll = bpy.data.collections.new(S.COLLECTION)
        self.sc.collection.children.link(coll)
        refs = []
        for i in range(2):
            o = bpy.data.objects.new(f"Sous Chef Vy'keen Seated {i}", old)
            o.location = (i * 2.0, 1.0, 0.0)
            S.tag_reference(o, 'VYKEEN', S.SEATED)
            coll.objects.link(o)
            refs.append(o.name)
        new = self._add('VYKEEN', S.SEATED, (9, 0, 0))
        self.assertEqual(new.data.name, name)
        self.assertEqual(len(new.data.uv_layers), 1)
        for n in refs:
            o = bpy.data.objects[n]
            self.assertIs(o.data, new.data, n)
            self.assertIn(S.TAG, o)
        self.assertEqual(tuple(bpy.data.objects[refs[1]].location), (2.0, 1.0, 0.0))
        self.assertEqual([m.name for m in bpy.data.meshes if m.name.startswith(name)], [name])

    def test_previews_show_the_textures(self):
        import numpy as np
        o = self._add('KORVAX', S.STANDING)
        tex = np.asarray(S.preview_pixels(o.data, S.RACE_BY_ID['KORVAX'][2], 128), dtype=np.float32).reshape(-1, 4)
        drawn = tex[tex[:, 3] > 0.5, :3]
        self.assertGreater(len(drawn), 1000)
        # a flat race color times shading keeps the channel ratios; textures don't
        ratio = drawn[:, 0] / np.maximum(drawn[:, 2], 1e-3)
        self.assertGreater(float(np.std(ratio)), 0.2)

    def test_package_sizes(self):
        self.assertLess(os.path.getsize(S.texture_archive()), 16_000_000)
        self.assertLess(os.path.getsize(S.figures_path()), 3_000_000)


if __name__ == "__main__":
    unittest.main()
