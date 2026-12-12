"""Fondant D2-3 fixes (2026-12-11): (A) the open-tube floater: rim parts tilted by area-weighted
vertex normals, float / sink measured on the surface, the report blames the curve only where the
curve is the cause; (B) Fill Poles (user decision 2026-12-11); (C) a target with no UV map is
planned from a temporary Smart UV Project unwrap (user decision 2026-12-11).

Needs bpy (Blender's own cylinders / UV spheres and operators). Run in the container with ZK_ADDON
pointing at a copy in a folder named ziggys_kitchen. The Task A tests fail on the D2-2 build."""
import os
import sys
import unittest
from math import atan2, degrees, pi
from pathlib import Path

import numpy as np

ADDON = os.environ.get("ZK_ADDON") or str(Path(__file__).absolute().parents[1] / "ziggys_kitchen")

try:
    import bpy
    import bmesh
except ImportError:
    bpy = None


def gap_fraction(gap_fill):
    return 0.0 if gap_fill >= 100 else 0.5 * 0.02 ** (gap_fill / 100.0)


class Layout:
    """Records what fondant_preview.draw puts in the panel (panel layout does not run headless)."""

    def __init__(self, log=None):
        self.log = [] if log is None else log
        self.alert = False

    def row(self, **_kw):
        return Layout(self.log)

    def prop(self, _data, name, **_kw):
        self.log.append(("prop", name))

    def label(self, text="", **_kw):
        self.log.append(("label", text))

    def operator(self, idname, **_kw):
        self.log.append(("operator", idname))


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

    def open_tube(self, radius, depth, unwrap=None):
        """Blender's own cylinder (32 sides, one row of quads) with its caps deleted, as the user
        made it: its default UVs, or a cylinder projection."""
        bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=radius, depth=depth, location=(0, 0, 0))
        tube = bpy.context.object
        mesh = bmesh.new()
        mesh.from_mesh(tube.data)
        bmesh.ops.delete(mesh, geom=[f for f in mesh.faces if len(f.verts) > 4], context='FACES_ONLY')
        mesh.to_mesh(tube.data)
        mesh.free()
        if unwrap == "cylinder":
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.uv.cylinder_project(direction='ALIGN_TO_OBJECT', scale_to_bounds=True)
            bpy.ops.object.mode_set(mode='OBJECT')
        return tube

    def dome(self, radius=3.0, segments=32, rings=16):
        """Blender's UV sphere (lat-long UV map), lower half removed."""
        bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=rings, radius=radius)
        dome = bpy.context.object
        mesh = bmesh.new()
        mesh.from_mesh(dome.data)
        bmesh.ops.delete(mesh, geom=[f for f in mesh.faces if f.calc_center_median().z < -1e-6],
                         context='FACES')
        mesh.to_mesh(dome.data)
        mesh.free()
        return dome


