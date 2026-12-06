"""Model Monkey: import a .zip (or .rar) of a 3D model with its textures wired up.

A Ziggy's Kitchen tool since 0.11.23 (it was the separate "Model Monkey"
add-on, 1.0.2-1.0.6). File > Import > Model Pack (.zip, .rar), the Model
Monkey panel in the Ziggy's Kitchen tab (the watch folder went in 0.11.24, user). (Blender itself
hard-wires .zip drag-and-drop onto the window to its extension installer, so
dropping directly on the viewport can't be intercepted.) Extracts the pack
safely, finds every importable model, asks which ones you want when there is
more than one, imports them into their own collections, repairs missing
texture paths and builds Principled BSDF node trees from the PBR maps it
finds. Its preferences sit in Ziggy's Kitchen's add-on preferences
(.model_monkey) and are kept across updates with the others.
"""

import json
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import time
import zipfile
from collections import namedtuple

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty,
                       FloatProperty, StringProperty)

from . import mm_texmatch as texmatch, mm_threemf as threemf

PKG = __package__ or __name__     # the Ziggy's Kitchen package (preferences, user folder)

KEY = "model_monkey"
TITLE = "Model Monkey"
ICON = 'MONKEY'
STANDALONE = "model_monkey"         # the old separate add-on's id

MODEL_EXTS = {".fbx", ".obj", ".gltf", ".glb", ".dae", ".stl", ".ply",
              ".usd", ".usda", ".usdc", ".usdz", ".blend", ".3mf"}
# Keep model packs small enough for ordinary machines. These limits apply to
# the outer pack and every nested pack combined, not separately per archive.
MAX_UNCOMPRESSED = 4 * 1024 ** 3
MAX_FILE_BYTES = 1024 ** 3
MAX_ARCHIVE_ENTRIES = 20000
MAX_NESTED_ARCHIVES = 64
MAX_CENTRAL_DIRECTORY_BYTES = 64 * 1024 ** 2
MARKER = ".model_monkey.json"
REPORT_TEXT = "Model Monkey Import Report"

ModelEntry = namedtuple("ModelEntry", "rel path size")
Job = namedtuple("Job", "zip_path extract_dir models reused")

_PENDING = {}   # token -> Job, for the model-picker dialog


# --------------------------------------------------------------------------
# Preferences
# --------------------------------------------------------------------------

def _pref_changed(self, context):
    """Preferences are kept in Ziggy's Kitchen's preferences.json (survive updates)."""
    if SAVE_HOOK is not None:
        SAVE_HOOK()


SAVE_HOOK = None        # set by the package: saves the kept preferences


class ZK_PG_mm_prefs(bpy.types.PropertyGroup):
    """Model Monkey preferences: preferences.addons[<Ziggy's Kitchen>].preferences.model_monkey"""

    extract_location: EnumProperty(
        name="Extract To",
        description="Where dropped zips are unpacked. Textures stay linked to "
                    "these files, so pick somewhere permanent",
        items=[
            ('BESIDE_ZIP', "Next to the zip", "A folder named after the zip, beside it"),
            ('BESIDE_BLEND', "Next to the .blend", "imported_models/ beside the saved .blend (falls back to cache if unsaved)"),
            ('CACHE', "Blender user folder", "Inside Blender's per-user data folder"),
            ('CUSTOM', "Custom folder", "A folder you choose"),
        ],
        default='BESIDE_ZIP', update=_pref_changed)
    custom_dir: StringProperty(name="Custom Folder", subtype='DIR_PATH', update=_pref_changed)

    use_ao: BoolProperty(
        name="Multiply AO into Base Color",
        description="Bake the ambient-occlusion map into the base color",
        default=True, update=_pref_changed)
    ao_strength: FloatProperty(name="AO Strength", min=0.0, max=1.0, default=1.0, update=_pref_changed)
    normal_convention: EnumProperty(
        name="Normal Maps",
        description="Convention to assume when the file name doesn't say "
                    "(names containing DX/DirectX or GL/OpenGL always win)",
        items=[('OPENGL', "OpenGL (Blender, Substance default)", ""),
               ('DIRECTX', "DirectX (Unreal, some game rips)", "")],
        default='OPENGL', update=_pref_changed)
    use_emission: BoolProperty(name="Connect Emissive Maps", default=True, update=_pref_changed)
    assign_lone_set: BoolProperty(
        name="Guess when only one texture set exists",
        description="If a single material has no name match but there is "
                    "exactly one unused texture set, assign it",
        default=True, update=_pref_changed)
    pack_images: BoolProperty(
        name="Pack Textures Into .blend",
        description="Embed the images so the .blend doesn't depend on the "
                    "extracted folder (makes the file larger)",
        default=False, update=_pref_changed)
    material_preview: BoolProperty(name="Switch Viewport to Material Preview", default=True, update=_pref_changed)
    frame_imported: BoolProperty(name="Frame Imported Objects", default=True, update=_pref_changed)
    pair_leftover_sets: BoolProperty(
        name="Pair leftover texture sets by the maps a material lacks",
        description="When a texture set matched no material by name, give it to the material that is "
                    "missing the maps it holds (largest material first). Needs at least two maps "
                    "to fit; glass-like materials are skipped",
        default=True, update=_pref_changed)
    fix_metallic: BoolProperty(
        name="Reset Metallic 1.0 when no metallic map",
        description="FBX / OBJ / DAE importers often leave Metallic at 1.0, which renders a textured "
                    "model as dark chrome. Set it to 0 when the material has textures but no "
                    "metallic map (.blend, glTF and USD files are left alone)",
        default=True, update=_pref_changed)
    last_dir: StringProperty(
        name="Last Folder",
        description="Folder of the last zip imported; the file dialog opens here",
        subtype='DIR_PATH', options={'HIDDEN'}, update=_pref_changed)

    def draw(self, layout):
        col = layout.column()
        col.prop(self, "extract_location")
        if self.extract_location == 'CUSTOM':
            col.prop(self, "custom_dir")
        col.separator()
        col.prop(self, "normal_convention")
        col.prop(self, "use_ao")
        if self.use_ao:
            col.prop(self, "ao_strength")
        col.prop(self, "use_emission")
        col.prop(self, "assign_lone_set")
        col.prop(self, "pair_leftover_sets")
        col.prop(self, "fix_metallic")
        col.separator()
        col.prop(self, "pack_images")
        col.prop(self, "material_preview")
        col.prop(self, "frame_imported")
        col.separator()


class _DefaultPrefs:
    extract_location = 'BESIDE_ZIP'
    custom_dir = ""
    use_ao = True
    ao_strength = 1.0
    normal_convention = 'OPENGL'
    use_emission = True
    assign_lone_set = True
    pack_images = False
    material_preview = True
    frame_imported = True
    fix_metallic = True
    pair_leftover_sets = True
    last_dir = ""


KEPT = ("extract_location", "custom_dir", "use_ao", "ao_strength", "normal_convention", "use_emission",
        "assign_lone_set", "pack_images", "material_preview", "frame_imported",
        "pair_leftover_sets", "fix_metallic", "last_dir")


def get_prefs(context=None):
    context = context or bpy.context
    try:
        return context.preferences.addons[PKG].preferences.model_monkey
    except Exception:
        return _DefaultPrefs()


def prefs_dict(prefs):
    return {k: getattr(prefs, k) for k in KEPT}


def apply_prefs(prefs, kept):
    for k in KEPT:
        if k in kept:
            try:
                if getattr(prefs, k) != kept[k]:
                    setattr(prefs, k, kept[k])
            except (TypeError, ValueError, AttributeError):
                pass


def standalone_on(context=None):
    """The old separate Model Monkey add-on is enabled too (its own menu entry,
    and panel would then run beside these)."""
    context = context or bpy.context
    try:
        return any(k == STANDALONE or k.endswith("." + STANDALONE) for k in context.preferences.addons.keys())
    except Exception:
        return False


def standalone_prefs(context=None):
    context = context or bpy.context
    for k in context.preferences.addons.keys():
        if k == STANDALONE or k.endswith("." + STANDALONE):
            return context.preferences.addons[k].preferences
    return None


_LAST_DIR = ""   # session fallback when the preferences can't hold it


def remember_dir(prefs, zip_path):
    """Remember the folder of the zip just imported so the file dialog opens there next time."""
    global _LAST_DIR
    folder = os.path.dirname(os.path.abspath(zip_path))
    if not os.path.isdir(folder):
        return
    _LAST_DIR = folder
    try:
        prefs.last_dir = folder
    except Exception:
        pass


def last_dir(prefs):
    """Folder for the file dialog to start in, or "" to let Blender choose."""
    for cand in (getattr(prefs, "last_dir", ""), _LAST_DIR):
        if cand:
            cand = bpy.path.abspath(cand)
            if os.path.isdir(cand):
                return cand
    return ""


# --------------------------------------------------------------------------
# Zip extraction
# --------------------------------------------------------------------------

def _safe_name(text):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip(" .")
    return text or "model_pack"


def _cache_root():
    try:
        return bpy.utils.extension_path_user(PKG, path="models", create=True)
    except Exception:
        base = bpy.utils.user_resource('DATAFILES', path="model_monkey", create=True)
        return os.path.join(base, "models")


