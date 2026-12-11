"""Teleport Chain step 4: Draw Chain (multi-point runs, node at each bend, roll, Staggered default). Needs bpy;
ZK_ADDON = the add-on folder (named ziggys_kitchen)."""
import math
import os
import sys
import time
import types
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import cooking_twine as CT  # noqa: E402
    import test_twine_chain_1204 as T  # noqa: E402
except Exception:
    zk = None

if zk is None:
    raise unittest.SkipTest("add-on not importable")

SOCK = T.SOCK
UP = T.upright_m3()
PATH = [Vector((0, 0, 0)), Vector((40, 0, 0)), Vector((40, 30, 0)), Vector((60, 50, 6))]


def fake_tool():
    """The operator's own methods on a plain object (a bpy operator cannot be built by hand)."""
    ns = {}
    for cls in (CT._RunModal, CT.ZK_OT_twine_chain_draw):
        ns.update({k: v for k, v in vars(cls).items() if not k.startswith("__") and k not in ("bl_rna", "poll")
                   and (callable(v) or k.startswith("_h") or k == "area")})
    f = type("Fake", (), ns)()
    f.said = []
    f.report = lambda kind, msg: f.said.append(msg)
    return f


def event(kind, value='PRESS', **k):
    return types.SimpleNamespace(type=kind, value=value, alt=False, ctrl=k.get("ctrl", False))


def leg_of(point, path):
    def off(i):
        a, d = path[i], path[i + 1] - path[i]
        t = max(0.0, min(1.0, (point - a).dot(d) / d.length_squared))
        return (a + d * t - point).length
    return min(range(len(path) - 1), key=off), min(off(i) for i in range(len(path) - 1))


class AlignedPath(unittest.TestCase):
    def test_staggered_is_the_default(self):
        self.assertEqual(CT.ZK_PG_cooking_twine.__annotations__["tele_pattern"].keywords["default"], 'STAGGERED')

    def test_a_node_sits_on_each_bend_half_way_between_the_legs_and_legs_are_even(self):
        for pattern in ('ZIGZAG', 'STAGGERED'):
            for roll in (0.0, math.radians(30)):
                nodes = CT.plan_aligned_run(PATH, 9.5, (1, 1, 1), SOCK, pattern, roll)
                self.assertLessEqual(max(CT.cable_lengths(PATH[0], nodes, PATH[-1])), 9.5 + 1e-4)
                mids = [(n[2] + n[3]) / 2 for n in nodes]
                for k in (1, 2):
                    hit = [i for i, m in enumerate(mids) if (m - PATH[k]).length < 1e-4]
                    self.assertEqual(len(hit), 1, (k, pattern))
                    axis = ((PATH[k] - PATH[k - 1]).normalized() + (PATH[k + 1] - PATH[k]).normalized()).normalized()
                    self.assertLess((nodes[hit[0]][4].col[2] - axis).length, 1e-5)
                for m in mids:
                    self.assertLess(leg_of(m, PATH)[1], 1e-4)
                stops = [PATH[0]] + mids + [PATH[-1]]
                for k in range(3):
                    a, b = PATH[k], PATH[k + 1]
                    i, j = (min(range(len(stops)), key=lambda n: (stops[n] - p).length) for p in (a, b))
                    steps = [(q - p).length for p, q in zip(stops[i:j], stops[i + 1:j + 1])]
                    self.assertLess(max(steps) - min(steps), 1e-4, (k, steps))
                for n in nodes:
                    self.assertAlmostEqual(n[0].to_3x3().determinant(), 1.0, places=5)
                    self.assertLess((n[0] @ SOCK - n[2]).length, 1e-4)
                    self.assertLess((n[1] @ SOCK - n[3]).length, 1e-4)

    def test_roll_turns_the_sockets_about_the_line(self):
        ends = [Vector(), Vector((40, 0, 0))]
        flat = CT.plan_aligned_run(ends, 9.5, (1, 1, 1), SOCK, 'ZIGZAG', 0.0)
        up = CT.plan_aligned_run(ends, 9.5, (1, 1, 1), SOCK, 'ZIGZAG', math.pi / 2)
        a, b = flat[0][2] - flat[0][3], up[0][2] - up[0][3]
        self.assertAlmostEqual(a.z, 0.0, places=4)
        self.assertAlmostEqual(abs(b.z), a.length, places=4)

    def test_impossible_runs_are_refused(self):
        for path in ([Vector(), Vector((30, 0, 0)), Vector((0, 0, 0.01))],
                     [Vector(), Vector((3, 0, 0)), Vector((3, 30, 0))],
                     [Vector(), Vector((30, 0, 0)), Vector((30, 0, 0))]):
            with self.assertRaises(ValueError):
                CT.plan_aligned_run(path, 9.5, (1, 1, 1), SOCK, body=5.44)

    def test_a_long_run_plans_quickly(self):
        path = [Vector(), Vector((900, 0, 0)), Vector((900, 900, 0))]
        t = time.perf_counter()
        nodes = CT.plan_aligned_run(path, 9.5, (1, 1, 1), SOCK)
        CT.plan_upright_run(path, 9.5, UP, SOCK)
        self.assertGreater(len(nodes), 150)
        self.assertLess(time.perf_counter() - t, 0.5)


