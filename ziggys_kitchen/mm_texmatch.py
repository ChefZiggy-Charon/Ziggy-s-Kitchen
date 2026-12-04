"""Pure-Python texture classification and matching (no bpy import).

Kept separate from the Blender code so it can be unit-tested outside Blender.
"""
import os
import re
from collections import defaultdict

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".bmp",
              ".exr", ".webp", ".hdr", ".dds"}

# Folders whose images are previews/renders, not material textures.
EXCLUDED_DIRS = {"render", "renders", "preview", "previews", "screenshot",
                 "screenshots", "thumb", "thumbs", "thumbnail", "thumbnails",
                 "reference", "references", "docs", "documentation", "promo"}

# Folder names that carry no material identity ("Textures/Metallic-Roughness/...").
GENERIC_DIRS = {"textures", "texture", "tex", "maps", "map", "images", "image",
                "img", "materials", "material", "metallicroughness",
                "metalrough", "metalnessroughness", "specularglossiness",
                "specgloss", "pbr", "mr", "sg", "metallic", "specular",
                "1k", "2k", "4k", "8k", "16k", "source", "export", "exports"}

# Words in material / texture names that say nothing about identity.
STOP_TOKENS = {"mat", "material", "mtl", "implementation", "imp", "default",
               "tex", "texture", "textures", "lambert", "shader", "mesh",
               "model", "def", "mixed", "merged", "combined"}

# Trailing name fragments that are flags/resolutions, not texture types.
FLAG_TOKENS = {"dx", "directx", "gl", "opengl", "srgb", "raw", "linear",
               "tex", "map", "1k", "2k", "4k", "8k", "16k", "lod0", "lod1",
               "merged", "combined"}

# Words that may follow the type word to name a variant of the same map
# ('LightCycleSam_color_BLUE_light.png' = the blue colour scheme; 0.11.24, sams-lightcycle).
VARIANT_TOKENS = {"red", "blue", "green", "yellow", "orange", "purple", "violet", "pink", "white",
                  "black", "grey", "gray", "brown", "cyan", "magenta", "teal", "gold", "silver",
                  "light", "dark", "bright", "alt", "var", "variant", "version", "clean", "dirty",
                  "worn", "new", "old", "a", "b", "c", "v"}

# keyword -> (slot, rank).  Lower rank wins when a set has several candidates.
KEYWORDS = {}


def _kw(slot, rank, *words):
    for w in words:
        KEYWORDS[w] = (slot, rank)


_kw("base", 0, "basecolor", "basecolour", "albedo", "basecolormap",
    "albedotransparency", "diffusecolor", "basecol")
_kw("base", 1, "color", "colour", "col", "bc")
_kw("base", 2, "diffuse", "diff", "dif")
_kw("metal", 0, "metallic", "metalness", "metal", "met", "metalic")
_kw("rough", 0, "roughness", "rough", "rgh", "rou")
_kw("gloss", 0, "glossiness", "gloss", "glos", "smoothness", "smooth")
_kw("spec", 0, "specular", "spec", "specularcolor")
_kw("normal", 0, "normal", "normalmap", "nrm", "nor", "norm", "nm",
    "normalgl", "normaldx")
_kw("height", 0, "height", "heightmap", "displacement", "disp", "displace")
_kw("bump", 0, "bump", "bumpmap")
_kw("ao", 0, "ao", "ambientocclusion", "occlusion", "occ", "ambient")
_kw("emit", 0, "emissive", "emission", "emit", "glow", "illumination",
    "illum", "selfillum", "emissivecolor")
_kw("opacity", 0, "opacity", "alpha", "transparency", "opac", "cutout")
_kw("orm", 0, "orm", "arm", "occlusionroughnessmetallic",
    "ambientocclusionroughnessmetallic")
_kw("mr", 0, "metallicroughness", "metalnessroughness", "metalrough")
# Unity: metallic in R, smoothness in A of one image
_kw("ms", 0, "metallicsmoothness", "metalsmoothness", "metallicsmooth", "metalnesssmoothness")

# Single-letter suffixes (T_Hull_N, Hull_D ...). Too ambiguous alone (Panel_R = right panel),
# so scan_textures only accepts them next to evidence that the folder holds a texture set.
SHORT_SLOTS = {"n": ("normal", 1), "d": ("base", 2), "r": ("rough", 1),
               "m": ("metal", 1), "e": ("emit", 1)}

_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


_WHOLE = re.compile(r"(srgb|opengl|directx|\d{1,2}k)", re.I)
_ATOMIC = re.compile(r"(srgb|opengl|directx|(?<![A-Za-z0-9])\d{1,2}k(?![A-Za-z0-9]))", re.I)