def _base_dir(zip_path, prefs, notes):
    loc = prefs.extract_location
    if loc == 'BESIDE_ZIP':
        return os.path.dirname(os.path.abspath(zip_path))
    if loc == 'BESIDE_BLEND':
        if bpy.data.filepath:
            return os.path.join(os.path.dirname(bpy.data.filepath), "imported_models")
        notes.append("The .blend isn't saved yet, so the zip was extracted to Blender's user folder instead.")
    if loc == 'CUSTOM' and prefs.custom_dir:
        return bpy.path.abspath(prefs.custom_dir)
    return _cache_root()


def _marker_matches(folder, zip_path):
    try:
        with open(os.path.join(folder, MARKER), "r", encoding="utf-8") as fh:
            m = json.load(fh)
        st = os.stat(zip_path)
        return (m.get("size") == st.st_size and
                abs(m.get("mtime", 0) - st.st_mtime) < 2)
    except Exception:
        return False


def _choose_folder(base, stem, zip_path):
    """Return (folder, reuse).  Reuses a previous extraction of the same zip."""
    n = 1
    while True:
        cand = os.path.join(base, stem if n == 1 else "%s_%d" % (stem, n))
        if not os.path.exists(cand):
            return cand, False
        if _marker_matches(cand, zip_path):
            return cand, True
        n += 1


RAR_HELP = ("Model Monkey needs 7-Zip/7zz so it can validate every .rar member before extraction. "
            "Other extractors are not used. Or extract the .rar yourself and zip the model with its textures")
JUNK_NAMES = (".DS_Store", "Thumbs.db", "desktop.ini")


class _ExtractBudget:
    """One byte/entry allowance shared by every extraction in an import job."""
    def __init__(self):
        self.entries = 0
        self.bytes = 0

    def check(self, entries=0, size=0):
        if self.entries + entries > MAX_ARCHIVE_ENTRIES:
            raise ValueError("Archive contains more than 20,000 entries; refusing to extract.")
        if self.bytes + size > MAX_UNCOMPRESSED:
            raise ValueError("Archive expands to more than 4 GB in total; refusing to extract.")

    @staticmethod
    def check_file(size):
        if size > MAX_FILE_BYTES:
            raise ValueError("An archive file is larger than 1 GB; refusing to extract.")

    def add_entry(self):
        self.check(entries=1)
        self.entries += 1

    def add_bytes(self, size):
        self.check(size=size)
        self.bytes += size

    def check_current(self, entries, size):
        self.check(entries=entries, size=size)


def _tree_usage(root):
    """Measure a temporary extraction without following links."""
    entries = total = 0
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as children:
            for child in children:
                entries += 1
                if entries > MAX_ARCHIVE_ENTRIES:
                    raise ValueError("Archive contains more than 20,000 entries; refusing to extract.")
                if _is_link(child.path):
                    continue
                if child.is_dir(follow_symlinks=False):
                    pending.append(child.path)
                elif child.is_file(follow_symlinks=False):
                    size = child.stat(follow_symlinks=False).st_size
                    _ExtractBudget.check_file(size)
                    total += size
                    if total > MAX_UNCOMPRESSED:
                        raise ValueError("Archive expands to more than 4 GB in total; refusing to extract.")
    return entries, total


def _is_link(path):
    try:
        st = os.lstat(path)
    except OSError:
        return True
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & reparse)


def _account_existing_tree(root, budget):
    entries, size = _tree_usage(root)
    budget.check(entries=entries, size=size)
    budget.entries += entries
    budget.bytes += size


def _zip_entry_count(archive):
    """Validate EOCD/ZIP64 and central-directory bounds before ZipFile allocates entries."""
    archive.seek(0, os.SEEK_END)
    file_size = archive.tell()
    tail_size = min(file_size, 22 + 65535 + 20)
    tail_start = file_size - tail_size
    archive.seek(tail_start)
    tail = archive.read(tail_size)
    marker = b"PK\x05\x06"
    index = tail.rfind(marker)
    while index >= 0:
        if index + 22 <= len(tail):
            fields = struct.unpack_from("<4s4H2LH", tail, index)
            comment_size = fields[7]
            if index + 22 + comment_size == len(tail):
                break
        index = tail.rfind(marker, 0, index)
    if index < 0:
        raise ValueError("Could not safely locate the ZIP directory; refusing to extract.")

    _sig, disk, cd_disk, disk_count, total_count, cd_size, cd_offset, _comment = struct.unpack_from(
        "<4s4H2LH", tail, index)
    eocd_abs = tail_start + index
    locator_abs = eocd_abs - 20
    if index >= 20 and tail[index - 20:index - 16] == b"PK\x06\x07":
        locator = struct.unpack_from("<4sLQL", tail, index - 20)
        _loc_sig, zip64_disk, zip64_offset, disk_count_total = locator
        if zip64_disk != 0 or disk_count_total != 1 or zip64_offset >= locator_abs:
            raise ValueError("Multi-disk or invalid ZIP64 archive; refusing to extract.")
        archive.seek(zip64_offset)
        record = archive.read(56)
        if len(record) != 56:
            raise ValueError("Incomplete ZIP64 directory; refusing to extract.")
        values = struct.unpack("<4sQ2H2L4Q", record)
        (zsig, zsize, _made, _needed, zdisk, zcd_disk, zdisk_count, ztotal_count,
         zcd_size, zcd_offset) = values
        if zsig != b"PK\x06\x06" or zsize < 44 or zip64_offset + 12 + zsize != locator_abs:
            raise ValueError("Invalid ZIP64 directory record; refusing to extract.")
        if zdisk != 0 or zcd_disk != 0 or zdisk_count != ztotal_count:
            raise ValueError("Multi-disk or inconsistent ZIP64 archive; refusing to extract.")
        if (disk not in (0, 0xFFFF) or cd_disk not in (0, 0xFFFF) or
                disk_count not in (0xFFFF, zdisk_count) or total_count not in (0xFFFF, ztotal_count) or
                cd_size not in (0xFFFFFFFF, zcd_size) or cd_offset not in (0xFFFFFFFF, zcd_offset)):
            raise ValueError("ZIP and ZIP64 directory records disagree; refusing to extract.")
        total_count, disk_count = ztotal_count, zdisk_count
        cd_size, cd_offset = zcd_size, zcd_offset
        cd_end = zip64_offset
    else:
        if any(v == 0xFFFF for v in (disk_count, total_count)) or any(
                v == 0xFFFFFFFF for v in (cd_size, cd_offset)):
            raise ValueError("ZIP64 directory locator is missing or invalid; refusing to extract.")
        if disk != 0 or cd_disk != 0:
            raise ValueError("Multi-disk ZIP archive; refusing to extract.")
        if disk_count != total_count:
            raise ValueError("Inconsistent ZIP entry count; refusing to extract.")
        cd_end = eocd_abs

    if total_count > MAX_ARCHIVE_ENTRIES:
        raise ValueError("Archive contains more than 20,000 entries; refusing to extract.")
    if cd_size > MAX_CENTRAL_DIRECTORY_BYTES:
        raise ValueError("ZIP directory is larger than 64 MB; refusing to inspect it.")
    cd_start = cd_end - cd_size
    if cd_start < 0 or cd_start + cd_size != cd_end or cd_offset > cd_start:
        raise ValueError("ZIP directory bounds are invalid; refusing to extract.")

    # Count actual central-directory headers as well as trusting the EOCD count. This
    # catches a forged low count before ZipFile can walk a much larger directory.
    archive.seek(cd_start)
    for _ in range(total_count):
        header = archive.read(46)
        if len(header) != 46:
            raise ValueError("ZIP directory is truncated; refusing to extract.")
        fields = struct.unpack("<4s6H3L5H2L", header)
        if fields[0] != b"PK\x01\x02":
            raise ValueError("ZIP directory contains an invalid entry; refusing to extract.")
        variable = fields[10] + fields[11] + fields[12]
        if archive.tell() + variable > cd_end:
            raise ValueError("ZIP directory entry is out of bounds; refusing to extract.")
        archive.seek(variable, os.SEEK_CUR)
    if archive.tell() != cd_end:
        raise ValueError("ZIP directory count does not match its entries; refusing to extract.")
    return total_count


_NO_WINDOW = ({"creationflags": 0x08000000} if os.name == "nt" else {})   # no console flash on Windows


def rar_tools():
    """7-Zip CLIs only: their technical listing is checked before any member is extracted."""
    found = []
    pf = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramW6432")]
    pf = [p for p in dict.fromkeys(pf) if p]
    for name in ("7z", "7zz"):          # 7za / 7zr have no RAR codec
        exe = shutil.which(name)
        if exe:
            found.append(("7z", exe))
    for base in pf:
        exe = os.path.join(base, "7-Zip", "7z.exe")
        if os.path.isfile(exe):
            found.append(("7z", exe))
    seen, out = set(), []
    for kind, exe in found:
        key = os.path.normcase(os.path.realpath(exe))
        if key not in seen:
            seen.add(key)
            out.append((kind, exe))
    return out


def _unrar_command(kind, exe, archive, out_dir):
    return [exe, "x", "-y", "-bd", "-o" + out_dir, archive]


MAX_RAR_LISTING_BYTES = 16 * 1024 ** 2


def _validate_rar_member(name):
    if not name or len(name) > 4096 or "\x00" in name:
        raise ValueError("RAR listing contains an invalid member path; refusing to extract.")
    normalized = name.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    if (not parts or normalized.startswith("/") or ".." in parts or
            re.match(r"^[A-Za-z]:", parts[0]) or
            any(re.match(r"^[A-Za-z]:", p) for p in parts)):
        raise ValueError("RAR listing contains an absolute or traversal path; refusing to extract.")
    if os.name == "nt" and any(any(c in p for c in '<>:"|?*') or p.endswith((".", " ")) for p in parts):
        raise ValueError("RAR listing contains a Windows-special path; refusing to extract.")
    return "/".join(parts).casefold()


