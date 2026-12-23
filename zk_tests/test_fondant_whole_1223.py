"""Fondant: the redo on whole meshes (user, 2026-12-23: "I need it to work on whole selected meshes as
well"). A Target that is no picked area goes on the saved list when parts are first placed on it; then
Update Parts, the out of date sign, the questions and Redo Spot work on it like on an area. Its "patch"
is the user's own mesh: never changed, never deleted, and Pick Area still picks on it.

Needs bpy. Run in the container with ZK_ADDON pointing at a copy in a folder named ziggys_kitchen."""
import os
import tempfile
import unittest

import test_fondant_areas_1222 as areas
import test_fondant_redo_1222 as redo
from test_fondant_cellfit_1222 import box, open_share

try:
    import bpy
    import numpy as np
    from mathutils import Matrix, Vector
except ImportError:
    bpy = None


Redo = redo.Update.__bases__[0]


class Whole(Redo):
    """A whole cube as the Target, nothing picked."""

    picked_area = Redo

    def setUp(self):
        super(self.picked_area, self).setUp()                      # (without its picked area)
        global tool, link, spot, pick, uv
        from ziggys_kitchen import fondant_link as link
        from ziggys_kitchen import fondant_pick as pick
        from ziggys_kitchen import fondant_preview as tool
        from ziggys_kitchen import fondant_spot as spot
        from ziggys_kitchen import fondant_uv as uv
        redo.tool, redo.link, redo.spot = tool, link, spot
        self.hull = self.link("Hull", *areas.cube(4.0))
        self.source = self.part(*box(1, 0.5, 0.1), location=(30, 0, 0))
        self.source["ObjectID"], self.source["UserData"] = "PANEL_A", 3
        self.settings.source, self.settings.target = self.source, self.hull
        bpy.context.view_layer.update()

    @property
    def zone(self):
        return self.settings.areas[0]

    def commit(self):
        if tool._preview is None and not tool.is_placed(tool.active_area(self.settings)):
            self.plan()                            # (parts are first placed from a preview)
        return super().commit()

    def open_all(self):
        """Share of the whole hull no part hides."""
        V, T = redo.triangles([self.hull])
        return open_share((V, T), redo.triangles(self.parts()), 0.2)

    def mesh_state(self):
        mesh = self.hull.data
        co = np.empty(len(mesh.vertices) * 3, np.float32)
        mesh.vertices.foreach_get("co", co)
        return (co.tobytes(), [layer.name for layer in mesh.uv_layers], len(mesh.polygons), mesh.users,
                self.hull.display_type, self.hull.hide_render,
                [c.name for c in self.hull.users_collection], sorted(self.hull.keys()))


