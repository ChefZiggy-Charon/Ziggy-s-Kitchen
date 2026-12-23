"""Fondant D2-3 (2026-12-11): a target with no UV map is planned from a temporary Smart UV Project
unwrap (user decision 2026-12-11). (Its float / sink and Fill Poles tests went with the grid planner:
cell fitting, 2026-12-22, test_fondant_cellfit_1222.py.)

Needs bpy (Blender's own cylinders and operators). Run in the container with ZK_ADDON pointing at a
copy in a folder named ziggys_kitchen."""
import os
import sys
import unittest
from math import pi
from pathlib import Path

ADDON = os.environ.get("ZK_ADDON") or str(Path(__file__).absolute().parents[1] / "ziggys_kitchen")

try:
    import bpy
except ImportError:
    bpy = None


@unittest.skipIf(bpy is None, "needs bpy")
class Base(unittest.TestCase):
    def setUp(self):
        global zk, tool, ZU
        sys.path.insert(0, os.path.dirname(ADDON))
        import ziggys_kitchen as zk
        from ziggys_kitchen import fondant_preview as tool
        from ziggys_kitchen import fondant_uv as ZU
        bpy.ops.wm.read_factory_settings(use_empty=False)
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj)
        zk.register()
        self.area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
        self.settings = bpy.context.scene.ziggys_kitchen.fondant

    def tearDown(self):
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        tool.clear_report()
        zk.unregister()

    def preview(self):
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_preview(), {'FINISHED'})
        return tool._preview

    def part(self, size=1.0):
        bpy.ops.mesh.primitive_cube_add(size=size, location=(20, 0, 0))
        cube = bpy.context.object
        cube["ObjectID"] = "CUBEROOM"
        return cube