def _rar_preflight(exe, archive, budget):
    """Parse 7-Zip's technical listing and reject unknown, unsafe, or linked members."""
    command = [exe, "l", "-slt", "-sccUTF-8", os.path.abspath(archive)]
    with tempfile.TemporaryFile(mode="w+b") as output:
        proc = subprocess.Popen(command, stdout=output, stderr=subprocess.DEVNULL, **_NO_WINDOW)
        started = time.monotonic()
        while proc.poll() is None:
            if os.fstat(output.fileno()).st_size > MAX_RAR_LISTING_BYTES:
                proc.kill()
                proc.wait()
                raise ValueError("RAR listing is too large to validate; refusing to extract.")
            if time.monotonic() - started > 120:
                proc.kill()
                proc.wait()
                raise ValueError("Timed out validating RAR contents; refusing to extract.")
            time.sleep(0.05)
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, command)
        if os.fstat(output.fileno()).st_size > MAX_RAR_LISTING_BYTES:
            raise ValueError("RAR listing is too large to validate; refusing to extract.")
        output.seek(0)
        text = output.read(MAX_RAR_LISTING_BYTES + 1).decode("utf-8", errors="replace")

    records, current = [], {}
    in_members = False
    for line in text.splitlines():
        if line.strip() == "----------":
            if current:
                records.append(current)
                current = {}
            in_members = True
            continue
        if not in_members:
            continue
        if not line.strip():
            if current:
                records.append(current)
                current = {}
            continue
        key, separator, value = line.partition(" = ")
        if not separator or key in current:
            raise ValueError("RAR listing format is unrecognized; refusing to extract.")
        current[key] = value
    if current:
        records.append(current)
    if not records:
        raise ValueError("RAR listing contains no verifiable members; refusing to extract.")

    seen = set()
    total = 0
    for record in records:
        name = record.get("Path")
        folder = record.get("Folder")
        if name is None or folder not in ("+", "-"):
            raise ValueError("RAR listing omits a member path or type; refusing to extract.")
        if any(key in record for key in ("Symbolic Link", "Hard Link", "Reparse Point", "Alternate Stream")):
            raise ValueError("RAR contains a link or alternate stream; refusing to extract.")
        attrs = record.get("Attributes")
        if not attrs:
            raise ValueError("RAR listing omits member attributes; refusing to extract.")
        permissions = re.search(r"(?:^|\s)([\-dlcbps][rwx-]{9})(?:\s|$)", attrs)
        if permissions:
            kind = permissions.group(1)[0]
            if kind == "l":
                raise ValueError("RAR contains a symbolic link; refusing to extract.")
            if (folder == "+" and kind != "d") or (folder == "-" and kind != "-"):
                raise ValueError("RAR member type is inconsistent in its listing; refusing to extract.")
        else:
            flags = attrs.split()[0].rstrip("_").upper()
            if not flags or "L" in flags or any(c not in "ARHSCETID" for c in flags):
                raise ValueError("RAR member type is unknown or linked; refusing to extract.")
            if (folder == "+") != ("D" in flags):
                raise ValueError("RAR member type is inconsistent in its listing; refusing to extract.")
        key = _validate_rar_member(name)
        if key in seen:
            raise ValueError("RAR contains duplicate member paths; refusing to extract.")
        seen.add(key)
        if folder == "-":
            raw_size = record.get("Size")
            if raw_size is None or not raw_size.isdigit():
                raise ValueError("RAR listing omits a valid member size; refusing to extract.")
            size = int(raw_size)
            budget.check_file(size)
            total += size
    budget.check(entries=len(records), size=total)


def extract_rar(rar_path, dest, notes, budget):
    """Unpack a .rar with an installed tool, then copy it into dest with the same safety checks as a zip."""
    tools = rar_tools()
    if not tools:
        raise ValueError("Can't safely open %s. %s." % (os.path.basename(rar_path), RAR_HELP))
    os.makedirs(dest, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="mm_rar_", dir=os.path.dirname(os.path.abspath(dest)))
    errors = []
    try:
        for kind, exe in tools:
            try:
                _rar_preflight(exe, rar_path, budget)
            except subprocess.CalledProcessError as exc:
                errors.append("%s could not validate the listing (exit %d)" %
                              (os.path.basename(exe), exc.returncode))
                continue
            shutil.rmtree(tmp, ignore_errors=True)
            os.makedirs(tmp)
            run = None
            try:
                run = subprocess.Popen(_unrar_command(kind, exe, os.path.abspath(rar_path), tmp),
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_NO_WINDOW)
                started = time.monotonic()
                while run.poll() is None:
                    # External extractors cannot stream through Python's ZIP checks. Sample the isolated
                    # temporary tree while they run and stop once its actual footprint is too large.
                    entries, size = _tree_usage(tmp)
                    budget.check_current(entries, size)
                    if time.monotonic() - started > 1800:
                        run.kill()
                        run.wait()
                        raise subprocess.TimeoutExpired(run.args, 1800)
                    time.sleep(0.1)
                returncode = run.returncode
            except ValueError:
                if run is not None and run.poll() is None:
                    run.kill()
                    run.wait()
                raise
            except (OSError, subprocess.SubprocessError) as exc:
                if run is not None and run.poll() is None:
                    run.kill()
                    run.wait()
                errors.append("%s: %s" % (os.path.basename(exe), exc))
                continue
            if returncode == 0:
                break
            errors.append("%s: extractor returned %d" % (os.path.basename(exe), returncode))
        else:
            raise ValueError("Couldn't unpack %s (damaged or password-protected?). %s" % (
                os.path.basename(rar_path), " | ".join(errors)))
        _copy_extracted(tmp, dest, notes, budget)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return dest


def _copy_extracted(src_root, dest, notes, budget):
    dest_real = os.path.realpath(dest)
    skipped = 0
    entries, size = _tree_usage(src_root)
    budget.check(entries=entries, size=size)
    budget.entries += entries
    budget.bytes += size
    for dirpath, dirs, files in os.walk(src_root, followlinks=False):
        link_dirs = [name for name in dirs if _is_link(os.path.join(dirpath, name))]
        dirs[:] = [name for name in dirs if name not in link_dirs]
        skipped += len(link_dirs)
        for fn in files:
            full = os.path.join(dirpath, fn)
            if _is_link(full):
                skipped += 1
                continue
            rel = os.path.relpath(full, src_root).replace("\\", "/")
            parts = [p for p in rel.split("/") if p not in ("", ".")]
            if (not parts or ".." in parts or "__MACOSX" in parts or parts[-1] in JUNK_NAMES):
                continue
            if os.name == "nt":
                parts = [re.sub(r'[<>:"|?*]', "_", p) for p in parts]
            target = os.path.realpath(os.path.join(dest_real, *parts))
            try:
                inside = os.path.commonpath([dest_real, target]) == dest_real
            except ValueError:
                inside = False
            if not inside:
                skipped += 1
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.move(full, target)
    if skipped:
        notes.append("Skipped %d archive entr%s with unsafe paths or links." % (skipped, "y" if skipped == 1 else "ies"))


def safe_extract(zip_path, dest, notes, budget=None):
    """Extract zip_path (or a .rar) into dest, rejecting path traversal and zip bombs."""
    budget = budget or _ExtractBudget()
    if zip_path.lower().endswith(".rar"):
        return extract_rar(zip_path, dest, notes, budget)
    os.makedirs(dest, exist_ok=True)
    dest_real = os.path.realpath(dest)
    skipped = 0
    with open(zip_path, "rb") as archive:
        entry_count = _zip_entry_count(archive)
        budget.check(entries=entry_count)
        archive.seek(0)
        with zipfile.ZipFile(archive) as zf:
            infos = zf.infolist()
            if len(infos) != entry_count:
                raise ValueError("ZIP entry count changed while opening the archive; refusing to extract.")
            budget.check(entries=len(infos), size=sum(i.file_size for i in infos))
            for info in infos:
                budget.add_entry()
                if not info.is_dir():
                    budget.check_file(info.file_size)
                mode = info.external_attr >> 16
                kind = stat.S_IFMT(mode)
                if kind == stat.S_IFLNK or (kind and kind not in (stat.S_IFREG, stat.S_IFDIR)):
                    skipped += 1
                    continue
                name = info.filename.replace("\\", "/")
                if info.is_dir() or name.endswith("/"):
                    continue
                parts = [p for p in name.split("/") if p not in ("", ".")]
                if not parts:
                    continue
                if ("\x00" in name or ".." in parts or name.startswith("/") or
                        re.match(r"^[A-Za-z]:", parts[0])):
                    skipped += 1
                    continue
                if "__MACOSX" in parts or parts[-1] in (".DS_Store", "Thumbs.db", "desktop.ini"):
                    continue
                if os.name == "nt":
                    parts = [re.sub(r'[<>:"|?*]', "_", p) for p in parts]
                target = os.path.realpath(os.path.join(dest_real, *parts))
                try:
                    inside = os.path.commonpath([dest_real, target]) == dest_real
                except ValueError:
                    inside = False
                if not inside:
                    skipped += 1
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                written = 0
                with zf.open(info) as src, open(target, "xb") as out:
                    while True:
                        chunk = src.read(1 << 20)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > MAX_FILE_BYTES:
                            raise ValueError("An archive file is larger than 1 GB; refusing to extract.")
                        budget.add_bytes(len(chunk))
                        out.write(chunk)
    if skipped:
        notes.append("Skipped %d zip entr%s with unsafe paths." % (skipped, "y" if skipped == 1 else "ies"))
    return dest


