"""Sous Chefs cockpit pilot (P2, 2026-12-01): empty at the first cockpit's origin parents the cockpit and the
seated figure; the figure sits at the game's seat point, follows the cockpit and never scales; the cockpit's
world matrix (what exporters read) and its Location / Rotation / Scale values are unchanged; nothing in the background."""
import math
import os
import random
import sys
import tempfile
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402
from mathutils import Euler, Matrix, Vector  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import sous_chefs as S  # noqa: E402
except Exception:
    zk = None


def _registrations():
    h = bpy.app.handlers
    names = ("depsgraph_update_post", "depsgraph_update_pre", "load_post", "load_pre", "save_pre", "undo_post",
             "redo_post", "frame_change_post")
    return {n: len(getattr(h, n)) for n in names}


def _maxdiff(a, b):
    return max(abs(a[i][j] - b[i][j]) for i in range(4) for j in range(4))


def _cockpit(oid, order, mw, name=None):
    me = bpy.data.meshes.new(oid)
    me.from_pydata([(-1, 0, -1), (1, 0, -1), (0, 1, 3)], [], [(0, 1, 2)])
    o = bpy.data.objects.new(name or oid, me)
    o["ObjectID"] = "^" + oid
    o["order"] = order
    bpy.context.scene.collection.objects.link(o)
    o.matrix_world = mw
    return o


def _expected(cockpit):
    """The seat point in world space and the cockpit's world rotation (what the figure must have)."""
    cw = cockpit.matrix_world
    return cw @ Vector(S.SEATS[S.cockpit_id(cockpit)]), cw.to_quaternion()


