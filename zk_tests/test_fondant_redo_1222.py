"""Fondant redo and whole-part preview (2026-12-22): Update Parts, Redo Spot, the link between an area
and its placed parts (fondant_link.py), planning around parts that stay (fondant_surface.plan_cells
cover / leave / only), and the shaded preview (fondant_solid.py; drawn for real when a graphics card
or a software driver is there: EGL_PLATFORM=surfaceless).

Needs bpy. Run in the container with ZK_ADDON pointing at a copy in a folder named ziggys_kitchen."""
import json
import os
import tempfile
import unittest
from types import SimpleNamespace

import test_fondant_areas_1222 as areas
import test_fondant_cellfit_1222 as cellfit
import test_fondant_edges_1222 as edges
from test_fondant_cellfit_1222 import Base, Layout, bend, box, flat, folds, open_share, placed, saddle

try:
    import bpy
    import numpy as np
    from mathutils import Matrix, Vector
except ImportError:
    bpy = None

PART = (0.80, 0.335, 0.10)
Viewport = areas.List.__bases__[0]


def triangles(objects):
    """World triangles of the real objects."""
    V, T, count = [], [], 0
    for obj in objects:
        obj.data.calc_loop_triangles()
        V += [obj.matrix_world @ v.co for v in obj.data.vertices]
        T += [[i + count for i in t.vertices] for t in obj.data.loop_triangles]
        count += len(obj.data.vertices)
    return np.array(V), np.array(T)


