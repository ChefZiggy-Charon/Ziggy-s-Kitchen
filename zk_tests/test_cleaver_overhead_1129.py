"""The Cleaver overhead reduction (2026-11-29, claude/cleaver_overhead_changes.md).

Asserts on cleaver._stats counters (deterministic), not wall time; prints
rough times for the report. Needs bpy (pip install bpy==5.3.*). ZK_ADDON=<folder
named ziggys_kitchen> tests another copy. Helpers / the synthetic ship:
cleaver_bench.py (run it directly for the before / after table).

1. depsgraph flags (bpy 5.3) and the incremental prepare()
2. the readout counts (numpy, throttled), differential against 0.12.0's cut_counts
3. click / box select through the cut: fewer casts, differential against
   0.12.0's pick_through, sliced box-select correction
4. key-map items only while a cut is on
"""
import importlib
import os
import random
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

try:
    import bpy  # noqa: F401
    from mathutils import Vector
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
sys.path.insert(0, str(Path(__file__).resolve().parent))


# --- 0.12.0's functions, kept as references for the differential tests ----------------------
def world_aabb_reference(obj):
    m = obj.matrix_world
    pts = [m @ Vector(c) for c in obj.bound_box]
    return (tuple(min(p[i] for p in pts) for i in range(3)), tuple(max(p[i] for p in pts) for i in range(3)))


def cut_counts_reference(objects, blo, bhi):
    away = sliced = 0
    for o in objects:
        if not (o is not None and o.type == 'MESH' and o.visible_get()):
            continue
        lo, hi = world_aabb_reference(o)
        if any(hi[i] < blo[i] or lo[i] > bhi[i] for i in range(3)):
            away += 1
        elif any(lo[i] < blo[i] - 1e-4 or hi[i] > bhi[i] + 1e-4 for i in range(3)):
            sliced += 1
    return away, sliced


def pick_through_reference(c, scene, depsgraph, origin, direction, blo, bhi, steps=256):
    o = Vector(origin)
    d = Vector(direction).normalized()
    for _ in range(steps):
        hit, loc, normal, index, obj, _m = scene.ray_cast(depsgraph, o, d)
        if not hit:
            return None
        inside = all(blo[i] - 1e-4 <= loc[i] <= bhi[i] + 1e-4 for i in range(3))
        if inside and not (normal.dot(d) > 0 and c._culls(obj, depsgraph, index)):
            return obj
        o = loc + d * 1e-3
    return None