def extract_zip(zip_path, prefs, notes, budget):
    stem = _safe_name(os.path.splitext(os.path.basename(zip_path))[0])
    base = _base_dir(zip_path, prefs, notes)
    folder, reuse = _choose_folder(base, stem, zip_path)
    if not reuse:
        try:
            safe_extract(zip_path, folder, notes, budget)
        except PermissionError:
            shutil.rmtree(folder, ignore_errors=True)
            budget.entries = budget.bytes = 0
            notes.append("Couldn't write next to the zip; used Blender's user folder.")
            folder, reuse = _choose_folder(_cache_root(), stem, zip_path)
            if not reuse:
                try:
                    safe_extract(zip_path, folder, notes, budget)
                except Exception:
                    shutil.rmtree(folder, ignore_errors=True)
                    raise
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        try:
            st = os.stat(zip_path)
            with open(os.path.join(folder, MARKER), "w", encoding="utf-8") as fh:
                json.dump({"zip": os.path.abspath(zip_path), "size": st.st_size,
                           "mtime": st.st_mtime}, fh)
        except OSError:
            pass
    return folder, reuse


def scan_models(folder):
    models = []
    for dirpath, _dirs, files in os.walk(folder):
        for fn in files:
            if os.path.splitext(fn)[1].lower() in MODEL_EXTS:
                full = os.path.join(dirpath, fn)
                models.append(ModelEntry(os.path.relpath(full, folder).replace("\\", "/"),
                                         full, os.path.getsize(full)))
    # A .3mf carries the UVs, colours and textures that the plain .stl / .ply next to it lacks.
    rich = {(os.path.dirname(m.path), os.path.splitext(os.path.basename(m.path))[0].lower())
            for m in models if m.path.lower().endswith(".3mf")}
    models = [m for m in models
              if not (m.path.lower().endswith((".stl", ".ply")) and
                      (os.path.dirname(m.path), os.path.splitext(os.path.basename(m.path))[0].lower()) in rich)]
    models.sort(key=lambda m: -m.size)
    return models


UNSUPPORTED_MODEL_EXTS = {".alo", ".3ds", ".max", ".c4d", ".lwo", ".lws", ".ma", ".mb", ".skp",
                          ".x", ".3dm", ".wrl", ".x3d", ".ase", ".md2", ".md3"}
ARCHIVE_EXTS = {".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz"}


def no_model_hint(folder):
    """Say why a zip had nothing to import (a model in a format or archive Blender can't open)."""
    found = {}
    for dirpath, _d, files in os.walk(folder):
        for fn in files:
            e = os.path.splitext(fn)[1].lower()
            if e in UNSUPPORTED_MODEL_EXTS or e in ARCHIVE_EXTS:
                found.setdefault(e, 0)
                found[e] += 1
    if not found:
        return ""
    names = ", ".join("%s (%d)" % (e, n) for e, n in sorted(found.items()))
    if ".rar" in found:
        return ("it holds %s that Model Monkey couldn't unpack (damaged, password-protected, or no program "
                "that reads .rar is installed). %s" % (names, RAR_HELP))
    if any(e in ARCHIVE_EXTS for e in found):
        return ("it holds %s: the model is probably inside that archive. Extract it, "
                "then zip the model with its textures and import that" % names)
    return "it holds %s, a model format Blender can't import. Convert it to FBX, OBJ or glTF first" % names


def _nested_zips(folder):
    out = []
    for dirpath, _d, files in os.walk(folder):
        for fn in files:
            if fn.lower().endswith((".zip", ".rar")):
                out.append(os.path.join(dirpath, fn))
    return out


def prepare_job(zip_path, prefs, notes):
    budget = _ExtractBudget()
    folder, reused = extract_zip(zip_path, prefs, notes, budget)
    if reused:
        _account_existing_tree(folder, budget)
    models = scan_models(folder)
    if not models:
        # Some packs are zips of zips: unpack one level deeper.
        nested = _nested_zips(folder)
        if len(nested) > MAX_NESTED_ARCHIVES:
            raise ValueError("Archive contains more than 64 nested packs; refusing to inspect them.")
        for nz in nested:
            sub = os.path.splitext(nz)[0] + "_unzipped"
            if not os.path.exists(sub):
                try:
                    safe_extract(nz, sub, notes, budget)
                except Exception as exc:
                    shutil.rmtree(sub, ignore_errors=True)
                    notes.append("Couldn't open nested zip %s: %s" % (os.path.basename(nz), exc))
        models = scan_models(folder)
    return Job(zip_path, folder, models, reused)


# --------------------------------------------------------------------------
# Importing models
# --------------------------------------------------------------------------

def _op(*path):
    obj = bpy.ops
    for p in path:
        obj = getattr(obj, p, None)
        if obj is None:
            return None
    return obj


def import_3mf(path, context=None):
    """Build Blender objects from a .3mf: one object per mesh instance, a material per colour or
    texture, per-triangle UVs. Textures are written next to the file (<name>_3mf/...)."""
    context = context or bpy.context
    pkg = threemf.read_3mf(path)
    if not pkg["instances"]:
        raise RuntimeError("no meshes in %s" % os.path.basename(path))
    dest = os.path.splitext(path)[0] + "_3mf"
    used = {k for inst in pkg["instances"] for k in inst["keys"] if k is not None}
    pkg["materials"] = {k: v for k, v in pkg["materials"].items() if k in used}
    wanted = sorted({m["texture"] for m in pkg["materials"].values() if m["texture"]})
    files = threemf.extract_textures(path, wanted, dest) if wanted else {}
    mats = {}
    for key, info in pkg["materials"].items():
        mat = bpy.data.materials.new(info["name"])
        nt = _ensure_nodes(mat)
        if nt is None:
            continue
        mat["mm_builtin"] = True      # colours / textures come from the 3MF itself: no name matching
        p = _principled(mat)
        p.inputs["Base Color"].default_value = info["color"]
        if info["color"][3] < 0.999:
            p.inputs["Alpha"].default_value = info["color"][3]
        if info["texture"] and info["texture"] in files:
            node = nt.nodes.new("ShaderNodeTexImage")
            node.image = bpy.data.images.load(files[info["texture"]], check_existing=True)
            node.extension = info["tile"]
            node.location = (p.location.x - 400, p.location.y)
            nt.links.new(node.outputs["Color"], p.inputs["Base Color"])
        mats[key] = mat
    coll = context.collection
    for inst in pkg["instances"]:
        me = bpy.data.meshes.new(inst["name"])
        me.from_pydata(inst["vertices"], [], inst["triangles"])
        me.update()
        if len(me.polygons) != len(inst["triangles"]):
            raise RuntimeError("mesh %s lost faces while loading" % inst["name"])
        order = []
        for k in inst["keys"]:
            if k is not None and k in mats and k not in order:
                order.append(k)
        for k in order:
            me.materials.append(mats[k])
        if order:
            index = {k: i for i, k in enumerate(order)}
            me.polygons.foreach_set("material_index", [index.get(k, 0) for k in inst["keys"]])
        if any(k is not None and k[0] == "tex" for k in inst["keys"]):
            uv = me.uv_layers.new(name="UVMap")
            flat = []
            for i in range(len(inst["triangles"])):
                flat.extend(inst["uvs"][6 * i:6 * i + 6])
            uv.data.foreach_set("uv", flat)
        me.update()
        ob = bpy.data.objects.new(inst["name"], me)
        coll.objects.link(ob)
    return {'FINISHED'}


def run_importer(path):
    ext = os.path.splitext(path)[1].lower()
    table = {
        ".fbx": [("import_scene", "fbx"), ("wm", "fbx_import")],
        ".obj": [("wm", "obj_import"), ("import_scene", "obj")],
        ".gltf": [("import_scene", "gltf")],
        ".glb": [("import_scene", "gltf")],
        ".dae": [("wm", "collada_import")],
        ".stl": [("wm", "stl_import"), ("import_mesh", "stl")],
        ".ply": [("wm", "ply_import"), ("import_mesh", "ply")],
        ".usd": [("wm", "usd_import")], ".usda": [("wm", "usd_import")],
        ".usdc": [("wm", "usd_import")], ".usdz": [("wm", "usd_import")],
    }
    if ext == ".blend":
        return _append_blend(path)
    if ext == ".3mf":
        return import_3mf(path)
    for op_path in table.get(ext, []):
        op = _op(*op_path)
        if op is not None:
            result = op(filepath=path)
            if 'FINISHED' not in result:
                raise RuntimeError("Importer cancelled for %s" % os.path.basename(path))
            return
    raise RuntimeError("No Blender importer available for %s files "
                       "(the matching importer add-on may be disabled)." % ext)


def _append_blend(path):
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.objects = list(src.objects)
    scene = bpy.context.scene
    for obj in dst.objects:
        if obj is not None and not obj.users_collection:
            scene.collection.objects.link(obj)


def _find_layer_collection(layer_coll, coll):
    if layer_coll.collection == coll:
        return layer_coll
    for child in layer_coll.children:
        hit = _find_layer_collection(child, coll)
        if hit:
            return hit
    return None


