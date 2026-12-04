"""Reader for 3MF packages (3D Manufacturing Format): meshes, build transforms, base colours and
per-triangle texture coordinates with their textures.

Pure Python (no bpy), so it can be tested anywhere. ``read_3mf(path)`` returns a plain dict; the
add-on turns it into Blender objects.  Not supported: slicer-specific paint data, composite
materials, multi-properties, beam lattices, per-vertex colours (a triangle takes the colour of its
first corner).
"""

import os
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import unquote

UNITS = {"micron": 1e-6, "millimeter": 1e-3, "centimeter": 1e-2,
         "inch": 0.0254, "foot": 0.3048, "meter": 1.0}
SKIP_TYPES = {"support", "solidsupport"}
MAX_PART_BYTES = 800 * 1024 ** 2
MAX_TRIANGLES = 30_000_000
MAX_INSTANCES = 20_000
MAX_DEPTH = 16
TILE_STYLES = {"wrap": "REPEAT", "mirror": "MIRROR", "clamp": "EXTEND", "none": "CLIP"}
IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)


class ThreeMFError(ValueError):
    pass


def _local(name):
    return name.rsplit("}", 1)[-1]


def _attr(el, name, default=None):
    """Attribute by local name, whatever its namespace prefix (p:path, m:texid ...)."""
    for k, v in el.attrib.items():
        if _local(k) == name:
            return v
    return default


def _int(text, default=None):
    try:
        return int(text)
    except (TypeError, ValueError):
        return default


def parse_matrix(text):
    """'m00 m01 m02 m10 ... m32' (row vectors, as in the 3MF spec) -> 12 floats."""
    try:
        vals = tuple(float(x) for x in (text or "").split())
    except ValueError:
        return IDENTITY
    return vals if len(vals) == 12 else IDENTITY


def compose(a, b):
    """The transform 'apply a, then b' (row-vector convention)."""
    out = []
    for r in range(3):
        for c in range(3):
            out.append(a[3 * r] * b[c] + a[3 * r + 1] * b[3 + c] + a[3 * r + 2] * b[6 + c])
    for c in range(3):
        out.append(a[9] * b[c] + a[10] * b[3 + c] + a[11] * b[6 + c] + b[9 + c])
    return tuple(out)


def _srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def parse_color(text):
    """'#RRGGBB' or '#RRGGBBAA' (sRGB) -> linear (r, g, b, a)."""
    t = (text or "").strip().lstrip("#")
    try:
        if len(t) == 6:
            t += "FF"
        if len(t) != 8:
            raise ValueError
        r, g, b, a = (int(t[i:i + 2], 16) / 255.0 for i in (0, 2, 4, 6))
    except ValueError:
        return (0.8, 0.8, 0.8, 1.0)
    return (_srgb_to_linear(r), _srgb_to_linear(g), _srgb_to_linear(b), a)


class _Obj:
    __slots__ = ("id", "name", "type", "pid", "pindex", "vertices", "tris", "components")

    def __init__(self):
        self.vertices, self.tris, self.components = [], [], []
        self.pid = self.pindex = None


class _Part:
    def __init__(self, name):
        self.name = name
        self.unit = "millimeter"
        self.title = ""
        self.objects, self.basemats, self.colorgroups = {}, {}, {}
        self.tex2d, self.texgroups = {}, {}
        self.build = []