def box_kept_reference(c, scene, layer, before, rect, persp, size, blo, bhi):
    """0.12.0's box-select correction: names kept (sample grid every 8 px up to
    48 x 48, then 16 rays through exact vertex pixels per part)."""
    graph = layer.depsgraph
    inv = persp.inverted_safe()
    nx = max(2, min(48, int((rect[2] - rect[0]) / 8.0) + 1))
    ny = max(2, min(48, int((rect[3] - rect[1]) / 8.0) + 1))
    seen = set()
    for i in range(nx):
        for j in range(ny):
            r = c.pixel_ray(inv, size, rect[0] + (rect[2] - rect[0]) * i / (nx - 1),
                            rect[1] + (rect[3] - rect[1]) * j / (ny - 1))
            hit = pick_through_reference(c, scene, graph, r[0], r[1], blo, bhi, steps=64)
            if hit is not None:
                seen.add(hit.name)
    kept = set()
    for o in layer.objects:
        if not (o.select_get() and o.name not in before):
            continue
        if o.type != 'MESH' or o.name in seen:
            kept.add(o.name)
            continue
        if not c.seen_in_rect(o, rect, persp, size, blo, bhi):
            continue
        pts = c._kept_points(o, rect, persp, size, blo, bhi)
        n = len(pts)
        picks = range(n) if n <= 16 else (int(i * (n - 1) / 15) for i in range(16))
        for i in picks:
            r = c.pixel_ray(inv, size, float(pts[i][0]), float(pts[i][1]))
            if r is not None and pick_through_reference(c, scene, graph, r[0], r[1], blo, bhi, steps=64) == o:
                kept.add(o.name)
                break
    return kept


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy==5.3.*)")
class CleaverOverhead(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.c = sys.modules[f"{ADDON.name}.cleaver"]
        import cleaver_bench
        cls.bench = cleaver_bench

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def setUp(self):
        c = self.c
        self.bench.clear_scene()
        self.scene = bpy.context.scene
        self.s = self.scene.ziggys_kitchen.cleaver
        self.s.ranged = False
        self.s.on = False
        self.s.axes = (True, True, True)
        c.clear_materials()
        self._clock = c._clock

    def tearDown(self):
        c = self.c
        c._clock = self._clock
        self.s.on = False
        c.suspend()
        c._state["suspended"] = False
        c._state["shaded"] = set()

    def delta(self, before):
        return {k: self.c._stats[k] - before[k] for k in self.c._stats}

    # --- 1. depsgraph flags and incremental prepare --------------------------------------------
    def test_depsgraph_flags_found(self):
        """The experiment behind _on_depsgraph's rules (bpy 5.3)."""
        log = []

        def grab(scene, depsgraph):
            log.append([(type(u.id).__name__, u.id.name, u.is_updated_transform, u.is_updated_geometry)
                        for u in depsgraph.updates])
        objs = self.bench.build_ship(4, groups=2)
        a = objs[0]
        layer = bpy.context.view_layer
        bpy.app.handlers.depsgraph_update_post.append(grab)
        try:
            def step(fn):
                log.clear()
                fn()
                layer.update()
                return [e for upd in log for e in upd]
            ups = step(lambda: setattr(a, "location", (5, 5, 5)))
            self.assertIn(("Object", a.name, True, False), ups)                  # transform only
            self.assertFalse([u for u in step(lambda: a.select_set(True)) if u[0] == "Object"])
            self.assertFalse([u for u in step(lambda: a.hide_set(True)) if u[0] == "Object"])
            self.assertFalse([u for u in step(lambda: a.hide_set(False)) if u[0] == "Object"])
            m2 = bpy.data.materials.new("flag_mat")
            ups = step(lambda: setattr(a.material_slots[0], "material", m2))
            self.assertTrue(any(u[0] == "Object" and u[1] == a.name and u[3] for u in ups))
            ups = step(lambda: m2.node_tree.nodes.new('ShaderNodeMath'))
            self.assertFalse([u for u in ups if u[0] in ("Object", "Material")])  # node tree only
            ups = step(lambda: a.modifiers.new("s", 'SUBSURF'))
            self.assertTrue(any(u[0] == "Object" and u[3] for u in ups))
        finally:
            bpy.app.handlers.depsgraph_update_post.remove(grab)

    def _ship(self, n=3000):
        objs = self.bench.build_ship(n)
        self.bench.cut_on(self.c, self.s, self.scene)
        return objs

    def test_transform_and_selection_updates_visit_nothing(self):
        c, s, scene = self.c, self.s, self.scene
        objs = self._ship()
        frozen = [100.0]
        c._clock = lambda: frozen[0]
        c.counts(scene, s)
        before = dict(c._stats)
        t = self.bench.run_updates(c, scene, s, objs, 'TRANSFORM')
        d = self.delta(before)
        self.assertLessEqual(d["prepare_objects"], 5)           # 0.12.0: 300,000
        self.assertLessEqual(d["counts_calls"], 1)              # clock frozen: one recompute at most
        before = dict(c._stats)
        t2 = self.bench.run_updates(c, scene, s, objs, 'SELECT')
        d2 = self.delta(before)
        self.assertEqual(d2["prepare_objects"], 0)
        self.assertLessEqual(d2["counts_calls"], 1)
        print(f"\n  3000 parts: 100 transform updates {t * 1000:.0f} ms {d}; 100 selection updates "
              f"{t2 * 1000:.0f} ms {d2} (0.12.0: 300000 visits and 100 recounts each)")

    def test_no_ping_pong_after_prepare(self):
        """wrap() and our slot changes raise updates of their own: they must not start another walk."""
        c, scene = self.c, self.scene
        self._ship(300)
        q = self.bench.Queued()
        real = c.queue_sync
        c.queue_sync = q
        try:
            for _ in range(3):
                before = dict(c._stats)
                bpy.context.view_layer.update()
                self.bench.emulate_sync(c, scene, self.s, q)
                self.assertEqual(self.delta(before)["prepare_objects"], 0)
            before = dict(c._stats)
            c.set_bounds(scene, ((0, 0, 0), (1, 1, 1)))          # our own scene tag
            bpy.context.view_layer.update()
            self.bench.emulate_sync(c, scene, self.s, q)
            self.assertEqual(self.delta(before)["prepare_objects"], 0)
        finally:
            c.queue_sync = real

    def _mask_on(self, mat):
        out = next(n for n in mat.node_tree.nodes if n.bl_idname == 'ShaderNodeOutputMaterial')
        return bool(out.inputs["Surface"].links[0].from_node.get(self.c.TAG))

    def test_new_parts_and_materials_get_cut(self):
        c, scene, s = self.c, self.scene, self.s
        objs = self._ship(300)
        q = self.bench.Queued()
        real = c.queue_sync
        c.queue_sync = q
        layer = bpy.context.view_layer
        try:
            # a new part with a new material
            me = bpy.data.meshes.new("late_mesh")
            me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
            late = bpy.data.materials.new("late_mat")
            me.materials.append(late)
            o = bpy.data.objects.new("late_part", me)
            scene.collection.objects.link(o)
            before = dict(c._stats)
            layer.update()
            self.assertTrue(q.calls)
            self.assertEqual(q.calls[0][0], (c.DEPSGRAPH_DELAY,))     # a few syncs a second, not one per update
            self.bench.emulate_sync(c, scene, s, q)
            self.assertTrue(self._mask_on(late))
            self.assertLessEqual(self.delta(before)["prepare_objects"], 3)
            # a new material in an existing part's slot
            other = bpy.data.materials.new("assigned_mat")
            objs[5].material_slots[0].link = 'OBJECT'
            objs[5].material_slots[0].material = other
            before = dict(c._stats)
            layer.update()
            self.bench.emulate_sync(c, scene, s, q)
            self.assertTrue(self._mask_on(other))
            self.assertLessEqual(self.delta(before)["prepare_objects"], 3)
            # a bare part: the temporary plain surface
            bare_me = bpy.data.meshes.new("bare_mesh")
            bare_me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
            bare = bpy.data.objects.new("bare_part", bare_me)
            scene.collection.objects.link(bare)
            layer.update()
            self.bench.emulate_sync(c, scene, s, q)
            self.assertEqual(bare.data.materials[0].get(c.TAG), 'plain')
            # a removed part is forgotten
            uid = o.session_uid
            bpy.data.objects.remove(o)
            layer.update()
            self.bench.emulate_sync(c, scene, s, q)
            self.assertNotIn(uid, c._state["prepared"])
        finally:
            c.queue_sync = real

    def test_full_rescan_paths(self):
        """Undo / redo, load, save, resume and clear_materials still walk every part."""
        c, scene = self.c, self.scene
        objs = self._ship(200)
        n = len(scene.objects)
        def load():
            c._on_load_pre()
            c._on_load_post()
        for name, fn in (("undo", c._after_undo), ("resume", c.resume), ("save", c._after_save),
                         ("clear", c.clear_materials), ("load", load)):
            fn()
            c._state["suspended"] = False
            before = dict(c._stats)
            c.prepare({scene})
            self.assertEqual(self.delta(before)["prepare_objects"], n, name)
        self.assertTrue(self._mask_on(objs[0].data.materials[0]))

    # --- 2. counts --------------------------------------------------------------------------
    def test_counts_match_old_function(self):
        c, scene = self.c, self.scene
        rnd = random.Random(1129)
        for trial in range(6):
            self.bench.clear_scene()
            me = bpy.data.meshes.new("rc")
            me.from_pydata([(rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1)) for _ in range(12)], [],
                           [(0, 1, 2), (3, 4, 5), (6, 7, 8), (9, 10, 11)])
            for i in range(150):
                o = bpy.data.objects.new(f"r{i}", me if i % 7 else None)    # some empties
                o.location = [rnd.uniform(-20, 20) for _ in range(3)]
                o.rotation_euler = [rnd.uniform(0, 6.3) for _ in range(3)]
                o.scale = [rnd.uniform(0.2, 3) * (-1 if rnd.random() < 0.1 else 1) for _ in range(3)]
                scene.collection.objects.link(o)
                if rnd.random() < 0.1:
                    o.hide_set(True)
            bpy.context.view_layer.update()
            for _ in range(10):
                a = [rnd.uniform(-25, 25) for _ in range(3)]
                b = [rnd.uniform(-25, 25) for _ in range(3)]
                axes = [rnd.random() < 0.8 for _ in range(3)]
                blo, bhi = c.slab_box(a, b, axes)
                c._cache["boxes"] = None
                self.assertEqual(c.cut_counts_fast(scene, blo, bhi),
                                 cut_counts_reference(scene.objects, blo, bhi), (trial, blo, bhi))

    def test_counts_throttled_and_fast(self):
        c, scene, s = self.c, self.scene, self.s
        objs = self._ship()
        now = [500.0]
        c._clock = lambda: now[0]
        c._cache["key"] = None
        before = dict(c._stats)
        self.assertEqual(c.counts(scene, s), cut_counts_reference(scene.objects, *c.slab_box(s.lo, s.hi, s.axes)))
        layer = bpy.context.view_layer
        for k in range(100):                                    # selection only, clock frozen
            objs[k].select_set(True)
            layer.update()
            c.counts(scene, s)
        self.assertEqual(self.delta(before)["counts_calls"], 1)
        blo, bhi = c.slab_box(s.lo, s.hi, s.axes)
        inner = next(o for o in objs if all(blo[i] + 1 < o.location[i] < bhi[i] - 1 for i in range(3)))
        inner.location.z += 30.0                                # moved out of the cut
        layer.update()
        stale = c.counts(scene, s)
        now[0] += c.COUNTS_EVERY + 0.01                         # the throttle lets it through
        fresh = c.counts(scene, s)
        self.assertEqual(fresh, cut_counts_reference(scene.objects, *c.slab_box(s.lo, s.hi, s.axes)))
        self.assertNotEqual(stale, fresh)
        c.set_value(s, 0, 0, 10.5)                              # a slab change: at once
        self.assertEqual(c.counts(scene, s), cut_counts_reference(scene.objects, *c.slab_box(s.lo, s.hi, s.axes)))
        c._cache["key"] = None
        t0 = time.perf_counter()
        c.counts(scene, s)
        t = time.perf_counter() - t0
        c._cache["key"] = None
        t1 = time.perf_counter()
        cut_counts_reference(scene.objects, *c.slab_box(s.lo, s.hi, s.axes))
        t_old = time.perf_counter() - t1
        print(f"\n  counts on 3000 parts: {t * 1000:.1f} ms (0.12.0's loop {t_old * 1000:.1f} ms)")
        self.assertLess(t, 0.05)

    # --- 3. selection through the cut ---------------------------------------------------------
    def _random_scene(self, rnd, n=40):
        """Cubes of random sizes in and round a 10 m box; some with Backface Culling."""
        culled = bpy.data.materials.new("culled_diff")
        culled.use_backface_culling = True
        plain = bpy.data.materials.new("plain_diff")
        verts = [(x, y, z) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)]
        faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        for i in range(n):
            me = bpy.data.meshes.new(f"d{i}")
            me.from_pydata(verts, [], faces)
            me.materials.append(culled if i % 4 == 0 else plain)
            o = bpy.data.objects.new(f"d{i}", me)
            o.location = [rnd.uniform(-8, 8) for _ in range(3)]
            o.scale = [rnd.uniform(0.3, 6) for _ in range(3)]
            o.rotation_euler = [rnd.uniform(0, 1) for _ in range(3)]
            self.scene.collection.objects.link(o)
        hull = bpy.data.objects.new("hull_diff", bpy.data.meshes.new("hull_diff"))
        hull.data.from_pydata([(x * 12, y * 12, z * 12) for x, y, z in verts], [], faces)
        hull.data.materials.append(culled)
        hull.scale = (2, 2, 2)
        self.scene.collection.objects.link(hull)
        bpy.context.view_layer.update()

    def test_pick_through_matches_old(self):
        """Random slabs and rays, perspective and orthographic origins, parts inside,
        straddling and outside the slab, culled back faces: same part as 0.12.0."""
        c, scene = self.c, self.scene
        rnd = random.Random(29)
        self._random_scene(rnd)
        graph = bpy.context.evaluated_depsgraph_get()
        checked = found = 0
        for _ in range(400):
            a = [rnd.uniform(-10, 10) for _ in range(3)]
            b = [rnd.uniform(-10, 10) for _ in range(3)]
            blo, bhi = c.slab_box(a, b, [rnd.random() < 0.85 for _ in range(3)])
            aim = Vector([rnd.uniform(-6, 6) for _ in range(3)])
            if rnd.random() < 0.5:                          # perspective: from an eye
                origin = Vector([rnd.uniform(-60, 60) for _ in range(3)])
            else:                                           # orthographic: far back along a fixed axis
                d = Vector([rnd.uniform(-1, 1) for _ in range(3)]).normalized()
                origin = aim - d * 1000.0
            direction = aim - origin
            old = pick_through_reference(c, scene, graph, origin, direction, blo, bhi)
            new = c.pick_through(scene, graph, origin, direction, blo, bhi)
            self.assertEqual(old.name if old else None, new.name if new else None, (origin, direction, blo, bhi))
            checked += 1
            found += old is not None
        self.assertGreater(found, 50)

    def test_click_casts(self):
        c, scene = self.c, self.scene
        part = self.bench.build_ship(2, groups=1, spacing=4.0)[0]       # parts at x = 0 and 4
        hull = bpy.data.objects.new("lid", bpy.data.meshes.new("lid"))
        hull.data.from_pydata([(-5, -5, 3), (5, -5, 3), (5, 5, 3), (-5, 5, 3)], [], [(0, 1, 2, 3)])
        scene.collection.objects.link(hull)
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        down = (0, 0, -1)
        before = dict(c._stats)
        target, through = c.click_targets(scene, graph, (0, 0, 20), down, (-6, -6, -6), (6, 6, 6))
        self.assertEqual((target.name, through), ("lid", "lid"))     # nothing cut in front
        self.assertEqual(self.delta(before)["ray_casts"], 1)
        before = dict(c._stats)
        target, through = c.click_targets(scene, graph, (0, 0, 20), down, (-6, -6, -6), (6, 6, 2))
        self.assertEqual((target.name, through), (part.name, "lid"))  # lid cut away
        self.assertEqual(self.delta(before)["ray_casts"], 2)
        before = dict(c._stats)
        target, through = c.click_targets(scene, graph, (2, 0, 20), down, (-6, -6, -6), (6, 6, 2))
        self.assertIsNone(target)
        self.assertLessEqual(self.delta(before)["ray_casts"], 2)
        with open(c.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertEqual(src.count(".ray_cast("), 2)                   # only inside ray(): every cast counted

    def test_box_select_cap_and_slices(self):
        c, scene, s = self.c, self.scene, self.s
        objs = self._ship()
        p, rect = self.bench.box_press(c, s)
        self.bench.blender_box_select(objs, p["persp"], p["size"], rect)
        op = NS(bl_idname="VIEW3D_OT_select_box",
                properties=NS(xmin=rect[0], xmax=rect[2], ymin=rect[1], ymax=rect[3]), as_pointer=lambda: 4242)
        layer = bpy.context.view_layer
        picked = {o.name for o in objs if o.select_get()}
        wm = NS(operators=[op], windows=[NS(scene=scene, view_layer=layer)])
        c._press.clear()
        c._job.clear()
        c._job.update(steps=c.correct_selection_steps(scene, layer, p, op), op=4242, scene=scene.name)
        before = dict(c._stats)
        slices, worst, total = 0, 0.0, 0.0
        import gc
        gc.collect()
        while True:
            t0 = time.perf_counter()
            nxt = c.run_job(wm)
            dt = time.perf_counter() - t0
            worst, total, slices = max(worst, dt), total + dt, slices + 1
            if nxt is None:
                break
            self.assertEqual({o.name for o in objs if o.select_get()}, picked)   # nothing changed mid-way
        casts = self.delta(before)["ray_casts"]
        kept = {o.name for o in objs if o.select_get()}
        self.assertLess(kept, picked)
        nx, ny = c.sample_grid(rect)
        self.assertLessEqual(nx * ny, c.SAMPLE_MOST)
        self.assertLess(casts, 8000)                                   # 0.12.0: 23,149
        self.assertLess(worst, 0.030)                                  # aim ~15 ms; slack for a busy machine
        print(f"\n  box select on 3000 parts: {casts} casts, {slices} slices, worst slice {worst * 1000:.1f} ms, "
              f"total {total:.2f} s, kept {len(kept)} of {len(picked)} (0.12.0: 23149 casts, one ~32 s call)")

    def test_box_select_gives_way(self):
        """A new press, or another operator, stops the correction under way; nothing is applied."""
        c, scene, s = self.c, self.scene, self.s
        objs = self._ship(600)
        p, rect = self.bench.box_press(c, s)
        self.bench.blender_box_select(objs, p["persp"], p["size"], rect)
        picked = {o.name for o in objs if o.select_get()}
        layer = bpy.context.view_layer
        op = NS(bl_idname="VIEW3D_OT_select_box",
                properties=NS(xmin=rect[0], xmax=rect[2], ymin=rect[1], ymax=rect[3]), as_pointer=lambda: 77)
        for stop in ("press", "operator"):
            wm = NS(operators=[op], windows=[NS(scene=scene, view_layer=layer)])
            c._press.clear()
            c._job.update(steps=c.correct_selection_steps(scene, layer, p, op), op=77, scene=scene.name)
            self.assertEqual(c.run_job(wm), 0.0)
            if stop == "press":
                c._press.update(t=time.monotonic(), last=77)
            else:
                wm.operators.append(NS(as_pointer=lambda: 78, bl_idname="TRANSFORM_OT_translate"))
            self.assertIsNone(c.run_job(wm))
            self.assertFalse(c._job)
            self.assertEqual({o.name for o in objs if o.select_get()}, picked, stop)
        c._press.clear()

    def test_box_select_keeps_what_old_kept(self):
        """Smaller ship (the 0.12.0 path is slow): every part 0.12.0 kept is still kept;
        any extra part is really visible (a ray through some pixel of it meets it first)."""
        c, scene, s = self.c, self.scene, self.s
        objs = self._ship(600)
        p, rect = self.bench.box_press(c, s)
        self.bench.blender_box_select(objs, p["persp"], p["size"], rect)
        layer = bpy.context.view_layer
        old = box_kept_reference(c, scene, layer, set(), rect, p["persp"], p["size"], *p["slab"])
        op = NS(bl_idname="VIEW3D_OT_select_box", properties=NS(xmin=rect[0], xmax=rect[2], ymin=rect[1],
                                                                 ymax=rect[3]))
        c.correct_selection(scene, layer, p, op)
        new = {o.name for o in objs if o.select_get()}
        self.assertLessEqual(old, new)
        graph = layer.depsgraph
        inv = p["persp"].inverted_safe()
        for name in sorted(new - old)[:6]:
            o = bpy.data.objects[name]
            pts = c._kept_points(o, rect, p["persp"], p["size"], *p["slab"])
            (x0, y0), (x1, y1) = pts.min(axis=0), pts.max(axis=0)
            seen = any(pick_through_reference(c, scene, graph, *c.pixel_ray(inv, p["size"], x0 + (x1 - x0) * i / 12,
                                                                              y0 + (y1 - y0) * j / 12),
                                              *p["slab"]) == o for i in range(13) for j in range(13))
            self.assertTrue(seen, name)
        print(f"\n  box select on 600 parts: 0.12.0 kept {len(old)}, now {len(new)} "
              f"(+{len(new - old)} visible parts 0.12.0 dropped)")

    def _floors(self, levels=5, n=6, size=3.8, pitch=4.0, height=3.0):
        """Stacked decks of floor plates (big parts, like a real ship's floors)."""
        objs = []
        me = bpy.data.meshes.new("plate")
        h = size / 2
        me.from_pydata([(-h, -h, 0), (h, -h, 0), (h, h, 0), (-h, h, 0)], [], [(0, 1, 2, 3)])
        for z in range(levels):
            for i in range(n):
                for j in range(n):
                    o = bpy.data.objects.new(f"plate_{z}_{i}_{j}", me)
                    o.location = (i * pitch, j * pitch, z * height)
                    self.scene.collection.objects.link(o)
                    objs.append(o)
        bpy.context.view_layer.update()
        return objs

    def test_hidden_big_parts_dropped_without_rays(self):
        """2026-11-29 (user: about a second before parts drop): parts the sample
        rays show to be behind something everywhere over their footprint are
        dropped without their own rays; the deck you look at stays."""
        c, scene = self.c, self.scene
        from mathutils import Matrix
        from types import SimpleNamespace as NS
        objs = self._floors()
        n, f = 0.1, 500.0
        proj = Matrix(((2, 0, 0, 0), (0, 2, 0, 0), (0, 0, (f + n) / (n - f), 2 * f * n / (n - f)), (0, 0, -1, 0)))
        persp = proj @ Matrix.Translation((-10.0, -10.0, -40.0))
        slab = ((-10, -10, -1), (40, 40, 10.0))                 # the top deck (z = 12) cut away
        rect = (40, 40, 360, 360)
        size = (400, 400)
        layer = bpy.context.view_layer
        op = NS(bl_idname="VIEW3D_OT_select_box", properties=NS(xmin=40, xmax=360, ymin=40, ymax=360))
        press = dict(target="", through="", extend=False, target_was_on=False, before=set(), persp=persp,
                     size=size, slab=slab)
        self.bench.blender_box_select(objs, persp, size, rect)
        picked = {o.name for o in objs if o.select_get()}
        before = dict(c._stats)
        c.correct_selection(scene, layer, press, op)
        with_hits = self.delta(before)
        kept = {o.name for o in objs if o.select_get()}
        self.assertTrue(kept)
        top = {nm for nm in picked if nm.startswith("plate_3_")}            # z = 9: the deck on top in the cut
        self.assertLessEqual(top, kept)
        self.assertFalse([nm for nm in kept if nm.startswith(("plate_0_", "plate_1_"))])   # deep decks: hidden
        # the same without the quick test: same result, many more casts
        self.bench.blender_box_select(objs, persp, size, rect)
        before = dict(c._stats)
        out, seen = [], set()
        for _ in c.sample_rect_steps(scene, layer.depsgraph, rect, persp, size, *slab, seen):
            pass
        for _ in c.drop_steps(layer, set(), rect, persp, size, *slab, seen, scene, out):
            pass
        without = self.delta(before)
        self.assertEqual(set(picked) - set(out), kept)
        nx, ny = c.sample_grid(rect)
        part_rays = with_hits["ray_casts"] - nx * ny, without["ray_casts"] - nx * ny     # beyond the sample grid
        self.assertGreater(with_hits["covered"], 60)
        self.assertLess(part_rays[0], part_rays[1] * 0.3)
        print(f"\n  stacked decks, box select of {len(picked)} plates: {part_rays[0]} per-part rays with the quick "
              f"hidden test, {part_rays[1]} without ({nx * ny} sample rays either way)")

    def test_circle_select_drops_hidden_parts(self):
        """User 2026-11-29: hidden parts stayed after a circle select. Blender keeps
        only the stroke's last circle, so the rectangle comes from what was added."""
        c, scene = self.c, self.scene
        from mathutils import Matrix
        from types import SimpleNamespace as NS
        objs = self._floors()
        n, f = 0.1, 500.0
        proj = Matrix(((2, 0, 0, 0), (0, 2, 0, 0), (0, 0, (f + n) / (n - f), 2 * f * n / (n - f)), (0, 0, -1, 0)))
        persp = proj @ Matrix.Translation((-10.0, -10.0, -40.0))
        slab = ((-10, -10, -1), (40, 40, 10.0))
        size = (400, 400)
        layer = bpy.context.view_layer
        press = dict(target="", through="", extend=False, target_was_on=False, before=set(), persp=persp,
                     size=size, slab=slab)
        self.bench.blender_box_select(objs, persp, size, (40, 40, 360, 360))   # what the whole stroke picked
        op = NS(bl_idname="VIEW3D_OT_select_circle", properties=NS(x=350, y=350, radius=25))   # its last circle
        rect = c.selected_rect(layer, press)
        self.assertLess(rect[0], 100)                                          # the whole stroke, not the last circle
        c.correct_selection(scene, layer, press, op)
        kept = {o.name for o in objs if o.select_get()}
        self.assertTrue(any(nm.startswith("plate_3_") for nm in kept))
        self.assertFalse([nm for nm in kept if nm.startswith(("plate_0_", "plate_1_"))])

    def test_huge_mesh_sampled(self):
        c = self.c
        me = bpy.data.meshes.new("huge")
        me.vertices.add(20000)
        me.vertices.foreach_set("co", [v for i in range(20000) for v in (i * 0.001, 0.0, 0.0)])
        cache = {}
        pts = c.mesh_points(me, cache)
        self.assertLessEqual(len(pts), c.VERTS_MOST)
        self.assertGreater(len(pts), c.VERTS_MOST // 2)
        self.assertIs(c.mesh_points(me, cache), pts)                   # parts sharing it read it once
        bpy.data.meshes.remove(me)

    # --- 4. key map only while a cut is on -----------------------------------------------------
    def _our_items(self):
        kc = bpy.context.window_manager.keyconfigs.addon
        out = []
        for name in ("3D View", "3D View Tool: Select Circle"):
            km = kc.keymaps.get(name) if kc is not None else None
            if km is not None:
                out += [k for k in km.keymap_items if k.idname in ("view3d.zk_cleaver_input", "view3d.zk_cleaver_pick")]
        return out

    def test_keymap_only_while_cut_on(self):
        c, s = self.c, self.s
        if bpy.context.window_manager.keyconfigs.addon is None:
            self.skipTest("no add-on key config in this Blender")
        self.bench.build_ship(10, groups=1)
        s.on = False
        self.assertEqual(self._our_items(), [])
        s.on = True
        self.assertEqual(len(self._our_items()), 7)
        events = sorted((k.idname, k.type, k.value, k.shift) for k in self._our_items())
        self.assertIn(("view3d.zk_cleaver_input", 'MOUSEMOVE', 'ANY', False), events)
        self.assertIn(("view3d.zk_cleaver_pick", 'LEFTMOUSE', 'PRESS', True), events)
        circle = bpy.context.window_manager.keyconfigs.addon.keymaps["3D View Tool: Select Circle"]
        self.assertEqual([k.idname for k in circle.keymap_items if k.idname.startswith("view3d.zk_")],
                         ["view3d.zk_cleaver_pick"])            # 2026-11-29: the circle tool's press
        for _ in range(20):
            s.on = not s.on
        self.assertEqual(len(self._our_items()), 7 if s.on else 0)
        s.on = True
        c._after_undo()
        c.sync()
        self.assertEqual(len(self._our_items()), 7)
        c._on_load_pre()
        c._on_load_post()
        c.sync()
        self.assertEqual(len(self._our_items()), 7)
        s.on = False
        self.assertEqual(self._our_items(), [])
        s.on = True
        self.zk.unregister()
        try:
            self.assertEqual(self._our_items(), [])
        finally:
            self.zk.register()
            self.s = bpy.context.scene.ziggys_kitchen.cleaver
        self.assertEqual(self._our_items(), [])                          # register adds nothing by itself
        self.s.on = False


if __name__ == "__main__":
    unittest.main()
