"""Pilot extras, step B (bpy, 2026-12-01): decimate the extra parts, place them in each race's seated-figure frame
(game (x, y, z) -> (x, -z, y), x the figure's height fit s, feet on z = 0 like buildfig2), and write
sous_chefs_pilot_extras.npz: <RACE>_v / _f / _uv / _m / _mats per race + the WebP textures as "tex:<file>" bytes."""
import sys, os, json
import numpy as np, bpy, bmesh
H = sys.argv[sys.argv.index('--') + 1] if '--' in sys.argv else os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[sys.argv.index('--') + 2] if '--' in sys.argv else os.path.join(H, 'sous_chefs_pilot_extras.npz')
raw = np.load(os.path.join(H, 'pilot_raw.npz')); info = json.load(open(os.path.join(H, 'pilot_raw.json')))
fit = json.load(open(os.path.join(H, 'fit.json')))
BUDGET = {'SUB5Backpack_1': 2600, 'polySurface663': 2600, 'SUB1TubeHead': 600, 'B2BaseSkirt': 600}
bpy.ops.wm.read_factory_settings(use_empty=True)

def reduce(P, F, uv, target, weld=0.001):
    me = bpy.data.meshes.new('t'); me.from_pydata(P.tolist(), [], F.tolist())
    ul = me.uv_layers.new(name='UVMap')
    lv = np.empty(len(me.loops), np.int64); me.loops.foreach_get('vertex_index', lv)
    luv = uv[lv].astype(np.float64); luv[:, 1] = 1.0 - luv[:, 1]
    ul.data.foreach_set('uv', luv.ravel()); me.update()
    o = bpy.data.objects.new('t', me); bpy.context.scene.collection.objects.link(o)
    bm = bmesh.new(); bm.from_mesh(me); bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld); bm.to_mesh(me); bm.free()
    ratio = target / max(len(F), 1)
    if ratio < 1:
        m = o.modifiers.new('d', 'DECIMATE'); m.ratio = max(ratio, 0.02)
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); out = bpy.data.meshes.new_from_object(ev)
    out.calc_loop_triangles()
    co = np.empty(len(out.vertices) * 3); out.vertices.foreach_get('co', co)
    nt = len(out.loop_triangles)
    tv = np.empty(nt * 3, np.int64); out.loop_triangles.foreach_get('vertices', tv)
    tl = np.empty(nt * 3, np.int64); out.loop_triangles.foreach_get('loops', tl)
    lu = np.empty(len(out.loops) * 2); out.uv_layers[0].data.foreach_get('uv', lu); lu = lu.reshape(-1, 2)
    tuv = lu[tl].reshape(nt, 3, 2)
    bpy.data.objects.remove(o); bpy.data.meshes.remove(me); bpy.data.meshes.remove(out)
    return co.reshape(-1, 3), tv.reshape(nt, 3), tuv

POSES = (('SEATED', '_P'), ('STANDING', '_PS'))          # pose -> raw array suffix in pilot_raw.npz
parts = {}
for part, d in info['parts'].items():
    for pose, suf in POSES:
        P = raw[part + suf]; P = np.c_[P[:, 0], -P[:, 2], P[:, 1]]       # game -> Blender axes, unscaled
        parts[part, pose] = reduce(P, raw[part + '_F'].astype(np.int64), raw[part + '_UV'], BUDGET.get(part, 1000))
        print(part, pose, 'tris', len(parts[part, pose][1]))
out = {}
for race, names in info['extras'].items():
  for pose, _suf in POSES:
    s, y0 = fit[race][pose]['s'], fit[race][pose]['raw_ymin']
    Ps, Fs, Us, Ms, keys, off = [], [], [], [], [], 0
    for n in names:
        p, f, t = parts[n, pose]
        p = p * s; p[:, 2] -= y0 * s
        d = info['parts'][n]
        key = '%s|%s' % (d['color'] or '', d['normal'] or '')
        if key not in keys: keys.append(key)
        Ps.append(p); Fs.append(f + off); Us.append(t); Ms.append(np.full(len(f), keys.index(key))); off += len(p)
    P = np.concatenate(Ps); F = np.concatenate(Fs); T = np.concatenate(Us); M = np.concatenate(Ms)
    T = T - np.floor(T.mean(1, keepdims=True))
    k = race + '_' + pose
    out[k + '_v'] = P.astype(np.float32); out[k + '_f'] = F.astype(np.uint16); out[k + '_uv'] = T.reshape(-1, 2).astype(np.float16)
    out[k + '_m'] = M.astype(np.uint8); out[k + '_mats'] = np.array(keys)
    print(k, 'extra tris', len(F), 'z', P[:, 2].min().round(3), P[:, 2].max().round(3))
for f in sorted(os.listdir(os.path.join(H, 'tex'))):
    out['tex:' + f] = np.frombuffer(open(os.path.join(H, 'tex', f), 'rb').read(), dtype=np.uint8)
np.savez_compressed(OUT, **out)
print('wrote', OUT, os.path.getsize(OUT))