def tokenize(text):
    text = _ATOMIC.sub(lambda m: "_" + m.group(1).lower() + "_", text)
    toks = []
    for part in re.split(r"[^A-Za-z0-9]+", text):
        if _WHOLE.fullmatch(part):
            toks.append(part.lower())
        else:
            toks.extend(t.lower() for t in _CAMEL.findall(part))
    return toks


def _stem_word(t):
    if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
        return t[:-1]
    return t


def norm_tokens(tokens):
    """Drop digits/stop words and de-plural so 'Blasters' matches 'blaster'."""
    out = []
    for t in tokens:
        if t.isdigit() or t in STOP_TOKENS or re.fullmatch(r"\d{1,2}k", t):
            continue
        out.append(_stem_word(t))
    return tuple(out)


def classify(stem):
    """Return (slot, rank, prefix_tokens, flip_flag) or None.

    flip_flag: True = DirectX normal, False = OpenGL normal, None = unknown.
    """
    tokens = tokenize(stem)
    flip = None
    while tokens and (tokens[-1] in FLAG_TOKENS or tokens[-1].isdigit()):
        t = tokens.pop()
        if t in ("dx", "directx"):
            flip = True
        elif t in ("gl", "opengl"):
            flip = False
    for n in (3, 2, 1):
        if len(tokens) >= n:
            joined = "".join(tokens[-n:])
            hit = KEYWORDS.get(joined)
            if hit:
                if joined == "normaldx":
                    flip = True
                elif joined == "normalgl":
                    flip = False
                return hit[0], hit[1], tokens[:-n], flip
    # A type word followed only by variant words: 'Hull_color_BLUE_light', 'Hull_normal_dark_2'.
    for i in range(len(tokens) - 1, 0, -1):
        tail = tokens[i:]
        if not all(t in VARIANT_TOKENS or t.isdigit() or re.fullmatch(r"v\d+", t) for t in tail):
            continue
        for n in (3, 2, 1):
            if i - n >= 0:
                joined = "".join(tokens[i - n:i])
                hit = KEYWORDS.get(joined)
                if hit and hit[0] in ("base", "normal", "rough", "metal", "emit", "ao", "spec", "gloss",
                                      "height", "opacity"):
                    return hit[0], hit[1] + 1, tokens[:i - n], flip     # a variant ranks after the plain map
    return None


class TexFile:
    __slots__ = ("path", "rel", "slot", "rank", "prefix", "flip", "size",
                 "dir_tokens", "specgloss_path", "nums")

    def __repr__(self):
        return "<TexFile %s %s>" % (self.slot, self.rel)


def _split_rel(rel):
    return [p for p in re.split(r"[\\/]", rel) if p]


def meaningful_dir_tokens(parts):
    """Tokens of the deepest folder name that identifies a material."""
    for d in reversed(parts):
        toks = tokenize(d)
        if "".join(toks) in GENERIC_DIRS:
            continue
        nt = norm_tokens(toks)
        if nt:
            return nt
    return ()


def _make_tf(full, dparts, fn, slot, rank, prefix_tokens, flip):
    tf = TexFile()
    tf.path = full
    tf.rel = "/".join(dparts + [fn])
    tf.slot, tf.rank, tf.flip = slot, rank, flip
    tf.prefix = norm_tokens(prefix_tokens)
    # 'Material__2_*' vs 'Material__3_*': when nothing but a number names the set, keep the number
    tf.nums = tuple(t for t in prefix_tokens if t.isdigit()) if not tf.prefix else ()
    tf.dir_tokens = meaningful_dir_tokens(dparts)
    tf.specgloss_path = any(
        "".join(tokenize(d)) in ("specularglossiness", "specgloss", "sg")
        for d in dparts)
    try:
        tf.size = os.path.getsize(full)
    except OSError:
        tf.size = 0
    return tf


def _trim_flags(stem):
    tokens = tokenize(stem)
    while tokens and (tokens[-1] in FLAG_TOKENS or tokens[-1].isdigit()):
        tokens.pop()
    return tokens


