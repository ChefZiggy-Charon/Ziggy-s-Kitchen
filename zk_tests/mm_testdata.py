"""Shared helpers for tests that use the real model zips in Test_Data\\3D_ModelZips.

MM_TESTDATA=<folder> overrides the default D:\\NMS_DEV\\Test_Data\\3D_ModelZips.
"""
import io
import os
import zipfile
from pathlib import Path

DEFAULT = Path(__file__).resolve().parent.parent / "Test_Data" / "3D_ModelZips"
DATA_DIR = Path(os.environ.get("MM_TESTDATA", DEFAULT))

MODEL_EXTS = {".fbx", ".obj", ".gltf", ".glb", ".dae", ".stl", ".ply", ".3mf",
              ".usd", ".usda", ".usdc", ".usdz", ".blend"}
# Model formats seen in real packs that Blender (and so Model Monkey) cannot import.
UNSUPPORTED_MODEL_EXTS = {".alo", ".3ds", ".max", ".c4d", ".lwo", ".lws", ".ma", ".mb", ".skp",
                          ".x", ".dxf", ".3dm", ".wrl", ".x3d", ".off", ".ase", ".md2", ".md3"}
ARCHIVE_EXTS = {".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz"}


def zips():
    return sorted(DATA_DIR.glob("*.zip")) if DATA_DIR.is_dir() else []


def listing(zip_path, _depth=0):
    """[(path_inside_zip, size)] for every file, descending one level into nested .zip files."""
    out = []
    with zipfile.ZipFile(zip_path) as z:
        for i in z.infolist():
            if i.is_dir():
                continue
            out.append((i.filename, i.file_size))
            if i.filename.lower().endswith((".zip", ".3mf")) and _depth == 0:
                try:
                    with z.open(i) as fh:
                        inner = listing(io.BytesIO(fh.read()), 1)
                except zipfile.BadZipFile:
                    continue
                suffix = "_3mf/" if i.filename.lower().endswith(".3mf") else "_unzipped/"
                out += [(i.filename[:-4] + suffix + n, s) for n, s in inner]
    return out


def ext(name):
    return os.path.splitext(name)[1].lower()


def fake_tree(entries, root):
    """Create empty files mirroring the listing so texmatch.scan_textures can walk them."""
    for name, size in entries:
        p = Path(root, *[x for x in name.replace("\\", "/").split("/") if x not in ("", ".", "..")])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\0" * min(size, 16))   # tiny but non-zero; real size isn't needed
    return root
