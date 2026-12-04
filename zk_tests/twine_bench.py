"""Cooking Twine cable bench (2026-12-02): 1000 devices, ~1500 cables, each binding mode. Prints the cost of moving 100
devices (one depsgraph evaluation) and of a full evaluation, plus driver counts. Counts are exact; times are relative.
ZK_ADDON = the add-on folder named ziggys_kitchen."""
import os, sys, time, random
sys.path.insert(0, os.path.dirname(os.environ["ZK_ADDON"]))
import bpy
import ziggys_kitchen as zk
from ziggys_kitchen import cable_rig as CR, cooking_twine as CT

N_DEV, N_CABLES = int(os.environ.get("N_DEV", 1000)), int(os.environ.get("N_CABLES", 1500))


def run(mode):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    s = CT.settings_of(bpy.context)
    rnd = random.Random(7)
    devs = []
    for i in range(N_DEV):
        o = bpy.data.objects.new("D%d" % i, bpy.data.meshes.new("m%d" % i))
        o["ObjectID"] = "U_TRANSISTOR1"
        o.location = (rnd.uniform(-60, 60), rnd.uniform(-60, 60), rnd.uniform(0, 20))
        sc.collection.objects.link(o)
        devs.append(o)
    bpy.context.view_layer.update()
    doc = CR.load_sockets()
    socks = CT.device_sockets(doc, devs[0], 'POWER')
    made = 0
    t0 = time.perf_counter()
    for i in range(N_CABLES):
        a, b = devs[i % N_DEV], devs[(i * 7 + 1) % N_DEV]
        if a is b:
            continue
        pa, pb = socks[i % 3][0], socks[(i + 1) % 3][0]
        CT.make_cable(bpy.context, 'POWER', mode, a, pa, b, pb)
        made += 1
    t_build = time.perf_counter() - t0
    t0 = time.perf_counter(); bpy.context.view_layer.update(); t_full = time.perf_counter() - t0
    moved = devs[:100]
    ts = []
    for k in range(3):
        for d in moved:
            d.location.x += 0.01
        t0 = time.perf_counter(); bpy.context.view_layer.update(); ts.append(time.perf_counter() - t0)
    drivers = sum(len(o.animation_data.drivers) for o in sc.objects if o.animation_data)
    ctrl = sum(1 for o in sc.objects if o.get("SnapID") == CR.CONTROL_SNAP_ID)
    path = "/tmp/bench_%s.blend" % mode
    bpy.ops.wm.save_as_mainfile(filepath=path)
    t0 = time.perf_counter(); bpy.ops.wm.open_mainfile(filepath=path); t_open = time.perf_counter() - t0
    bpy.context.view_layer.update()
    print("%-6s cables %d controls %d drivers %5d | build %.1fs  full eval %.2fs  move 100 devices %.0f-%.0f ms  open %.1fs  file %.1f MB"
          % (mode, made, ctrl, drivers, t_build, t_full, min(ts) * 1000, max(ts) * 1000, t_open, os.path.getsize(path) / 1e6))


zk.register()
for mode in ("FREE", "LIGHT", "BOUND"):
    run(mode)
