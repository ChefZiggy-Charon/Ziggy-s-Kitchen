"""The Pass: push the ship in Blender to a No Man's Sky save in one click.

The target (account, save slot and ship) is stored in the .blend, so the
edit -> push -> check in game loop needs no reselecting. Steam saves only.

Pieces
- Save files: .hg files are JSON with scrambled ("save-style") keys, cut into
  512 KB blocks, each LZ4-compressed behind a 16-byte header. Reading works
  without the lz4 package (pure Python fallback); writing needs it.
- Target: found in the save by identity (type + user_data + name for a ship,
  type + name + galactic address for a base), never by list position.
- Push ("Order Up!"): parts from the adapter (the installed Base Builder's own
  serialiser when found, else ObjectID + matrix_world), both files of the slot
  prepared in memory, backed up, written older first, rolled back on failure,
  then the newest is read back and its part count checked.
- Hidden parts are left out unless "Push hidden parts" is on; a red line above
  the button says how many.
- Import / export: from the target save, the clipboard or a file (.json, .txt,
  .nmsship); to the clipboard or a file, readable or save-style keys.
"""

import json
import math
import os
import re
import shutil
import struct
import sys
import time
import zipfile
from pathlib import Path

import bpy
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, IntProperty,
                       StringProperty)
from mathutils import Matrix, Vector

from . import core, cable_rig

KEY = "the_pass"
TITLE = "The Pass"
PANEL_LABEL = TITLE                 # out of beta 0.11.18 (user, 2026-11-24)
ICON = 'EXPORT'

MAGIC = 0xFEEDA1E5
CHUNK = 0x80000
BACKUP_DIR = "zk_the_pass_backup"
KEEP_BACKUPS = 10
CORVETTE = "PlayerShipBase"
FREIGHTER = "FreighterBase"
EXTERNAL = "ExternalPlanetBase"
TYPE_LABELS = {
    "PlayerShipBase": "Corvette", "HomePlanetBase": "Planet base", "FreighterBase": "Freighter",
    "PlayerSpaceBase": "Space base", "PlayerSpaceStationBase": "Space station base",
    "ExternalPlanetBase": "External base",
}
Z_COMP = Matrix.Rotation(math.radians(-90.0), 4, "X")   # Blender Z-up -> game Y-up

# Save-style (scrambled) key -> readable key. The keys the Base Builder knows;
# other keys pass through unchanged both ways.
SAVE_KEYS = {
    "vLc": "BaseContext", "6f=": "PlayerStateData", "@Cs": "ShipOwnership",
    "F?0": "PersistentPlayerBases", "Pk4": "SaveName", "XTp": "ActiveContext",
    "2YS": "ExpeditionContext", "vxi": "PlayerFreighterName", "h4X": "BaseVersion",
    "BpT": "OriginalBaseVersion", "oZw": "GalacticAddress", "wMC": "Position", "oHw": "Forward",
    "CVX": "UserData", "wx7": "LastUpdateTimestamp", "@ZJ": "Objects", "b1:": "Timestamp",
    "r<7": "ObjectID", "wJ0": "Up", "aNu": "At", "B2h": "RID", "3?K": "Owner", "f5Q": "LID",
    "K7E": "UID", "V?:": "USN", "D6b": "PTK", "3I1": "TS", "NKm": "Name", "peI": "BaseType",
    "DPp": "PersistentBaseTypes", "J=S": "LastEditedById", "vyN": "LastEditedByUsername",
    "D9@": "ScreenshotAt", "rIR": "ScreenshotPos", "idA": "GameMode", "pwt": "PresetGameMode",
    "6nS": "Difficulty", "E7u": "DifficultyPreset", "7ND": "DifficultyPresetType",
    "?<y": "PersistentBaseDifficultyFlags", "C0j": "PlatformToken", "i4g": "IsReported",
    "tww": "IsFeatured", "6Ts": "AutoPowerSetting", "cI>": "BaseAutoPowerSetting", "sHl": "Message",
}
READABLE_KEYS = {v: k for k, v in SAVE_KEYS.items()}
K = READABLE_KEYS   # K["Objects"] == "@ZJ"


class PassError(Exception):
    """A problem to show the user as it is."""


# ---------------------------------------------------------------------------
# LZ4 and .hg files
# ---------------------------------------------------------------------------

def lz4_module():
    """lz4.block if it can be imported (the Base Builder's save editor installs
    it into the user site-packages), else None."""
    import site
    try:
        for p in site.getusersitepackages().split(os.pathsep):
            if p and p not in sys.path:
                sys.path.append(p)
    except Exception:
        pass
    try:
        import lz4.block
        return lz4.block
    except Exception:
        return None


def lz4_decompress(src, size):
    """Pure Python LZ4 block decoder (used when the lz4 package is missing)."""
    dst = bytearray()
    i, n = 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        dst += src[i:i + lit]
        i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8)
        i += 2
        ml = token & 15
        if ml == 15:
            while True:
                b = src[i]
                i += 1
                ml += b
                if b != 255:
                    break
        ml += 4
        start = len(dst) - off
        if off <= 0 or start < 0:
            raise PassError("Damaged save block (bad LZ4 offset)")
        while ml > 0:
            take = min(off, ml)
            dst += dst[start:start + take]
            start += take
            ml -= take
    if len(dst) != size:
        raise PassError("Damaged save block (wrong size)")
    return bytes(dst)


def _blocks(raw):
    lz = lz4_module()
    off = 0
    while off < len(raw):
        if off + 16 > len(raw):
            raise PassError("Damaged save file (short block header)")
        magic, csize, dsize, _ = struct.unpack("<IIII", raw[off:off + 16])
        if magic != MAGIC:
            raise PassError("Not a No Man's Sky save file (unknown block header)")
        off += 16
        comp = raw[off:off + csize]
        off += csize
        yield (lz.decompress(comp, uncompressed_size=dsize) if lz else lz4_decompress(comp, dsize))


def read_save(path):
    """The save's JSON (save-style keys)."""
    data = b"".join(_blocks(Path(path).read_bytes()))
    a, b = data.find(b"{"), data.rfind(b"}")
    if a < 0 or b < 0:
        raise PassError(f"No data found in {Path(path).name}")
    return json.loads(data[a:b + 1].decode("utf-8", errors="replace"))


def pack_save(data):
    lz = lz4_module()
    if lz is None:
        raise PassError("The lz4 package is needed to write saves: see Installation instructions")
    # surrogateescape: a save can hold bytes that aren't valid UTF-8 (the game
    # cuts long ship names mid-character, e.g. a closing quote); load_text keeps
    # them as surrogates and they must go back out as the same bytes
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8", errors="surrogateescape") + b"\x00"
    out = []
    for i in range(0, len(raw), CHUNK):
        chunk = raw[i:i + CHUNK]
        comp = lz.compress(chunk, store_size=False)
        out.append(struct.pack("<IIII", MAGIC, len(comp), len(chunk), 0) + comp)
    return b"".join(out)


def _stream_blocks(f):
    """Decompressed blocks read one at a time from an open save file."""
    lz = lz4_module()
    while True:
        head = f.read(16)
        if not head:
            return
        if len(head) < 16:
            raise PassError("Damaged save file (short block header)")
        magic, csize, dsize, _ = struct.unpack("<IIII", head)
        if magic != MAGIC:
            raise PassError("Not a No Man's Sky save file (unknown block header)")
        comp = f.read(csize)
        yield lz.decompress(comp, uncompressed_size=dsize) if lz else lz4_decompress(comp, dsize)


def peek(path, keys):
    """String values of save-style keys near the top of a save, reading from
    disk only as many blocks as needed (usually one). {key: value or None}"""
    pats = {k: re.compile(rb'"' + re.escape(k.encode()) + rb'"\s*:\s*"((?:[^"\\]|\\.)*)"') for k in keys}
    found = {k: None for k in keys}
    buf = bytearray()
    with open(path, "rb") as f:
        for block in _stream_blocks(f):
            buf += block
            for k, p in list(pats.items()):
                m = p.search(buf)
                if m:
                    try:
                        found[k] = json.loads(b'"' + m.group(1) + b'"')
                    except ValueError:
                        found[k] = m.group(1).decode("utf-8", "replace")
                    del pats[k]
            if not pats:
                break
    return found


# ---------------------------------------------------------------------------
# Fast path: work on the save's text without parsing all of it
# ---------------------------------------------------------------------------
# A save is mostly the Objects lists of every base, so the target is found from
# the keys around it and only its own Objects list is parsed or replaced. In
# real saves (checked on the user's 26 save files, 2026-11-15) every base is
#   {"h4X":BaseVersion, ..., "oZw":GalacticAddress, ..., "CVX":UserData,
#    ..., "@ZJ":[Objects], ..., "NKm":Name, "peI":{"DPp":BaseType}, ...}
# Every find is checked (one base type per base, Name and UserData present,
# the Objects list parses and ends before the Name); if anything doesn't fit,
# the full parse is used instead.

def load_text(path):
    """The whole decompressed save as text (byte-exact round trip)."""
    with open(path, "rb") as f:
        data = b"".join(_stream_blocks(f))
    return data.decode("utf-8", errors="surrogateescape")


def pack_text(text):
    lz = lz4_module()
    if lz is None:
        raise PassError("The lz4 package is needed to write saves: see Installation instructions")
    raw = text.encode("utf-8", errors="surrogateescape")
    out = []
    for i in range(0, len(raw), CHUNK):
        chunk = raw[i:i + CHUNK]
        comp = lz.compress(chunk, store_size=False)
        out.append(struct.pack("<IIII", MAGIC, len(comp), len(chunk), 0) + comp)
    return b"".join(out)