class Update(Whole):
    def test_placing_puts_the_mesh_on_the_list(self):
        self.plan()
        self.assertEqual(len(self.settings.areas), 0)              # (a preview alone does not)
        self.assertEqual(tool.commit_label(bpy.context), "Place Parts")
        first = self.commit()
        self.assertEqual(len(self.settings.areas), 1)
        self.assertEqual((self.zone.name, self.zone.patch, self.zone.whole), ("Hull", self.hull, True))
        self.assertEqual(tool.active_area(self.settings), self.zone)
        self.assertEqual({o.users_collection[0].name for o in first}, {"Fondant Hull"})
        self.assertIn(("label", f"{len(first)} placements, up to date"), self.panel())
        self.assertIn(("operator", "view3d.zk_fondant_spot"), self.panel())
        self.assertEqual(tool.commit_label(bpy.context), "Update Parts")

    def test_a_change_replaces_the_parts(self):
        first = len(self.commit())
        self.settings.scale, self.settings.overlap = 0.6, 10
        self.assertEqual(tool.out_of_date(self.zone), ["Scale", "Overlap"])
        self.assertIn(("label", "Out of date: Scale, Overlap"), self.panel())
        second = self.commit()                                     # (without a preview)
        self.assertGreater(len(second), first)
        self.assertAlmostEqual(max(o.scale.x for o in second), 0.6, delta=0.025)
        self.assertLessEqual(self.open_all(), 0.001)
        self.assertEqual((len(self.settings.areas), tool.out_of_date(self.zone)), (1, []))
        self.assertEqual([c.name for c in bpy.data.collections if c.name.startswith("Fondant")],
                         ["Fondant Hull"])
        self.assertEqual(len(bpy.data.collections["Fondant Hull"].objects), len(second))

    def test_the_mesh_itself_is_never_changed(self):
        before = self.mesh_state()
        self.commit()
        self.plan()
        self.settings.scale = 0.7
        tool.flush()
        self.commit()
        self.assertEqual(self.mesh_state(), before)

    def test_it_asks_about_changes_by_hand(self):
        first = self.commit()
        first[0].location.z += 3
        bpy.data.objects.remove(first[1])
        bpy.context.view_layer.update()
        self.plan()
        self.assertEqual([text for text, _name in tool.questions(tool._preview)],
                         ["Parts 1 moved by hand", "1 part deleted by hand"])

    def test_hidden_while_previewed(self):
        first = self.commit()
        self.plan()
        self.assertTrue(all(o.hide_get() for o in first))
        self.assertFalse(self.hull.hide_get())
        tool.clear_report(bpy.context)
        self.assertFalse(any(o.hide_get() for o in first))

    def test_two_meshes_keep_their_own_part_and_settings(self):
        first = len(self.commit())
        other = self.link("Wing", *areas.cube(2.0))
        other.location.x = 10
        bpy.context.view_layer.update()
        self.settings.target = other
        self.assertEqual(self.settings.area_index, -1)
        self.settings.scale = 0.5
        self.assertEqual((self.zone.scale, tool.out_of_date(self.zone)), (1.0, []))
        both = len(self.commit())
        self.assertGreater(both, first)
        self.assertEqual([a.name for a in self.settings.areas], ["Hull", "Wing"])
        self.settings.area_index = 0                               # clicked in the list
        self.assertEqual((self.settings.target, self.settings.scale), (self.hull, 1.0))
        self.settings.target = other                               # or chosen as the Target
        self.assertEqual((self.settings.area_index, self.settings.scale), (1, 0.5))
        self.settings.scale = 0.8
        self.commit()
        self.assertEqual(len(bpy.data.collections["Fondant Hull"].objects), first)

    def test_undo_takes_it_off_the_list(self):
        bpy.ops.ed.undo_push(message="before")
        self.commit()
        bpy.ops.ed.undo_push(message="placed")
        bpy.ops.ed.undo()
        self.settings = bpy.context.scene.ziggys_kitchen.fondant
        self.assertEqual((len(self.settings.areas), self.settings.area_index), (0, -1))
        self.assertEqual(self.settings.target.name, "Hull")

    def test_save_and_reopen(self):
        count = len(self.commit())
        path = os.path.join(tempfile.mkdtemp(), "whole.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.settings = bpy.context.scene.ziggys_kitchen.fondant
        self.source, self.hull = self.settings.source, self.settings.target
        self.area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
        self.assertEqual((self.zone.whole, self.zone.placed_count), (True, count))
        self.settings.scale = 0.6
        self.assertGreater(len(self.commit()), count)
        self.assertLessEqual(self.open_all(), 0.001)

    def test_a_mesh_without_a_uv_map(self):
        while self.hull.data.uv_layers:
            self.hull.data.uv_layers.remove(self.hull.data.uv_layers[0])
        self.commit()
        self.settings.scale = 0.6
        self.commit()
        self.assertLessEqual(self.open_all(), 0.001)
        self.assertEqual(len(self.hull.data.uv_layers), 0)

    def test_the_other_side(self):
        self.settings.flip = True
        self.commit()
        self.assertEqual((self.zone.flip, tool.out_of_date(self.zone)), (True, []))
        self.settings.flip = False
        self.assertEqual(tool.out_of_date(self.zone), ["Side"])


class Remove(Whole):
    def remove(self):
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_area_remove(), {'FINISHED'})

    def test_the_mesh_and_its_parts_stay(self):
        count, before = len(self.commit()), self.mesh_state()
        self.assertIn("The mesh stays",
                      tool.ZK_OT_fondant_area_remove.description(bpy.context, None))
        self.remove()
        self.assertEqual(len(self.settings.areas), 0)
        self.assertIn("Hull", bpy.context.scene.objects)
        self.assertEqual((self.mesh_state(), len(self.parts())), (before, count))

    def test_a_patch_still_goes(self):
        self.begin()
        self.click((0.5, 0.5, 2))
        with bpy.context.temp_override(area=self.area):
            self.event('RET')
        self.assertFalse(self.zone.whole)
        self.assertNotIn("The mesh stays", tool.ZK_OT_fondant_area_remove.description(bpy.context, None))
        name = self.zone.patch.name
        self.remove()
        self.assertNotIn(name, bpy.data.objects)
        self.assertIn("Hull", bpy.data.objects)


