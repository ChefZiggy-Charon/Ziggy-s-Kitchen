"""Sous Chefs head pictures for the pilot card's race chips (bpy, 2026-12-01; user: "use just the heads").
The top of each STANDING figure (triangles whose lowest corner is above the head cut, near the middle) rendered
by the add-on's own software preview (3/4 view, textures), 128 px. Writes sous_chefs_heads.npz next to the add-on:
<RACE> = uint8 RGBA (rows bottom first) + "source" (figures npz : pack : extras md5[:8])."""
import sys, os, hashlib, tempfile
import numpy as np, bpy
ADDON = sys.argv[sys.argv.index('--') + 1]
sys.path.insert(0, os.path.dirname(ADDON))
import ziggys_kitchen as zk
from ziggys_kitchen import sous_chefs as S
CUT = {'GEK': 0.30, 'VYKEEN': 0.34}         # metres below the top of the head
HALF_W = {'VYKEEN': 0.20}                    # keep the shoulder pads out
SIZE = 128
bpy.ops.wm.read_factory_settings(use_empty=True); zk.register()
tmp = tempfile.mkdtemp(); S.library_dir = lambda: tmp
md5 = lambda p: hashlib.md5(open(p, 'rb').read()).hexdigest()[:8]
out = {"source": np.array(":".join(md5(os.path.join(ADDON, f)) for f in (S.FIGURES_FILE, S.TEXTURE_ARCHIVE, S.PILOT_EXTRAS_FILE)))}
for rid, *_ in S.RACES:
    full = S.shared_mesh(rid, S.STANDING)
    co = np.empty(len(full.vertices) * 3); full.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    top = co[:, 2].max(); cut = top - CUT.get(rid, 0.28)
    import bmesh
    bm = bmesh.new(); bm.from_mesh(full)
    hw = HALF_W.get(rid, 0.26); up = co[co[:, 2] > cut]
    cx, cy = np.median(up[:, 0]), np.median(up[:, 1])
    gone = [f for f in bm.faces if min(v.co.z for v in f.verts) < cut or max(abs(v.co.x - cx) for v in f.verts) > hw
            or max(abs(v.co.y - cy) for v in f.verts) > 0.24]
    bmesh.ops.delete(bm, geom=gone, context='FACES')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    head = bpy.data.meshes.new(rid + "_head"); bm.to_mesh(head); bm.free()
    for m in full.materials: head.materials.append(m)
    for k in ("zk_source", "zk_data"):
        if k in full: head[k] = full[k]
    px = np.asarray(S.preview_pixels(head, S.RACE_BY_ID[rid][2], SIZE, yaw_deg=200.0), dtype=np.float32).reshape(SIZE, SIZE, 4)
    out[rid] = (np.clip(px, 0, 1) * 255 + 0.5).astype(np.uint8)
    print(rid, len(head.polygons), 'tris')
dst = os.path.join(ADDON, 'sous_chefs_heads.npz')
np.savez_compressed(dst, **out); print(dst, os.path.getsize(dst))