def _ptrs(seq):
    return {i.as_pointer() for i in seq}


def _image_ok(img):
    if img is None:
        return False
    if img.packed_file or img.has_data:
        return True
    try:
        return os.path.isfile(bpy.path.abspath(img.filepath))     # not a folder (FBX '..' paths)
    except Exception:
        return False


_PASSTHROUGH = {'NORMAL_MAP', 'BUMP', 'SEPARATE_COLOR', 'SEPARATE_RGB', 'SEPRGB',
                'MIX', 'MIX_RGB', 'INVERT', 'MATH', 'VALTORGB', 'GAMMA',
                'HUE_SAT', 'BRIGHTCONTRAST', 'COMBINE_COLOR', 'COMBINE_RGB',
                'DISPLACEMENT', 'VECTOR_DISPLACEMENT', 'MAP_RANGE', 'CLAMP'}


def _has_source(sock, depth=0):
    """True if this socket is fed by real data: a working image, or any
    non-pass-through node. Empty pass-through chains (e.g. the bare Normal Map
    node the FBX importer leaves behind) count as no data."""
    if depth > 10 or not sock.is_linked:
        return False
    node = sock.links[0].from_node
    if node.type == 'TEX_IMAGE':
        return _image_ok(node.image)
    if node.type in _PASSTHROUGH:
        return any(_has_source(i, depth + 1) for i in node.inputs if i.is_linked)
    return True


def _satisfied(sock):
    return _has_source(sock)


def _remove_dead_chain(nt, node, depth=0):
    """Delete a pass-through node (and what only fed it) once nothing uses it."""
    if depth > 10 or node.type not in _PASSTHROUGH:
        return
    if any(o.is_linked for o in node.outputs):
        return
    feeders = [l.from_node for i in node.inputs for l in i.links]
    nt.nodes.remove(node)
    for f in feeders:
        _remove_dead_chain(nt, f, depth + 1)


def _clear_link(nt, sock):
    for link in list(sock.links):
        src = link.from_node
        nt.links.remove(link)
        _remove_dead_chain(nt, src)


def relink_missing_images(new_images, index, model_dir, notes):
    fixed = 0
    for img in new_images:
        if img.source != 'FILE' or _image_ok(img):
            continue
        raw = img.filepath or img.name
        hits = texmatch.index_lookup(index, raw)
        found = texmatch.pick_nearest(hits, model_dir)
        if found:
            img.filepath = found
            try:
                img.reload()
            except Exception:
                pass
            fixed += 1
    return fixed



def _ensure_nodes(mat):
    """Return mat.node_tree, making sure the material uses nodes.

    Blender 5.0 removed the choice (materials always use nodes) and deprecated
    Material.use_nodes: even reading it warns. Only touch it on 4.x.
    """
    if bpy.app.version < (5, 0, 0):
        try:
            if not mat.use_nodes:
                mat.use_nodes = True
        except Exception:
            return None
    return mat.node_tree


def _principled(mat):
    nt = mat.node_tree
    for n in nt.nodes:
        if n.type == 'BSDF_PRINCIPLED':
            return n
    p = nt.nodes.new("ShaderNodeBsdfPrincipled")
    out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
    if out is None:
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        out.location = (p.location.x + 300, p.location.y)
    nt.links.new(p.outputs["BSDF"], out.inputs["Surface"])
    return p


def _in(node, *names):
    for n in names:
        s = node.inputs.get(n)
        if s is not None:
            return s
    return None


def _is_black_image(path, limit=0.02):
    """True when an image is solid black (a blank opacity export). Looks at a 32x32 shrunk copy."""
    img = small = None
    try:
        img = bpy.data.images.load(path, check_existing=False)
        small = img.copy()
        small.scale(32, 32)
        px = list(small.pixels)
        return bool(px) and max(max(px[0::4]), max(px[1::4]), max(px[2::4])) < limit
    except Exception:
        return False
    finally:
        for im in (small, img):
            if im is not None:
                try:
                    bpy.data.images.remove(im)
                except Exception:
                    pass


class _Wirer:
    """Builds texture nodes to the left of a Principled BSDF."""

    def __init__(self, mat, prefs, loaded_images):
        self.mat = mat
        self.nt = mat.node_tree
        self.prefs = prefs
        self.loaded = loaded_images
        self.p = _principled(mat)
        self.x = self.p.location.x - 700
        self.y = self.p.location.y + 300
        self.applied = []

    def _next_y(self, step=320):
        y = self.y
        self.y -= step
        return y

    def tex(self, tf, color, label):
        img = bpy.data.images.load(tf.path, check_existing=True)
        try:
            img.colorspace_settings.name = "sRGB" if color else "Non-Color"
            if not color:
                img.alpha_mode = 'CHANNEL_PACKED'
        except Exception:
            pass
        self.loaded.append(img)
        node = self.nt.nodes.new("ShaderNodeTexImage")
        node.image = img
        node.label = label
        node.location = (self.x, self._next_y())
        return node

    def link(self, out, inp):
        if out is not None and inp is not None:
            self.nt.links.new(out, inp)

    def free(self, *names):
        sock = _in(self.p, *names)
        if sock is None:
            return None
        if _satisfied(sock):
            return None
        _clear_link(self.nt, sock)
        return sock

    def apply(self, tset):
        nt, p, prefs = self.nt, self.p, self.prefs
        best = tset.best
        base_tf, ao_tf = best("base"), best("ao")
        metal_tf, rough_tf, gloss_tf = best("metal"), best("rough"), best("gloss")
        normal_tf, emit_tf = best("normal"), best("emit")
        orm_tf, mr_tf = best("orm"), best("mr")
        ms_tf = best("ms")
        opac_tf = best("opacity")
        height_tf = best("height") or best("bump")

        sock_base = self.free("Base Color")
        sock_metal = self.free("Metallic")
        sock_rough = self.free("Roughness")
        sock_normal = self.free("Normal")
        sock_emit = self.free("Emission Color", "Emission")
        sock_alpha = self.free("Alpha")

        # Packed maps are only used when the separate ones aren't present.
        if orm_tf and (rough_tf or metal_tf):
            orm_tf = None
        if mr_tf and (rough_tf or metal_tf or orm_tf):
            mr_tf = None
        if ms_tf and (rough_tf or metal_tf or gloss_tf or orm_tf or mr_tf):
            ms_tf = None

        ao_out = None
        if sock_base is not None and ao_tf and prefs.use_ao:
            n = self.tex(ao_tf, False, "AO")
            ao_out = n.outputs["Color"]
            self.applied.append("ao")

        packed = None
        if orm_tf and (sock_rough is not None or sock_metal is not None
                       or (sock_base is not None and prefs.use_ao and ao_out is None)):
            n = self.tex(orm_tf, False, "ORM")
            sep = nt.nodes.new("ShaderNodeSeparateColor")
            sep.location = (n.location.x + 280, n.location.y)
            self.link(n.outputs["Color"], sep.inputs["Color"])
            packed = sep
            if sock_base is not None and prefs.use_ao and ao_out is None:
                ao_out = sep.outputs["Red"]
                self.applied.append("orm.ao")
            if sock_rough is not None:
                self.link(sep.outputs["Green"], sock_rough)
                sock_rough = None
                self.applied.append("orm.roughness")
            if sock_metal is not None:
                self.link(sep.outputs["Blue"], sock_metal)
                sock_metal = None
                self.applied.append("orm.metallic")
        elif mr_tf and (sock_rough is not None or sock_metal is not None):
            n = self.tex(mr_tf, False, "MetallicRoughness")
            sep = nt.nodes.new("ShaderNodeSeparateColor")
            sep.location = (n.location.x + 280, n.location.y)
            self.link(n.outputs["Color"], sep.inputs["Color"])
            if sock_rough is not None:
                self.link(sep.outputs["Green"], sock_rough)
                sock_rough = None
                self.applied.append("mr.roughness")
            if sock_metal is not None:
                self.link(sep.outputs["Blue"], sock_metal)
                sock_metal = None
                self.applied.append("mr.metallic")

        if ms_tf and (sock_rough is not None or sock_metal is not None):
            n = self.tex(ms_tf, False, "MetallicSmoothness")
            try:
                n.image.alpha_mode = 'STRAIGHT'      # smoothness is the alpha channel
            except Exception:
                pass
            if sock_metal is not None:
                sep = nt.nodes.new("ShaderNodeSeparateColor")
                sep.location = (n.location.x + 280, n.location.y)
                self.link(n.outputs["Color"], sep.inputs["Color"])
                self.link(sep.outputs["Red"], sock_metal)
                sock_metal = None
                self.applied.append("ms.metallic")
            if sock_rough is not None:
                inv = nt.nodes.new("ShaderNodeInvert")
                inv.location = (n.location.x + 280, n.location.y - 140)
                self.link(n.outputs["Alpha"], inv.inputs["Color"])
                self.link(inv.outputs["Color"], sock_rough)
                sock_rough = None
                self.applied.append("ms.smoothness(inverted)")

        if sock_base is not None and base_tf:
            n = self.tex(base_tf, True, "Base Color")
            out = n.outputs["Color"]
            if ao_out is not None:
                mix = nt.nodes.new("ShaderNodeMix")
                mix.data_type = 'RGBA'
                mix.blend_type = 'MULTIPLY'
                mix.inputs[0].default_value = prefs.ao_strength
                mix.location = (n.location.x + 300, n.location.y)
                self.link(out, mix.inputs[6])
                self.link(ao_out, mix.inputs[7])
                out = mix.outputs[2]
            self.link(out, sock_base)
            self.applied.append("base")

        if sock_metal is not None and metal_tf:
            n = self.tex(metal_tf, False, "Metallic")
            self.link(n.outputs["Color"], sock_metal)
            self.applied.append("metallic")

        if sock_rough is not None and rough_tf:
            n = self.tex(rough_tf, False, "Roughness")
            self.link(n.outputs["Color"], sock_rough)
            self.applied.append("roughness")
        elif sock_rough is not None and gloss_tf:
            n = self.tex(gloss_tf, False, "Glossiness")
            inv = nt.nodes.new("ShaderNodeInvert")
            inv.location = (n.location.x + 280, n.location.y)
            self.link(n.outputs["Color"], inv.inputs["Color"])
            self.link(inv.outputs["Color"], sock_rough)
            self.applied.append("glossiness(inverted)")

        if sock_normal is not None and normal_tf:
            n = self.tex(normal_tf, False, "Normal")
            out = n.outputs["Color"]
            flip = normal_tf.flip
            if flip is None:
                flip = (prefs.normal_convention == 'DIRECTX')
            if flip:
                sep = nt.nodes.new("ShaderNodeSeparateColor")
                sub = nt.nodes.new("ShaderNodeMath")
                com = nt.nodes.new("ShaderNodeCombineColor")
                sub.operation = 'SUBTRACT'
                sub.inputs[0].default_value = 1.0
                sep.location = (n.location.x + 260, n.location.y)
                sub.location = (n.location.x + 460, n.location.y - 60)
                com.location = (n.location.x + 660, n.location.y)
                self.link(out, sep.inputs["Color"])
                self.link(sep.outputs["Red"], com.inputs["Red"])
                self.link(sep.outputs["Green"], sub.inputs[1])
                self.link(sub.outputs["Value"], com.inputs["Green"])
                self.link(sep.outputs["Blue"], com.inputs["Blue"])
                out = com.outputs["Color"]
            nm = nt.nodes.new("ShaderNodeNormalMap")
            nm.location = (p.location.x - 250, n.location.y)
            self.link(out, nm.inputs["Color"])
            self.link(nm.outputs["Normal"], sock_normal)
            self.applied.append("normal(DirectX flipped)" if flip else "normal")
        elif sock_normal is not None and height_tf:
            n = self.tex(height_tf, False, "Height")
            bump = nt.nodes.new("ShaderNodeBump")
            bump.location = (p.location.x - 250, n.location.y)
            self.link(n.outputs["Color"], bump.inputs["Height"])
            self.link(bump.outputs["Normal"], sock_normal)
            self.applied.append("bump")

        if sock_emit is not None and emit_tf and prefs.use_emission:
            if emit_tf.size > 1500:        # tiny PNG = solid black, nothing glows
                n = self.tex(emit_tf, True, "Emission")
                self.link(n.outputs["Color"], sock_emit)
                strength = _in(p, "Emission Strength")
                if strength is not None:
                    strength.default_value = 1.0
                self.applied.append("emission")

        if sock_alpha is not None and opac_tf and _is_black_image(opac_tf.path):
            self.applied.append("opacity map is solid black: skipped (it would make the object invisible)")
        elif sock_alpha is not None and opac_tf:
            n = self.tex(opac_tf, False, "Opacity")
            self.link(n.outputs["Color"], sock_alpha)
            if hasattr(self.mat, "surface_render_method"):
                self.mat.surface_render_method = 'DITHERED'
            elif hasattr(self.mat, "blend_method"):
                self.mat.blend_method = 'HASHED'
            self.applied.append("opacity")

        return self.applied