class PickOnIt(Whole):
    def test_an_area_can_still_be_picked_on_a_whole_mesh(self):
        self.commit()
        self.begin()
        self.click((0.5, 0.5, 2))
        with bpy.context.temp_override(area=self.area):
            self.event('RET')
        self.assertEqual([(a.name, a.whole) for a in self.settings.areas], [("Hull", True), ("Hull 1", False)])
        self.assertEqual(self.settings.target.name, "Hull 1")
        self.assertIn(uv.FRESH, self.settings.target.data.uv_layers)
        self.assertNotIn(uv.FRESH, self.hull.data.uv_layers)


class Spots(Whole):
    pick = redo.Spots.pick

    def middle_of_top(self):
        return min((o for o in self.parts() if o.matrix_world.translation.z > 1.8),
                   key=lambda o: o.matrix_world.translation.xy.length)

    def test_a_spot_on_the_top(self):
        first = self.commit()
        before = {o.name: o.matrix_world.copy() for o in first}
        gone = self.middle_of_top()
        at = gone.matrix_world.translation
        picking = self.pick((at.x, at.y, 2))
        self.assertEqual(picking.names, {gone.name})
        self.settings.scale = 0.4
        self.assertEqual(self.zone.scale, 1.0)
        tool.flush()
        self.assertGreater(len(tool._preview.anchors), 4)
        name = gone.name
        second = self.commit()
        for obj in second:
            if obj.name in before and obj.name != name:
                self.assertEqual(obj.matrix_world, before[obj.name])
        self.assertLessEqual(self.open_all(), 0.001)
        self.assertEqual((self.settings.scale, tool.out_of_date(self.zone)), (1.0, []))

    def test_an_open_place_on_the_top(self):
        self.commit()
        gone = self.middle_of_top()
        at = gone.matrix_world.translation.copy()
        bpy.data.objects.remove(gone)
        self.pick((at.x, at.y, 2))
        self.assertEqual(tool._preview.spot.text, "Spot: 1 open place")
        self.commit()
        self.assertLessEqual(self.open_all(), 0.001)

    def out_of_sight(self):
        """Update and Redo Spot while the mesh itself is not in view."""
        self.settings.scale = 0.8
        self.commit()
        self.assertLessEqual(self.open_all(), 0.001)
        gone = self.middle_of_top()
        at = gone.matrix_world.translation.copy()
        self.assertEqual(self.pick((at.x, at.y, 2)).names, {gone.name})
        self.commit()
        bpy.data.objects.remove(self.middle_of_top())
        bpy.context.view_layer.update()
        self.pick((at.x, at.y, 2))
        self.commit()
        self.assertLessEqual(self.open_all(), 0.001)

    def test_the_mesh_is_hidden(self):
        self.commit()
        self.hull.hide_set(True)
        bpy.context.view_layer.update()
        self.out_of_sight()

    def test_the_mesh_is_hidden_in_a_reopened_file(self):
        self.commit()
        self.hull.hide_set(True)
        path = os.path.join(tempfile.mkdtemp(), "hidden.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.settings = bpy.context.scene.ziggys_kitchen.fondant
        self.source, self.hull = self.settings.source, self.settings.target
        self.area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
        self.region = next(r for r in self.area.regions if r.type == 'WINDOW')
        self.look((0, 0, 20), (0, 0, 0))
        self.out_of_sight()

    def test_the_mesh_was_deleted_from_the_scene(self):
        self.commit()
        with bpy.context.temp_override(area=self.area, selected_objects=[self.hull]):
            bpy.ops.object.delete()
        self.assertNotIn("Hull", bpy.context.scene.objects)
        self.out_of_sight()

    def test_the_mesh_is_in_a_collection_that_is_off(self):
        self.commit()
        ship = bpy.data.collections.new("Ship")
        bpy.context.scene.collection.children.link(ship)
        ship.objects.link(self.hull)
        bpy.context.scene.collection.objects.unlink(self.hull)
        bpy.context.view_layer.layer_collection.children["Ship"].exclude = True
        bpy.context.view_layer.update()
        self.out_of_sight()

    def test_the_mesh_is_gone_from_the_file(self):
        count = len(self.commit())
        bpy.data.objects.remove(self.hull)
        self.panel()
        self.assertEqual((self.zone.patch, tool.active_area(self.settings)), (None, None))
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_area_remove(), {'FINISHED'})
        self.assertEqual((len(self.settings.areas), len(self.parts())), (0, count))


del Redo, Whole          # (not to be collected here as tests of their own)


if __name__ == "__main__":
    unittest.main()
