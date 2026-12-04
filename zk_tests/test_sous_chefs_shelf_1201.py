"""Sous Chefs asset shelf (user, 2026-12-01, mockup A): a Blender asset shelf with the 14 figures,
hidden by default, toggled from the panel, Object Mode only, no background cost."""
import os
import sys
import types
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import sous_chefs as S  # noqa: E402
except Exception:                # no add-on to test
    zk = None


def _asset(id_type, catalog_id):
    return types.SimpleNamespace(id_type=id_type, metadata=types.SimpleNamespace(catalog_id=catalog_id))


@unittest.skipIf(zk is None, "add-on not importable")
class SousChefsShelf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        zk.register()

    @classmethod
    def tearDownClass(cls):
        zk.unregister()

    def test_shelf_registered_for_the_3d_view(self):
        cls = getattr(bpy.types, S.SHELF_ID, None)
        self.assertIsNotNone(cls)
        self.assertEqual(cls.bl_space_type, 'VIEW_3D')
        self.assertTrue(cls.filter_object)

    def test_hidden_by_default(self):
        self.assertNotIn('DEFAULT_VISIBLE', S.VIEW3D_AST_zk_sous_chefs.bl_options)
        self.assertIn('STORE_ENABLED_CATALOGS_IN_PREFERENCES', S.VIEW3D_AST_zk_sous_chefs.bl_options)

    def test_lists_only_our_figures(self):
        poll = S.VIEW3D_AST_zk_sous_chefs.asset_poll
        for cat_id, _path in S.CATALOGS.values():
            self.assertTrue(poll(_asset('OBJECT', cat_id)))
        self.assertFalse(poll(_asset('OBJECT', "00000000-0000-0000-0000-000000000000")))
        self.assertFalse(poll(_asset('MATERIAL', S.CATALOGS['SEATED'][0])))

    def test_shipped_assets_are_in_the_shelf_catalogs(self):
        path = S.shipped_asset_file()
        if not os.path.isfile(path):
            self.skipTest("no shipped asset file")
        with bpy.data.libraries.load(path, assets_only=True) as (src, dst):
            dst.objects = list(src.objects)
        try:
            self.assertEqual(len(dst.objects), 14)
            for o in dst.objects:
                self.assertTrue(S.VIEW3D_AST_zk_sous_chefs.asset_poll(
                    _asset('OBJECT', o.asset_data.catalog_id)), o.name)
        finally:
            bpy.data.batch_remove(dst.objects)

    def test_object_mode_only(self):
        poll = S.VIEW3D_AST_zk_sous_chefs.poll
        self.assertTrue(poll(types.SimpleNamespace(mode='OBJECT')))
        for mode in ('EDIT_MESH', 'POSE', 'SCULPT', 'PAINT_WEIGHT'):
            self.assertFalse(poll(types.SimpleNamespace(mode=mode)), mode)

    def test_toggle_flips_the_region_and_label_says_what_it_will_do(self):
        space = types.SimpleNamespace(type='VIEW_3D', show_region_asset_shelf=False)
        area = types.SimpleNamespace(tag_redraw=lambda: None)
        ctx = types.SimpleNamespace(space_data=space, area=area, mode='OBJECT')
        op = types.SimpleNamespace(report=lambda *a: None)
        self.assertEqual(S.ZK_OT_chefs_shelf.execute(op, ctx), {'FINISHED'})
        self.assertTrue(space.show_region_asset_shelf)
        self.assertEqual(S.ZK_OT_chefs_shelf.execute(op, ctx), {'FINISHED'})
        self.assertFalse(space.show_region_asset_shelf)
        texts = []
        layout = types.SimpleNamespace(
            column=lambda **k: layout, row=lambda **k: layout, prop=lambda *a, **k: None,
            label=lambda **k: None, box=lambda: layout,
            operator=lambda idname, **k: texts.append((idname, k.get("text"))))
        ctx.scene = bpy.context.scene
        ctx.active_object = None
        S.draw(layout, ctx)
        self.assertIn((S.ZK_OT_chefs_shelf.bl_idname, "Show Asset Shelf"), texts)
        space.show_region_asset_shelf = True
        texts.clear()
        S.draw(layout, ctx)
        self.assertIn((S.ZK_OT_chefs_shelf.bl_idname, "Hide Asset Shelf"), texts)

    def test_toggle_not_ready_reports_instead_of_failing(self):
        class Space:
            type = 'VIEW_3D'
            @property
            def show_region_asset_shelf(self):
                return False
            @show_region_asset_shelf.setter
            def show_region_asset_shelf(self, v):
                raise AttributeError("not editable")
        msgs = []
        ctx = types.SimpleNamespace(space_data=Space(), area=types.SimpleNamespace(tag_redraw=lambda: None))
        op = types.SimpleNamespace(report=lambda kind, m: msgs.append(m))
        self.assertEqual(S.ZK_OT_chefs_shelf.execute(op, ctx), {'CANCELLED'})
        self.assertTrue(msgs)

    def test_operator_needs_a_3d_view(self):
        self.assertFalse(S.ZK_OT_chefs_shelf.poll(bpy.context))   # background: no 3D view

    def test_unregister_removes_the_shelf(self):
        zk.unregister()
        try:
            self.assertIsNone(getattr(bpy.types, S.SHELF_ID, None))
        finally:
            zk.register()


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=2)
