"""Pilot extras, step A (device, numpy + PIL; 2026-12-01): the backpack and the other parts BBE's seated figures
carry that ours lacked, posed with the sit animation (all_seat.npz), with faces / UVs from the game geometry, and
their color + normal textures as WebP (from the DDS already unpacked for 0.12.9; missing ones -> race color).
Parts per race were picked by covering the voxels of BBE's seated figure that our figure leaves out (greedy).
Writes <out>/pilot_raw.npz and <out>/tex/*.webp. Step B (bpy): pilot_extras_b.py."""
import sys, os, json
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dec
from textures import is_directx, tex_name

W = os.path.expanduser("~/mnt/NMS_DEV/Claude outputs/work_sous_chefs4_2026-12-01")
DDS = os.path.expanduser("~/mnt/NMS_DEV/Claude outputs/_to_delete/sous_chefs_texture_extract_2026-12-01/rawtex")
EXTRAS = {
    'ANOMALY': ['SUB5Backpack_1'], 'GEK': ['SUB5Backpack_1'], 'KORVAX': ['SUB5Backpack_1'],
    'VYKEEN': ['SUB5Backpack_1'], 'TRAVELLER': ['SUB5Backpack_1'],
    'AUTOPHAGE': ['SUB5Backpack_1', 'SUB1TubeHead', 'B2BaseSkirt'],
    'ARMOURED': ['polySurface663'],
}
BIG = 1024

def mat_maps(material):
    """(color dds, normal dds) named in the raw material .mbin (plain strings), lower case."""
    rel = material.replace('\\', '/').lower()
    path = os.path.join(W, 'game', 'raw', rel)
    data = open(path, 'rb').read()
    names = [s.decode().lower() for s in __import__('re').findall(rb'TEXTURES/[A-Z0-9_./]+\.DDS', data)]
    color = next((n for n in names if not n.endswith(('.normal.dds', '.masks.dds'))), None)
    normal = next((n for n in names if n.endswith('.normal.dds')), None)
    return color, normal

def webp(src, kind, out):
    p = os.path.join(DDS, src)
    if not os.path.isfile(p):
        return None
    im = Image.open(p)
    side = min(BIG, im.size[0])
    name = tex_name(src)
    if kind == 'color':
        im.convert('RGB').resize((side, side), Image.LANCZOS).save(os.path.join(out, name + '.webp'), quality=88, method=6)
    else:
        a = np.asarray(im.convert('RGB')).astype(np.float32) / 255 * 2 - 1
        x, y = a[..., 0], a[..., 1]
        if is_directx(a):
            y = -y
        z = np.sqrt(np.clip(1 - x * x - y * y, 0, 1))
        n = np.stack([x, y, z], -1) * 0.5 + 0.5
        Image.fromarray((n * 255 + 0.5).astype(np.uint8)).resize((side, side), Image.LANCZOS).save(
            os.path.join(out, name + '.webp'), quality=90, method=6)
    return name + '.webp'

FIGS = os.path.expanduser("~/mnt/NMS_DEV/ziggys_kitchen/sous_chefs_figures.npz")

def fits(seat, stand):
    """Per race and pose: s = the shipped figure's height / the raw height of its parts, raw_ymin = the raw feet
    height (game y up). Same measure that fitted the figures, so the extras land in each figure's frame."""
    from sets import SETS
    shipped = np.load(FIGS)
    out = {}
    for race, names in SETS.items():
        out[race] = {}
        for pose, A in (('SEATED', seat), ('STANDING', stand)):
            y = np.concatenate([np.asarray(A[n], dtype=np.float64)[:, 1] for n in names if n in A.files])
            z = shipped[f'{race}_{pose}_v'][:, 2]
            out[race][pose] = dict(s=float((z.max() - z.min()) / (y.max() - y.min())), raw_ymin=float(y.min()))
    return out

def main(out):
    os.makedirs(os.path.join(out, 'tex'), exist_ok=True)
    M = dec.load_meshes(); S = dec.load_streams()
    seat = np.load(os.path.join(W, 'all_seat.npz')); stand = np.load(os.path.join(W, 'all_stand.npz'))
    fit = fits(seat, stand)
    json.dump(fit, open(os.path.join(out, 'fit.json'), 'w'), indent=1)
    res, info = {}, {}
    for part in sorted({p for v in EXTRAS.values() for p in v}):
        d = dec.read_mesh(M[part], S)
        P = np.asarray(seat[part], dtype=np.float64)
        assert len(P) == len(d['p']), part
        res[part + '_PS'] = np.asarray(stand[part], dtype=np.float64)
        c, n = mat_maps(M[part]['MATERIAL'])
        cf = webp(c, 'color', os.path.join(out, 'tex')) if c else None
        nf = webp(n, 'normal', os.path.join(out, 'tex')) if n else None
        res[part + '_P'] = P; res[part + '_F'] = d['f']; res[part + '_UV'] = d['uv'].astype(np.float32)
        info[part] = dict(color=cf, normal=nf, tris=int(len(d['f'])), material=M[part]['MATERIAL'])
        print(part, info[part])
    np.savez_compressed(os.path.join(out, 'pilot_raw.npz'), **res)
    json.dump(dict(extras=EXTRAS, parts=info), open(os.path.join(out, 'pilot_raw.json'), 'w'), indent=1)

if __name__ == '__main__':
    main(sys.argv[1])
