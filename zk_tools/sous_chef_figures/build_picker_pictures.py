"""Build ziggys_kitchen/sous_chefs_picker.npz, the pictures in Sous Chefs' heads-up picker tray.

Run with Blender's Python (container: pip install bpy==5.3.*) whenever sous_chefs_figures.npz,
sous_chefs_textures.pack or the preview code in sous_chefs.py changes:

    python build_picker_pictures.py <path to the ziggys_kitchen folder>

One picture per race and pose: the textured figure from near the front (turned TURN degrees), drawn by
the add-on's own software preview, cropped to the figure and scaled to PX_PER_M pixels per metre of the
figure's real height, so the tray can draw them side by side to scale. Stored as uint8 RGBA arrays,
bottom row first (the way GPU textures take them), keys "<RACE>_<POSE>", plus "px_per_m" and "source"
(= "<npz md5[:8]>:<pack md5[:8]>", checked by test_sous_chefs_picker_1201.py).
"""
import hashlib
import math
import os
import sys
import tempfile

PX_PER_M = 72          # Vy'keen standing (2.07 m) = 149 px: sharp at UI scale 2 (the tray shows it 74 px tall at scale 1)
TURN = 15.0            # degrees off the straight front view, so the figures read as solid
RENDER = 640           # size of the square software render before cropping


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def source_stamp(addon):
    return (f"{md5(os.path.join(addon, 'sous_chefs_figures.npz'))[:8]}:"
            f"{md5(os.path.join(addon, 'sous_chefs_textures.pack'))[:8]}:"
            f"{md5(os.path.join(addon, 'sous_chefs_pilot_extras.npz'))[:8]}")


def picture(S, race_id, pose):
    import numpy as np
    from mathutils import Matrix
    from PIL import Image
    mesh = S.build_mesh(race_id, pose, f"picker {race_id} {pose}")
    # preview_pixels turns data figures 215 degrees; this makes it 180 + TURN (near the front)
    mesh.transform(Matrix.Rotation(math.radians(35.0 - TURN), 4, 'Z'))
    race = S.RACE_BY_ID[race_id]
    px = np.asarray(S.preview_pixels(mesh, race[2], RENDER), dtype=np.float32).reshape(RENDER, RENDER, 4)
    ys, xs = np.nonzero(px[:, :, 3] > 0.01)
    px = px[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    height_m = (race[4] if pose == S.SEATED else race[3])[2]
    h = int(round(height_m * PX_PER_M))
    w = max(1, int(round(px.shape[1] * h / px.shape[0])))
    img = Image.fromarray((np.clip(px[::-1], 0, 1) * 255).astype(np.uint8), "RGBA")   # top row first for PIL
    img = img.resize((w, h), Image.LANCZOS)
    arr = np.asarray(img)[::-1].copy()                                                # bottom row first again
    return arr


def main(addon):
    addon = os.path.abspath(addon)
    sys.path.insert(0, os.path.dirname(addon))
    import bpy
    import numpy as np
    import ziggys_kitchen as zk
    from ziggys_kitchen import chefs_tray, sous_chefs as S
    bpy.ops.wm.read_factory_settings(use_empty=True)
    zk.register()
    work = tempfile.mkdtemp(prefix="zk_picker_")
    S.library_dir = lambda: work                  # textures unpack into work/textures
    S.forget_figures()
    out = {"px_per_m": np.array(PX_PER_M, dtype=np.float32), "source": np.array(source_stamp(addon))}
    for race in S.RACES:
        for pose in (S.STANDING, S.SEATED):
            arr = picture(S, race[0], pose)
            out[f"{race[0]}_{pose}"] = arr
            print(race[0], pose, arr.shape)
    path = os.path.join(addon, chefs_tray.PICKER_FILE)
    np.savez_compressed(path, **out)
    print(f"{len(out) - 2} pictures, {os.path.getsize(path):,} bytes -> {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "..", "ziggys_kitchen"))