def _first_image(sock, depth=0):
    if depth > 10 or not sock.is_linked:
        return None
    node = sock.links[0].from_node
    if node.type == 'TEX_IMAGE':
        return node
    for i in node.inputs:
        hit = _first_image(i, depth + 1)
        if hit is not None:
            return hit
    return None


def _describe(mat):
    p = next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if p is None:
        return "no Principled BSDF node"

    def one(name):
        sock = p.inputs.get(name)
        if sock is None:
            return "-"
        if sock.is_linked:
            tex = _first_image(sock)
            if tex is not None and tex.image is not None:
                ok = "" if _image_ok(tex.image) else " (FILE MISSING)"
                return os.path.basename(tex.image.filepath or tex.image.name) + ok
            return "linked"
        v = sock.default_value
        try:
            return "(%.2f, %.2f, %.2f)" % tuple(v[:3])
        except TypeError:
            return "%.2f" % v
    return "base=%s | metallic=%s | roughness=%s" % (one("Base Color"), one("Metallic"), one("Roughness"))


def _fix_black(mat):
    """An untextured, near-black base color renders as a black blob; use neutral gray."""
    p = next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if p is None:
        return ""
    sock = p.inputs.get("Base Color")
    if sock is None or _has_source(sock):
        return ""
    if max(sock.default_value[:3]) < 0.04:
        sock.default_value = (0.8, 0.8, 0.8, 1.0)
        return "   [base color was black; set to neutral gray]"
    return ""


def _has_image(mat):
    """True when the material has an image texture node that feeds something."""
    nt = mat.node_tree
    if nt is None:
        return False
    return any(n.type == 'TEX_IMAGE' and n.image is not None and any(o.is_linked for o in n.outputs)
               for n in nt.nodes)


METAL_FIX_EXTS = {".fbx", ".obj", ".dae"}   # glTF defaults to metallic 1.0 on purpose; .blend is the author's


def _fix_metallic(mat):
    """Metallic 1.0 left by FBX/OBJ/DAE importers + textures but no metallic map = dark chrome."""
    p = next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    sock = p.inputs.get("Metallic") if p else None
    if sock is None or sock.is_linked or sock.default_value < 0.999 or not _has_image(mat):
        return ""
    sock.default_value = 0.0
    return "   [metallic was 1.0 with no metallic map; set to 0]"


_PBR_SOCKETS = (("base", "Base Color"), ("metal", "Metallic"), ("rough", "Roughness"), ("normal", "Normal"))
_PROVIDES = {"base": {"base"}, "metal": {"metal"}, "rough": {"rough"}, "gloss": {"rough"},
             "normal": {"normal"}, "height": {"normal"}, "bump": {"normal"},
             "orm": {"metal", "rough"}, "mr": {"metal", "rough"}, "ms": {"metal", "rough"}}
_GLASSY = {"glass", "window", "windows", "canopy", "visor", "lens", "transparent", "trans", "cockpitglass"}


def _missing_slots(mat):
    p = next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None) if mat.node_tree else None
    if p is None:
        return set()
    return {key for key, name in _PBR_SOCKETS
            if p.inputs.get(name) is not None and not _satisfied(p.inputs[name])}


def _looks_glassy(mat):
    toks = set(texmatch.tokenize(re.sub(r"\.\d{3}$", "", mat.name)))
    if toks & _GLASSY:
        return True
    p = next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    a = p.inputs.get("Alpha") if p else None
    return a is not None and not a.is_linked and a.default_value < 0.999


def _drop_dead_images(mat):
    """An image node whose file is missing renders magenta. Unhook it (and delete it) so the
    material keeps its plain colour instead. Returns a note for the report."""
    nt = mat.node_tree
    p = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if p is None:
        return ""
    cleared = []
    for sock in p.inputs:
        if sock.is_linked and not _has_source(sock) and _first_image(sock) is not None:
            cleared.append(sock.name)
            _clear_link(nt, sock)
    for n in list(nt.nodes):
        if n.type == 'TEX_IMAGE' and not any(o.is_linked for o in n.outputs) and not _image_ok(n.image):
            nt.nodes.remove(n)
    return ("   [unhooked missing image(s) on %s]" % ", ".join(cleared)) if cleared else ""


def _faces_by_material(objs):
    weight = {}
    for o in objs:
        if o.type != 'MESH':
            continue
        counts = {}
        for poly in o.data.polygons:
            counts[poly.material_index] = counts.get(poly.material_index, 0) + 1
        for idx, n in counts.items():
            if idx < len(o.material_slots) and o.material_slots[idx].material is not None:
                m = o.material_slots[idx].material
                weight[m] = weight.get(m, 0) + n
    return weight


def _pair_leftover_sets(mats, sets, weights, prefs, loaded_images, lines):
    """Give each texture set nothing claimed to the material missing the most of what it holds.

    Score = how many of base / metallic / roughness / normal the material lacks and the set has
    (2 or more needed). Highest score first, bigger material (more faces) breaks ties.
    Returns the list of materials that got a set.
    """
    orphans = [s for s in sets if not s.used]
    cands = [m for m in mats if m.node_tree is not None and not _looks_glassy(m)]
    done = []
    while orphans and cands:
        best = None
        for s in orphans:
            have = set()
            for slot in s.slots:
                have |= _PROVIDES.get(slot, set())
            for m in cands:
                score = len(have & _missing_slots(m))
                if score >= 2:
                    key = (score, weights.get(m, 0))
                    if best is None or key > best[0]:
                        best = (key, s, m)
        if best is None:
            break
        _key, s, m = best
        s.used = True
        applied = _Wirer(m, prefs, loaded_images).apply(s)
        lines.append("   %-28s <- %s  [%s] (paired: set holds maps this material lacked)" % (
            m.name, s.label(), ", ".join(applied) or "nothing new"))
        orphans.remove(s)
        cands.remove(m)
        done.append(m)
    return done


