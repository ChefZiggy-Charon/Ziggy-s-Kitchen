"""Sous Chef figures with UVs and per-part materials (bpy). Successor of buildfig.py (2026-12-01, textures).
Writes figures.npz: <RACE>_<POSE>_v (float32 m), _f (uint16 tris), _uv (float16, 3 per tri, Blender v up,
each tri shifted by a whole number so it sits near 0..1; textures repeat), _m (uint8 slot per tri),
_mats (str: texture key per slot = "<color file>|<normal file>")."""
import sys, os, json
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(H, 'sous_chef_figures'))
import numpy as np, bpy, bmesh
from sets import SETS
U = "/mnt/user-data/uploads/NMS_DEV/Claude outputs/work_sous_chefs4_2026-12-01/"
SEAT = np.load(U + 'all_seat.npz'); STAND = np.load(U + 'all_stand.npz'); FACES = np.load(U + 'all_faces.npz')
UV = np.load(os.path.join(H, 'all_uv.npz'))
TEX = json.load(open(os.path.join(H, 'tex_webp', 'textures.json')))['parts']
TARGET = 7200
EXT = {'ANOMALY': (1.986, 1.585), 'GEK': (1.446, 1.250), 'KORVAX': (1.960, 1.567), 'VYKEEN': (2.066, 1.643),
       'TRAVELLER': (1.952, 1.548), 'AUTOPHAGE': (1.954, 1.563), 'ARMOURED': (1.979, 1.611)}
WELD = {'ARMOURED': 0.002}
bpy.ops.wm.read_factory_settings(use_empty=True)

def reduce(P, F, uv, ratio, weld):
    me = bpy.data.meshes.new('t'); me.from_pydata(P.tolist(), [], F.tolist())
    ul = me.uv_layers.new(name='UVMap')
    lv = np.empty(len(me.loops), np.int64); me.loops.foreach_get('vertex_index', lv)
    luv = uv[lv].astype(np.float64); luv[:, 1] = 1.0 - luv[:, 1]          # game v down -> Blender v up
    ul.data.foreach_set('uv', luv.ravel()); me.update()
    o = bpy.data.objects.new('t', me); bpy.context.scene.collection.objects.link(o)
    bm = bmesh.new(); bm.from_mesh(me); bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld); bm.to_mesh(me); bm.free()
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

def build(race, pose):
    A = SEAT if pose == 'SEATED' else STAND
    names = [n for n in SETS[race] if n in A.files]
    ratio = TARGET / sum(len(FACES[n]) for n in names)
    Ps, Fs, Us, Ms, keys, off = [], [], [], [], [], 0
    for n in names:
        P = np.asarray(A[n], dtype=np.float64); P = np.c_[P[:, 0], -P[:, 2], P[:, 1]]
        F = FACES[n].astype(np.int64)
        r = min(1.0, max(ratio, 40 / max(len(F), 1)))
        p, f, t = reduce(P, F, UV[n], r, WELD.get(race, 0.001))
        key = '%s|%s' % (TEX[n]['color'] or '', TEX[n]['normal'] or '')
        if key not in keys: keys.append(key)
        Ps.append(p); Fs.append(f + off); Us.append(t); Ms.append(np.full(len(f), keys.index(key))); off += len(p)
    P = np.concatenate(Ps); F = np.concatenate(Fs); T = np.concatenate(Us); M = np.concatenate(Ms)
    T = T - np.floor(T.mean(1, keepdims=True))      # whole-number shift per tri (textures repeat)
    h = P[:, 2].max() - P[:, 2].min(); s = EXT[race][0 if pose == 'STANDING' else 1] / h
    P = P * s; P[:, 2] -= P[:, 2].min()
    return P.astype(np.float32), F.astype(np.uint16), T.reshape(-1, 2).astype(np.float16), M.astype(np.uint8), np.array(keys), s

if __name__ == '__main__':
    out = {}
    for race in SETS:
        for pose in ('SEATED', 'STANDING'):
            P, F, T, M, K, s = build(race, pose); k = f'{race}_{pose}'
            out[k + '_v'] = P; out[k + '_f'] = F; out[k + '_uv'] = T; out[k + '_m'] = M; out[k + '_mats'] = K
            print(k, 'tris', len(F), 'slots', len(K), 'uv', T.min(0), T.max(0), flush=True)
    np.savez_compressed(os.path.join(H, 'figures.npz'), **out)
    print('size', os.path.getsize(os.path.join(H, 'figures.npz')))