class UprightPath(unittest.TestCase):
    def test_bend_nodes_are_upright_on_the_point_and_cables_stay_in_the_limit(self):
        nodes = CT.plan_upright_run(PATH, 9.5, UP, SOCK)
        self.assertLessEqual(max(CT.cable_lengths(PATH[0], nodes, PATH[-1])), 9.5 + 1e-4)
        for k in (1, 2):
            hit = [n for n in nodes if ((n[2] + n[3]) / 2 - PATH[k]).length < 1e-4]
            self.assertEqual(len(hit), 1)
            self.assertLess((hit[0][0].to_3x3() @ Vector((0, 1, 0)) - Vector((0, 0, 1))).length, 1e-5)

    def test_two_points_are_exactly_the_straight_chain(self):
        a = CT.plan_upright_run([Vector(), Vector((40, 6, 0))], 9.5, UP, SOCK)
        b = CT.tele_chain_plan(Vector(), Vector((40, 6, 0)), 9.5, UP, SOCK)
        self.assertEqual([tuple(n[2]) for n in a], [tuple(n[2]) for n in b])


class Tool(T.Base):
    def setUp(self):
        super().setUp()
        self.a = T.portal(self.sc, "T0", (0, 0, 0))
        bpy.context.view_layer.update()
        self.f = fake_tool()
        self.assertTrue(self.f._setup(bpy.context))

    def add(self, point, name=None):
        self.f._add(bpy.context, Vector(point), name)

    def count(self, oid="U_PORTALLINE"):
        return len([o for o in self.sc.objects if o.get("ObjectID") == oid])

    def parts(self):
        return len([o for o in self.sc.objects if o.get("ObjectID") == "U_MINIPORTAL"])

    def ends_ok(self):
        bpy.context.view_layer.update()
        bpy.context.view_layer.update()
        for ln in T.teles(self.sc):
            ctrls = T.CR.line_controls(ln)
            for c in ctrls:
                dev = bpy.data.objects[c.get("snapped_to")]
                self.assertLess((c.matrix_world.translation - dev.matrix_world @ SOCK).length, 2e-3)
            self.assertLessEqual((ctrls[0].matrix_world.translation - ctrls[1].matrix_world.translation).length,
                                 self.s.segment_length + 2e-3)

    def test_nothing_is_made_before_enter_and_esc_leaves_nothing(self):
        before = len(self.sc.objects)
        self.add((0, 0, 0), "T0")
        self.add((40, 0, 0))
        self.add((40, 30, 0))
        self.assertTrue(self.f.plan["nodes"])
        self.assertEqual(len(self.sc.objects), before)
        self.assertEqual(self.f.modal(bpy.context, event('ESC')), {'CANCELLED'})
        self.assertEqual(len(self.sc.objects), before)

    def test_enter_builds_a_bent_run_with_a_new_end_facing_the_last_leg(self):
        for align in (False, True):
            for binding in ('BOUND', 'LIGHT'):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                self.setUp()
                self.s.tele_align, self.s.binding = align, binding
                self.add((0, 0, 0), "T0")
                self.add((40, 0, 0))
                self.add((40, 30, 0))
                n = len(self.f.plan["nodes"])
                self.assertEqual(self.f.modal(bpy.context, event('RET')), {'FINISHED'})
                self.assertEqual(self.parts(), 2 + 2 * n)
                self.assertEqual(self.count(), n + 1)
                end = bpy.data.objects["T0_END"]
                self.assertLess((end.matrix_world.translation - Vector((40, 30, 0))).length, 1e-4)
                self.assertLess((self.look(end) - Vector((0, -1, 0))).length, 1e-4)   # the last leg ran +Y
                self.assertLess((end.matrix_world.to_3x3() @ Vector((0, 1, 0)) - Vector((0, 0, 1))).length, 1e-4)
                self.ends_ok()

    def look(self, ob):
        """The level direction from a teleporter's origin to its socket."""
        out = ob.matrix_world @ SOCK - ob.matrix_world.translation
        return Vector((out.x, out.y, 0)).normalized()

    def test_a_straight_new_end_ignores_how_the_start_is_turned(self):
        self.add((0, 0, 0), "T0")
        self.add((0, 40, 0))
        self.assertEqual(self.f.modal(bpy.context, event('RET')), {'FINISHED'})
        end = bpy.data.objects["T0_END"]
        want = Vector((0, 40, 0)) - self.a.matrix_world @ SOCK
        self.assertLess((self.look(end) + Vector((want.x, want.y, 0)).normalized()).length, 1e-4)

    def test_last_heading_skips_a_vertical_leg(self):
        path = [Vector(), Vector((0, 5, 0)), Vector((0, 5, 9))]
        self.assertLess((CT.last_heading(path) - Vector((0, 1, 0))).length, 1e-6)

    def click(self, name, point=(0, 0, 0)):
        self.f._inside = lambda e: (800, 100)
        self.f._press_button = lambda c, xy: False
        self.f._target = lambda c, xy: (Vector(point), name)
        return self.f.modal(bpy.context, event('LEFTMOUSE'))

    def test_clicking_an_end_teleporter_builds_the_run(self):
        b = T.portal(self.sc, "T1", (30, 0, 0), (math.pi / 2, 0, math.pi))
        bpy.context.view_layer.update()
        self.f._setup(bpy.context)
        self.assertEqual(self.click("T0"), {'RUNNING_MODAL'})
        self.assertEqual(self.click(None, (15, 10, 0)), {'RUNNING_MODAL'})
        self.assertEqual(self.click("T1", b.location), {'FINISHED'})
        self.assertGreater(self.count(), 0)
        self.assertNotIn("T0_END", bpy.data.objects)
        self.ends_ok()

    def test_ghosts_are_every_teleporter_the_run_would_make(self):
        self.s.tele_align = True
        self.add((0, 20, 0))
        self.add((40, 20, 0))
        plan = self.f.plan
        mesh = bpy.data.meshes.new("tri")                      # the test teleporter's own mesh has no faces
        mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)], [], [(0, 1, 2), (0, 1, 3, 2)])
        ghosts = CT.ghost_matrices(plan)
        self.assertEqual(len(ghosts), 2 + 2 * len(plan["nodes"]))
        self.assertEqual(CT.ghost_matrices(None), [])
        pos, cols = CT.ghost_geometry(mesh, (0.1, 0.8, 0.4, 1.0))
        self.assertEqual((pos.shape, cols.shape), ((9, 3), (9, 4)))
        self.assertEqual(self.f.modal(bpy.context, event('RET')), {'FINISHED'})
        built = [o.matrix_world.translation for o in self.sc.objects if o.get("ObjectID") == "U_MINIPORTAL"]
        for m in ghosts:
            self.assertLess(min((m.translation - p).length for p in built), 1e-3)

    def test_reaching_for_the_roll_buttons_keeps_the_clicked_run(self):
        self.s.tele_align = True
        self.add((0, 0, 0), "T0")
        self.add((40, 0, 0))
        region = types.SimpleNamespace(type='WINDOW', width=1600, height=900)
        self.f.area = types.SimpleNamespace(regions=[region], tag_redraw=lambda: None)
        self.f.tentative = (Vector((60, 20, 0)), None)
        ui = max(bpy.context.preferences.system.ui_scale, 0.5)
        _k, x0, y0, x1, y1 = CT.chain_buttons(1600, 900, ui, 3)[1]
        self.f._move(bpy.context, ((x0 + x1) / 2, (y0 + y1) / 2))
        self.assertIsNone(self.f.tentative)
        self.assertLess((self.f.plan["path"][-1] - self.f.plan["p1"]).length, 1e-6)
        self.assertLess(abs(self.f.plan["p1"].y), 5.0)

    def test_a_free_start_gets_an_upright_teleporter_facing_the_run(self):
        self.add((0, 20, 0))
        self.add((30, 20, 0))
        self.assertEqual(self.f.modal(bpy.context, event('RET')), {'FINISHED'})
        start = bpy.data.objects["T0_START"]
        self.assertLess((start.matrix_world.translation - Vector((0, 20, 0))).length, 1e-4)
        out = start.matrix_world @ SOCK - start.matrix_world.translation
        self.assertGreater(Vector((out.x, out.y, 0)).normalized().x, 0.999)
        self.ends_ok()

    def test_an_existing_end_is_used_not_moved_and_closes_the_run(self):
        b = T.portal(self.sc, "T1", (30, 12, 0), (math.pi / 2, 0, math.pi))
        bpy.context.view_layer.update()
        self.f._setup(bpy.context)
        self.add((0, 0, 0), "T0")
        self.add(b.location, "T1")
        self.add((50, 0, 0))
        self.assertEqual(len(self.f.clicks), 2)
        self.assertEqual(self.f.modal(bpy.context, event('RET')), {'FINISHED'})
        self.assertNotIn("T0_END", bpy.data.objects)
        self.assertLess((b.matrix_world.translation - Vector((30, 12, 0))).length, 1e-5)
        self.ends_ok()
        again = fake_tool()                       # both sockets are full now
        again._setup(bpy.context)
        again._add(bpy.context, Vector(), "T0")
        self.assertEqual(again.clicks, [])

    def test_backspace_and_one_point_enter(self):
        self.add((0, 0, 0), "T0")
        self.assertEqual(self.f.modal(bpy.context, event('RET')), {'RUNNING_MODAL'})
        self.add((20, 0, 0))
        self.f.modal(bpy.context, event('BACK_SPACE'))
        self.assertEqual(len(self.f.clicks), 1)
        self.assertEqual(self.f.modal(bpy.context, event('Z', ctrl=True)), {'RUNNING_MODAL'})

    def test_roll_keys_and_heads_up_buttons(self):
        self.s.tele_align = True
        self.add((0, 0, 0), "T0")
        self.add((40, 0, 0))
        self.f.modal(bpy.context, event('RIGHT_BRACKET'))
        self.assertAlmostEqual(self.f.roll, CT.snap_step(bpy.context.scene), places=4)   # Blender's Rotation Increment
        region = types.SimpleNamespace(type='WINDOW', width=1600, height=900)
        self.f.area = types.SimpleNamespace(regions=[region], tag_redraw=lambda: None)
        ui = max(bpy.context.preferences.system.ui_scale, 0.5)
        boxes = {b[0]: b[1:] for b in CT.chain_buttons(1600, 900, ui, 3)}
        st = CT.snap_step(bpy.context.scene)
        for key, want in (("plus", 2 * st), ("level", 0), ("minus", -st)):
            x0, y0, x1, y1 = boxes[key]
            self.assertTrue(self.f._press_button(bpy.context, ((x0 + x1) / 2, (y0 + y1) / 2)))
            self.assertAlmostEqual(self.f.roll, want, places=4)
        self.assertFalse(self.f._press_button(bpy.context, (5, 5)))
        self.s.tele_align = False
        self.assertFalse(self.f._press_button(bpy.context, (800, boxes["plus"][1] + 1)))

    def test_no_teleporter_and_no_base_builder(self):
        bpy.data.objects.remove(self.a)
        f = fake_tool()
        self.assertFalse(f._setup(bpy.context))
        self.assertIn("Base Builder", f.said[0])

    def _with_builder(self):
        bpy.data.objects.remove(self.a)
        orig = CT.broom._from_builder
        CT.broom._from_builder = lambda context, pid: T.portal(self.sc, "NEW", (0, 0, 0))
        self.addCleanup(setattr, CT.broom, "_from_builder", orig)
        self.f = fake_tool()
        self.assertTrue(self.f._setup(bpy.context))

    def test_a_scene_with_no_teleporter_gets_both_ends_and_no_spare(self):
        self._with_builder()
        self.add((0, 0, 0))
        self.add((8, 0, 0))
        self.assertEqual(self.f.modal(bpy.context, event('RET')), {'FINISHED'})
        self.assertEqual(self.parts(), 2)
        self.assertNotIn("NEW", bpy.data.objects)
        self.ends_ok()

    def test_esc_removes_the_added_teleporter(self):
        self._with_builder()
        self.f.modal(bpy.context, event('ESC'))
        self.assertEqual(self.parts(), 0)

    def test_both_existing_ends_turn_in_place_to_face_the_line(self):
        b = T.portal(self.sc, "T1", (0, 30, 0), (math.pi / 2, 0, 0.7))
        bpy.context.view_layer.update()
        self.f._setup(bpy.context)
        self.add((0, 0, 0), "T0")
        self.add(b.location, "T1")
        self.assertEqual(self.f.modal(bpy.context, event('RET')), {'FINISHED'})
        bpy.context.view_layer.update()
        for ob, where, way in ((self.a, (0, 0, 0), (0, 1, 0)), (b, (0, 30, 0), (0, -1, 0))):
            self.assertLess((ob.matrix_world.translation - Vector(where)).length, 1e-5)
            h = ob.matrix_world.to_3x3() @ SOCK
            self.assertLess((Vector((h.x, h.y, 0)).normalized() - Vector(way)).length, 1e-5)
            self.assertLess((ob.matrix_world.to_3x3() @ Vector((0, 1, 0)) - Vector((0, 0, 1))).length, 1e-5)
        self.ends_ok()

    def test_node_teleporters_and_empties_are_in_the_zk_teleport_collection(self):
        self.add((0, 0, 0), "T0")
        self.add((40, 0, 0))
        self.assertEqual(self.f.modal(bpy.context, event('RET')), {'FINISHED'})
        nodes = [o for o in self.sc.objects if "_NODE" in o.name]
        self.assertGreaterEqual(len(nodes), 3)
        for o in nodes:
            self.assertEqual([c.name for c in o.users_collection], ["ZK Teleport"], o.name)

    def test_hover_is_throttled_and_never_scans_again(self):
        self.add((0, 0, 0), "T0")
        self.f._target = lambda context, xy: (Vector((xy[0], 0, 0)), None)
        CT._stats["scans"] = CT._stats["plans"] = 0
        before = len(self.sc.objects)
        for i in range(200):
            self.f._move(bpy.context, (10 + i * 5, 10))
        self.assertEqual(CT._stats["scans"], 0)
        self.assertLessEqual(CT._stats["plans"], 3)
        self.assertEqual(len(self.sc.objects), before)

    def test_a_click_on_screen_picks_the_teleporter_or_a_free_point(self):
        from bpy_extras import view3d_utils as V
        keep = (V.location_3d_to_region_2d, V.region_2d_to_origin_3d, V.region_2d_to_vector_3d)
        V.location_3d_to_region_2d = lambda r, rv, w: Vector((w[0] * 10, w[1] * 10))        # top view, 10 px per m
        V.region_2d_to_origin_3d = lambda r, rv, xy: Vector((xy[0] / 10, xy[1] / 10, 100))
        V.region_2d_to_vector_3d = lambda r, rv, xy: Vector((0, 0, -1))
        try:
            region = types.SimpleNamespace(type='WINDOW', width=1600, height=900)
            rv3d = types.SimpleNamespace(view_rotation=__import__("mathutils").Quaternion())
            space = types.SimpleNamespace(region_3d=rv3d)
            self.f.area = types.SimpleNamespace(regions=[region], spaces=types.SimpleNamespace(active=space))
            self.assertEqual(self.f._target(bpy.context, (3, 4))[1], "T0")
            point, name = self.f._target(bpy.context, (400, 300))
            self.assertIsNone(name)
            self.assertLess((point - Vector((40, 30, 0))).length, 1e-4)
        finally:
            V.location_3d_to_region_2d, V.region_2d_to_origin_3d, V.region_2d_to_vector_3d = keep

    def test_the_panel_offers_draw_chain_only_with_teleport_chain_on(self):
        def shown():
            ops = []

            class Layout:
                enabled = True

                def column(self, **k):
                    return self
                row = column

                def prop(self, *a, **k):
                    pass
                label = prop

                def operator(self, name, **k):
                    ops.append(name)
                    return type("Props", (), {})()               # Blender returns the operator's properties
            CT.draw(Layout(), bpy.context)
            return ops
        self.assertIn("view3d.zk_twine_chain_draw", shown())
        self.s.tele_chain = False
        self.assertNotIn("view3d.zk_twine_chain_draw", shown())



if __name__ == "__main__":
    unittest.main()
