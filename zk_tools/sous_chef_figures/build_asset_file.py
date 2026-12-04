"""Build ziggys_kitchen/sous_chefs_assets.blend, the Asset Browser library that ships with the add-on.

Run with Blender's Python (container: pip install bpy==5.3.*) whenever sous_chefs_figures.npz,
sous_chefs_textures.pack or the figure / preview code in sous_chefs.py changes:

    python build_asset_file.py <path to the ziggys_kitchen folder>

It writes the 14 figures (marked as assets, tagged, with catalogs and stored previews) the same way the
add-on's write_asset_library does, with the images as //textures/<file>; on the user's machine the add-on
copies the file into its asset library folder and unpacks the textures into textures/ beside it. Each
object carries zk_asset_source = "<npz md5>:<pack md5>" so a test can tell when the shipped file is stale.
"""
import hashlib
import os
import shutil
import sys
import tempfile


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def source_stamp(addon):
    from_npz = os.path.join(addon, "sous_chefs_figures.npz")
    from_pack = os.path.join(addon, "sous_chefs_textures.pack")
    from_extras = os.path.join(addon, "sous_chefs_pilot_extras.npz")
    return f"{md5(from_npz)[:8]}:{md5(from_pack)[:8]}:{md5(from_extras)[:8]}"


def main(addon):
    addon = os.path.abspath(addon)
    sys.path.insert(0, os.path.dirname(addon))
    import bpy
    import ziggys_kitchen as zk
    from ziggys_kitchen import sous_chefs as S
    bpy.ops.wm.read_factory_settings(use_empty=True)
    zk.register()
    work = tempfile.mkdtemp(prefix="zk_assets_")
    S.library_dir = lambda: work                  # textures unpack into work/textures
    S.forget_figures()
    stamp = source_stamp(addon)
    path, n = S.write_asset_library(work, source=stamp)
    out = os.path.join(addon, S.SHIPPED_ASSET_FILE)
    shutil.copyfile(path, out)
    print(f"{n} assets, {os.path.getsize(out):,} bytes, source {stamp} -> {out}")
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "..", "ziggys_kitchen"))