class TubeFloater(Base):
    """User, 2026-12-11: open tube (caps deleted), BUILDLIGHTTABLE (0.8 m footprint), Grid, Gap Fill
    25%: two pink parts at the open rims; Scale 0.95 / 0.9 left one. On a uniform tube every part
    sits on the same curve and a smaller part floats less against its tolerance."""

    def sweep(self, tube):
        s = self.settings
        s.target, s.source, s.arrangement, s.gap_fill = tube, self.part(0.8), "GRID", 25
        s.axis = "-Y"
        p = self.preview()
        results = []
        for scale in (1.0, 0.99, 0.95, 0.9):
            s.scale = scale
            tool.flush()
            p = tool._preview
            self.assertFalse(p.error)
            self.assertEqual(len(p.info["loops"]), 1)
            results.append((scale, p.info, float(p.info["tolerance"]), tool._preview))
        return results

    def test_smaller_scale_leaves_no_rim_floater(self):
        for unwrap in (None, "cylinder"):
            with self.subTest(unwrap=unwrap):
                for obj in list(bpy.data.objects):
                    bpy.data.objects.remove(obj)
                tube = self.open_tube(1.5, 2.0, unwrap)
                steps = self.sweep(tube)
                # D2-2: 3 parts at the bottom rim still pink at Scale 0.9 (1.03 x tolerance)
                self.assertEqual([info["float_count"] for _s, info, _t, _p in steps], [0, 0, 0, 0])
                ZU.clear_cache()
                worst = []                                   # float against tolerance falls with Scale
                for scale in (1.0, 0.99, 0.95, 0.9):
                    result = ZU.plan_mesh(tube, bpy.context.evaluated_depsgraph_get(), 0.8 * scale,
                                          0.8 * scale, arrangement="GRID", min_gain_fraction=gap_fraction(25))
                    worst.append(result.standoff[:, 0].max() / result.info["tolerance"])
                self.assertTrue(all(a > b for a, b in zip(worst, worst[1:])), worst)

    def test_rim_parts_face_the_axis(self):
        tube = self.open_tube(1.5, 2.0)
        s = self.settings
        s.target, s.source, s.arrangement = tube, self.part(0.8), "GRID"
        p = self.preview()
        tilts = []
        for anchor in p.anchors:
            x, y, _z = anchor.position
            nx, ny, nz = anchor.normal
            tilts.append(degrees(abs(atan2(x * ny - y * nx, x * nx + y * ny))) + degrees(abs(nz)))
        # D2-2: area-weighted vertex normals tilted every rim row by 1.25 degrees
        self.assertLess(max(tilts), 0.05)

    def test_standoff_is_the_true_offset(self):
        """Measured float against the exact offset of the 32-sided cross-section under each part."""
        tube = self.open_tube(1.25, 2.0)
        angle = np.linspace(0, 2 * pi, 33)
        corners = np.stack([1.25 * np.cos(angle), 1.25 * np.sin(angle)], 1)
        dense = np.concatenate([np.linspace(corners[i], corners[i + 1], 400, endpoint=False)
                                for i in range(32)])
        for scale in (1.0, 0.9):
            width = 0.8 * scale
            result = ZU.plan_mesh(tube, bpy.context.evaluated_depsgraph_get(), width, width,
                                  arrangement="GRID", min_gain_fraction=gap_fraction(25))
            for anchor, value in zip(result.anchors, result.standoff[:, 0]):
                n = np.array(anchor.normal[:2])
                t = np.array((-n[1], n[0]))
                rel = dense - np.array(anchor.position[:2])
                along, d = rel @ t, rel @ n
                true = -d[(np.abs(along) <= width / 2) & (d > -0.5)].min()
                # D2-2: up to 14% high (samples scaled out to the outline as if the offset grew squared)
                self.assertAlmostEqual(value / true, 1.0, delta=0.05)

    def test_why_names_the_curve_on_a_tight_tube(self):
        tube = self.open_tube(1.0, 2.0)
        s = self.settings
        s.target, s.source, s.arrangement = tube, self.part(0.8), "GRID"
        p = self.preview()
        self.assertEqual(p.info["float_count"], len(p.anchors))
        self.assertEqual(p.info["float_curved"], len(p.anchors))
        tool.finish_scale_check()                            # D2-4: the Scale line is checked first
        text = [line for line, _alert in tool.float_sink_lines(p)]
        self.assertIn("Why: the curve is too tight for the part (convex)", text)
        self.assertFalse(any("not the curve" in line for line in text))
        self.assertTrue(any(line.startswith("Scale ") for line in text))

    def test_why_does_not_blame_the_curve_for_a_tilted_part(self):
        """A part tilted against a flat surface floats on one side: not the curve, and a smaller
        Scale is no cure (no suggested Scale)."""
        mesh = bpy.data.meshes.new("Flat")
        mesh.from_pydata([(0, 0, 0), (6, 0, 0), (6, 4, 0), (0, 4, 0)], [], [(0, 1, 2, 3)])
        mesh.uv_layers.new(name="UVMap")
        flat = bpy.data.objects.new("Flat", mesh)
        bpy.context.scene.collection.objects.link(flat)
        original = ZU._vertex_normals

        def tilted(*args):
            normals = original(*args)
            normals[:] = (0.0, np.sin(0.2), np.cos(0.2))           # 11.5 degrees off the surface
            return normals
        ZU._vertex_normals = tilted
        try:
            s = self.settings
            s.target, s.source, s.arrangement = flat, self.part(1.0), "GRID"
            p = self.preview()
        finally:
            ZU._vertex_normals = original
        self.assertGreater(p.info["float_count"] + p.info["sink_count"], 0)
        self.assertEqual(p.info["float_curved"] + p.info["sink_curved"], 0)
        text = [line for line, _alert in tool.float_sink_lines(p)]
        self.assertFalse(any("curve is too tight" in line or "curves up into" in line for line in text))
        self.assertTrue(any(line.startswith("Why: tilted on uneven surface") for line in text))
        self.assertFalse(any(line.startswith("Scale ") for line in text))


