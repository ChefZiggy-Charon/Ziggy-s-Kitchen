"""Forward indicator overhead (2026-11-29, held for 0.12.2): the parts are
measured again only when a part moves / changes / is added or removed, never
for a selection change, and not at all while the indicator is off; the
measuring is one numpy pass and gives the same answer as the old loop.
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
    from mathutils import Vector
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))


def front_y_reference(scene):
    """0.12.1's loop."""
    front = None
    for obj in scene.objects:
        if "ObjectID" not in obj:
            continue
        ys = [(obj.matrix_world @ Vector(c)).y for c in obj.bound_box]
        front = min(ys) if front is None else min(front, min(ys))
    return front


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy==5.3.*)")
class Forward1129(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.f = sys.modules[f"{ADDON.name}.forward"]

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def setUp(self):
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        self.scene = bpy.context.scene
        self.scene.ziggys_kitchen.show_forward = True

    def tearDown(self):
        self.scene.ziggys_kitchen.show_forward = False

    def _parts(self, n, rnd=None, part=True):
        rnd = rnd or random.Random(1)
        me = bpy.data.meshes.new("fwd")
        me.from_pydata([(-0.5, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 0), (-0.5, 0.5, 1)], [], [(0, 1, 2, 3)])
        out = []
        for i in range(n):
            o = bpy.data.objects.new(f"fp{i}", me)
            o.location = [rnd.uniform(-40, 40) for _ in range(3)]
            o.rotation_euler = [rnd.uniform(0, 6.3) for _ in range(3)]
            o.scale = [rnd.uniform(0.2, 4) * (-1 if rnd.random() < 0.1 else 1) for _ in range(3)]
            if part:
                o["ObjectID"] = "^F_FLOOR"
            self.scene.collection.objects.link(o)
            out.append(o)
        bpy.context.view_layer.update()
        return out

    def _settle(self):
        f = self.f
        bpy.context.view_layer.update()
        f.anchor(self.scene)                    # what a redraw does
        bpy.context.view_layer.update()
        f.anchor(self.scene)

    def test_same_answer_as_old_loop(self):
        rnd = random.Random(29)
        for _ in range(5):
            for o in list(bpy.data.objects):
                bpy.data.objects.remove(o)
            self._parts(80, rnd)
            self._parts(20, rnd, part=False)        # not parts: ignored
            self.assertAlmostEqual(self.f.front_y(self.scene), front_y_reference(self.scene), places=3)
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        self._parts(5, rnd, part=False)
        self.assertIsNone(self.f.front_y(self.scene))
        self.assertEqual(self.f.anchor(self.scene).y, 0.0)

    def test_selection_does_not_remeasure(self):
        f = self.f
        parts = self._parts(300)
        self._settle()
        before = f._stats["anchor_scans"]
        for o in parts[:100]:
            o.select_set(not o.select_get())
            bpy.context.view_layer.update()
            f.anchor(self.scene)
        self.assertEqual(f._stats["anchor_scans"], before)       # 0.12.1: once per click

    def test_moving_a_part_remeasures(self):
        f = self.f
        parts = self._parts(50)
        self._settle()
        before = f._stats["anchor_scans"]
        parts[3].location.y -= 100.0
        bpy.context.view_layer.update()
        a = f.anchor(self.scene)
        self.assertEqual(f._stats["anchor_scans"], before + 1)
        self.assertAlmostEqual(a.y, front_y_reference(self.scene) - f.GAP - f._ship_tail_y(), places=3)

    def test_other_objects_and_eye_off_are_ignored(self):
        f = self.f
        self._parts(20)
        cam = bpy.data.objects.new("cam", None)
        self.scene.collection.objects.link(cam)
        self._settle()
        before = f._stats["anchor_scans"]
        cam.location.y -= 5.0                                     # not a part
        bpy.context.view_layer.update()
        f.anchor(self.scene)
        self.assertEqual(f._stats["anchor_scans"], before)
        self.scene.ziggys_kitchen.show_forward = False           # eye off: the handler does nothing
        f._anchor_cache = 1.0
        parts = [o for o in self.scene.objects if "ObjectID" in o]
        parts[0].location.y -= 50.0
        bpy.context.view_layer.update()
        self.assertEqual(f._anchor_cache, 1.0)
        self.scene.ziggys_kitchen.show_forward = True            # on again: measured afresh
        self.assertAlmostEqual(f.anchor(self.scene).y,
                               front_y_reference(self.scene) - f.GAP - f._ship_tail_y(), places=3)

    def test_added_and_removed_parts(self):
        f = self.f
        self._parts(10)
        self._settle()
        new = self._parts(1, random.Random(7))[0]
        new.location.y = -500.0
        bpy.context.view_layer.update()
        self.assertAlmostEqual(f.anchor(self.scene).y, front_y_reference(self.scene) - f.GAP - f._ship_tail_y(),
                               places=3)
        bpy.data.objects.remove(new)
        bpy.context.view_layer.update()
        self.assertAlmostEqual(f.anchor(self.scene).y, front_y_reference(self.scene) - f.GAP - f._ship_tail_y(),
                               places=3)

    def test_timing_report(self):
        f = self.f
        self._parts(3000)
        f._anchor_cache = f._UNSET
        t0 = time.perf_counter()
        f.anchor(self.scene)
        t = time.perf_counter() - t0
        t1 = time.perf_counter()
        front_y_reference(self.scene)
        t_old = time.perf_counter() - t1
        print(f"\n  forward placement on 3000 parts: {t * 1000:.1f} ms (0.12.1's loop {t_old * 1000:.1f} ms)")
        self.assertLess(t, t_old)


if __name__ == "__main__":
    unittest.main()