class Planner(Base):
    """plan_cells around parts that are there already."""
    size = PART

    def faces(self, anchors, plate):
        def read(name):
            return np.array([getattr(a, name) for a in anchors]).reshape(-1, 3)
        return cellfit.S.Faces(plate, {
            "center": read("position"), "along": read("tangent"), "across": read("bitangent"),
            "normal": read("normal"), "size": np.array([a.size for a in anchors])})

    def first(self, target, **settings):
        part = box(*self.size)
        plate = cellfit.S.outer_plate(*part)
        result = cellfit.S.plan_cells(*target, plate, **settings)
        return part, plate, cellfit.M.step_heights(result.anchors, plate)[0]

    def redo(self, target, size, scale=1.0, seed=1, only=True, **settings):
        """Replace the `size` parts nearest to one of them; returns (old, new, kept, share open)."""
        part, plate, old = self.first(target, follow=True)
        at = np.array([a.position for a in old])
        near = set(np.argsort(np.linalg.norm(at - at[np.random.default_rng(seed).integers(len(at))],
                                             axis=1))[:size].tolist())
        gone = [a for k, a in enumerate(old) if k in near]
        kept = [a for k, a in enumerate(old) if k not in near]
        other = (part[0] * scale, part[1])
        plate2 = cellfit.S.outer_plate(*other)
        cover = (self.faces(kept, plate),)
        result = cellfit.S.plan_cells(
            *target, plate2, follow=True, cover=cover,
            only=((self.faces(gone, plate),), np.zeros((0, 3)), 0.0) if only else None, **settings)
        new = cellfit.M.step_heights(result.anchors, plate2, cover)[0]
        V, T = placed(None, part, plate, kept)
        V2, T2 = placed(None, other, plate2, new)
        share = open_share(target, (np.concatenate([V, V2]), np.concatenate([T, T2 + len(V)])),
                           0.45 * min(plate.smaller, plate2.smaller))
        return gone, new, result, share

    def test_a_spot_is_closed_again(self):
        targets = {"panel": edges.polygon(edges.PANEL), "notch": edges.polygon(edges.SHAPES["notch"]),
                   "bend": bend(1.2), "folds": folds(), "saddle": saddle(), "flat": flat()}
        for name, target in targets.items():
            for size, scale in ((1, 1.0), (4, 1.0), (12, 1.0), (12, 0.5), (12, 1.4)):
                with self.subTest(name, size=size, scale=scale):
                    _gone, new, result, share = self.redo(target, size, scale)
                    self.assertTrue(new)
                    self.assertLessEqual(share, 0.001)
                    self.assertLessEqual(result.info["missing"], 0.005)

    def test_a_spot_takes_about_as_many_parts_as_it_had(self):
        for name, target in (("flat", flat()), ("saddle", saddle()), ("bend", bend(1.2))):
            for size in (1, 4):
                with self.subTest(name, size=size):
                    self.assertEqual(len(self.redo(target, size)[1]), size)
            self.assertLessEqual(len(self.redo(target, 12)[1]), 16)

    def test_parts_whose_width_is_the_long_side(self):
        """Along a slanted edge the spot's parts lie as the course they replace."""
        self.size = (0.335, 0.80, 0.10)
        for name in ("panel", "notch"):
            target = edges.polygon(edges.SHAPES[name])
            for size, only in ((1, True), (4, True), (12, True), (3, False)):
                with self.subTest(name, size=size, only=only):
                    gone, new, result, share = self.redo(target, size, only=only, seed=3)
                    self.assertLessEqual(share, 0.001)
                    if only:                       # (about as many as with the part lying down)
                        self.assertLessEqual(len(new), 1.6 * len(gone) + 3)

    def test_new_parts_never_share_a_plane_with_the_old_ones(self):
        gone, new, _result, _share = self.redo(flat(), 6)
        part, plate, old = self.first(flat(), follow=True)
        kept = [a for a in old if a not in gone]
        for a in new:
            for b in kept:
                offset = np.array(b.position) - a.position
                beside = (abs(offset @ a.tangent) < PART[0] * 0.99
                          and abs(offset @ a.bitangent) < PART[1] * 0.99)
                if beside:
                    self.assertGreater(abs(offset[2]), 0.0009)

    def test_cover_everywhere(self):
        """The whole surface again round a few parts that stay."""
        for target in (flat(), bend(1.2), edges.polygon(edges.PANEL)):
            part, plate, old = self.first(target)
            stay = [old[k] for k in range(0, len(old), 9)]
            result = cellfit.S.plan_cells(*target, plate, cover=(self.faces(stay, plate),))
            V, T = placed(None, part, plate, stay)
            V2, T2 = placed(None, part, plate, result.anchors)
            share = open_share(target, (np.concatenate([V, V2]), np.concatenate([T, T2 + len(V)])),
                               0.45 * plate.smaller)
            self.assertLessEqual(share, 0.001)
            alone = open_share(target, (V2, T2), 0.45 * plate.smaller)
            self.assertGreater(alone, 0.02)        # (the ones that stay really count)

    def test_deleted_places_stay_open(self):
        part, plate, old = self.first(flat())
        gone = [old[len(old) // 2]]
        result = cellfit.S.plan_cells(*flat(), plate, leave=(self.faces(gone, plate),))
        full = cellfit.S.plan_cells(*flat(), plate)
        self.assertLess(len(result.anchors), len(full.anchors) + 4)
        V, T = placed(None, part, plate, result.anchors)
        share = open_share(flat(), (V, T), 0.45 * plate.smaller)
        self.assertAlmostEqual(share, PART[0] * PART[1] / 24, delta=0.006)

    def test_nothing_left_to_cover(self):
        _part, plate, old = self.first(flat())
        result = cellfit.S.plan_cells(*flat(), plate, cover=(self.faces(old, plate),))
        self.assertEqual((result.anchors, result.info["missing"]), ((), 0.0))

    def test_no_redo_changes_nothing(self):
        plate = cellfit.S.outer_plate(*box(*PART))
        for target in (flat(), saddle()):
            before = cellfit.S.plan_cells(*target, plate, follow=True).anchors
            self.assertEqual(before, cellfit.S.plan_cells(*target, plate, follow=True, cover=(), leave=(),
                                                          only=None).anchors)


class Redo(Viewport):
    """An area whose parts are placed, in the scene."""

    def setUp(self):
        super().setUp()
        global spot, link, tool
        from ziggys_kitchen import fondant_link as link
        from ziggys_kitchen import fondant_preview as tool
        from ziggys_kitchen import fondant_spot as spot
        self.link("Hull", *areas.cube(4.0))
        self.source = self.part(*box(1, 0.5, 0.1), location=(30, 0, 0))
        self.source["ObjectID"], self.source["UserData"] = "PANEL_A", 3
        self.settings.source = self.source
        self.begin()
        self.click((0.5, 0.5, 2))
        with bpy.context.temp_override(area=self.area):
            self.event('RET')
        self.zone = self.settings.areas[0]

    def commit(self):
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_commit('EXEC_DEFAULT'), {'FINISHED'})
        bpy.context.view_layer.update()
        return self.parts()

    def parts(self):
        return [o for o in bpy.context.scene.objects if o.get("ObjectID") == "PANEL_A" and o != self.source]

    def plan(self):
        with bpy.context.temp_override(area=self.area):
            tool.start_preview(bpy.context)
        return tool._preview

    def open_top(self):
        """Share of the hull's top no part hides."""
        V = np.array([(-2, -2, 2), (2, -2, 2), (2, 2, 2), (-2, 2, 2)], float)
        return open_share((V, np.array([(0, 1, 2), (0, 2, 3)])), triangles(self.parts()), 0.2)

    def found(self):
        return link.find(bpy.context.scene, self.zone, link.read(self.zone))

    def panel(self):
        class Panel(Layout):
            def row(self, **_kw):
                return Panel(self.log)

            def template_list(self, name, *_a, **_kw):
                self.log.append(("list", name))
        log = Panel()
        tool.draw(log, bpy.context)
        return log.log


class Update(Redo):
    def test_a_change_reaches_the_placed_parts(self):
        """User, 2026-12-22, check g: changed values did not get reflected in the placed parts."""
        first = self.commit()
        self.assertEqual(tool.out_of_date(self.zone), [])
        self.assertIn(("label", f"{len(first)} placements, up to date"), self.panel())
        names = {o.name for o in first}
        self.settings.scale, self.settings.overlap = 0.6, 10
        self.assertEqual(tool.out_of_date(self.zone), ["Scale", "Overlap"])
        self.assertIn(("label", "Out of date: Scale, Overlap"), self.panel())
        self.assertIn(("operator", "zk.fondant_commit"), self.panel())
        self.assertEqual(tool.commit_label(bpy.context), "Update Parts")
        second = self.commit()
        self.assertGreater(len(second), len(first))
        self.assertFalse(names & {o.name for o in second} - {o.name for o in second})
        self.assertAlmostEqual(max(o.scale.x for o in second), 0.6, delta=0.02)
        self.assertLessEqual(self.open_top(), 0.001)
        self.assertEqual(tool.out_of_date(self.zone), [])
        self.assertEqual([c.name for c in bpy.data.collections if c.name.startswith("Fondant Hull")],
                         ["Fondant Hull 1"])
        self.assertEqual(len(bpy.data.collections["Fondant Hull 1"].objects), len(second))
        self.assertLessEqual(len([m for m in bpy.data.meshes if m.users == 0]), 1)

    def test_back_to_the_old_value_is_up_to_date(self):
        self.commit()
        self.settings.turn = 0.5
        self.assertEqual(tool.out_of_date(self.zone), ["Rotation"])
        self.settings.turn = 0.0
        self.assertEqual(tool.out_of_date(self.zone), [])

    def test_another_source(self):
        self.commit()
        other = self.part(*box(0.6, 0.6, 0.1), location=(30, 5, 0))
        other["ObjectID"] = "PANEL_B"
        self.settings.source = other
        self.assertEqual(tool.out_of_date(self.zone), ["Source"])
        self.commit()
        self.assertEqual(self.parts(), [])
        self.assertGreater(sum(o.get("ObjectID") == "PANEL_B" for o in bpy.context.scene.objects), 5)

    def test_nothing_is_written_on_the_parts(self):
        for obj in self.commit():
            self.assertEqual(sorted(obj.keys()), sorted(self.source.keys()))
            self.assertEqual(list(obj.data.keys()), list(self.source.data.keys()))

    def test_found_after_renames_other_collections_and_a_rebuild(self):
        first = self.commit()
        count = len(first)
        elsewhere = bpy.data.collections.new("My hull")
        bpy.context.scene.collection.children.link(elsewhere)
        for k, obj in enumerate(first):
            obj.name = f"Renamed {k}"
            if k % 2:
                bpy.data.collections["Fondant Hull 1"].objects.unlink(obj)
                elsewhere.objects.link(obj)
        f = self.found()
        self.assertEqual((len(f.here), f.moved, f.added, f.deleted), (count, [], [], []))
        for k, obj in enumerate(first):            # Base Builder rebuilds a base: all objects are new
            matrix, mesh = obj.matrix_world.copy(), obj.data
            bpy.data.objects.remove(obj)
            new = bpy.data.objects.new(f"PANEL_A.{k + 500}", mesh)
            new["ObjectID"], new["UserData"] = "PANEL_A", 3
            bpy.context.scene.collection.objects.link(new)
            new.matrix_world = matrix
        bpy.context.view_layer.update()
        f = self.found()
        self.assertEqual((len(f.here), f.moved, f.added, f.deleted), (count, [], [], []))
        self.settings.scale = 0.7
        self.commit()
        self.assertFalse(any(o.name.startswith("PANEL_A.5") for o in self.parts()))
        self.assertLessEqual(self.open_top(), 0.001)

    def test_a_part_that_only_has_the_name_is_not_taken(self):
        """After a rebuild another part can have the name of one that is gone."""
        first = self.commit()
        name = first[4].name
        bpy.data.objects.remove(first[4])
        other = self.part(*box(1, 0.5, 0.1), location=(12, 0, 0))
        other["ObjectID"], other.name = "PANEL_A", name
        bpy.context.view_layer.update()
        f = self.found()
        self.assertEqual((f.moved, f.added, len(f.deleted)), ([], [], 1))

    def test_the_whole_model_moved(self):
        first = self.commit()
        move = Matrix.Translation((3, 1, 0.5)) @ Matrix.Rotation(0.4, 4, 'Z')
        for obj in (*first, self.zone.patch, bpy.data.objects["Hull"]):
            obj.matrix_world = move @ obj.matrix_world
        bpy.context.view_layer.update()
        f = self.found()
        self.assertEqual((len(f.here), len(f.moved), len(f.deleted)), (len(first), 0, 0))
        self.settings.scale = 0.7
        second = self.commit()
        self.assertTrue(all(abs((move.inverted() @ o.matrix_world).translation.z - 1.9) < 0.12 for o in second))

    def by_hand(self):
        """One part moved, one deleted, one added."""
        parts = self.commit()
        moved, deleted = parts[3], parts[8]
        moved.location.x += 0.31
        self.moved_to = moved.matrix_world.copy()
        added = parts[0].copy()
        added.data = parts[0].data.copy()
        added.location += Vector((0, 0, 1.5))
        bpy.data.collections["Fondant Hull 1"].objects.link(added)
        bpy.data.objects.remove(deleted)
        bpy.context.view_layer.update()
        self.moved_to = moved.matrix_world.copy()
        return moved, added, len(parts)

    def test_every_redo_asks_about_changes_by_hand(self):
        moved, added, count = self.by_hand()
        f = self.found()
        self.assertEqual((len(f.here), f.moved, f.added, len(f.deleted)), (count - 2, [moved], [added], 1))
        self.settings.scale = 0.8
        p = self.plan()
        self.assertEqual(tool.questions(p), [("Parts 1 moved by hand, 1 added by hand", "redo_own"),
                                             ("1 part deleted by hand", "redo_deleted")])
        self.assertIn(("prop", "redo_own"), self.panel())
        asked = []
        op = SimpleNamespace(report=lambda *_a: None, execute=lambda c: "placed",
                             _planned=lambda c: True)
        context = SimpleNamespace(window_manager=SimpleNamespace(
            invoke_props_dialog=lambda _op, **kw: asked.append(kw["confirm_text"]) or "asked"),
            scene=bpy.context.scene)
        self.assertEqual(tool.ZK_OT_fondant_commit.invoke(op, context, None), "asked")
        self.assertEqual(asked, ["Update Parts"])
        # Keep and Leave Open are what it starts with: nothing done by hand is lost
        names = moved.name, added.name
        self.commit()
        self.assertTrue(all(name in bpy.data.objects for name in names))
        self.assertLess((bpy.data.objects[names[0]].matrix_world.translation
                         - self.moved_to.translation).length, 1e-5)
        self.assertGreater(self.open_top(), 0.004)
        # ... and the next one asks again
        self.settings.scale = 0.9
        p = self.plan()
        self.assertEqual(tool.questions(p), [("Parts 2 kept or redone before", "redo_own"),
                                             ("1 part deleted by hand", "redo_deleted")])
        self.settings.redo_own, self.settings.redo_deleted = 'REPLACE', 'COVER'
        self.commit()
        self.assertFalse(any(name in bpy.data.objects and bpy.data.objects[name].users_scene for name in names)
                         and len(self.found().own))
        self.assertLessEqual(self.open_top(), 0.001)
        self.assertEqual(tool.questions(self.plan()), [])

    def test_kept_parts_count_as_cover(self):
        moved, _added, _count = self.by_hand()
        p = self.plan()
        around = [a for a in p.anchors if (Vector(a.position) - self.moved_to.translation).length < 0.15]
        self.assertEqual(around, [])
        self.settings.redo_own = 'REPLACE'
        tool.flush()
        self.assertIn(moved.name, tool._preview.gone)

    def test_no_question_without_changes_by_hand(self):
        self.commit()
        self.settings.scale = 0.7
        self.assertEqual(tool.questions(self.plan()), [])

    def test_recolored_parts_are_mentioned(self):
        for obj in self.commit()[:4]:
            obj["UserData"] = 9
        self.settings.scale = 0.7
        self.assertEqual(self.plan().found.recolored, 4)
        self.assertIn(("label", "4 recolored: new parts get the Source's color"), self.panel())

    def test_all_deleted_is_a_first_placement(self):
        for obj in self.commit():
            bpy.data.objects.remove(obj)
        p = self.plan()
        self.assertEqual((p.area, p.gone, tool.questions(p)), ("", (), []))
        self.assertEqual(tool.commit_label(bpy.context), "Place Parts")
        self.assertGreater(len(self.commit()), 5)
        self.assertEqual(self.found().deleted, [])
        self.assertNotIn("Fondant Hull 1.001", bpy.data.collections)       # (in its own collection)

    def test_parts_of_the_earlier_test_build(self):
        """Placed twice before areas kept a list: both sets are the area's."""
        first = self.commit()
        twice = bpy.data.collections.new("Fondant Hull 1.001")
        bpy.context.scene.collection.children.link(twice)
        for obj in first:
            copy = obj.copy()
            copy.data = obj.data.copy()
            twice.objects.link(copy)
        self.zone.placed = self.zone.placed_with = ""
        self.zone.collection = None
        self.zone.listed = False
        bpy.context.view_layer.update()
        self.assertEqual(tool.out_of_date(self.zone), [link.EARLIER])
        self.assertEqual(tool.commit_label(bpy.context), "Update Parts")
        parts = self.commit()
        self.assertEqual(len(parts), len(first))
        self.assertLessEqual(self.open_top(), 0.001)
        self.assertNotIn("Fondant Hull 1.001", bpy.data.collections)

    def test_undo_and_redo(self):
        """Blender's own undo over an update made from a preview."""
        def step(name):
            bpy.ops.ed.undo_push(message=name)
        count = len(self.commit())
        step("placed")
        self.plan()
        self.settings.scale = 0.6
        tool.flush()
        step("scale")
        after = len(self.commit())
        step("updated")
        bpy.ops.ed.undo()
        self.settings = bpy.context.scene.ziggys_kitchen.fondant
        self.zone = self.settings.areas[0]
        self.source = self.settings.source
        self.assertEqual(len(self.parts()), count)
        self.panel()
        tool._show_strays()
        self.assertFalse(any(o.hide_get() for o in self.parts()))
        self.assertEqual(tool.out_of_date(self.zone), ["Scale"])
        bpy.ops.ed.redo()
        self.settings = bpy.context.scene.ziggys_kitchen.fondant
        self.zone, self.source = self.settings.areas[0], self.settings.source
        self.assertEqual((len(self.parts()), tool.out_of_date(self.zone)), (after, []))

    def test_parts_changed_while_the_preview_is_on(self):
        """Nothing watches the placed parts, so placing looks at them once more."""
        first = self.commit()
        self.plan()
        self.assertEqual(tool.questions(tool._preview), [])
        bpy.data.objects.remove(first[3])
        self.assertEqual(len(self.commit()), len(first) - 1)       # (left open unless told otherwise)
        self.assertEqual(len(self.found().deleted), 1)

    def test_save_and_reopen(self):
        count = len(self.commit())
        path = os.path.join(tempfile.mkdtemp(), "redo.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        zone = bpy.context.scene.ziggys_kitchen.fondant.areas[0]
        self.assertEqual((zone.placed_count, tool.out_of_date(zone)), (count, []))
        f = link.find(bpy.context.scene, zone, link.read(zone))
        self.assertEqual((len(f.here), len(f.deleted)), (count, 0))


class Hiding(Redo):
    def hidden(self):
        return [o for o in self.parts() if o.hide_get()]

    def test_the_preview_hides_what_it_replaces(self):
        first = self.commit()
        user = first[0]
        user.hide_set(True)                        # (hidden by the user: stays hidden)
        self.settings.scale = 0.7
        p = self.plan()
        self.assertEqual(len(p.gone), len(first))
        self.assertEqual(len(self.hidden()), len(first))
        tool.clear_report(bpy.context)
        self.assertEqual(self.hidden(), [user])

    def test_other_ways_out_show_them_again(self):
        self.commit()
        self.plan()
        self.settings.scale = 0.05                 # far too many parts: no plan
        tool.flush()
        self.assertTrue(tool._preview.error)
        self.assertEqual(self.hidden(), [])
        self.settings.scale = 1.0
        tool.flush()
        self.assertTrue(self.hidden())
        self.settings.target = bpy.data.objects["Hull"]
        tool.flush()
        self.assertEqual(self.hidden(), [])

    def test_no_file_is_saved_with_them_hidden(self):
        count = len(self.commit())
        self.plan()
        path = os.path.join(tempfile.mkdtemp(), "hidden.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
        self.assertEqual(len(self.hidden()), count)        # (still hidden here)
        bpy.ops.wm.open_mainfile(filepath=path)
        parts = [o for o in bpy.context.scene.objects if o.get("ObjectID") == "PANEL_A"]
        self.assertEqual((len(parts), [o for o in parts if o.hide_get()]), (count + 1, []))
        self.assertEqual(bpy.context.scene.ziggys_kitchen.fondant.areas[0].veiled, "")

    def test_the_pass_still_pushes_them(self):
        from ziggys_kitchen import the_pass
        self.commit()
        self.plan()
        self.assertTrue(self.hidden())
        self.assertEqual(the_pass.hidden_count(bpy.context), 0)
        tool.clear_report(bpy.context)
        self.assertEqual(link.veiled_now, set())

    def test_undo_into_a_preview(self):
        """The moment before an update has the old parts hidden; the panel shows them again."""
        self.commit()
        self.plan()
        veiled = self.zone.veiled
        tool.clear_report(bpy.context)
        for obj in self.parts():
            obj.hide_set(True)
        self.zone.veiled = veiled                  # (as Undo brings it back)
        self.panel()
        self.assertTrue(bpy.app.timers.is_registered(tool._show_strays))
        tool._show_strays()
        bpy.app.timers.unregister(tool._show_strays)
        self.assertEqual((self.hidden(), self.zone.veiled), ([], ""))


class Spots(Redo):
    def pick(self, *points, finish=True, **keys):
        """Redo Spot driven like the modal is."""
        cls = spot.ZK_OT_fondant_spot
        op = SimpleNamespace(report=lambda kind, text: self.messages.append(text), last=None)
        for name in ("_event", "_finish", "_end", "_cursor", "touch", "modal", "cancel"):
            setattr(op, name, getattr(cls, name).__get__(op))
        tool.clear_report(bpy.context)
        bpy.context.view_layer.update()
        op.picking = spot.start(bpy.context.scene)
        op.picking.region = self.region.as_pointer()
        self.op = op
        for point in points:
            self.click(point, **keys)
        if finish:
            with bpy.context.temp_override(area=self.area):
                self.event('RET')
        return op.picking

    def test_only_the_picked_parts_are_replaced(self):
        first = self.commit()
        before = {o.name: o.matrix_world.copy() for o in first}
        at = first[5].matrix_world.translation
        picking = self.pick((at.x, at.y, 2))
        self.assertEqual(picking.names, {first[5].name})
        p = tool._preview
        self.assertEqual((p.gone, len(p.anchors), p.missing), ((first[5].name,), 1, 0.0))
        self.assertEqual(tool.commit_label(bpy.context), "Replace Spot")
        self.assertIn(("label", "Spot: 1 part"), self.panel())
        self.assertEqual([o.name for o in self.parts() if o.hide_get()], [first[5].name])
        self.settings.scale = 0.4                  # the spot's own
        self.assertEqual(self.zone.scale, 1.0)
        tool.flush()
        self.assertGreater(len(tool._preview.anchors), 4)
        gone = first[5].name
        second = self.commit()
        self.assertNotIn(gone, [o.name for o in second if o.matrix_world == before[gone]])
        for obj in second:
            if obj.name in before and obj.name != gone:
                self.assertEqual(obj.matrix_world, before[obj.name])
        self.assertEqual(len(second), len(first) - 1 + sum(o.scale.x < 0.45 for o in second))
        self.assertLessEqual(self.open_top(), 0.001)
        self.assertEqual((self.settings.scale, tool.out_of_date(self.zone)), (1.0, []))

    def test_cancel_gives_the_panel_back(self):
        first = self.commit()
        self.pick(first[5].matrix_world.translation)
        self.settings.scale, self.settings.turn = 0.4, 0.3
        tool.flush()
        tool.clear_report(bpy.context)
        self.assertEqual((self.settings.scale, self.settings.turn), (1.0, 0.0))
        self.assertEqual(len(self.parts()), len(first))
        self.assertFalse(any(o.hide_get() for o in self.parts()))

    def test_a_change_meant_for_the_spot_only(self):
        """Changed first, then Redo Spot: the area goes back to what its other parts were placed with."""
        first = self.commit()
        self.settings.scale = 0.5
        self.assertEqual(tool.out_of_date(self.zone), ["Scale"])
        self.pick(first[5].matrix_world.translation)
        self.assertLessEqual(max(a.size for a in tool._preview.anchors), 1.02)
        self.commit()
        self.assertEqual((self.settings.scale, self.zone.scale, tool.out_of_date(self.zone)), (1.0, 1.0, []))
        self.assertEqual(self.settings.source, self.source)

    def test_a_later_update_asks_about_the_spot(self):
        first = self.commit()
        self.pick(first[5].matrix_world.translation)
        self.settings.scale = 0.5
        self.commit()
        self.settings.scale = 0.8
        p = self.plan()
        (text, name), = tool.questions(p)
        self.assertRegex(text, r"^Parts \d+ kept or redone before$")
        self.assertEqual(name, "redo_own")

    def test_an_open_place(self):
        first = self.commit()
        hole = first[7].matrix_world.translation.copy()
        bpy.data.objects.remove(first[7])
        self.assertGreater(self.open_top(), 0.01)
        picking = self.pick((hole.x, hole.y, 2))
        self.assertEqual((picking.names, len(picking.places)), (set(), 1))
        self.assertEqual(tool._preview.gone, ())
        self.assertEqual(tool.commit_label(bpy.context), "Replace Spot")
        self.commit()
        self.assertLessEqual(self.open_top(), 0.001)
        self.assertEqual(self.found().deleted, [])         # (its place is covered: nothing to ask)

    def test_remove_undo_and_cancel(self):
        first = self.commit()
        a, b = first[2].matrix_world.translation, first[9].matrix_world.translation
        picking = self.pick(a, b, finish=False)
        self.assertEqual(len(picking.names), 2)
        self.click(b, ctrl=True)
        self.assertEqual(picking.names, {first[2].name})
        self.event('BACK_SPACE')
        self.assertEqual(len(picking.names), 2)
        self.event('BACK_SPACE')
        self.assertEqual(picking.names, {first[2].name})
        self.assertEqual(self.event('ESC'), {'CANCELLED'})
        self.assertIsNone(spot._picking)
        self.assertIsNone(tool._preview)
        self.assertEqual(len(self.parts()), len(first))

    def test_drag_and_a_larger_brush(self):
        first = self.commit()
        picking = self.pick(finish=False)
        self.drag((-1.8, 0.1, 2), (1.8, 0.1, 2))
        self.assertGreaterEqual(len(picking.names), 4)
        self.assertEqual(len(picking.steps), 1)
        self.event('BACK_SPACE')
        self.settings.spot_brush = 400
        self.click((0, 0, 2))
        self.assertGreater(len(picking.names), 10)

    def test_a_moved_part_can_be_picked_where_it_is(self):
        first = self.commit()
        first[5].location.z += 0.4
        bpy.context.view_layer.update()
        picking = self.pick(finish=False)
        self.click(first[5].matrix_world.translation + Vector((0, 0, 0.1)))
        self.assertIn(first[5].name, picking.names)

    def test_nothing_to_pick_says_so(self):
        self.commit()
        picking = self.pick(finish=False)
        self.click((2.6, 2.3, 2))
        self.assertEqual((picking.alarm, picking.names), ("Pick on the area's parts", set()))
        self.assertEqual(self.event('RET'), {'CANCELLED'})

    def test_nothing_runs_after_it_ends_and_moves_are_free(self):
        self.commit()
        rays = spot._stats["rays"]
        self.pick(finish=False)
        for _k in range(20):
            self.event('MOUSEMOVE', 'NOTHING', at=(0.2, 0.2, 2))
        self.assertEqual(spot._stats["rays"], rays)
        self.event('ESC')
        self.assertIsNone(spot._picking)

    def test_choosing_another_area_ends_the_spot(self):
        first = self.commit()
        self.pick(first[5].matrix_world.translation)
        self.settings.target = bpy.data.objects["Hull"]
        tool.flush()
        self.assertIsNone(tool._preview.spot)
        self.assertEqual(self.zone.scale, 1.0)
        self.assertFalse(any(o.hide_get() for o in self.parts()))

    def test_the_other_side(self):
        self.settings.flip = True
        first = self.commit()
        self.look((0, 0, -20), (0, 0, 0))
        # (from below: the parts hang under the top, inside the hull)
        picking = self.pick(first[5].matrix_world.translation, finish=False)
        self.assertEqual(picking.names, {first[5].name})
        self.event('RET')
        self.assertEqual(len(tool._preview.anchors), 1)
        self.assertLess(tool._preview.anchors[0].normal[2], -0.99)


class Cost(Redo):
    def test_panel_and_buttons_never_search_the_scene(self):
        self.commit()
        self.settings.scale = 0.7
        searches = link._stats["searches"]
        for _k in range(10):
            self.panel()
            tool.ZK_GGT_fondant_flip.poll(bpy.context)
            tool.show_commit(bpy.context)
        self.assertEqual(link._stats["searches"], searches)

    def test_handlers_go_with_the_preview(self):
        lists = [bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.save_pre, bpy.app.handlers.save_post,
                 bpy.app.handlers.undo_post, bpy.app.handlers.load_pre]
        tool.clear_report(bpy.context)
        before = [len(h) for h in lists]
        self.plan()
        self.assertEqual([len(h) - n for h, n in zip(lists, before)], [1] * 5)
        tool.clear_report(bpy.context)
        self.assertEqual([len(h) for h in lists], before)

    def test_the_floating_button(self):
        self.commit()
        real = tool.core.is_open
        tool.core.is_open = lambda key: True
        try:
            self.assertFalse(tool.show_commit(bpy.context))
            self.settings.scale = 0.7
            self.assertTrue(tool.show_commit(bpy.context))
            alone = tool.commit_rect(bpy.context, self.region)
            self.plan()
            flip, commit = (f(bpy.context, self.region) for f in (tool.flip_rect, tool.commit_rect))
            self.assertEqual(alone, flip)
            self.assertGreaterEqual(commit[1], flip[1] + flip[3])
        finally:
            tool.core.is_open = real


class Solid(Base):
    def setUp(self):
        super().setUp()
        global G
        from ziggys_kitchen import fondant_solid as G

    def grid(self, n):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=n, ring_count=n // 2)
        return bpy.context.object.data

    def test_the_whole_part_is_drawn(self):
        mesh = self.grid(32)
        shape = G.shape_of(mesh, Matrix.Diagonal((1, 1, 2)))
        mesh.calc_loop_triangles()
        self.assertEqual(shape.triangles, len(mesh.loop_triangles))
        self.assertAlmostEqual(float(shape.corners[:, 2].max()), 2.0, places=5)
        self.assertTrue(np.allclose(np.linalg.norm(shape.normals, axis=1), 1, atol=1e-5))
        out = (shape.normals * shape.corners).sum(1)
        self.assertGreater(out.min(), 0)

    def test_too_much_to_draw_is_simplified(self):
        shape = G.shape_of(self.grid(128), np.eye(3))
        self.assertGreater(shape.triangles, 10_000)
        for count, copy in ((10, False), (3000, True)):
            drawing = G.Drawing(shape, np.repeat(np.eye(4)[None], count, 0), np.ones((count, 3)))
            self.assertEqual(drawing.simplified, copy)
            self.assertLessEqual(drawing.shape.triangles * count, G.MOST_TRIANGLES)
        self.assertGreater(drawing.shape.triangles, 200)
        self.assertTrue(np.allclose(np.ptp(drawing.shape.corners, 0), 2.0, atol=0.25))

    def test_neighbors_in_the_list_have_other_tones(self):
        tones = G.tones((0.5, 0.7, 0.7), 40)
        self.assertGreater(np.abs(np.diff(tones, axis=0)).max(1).min(), 0.02)

    def test_drawn_for_real(self):
        """One box in front of the view: its middle is lit, the corner of the picture stays empty."""
        import gpu
        try:
            gpu.init()
        except (AttributeError, SystemError) as error:
            self.skipTest(f"no graphics here: {error}")
        mesh = bpy.data.meshes.new("Box")
        V, T = box(1, 1, 1)
        mesh.from_pydata(V.tolist(), [], T.tolist())
        places = np.array([np.eye(4), Matrix.Translation((1.5, 0, 0))])
        drawing = G.Drawing(G.shape_of(mesh, np.eye(3)), places, np.array([(1, 0, 0), (0, 1, 0)], float))
        view = areas.camera((0, 0, 8), (0, 0, 0), 200, 200)
        off = gpu.types.GPUOffScreen(200, 200)
        with off.bind():
            gpu.state.active_framebuffer_get().clear(color=(0, 0, 0, 1), depth=1.0)
            with gpu.matrix.push_pop():
                gpu.matrix.load_matrix(view.view_matrix)
                gpu.matrix.load_projection_matrix(view.window_matrix)
                gpu.state.depth_test_set('LESS_EQUAL')
                self.assertTrue(drawing.draw(view))
            data = gpu.state.active_framebuffer_get().read_color(0, 0, 200, 200, 4, 0, 'UBYTE')
        data.dimensions = 200 * 200 * 4
        seen = np.array(data).reshape(200, 200, 4)[..., :3].astype(int)
        off.free()
        self.assertGreater(seen[100, 100, 0], 120)
        self.assertLess(seen[100, 100, 1], 60)
        self.assertTrue((seen[..., 1] > 120).any())
        self.assertEqual(seen[2, 2].tolist(), [0, 0, 0])
        self.assertFalse(G.broken())


del Base, Viewport, Redo

if __name__ == "__main__":
    unittest.main()