def _short_pass(pending, classified):
    """Second pass over images whose name has no type word.

    - 'T_Hull_N', 'T_Hull_D' ...: a trailing n/d/r/m/e counts when the same folder and name
      prefix also holds a recognised texture, a bare-named sibling, or at least two letters
      including n (so 'Panel_L' / 'Panel_R' is never read as a roughness map).
    - 'Hull.png' next to 'Hull_N.png' / 'Hull_normal.png': the bare name is the base color.
    """
    groups = defaultdict(lambda: {"short": [], "bare": [], "strict": 0})
    for tf in classified:
        groups[(os.path.dirname(tf.path), tf.prefix)]["strict"] += 1
    for item in pending:
        toks = _trim_flags(item["stem"])
        if not toks:
            continue
        if len(toks) > 1 and toks[-1] in SHORT_SLOTS:
            key = (item["dir"], norm_tokens(toks[:-1]))
            if key[1]:
                groups[key]["short"].append((item, toks[-1], toks[:-1]))
        bare_key = (item["dir"], norm_tokens(toks))
        if bare_key[1]:
            groups[bare_key]["bare"].append(item)
    out = []
    taken = set()
    for (_d, prefix), g in groups.items():
        letters = {l for _i, l, _p in g["short"]}
        anchored = bool(g["strict"] or g["bare"] or ("n" in letters and len(letters) >= 2))
        accepted = []
        if anchored:
            for item, letter, ptoks in g["short"]:
                slot, rank = SHORT_SLOTS[letter]
                accepted.append(slot)
                out.append(_make_tf(item["full"], item["dparts"], item["fn"], slot, rank, ptoks, None))
                taken.add(item["full"])
        have_base = bool(g["strict"] and any(tf.slot == "base" for tf in classified
                                             if (os.path.dirname(tf.path), tf.prefix) == (_d, prefix))) \
            or "base" in accepted
        if g["bare"] and (g["strict"] or accepted) and not have_base:
            item = g["bare"][0]
            if item["full"] not in taken:
                out.append(_make_tf(item["full"], item["dparts"], item["fn"], "base", 3,
                                    _trim_flags(item["stem"]), None))
                taken.add(item["full"])
    return out


def scan_textures(root):
    """Walk root and return (classified TexFile list, all image paths)."""
    classified, all_images, pending = [], [], []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        dparts = [] if rel_dir == "." else _split_rel(rel_dir)
        if any("".join(tokenize(d)) in EXCLUDED_DIRS for d in dparts):
            continue
        for fn in sorted(filenames):
            stem, ext = os.path.splitext(fn)
            if ext.lower() not in IMAGE_EXTS:
                continue
            full = os.path.join(dirpath, fn)
            all_images.append(full)
            hit = classify(stem)
            if not hit:
                pending.append({"stem": stem, "full": full, "dir": dirpath,
                                "dparts": dparts, "fn": fn})
                continue
            slot, rank, ptoks, flip = hit
            classified.append(_make_tf(full, dparts, fn, slot, rank, ptoks, flip))
    classified.extend(_short_pass(pending, classified))
    return classified, all_images


class TexSet:
    """All textures that share one name prefix, e.g. '..._Hull_*'."""

    def __init__(self, key, tokens, nums=()):
        self.key = key
        self.tokens = tokens          # identity tokens used for matching
        self.nums = nums              # numbers in the prefix, e.g. ('2',) for Material__2_*
        self.slots = defaultdict(list)
        self.dir = ""
        self.used = False

    def add(self, tf):
        self.slots[tf.slot].append(tf)
        if not self.dir:
            self.dir = os.path.dirname(tf.path)

    def best(self, slot):
        c = self.slots.get(slot)
        if not c:
            return None
        return sorted(c, key=lambda t: (t.rank, t.specgloss_path, -t.size,
                                        len(t.rel)))[0]

    def label(self):
        if self.tokens:
            return " ".join(self.tokens + self.nums)
        return ("number " + " ".join(self.nums)) if self.nums else "(unnamed)"

    def usable(self):
        return any(s in self.slots for s in
                   ("base", "normal", "rough", "gloss", "metal", "orm", "mr", "ms"))


def build_sets(files):
    sets = {}
    for tf in files:
        tokens = tf.prefix if tf.prefix else tf.dir_tokens
        key = tf.prefix if tf.prefix else ("dir",) + tf.dir_tokens
        if not tokens:
            key = ("root",)
        key = key + (("#",) + tf.nums if tf.nums else ())
        s = sets.get(key)
        if s is None:
            s = sets[key] = TexSet(key, tokens, tf.nums)
        s.add(tf)
    return _merge_unnamed(_drop_duplicate_sets([s for s in sets.values() if s.usable()]))


def _merge_unnamed(sets):
    """A set with no name at all (a loose 'NormalMap.png' at the pack's root) beside exactly one
    named set, holding only maps that set lacks, belongs to it (0.11.24, sams-lightcycle: the
    colour maps were named, the normal map was not)."""
    root = [s for s in sets if s.key == ("root",)]
    named = [s for s in sets if s.key != ("root",)]
    if len(root) != 1 or len(named) != 1 or set(root[0].slots) & set(named[0].slots):
        return sets
    for slot, fl in root[0].slots.items():
        for tf in fl:
            named[0].slots[slot].append(tf)
    return named