def _ctx_range(text):
    m = re.search(r'"%s"\s*:\s*"([^"]*)"' % re.escape(K["ActiveContext"]), text[:200000])
    main = m is None or m.group(1) == "Main"
    key, other = (K["BaseContext"], K["ExpeditionContext"]) if main else (K["ExpeditionContext"], K["BaseContext"])
    start = text.find(f'"{key}":')
    if start < 0:
        raise PassError("No player data found in the save")
    o = text.find(f'"{other}":')
    end = o if o > start else len(text)
    return start, end


_STR = r'"((?:[^"\\]|\\.)*)"'
_NUM = r'(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)'


def _value_at(text, pos, pattern):
    m = re.compile(pattern).match(text, pos)
    return m.group(1) if m else None


def _scan_bases(text, base_type):
    """[(name, user_data, galactic address, objects '[' index, type marker index)]
    for every base of base_type in the active context, or None if the layout
    doesn't fit."""
    start, end = _ctx_range(text)
    lst = text.find('"%s":' % K["PersistentPlayerBases"], start, end)
    if lst < 0:
        return None
    head = '{"%s":' % K["BaseVersion"]
    starts = []
    i = text.find(head, lst, end)
    while i >= 0:
        starts.append(i)
        i = text.find(head, i + 1, end)
    dpp = '"%s":{"%s":"' % (K["BaseType"], K["PersistentBaseTypes"])
    # every base must start with BaseVersion: one start per base type in the context
    if len(starts) != text.count('"%s":' % K["PersistentBaseTypes"], lst, end):
        return None
    out = []
    for n, s0 in enumerate(starts):
        s1 = starts[n + 1] if n + 1 < len(starts) else end
        oa = text.find('"%s":' % K["Objects"], s0, s1)
        tm = text.find(dpp, oa if oa >= 0 else s0, s1)
        if oa < 0 or tm < 0:
            return None
        t_val = _value_at(text, tm + len(dpp) - 1, _STR)
        if t_val is None:
            return None
        if n + 1 < len(starts) and text.count('"%s":' % K["PersistentBaseTypes"], s0, s1) != 1:
            return None
        if t_val != base_type:
            continue
        bracket = text.find("[", oa, oa + len(K["Objects"]) + 5)
        nm = text.rfind('"%s":' % K["Name"], oa, tm)
        ud_k = text.rfind('"%s":' % K["UserData"], s0, oa)
        ga_k = text.rfind('"%s":' % K["GalacticAddress"], s0, oa)
        if bracket < 0 or nm < 0 or ud_k < 0:
            return None
        name = _value_at(text, nm + len(K["Name"]) + 3, _STR)
        ud = _value_at(text, ud_k + len(K["UserData"]) + 3, _NUM)
        ga = _value_at(text, ga_k + len(K["GalacticAddress"]) + 3, r'"?([^",}]*)') if ga_k >= 0 else ""
        if name is None or ud is None:
            return None
        try:
            name = json.loads('"' + name + '"')
        except ValueError:
            return None
        out.append((name, int(float(ud)), ga or "", bracket, nm))
    return out


def _owner_names(text):
    start, _end = _ctx_range(text)
    try:
        owners = _array_after(text, start, K["ShipOwnership"]) or []
    except ValueError:
        return []
    return [o.get(K["Name"], "") if isinstance(o, dict) else "" for o in owners]


def _objects_at(text, bracket):
    """(objects list, end index) of the Objects list starting at `bracket`."""
    return json.JSONDecoder().raw_decode(text, bracket)


def fast_corvettes(text):
    """Like corvettes() but from the markers; None if the layout doesn't fit."""
    try:
        rows = _scan_bases(text, CORVETTE)
    except PassError:
        return None
    if rows is None:
        return None
    owners = None
    out = []
    for name, ud, ga, bracket, nm in rows:
        if not name.strip() or name == "Default":
            if owners is None:
                owners = _owner_names(text)
            if 0 <= ud < len(owners) and owners[ud]:
                name = owners[ud]
        # parts: ObjectID keys between the list's start and the base's Name
        n = text.count('"%s":' % K["ObjectID"], bracket, nm)
        out.append((ud, name.strip() or "Unnamed", ga, n))
    return sorted(out)


def fast_locate(text, s):
    """(start, end) of the target's Objects list in the text, after the same
    identity checks as find_target(); None if the fast path can't be used.
    Raises PassError when the target is clearly missing or replaced."""
    rows = _scan_bases(text, s.base_type)
    if rows is None:
        return None
    owners = None

    def named(name, ud):
        nonlocal owners
        if s.base_type == CORVETTE and (not name.strip() or name == "Default"):
            if owners is None:
                owners = _owner_names(text)
            if 0 <= ud < len(owners) and owners[ud]:
                return owners[ud].strip()
        return name.strip() or "Unnamed"

    if s.base_type == CORVETTE:
        hits = [r for r in rows if r[1] == s.user_data]
        if not hits:
            raise PassError(f"No corvette in ship slot {s.user_data} any more: pick the target again")
        good = [r for r in hits if named(r[0], r[1]) == s.base_name]
        if not good:
            raise PassError(f"Ship slot {s.user_data} now holds '{named(hits[0][0], hits[0][1])}', "
                            f"not '{s.base_name}': pick the target again")
    else:
        good = [r for r in rows if named(r[0], r[1]) == s.base_name and r[2] == s.galactic_address]
        if not good:
            return None              # let the full parse decide (address formats can differ)
        if len(good) > 1:
            raise PassError(f"More than one '{s.base_name}' at that address: rename one in game")
    bracket, nm = good[0][3], good[0][4]
    try:
        objs, end = _objects_at(text, bracket)
    except ValueError:
        return None
    if not isinstance(objs, list) or end > nm:
        return None
    return bracket, end, objs


