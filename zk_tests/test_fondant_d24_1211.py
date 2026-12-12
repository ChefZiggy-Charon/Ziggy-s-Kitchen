"""Fondant D2-4 (2026-12-11, the user's pass on test build 2):
(A) crash: the temporary Smart UV Project unwrap ran from the replan timer, and a depsgraph handler
    that ran an operator inside it crashed Blender 5.3.1. The unwrap now runs only from a click
    (Preview Coverage / Unwrap Target / Place Parts); the replan timer reuses the cached unwrap
    (keyed by the local mesh, so moving the target needs none) or asks for a click.
    The crash itself does not happen headless (tried: an operator inside a depsgraph handler during
    the unwrap only recurses), so these tests check the paths, not the crash; the user checks it.
(B) the suggested Scale is checked by replanning at it (the one-shot estimate left floaters on the
    Serpentine Tube); one trial plan per timer tick, at most SCALE_TRIES.
(C) Flat Panel is no longer in the panel (user): flat targets plan as before from their UV map.

Needs bpy. Run in the container with ZK_ADDON pointing at a copy in a folder named ziggys_kitchen."""
import os
import sys
import unittest
from pathlib import Path

ADDON = os.environ.get("ZK_ADDON") or str(Path(__file__).absolute().parents[1] / "ziggys_kitchen")

try:
    import bpy
except ImportError:
    bpy = None


class Layout:
    def __init__(self, log=None):
        self.log = [] if log is None else log
        self.alert = False

    def row(self, **_kw):
        return Layout(self.log)

    def prop(self, _data, name, **_kw):
        self.log.append(("prop", name))

    def label(self, text="", **_kw):
        self.log.append(("label", text))

    def operator(self, idname, text="", **_kw):
        self.log.append(("operator", idname, text))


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

    def no_uv_tube(self):
        bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=2.0, depth=4.0, end_fill_type='NOTHING')
        tube = bpy.context.object
        while tube.data.uv_layers:
            tube.data.uv_layers.remove(tube.data.uv_layers[0])
        tube.data.update()
        return tube

    def panel_log(self):
        layout = Layout()
        tool.draw(layout, bpy.context)
        return layout.log


class UnwrapOnlyOnClick(Base):
    def test_replan_after_an_edit_asks_for_a_click(self):
        tube = self.no_uv_tube()
        s = self.settings
        s.target, s.source = tube, self.part()
        self.assertFalse(self.preview().error)
        unwraps = ZU._stats["unwraps"]
        tube.data.vertices[0].co.z += 0.3                    # the user edits the target
        tube.data.update()
        bpy.context.view_layer.update()                      # (the timer runs after evaluation)
        s.overlap += 1                                       # (a replan by the timer)
        tool.flush()
        p = tool._preview
        self.assertEqual(ZU._stats["unwraps"], unwraps)      # the timer path never unwraps
        self.assertTrue(p.needs_unwrap)
        self.assertEqual(p.error, ZU.NEEDS_UNWRAP)
        self.assertEqual(p.anchors, ())
        self.assertIn(("operator", "zk.fondant_preview", "Unwrap Target"), self.panel_log())
        p = self.preview()                                   # the click
        self.assertEqual(ZU._stats["unwraps"], unwraps + 1)
        self.assertFalse(p.error)
        self.assertFalse(p.needs_unwrap)
        self.assertIn(ZU.UNWRAPPED, p.warnings)

    def test_replan_function_never_unwraps(self):
        s = self.settings
        s.target, s.source = self.no_uv_tube(), self.part()
        self.preview()
        ZU.clear_cache()
        unwraps = ZU._stats["unwraps"]
        tool._replan()
        self.assertEqual(ZU._stats["unwraps"], unwraps)
        self.assertTrue(tool._preview.needs_unwrap)

    def test_moving_the_target_reuses_the_unwrap(self):
        tube = self.no_uv_tube()
        s = self.settings
        s.target, s.source = tube, self.part()
        before = [tuple(a.position) for a in self.preview().anchors]
        unwraps = ZU._stats["unwraps"]
        tube.location.x += 5.0
        bpy.context.view_layer.update()
        s.overlap = s.overlap                                # replan
        tool.flush()
        p = tool._preview
        self.assertEqual(ZU._stats["unwraps"], unwraps)
        self.assertFalse(p.error)
        after = [tuple(a.position) for a in p.anchors]
        self.assertEqual(len(after), len(before))
        for (x0, y0, z0), (x1, y1, z1) in zip(before, after):
            self.assertAlmostEqual(x1 - x0, 5.0, places=4)
            self.assertAlmostEqual(y1, y0, places=4)
            self.assertAlmostEqual(z1, z0, places=4)

    def test_place_parts_may_unwrap(self):
        tube = self.no_uv_tube()
        s = self.settings
        s.target, s.source = tube, self.part()
        self.preview()
        ZU.clear_cache()
        s.overlap += 1                                       # a replan is pending
        unwraps = ZU._stats["unwraps"]
        tool.flush(may_unwrap=True)                          # what Place Parts runs first
        self.assertEqual(ZU._stats["unwraps"], unwraps + 1)
        self.assertFalse(tool._preview.error)
        with bpy.context.temp_override(area=self.area):
            self.assertEqual(bpy.ops.zk.fondant_commit('EXEC_DEFAULT'), {'FINISHED'})

    def test_target_with_a_uv_map_never_unwraps(self):
        bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=2.0, depth=4.0, end_fill_type='NOTHING')
        s = self.settings
        s.target, s.source = bpy.context.object, self.part()
        unwraps = ZU._stats["unwraps"]
        self.preview()
        s.overlap += 1
        tool.flush()
        self.assertEqual(ZU._stats["unwraps"], unwraps)
        self.assertFalse(tool._preview.needs_unwrap)


