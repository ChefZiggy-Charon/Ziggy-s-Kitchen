"""2026-11-29 user round 2 (on 0.12.1, held for 0.12.2):
- Sieve: Max Piece shows one decimal (no LENGTH unit: Blender shows unit values
  as significant digits, so 9.5 read "10 m"); files saved at the old 10 m
  default move to 9.5 m once; Clear / Solo switching / Build delete collision in
  one batch (one by one was quadratic and left the meshes behind).
- Kitchen Window: the panel's ship line is worked out in one numpy pass, at
  most every 0.5 s (the slow panel left a gap when Solo Mode switched to it).
- core: a one-redraw empty panel makes Blender line the panels up after a Solo
  collapse.
Needs bpy. ZK_ADDON=<folder named ziggys_kitchen> tests another copy."""
import importlib
import os
import random
import sys
import time
import unittest
from pathlib import Path

try:
    import bpy  # noqa: F401
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy==5.3.*)")
class Round2_1129(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.sieve = sys.modules[f"{ADDON.name}.sieve"]
        cls.kw = sys.modules[f"{ADDON.name}.kitchen_window"]
        cls.core = sys.modules[f"{ADDON.name}.core"]

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def setUp(self):
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        self.scene = bpy.context.scene

    # --- Sieve ---------------------------------------------------------------------------
    def test_max_piece_one_decimal(self):
        rna = self.sieve.ZK_PG_sieve.bl_rna.properties["split_max"]
        self.assertEqual(rna.unit, 'NONE')                 # plain number: precision 1 = one decimal always
        self.assertEqual(rna.precision, 1)
        self.assertIn("(m)", rna.name)
        self.assertAlmostEqual(rna.default, 9.5)

    def test_old_default_moves_once(self):
        s = self.scene.ziggys_kitchen.sieve
        s["split_max"] = 10.0                              # a file saved with 0.12.0's default
        s["split_checked"] = False
        self.sieve.max_piece_once()
        self.assertAlmostEqual(s.split_max, 9.5)
        s.split_max = 10.0                                 # the user's own choice afterwards: kept
        self.sieve.max_piece_once()
        self.assertAlmostEqual(s.split_max, 10.0)
        s["split_max"] = 7.0
        s["split_checked"] = False
        self.sieve.max_piece_once()                        # any other value: kept
        self.assertAlmostEqual(s.split_max, 7.0)
        s.split_max = 9.5

    def _collision_like(self, n):
        objs = []
        for i in range(n):
            me = bpy.data.meshes.new(f"col{i}")
            me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
            o = bpy.data.objects.new(f"col{i}", me)
            o[self.sieve.PART_PROP] = f"part{i}"
            self.scene.collection.objects.link(o)
            objs.append(o)
        return objs

    def test_delete_is_one_batch_and_takes_the_meshes(self):
        sv = self.sieve
        shared = bpy.data.meshes.new("shared")
        keep = bpy.data.objects.new("keeps_shared", shared)
        self.scene.collection.objects.link(keep)
        objs = self._collision_like(2000)
        objs[0].data = shared                               # a mesh still used elsewhere stays
        meshes_before = len(bpy.data.meshes)
        t0 = time.perf_counter()
        sv.remove_all(self.scene)
        t = time.perf_counter() - t0
        self.assertEqual(sv.collision_objects(self.scene), [])
        self.assertEqual(len(bpy.data.meshes), meshes_before - 1999)
        self.assertIn("shared", bpy.data.meshes)
        print(f"\n  Sieve: removing 2000 collision objects took {t * 1000:.0f} ms "
              f"(one by one, measured 2026-11-29: 0.16 s at 1000, 4.3 s at 3000)")
        self.assertLess(t, 1.0)

    # --- Kitchen Window ----------------------------------------------------------------------
    def test_ship_summary_matches_the_old_functions(self):
        kw = self.kw
        rnd = random.Random(3)
        me = bpy.data.meshes.new("kwp")
        me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 2), (-1, 1, 0)], [], [(0, 1, 2, 3)])
        for i in range(300):
            o = bpy.data.objects.new(f"kw{i}", me)
            o.location = [rnd.uniform(-30, 30) for _ in range(3)]
            o.rotation_euler = [rnd.uniform(0, 6) for _ in range(3)]
            if i % 10:
                o["ObjectID"] = "^F_FLOOR"
            self.scene.collection.objects.link(o)
        par = bpy.data.objects.new("paragon", me)
        par["ObjectID"] = kw.PARAGON_ID
        par.location = (500, 0, 0)                          # not counted in the size
        self.scene.collection.objects.link(par)
        bpy.context.view_layer.update()
        kw._summary["key"] = None
        count, (lo, hi), paragon = kw.ship_summary(self.scene)
        parts = kw.ship_parts(self.scene)
        olo, ohi = kw.ship_bounds(parts)
        self.assertEqual(count, len(parts))
        for i in range(3):
            self.assertAlmostEqual(lo[i], olo[i], places=3)
            self.assertAlmostEqual(hi[i], ohi[i], places=3)
        self.assertEqual(paragon, "paragon")

    def test_ship_summary_throttled(self):
        kw = self.kw
        now = [100.0]
        kw._clock = lambda: now[0]
        try:
            kw._summary["key"] = None
            a = kw.ship_summary(self.scene)
            me = bpy.data.meshes.new("late")
            o = bpy.data.objects.new("late", me)
            o["ObjectID"] = "^F_FLOOR"
            self.scene.collection.objects.link(o)
            self.assertEqual(kw.ship_summary(self.scene), a)        # within 0.5 s: the line as it was
            now[0] += kw.SUMMARY_EVERY + 0.01
            self.assertEqual(kw.ship_summary(self.scene)[0], a[0] + 1)
        finally:
            kw._clock = None

    def test_panel_draws_without_walking_parts_each_time(self):
        kw = self.kw

        class Lay:
            def __getattr__(self, name):
                return lambda *a, **k: self
        kw._summary["key"] = None
        kw.draw(Lay(), bpy.context)
        t = kw._summary["t"]
        kw.draw(Lay(), bpy.context)
        self.assertEqual(kw._summary["t"], t)                        # second redraw: nothing worked out

    # --- core: line the panels up after a Solo collapse ------------------------------------
    def test_realign_panel(self):
        core = self.core
        self.assertTrue(hasattr(bpy.types, "ZK_PT_realign"))
        self.assertIn('HIDE_HEADER', core.ZK_PT_realign.bl_options)
        self.assertFalse(core.ZK_PT_realign.poll(bpy.context))
        core.kick_realign()
        self.assertTrue(core.ZK_PT_realign.poll(bpy.context))
        core._realign_off()
        self.assertFalse(core.ZK_PT_realign.poll(bpy.context))
        if bpy.app.timers.is_registered(core._realign_off):
            bpy.app.timers.unregister(core._realign_off)


if __name__ == "__main__":
    unittest.main()
