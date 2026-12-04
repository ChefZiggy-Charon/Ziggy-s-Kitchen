"""Shared helpers for test_cleaver_overhead_1129.py: a synthetic ship of many
mesh parts and the four overhead scenarios (transform updates, selection-only
updates, one click, one large box select) measured with cleaver._stats.

Run directly to print the numbers for a report:
    ZK_ADDON=<folder named ziggys_kitchen> python cleaver_bench.py [N_OBJECTS]
The scenarios only use what both 0.12.0 (plus counters) and later versions
have, so the same script gives the "before" and "after" figures.
"""
import importlib
import os
import sys
import time
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))


def load_addon():
    sys.path.insert(0, str(ADDON.parent))
    zk = importlib.import_module(ADDON.name)
    return zk


def clear_scene():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    for m in list(bpy.data.meshes):
        bpy.data.meshes.remove(m)
    for m in [m for m in bpy.data.materials if m.name.startswith("bench_mat_")]:
        bpy.data.materials.remove(m)


def build_ship(n=3000, groups=30, spacing=2.0, size=1.0):
    """n unit cubes on a grid (15 x 20 x n/300), `groups` meshes / materials shared."""
    scene = bpy.context.scene
    h = size / 2
    verts = [(x, y, z) for x in (-h, h) for y in (-h, h) for z in (-h, h)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    meshes = []
    for g in range(groups):
        me = bpy.data.meshes.new(f"bench_mesh_{g}")
        me.from_pydata(verts, [], faces)
        me.materials.append(bpy.data.materials.new(f"bench_mat_{g}"))
        meshes.append(me)
    nx, ny = 15, 20
    objs = []
    for i in range(n):
        x, y, z = i % nx, (i // nx) % ny, i // (nx * ny)
        o = bpy.data.objects.new(f"part_{i:05d}", meshes[i % groups])
        o.location = (x * spacing, y * spacing, z * spacing)
        scene.collection.objects.link(o)
        objs.append(o)
    bpy.context.view_layer.update()
    return objs


def cut_on(c, s, scene):
    """Cut on, as with a Material Preview view open (sync is skipped headless)."""
    c.reset(s, scene)
    s.snap = False
    s.on = True
    c.set_value(s, 2, 1, 8.5)            # keep the lower decks: Z up to 8.5 m
    c.set_value(s, 0, 0, 4.5)            # and X from 4.5 m
    c._state["shaded"] = {scene}
    c._state["dirty"] = True
    c.prepare({scene})
    c.set_bounds(scene, c.slab_box(s.lo, s.hi, s.axes))


class Queued:
    """Stands in for queue_sync (sync never runs headless): counts requests."""

    def __init__(self):
        self.calls = []

    def __call__(self, *a, **k):
        self.calls.append((a, k))


def emulate_sync(c, scene, s, queued):
    """What the sync timer would do for the material side after the queued requests."""
    if queued.calls:
        queued.calls.clear()
        c.prepare({scene})
        c.set_bounds(scene, c.slab_box(s.lo, s.hi, s.axes))


def run_updates(c, scene, s, objs, kind, n=100, draw=True):
    """n depsgraph updates of one kind, each followed by what Blender would do:
    the sync timer (emulated) and one HUD draw (counts)."""
    layer = bpy.context.view_layer
    real = c.queue_sync
    queued = Queued()
    c.queue_sync = queued
    try:
        t0 = time.perf_counter()
        for k in range(n):
            o = objs[(k * 37) % len(objs)]
            if kind == 'TRANSFORM':
                o.location.x += 0.01
            elif kind == 'SELECT':
                o.select_set(not o.select_get())
            layer.update()
            emulate_sync(c, scene, s, queued)
            if draw:
                c.counts(scene, s)
        return time.perf_counter() - t0
    finally:
        c.queue_sync = real


def view_from_above(height=60.0, centre=(14.0, 18.0, 0.0), n=0.1, f=500.0):
    """Perspective matrix looking straight down at the grid (region 400 x 400)."""
    proj = Matrix(((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, (f + n) / (n - f), 2 * f * n / (n - f)), (0, 0, -1, 0)))
    view = Matrix.Translation((-centre[0], -centre[1], -(centre[2] + height)))
    proj[0][0] = proj[1][1] = 2.0            # ~53 degree field of view
    return proj @ view, (400, 400), Vector((centre[0], centre[1], centre[2] + height))


def click(c, scene, s, px=200, py=200):
    """One click through the cut from above; returns (target name, through name)."""
    persp, size, _eye = view_from_above()
    blo, bhi = c.slab_box(s.lo, s.hi, s.axes)
    graph = bpy.context.evaluated_depsgraph_get()
    origin, direction = c.pixel_ray(persp.inverted_safe(), size, px, py)
    if hasattr(c, "click_targets"):
        target, through = c.click_targets(scene, graph, origin, direction, blo, bhi)
        return (target.name if target else ""), through
    target = c.pick_through(scene, graph, origin, direction, blo, bhi)      # 0.12.0's invoke
    raw = c.ray(scene, graph, origin, direction)
    return (target.name if target else ""), (raw[4].name if raw[0] and raw[4] is not None else "")


def box_press(c, s, rect=(20, 20, 380, 380)):
    persp, size, _eye = view_from_above()
    return dict(target="", through="", extend=False, target_was_on=False, before=set(),
                persp=persp, size=size, slab=c.slab_box(s.lo, s.hi, s.axes)), rect


def blender_box_select(objs, persp, size, rect):
    """What Blender's object-mode box select picks: every part whose origin projects into the rectangle."""
    for o in objs:
        v = persp @ Vector((*o.matrix_world.translation, 1.0))
        on = v.w > 0 and rect[0] <= (v.x / v.w + 1) * size[0] / 2 <= rect[2] \
            and rect[1] <= (v.y / v.w + 1) * size[1] / 2 <= rect[3]
        o.select_set(on)


def box_select(c, scene, s, objs, rect=(20, 20, 380, 380)):
    from types import SimpleNamespace as NS
    p, rect = box_press(c, s, rect)
    blender_box_select(objs, p["persp"], p["size"], rect)
    op = NS(bl_idname="VIEW3D_OT_select_box",
            properties=NS(xmin=rect[0], xmax=rect[2], ymin=rect[1], ymax=rect[3]))
    t0 = time.perf_counter()
    c.correct_selection(scene, bpy.context.view_layer, p, op)
    return time.perf_counter() - t0, {o.name for o in objs if o.select_get()}


def report(n=3000):
    zk = load_addon()
    zk.register()
    c = sys.modules[f"{ADDON.name}.cleaver"]
    scene = bpy.context.scene
    s = scene.ziggys_kitchen.cleaver
    clear_scene()
    t0 = time.perf_counter()
    objs = build_ship(n)
    print(f"scene: {len(objs)} parts built in {time.perf_counter() - t0:.2f} s ({ADDON})")
    t0 = time.perf_counter()
    cut_on(c, s, scene)
    print(f"cut on (full prepare): {(time.perf_counter() - t0) * 1000:.1f} ms")
    c.counts(scene, s)
    rows = []
    for kind in ('TRANSFORM', 'SELECT'):
        before = dict(c._stats)
        dt = run_updates(c, scene, s, objs, kind)
        d = {k: c._stats[k] - before[k] for k in c._stats}
        rows.append((f"100 {kind.lower()} updates", dt, d))
    before = dict(c._stats)
    t0 = time.perf_counter()
    res = click(c, scene, s)
    dt = time.perf_counter() - t0
    rows.append((f"one click -> {res}", dt, {k: c._stats[k] - before[k] for k in c._stats}))
    before = dict(c._stats)
    dt, kept = box_select(c, scene, s, objs)
    rows.append((f"one large box select (kept {len(kept)})", dt, {k: c._stats[k] - before[k] for k in c._stats}))
    t0 = time.perf_counter()
    c._cache["key"] = None
    if hasattr(c, "_cache") and "t" in c._cache:
        c._cache["t"] = -1e9
    c.counts(scene, s)
    rows.append(("one counts recompute", time.perf_counter() - t0, {}))
    for name, dt, d in rows:
        print(f"{name:45s} {dt * 1000:9.1f} ms  {d}")
    zk.unregister()


if __name__ == "__main__":
    report(int(sys.argv[1]) if len(sys.argv) > 1 else 3000)