class CheckedScale(Base):
    def tight_tube(self):
        bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=1.0, depth=3.0, end_fill_type='NOTHING')
        s = self.settings
        s.target, s.source, s.arrangement = bpy.context.object, self.part(), "GRID"
        return self.preview()

    def test_checked_scale_has_no_curve_floaters(self):
        p = self.tight_tube()
        self.assertGreater(p.info["float_curved"], 0)
        self.assertIsNone(p.scale_hint[1])                   # checking
        self.assertIn("Checking a Scale that keeps the parts on the curve...",
                      [text for text, _alert in tool.float_sink_lines(p)])
        tool.finish_scale_check()
        scale, checked, left = p.scale_hint
        self.assertIs(checked, True)
        self.assertEqual(left, 0)
        self.assertAlmostEqual(scale * 100, round(scale * 100))   # whole hundredths: shown = checked
        self.assertLess(scale, 1.0)
        self.assertIn(f"Scale {scale:.2f}: no part floats or sinks (checked)",
                      [text for text, _alert in tool.float_sink_lines(p)])
        self.settings.scale = scale
        tool.flush()
        info = tool._preview.info
        self.assertEqual(info["float_count"] + info["sink_count"], 0)   # D2-5: none at all
        self.assertIsNone(tool._preview.scale_hint)

    def test_at_most_scale_tries_plans_and_samples_kept(self):
        p = self.tight_tube()
        samples = ZU._cache["samples"]
        checks = tool._stats["scale_checks"]
        tool.finish_scale_check()
        self.assertLessEqual(tool._stats["scale_checks"] - checks, tool.SCALE_TRIES)
        self.assertIs(ZU._cache["samples"], samples)        # the user's replan keeps its samples
        self.assertIsNotNone(p.scale_hint[1])

    def test_replan_and_clear_cancel_the_check(self):
        self.tight_tube()
        self.assertTrue(tool._scale_search)
        self.assertTrue(bpy.app.timers.is_registered(tool._scale_step))
        self.settings.overlap += 1
        tool.flush()                                         # a new plan starts its own check
        self.assertEqual(tool._scale_search["tries"], 0)
        tool.clear_report()
        self.assertFalse(tool._scale_search)
        self.assertFalse(bpy.app.timers.is_registered(tool._scale_step))

    def test_no_check_without_curve_floaters(self):
        bpy.ops.mesh.primitive_plane_add(size=6)
        s = self.settings
        s.target, s.source = bpy.context.object, self.part()
        checks = tool._stats["scale_checks"]
        p = self.preview()
        self.assertIsNone(p.scale_hint)
        self.assertFalse(tool._scale_search)
        self.assertFalse(bpy.app.timers.is_registered(tool._scale_step))
        self.assertEqual(tool._stats["scale_checks"], checks)

    def test_part_limit_is_reported(self):
        p = self.tight_tube()
        original = ZU.plan_mesh

        def too_many(*_args, **_kw):
            raise ValueError("Surface too large for this part size: raise Scale or cover a smaller patch")
        ZU.plan_mesh = too_many
        try:
            tool.finish_scale_check()
        finally:
            ZU.plan_mesh = original
        scale, checked, _left = p.scale_hint
        self.assertEqual(checked, "limit")
        self.assertIn(f"Checked down to Scale {scale:.2f}: smaller needs more parts than Fondant can plan",
                      [text for text, _alert in tool.float_sink_lines(p)])


class NoFlatPanel(Base):
    def test_flat_targets_plan_as_before(self):
        """Measured before removing Flat Panel (2026-12-11): the UV planner matched the flat-panel
        planner on 6 x 4 m and 7.3 x 5.1 m panels and an R10 m bend, with and without a UV map,
        with 1 m and 0.8 m parts, in every arrangement."""
        for size, expected in ((1.0, 24), (0.8, 40)):
            for uv in (True, False):
                with self.subTest(size=size, uv=uv):
                    bpy.ops.mesh.primitive_grid_add(x_subdivisions=24, y_subdivisions=24, size=1)
                    grid = bpy.context.object
                    for v in grid.data.vertices:
                        v.co = (v.co.x * 6, v.co.y * 4, 0)
                    if not uv:
                        grid.data.uv_layers.remove(grid.data.uv_layers[0])
                    grid.data.update()
                    s = self.settings
                    s.target, s.source = grid, self.part(size)
                    p = self.preview()
                    self.assertFalse(p.error)
                    self.assertEqual(len(p.anchors), expected)
                    self.assertEqual(p.missing, 0.0)
                    tool.clear_report()

    def test_panel_has_no_plan_from(self):
        self.assertNotIn(("prop", "plan_from"), self.panel_log())


if __name__ == "__main__":
    unittest.main()