def write_atomic(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + ".zktmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------

def translate(obj, table):
    if isinstance(obj, dict):
        return {table.get(k, k): translate(v, table) for k, v in obj.items()}
    if isinstance(obj, list):
        return [translate(v, table) for v in obj]
    return obj


def to_readable(obj):
    return translate(obj, SAVE_KEYS)


def to_save_keys(obj):
    return translate(obj, READABLE_KEYS)


def has_save_keys(obj):
    """True if the data uses scrambled keys (looks at the first few dicts)."""
    stack, seen = [obj], 0
    while stack and seen < 50:
        o = stack.pop()
        if isinstance(o, dict):
            seen += 1
            for k, v in o.items():
                if k in SAVE_KEYS:
                    return True
                if k in READABLE_KEYS:
                    return False
                stack.append(v)
        elif isinstance(o, list):
            stack.extend(o[:5])
    return False


# ---------------------------------------------------------------------------
# Accounts, slots, ships (Steam)
# ---------------------------------------------------------------------------

def default_root():
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", str(Path.home() / "AppData/Roaming"))) / "HelloGames/NMS"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/HelloGames/NMS"
    return Path.home() / ".local/share/HelloGames/NMS"


def save_root(s):
    return Path(bpy.path.abspath(s.save_root)) if s.save_root.strip() else default_root()


def _persona_names():
    paths = [Path("C:/Program Files (x86)/Steam/config/loginusers.vdf"),
             Path.home() / "Library/Application Support/Steam/config/loginusers.vdf",
             Path.home() / ".steam/steam/config/loginusers.vdf"]
    names = {}
    for p in paths:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for sid, name in re.findall(r'"(\d+)"\s*{[^}]*"PersonaName"\s*"([^"]+)"', text, re.S):
            names[sid] = name
    return names


def accounts(root):
    """[(folder name, label)] for st_ folders holding saves."""
    out = []
    try:
        folders = sorted(p for p in Path(root).iterdir() if p.is_dir() and p.name.startswith("st_"))
    except OSError:
        return out
    names = _persona_names()
    for f in folders:
        if any(f.glob("save*.hg")):
            sid = f.name[3:]
            out.append((f.name, f"{names[sid]} (…{sid[-3:]})" if sid in names else f.name))
    return out


def slot_files(account_dir, slot):
    """The two files of a slot: slot 1 = save.hg + save2.hg, slot n = save(2n-1).hg + save(2n).hg."""
    a = "save.hg" if slot == 1 else f"save{2 * slot - 1}.hg"
    return [Path(account_dir) / a, Path(account_dir) / f"save{2 * slot}.hg"]


def existing(files):
    return [f for f in files if f.exists()]


def newest(files):
    files = existing(files)
    if not files:
        raise PassError("Neither save file of the slot exists")
    return max(reversed(files), key=lambda f: f.stat().st_mtime)


def save_title(account_dir, slot):
    """The game's name for a save slot ("Taxi and Shipyard"), "Expedition", or ""."""
    files = existing(slot_files(account_dir, slot))
    if not files:
        return ""
    try:
        p = peek(newest(files), [K["ActiveContext"], K["SaveName"]])
    except Exception:
        return ""
    ctx = p[K["ActiveContext"]]
    if ctx and ctx != "Main":
        return "Expedition"
    return p[K["SaveName"]] or ""


def account_label(root, folder):
    """"chefziggy (…025)" for an st_ folder, else the folder name."""
    return next((lab for a, lab in accounts(root) if a == folder), folder)


def slots(account_dir):
    """[(slot, label)] for slots with at least one file."""
    out = []
    nums = set()
    for f in Path(account_dir).glob("save*.hg"):
        m = re.fullmatch(r"save(\d*)\.hg", f.name)
        if m:
            n = int(m.group(1) or 1)
            nums.add((n + 1) // 2)
    for n in sorted(nums):
        files = existing(slot_files(account_dir, n))
        if not files:
            continue
        label = f"Slot {n}"
        try:
            p = peek(newest(files), [K["ActiveContext"], K["SaveName"]])
            ctx = p[K["ActiveContext"]]
            if ctx and ctx != "Main":
                label += " · Expedition"
            elif p[K["SaveName"]]:
                label += f" · {p[K['SaveName']]}"
        except Exception:
            label += " · unreadable"
        out.append((n, label))
    return out


def _context_key(data):
    return K["BaseContext"] if data.get(K["ActiveContext"], "Main") == "Main" else K["ExpeditionContext"]


def player_state(data):
    return data[_context_key(data)][K["PlayerStateData"]]


def base_type(base):
    return base.get(K["BaseType"], {}).get(K["PersistentBaseTypes"], "")


def base_name(base, state):
    t = base_type(base)
    if t == FREIGHTER:
        return state.get(K["PlayerFreighterName"], "") or "Freighter"
    name = base.get(K["Name"], "")
    if t == CORVETTE and (not name.strip() or name == "Default"):
        try:
            name = state[K["ShipOwnership"]][int(base.get(K["UserData"], -1))].get(K["Name"], "") or name
        except (IndexError, KeyError, ValueError, TypeError):
            pass
    return name.strip() or "Unnamed"


def list_bases(data):
    """[(index, type, name, user_data, galactic address, part count)], corvettes first."""
    state = player_state(data)
    out = []
    for i, b in enumerate(state.get(K["PersistentPlayerBases"], [])):
        t = base_type(b)
        if t == EXTERNAL:
            continue
        out.append((i, t, base_name(b, state), int(b.get(K["UserData"], 0) or 0),
                    str(b.get(K["GalacticAddress"], "")), len(b.get(K["Objects"], []))))
    out.sort(key=lambda r: (r[1] != CORVETTE, r[1], r[3] if r[1] == CORVETTE else 0, r[2].lower()))
    return out


def find_target(data, s):
    """The target's base dict in the save data. Raises PassError if it is
    missing or no longer matches."""
    state = player_state(data)
    bases = state.get(K["PersistentPlayerBases"], [])
    same = [b for b in bases if base_type(b) == s.base_type]
    if s.base_type == CORVETTE:
        hits = [b for b in same if int(b.get(K["UserData"], -1) or 0) == s.user_data]
        if not hits:
            raise PassError(f"No corvette in ship slot {s.user_data} any more: pick the target again")
        named = [b for b in hits if base_name(b, state) == s.base_name]
        if not named:
            raise PassError(f"Ship slot {s.user_data} now holds '{base_name(hits[0], state)}', "
                            f"not '{s.base_name}': pick the target again")
        return named[0]
    hits = [b for b in same if base_name(b, state) == s.base_name
            and str(b.get(K["GalacticAddress"], "")) == s.galactic_address]
    if not hits:
        raise PassError(f"'{s.base_name}' not found in the save: pick the target again")
    if len(hits) > 1:
        raise PassError(f"More than one '{s.base_name}' at that address: rename one in game")
    return hits[0]


def target_files(s):
    """Paths of the target slot's files, found again from the account and slot
    (the .blend may be on another PC); the stored paths are the fallback."""
    if s.account and s.slot:
        acc = save_root(s) / s.account
        if acc.is_dir():
            return slot_files(acc, s.slot)
    return [Path(p) for p in s.files.split("|") if p]


# ---------------------------------------------------------------------------
# Adapter: parts in the scene -> save objects
# ---------------------------------------------------------------------------

def part_id(obj):
    return obj.get("ObjectID") or obj.get("nms_id")


def is_group(obj):
    return "GroupID" in obj


def visible(obj, view_layer):
    from . import fondant_link
    if obj.name in fondant_link.veiled_now:    # hidden only while Fondant previews their replacement
        return True
    try:
        return obj.visible_get(view_layer=view_layer)
    except Exception:
        return True


def scene_parts(context):
    """(parts, groups) in the scene: objects with ObjectID/nms_id, group parents."""
    parts, groups = [], []
    for o in context.scene.objects:
        if is_group(o):
            groups.append(o)
        elif part_id(o):
            parts.append(o)
    return parts, groups


def hidden_count(context):
    vl = context.view_layer
    parts, groups = scene_parts(context)
    return sum(1 for o in parts + groups if not visible(o, vl))


def base_builder():
    """(builder object, group module, name) of the installed Base Builder, or None."""
    for name, mod in list(sys.modules.items()):
        if not name.endswith(".builder") or not callable(getattr(mod, "get_builder", None)):
            continue
        pkg = name.rsplit(".", 1)[0]
        group = sys.modules.get(pkg + ".group")
        try:
            b = mod.get_builder()
        except Exception:
            continue
        if hasattr(b, "get_part_class") and group is not None and hasattr(group, "Group"):
            return b, group, pkg.rsplit(".", 1)[-1]
    return None


def builder_name(context):
    """The Name field of the Base Builder's base properties, or "" without it."""
    tool = getattr(context.scene, "nms_base_tool", None)
    return (getattr(tool, "string_base", "") or "").strip() if tool is not None else ""


def set_builder_name(context, name):
    tool = getattr(context.scene, "nms_base_tool", None)
    if tool is not None and hasattr(tool, "string_base") and name:
        tool.string_base = name


def _num(v, default=0):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def fallback_object(o):
    m = Z_COMP @ o.matrix_world
    oid = str(part_id(o))
    d = {
        "ObjectID": oid if oid.startswith("^") else "^" + oid,
        "Position": list(m.translation),
        "Up": list(m.col[1].to_3d()),           # length carries the part's scale
        "At": list(m.col[2].to_3d() if oid.upper().endswith("LINE") else m.col[2].to_3d().normalized()),
        "Timestamp": _num(o.get("Timestamp"), int(time.time())),
        "UserData": _num(o.get("UserData"), 0),
    }
    if o.get("Message"):
        d["Message"] = str(o.get("Message"))
    return d


def collect(context, include_hidden):
    """(objects, source label, left-out count): the scene's parts as save
    objects (readable keys)."""
    vl = context.view_layer
    parts, groups = scene_parts(context)
    keep = [o for o in parts if include_hidden or visible(o, vl)]
    keep_groups = [g for g in groups if include_hidden or visible(g, vl)]
    left_out = len(parts) + len(groups) - len(keep) - len(keep_groups)
    keep.sort(key=lambda o: o.get("order", 0))
    bb = base_builder()
    if bb is not None:
        builder, group, name = bb
        try:
            out = []
            for o in keep:
                if "ObjectID" not in o:          # nms_id-only parts: the builder can't read them
                    out.append(fallback_object(o))
                    continue
                cls = builder.get_part_class(o["ObjectID"])
                out.append(cls.deserialise_from_object(o, builder_object=builder).serialise())
            for g in keep_groups:
                out += group.Group.serialise(g) or []
            return out, "Base Builder serialiser", left_out
        except Exception as e:  # fork changed: say so, use the plain path
            print("The Pass: Base Builder serialiser failed, using the fallback:", e)
    out = [fallback_object(o) for o in keep]
    label = "Kitchen fallback (position + UserData only)"
    if keep_groups:
        label += f", {len(keep_groups)} groups skipped"
    return out, label, left_out


# ---------------------------------------------------------------------------
# Push
# ---------------------------------------------------------------------------

def backup_dir(s, save_file):
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", f"slot{s.slot}_{s.base_name}")[:60]
    return Path(save_file).parent / BACKUP_DIR / slug


def make_backups(s, files):
    """Copy each file to the backup folder (one stamp per push) and keep the last KEEP_BACKUPS pushes."""
    folder = backup_dir(s, files[0])
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
    made = {}
    for f in files:
        dst = folder / f"{f.name}.{stamp}.bak"
        shutil.copy2(f, dst)
        made[f] = dst
    stamps = sorted({p.name.split(".hg.")[1] for p in folder.glob("*.hg.*.bak")})
    for old in stamps[:-KEEP_BACKUPS]:
        for p in folder.glob(f"*.hg.{old}"):
            try:
                p.unlink()
            except OSError:
                pass
    return made


def rename_base(data, s, base, new_name):
    """Set the target's name in the save: the base's Name and, for a corvette,
    its ShipOwnership entry (the name the game shows), as the Base Builder does."""
    base[K["Name"]] = new_name
    if s.base_type == CORVETTE:
        try:
            player_state(data)[K["ShipOwnership"]][s.user_data][K["Name"]] = new_name
        except (IndexError, KeyError, TypeError):
            pass


def push(s, objects, new_name=None):
    """Write objects (readable keys) into the target in both files of its slot,
    renaming it to new_name first when given. Returns a message; raises
    PassError with nothing changed on failure."""
    files = existing(target_files(s))
    if not files:
        raise PassError("The target's save files were not found: check the save folder or pick the target again")
    new = newest(files)
    order = [f for f in files if f != new] + [new]
    save_objs = to_save_keys(objects)
    prepared, skipped = [], []
    objs_text = json.dumps(save_objs, separators=(",", ":"), ensure_ascii=False)
    for f in order:
        try:
            text = load_text(f)
            loc = fast_locate(text, s) if new_name is None else None   # a rename goes the full way
            if loc is not None:      # fast: replace just the target's Objects list in the text
                a, b, _old = loc
                prepared.append((f, pack_text(text[:a] + objs_text + text[b:])))
                continue
            data = json.loads(text[text.find("{"):text.rfind("}") + 1])
            base = find_target(data, s)
        except PassError as e:
            if f == new:
                raise PassError(f"{e} (in {f.name}, the newest file; nothing was written)")
            skipped.append(f.name)
            continue
        except Exception as e:
            if f == new:
                raise PassError(f"Could not read {f.name}: {e}; nothing was written")
            skipped.append(f.name)
            continue
        base[K["Objects"]] = save_objs
        if new_name is not None:
            rename_base(data, s, base, new_name)
        prepared.append((f, pack_save(data)))
    try:
        backups = make_backups(s, [f for f, _ in prepared])
    except OSError as e:
        raise PassError(f"Backup failed ({e.strerror or e}); nothing was written")
    written = []
    for f, raw in prepared:
        try:
            write_atomic(f, raw)
            written.append(f)
        except OSError as e:
            for w in written:
                try:
                    write_atomic(w, backups[w].read_bytes())
                    shutil.copystat(backups[w], w)
                except OSError:
                    pass
            raise PassError(f"Writing {f.name} failed ({e.strerror or e}); "
                            f"{'restored the files already written' if written else 'nothing was written'}")
    old_name = s.base_name
    if new_name is not None:
        s.base_name = new_name
    # read back (only the target's list is parsed when the fast path fits)
    try:
        got = target_count(new, s)
    except PassError:
        s.base_name = old_name
        raise
    if got != len(objects):
        raise PassError(f"Wrote {new.name} but it reads back {got} parts, not {len(objects)}: "
                        f"backups are in {backup_dir(s, new)}")
    s.last_push = time.time()
    s.last_parts = got
    s.last_mtimes = "|".join(f"{f.name}:{f.stat().st_mtime:.3f}" for f in existing(files))
    msg = f"Pushed {got} parts to {' and '.join(f.name for f, _ in prepared)}"
    if new_name is not None and new_name != old_name:
        msg += f", renamed '{old_name}' to '{new_name}'"
    if skipped:
        msg += f" (skipped {', '.join(skipped)}: target not in it)"
    return msg


def target_objects(path, s):
    """The target's Objects list (save-style keys) as it is in the file."""
    text = load_text(path)
    loc = fast_locate(text, s)
    if loc is not None:
        return loc[2]
    data = json.loads(text[text.find("{"):text.rfind("}") + 1])
    return find_target(data, s).get(K["Objects"], [])


def target_count(path, s):
    return len(target_objects(path, s))


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

def parse_text(text):
    """(name, objects in readable keys) from pasted or loaded text."""
    text = text.lstrip("\ufeff").strip()
    if not text:
        raise PassError("Nothing to import (empty)")
    try:
        data = json.loads(text)
    except ValueError as e:
        raise PassError(f"Not JSON ({e.msg} at line {e.lineno})")
    return parse_data(data)


def parse_data(data):
    if has_save_keys(data):
        data = to_readable(data)
    name = ""
    if isinstance(data, dict):
        name = str(data.get("Name", "") or "")
        objs = data.get("Objects", data.get("Prefab"))
    else:
        objs = data
    if not isinstance(objs, list) or not all(isinstance(o, dict) and "ObjectID" in o for o in objs):
        raise PassError("No part list found (expected a base with Objects, or a list of parts)")
    return name, objs


def read_file(path):
    path = Path(path)
    if path.suffix.lower() == ".nmsship" or zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith("objects.json")]
            if not names:
                raise PassError(f"{path.name} has no objects.json inside")
            name, objs = parse_text(z.read(names[0]).decode("utf-8-sig"))
        return name or path.stem, objs
    name, objs = parse_text(path.read_text(encoding="utf-8-sig", errors="replace"))
    return name or path.stem, objs


def _matrix(d):
    pos = Vector(d.get("Position", (0, 0, 0)))
    up = Vector(d.get("Up", (0, 1, 0)))
    at = Vector(d.get("At", (0, 0, 1)))
    scale = up.length or 1.0
    y = up.normalized()
    z = at.normalized()
    x = y.cross(z).normalized()
    # Up's length is the part's scale; a power/pipe line's At carries its length
    zlen = at.length if abs(at.length - 1.0) > 1e-4 else scale
    m = Matrix((x * scale, y * scale, z * zlen)).transposed().to_4x4()
    m.translation = pos
    return Z_COMP.inverted() @ m


def _fallback_build(objs, coll):
    """Without a Base Builder: one small cube per part, carrying its data."""
    mesh = bpy.data.meshes.get("ZK Pass part") or _cube_mesh()
    made = []
    for i, d in enumerate(objs):
        oid = str(d["ObjectID"]).lstrip("^")
        o = bpy.data.objects.new(oid, mesh)
        o["ObjectID"] = oid
        o["UserData"] = str(d.get("UserData", 0))
        o["Timestamp"] = str(d.get("Timestamp", int(time.time())))
        if d.get("Message"):
            o["Message"] = d["Message"]
        o["order"] = i
        o.matrix_world = _matrix(d)
        coll.objects.link(o)
        made.append(o)
    return made


def _cube_mesh():
    import bmesh
    me = bpy.data.meshes.new("ZK Pass part")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=0.5)
    bm.to_mesh(me)
    bm.free()
    return me