def _signature(tset):
    return frozenset((slot, os.path.splitext(os.path.basename(tf.path))[0].lower())
                     for slot, fl in tset.slots.items() for tf in fl)


def _drop_duplicate_sets(sets):
    """Packs often ship the same maps twice (textures/ and a nested source zip).
    Two sets holding the same file names are one set; keep the deepest folder."""
    keep = {}
    for s in sets:
        sig = _signature(s)
        old = keep.get(sig)
        if old is None or len(_split_rel(s.dir)) > len(_split_rel(old.dir)):
            keep[sig] = s
    return [s for s in sets if keep[_signature(s)] is s]


def _name_key(name):
    return re.sub(r"[\s_\-]+", "_", name.lower())


def name_index(all_images):
    """lowercase basename and stem -> [paths], for relinking missing images.

    Also indexed with spaces/dashes/underscores treated alike ('energy beam alpha.jpg' = 'energy_beam_alpha.jpg')."""
    idx = defaultdict(list)
    for p in all_images:
        base = os.path.basename(p).lower()
        stem = os.path.splitext(base)[0]
        for k in (base, stem, "~" + _name_key(base), "~" + _name_key(stem)):
            if p not in idx[k]:
                idx[k].append(p)
    return idx


def index_lookup(idx, raw_path):
    base = re.split(r"[\\/]", raw_path)[-1].lower()
    stem = os.path.splitext(base)[0]
    for k in (base, stem, "~" + _name_key(base), "~" + _name_key(stem)):
        if idx.get(k):
            return idx[k]
    return []


def _shared_depth(a, b):
    pa = _split_rel(os.path.normpath(a))
    pb = _split_rel(os.path.normpath(b))
    n = 0
    for x, y in zip(pa, pb):
        if x != y:
            break
        n += 1
    return n


def pick_nearest(paths, near_dir):
    if not paths:
        return None
    if len(paths) == 1 or not near_dir:
        return paths[0]
    return sorted(paths, key=lambda p: -_shared_depth(os.path.dirname(p),
                                                     near_dir))[0]


def _score(name, tset):
    clean = re.sub(r"\.\d{3}$", "", name)
    raw = tokenize(clean)
    mt = set(norm_tokens(raw))
    nums = tuple(t for t in raw if t.isdigit())
    if not mt:
        # 'Material #2' / 'Material__2_*': nothing but a number tells them apart
        return 1.0 if nums and tset.nums == nums and not tset.tokens else 0.0
    st = set(tset.tokens)
    inter = mt & st
    cover = len(inter) / len(mt)
    if cover <= 0.5:
        return 0.0
    score = cover + 0.25 * (len(inter) / max(len(st), 1))
    if nums and tset.nums:
        score = score + 0.3 if nums == tset.nums else score * 0.5
    return score


def loose_set(mat_name, loose_paths, taken=()):
    """Textures whose file name starts with the material's name but has no type word.

    'skin_Anakin_Skywalker.png' for material 'Skin' is its base color; 'skinE.png' (name plus one
    of n/d/r/m/e) is that slot. Returns a TexSet or None. Images the caller already used are skipped.
    """
    clean = re.sub(r"\.\d{3}$", "", mat_name)
    mt = norm_tokens(tokenize(clean))
    if not mt or sum(len(x) for x in mt) < 3:
        return None
    ms = set(mt)
    tset = TexSet(("loose",) + mt, mt)
    for path in loose_paths:
        if path in taken:
            continue
        fn = os.path.basename(path)
        toks = _trim_flags(os.path.splitext(fn)[0])
        if len(toks) > 1 and toks[-1] in SHORT_SLOTS and set(norm_tokens(toks[:-1])) == ms:
            slot, rank = SHORT_SLOTS[toks[-1]]
            tset.add(_make_tf(path, [], fn, slot, rank, toks[:-1], None))
            continue
        nt = norm_tokens(toks)
        if nt and nt[0] in ms and ms <= set(nt):
            tset.add(_make_tf(path, [], fn, "base", 4, toks, None))
    return tset if tset.usable() or tset.slots else None


def match_material(mat_name, extra_names, sets, model_dir=""):
    """Best TexSet for a material -> (set, score) or (None, 0)."""
    best, best_score = None, 0.0
    for tset in sets:
        s = _score(mat_name, tset)
        for extra in extra_names:
            s = max(s, 0.9 * _score(extra, tset))
        if s <= 0:
            continue
        if model_dir and tset.dir:
            s += 0.01 * _shared_depth(model_dir, tset.dir)
        if s > best_score:
            best, best_score = tset, s
    return best, best_score
