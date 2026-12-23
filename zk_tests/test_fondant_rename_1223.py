"""Fondant: renaming areas (user, 2026-12-23: "Also need a way to rename areas. The ones created from
downloaded meshes can be long and not very descriptive."), and whose parts are whose when a name is used
a second time.

Needs bpy. Run in the container with ZK_ADDON pointing at a copy in a folder named ziggys_kitchen."""
import os
import tempfile
import unittest

import test_fondant_redo_1222 as redo
import test_fondant_whole_1223 as whole

try:
    import bpy
except ImportError:
    bpy = None

Redo = redo.Update.__bases__[0]
Whole = whole.Update.__bases__[0]


class Area(Redo):
    def setUp(self):
        super().setUp()
        global tool, link
        from ziggys_kitchen import fondant_link as link
        from ziggys_kitchen import fondant_preview as tool

    def test_the_patch_and_the_collection_follow(self):
        count = len(self.commit())
        patch, collection = self.zone.patch, self.zone.collection
        self.zone.name = "Left wing"
        self.assertEqual((patch.name, patch.data.name, collection.name),
                         ("Left wing", "Left wing", "Fondant Left wing"))
        self.assertEqual(self.settings.target, patch)
        self.assertEqual(tool.out_of_date(self.zone), [])           # (a name is no setting)
        self.settings.scale = 0.7
        parts = self.commit()                                       # (Update Parts)
        self.assertNotEqual(len(parts), count)
        self.assertEqual({c.name for p in parts for c in p.users_collection}, {"Fondant Left wing"})
        self.assertEqual(self.found().deleted, [])

    def test_before_anything_is_placed(self):
        self.zone.name = "Fin"
        self.commit()
        self.assertEqual(self.zone.collection.name, "Fondant Fin")

    def test_while_previewed(self):
        count = len(self.commit())
        self.plan()
        self.zone.name = "Fin"
        self.assertEqual(tool.commit_label(bpy.context), "Update Parts")
        self.assertEqual(len(self.commit()), count)

    def test_a_taken_or_empty_name(self):
        self.zone.name = "Hull"                                     # (the mesh it was picked on)
        self.assertEqual(self.zone.name, self.zone.patch.name)
        self.assertNotEqual(self.zone.name, "Hull")
        self.assertIn("Hull", bpy.data.objects)
        was = self.zone.name
        self.zone.name = "  "
        self.assertEqual((self.zone.name, self.zone.patch.name), (was, was))

    def test_the_panel_has_a_name_field(self):
        self.assertIn("name", [str(x) for entry in self.panel() for x in (entry if isinstance(
            entry, tuple) else (entry,))])

    def test_save_and_reopen(self):
        self.commit()
        self.zone.name = "Left wing"
        path = os.path.join(tempfile.mkdtemp(), "renamed.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        area = bpy.context.scene.ziggys_kitchen.fondant.areas[0]
        self.assertEqual((area.name, area.patch.name, area.collection.name),
                         ("Left wing", "Left wing", "Fondant Left wing"))

    def test_parts_of_the_earlier_test_build_are_still_found(self):
        self.commit()
        self.zone.placed = self.zone.placed_with = ""
        self.zone.collection, self.zone.listed = None, False
        self.zone.name = "Left wing"
        self.assertEqual([c.name for c in link.earlier(self.zone)], ["Fondant Left wing"])

    def test_a_name_used_again_leaves_the_old_parts_alone(self):
        """Remove an area (its parts stay), pick another one: it gets the same name, not the parts."""
        old = {p.name for p in self.commit()}
        name = self.zone.name
        bpy.ops.zk.fondant_area_remove()
        self.assertEqual({p.name for p in self.parts()}, old)
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([(50, 0, 0), (53, 0, 0), (53, 3, 0), (50, 3, 0)], [], [(0, 1, 2, 3)])
        patch = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(patch)
        with bpy.context.temp_override(area=self.area):
            tool.add_areas(bpy.context, [patch])
        self.zone = self.settings.areas[0]
        self.assertEqual(self.zone.name, name)
        self.assertEqual(tool.commit_label(bpy.context), "Place Parts")
        parts = self.commit()
        self.assertLessEqual(old, {p.name for p in parts})
        self.assertGreater(len(parts), len(old))


class Mesh(Whole):
    def test_the_users_mesh_keeps_its_name(self):
        self.commit()
        self.zone.name = "Left wing"
        self.assertEqual((self.zone.name, self.hull.name, self.zone.collection.name),
                         ("Left wing", "Hull", "Fondant Left wing"))
        self.settings.scale = 0.7
        self.assertEqual({c.name for p in self.commit() for c in p.users_collection},
                         {"Fondant Left wing"})


del Redo, Whole          # (not to be collected here as tests of their own)


if __name__ == "__main__":
    unittest.main()