def _unique_collection(name):
    base, n = name, 2
    while name in bpy.data.collections:
        name = f"{base} {n}"
        n += 1
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c


def _layer_collection(lc, coll):
    if lc.collection == coll:
        return lc
    for child in lc.children:
        r = _layer_collection(child, coll)
        if r:
            return r
    return None


def clear_scene(context):
    """Replace ship: empty the scene before importing - every object and every
    collection in it, not just the NMS parts (user: a replace left the previous
    build's other objects and collections behind). The Kitchen's tools let go
    of what they made first (Kitchen Window closes and restores the view,
    Sieve drops its collision). Objects or collections also used by another
    scene are only unlinked from this one. Undo brings everything back.
    Returns (objects, collections) removed."""
    scene = context.scene
    for module in list(core.TOOLS.values()):
        clear = getattr(module, "clear_report", None)
        if clear is not None:
            try:
                clear(context)
            except Exception as e:          # a tool's clean-up must not stop the import
                print(f"The Pass: {getattr(module, 'TITLE', module)} clear_report failed:", e)
    others = [sc for sc in bpy.data.scenes if sc != scene]
    shared_objs = {o for sc in others for o in sc.objects}
    colls = list(scene.collection.children_recursive)
    shared_colls = {c for sc in others for c in sc.collection.children_recursive}
    objs = list(scene.objects)
    data = {o.data for o in objs if o.data is not None}
    for o in objs:
        if o in shared_objs:
            for c in list(o.users_collection):
                if c == scene.collection or c in colls:
                    c.objects.unlink(o)
    doomed = [o for o in objs if o not in shared_objs]
    if doomed:
        bpy.data.batch_remove(doomed)
    removed_colls = 0
    for c in colls:
        if c in shared_colls:
            if c.name in scene.collection.children:
                scene.collection.children.unlink(c)
            continue
        bpy.data.collections.remove(c)
        removed_colls += 1
    # mesh and curve data the removed objects used, now with no users
    spare = [d for d in data if getattr(d, "users", 1) == 0 and not getattr(d, "use_fake_user", False)]
    if spare:
        bpy.data.batch_remove(spare)
    bb = base_builder()
    if bb is not None and hasattr(bb[0], "clear_caches"):
        bb[0].clear_caches()
    return len(doomed), removed_colls


def import_ship(context, name, objs, mode):
    """Build the parts. mode NEW: into a new collection, hiding the previous
    ship's collections; REPLACE: clear the scene first (clear_scene).
    Returns a message."""
    scene = context.scene
    label = name or "Imported ship"
    cleared = ""
    if mode == 'REPLACE':
        n_objs, n_colls = clear_scene(context)
        if n_objs or n_colls:
            cleared = f"; cleared the scene first ({n_objs} objects, {n_colls} collections)"
    parts, groups = scene_parts(context)
    previous = parts + groups
    target = _unique_collection(f"Pass · {label}")
    colls_before = set(bpy.data.collections)
    before = set(bpy.data.objects)
    bb = base_builder()
    source = "Kitchen placeholders, no Base Builder found"
    if bb is not None:
        try:
            bb[0].deserialise_from_data({"Objects": objs, "BaseVersion": 8})
            source = "Base Builder"
        except Exception as e:
            print("The Pass: Base Builder import failed, using placeholders:", e)
            source = "Kitchen placeholders, the Base Builder import failed"
            for o in set(bpy.data.objects) - before:
                bpy.data.objects.remove(o, do_unlink=True)
            before = set(bpy.data.objects)
    if source != "Base Builder":
        _fallback_build(objs, target)
    else:
        for o in set(bpy.data.objects) - before:
            for c in list(o.users_collection):
                c.objects.unlink(o)
            target.objects.link(o)
    hidden_note = ""
    if mode == 'NEW' and previous:
        alive = [o for o in previous if o.name in bpy.data.objects]
        # Cooking Twine's cable collections are shared by every ship: their cables (and ends) leave them like loose
        # parts, so hiding the previous ship never hides a collection the next ship's cables go into
        shared = {scene.collection} | {c for c in scene.collection.children if c.get(cable_rig.COLLECTION_TAG)}
        loose = [o for o in alive if shared.intersection(o.users_collection)]
        loose += [c for o in loose if cable_rig.is_line(part_id(o).lstrip("^"))
                  for c in cable_rig.line_controls(o) if c is not None and shared.intersection(c.users_collection)]
        if loose:
            prev = _unique_collection("Pass · previous ship")
            for o in dict.fromkeys(loose):
                for c in shared.intersection(o.users_collection):
                    c.objects.unlink(o)
                prev.objects.link(o)
        colls = {c for o in alive for c in o.users_collection if c != target and c != scene.collection}
        for c in colls:
            lc = _layer_collection(context.view_layer.layer_collection, c)
            if lc:
                lc.hide_viewport = True
        if colls:
            hidden_note = f"; hid {', '.join(sorted(c.name for c in colls))}"
    # the Base Builder builds into its own collection ("Collection"); once its
    # objects are moved into the ship's collection, drop it if it's left empty
    for c in set(bpy.data.collections) - colls_before:
        if c != target and not c.all_objects and not c.children:
            bpy.data.collections.remove(c)
    context.view_layer.update()
    return f"Imported {len(objs)} parts into '{target.name}' ({source}){hidden_note}{cleared}"