def _human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def import_models(context, job, chosen, prefs):
    """Import the chosen ModelEntry list from job. Returns (summary_lines, stats)."""
    lines = []
    classified, all_images = texmatch.scan_textures(job.extract_dir)
    sets = texmatch.build_sets(classified)
    index = texmatch.name_index(all_images)
    classified_paths = {tf.path for tf in classified}
    loose_paths = [pth for pth in all_images if pth not in classified_paths]
    loose_taken = set()
    lines.append("Zip: %s -> %s%s" % (os.path.basename(job.zip_path), job.extract_dir,
                                       " (reused earlier extraction)" if job.reused else ""))
    lines.append("Found %d image files, %d recognisable texture sets: %s" % (
        len(all_images), len(sets), "; ".join(s.label() for s in sets) or "none"))

    view_layer = context.view_layer
    stats = {"objects": 0, "materials": 0, "textured": 0, "models": 0}
    all_new_objs = []
    loaded_images = []

    for entry in chosen:
        for o in view_layer.objects:
            try:
                o.select_set(False)
            except Exception:
                pass
        stem = _safe_name(os.path.splitext(os.path.basename(entry.path))[0])
        coll = bpy.data.collections.new(stem)
        context.scene.collection.children.link(coll)
        lc = _find_layer_collection(view_layer.layer_collection, coll)
        prev_active = view_layer.active_layer_collection
        if lc:
            view_layer.active_layer_collection = lc

        before_o, before_m, before_i = (_ptrs(bpy.data.objects), _ptrs(bpy.data.materials),
                                        _ptrs(bpy.data.images))
        lines.append("")
        lines.append("== %s (%s)" % (entry.rel, _human(entry.size)))
        try:
            run_importer(entry.path)
        except Exception as exc:
            lines.append("   IMPORT FAILED: %s" % exc)
            if prev_active:
                view_layer.active_layer_collection = prev_active
            continue
        if prev_active:
            view_layer.active_layer_collection = prev_active

        new_objs = [o for o in bpy.data.objects if o.as_pointer() not in before_o]
        for o in new_objs:
            if coll not in o.users_collection:
                for c in list(o.users_collection):
                    c.objects.unlink(o)
                coll.objects.link(o)
        new_imgs = [i for i in bpy.data.images if i.as_pointer() not in before_i]
        fixed = relink_missing_images(new_imgs, index, os.path.dirname(entry.path), lines)
        if fixed:
            lines.append("   Re-linked %d missing image path(s) found inside the zip." % fixed)

        # Materials used by the new objects.
        mats, users = [], {}
        for o in new_objs:
            for slot in o.material_slots:
                m = slot.material
                if m is None or m.as_pointer() in before_m:
                    continue
                if m not in mats:
                    mats.append(m)
                users.setdefault(m, set()).add(o.name)
        lines.append("   %d object(s), %d material(s)" % (len(new_objs), len(mats)))

        model_dir = os.path.dirname(entry.path)
        unmatched = []
        for m in mats:
            if _ensure_nodes(m) is None:
                continue
            if m.get("mm_builtin"):
                lines.append("   %-28s <- built from the 3MF file itself" % m.name)
                continue
            extra = sorted(users.get(m, ())) + [stem]
            tset, score = texmatch.match_material(m.name, extra if score_needs_extra(m.name) else [],
                                                  sets, model_dir)
            if tset is None or "base" not in tset.slots:
                loose = texmatch.loose_set(m.name, loose_paths, loose_taken)
                if loose is not None and "base" in loose.slots:
                    loose_taken.update(tf.path for fl in loose.slots.values() for tf in fl)
                    applied_loose = _Wirer(m, prefs, loaded_images).apply(loose)
                    lines.append("   %-28s <- file names starting with the material name  [%s]" % (
                        m.name, ", ".join(applied_loose)))
                    if tset is not None:
                        tset.used = True
                        _Wirer(m, prefs, loaded_images).apply(tset)
                    continue
            if tset is None:
                unmatched.append(m)
                continue
            tset.used = True
            applied = _Wirer(m, prefs, loaded_images).apply(tset)
            lines.append("   %-28s <- %s  [%s]" % (m.name, tset.label(), ", ".join(applied) or "already complete"))

        if unmatched and prefs.assign_lone_set:
            unused = [s for s in sets if not s.used]
            if len(unmatched) == 1 and len(unused) == 1 and not _looks_glassy(unmatched[0]):
                m, tset = unmatched[0], unused[0]
                tset.used = True
                applied = _Wirer(m, prefs, loaded_images).apply(tset)
                lines.append("   %-28s <- %s  [%s] (only one set left, so guessed)" % (
                    m.name, tset.label(), ", ".join(applied) or "already complete"))
                unmatched = []
        if (unmatched and prefs.assign_lone_set and len(sets) == 1 and not sets[0].used
                and "base" in sets[0].slots and len(unmatched) == len(mats) and len(mats) > 1):
            # One texture set in the whole pack and no material claimed it: a single atlas for the model.
            tset = sets[0]
            tset.used = True
            shared = [m for m in unmatched if not _looks_glassy(m)]
            for m in shared:
                applied = _Wirer(m, prefs, loaded_images).apply(tset)
                lines.append("   %-28s <- %s  [%s] (the only texture set in the pack: shared by every material)" % (
                    m.name, tset.label(), ", ".join(applied) or "nothing new"))
            unmatched = [m for m in unmatched if m not in shared]
        if getattr(prefs, "pair_leftover_sets", True):
            paired = _pair_leftover_sets(mats, sets, _faces_by_material(new_objs), prefs, loaded_images, lines)
            unmatched = [m for m in unmatched if m not in paired]
        for m in unmatched:
            lines.append("   %-28s <- NO MATCHING TEXTURE SET (left as imported)" % m.name)

        # Meshes that arrived with no material at all (common for bare OBJ/STL/FBX
        # exports): create a material from the best-matching texture set.
        created = []
        bare = [o for o in new_objs if o.type == 'MESH' and
                not any(sl.material for sl in o.material_slots)]
        if bare:
            groups, leftovers = {}, []
            for o in bare:
                tset, _score = texmatch.match_material(o.name, [stem], sets, model_dir)
                if tset is None:
                    leftovers.append(o)
                else:
                    groups.setdefault(tset, []).append(o)
            unused = [t for t in sets if not t.used and t not in groups]
            if leftovers and prefs.assign_lone_set and len(unused) == 1:
                groups.setdefault(unused[0], []).extend(leftovers)
                leftovers = []
            if leftovers and prefs.assign_lone_set and len(sets) == 1 and "base" in sets[0].slots:
                # The pack's only texture set is the model's atlas: the parts whose names matched it
                # and the ones that didn't share it (0.11.24, sams-lightcycle: body and brakes came in white).
                groups.setdefault(sets[0], []).extend(leftovers)
                leftovers = []
            for tset, objs in groups.items():
                mat = bpy.data.materials.new(tset.label().title().replace(" ", "_")[:60])
                _ensure_nodes(mat)
                tset.used = True
                applied = _Wirer(mat, prefs, loaded_images).apply(tset)
                for o in objs:
                    o.data.materials.append(mat)
                created.append(mat)
                lines.append("   (new material) %-14s <- %s  [%s]  on %s" % (
                    mat.name[:14], tset.label(), ", ".join(applied),
                    ", ".join(o.name for o in objs)))
            for o in leftovers:
                lines.append("   %s has no material and no matching texture set" % o.name)

        fix_metal = (getattr(prefs, "fix_metallic", True)
                     and os.path.splitext(entry.path)[1].lower() in METAL_FIX_EXTS)
        for m in mats:
            if m.node_tree is not None:
                note = _drop_dead_images(m)
                note += _fix_black(m)
                if fix_metal:
                    note += _fix_metallic(m)
                lines.append("      final %s: %s%s" % (m.name, _describe(m), note))
        every = mats + created
        stats["materials"] += len(every)
        stats["textured"] += sum(1 for m in every if _has_image(m))

        stats["objects"] += len(new_objs)
        stats["models"] += 1
        all_new_objs.extend(new_objs)

    leftover = [s.label() for s in sets if not s.used]
    if leftover:
        lines.append("")
        lines.append("Texture sets not used by any material: " + "; ".join(leftover))

    if prefs.pack_images:
        for img in set(loaded_images):
            try:
                img.pack()
            except Exception:
                pass

    _finish_view(context, all_new_objs, prefs)
    return lines, stats


def score_needs_extra(name):
    """Object/model names are a fallback only when the material name is generic."""
    toks = texmatch.norm_tokens(texmatch.tokenize(re.sub(r"\.\d{3}$", "", name)))
    return len(toks) == 0


def _finish_view(context, objs, prefs):
    visible = []
    for o in objs:
        try:
            o.select_set(True)
            visible.append(o)
        except Exception:
            pass
    meshes = [o for o in visible if o.type == 'MESH']
    if meshes:
        try:
            context.view_layer.objects.active = meshes[0]
        except Exception:
            pass
    wm = context.window_manager
    for window in getattr(wm, "windows", []):
        for area in window.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            if prefs.material_preview:
                for space in area.spaces:
                    if space.type == 'VIEW_3D' and space.shading.type in {'SOLID', 'WIREFRAME'}:
                        space.shading.type = 'MATERIAL'
            if prefs.frame_imported and visible:
                region = next((r for r in area.regions if r.type == 'WINDOW'), None)
                try:
                    with context.temp_override(window=window, area=area, region=region):
                        bpy.ops.view3d.view_selected()
                except Exception:
                    pass