class NoUVMap(Base):
    def no_uv_tube(self):
        bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=2.0, depth=4.0, end_fill_type='NOTHING')
        tube = bpy.context.object
        while tube.data.uv_layers:
            tube.data.uv_layers.remove(tube.data.uv_layers[0])
        tube.data.update()                                   # (removing a layer does not tag the mesh)
        return tube

    def counts(self):
        return len(bpy.data.objects), len(bpy.data.meshes), len(bpy.data.scenes)

    def test_plans_from_a_temporary_unwrap(self):
        tube = self.no_uv_tube()
        s = self.settings
        s.target, s.source = tube, self.part()
        before = self.counts()
        unwraps = ZU._stats["unwraps"]
        p = self.preview()
        self.assertFalse(p.error)                            # the flat planner refused a tube
        self.assertIn(ZU.UNWRAPPED, p.warnings)
        self.assertNotIn(ZU.NO_UV, p.warnings)
        self.assertGreater(len(p.anchors), 0)
        self.assertEqual(p.missing, 0.0)
        self.assertEqual(ZU._stats["unwraps"], unwraps + 1)
        self.assertEqual(len(tube.data.uv_layers), 0)        # the user's mesh is not touched
        self.assertEqual(self.counts(), before)
        self.assertFalse(any(name.startswith("ZK Fondant unwrap") for name in
                             [*bpy.data.objects.keys(), *bpy.data.meshes.keys(), *bpy.data.scenes.keys()]))

    def test_settings_change_reuses_the_unwrap(self):
        s = self.settings
        s.target, s.source = self.no_uv_tube(), self.part()
        self.preview()
        unwraps = ZU._stats["unwraps"]
        for name, value in (("overlap", 20), ("turn", pi / 2), ("scale", 0.9), ("fill", 80)):
            setattr(s, name, value)
            tool.flush()
            self.assertIn(ZU.UNWRAPPED, tool._preview.warnings)
        self.assertEqual(ZU._stats["unwraps"], unwraps)
        tool.clear_report()
        self.assertIsNone(ZU._cache["unwrap"])

    def test_works_with_an_object_in_edit_mode(self):
        tube = self.no_uv_tube()
        s = self.settings
        s.target, s.source = tube, self.part()
        self.preview()
        bpy.ops.mesh.primitive_plane_add(size=2, location=(0, 8, 0))
        plane = bpy.context.object
        plane_uv = [tuple(loop.uv) for loop in plane.data.uv_layers[0].data]
        for user_edits in (plane, tube):
            with self.subTest(edit=user_edits.name):
                for obj in bpy.context.selected_objects:
                    obj.select_set(False)
                bpy.context.view_layer.objects.active = user_edits
                user_edits.select_set(True)
                bpy.ops.object.mode_set(mode='EDIT')
                before = (bpy.context.mode, bpy.context.view_layer.objects.active,
                          set(bpy.context.selected_objects), self.counts())
                ZU.clear_cache()                             # force a new unwrap (a click's path,
                unwraps = ZU._stats["unwraps"]               # D2-4: the replan timer never unwraps)
                s.overlap += 1
                tool.flush(may_unwrap=True)
                p = tool._preview
                self.assertEqual(ZU._stats["unwraps"], unwraps + 1)
                self.assertFalse(p.error)
                self.assertIn(ZU.UNWRAPPED, p.warnings)
                self.assertEqual((bpy.context.mode, bpy.context.view_layer.objects.active,
                                  set(bpy.context.selected_objects), self.counts()), before)
                self.assertEqual(user_edits.mode, 'EDIT')
                bpy.ops.object.mode_set(mode='OBJECT')
                self.assertEqual(len(tube.data.uv_layers), 0)
                self.assertEqual([tuple(loop.uv) for loop in plane.data.uv_layers[0].data], plane_uv)

    def test_error_when_it_cannot_unwrap(self):
        mesh = bpy.data.meshes.new("NoUV")
        mesh.from_pydata([(0, 0, 0), (6, 0, 0), (6, 4, 0), (0, 4, 0)], [], [(0, 1, 2, 3)])
        obj = bpy.data.objects.new("NoUV", mesh)
        bpy.context.scene.collection.objects.link(obj)
        original = ZU._temporary_unwrap

        def impossible(*_args):
            raise ZU.NoUVMap(ZU.NO_UV)
        ZU._temporary_unwrap = impossible
        try:
            s = self.settings
            s.target, s.source = obj, self.part()
            p = self.preview()
        finally:
            ZU._temporary_unwrap = original
        self.assertEqual(p.error, ZU.NO_UV)                  # D2-4: no flat-panel fallback
        self.assertEqual(len(p.anchors), 0)

    def test_float32_uvs_keep_the_whole_count(self):
        """Smart UV Project writes float32 UVs: a 2 m span read as 2.0000001 m made 3 parts across
        (a 3 x 2 m panel at Overlap 0: 9 parts instead of 6)."""
        mesh = bpy.data.meshes.new("Panel")
        mesh.from_pydata([(0, 0, 0), (3, 0, 0), (3, 2, 0), (0, 2, 0)], [], [(0, 1, 2, 3)])
        obj = bpy.data.objects.new("Panel", mesh)
        bpy.context.scene.collection.objects.link(obj)
        s = self.settings
        s.target, s.source, s.overlap = obj, self.part(), 0
        p = self.preview()
        self.assertIn(ZU.UNWRAPPED, p.warnings)
        self.assertEqual(len(p.anchors), 6)

    def test_saved_flat_panel_choice_unwraps_too(self):
        mesh = bpy.data.meshes.new("NoUV")
        mesh.from_pydata([(0, 0, 0), (6, 0, 0), (6, 4, 0), (0, 4, 0)], [], [(0, 1, 2, 3)])
        obj = bpy.data.objects.new("NoUV", mesh)
        bpy.context.scene.collection.objects.link(obj)
        s = self.settings
        s.target, s.source, s.plan_from = obj, self.part(), "FLAT"
        unwraps = ZU._stats["unwraps"]
        p = self.preview()
        self.assertEqual(ZU._stats["unwraps"], unwraps + 1)  # D2-4: plan_from is ignored
        self.assertIn(ZU.UNWRAPPED, p.warnings)
        self.assertEqual(len(p.anchors), 24)


if __name__ == "__main__":
    unittest.main()