def export_text(context, s):
    objs, _src, _left = collect(context, s.include_hidden)
    data = {"Name": s.base_name or bpy.path.basename(bpy.data.filepath) or "Ship",
            "BaseVersion": 8, "Objects": objs}
    if s.export_keys == 'SAVE':
        data = to_save_keys(data)
    return json.dumps(data, indent=2, ensure_ascii=False), len(objs)


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

class ZK_PG_the_pass(bpy.types.PropertyGroup):
    save_root: StringProperty(
        name="Save Folder", subtype='DIR_PATH', default="",
        description="Folder holding the st_ account folders. Empty = the game's default "
                    "(%APPDATA%\\HelloGames\\NMS on Windows). A custom folder path is stored in this .blend")
    account: StringProperty(name="Account", default="")
    account_label: StringProperty(default="")
    slot: IntProperty(name="Slot", default=0)
    save_name: StringProperty(default="")       # the slot's name in game (2026-11-30, shown in the panel)
    files: StringProperty(default="")       # legacy fallback only; new targets reconstruct paths from root/account/slot
    base_type: StringProperty(default="")
    base_name: StringProperty(default="")
    user_data: IntProperty(default=-1)
    galactic_address: StringProperty(default="")
    last_push: FloatProperty(default=0.0)
    last_parts: IntProperty(default=0)
    last_mtimes: StringProperty(default="")
    last_source: StringProperty(default="")
    message: StringProperty(default="")
    message_bad: BoolProperty(default=False)
    include_hidden: BoolProperty(
        name="Push hidden parts", default=False,
        description="Also push parts that are hidden in the viewport (eye, H or a hidden collection)")
    show_hud: BoolProperty(default=True)       # also shows / hides the floating Order Up! button
    button_opacity: FloatProperty(
        name="Button Opacity", default=0.75, min=0.1, max=1.0, subtype='FACTOR',
        description="How solid the floating Order Up! button in the viewport is "
                    "(fully solid while the mouse is over it)",
        update=lambda self, context: core.tag_redraw(context))
    import_mode: EnumProperty(
        name="Imported ship goes into", default='NEW',
        items=[('NEW', "New collection", "Import into a new collection and hide the current ship's collection"),
               ('REPLACE', "Replace ship", "Clear the scene first (every object and collection in it), "
                                         "then import. Ctrl+Z brings the old scene back")])
    export_keys: EnumProperty(
        name="Keys", default='READABLE',
        items=[('READABLE', "Readable keys", "Real field names: ObjectID, Position, …"),
               ('SAVE', "Save-style keys", "The scrambled names used inside save files")])


def _settings(context):
    return context.scene.ziggys_kitchen.the_pass


def has_target(s):
    return bool(s.base_type and s.slot and (s.account or s.files))


def _say(s, msg, bad=False):
    s.message = msg
    s.message_bad = bad


# ---------------------------------------------------------------------------
# Choosing the target
# ---------------------------------------------------------------------------

# The dialog's lists. Blender calls the items functions on every redraw of the
# dialog, so each list is cached and the SAME list object is returned until its
# inputs change (Blender keeps pointers into it; a fresh list each time can make
# the picked entry fall back to the first one). Identifiers stay short: Blender
# cuts enum identifiers at 63 characters (0.11.0 used type|slot|address|name,
# which could be cut, so the pick silently didn't stick).
_lists = {}       # name -> (key, items)
_ships = {}       # (path, mtime, size) -> [(user_data, name, galactic address, parts)]


def _cached(name, key, build):
    hit = _lists.get(name)
    if hit is None or hit[0] != key:
        hit = (key, build())
        _lists[name] = hit
    return hit[1]


def _files_key(folder):
    try:
        return tuple(sorted((f.name, f.stat().st_mtime) for f in Path(folder).glob("save*.hg")))
    except OSError:
        return ()


def _acc_items(self, context):
    root = save_root(_settings(context))
    try:
        key = (str(root), tuple(sorted(p.name for p in root.iterdir() if p.name.startswith("st_"))))
    except OSError:
        key = (str(root), ())
    return _cached("acc", key, lambda: [(a, label, "") for a, label in accounts(root)]
                   or [("", "No accounts found", "")])


def _slot_items(self, context):
    if not self.account:
        return _cached("slot", None, lambda: [("0", "—", "")])
    folder = save_root(_settings(context)) / self.account
    return _cached("slot", (str(folder), _files_key(folder)),
                   lambda: [(str(n), label, "") for n, label in slots(folder)] or [("0", "No slots", "")])


def _array_after(text, start, key):
    """The JSON array value of the first "key": after `start`, parsed on its
    own (the rest of the save is never parsed)."""
    i = text.find(f'"{key}":', start)
    if i < 0:
        return None
    j = text.find("[", i)
    return json.JSONDecoder().raw_decode(text, j)[0]


def corvettes(path):
    """[(ship slot, name, galactic address, part count)] of the corvettes in a
    save, reading only the bases and ship ownership lists. Cached per file version."""
    path = Path(path)
    st = path.stat()
    key = (str(path), st.st_mtime, st.st_size)
    if key in _ships:
        return _ships[key]
    text = load_text(path)
    rows = fast_corvettes(text)
    if rows is not None:
        _ships.clear()
        _ships[key] = rows
        return rows
    m = re.search(r'"%s"\s*:\s*"([^"]*)"' % re.escape(K["ActiveContext"]), text)
    ctx = K["BaseContext"] if (m is None or m.group(1) == "Main") else K["ExpeditionContext"]
    start = text.find(f'"{ctx}":')
    if start < 0:                # saves from before corvettes (2023/24) have no contexts
        _ships.clear()
        _ships[key] = []
        return []
    bases = _array_after(text, start, K["PersistentPlayerBases"]) or []
    owners = _array_after(text, start, K["ShipOwnership"]) or []
    state = {K["ShipOwnership"]: owners}
    rows = []
    for b in bases:
        if base_type(b) != CORVETTE:
            continue
        rows.append((int(b.get(K["UserData"], 0) or 0), base_name(b, state),
                     str(b.get(K["GalacticAddress"], "")), len(b.get(K["Objects"], []))))
    rows.sort()
    _ships.clear()
    _ships[key] = rows
    return rows


def _slot_newest(context, op):
    if not op.account or op.slot in ("", "0"):
        return None
    return newest(slot_files(save_root(_settings(context)) / op.account, int(op.slot)))


def _ship_items(self, context):
    try:
        new = _slot_newest(context, self)
        if new is None:
            return _cached("ship", None, lambda: [("", "Pick a save slot", "")])
        st = new.stat()
        key = (str(new), st.st_mtime, st.st_size)
        return _cached("ship", key, lambda: [
            (str(u), f"{name} · ship slot {u} · {n} parts", "") for u, name, _ga, n in corvettes(new)]
            or [("", "No corvettes in this slot", "")])
    except Exception as e:
        err = str(e)
        return _cached("ship", ("error", err), lambda: [("", f"Could not read the slot: {err}"[:120], "")])


class ZK_OT_pass_target(bpy.types.Operator):
    bl_idname = "object.zk_pass_target"
    bl_label = "Change Target"
    bl_description = "Pick the account, save slot and corvette that Order Up! writes to"
    bl_options = {'REGISTER', 'INTERNAL'}

    account: EnumProperty(name="Account", items=_acc_items)
    slot: EnumProperty(name="Save slot", items=_slot_items)
    ship: EnumProperty(name="Corvette", items=_ship_items)

    def invoke(self, context, event):
        s = _settings(context)
        # start on the current target's account and slot (already cached after the first pick)
        try:
            if s.account and any(a == s.account for a, _l, _d in _acc_items(self, context)):
                self.account = s.account
                if s.slot and any(i == str(s.slot) for i, _l, _d in _slot_items(self, context)):
                    self.slot = str(s.slot)
        except Exception:
            pass
        return context.window_manager.invoke_props_dialog(self, width=440)

    def draw(self, context):
        s = _settings(context)
        col = self.layout.column()
        col.prop(s, "save_root")
        col.prop(self, "account")
        col.prop(self, "slot")
        col.prop(self, "ship")

    def execute(self, context):
        s = _settings(context)
        if not self.ship:
            self.report({'WARNING'}, "No corvette picked")
            return {'CANCELLED'}
        new = _slot_newest(context, self)
        row = next((r for r in corvettes(new) if str(r[0]) == self.ship), None) if new else None
        if row is None:
            self.report({'WARNING'}, "That corvette is no longer in the save; pick again")
            return {'CANCELLED'}
        u, name, ga, n = row
        acc = save_root(s) / self.account
        s.account = self.account
        s.account_label = ""                    # resolve the local Steam display name when drawing; don't save it in the .blend
        s.slot = int(self.slot)
        s.files = ""                         # don't copy absolute save paths into the .blend
        s.save_name = save_title(acc, s.slot)
        s.base_type, s.user_data, s.galactic_address, s.base_name = CORVETTE, u, ga, name
        s.last_push, s.last_parts, s.last_mtimes = 0.0, 0, ""
        _say(s, f"Target: {name} (ship slot {u}, {n} parts), save slot {s.slot}")
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_pass_take_pin(bpy.types.Operator):
    bl_idname = "object.zk_pass_take_pin"
    bl_label = "Take from Pin"
    bl_description = "Use the ship pinned in the Base Builder's save editor as the target"
    bl_options = {'REGISTER', 'INTERNAL'}

    def execute(self, context):
        s = _settings(context)
        pin = getattr(context.scene, "nms_save_data", None)
        if pin is None or not getattr(pin, "pinned_base_check", False) or pin.pinned_base_name == "None":
            self.report({'WARNING'}, "Nothing is pinned in the Base Builder's save editor")
            return {'CANCELLED'}
        links = [p for p in (pin.pinned_base_save_1, pin.pinned_base_save_2) if p and p != "None"]
        paths = [Path(p) for p in links if Path(p).suffix == ".hg"]
        if not paths:
            self.report({'WARNING'}, "The pin is a Game Pass save; The Pass handles Steam saves only")
            return {'CANCELLED'}
        nums = []
        for p in paths:
            m = re.fullmatch(r"save(\d*)\.hg", p.name)
            if m:
                nums.append(int(m.group(1) or 1))
        if not nums:
            self.report({'WARNING'}, "Could not tell the slot from the pinned files")
            return {'CANCELLED'}
        acc = paths[0].parent
        s.account = acc.name
        s.account_label = ""                    # resolve the local Steam display name when drawing; don't save it in the .blend
        s.slot = (max(nums) + 1) // 2
        s.files = ""                         # legacy paths remain available only until the target is cleared
        s.save_name = save_title(acc, s.slot)
        s.base_type = pin.pinned_base_type
        s.base_name = pin.pinned_base_name
        s.user_data = int(pin.pinned_base_user_data)
        s.galactic_address = str(pin.pinned_galactic_address)
        if acc.parent != save_root(s):
            s.save_root = str(acc.parent)
        s.last_push, s.last_parts, s.last_mtimes = 0.0, 0, ""
        _say(s, f"Target from pin: {s.base_name}, slot {s.slot}")
        core.tag_redraw(context)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Push, lz4, backups