class FillPoles(Base):
    def test_off_by_default(self):
        self.assertFalse(self.settings.fill_poles)
        self.assertFalse(type(self.settings).bl_rna.properties["fill_poles"].default)

    def test_pole_open_without_and_covered_with(self):
        s = self.settings
        s.target, s.source, s.arrangement = self.dome(), self.part(1.0), "GRID"
        p = self.preview()

        def pole_gap(preview):
            return sum(cell[2] > 2.5 for cell in preview.gaps[::6])

        self.assertGreater(pole_gap(p), 100)                 # the cap round the pole is open
        self.assertGreater(p.missing, 0.03)
        self.assertEqual(tool.pole_line(p), "")
        before = len(p.anchors)
        s.fill_poles = True
        tool.flush()
        p = tool._preview
        self.assertEqual(pole_gap(p), 0)
        self.assertLess(p.missing, 0.001)
        self.assertGreater(p.info["pole_parts"], 0)
        self.assertEqual(len(p.anchors), before + p.info["pole_parts"])
        self.assertEqual(len(p.info["floating"]), len(p.anchors))
        self.assertEqual(tool.pole_line(p), f"{p.info['pole_parts']} of them fill 1 pole cap (Fill Poles)")
        drawn = sum(len(lines) for lines in (p.lines, p.lines_float, p.lines_sink))
        self.assertEqual(drawn, len(p.anchors) * 24)         # a cube's 12 edges per part
        layout = Layout()
        tool.draw(layout, bpy.context)
        self.assertEqual([text for kind, text in layout.log].count(tool.pole_line(p)), 1)

    def test_checkbox_shown_and_plan_from_gone(self):
        """D2-4 (user, 2026-12-11): no Plan from choice in the panel; Fill Poles always shown."""
        for plan_from in ("UV", "FLAT"):
            self.settings.plan_from = plan_from
            layout = Layout()
            tool.draw(layout, bpy.context)
            self.assertIn(("prop", "fill_poles"), layout.log)
            self.assertNotIn(("prop", "plan_from"), layout.log)

    def test_too_curved_cap_is_reported(self):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=4, radius=1.0)
        s = self.settings
        s.target, s.source, s.arrangement, s.fill_poles = bpy.context.object, self.part(1.2), "GRID", True
        p = self.preview()
        self.assertFalse(p.error)
        self.assertIn(ZU.POLE_REFUSED, p.warnings)
        self.assertEqual(tool.pole_line(p), "")              # the warning says it, once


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
        self.assertTrue(p.info["unwrapped"])
        self.assertGreater(len(p.anchors), 0)
        self.assertLess(p.missing, 0.01)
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
        for name, value in (("overlap", 20), ("rotation", pi / 2), ("scale", 0.9), ("arrangement", "GRID"),
                            ("gap_fill", 80)):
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
        from ziggys_kitchen.fondant import whole_count
        self.assertEqual(whole_count(2.0000001, 1.0, 0.0), 2)
        mesh = bpy.data.meshes.new("Panel")
        mesh.from_pydata([(0, 0, 0), (3, 0, 0), (3, 2, 0), (0, 2, 0)], [], [(0, 1, 2, 3)])
        obj = bpy.data.objects.new("Panel", mesh)
        bpy.context.scene.collection.objects.link(obj)
        s = self.settings
        s.target, s.source, s.overlap, s.arrangement = obj, self.part(), 0, "GRID"
        p = self.preview()
        self.assertTrue(p.info["unwrapped"])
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