def _check_xml(data):
    head = data[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in head:
        raise ThreeMFError("3MF model uses a DOCTYPE/ENTITY declaration; refusing to parse it")


def _parse_part(name, data):
    _check_xml(data)
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ThreeMFError("can't read %s: %s" % (name, exc))
    part = _Part(name)
    part.unit = root.attrib.get("unit", "millimeter")
    ntri = 0
    for el in root:
        tag = _local(el.tag)
        if tag == "metadata" and el.attrib.get("name") == "Title":
            part.title = (el.text or "").strip()
        elif tag == "build":
            for item in el:
                if _local(item.tag) == "item":
                    part.build.append((_int(item.attrib.get("objectid")),
                                       parse_matrix(item.attrib.get("transform")),
                                       _attr(item, "path")))
        elif tag == "resources":
            for res in el:
                kind = _local(res.tag)
                rid = _int(res.attrib.get("id"))
                if kind == "basematerials":
                    part.basemats[rid] = [(b.attrib.get("name", "Material"), parse_color(b.attrib.get("displaycolor")))
                                          for b in res if _local(b.tag) == "base"]
                elif kind == "colorgroup":
                    part.colorgroups[rid] = [parse_color(c.attrib.get("color")) for c in res
                                             if _local(c.tag) == "color"]
                elif kind == "texture2d":
                    part.tex2d[rid] = (res.attrib.get("path", ""), res.attrib.get("tilestyleu", "wrap"))
                elif kind == "texture2dgroup":
                    coords = []
                    for c in res:
                        if _local(c.tag) == "tex2coord":
                            try:
                                coords.append((float(c.attrib["u"]), float(c.attrib["v"])))
                            except (KeyError, ValueError):
                                coords.append((0.0, 0.0))
                    part.texgroups[rid] = (_int(res.attrib.get("texid")), coords)
                elif kind == "object":
                    obj = _Obj()
                    obj.id = rid
                    obj.name = res.attrib.get("name") or ""
                    obj.type = res.attrib.get("type", "model")
                    obj.pid = _int(res.attrib.get("pid"))
                    obj.pindex = _int(res.attrib.get("pindex"))
                    for sub in res:
                        st = _local(sub.tag)
                        if st == "mesh":
                            for m in sub:
                                mt = _local(m.tag)
                                if mt == "vertices":
                                    for v in m:
                                        try:
                                            obj.vertices.append((float(v.attrib["x"]), float(v.attrib["y"]),
                                                                 float(v.attrib["z"])))
                                        except (KeyError, ValueError):
                                            obj.vertices.append((0.0, 0.0, 0.0))
                                elif mt == "triangles":
                                    for t in m:
                                        a = t.attrib
                                        try:
                                            obj.tris.append((int(a["v1"]), int(a["v2"]), int(a["v3"]),
                                                             _int(a.get("pid")), _int(a.get("p1")),
                                                             _int(a.get("p2")), _int(a.get("p3"))))
                                        except (KeyError, ValueError):
                                            continue
                                    ntri += len(obj.tris)
                                    if ntri > MAX_TRIANGLES:
                                        raise ThreeMFError("3MF has more than %d triangles" % MAX_TRIANGLES)
                        elif st == "components":
                            for c in sub:
                                if _local(c.tag) == "component":
                                    obj.components.append((_int(c.attrib.get("objectid")),
                                                           parse_matrix(c.attrib.get("transform")),
                                                           _attr(c, "path")))
                    part.objects[rid] = obj
    return part


def _entry(zf, names_lower, path):
    """Zip entry for a 3MF part path ('/3D/Texture/A%20B.png'), or None."""
    for cand in (path, unquote(path)):
        c = cand.lstrip("/")
        if c in zf.NameToInfo:
            return c
        if c.lower() in names_lower:
            return names_lower[c.lower()]
    return None


def _root_model(zf):
    try:
        root = ET.fromstring(zf.read("_rels/.rels"))
        for rel in root:
            if rel.attrib.get("Type", "").lower().endswith("3dmodel"):
                return rel.attrib.get("Target", "").lstrip("/")
    except (KeyError, ET.ParseError):
        pass
    for n in zf.namelist():
        if n.lower().endswith(".model"):
            return n
    raise ThreeMFError("no 3D model part in this 3MF")


def _stem(path):
    return os.path.splitext(posixpath.basename(unquote(path)))[0] or "Texture"


def read_3mf(path):
    """Parse a .3mf into {'title', 'unit_scale', 'instances', 'materials', 'warnings'}."""
    warnings = []
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ThreeMFError("not a valid 3MF (zip) file: %s" % exc)
    with zf:
        names_lower = {n.lower(): n for n in zf.namelist()}
        parts = {}

        def load(entry):
            if entry not in parts:
                info = zf.getinfo(entry)
                if info.file_size > MAX_PART_BYTES:
                    raise ThreeMFError("%s is larger than %d MB" % (entry, MAX_PART_BYTES >> 20))
                parts[entry] = _parse_part(entry, zf.read(entry))
            return parts[entry]

        root_entry = _entry(zf, names_lower, _root_model(zf))
        if root_entry is None:
            raise ThreeMFError("the model part named in the 3MF is missing")
        root = load(root_entry)
        scale = UNITS.get(root.unit.lower())
        if scale is None:
            warnings.append("unknown unit %r, taking millimeters" % root.unit)
            scale = UNITS["millimeter"]

        materials, instances = {}, []

        def material_for(part, pid, index):
            if pid in part.texgroups:
                texid, _coords = part.texgroups[pid]
                tex = part.tex2d.get(texid)
                if tex is None:
                    return None
                entry = _entry(zf, names_lower, tex[0])
                if entry is None:
                    warnings.append("texture %s is not in the package" % tex[0])
                    return None
                key = ("tex", part.name, pid)
                materials.setdefault(key, {"name": _stem(tex[0]), "color": (1.0, 1.0, 1.0, 1.0),
                                           "texture": entry, "tile": TILE_STYLES.get(tex[1].lower(), "REPEAT")})
                return key
            if pid in part.basemats and part.basemats[pid]:
                bases = part.basemats[pid]
                i = index if index is not None and 0 <= index < len(bases) else 0
                key = ("base", part.name, pid, i)
                materials.setdefault(key, {"name": bases[i][0], "color": bases[i][1], "texture": None, "tile": "REPEAT"})
                return key
            if pid in part.colorgroups and part.colorgroups[pid]:
                cols = part.colorgroups[pid]
                i = index if index is not None and 0 <= index < len(cols) else 0
                key = ("color", part.name, pid, i)
                c = cols[i]
                materials.setdefault(key, {"name": "Color_%02X%02X%02X" % tuple(
                    int(round(min(max(x, 0.0), 1.0) ** (1 / 2.2) * 255)) for x in c[:3]),
                    "color": c, "texture": None, "tile": "REPEAT"})
                return key
            return None

        def emit(part, obj, matrix, name):
            if obj.type in SKIP_TYPES:
                return
            if obj.vertices and obj.tris:
                m = compose(matrix, (scale, 0, 0, 0, scale, 0, 0, 0, scale, 0, 0, 0))
                verts = [(x * m[0] + y * m[3] + z * m[6] + m[9],
                          x * m[1] + y * m[4] + z * m[7] + m[10],
                          x * m[2] + y * m[5] + z * m[8] + m[11]) for x, y, z in obj.vertices]
                nv = len(verts)
                tris, keys, uvs = [], [], []
                for v1, v2, v3, pid, p1, p2, p3 in obj.tris:
                    if not (0 <= v1 < nv and 0 <= v2 < nv and 0 <= v3 < nv) or v1 == v2 or v2 == v3 or v1 == v3:
                        continue
                    tpid = pid if pid is not None else obj.pid
                    i1 = p1 if p1 is not None else obj.pindex
                    key = material_for(part, tpid, i1)
                    uv = (0.0,) * 6
                    if key is not None and key[0] == "tex":
                        coords = part.texgroups[tpid][1]
                        i2 = p2 if p2 is not None else i1
                        i3 = p3 if p3 is not None else i1
                        try:
                            uv = coords[i1] + coords[i2] + coords[i3]
                        except (IndexError, TypeError):
                            uv = (0.0,) * 6
                    tris.append((v1, v2, v3))
                    keys.append(key)
                    uvs.extend(uv)
                if tris:
                    instances.append({"name": obj.name or name or "%s_%s" % (root.title or "3MF", obj.id),
                                      "vertices": verts, "triangles": tris, "keys": keys, "uvs": uvs})
                    if len(instances) > MAX_INSTANCES:
                        raise ThreeMFError("3MF has more than %d mesh instances" % MAX_INSTANCES)

        def walk(part, obj, matrix, depth, name):
            if depth > MAX_DEPTH:
                warnings.append("components nested too deeply; the rest was skipped")
                return
            emit(part, obj, matrix, name)
            for cid, cmat, cpath in obj.components:
                target = part
                if cpath:
                    ce = _entry(zf, names_lower, cpath)
                    if ce is None:
                        warnings.append("component part %s is missing" % cpath)
                        continue
                    target = load(ce)
                child = target.objects.get(cid)
                if child is None:
                    continue
                walk(target, child, compose(cmat, matrix), depth + 1, child.name or name)

        items = root.build or [(oid, IDENTITY, None) for oid in root.objects]
        for oid, matrix, ipath in items:
            target = root
            if ipath:
                ie = _entry(zf, names_lower, ipath)
                if ie is None:
                    continue
                target = load(ie)
            obj = target.objects.get(oid)
            if obj is not None:
                walk(target, obj, matrix, 0, obj.name)
        if not root.build:
            warnings.append("no build section: imported every object")
    return {"title": root.title, "unit_scale": scale, "instances": instances,
            "materials": materials, "warnings": warnings}


def extract_textures(zip_path, entries, dest):
    """Write the given texture entries under dest (no path escapes). Returns {entry: file path}."""
    out = {}
    dest_real = os.path.realpath(dest)
    with zipfile.ZipFile(zip_path) as zf:
        for entry in entries:
            parts = [p for p in re.split(r"[\\/]", unquote(entry)) if p not in ("", ".")]
            if not parts or ".." in parts:
                continue
            target = os.path.realpath(os.path.join(dest_real, *parts))
            if os.path.commonpath([dest_real, target]) != dest_real:
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(entry) as src, open(target, "wb") as fh:
                fh.write(src.read())
            out[entry] = target
    return out