# ---------------------------------------------------------------------------

class ZK_OT_pass_push(bpy.types.Operator):
    bl_idname = "object.zk_pass_push"
    bl_label = "Order Up!"
    bl_description = ("Push the visible ship to the target save (backs up both files of the slot first). "
                      "Right-click to assign a shortcut")
    bl_options = {'REGISTER'}

    rename: EnumProperty(
        name="Name", default='RENAME',
        items=[('RENAME', "Rename in the save", "Push and give the ship the Base Builder's name"),
               ('KEEP', "Keep the save's name", "Push the parts only; the name in the save stays")])
    new_name: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        s = _settings(context)
        if not has_target(s):
            cls.poll_message_set("Pick a target first")
            return False
        return True

    def invoke(self, context, event):
        s = _settings(context)
        name = builder_name(context)
        if name and name != s.base_name:
            # the Base Builder's Name field differs from the ship in the save: ask first
            self.new_name = name
            self.rename = 'RENAME'
            return context.window_manager.invoke_props_dialog(self, width=380, title="Rename the ship?",
                                                              confirm_text="Order Up!")
        self.new_name = ""
        return self.execute(context)

    def draw(self, context):
        s = _settings(context)
        col = self.layout.column()
        col.label(text=f"In the save:  {s.base_name}")
        col.label(text=f"Base Builder Name:  {self.new_name}")
        col.separator()
        col.prop(self, "rename", expand=True)

    def execute(self, context):
        s = _settings(context)
        new_name = self.new_name if (self.new_name and self.rename == 'RENAME') else None
        objs, source, left_out = collect(context, s.include_hidden)
        s.last_source = source
        if not objs:
            _say(s, "Nothing to push: no visible parts", True)
            self.report({'WARNING'}, s.message)
            return {'CANCELLED'}
        try:
            msg = push(s, objs, new_name=new_name)
        except PassError as e:
            _say(s, str(e), True)
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        except Exception as e:
            _say(s, f"Push failed: {e}", True)
            self.report({'ERROR'}, s.message)
            return {'CANCELLED'}
        if left_out:
            msg += f"; {left_out} hidden left out"
        _say(s, msg)
        self.report({'INFO'}, msg)
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_pass_clear_target(bpy.types.Operator):
    bl_idname = "object.zk_pass_clear_target"
    bl_label = "Clear Target"
    bl_description = ("Forget the target, custom save folder, and legacy saved paths in this .blend. "
                      "Nothing in the save changes")
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        s = _settings(context)
        name = s.base_name
        s.account = s.account_label = s.files = s.base_type = s.base_name = s.galactic_address = ""
        s.save_root = ""
        s.save_name = ""
        s.slot, s.user_data = 0, -1
        s.last_push, s.last_parts, s.last_mtimes, s.last_source = 0.0, 0, "", ""
        _say(s, f"Target cleared ({name})" if name else "Target cleared")
        core.tag_redraw(context)
        return {'FINISHED'}


class ZK_OT_pass_install_lz4(bpy.types.Operator):
    bl_idname = "object.zk_pass_install_lz4"
    bl_label = "How to install lz4"
    bl_description = "Show manual lz4 installation guidance; this add-on does not install packages"
    bl_options = {'REGISTER', 'INTERNAL'}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=440)

    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text="The add-on does not download or install Python packages.")
        col.label(text="To enable save writing, manually install a reviewed lz4 wheel")
        col.label(text="compatible with Blender's bundled Python, then restart Blender.")

    def execute(self, context):
        self.report({'INFO'}, "Install a reviewed Blender-compatible lz4 wheel manually, then restart Blender")
        return {'FINISHED'}


class ZK_OT_pass_open_backups(bpy.types.Operator):
    bl_idname = "object.zk_pass_open_backups"
    bl_label = "Open Backups Folder"
    bl_description = "Open the folder with this target's save backups"
    bl_options = {'REGISTER', 'INTERNAL'}

    def execute(self, context):
        s = _settings(context)
        files = target_files(s)
        if not files:
            return {'CANCELLED'}
        folder = backup_dir(s, files[0])
        if not folder.is_dir():
            self.report({'INFO'}, "No backups yet: they are made on the first push")
            return {'CANCELLED'}
        bpy.ops.wm.path_open(filepath=str(folder))
        return {'FINISHED'}


class ZK_OT_pass_hud(bpy.types.Operator):
    bl_idname = "view3d.zk_pass_hud"
    bl_label = "Heads-up"
    bl_description = "Show or hide The Pass lines and the floating Order Up! button in the viewport"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        s = _settings(context)
        s.show_hud = not s.show_hud
        core.tag_redraw(context)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Import / export operators
# ---------------------------------------------------------------------------

def _import(op, context, name, objs):
    s = _settings(context)
    try:
        msg = import_ship(context, name, objs, s.import_mode)
        set_builder_name(context, name)   # so the next Order Up! doesn't ask to rename
    except Exception as e:
        _say(s, f"Import failed: {e}", True)
        op.report({'ERROR'}, s.message)
        return {'CANCELLED'}
    _say(s, msg)
    op.report({'INFO'}, msg)
    return {'FINISHED'}


class ZK_OT_pass_import_target(bpy.types.Operator):
    bl_idname = "object.zk_pass_import_target"
    bl_label = "Target Save"
    bl_description = "Import the target ship as it is in the save now"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return has_target(_settings(context))

    def execute(self, context):
        s = _settings(context)
        try:
            objs = to_readable(target_objects(newest(target_files(s)), s))
        except Exception as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        name = s.base_name
        return _import(self, context, s.base_name or name, objs)


class ZK_OT_pass_import_clipboard(bpy.types.Operator):
    bl_idname = "object.zk_pass_import_clipboard"
    bl_label = "Clipboard"
    bl_description = "Import a ship from JSON on the clipboard (a base or a list of parts, either key style)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            name, objs = parse_text(context.window_manager.clipboard)
        except PassError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        return _import(self, context, name or "Clipboard ship", objs)


class ZK_OT_pass_import_file(bpy.types.Operator):
    bl_idname = "object.zk_pass_import_file"
    bl_label = "File"
    bl_description = "Import a ship from a .json, .txt or .nmsship file"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default="*.json;*.txt;*.nmsship", options={'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        try:
            name, objs = read_file(self.filepath)
        except (PassError, OSError, zipfile.BadZipFile) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        return _import(self, context, name, objs)


class ZK_OT_pass_export_clipboard(bpy.types.Operator):
    bl_idname = "object.zk_pass_export_clipboard"
    bl_label = "Clipboard"
    bl_description = "Copy the ship (what Order Up! would push) to the clipboard as JSON"
    bl_options = {'REGISTER'}

    def execute(self, context):
        text, n = export_text(context, _settings(context))
        context.window_manager.clipboard = text
        self.report({'INFO'}, f"Copied {n} parts")
        return {'FINISHED'}


class ZK_OT_pass_export_file(bpy.types.Operator):
    bl_idname = "object.zk_pass_export_file"
    bl_label = "File"
    bl_description = "Save the ship (what Order Up! would push) as a .json or .txt file"
    bl_options = {'REGISTER'}

    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default="*.json;*.txt", options={'HIDDEN'})

    def invoke(self, context, event):
        s = _settings(context)
        if not self.filepath:
            self.filepath = re.sub(r'[\\/:*?"<>|]+', "_", s.base_name or "ship") + ".json"
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        path = self.filepath
        if not path.lower().endswith((".json", ".txt")):
            path += ".json"
        text, n = export_text(context, _settings(context))
        try:
            Path(path).write_text(text, encoding="utf-8")
        except OSError as e:
            self.report({'ERROR'}, f"Could not write {Path(path).name}: {e.strerror or e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Saved {n} parts to {Path(path).name}")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Heads-up
# ---------------------------------------------------------------------------

def ago(t):
    d = max(0, time.time() - t)
    if d < 60:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    return time.strftime("%d %b %H:%M", time.localtime(t))


