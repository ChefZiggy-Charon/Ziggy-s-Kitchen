"""Sous Chef figures: game color + normal textures -> small WebP files for the add-on (dev only).

Reads the decoded DDS files (BC1/BC7 color, BC5 normal) listed by each part's material, writes
<name>.webp (color, sRGB) and <name>_n.webp (tangent normal, OpenGL / Blender convention: Z rebuilt
from the two stored channels, green flipped where the map tests as DirectX).
Usage: python textures.py <dds root> <part_mats.json> <material mxml dir> <out dir>
"""
import sys, os, json, glob, re
import numpy as np
from PIL import Image

BIG = 2048   # longest side for the main body textures (never above the source)
SMALL = 512   # gloves, boots, belts, necks, wrists, eyes
SMALL_KEYS = ('glove', 'boot', 'belt', 'neck', 'wrist', 'eye', 'hands', 'feet', 'hood')
Q_COLOR, Q_NORMAL = 88, 90

def tex_name(path):
    return os.path.basename(path).lower().replace('.dds', '').replace('.', '_')

def material_maps(mxml):
    txt = open(mxml, encoding='utf-8').read()
    out = {}
    for m in re.finditer(r'name="Name" value="(g\w+Map)" />\s*<Property name="Map" value="([^"]+)"', txt):
        out[m.group(1)] = m.group(2).lower()
    return out

def is_directx(n):
    nx = n[..., 0]; ny = n[..., 1]
    def curl(gx, gy):
        return np.abs(np.gradient(gy, axis=1) - np.gradient(gx, axis=0)).mean()
    return curl(-nx, -ny) < curl(-nx, ny)

def size_for(name, src):
    side = SMALL if any(k in name for k in SMALL_KEYS) else BIG
    return min(side, src)

def main(root, mats_json, mxml_dir, out):
    os.makedirs(out, exist_ok=True)
    pm = json.load(open(mats_json))
    table = {}   # material file -> {color, normal}
    for part, mat in pm['mats'].items():
        mat = mat.replace('\\', '/')
        mx = os.path.join(mxml_dir, os.path.basename(mat).lower().replace('.mbin', '.MXML'))
        maps = material_maps(mx)
        table[part] = dict(material=os.path.basename(mat).lower().replace('.material.mbin', ''),
                           color=maps.get('gDiffuseMap'), normal=maps.get('gNormalMap'))
    done = {}
    for part, t in sorted(table.items()):
        for kind in ('color', 'normal'):
            src = t[kind]
            if not src or src in done:
                continue
            im = Image.open(os.path.join(root, src))
            name = tex_name(src)
            side = size_for(name, im.size[0])
            if kind == 'color':
                im = im.convert('RGB').resize((side, side), Image.LANCZOS)
                im.save(os.path.join(out, name + '.webp'), quality=Q_COLOR, method=6)
                done[src] = dict(file=name + '.webp', side=side)
            else:
                a = np.asarray(im.convert('RGB')).astype(np.float32) / 255 * 2 - 1
                dx = is_directx(a)
                x, y = a[..., 0], a[..., 1]
                if dx:
                    y = -y
                z = np.sqrt(np.clip(1 - x * x - y * y, 0, 1))
                n = np.stack([x, y, z], -1) * 0.5 + 0.5
                im = Image.fromarray((n * 255 + 0.5).astype(np.uint8)).resize((side, side), Image.LANCZOS)
                im.save(os.path.join(out, name + '.webp'), quality=Q_NORMAL, method=6)
                done[src] = dict(file=name + '.webp', side=side, directx=bool(dx))
    parts = {p: dict(material=t['material'],
                     color=done[t['color']]['file'] if t['color'] else None,
                     normal=done[t['normal']]['file'] if t['normal'] else None) for p, t in table.items()}
    json.dump(dict(parts=parts, files=done), open(os.path.join(out, 'textures.json'), 'w'), indent=1)
    total = sum(os.path.getsize(os.path.join(out, d['file'])) for d in done.values())
    print(len(done), 'files', round(total / 1e6, 2), 'MB')
    print('directx normals:', [d['file'] for d in done.values() if d.get('directx')])

if __name__ == '__main__':
    main(*sys.argv[1:5])