@unittest.skipIf(zk is None, "add-on not importable")
class Pilot(unittest.TestCase):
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
        self.ctx = bpy.context

    def _check(self, fig, cockpit, tol=2e-5):
        bpy.context.view_layer.update()
        loc, q = _expected(cockpit)
        m = fig.matrix_world
        self.assertLess((m.translation - loc).length, tol)
        self.assertLess(1 - abs(m.to_quaternion().dot(q)), 1e-6)
        for v in m.to_scale():
            self.assertAlmostEqual(v, 1.0, places=5)

    def test_no_background_cost(self):
        _cockpit("B_COK_A", 1, Matrix.Rotation(math.pi / 2, 4, 'X'))
        before = _registrations()
        S.seat_pilot(self.ctx, "GEK")
        self.assertEqual(before, _registrations())
        fig = [o for o in bpy.data.objects if S.PILOT_TAG in o][0]
        self.assertEqual(fig.animation_data, None)        # no drivers

    def test_first_cockpit_and_hierarchy(self):
        a = _cockpit("B_COK_A", 7, Matrix.Translation((5, 0, 0)) @ Matrix.Rotation(math.pi / 2, 4, 'X'))
        e = _cockpit("B_COK_E", 3, Matrix.Translation((-5, 2, 1)) @ Matrix.Rotation(math.pi / 2, 4, 'X'))
        fig = S.seat_pilot(self.ctx, "ANOMALY")
        rig = fig.parent
        self.assertIn(S.RIG_TAG, rig)
        self.assertEqual(rig.get(S.RIG_COCKPIT), e)
        self.assertEqual(e.parent, rig)
        self.assertIsNone(a.parent)
        self.assertEqual(self.ctx.scene.ziggys_kitchen.sous_chefs.pilot_rig, rig.name)
        # the empty sits at the cockpit's origin, Z up, Y the way the pilot faces (cockpit native +Z, the game's At)
        bpy.context.view_layer.update()
        self.assertLess((rig.matrix_world.translation - e.matrix_world.translation).length, 1e-6)
        self.assertLess((rig.matrix_world.col[2].xyz - Vector((0, 0, 1))).length, 1e-6)
        fwd = (e.matrix_world.to_3x3() @ Vector((0, 0, 1))).normalized()
        self.assertLess((rig.matrix_world.col[1].xyz.normalized() - fwd).length, 1e-6)
        self._check(fig, e)
        # only one pilot, and it moves when the first cockpit changes
        a["order"] = 1
        fig2 = S.seat_pilot(self.ctx, "ANOMALY")
        self.assertEqual(len([o for o in bpy.data.objects if S.PILOT_TAG in o]), 1)
        self.assertEqual(len([o for o in bpy.data.objects if S.RIG_TAG in o]), 1)
        self.assertEqual(len([o for o in bpy.data.objects if S.SEAT_TAG in o]), 1)
        self.assertIsNone(e.parent)
        self.assertEqual(a.parent, fig2.parent)
        self._check(fig2, a)

    def test_no_cockpit(self):
        with self.assertRaises(ValueError):
            S.seat_pilot(self.ctx, "GEK")

    def test_cockpit_world_and_values_unchanged(self):
        rng = random.Random(5)
        for trial in range(40):
            bpy.ops.wm.read_factory_settings(use_empty=True)
            s = rng.choice([0.25, 0.5, 1.0, 2.0, 3.7])
            mw = Matrix.LocRotScale(Vector([rng.uniform(-30, 30) for _ in range(3)]),
                                    Euler([rng.uniform(-3, 3) for _ in range(3)]), (s, s, s))
            kid = rng.choice(list(S.SEATS))
            c = _cockpit(kid, 0, mw)
            par = None
            if trial % 3 == 0:          # cockpit under a transformed parent with a parent inverse
                par = bpy.data.objects.new("par", None)
                bpy.context.scene.collection.objects.link(par)
                par.location = (5, -3, 2)
                par.rotation_euler = Euler([rng.uniform(-1, 1) for _ in range(3)])
                bpy.context.view_layer.update()
                c.parent = par
                c.matrix_parent_inverse = par.matrix_world.inverted()
            bpy.context.view_layer.update()
            w0 = c.matrix_world.copy()
            basis0 = c.matrix_basis.copy()
            pinv0 = c.matrix_parent_inverse.copy()
            fig = S.seat_pilot(self.ctx, rng.choice([r[0] for r in S.RACES]))
            bpy.context.view_layer.update()
            self.assertLess(_maxdiff(c.matrix_world, w0), 1e-4)
            self.assertLess(_maxdiff(c.matrix_basis, basis0), 1e-6)      # its own fields keep their values
            self.assertEqual(fig.parent.parent, par)
            self._check(fig, c)
            # scale / turn / move the empty: cockpit follows, pilot follows the seat at full size
            rig = fig.parent
            k = rng.choice([0.5, 2.0, 3.0])
            rig.scale = (k, k, k)
            rig.rotation_euler.z += 0.6
            rig.location.x += 4
            self._check(fig, c)
            self.assertAlmostEqual(c.matrix_world.to_scale()[0], s * k, places=4)
            # move and scale the cockpit alone: the pilot still sits on the seat
            c.location.y += 1.5
            c.scale = c.scale * 1.3
            self._check(fig, c)
            # remove: back under its own parent, world kept; with the empty untouched, exactly as before
            w1 = c.matrix_world.copy()
            self.assertTrue(S.remove_pilot(self.ctx.scene))
            bpy.context.view_layer.update()
            self.assertEqual(c.parent, par)
            self.assertLess(_maxdiff(c.matrix_world, w1), 1e-4)
            self.assertEqual([o for o in bpy.data.objects if S.PILOT_TAG in o or S.RIG_TAG in o or S.SEAT_TAG in o], [])
        # untouched empty -> exact restore of the cockpit's local values and parent inverse
        bpy.ops.wm.read_factory_settings(use_empty=True)
        c = _cockpit("B_COK_D", 0, Matrix.LocRotScale((1, 2, 3), Euler((1.5708, 0, 0.3)), (2, 2, 2)))
        bpy.context.view_layer.update()
        basis0, pinv0 = c.matrix_basis.copy(), c.matrix_parent_inverse.copy()
        S.seat_pilot(self.ctx, "KORVAX")
        S.remove_pilot(self.ctx.scene)
        self.assertLess(_maxdiff(c.matrix_basis, basis0), 1e-5)
        self.assertLess(_maxdiff(c.matrix_parent_inverse, pinv0), 1e-6)

    def test_deleting_the_empty_leaves_the_cockpit(self):
        c = _cockpit("B_COK_A", 0, Matrix.LocRotScale((5, 6, 7), Euler((math.pi / 2, 0, 0.4)), (2, 2, 2)))
        bpy.context.view_layer.update()
        w0 = c.matrix_world.copy()
        fig = S.seat_pilot(self.ctx, "GEK")
        rig = fig.parent
        for o in self.ctx.scene.objects:
            o.select_set(o is rig)
        self.ctx.view_layer.objects.active = rig
        bpy.ops.object.delete()
        self.assertNotIn(rig.name if False else "Pilot Rig - B_COK_A", bpy.data.objects)     # really gone
        bpy.context.view_layer.update()
        self.assertLess(_maxdiff(c.matrix_world, w0), 1e-5)
        # seating again clears the orphaned figure and seat marker
        S.seat_pilot(self.ctx, "GEK")
        self.assertEqual(len([o for o in bpy.data.objects if S.PILOT_TAG in o]), 1)
        self.assertEqual(len([o for o in bpy.data.objects if S.SEAT_TAG in o]), 1)

    def test_figure_mesh_root_on_seat(self):
        c = _cockpit("B_COK_D", 0, Matrix.Rotation(math.pi / 2, 4, 'X'))
        fig = S.seat_pilot(self.ctx, "ANOMALY")
        bpy.context.view_layer.update()
        base = S.shared_mesh("ANOMALY", S.SEATED)
        self.assertEqual(base.get("zk_source"), "data")
        # pilot mesh = base mesh turned into the cockpit's axes with the root on 0
        n = len(base.vertices)
        self.assertEqual(len(fig.data.vertices), n)            # the shared seated figure already carries the backpack (0.12.12)
        turn = S._pilot_turn(base, "ANOMALY")
        for i in range(0, n, max(1, n // 50)):
            self.assertLess((turn @ base.vertices[i].co - fig.data.vertices[i].co).length, 1e-5)
        # world: feet below the seat point by the root height, knees forward (toward the cockpit's native +Z)
        mw = fig.matrix_world
        zs = [(mw @ v.co).z for v in list(fig.data.vertices)[:n]]
        seat_world = c.matrix_world @ Vector(S.SEATS["B_COK_D"])
        self.assertAlmostEqual(min(zs), seat_world.z - S.ROOT_Z["ANOMALY"], places=3)
        fwd = (c.matrix_world.to_3x3() @ Vector((0, 0, 1))).normalized()
        knees = [mw @ v.co for v in list(fig.data.vertices)[:n] if abs((mw @ v.co).z - seat_world.z - 0.35) < 0.1]
        mean = sum((p - seat_world for p in knees), Vector()) / len(knees)
        self.assertGreater(mean.dot(fwd), 0.1)

    def test_swap_keeps_pilot_seated(self):
        _cockpit("B_COK_A", 0, Matrix.Rotation(math.pi / 2, 4, 'X'))
        fig = S.seat_pilot(self.ctx, "GEK")
        done = S.swap_references([fig], "VYKEEN", S.STANDING)    # the tray passes its pose
        self.assertEqual(done, [fig])
        self.assertEqual(fig[S.TAG], "VYKEEN_SEATED")
        self.assertEqual(fig.data.name, S.mesh_name("VYKEEN", S.SEATED) + " Pilot")
        self.assertIn(S.PILOT_TAG, fig)
        # Seat Again on the same cockpit changes the race in place
        fig2 = S.seat_pilot(self.ctx, "KORVAX")
        self.assertEqual(fig2, fig)
        self.assertEqual(fig[S.TAG], "KORVAX_SEATED")

    def test_tags_and_export(self):
        c = _cockpit("B_COK_C3", 0, Matrix.Rotation(math.pi / 2, 4, 'X'))
        S.seat_pilot(self.ctx, "TRAVELLER")
        parts = [o for o in self.ctx.scene.objects if "ObjectID" in o]
        self.assertEqual(parts, [c])
        for o in self.ctx.scene.objects:
            if o is c:
                continue
            self.assertTrue(o.get("excluded_from_nms_export"))
            self.assertTrue(o.get("reference_only"))
            self.assertTrue(o.hide_render)

    def test_non_uniform_refused(self):
        _cockpit("B_COK_A", 0, Matrix.Diagonal((1, 2, 1, 1)))
        with self.assertRaises(ValueError):
            S.seat_pilot(self.ctx, "GEK")

    def test_operators_and_save_reload(self):
        c = _cockpit("B_COK_E", 0, Matrix.LocRotScale((3, 4, 5), Euler((math.pi / 2, 0, 1.0)), (1.5, 1.5, 1.5)))
        self.ctx.scene.ziggys_kitchen.sous_chefs.race = 'AUTOPHAGE'
        self.assertEqual(bpy.ops.object.zk_chefs_pilot(), {'FINISHED'})
        bpy.context.view_layer.update()
        fig = [o for o in bpy.data.objects if S.PILOT_TAG in o][0]
        m0 = fig.matrix_world.copy()
        cw0 = c.matrix_world.copy()
        path = os.path.join(tempfile.mkdtemp(), "pilot.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        bpy.context.view_layer.update()
        fig = [o for o in bpy.data.objects if S.PILOT_TAG in o][0]
        c = [o for o in bpy.data.objects if "ObjectID" in o][0]
        self.assertLess(_maxdiff(fig.matrix_world, m0), 1e-5)
        self.assertLess(_maxdiff(c.matrix_world, cw0), 1e-5)
        self.assertIsNotNone(S.pilot_rig(bpy.context.scene))
        self.assertEqual(bpy.ops.object.zk_chefs_pilot_remove(), {'FINISHED'})
        self.assertEqual(bpy.ops.object.zk_chefs_pilot_remove(), {'CANCELLED'})


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=2)