def hud_lines(s):
    if not has_target(s):
        return []
    lines = [(f"The Pass · {s.base_name} · Slot {s.slot}", (1.0, 1.0, 1.0, 0.95))]
    if s.last_push:
        lines.append((f"Last push {ago(s.last_push)}, {s.last_parts} parts, verified", (0.8, 0.8, 0.8, 0.9)))
    else:
        lines.append(("Not pushed yet", (0.8, 0.8, 0.8, 0.9)))
    if s.message_bad and s.message:
        lines.append(("Last action failed: see The Pass panel", (1.0, 0.35, 0.3, 1.0)))
    elif s.last_source:
        lines.append((f"Parts from {s.last_source}", (0.65, 0.65, 0.65, 0.9)))
    return lines


_hud_handle = None


def draw_hud():
    import blf
    context = bpy.context
    scene = getattr(context, "scene", None)
    region = context.region
    if scene is None or region is None or not hasattr(scene, "ziggys_kitchen") or not poll(context):
        return
    s = scene.ziggys_kitchen.the_pass
    if not s.show_hud:
        return
    lines = hud_lines(s)
    if not lines:
        return
    ui = max(context.preferences.system.ui_scale, 0.5)
    size = int(12 * ui)
    right = region.width
    top = region.height
    area = getattr(context, "area", None)
    if area is not None and context.preferences.system.use_region_overlap:
        for r in area.regions:
            # sidebar drawn over the viewport on the right
            if r.type == 'UI' and r.width > 1 and r.x + r.width >= region.x + region.width - 2:
                right = min(right, r.x - region.x)
            if r.type in {'HEADER', 'TOOL_HEADER'} and r.height > 1 and r.y >= region.y + region.height - r.height - 2:
                top -= r.height
    space = getattr(context, "space_data", None)
    gizmo = bool(space is not None and getattr(space, "show_gizmo", False)
                 and getattr(space, "show_gizmo_navigate", False))
    if gizmo:   # just left of the navigation gizmo (its size is a preference)
        gsize = getattr(context.preferences.view, "gizmo_size_navigate_v3d", 80)
        right -= (gsize + 28) * ui
    else:       # where the gizmo would be
        right -= 20 * ui
    y = top - 20 * ui - size
    font = 0
    blf.size(font, size)
    for msg, colour in lines:
        w = blf.dimensions(font, msg)[0]
        x = right - w
        blf.color(font, 0.0, 0.0, 0.0, 0.8)
        blf.position(font, x + 1, y - 1, 0)
        blf.draw(font, msg)
        blf.color(font, *colour)
        blf.position(font, x, y, 0)
        blf.draw(font, msg)
        y -= size * 1.5


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def poll(context):
    """Expert tool: shown only when turned on in the add-on preferences."""
    try:
        addon = context.preferences.addons.get(__package__)
    except Exception:
        addon = None
    if addon is None or addon.preferences is None:
        return True          # not installed as an add-on (tests)
    return bool(getattr(addon.preferences, "show_the_pass", False))


def clear_report(context):
    """Another tool was opened: only the last message goes; the target stays."""
    s = _settings(context)
    if not s.message_bad:
        s.message = ""


def _wrap(text, width=44):
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return lines + ([cur] if cur else [])


def draw_header_buttons(layout, context):
    """Right side of The Pass header: Order Up!, visible even when the panel
    is collapsed. A red count in front of it = hidden parts left out of the
    push (the full line is in the panel)."""
    s = _settings(context)
    row = layout.row(align=True)
    hidden = 0 if s.include_hidden else hidden_count(context)
    if hidden:
        warn = row.row()
        warn.alert = True
        warn.label(text=str(hidden), icon='ERROR')
    sub = row.row(align=True)
    sub.enabled = lz4_module() is not None
    sub.operator(ZK_OT_pass_push.bl_idname, text="Order Up!")


# The ship symbol before the ship's name (user, 2026-11-30: "more like a jet or space ship"):
# a 32 x 32 white jet seen from above, as a PNG written to the temp folder and loaded as a
# preview (setting preview pixels directly gave blank icons, The Cleaver 0.11.28).
SHIP_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAC9ElEQVR42sWXO2gUURSGv7k78YVGEyNGEHywPkBE8YUpFKJYKFrZCCKKWCiIIILY2NhZKBhBAiKCjXUsg5JCQZNgKSimsPEBSxBFgybzsPmvnAyTye4s2SwMezlz7zn/+e9/zr0T1Go15vPnSq4L9L8M6MzYWgLArzsOnNa4Mh8MHBMIgLSMo7Bk8FgZ9wDLgYXAX71L55oBH2QbsBHoAnaU9eea2LajZisOlxViGQCe4j3GtqusDpoB0G1s3a0CEACJxquM3Y+TRrehbBm2mwaExu2t6AOB1nQBHcbeIZubawZC0bxE41RPKFvSaG9xDWQeApPABqDPBPdPH1DVnEq9TNQDoKIAEXAKGAV6zXrvoxcYBs6oU6b1nA+uDspjtdtHwFNgpWxBTnvuBJ7o8fPCIjZcgT1Q1geBEeD8LJl5pmKxMAockY8ZY7kCoaXATWAI2CxHs+1toDmRtDII3DY+wyIAdnEVeAHcMs0nLFEtCXAdeAXslG+rm2kAPH3nJKZDWhCYeamcxjlBY8OcFWgE7ANeA1cNsMDutQNWSzyPJSZ/5sdyEpu5M2nAGUFGGR+LgLvAM20PQBCKringosQzAbQZ9dpgk8B7YFxll5rtG5LytwILcsBFWn8C+A6cBcIwMwl1NP/7BryTot9oPCZKhzMAbqhaqrqs7NcxvR1Yo4TC7L3BAvgDfFCgEeCtsv2RQ/eKAtuYngFzc94C7Ab2CtjEf+Wb74KlepHkVIpTtk7ve4CXZq4DDkhozogsyfEXCNTPbBX80uSKmKkYJ5FxFItmzDmAbLGplMgAccZn6oPn9YGsgtNMZ5wCLgH9cu5Mxv3AlZzOZwHFJk5uH0gLbkEpcB94oCrxfcMDbQPuAQ81nul2NC2Oq+MYDtQjBoDLCujMVoWmByTABeA5sD6bbZkPE1+/11S/HtRX4LPUHgGbgLUC6gV5BzipGFFZAF54g8An4KP+vwC/M3MX63a8TofXeMZHPsVNfJ7bLhmX/Tb8B4hIzhEB71MBAAAAAElFTkSuQmCC")
_icon = {"coll": None}


def ship_icon():
    """icon_value of the ship symbol, or 0 (no previews / no GPU: background Blender)."""
    coll = _icon["coll"]
    if coll is None:
        try:
            import base64
            import tempfile
            import bpy.utils.previews as previews
            path = os.path.join(tempfile.gettempdir(), "zk_pass_ship.png")
            with open(path, "wb") as f:
                f.write(base64.b64decode(SHIP_PNG))
            coll = previews.new()
            coll.load("ship", path, 'IMAGE')
        except Exception as e:      # noqa: BLE001
            print("Ziggy's Kitchen: The Pass ship icon not made:", e)
            coll = {}
        _icon["coll"] = coll
    try:
        return coll["ship"].icon_id if coll else 0
    except (KeyError, AttributeError):
        return 0


def _old_save_name(s):
    """A target picked before save_name existed: read the slot's name once (cached)."""
    if not s.account or not s.slot:
        return ""
    return _cached("save_name", (s.save_root, s.account, s.slot),
                   lambda: save_title(save_root(s) / s.account, s.slot))


def draw(layout, context):
    s = _settings(context)
    box = layout.box().column(align=True)
    if has_target(s):
        # Ship / account / save slot, one per line (user, 2026-11-30)
        if s.base_type == CORVETTE:
            ship = ship_icon()
            text = f"{s.base_name}   Ship Slot {s.user_data}"
            if ship:
                box.label(text=text, icon_value=ship)
            else:
                box.label(text=text, icon='AUTO')        # no GPU (background): a built-in icon
        else:
            box.label(text=f"{s.base_name}   {TYPE_LABELS.get(s.base_type, s.base_type)}", icon='HOME')
        acc = s.account_label or s.account
        if acc.startswith("st_"):           # a pin target from before 0.12.4: the Steam name if it can be found
            acc = _cached("acc_label", (s.save_root, acc), lambda: account_label(save_root(s), acc))
        box.label(text=f"Acct.: {acc}", icon='BLANK1')    # lined up under the name
        title = s.save_name or _old_save_name(s)
        box.label(text=f"Save Slot:  {s.slot}. {title}" if title else f"Save Slot:  {s.slot}", icon='BLANK1')
    else:
        box.label(text="No target yet", icon='INFO')
    row = box.row(align=True)
    row.operator(ZK_OT_pass_target.bl_idname, text="Change Target" if has_target(s) else "Pick Target")
    row.operator(ZK_OT_pass_take_pin.bl_idname)
    if has_target(s):
        row.operator(ZK_OT_pass_clear_target.bl_idname, text="", icon='X')

    lz = lz4_module()
    if lz is None:
        col = layout.column()
        col.alert = True
        col.label(text="Writing saves needs the lz4 package", icon='ERROR')
        layout.operator(ZK_OT_pass_install_lz4.bl_idname, text="Installation instructions", icon='INFO')

    # Order Up! is in the panel header (draw_header_buttons), so it always shows
    hidden = 0 if s.include_hidden else hidden_count(context)
    if hidden:
        col = layout.column()
        col.alert = True
        col.label(text=f"{hidden} hidden part{'s' if hidden != 1 else ''} won't be pushed to the save",
                  icon='ERROR')
    layout.prop(s, "include_hidden")

    if s.message:
        col = layout.column(align=True)
        col.alert = s.message_bad
        for i, line in enumerate(_wrap(s.message)):
            col.label(text=line, icon=('ERROR' if s.message_bad else 'CHECKMARK') if i == 0 else 'BLANK1')

    row = layout.row(align=True)
    row.operator(ZK_OT_pass_open_backups.bl_idname, text=f"Backups ({KEEP_BACKUPS} kept)", icon='FILE_FOLDER')
    row.operator(ZK_OT_pass_hud.bl_idname, text="Hide Heads-up" if s.show_hud else "Show Heads-up",
                 icon='HIDE_OFF' if s.show_hud else 'HIDE_ON')
    if s.show_hud:
        layout.prop(s, "button_opacity", slider=True)

    header, body = layout.panel("ZK_pass_io", default_closed=True)
    header.label(text="Import / Export")
    if body is not None:
        body.label(text="Import from")
        row = body.row(align=True)
        row.operator(ZK_OT_pass_import_target.bl_idname)
        row.operator(ZK_OT_pass_import_clipboard.bl_idname)
        row.operator(ZK_OT_pass_import_file.bl_idname)
        body.label(text="Imported ship goes into")
        body.row().prop(s, "import_mode", expand=True)
        body.separator()
        body.label(text="Export to")
        row = body.row(align=True)
        row.operator(ZK_OT_pass_export_clipboard.bl_idname)
        row.operator(ZK_OT_pass_export_file.bl_idname)
        body.row().prop(s, "export_keys", expand=True)