def write_report(lines):
    txt = bpy.data.texts.get(REPORT_TEXT) or bpy.data.texts.new(REPORT_TEXT)
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    txt.write("\n#### %s ####\n%s\n" % (stamp, "\n".join(lines)))


# --------------------------------------------------------------------------
# Operators
# --------------------------------------------------------------------------

class ZK_PG_mm_model_item(bpy.types.PropertyGroup):
    relpath: StringProperty()
    size: bpy.props.IntProperty()
    selected: BoolProperty(default=False)


def _report_result(op, stats, lines, notes):
    for n in notes:
        lines.insert(0, "NOTE: " + n)
    write_report(lines)
    msg = ("Imported %d model(s): %d objects, %d/%d materials textured. "
           "Details: Text Editor > '%s'" % (stats["models"], stats["objects"],
                                           stats["textured"], stats["materials"], REPORT_TEXT))
    level = {'INFO'} if stats["models"] else {'WARNING'}
    op.report(level, msg)
    print("\n".join(lines))


class IMPORT_SCENE_OT_zk_model_monkey(bpy.types.Operator):
    """Import the model(s) and textures inside a .zip file"""
    bl_idname = "import_scene.zk_model_monkey"
    bl_label = "Import Model Pack (.zip, .rar)"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(subtype='FILE_PATH', options={'SKIP_SAVE'})
    directory: StringProperty(subtype='DIR_PATH', options={'SKIP_SAVE'})
    files: CollectionProperty(type=bpy.types.OperatorFileListElement,
                              options={'HIDDEN', 'SKIP_SAVE'})
    filter_glob: StringProperty(default="*.zip;*.rar", options={'HIDDEN'})
    remember_dir: BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})

    def _zip_paths(self):
        if self.files and self.directory:
            paths = [os.path.join(self.directory, f.name) for f in self.files if f.name]
        else:
            paths = [self.filepath] if self.filepath else []
        return [p for p in paths if p.lower().endswith((".zip", ".rar"))]

    def invoke(self, context, event):
        if self._zip_paths():
            return self.execute(context)
        start = last_dir(get_prefs(context))
        if start:
            self.filepath = os.path.join(start, "")
            self.directory = os.path.join(start, "")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        zips = self._zip_paths()
        if not zips:
            self.report({'ERROR'}, "No .zip or .rar file given")
            return {'CANCELLED'}
        prefs = get_prefs(context)
        if self.remember_dir:
            remember_dir(prefs, zips[0])
        notes, jobs = [], []
        for z in zips:
            try:
                job = prepare_job(z, prefs, notes)
            except (zipfile.BadZipFile, ValueError, OSError, subprocess.SubprocessError) as exc:
                self.report({'ERROR'}, "%s: %s" % (os.path.basename(z), exc))
                continue
            if not job.models:
                hint = no_model_hint(job.extract_dir)
                self.report({'WARNING'}, "%s: no importable models (fbx, obj, glb, gltf, dae, "
                                         "stl, ply, 3mf, usd, blend) found%s"
                            % (os.path.basename(z), (": " + hint) if hint else ""))
                continue
            jobs.append(job)
        if not jobs:
            return {'CANCELLED'}

        if len(jobs) == 1 and len(jobs[0].models) > 1:
            token = "%s:%f" % (jobs[0].zip_path, time.time())
            _PENDING[token] = (jobs[0], notes)
            bpy.ops.object.zk_mm_pick_models('INVOKE_DEFAULT', token=token)
            return {'FINISHED'}

        all_lines, total = [], {"objects": 0, "materials": 0, "textured": 0, "models": 0}
        for job in jobs:
            chosen = job.models if len(jobs) == 1 else job.models[:1]
            if len(jobs) > 1 and len(job.models) > 1:
                notes.append("%s has %d models; imported only the largest. Drop it on its own to choose."
                             % (os.path.basename(job.zip_path), len(job.models)))
            lines, stats = import_models(context, job, chosen, prefs)
            all_lines += lines + [""]
            for k in total:
                total[k] += stats[k]
        _report_result(self, total, all_lines, notes)
        return {'FINISHED'}


def _all_ticked(props):
    """Select All reads ticked when every model is (user, 2026-11-25)."""
    return bool(len(props.items)) and all(it.selected for it in props.items)


def _tick_all(props, value):
    for it in props.items:
        it.selected = bool(value)


class ZK_OT_mm_pick_models(bpy.types.Operator):
    """Choose which models from the zip to import"""
    bl_idname = "object.zk_mm_pick_models"
    bl_label = "Choose Models to Import"
    bl_options = {'UNDO', 'INTERNAL'}

    token: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    items: CollectionProperty(type=ZK_PG_mm_model_item, options={'HIDDEN'})
    select_all: BoolProperty(
        name="Select All", description="Tick or untick every model in the pack",
        get=lambda self: _all_ticked(self), set=lambda self, value: _tick_all(self, value),
        options={'SKIP_SAVE'})

    def invoke(self, context, event):
        pending = _PENDING.get(self.token)
        if not pending:
            return {'CANCELLED'}
        job = pending[0]
        self.items.clear()
        for i, m in enumerate(job.models):
            it = self.items.add()
            it.relpath, it.size, it.selected = m.rel, min(m.size, 2 ** 31 - 1), (i == 0)
        return context.window_manager.invoke_props_dialog(self, width=620)

    def draw(self, context):
        pending = _PENDING.get(self.token)
        layout = self.layout
        name = os.path.basename(pending[0].zip_path) if pending else "zip"
        layout.label(text="%d models in %s. Tick the ones to import:" % (len(self.items), name))
        layout.prop(self, "select_all")
        layout.separator(factor=0.5)
        col = layout.column(align=True)
        for it in self.items:
            row = col.row()
            row.prop(it, "selected", text="%s  (%s)" % (it.relpath, _human(it.size)))

    def cancel(self, context):
        _PENDING.pop(self.token, None)

    def execute(self, context):
        pending = _PENDING.pop(self.token, None)
        if not pending:
            self.report({'ERROR'}, "Import session expired; drop the zip again")
            return {'CANCELLED'}
        job, notes = pending
        if len(self.items) == 0:       # called from a script without the dialog
            chosen = job.models[:1]
        else:
            chosen = [m for m, it in zip(job.models, self.items) if it.selected]
        if not chosen:
            self.report({'WARNING'}, "No models ticked; nothing imported")
            return {'CANCELLED'}
        lines, stats = import_models(context, job, chosen, get_prefs(context))
        _report_result(self, stats, lines, notes)
        return {'FINISHED'}


class ZK_OT_mm_copy_prefs(bpy.types.Operator):
    """Copy the settings of the separate Model Monkey add-on into Ziggy's Kitchen's Model Monkey"""
    bl_idname = "object.zk_mm_copy_prefs"
    bl_label = "Copy Model Monkey Add-on Settings"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        old = standalone_prefs(context)
        if old is None:
            self.report({'WARNING'}, "The separate Model Monkey add-on isn't enabled")
            return {'CANCELLED'}
        apply_prefs(get_prefs(context), {k: getattr(old, k) for k in KEPT if hasattr(old, k)})
        self.report({'INFO'}, "Model Monkey settings copied")
        return {'FINISHED'}


# --- Ziggy's Kitchen tool panel ----------------------------------------------

def draw(layout, context):
    if standalone_on(context):
        box = layout.box()
        box.label(text="The separate Model Monkey add-on is on too.", icon='ERROR')
        box.label(text="Turn it off in Preferences > Add-ons; this one replaces it.")
        box.operator(ZK_OT_mm_copy_prefs.bl_idname, text="Copy Its Settings", icon='COPYDOWN')
    layout.operator(IMPORT_SCENE_OT_zk_model_monkey.bl_idname, text="Import Model Pack (.zip, .rar)...",
                    icon='IMPORT')
    layout.label(text="More options: Preferences > Add-ons > Ziggy's Kitchen", icon='PREFERENCES')


def clear_report(context):
    """Nothing to clear: the import report lives in the Text Editor."""


def _menu_import(self, context):
    if standalone_on(context):
        return                          # the separate add-on draws its own entry
    self.layout.operator(IMPORT_SCENE_OT_zk_model_monkey.bl_idname, text="Model Pack (.zip, .rar)")


_PREF_CLASSES = [ZK_PG_mm_prefs]
_CLASSES = [ZK_PG_mm_model_item, IMPORT_SCENE_OT_zk_model_monkey, ZK_OT_mm_pick_models, ZK_OT_mm_copy_prefs]


def register_prefs():
    """Before Ziggy's Kitchen's AddonPreferences (it points at ZK_PG_mm_prefs)."""
    for c in _PREF_CLASSES:
        bpy.utils.register_class(c)


def unregister_prefs():
    for c in reversed(_PREF_CLASSES):
        bpy.utils.unregister_class(c)


def register_properties():
    bpy.utils.register_class(ZK_PG_mm_model_item)


def unregister_properties():
    bpy.utils.unregister_class(ZK_PG_mm_model_item)


def register():
    for c in _CLASSES[1:]:
        bpy.utils.register_class(c)
    bpy.types.TOPBAR_MT_file_import.append(_menu_import)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(_menu_import)
    for c in reversed(_CLASSES[1:]):
        bpy.utils.unregister_class(c)
    _PENDING.clear()