# ---------------------------------------------------------------------------
# Floating Order Up! button (lower-right corner of the viewport)
# ---------------------------------------------------------------------------
# A viewport gizmo, so Blender handles hover and click (no modal operator
# running all the time). A gizmo fires on mouse PRESS; if it ran Order Up!
# straight away, the rename dialog would open under the mouse and the
# button RELEASE would land on its confirm button (pushing without asking).
# So the gizmo runs view3d.zk_pass_button, which waits for the release and
# only then runs object.zk_pass_push through invoke, like the header button.
# Releasing outside the button cancels, like any button.
# It sits in the lower-right corner of the part of the viewport the sidebar
# (N) and toolbar don't cover, follows the heads-up toggle, and steps aside
# while the Kitchen Window D-pad is up (that is the D-pad's corner). Turning
# viewport gizmos off hides it too; the header button is always there.

BUTTON_W, BUTTON_H, BUTTON_MARGIN = 112, 34, 20     # px at UI scale 1
BUTTON_COLOUR = (0.85, 0.42, 0.10)                  # warm orange: the kitchen's call
_hidden_cache = [0.0, None, 0]                      # time, scene pointer, count


def _hidden_soon(context):
    """hidden_count, at most twice a second (the viewport redraws a lot)."""
    now, scene = time.monotonic(), context.scene.as_pointer()
    if _hidden_cache[1] != scene or now - _hidden_cache[0] > 0.5:
        _hidden_cache[:] = [now, scene, hidden_count(context)]
    return _hidden_cache[2]


def _dpad_up(context):
    """The Kitchen Window D-pad is showing (it uses the lower-right corner)."""
    try:
        from . import kitchen_window
        return kitchen_window.is_open(context) and kitchen_window._settings(context).show_dpad
    except Exception:
        return False


def button_rect(context, region):
    """(x, y, w, h) of the floating button in region pixels: lower-right
    corner of the clear viewport (not under the sidebar or toolbar)."""
    ui = max(context.preferences.system.ui_scale, 0.5)
    try:
        from . import kitchen_window
        x0, y0, x1, y1 = kitchen_window._clear_bounds(context, region)
    except Exception:
        x0, y0, x1, y1 = 0.0, 0.0, float(region.width), float(region.height)
    w, h, m = BUTTON_W * ui, BUTTON_H * ui, BUTTON_MARGIN * ui
    return x1 - m - w, y0 + m, w, h


def show_button(context):
    s = _settings(context)
    return poll(context) and has_target(s) and s.show_hud and not _dpad_up(context)


def _pill(x, y, w, h, steps=10):
    """Triangles of a rounded rectangle (fully round ends)."""
    r = h / 2
    pts = []
    for cx, a0 in ((x + w - r, -math.pi / 2), (x + r, math.pi / 2)):
        for i in range(steps + 1):
            a = a0 + math.pi * i / steps
            pts.append((cx + r * math.cos(a), y + r + r * math.sin(a)))
    c = (x + w / 2, y + h / 2)
    return [p for i in range(len(pts)) for p in (c, pts[i], pts[(i + 1) % len(pts)])]


def _draw_2d(tris, colour):
    import gpu
    from gpu_extras.batch import batch_for_shader
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    batch = batch_for_shader(sh, 'TRIS', {"pos": tris})
    gpu.state.blend_set('ALPHA')
    sh.uniform_float("color", colour)
    batch.draw(sh)
    gpu.state.blend_set('NONE')


class ZK_OT_pass_button(bpy.types.Operator):
    """Click on the floating Order Up! button: waits for the mouse release."""
    bl_idname = "view3d.zk_pass_button"
    bl_label = "Order Up!"
    bl_description = ZK_OT_pass_push.bl_description
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return ZK_OT_pass_push.poll(context)

    def invoke(self, context, event):
        if event.value == 'RELEASE':          # already released: nothing to wait for
            return self._push(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            return self._push(context, event)
        return {'RUNNING_MODAL'}

    def _push(self, context, event):
        region = context.region
        if region is None or not released_on_button(context, region, event.mouse_region_x, event.mouse_region_y):
            return {'CANCELLED'}
        _run_push()
        return {'FINISHED'}


def _run_push():
    """Order Up! through invoke (rename prompt), now that the mouse is up."""
    bpy.ops.object.zk_pass_push('INVOKE_DEFAULT')


def released_on_button(context, region, x, y):
    bx, by, bw, bh = button_rect(context, region)
    return bx <= x <= bx + bw and by <= y <= by + bh


class ZK_GT_order_up(bpy.types.Gizmo):
    bl_idname = "ZK_GT_order_up"

    def setup(self):
        self.use_draw_modal = False

    def _rect(self, context):
        return button_rect(context, context.region)

    def test_select(self, context, location):
        x, y, w, h = self._rect(context)
        return 0 if x <= location[0] <= x + w and y <= location[1] <= y + h else -1

    def draw(self, context):
        import blf
        s = _settings(context)
        ui = max(context.preferences.system.ui_scale, 0.5)
        x, y, w, h = self._rect(context)
        alpha = 1.0 if self.is_highlight else s.button_opacity
        ready = lz4_module() is not None
        base = BUTTON_COLOUR if ready else (0.35, 0.35, 0.35)
        if self.is_highlight and ready:
            base = tuple(min(1.0, c * 1.15 + 0.05) for c in base)
        _draw_2d(_pill(x - 1, y - 1, w + 2, h + 2), (0.0, 0.0, 0.0, 0.5 * alpha))   # thin dark edge
        _draw_2d(_pill(x, y, w, h), (*base, alpha))
        font = 0
        size = int(14 * ui)
        blf.size(font, size)
        text = "Order Up!"
        tw, th = blf.dimensions(font, text)
        blf.color(font, 1.0, 1.0, 1.0, alpha if ready else 0.6 * alpha)
        blf.position(font, x + (w - tw) / 2, y + (h - th) / 2 + 1, 0)
        blf.draw(font, text)
        hidden = 0 if s.include_hidden else _hidden_soon(context)
        if hidden:   # red badge on the top-left: hidden parts left out of the push
            bh = 18 * ui
            label = str(hidden)
            blf.size(font, int(11 * ui))
            lw = blf.dimensions(font, label)[0]
            bw = max(bh, lw + 10 * ui)
            bx, by = x - bw / 3, y + h - bh * 2 / 3
            _draw_2d(_pill(bx, by, bw, bh), (0.85, 0.12, 0.10, max(alpha, 0.9)))
            blf.color(font, 1.0, 1.0, 1.0, 1.0)
            blf.position(font, bx + (bw - lw) / 2, by + 5 * ui, 0)
            blf.draw(font, label)


class ZK_GGT_order_up(bpy.types.GizmoGroup):
    bl_idname = "ZK_GGT_order_up"
    bl_label = "The Pass: Order Up!"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'PERSISTENT', 'SHOW_MODAL_ALL'}

    @classmethod
    def poll(cls, context):
        try:
            return show_button(context)
        except Exception:
            return False

    def setup(self, context):
        gz = self.gizmos.new(ZK_GT_order_up.bl_idname)
        gz.target_set_operator(ZK_OT_pass_button.bl_idname)
        self.button = gz


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

property_classes = (ZK_PG_the_pass,)
classes = (ZK_OT_pass_target, ZK_OT_pass_take_pin, ZK_OT_pass_push, ZK_OT_pass_clear_target, ZK_OT_pass_install_lz4,
           ZK_OT_pass_open_backups, ZK_OT_pass_hud, ZK_OT_pass_import_target, ZK_OT_pass_import_clipboard,
           ZK_OT_pass_import_file, ZK_OT_pass_export_clipboard, ZK_OT_pass_export_file,
           ZK_OT_pass_button, ZK_GT_order_up, ZK_GGT_order_up)


def register_properties():
    for cls in property_classes:
        bpy.utils.register_class(cls)


def unregister_properties():
    for cls in reversed(property_classes):
        bpy.utils.unregister_class(cls)


def register():
    global _hud_handle
    for cls in classes:
        bpy.utils.register_class(cls)
    if not bpy.app.background:
        _hud_handle = bpy.types.SpaceView3D.draw_handler_add(draw_hud, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    global _hud_handle
    if _hud_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_hud_handle, 'WINDOW')
        _hud_handle = None
    coll = _icon["coll"]
    if coll:
        try:
            import bpy.utils.previews as previews
            previews.remove(coll)
        except Exception:     # noqa: BLE001
            pass
    _icon["coll"] = None
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
