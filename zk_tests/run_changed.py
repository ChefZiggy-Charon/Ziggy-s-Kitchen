"""Run only the tests that matter for the files you changed (2026-12-02).

  python run_changed.py cleaver.py sieve.py     # add-on files by name
  python run_changed.py --held                  # every file in unreleased\\held.json
  python run_changed.py --diff <addon folder>   # files that differ (md5) from D:\\NMS_DEV\\ziggys_kitchen
  python run_changed.py test_foo_1202.py        # a test file runs itself
  options: --list (show what would run, run nothing)   --all (full suite)   -v (print every test name)

Rules (the map is MODULE_TESTS below; keep it up to date when a new module / test file is added):
- core.py, __init__.py, an add-on file not in the map, or anything unknown -> FULL suite (everything imports them).
- Any add-on .py also runs ALWAYS_TESTS (register / handlers survive File > Open / panel UI).
- Output is one summary line plus the failing test names only (saves reading time and usage).
- A release (release.py --apply) still gets the full run_all.py on the zip; this script is for building.
Blender tests skip themselves without bpy, as in run_all.py (run them in the container, ZK_ADDON set).
"""
import fnmatch
import hashlib
import io
import json
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
NMS = HERE.parent
ADDON = NMS / "ziggys_kitchen"
HELD_JSON = NMS / "Claude outputs" / "unreleased" / "held.json"

FULL = {"core.py", "__init__.py"}
ALWAYS_TESTS = ["test_addon_smoke", "test_handlers_persist_*", "test_ui_round_1130"]
SOUS = ["test_sous_chefs_*"]
TWINE = ["test_cooking_twine_*", "test_twine_p5_*", "test_twine_rig_*", "test_twine_feedback_*", "test_twine_round2_*", "test_twine_round3_*", "test_twine_round4_*", "test_twine_round5_*", "test_no_background_cost", "test_twine_chain_*", "test_twine_collections_*", "test_twine_casing_*", "test_twine_round_1209", "test_twine_scale_1209"]
SIEVE = ["test_sieve_split_*", "test_r20_*", "test_round_1129", "test_round2_1129", "test_sous_chefs_1201"]
KW = ["test_kitchen_window_*", "test_round2_1129"]
MM = ["test_model_monkey_*", "test_mm_*"]

MODULE_TESTS = {
    "cleaver.py": ["test_cleaver_*", "test_pilot_click_cut_*", "test_round_1129"],
    "sieve.py": SIEVE,
    "broom.py": ["test_broom_*", "test_r20_*"],
    "balance_scale.py": ["test_r20_*", "test_broom_round5_*", "test_sous_chefs_1201"],
    "z_referee.py": ["test_sous_chefs_1201"],
    "chopping_board.py": ["test_r20_*"],
    "parts_table.json": ["test_r20_*"],
    "mesh_curves.py": [],
    "kitchen_window.py": KW + ["test_the_pass_button"],
    "dpad.py": KW + ["test_cleaver_1124", "test_sous_chefs_picker_*", "test_sous_chefs_pilot_card_*"],
    "the_pass.py": ["test_the_pass_*", "test_pass_header_*", "test_ui_header_pass", "test_broom_ui_1120", "test_sous_chefs_1201"],
    "forward.py": ["test_forward_*", "test_sous_chefs_pilot_*", "test_ui_header_pass"],
    "sous_chefs.py": SOUS,
    "chefs_tray.py": SOUS + ["test_pilot_click_cut_*"],
    "cooking_twine.py": TWINE + ["test_fondant_round4_1210"],   # its WheelZoom tests (2026-12-10)
    "twine_snap.py": TWINE,
    "twine_casing.py": TWINE,
    "cable_rig.py": TWINE,
    "twine_sockets.json": TWINE,
    "model_monkey.py": MM,
    "mm_texmatch.py": MM,
    "mm_threemf.py": MM,
    "collision_catalog.json": SIEVE + KW,
    "known_issues.json": SIEVE + KW,
    "hangar_profiles_v2.json": SIEVE + KW,
    "blender_manifest.toml": ["test_tools", "test_addon_smoke"],
    "fondant.py": ["test_fondant_*"],
    "fondant_surface.py": ["test_fondant_*"],
    "fondant_preview.py": ["test_fondant_*"],
    "fondant_mix.py": ["test_fondant_*"],   # step_heights (cell fitting: test_fondant_cellfit_1222)
    "fondant_area.py": ["test_fondant_*"],   # mesh selection (2026-12-22): test_fondant_areas_1222
    "fondant_pick.py": ["test_fondant_*"],
    "fondant_edges.py": ["test_fondant_*"],   # Follow Edges (2026-12-22): test_fondant_edges_1222
    "fondant_solid.py": ["test_fondant_*"],   # whole-part preview (2026-12-22): test_fondant_redo_1222
    "fondant_link.py": ["test_fondant_*"],
    "fondant_spot.py": ["test_fondant_*"],   # redo on whole meshes (2026-12-23): test_fondant_whole_1223
    "fondant_uv.py": ["test_fondant_*"],   # D2-2 (2026-12-10); test_fondant_uv_1211 (D2-3 fixes) matches too
}
for _p in ("sous_chefs_assets.blend", "sous_chefs_figures.npz", "sous_chefs_heads.npz",
           "sous_chefs_picker.npz", "sous_chefs_pilot_extras.npz", "sous_chefs_textures.pack"):
    MODULE_TESTS[_p] = SOUS
KNOWN_ERRORS = set()  # 2026-12-11: test_preferences_survive_updates is now a skip (obsolete; verified in real Blender by the user)


def md5(p):
    return hashlib.md5(Path(p).read_bytes()).hexdigest()


def changed_from_diff(folder):
    folder = Path(folder)
    out = []
    for f in sorted(folder.iterdir()):
        if f.is_file() and f.suffix != ".pyc":
            base = ADDON / f.name
            if not base.exists() or md5(base) != md5(f):
                out.append(f.name)
    return out


def pick_tests(files):
    """Return (list of test module names, reason string)."""
    all_mods = sorted(p.stem for p in HERE.glob("test_*.py"))
    chosen, addon_py = set(), False
    for f in files:
        name = Path(f).name
        if name.startswith("test_") and name.endswith(".py"):
            chosen.add(name[:-3])
        elif name in FULL:
            return all_mods, f"{name} is shared: full suite"
        elif name in MODULE_TESTS:
            for pat in MODULE_TESTS[name]:
                chosen.update(fnmatch.filter(all_mods, pat))
            addon_py = addon_py or name.endswith(".py")
        elif name in ("hold.py", "release.py", "shiplib.py", "zklib.py"):
            chosen.add("test_tools")
        else:
            return all_mods, f"{name} is not in the map: full suite"
    if addon_py:
        for pat in ALWAYS_TESTS:
            chosen.update(fnmatch.filter(all_mods, pat))
    return sorted(chosen), "targeted"


def main(argv):
    verbose = "-v" in argv
    args = [a for a in argv if a not in ("-v", "--list", "--all", "--held", "--diff")]
    files = []
    if "--held" in argv:
        files += [e["file"] for e in json.loads(HELD_JSON.read_text(encoding="utf-8"))]
    if "--diff" in argv:
        files += changed_from_diff(args.pop(0))
    files += args
    if "--all" in argv or not files:
        mods, why = sorted(p.stem for p in HERE.glob("test_*.py")), "full suite"
    else:
        mods, why = pick_tests(files)
    print(f"{why}: {len(mods)} test files for {', '.join(sorted(set(Path(f).name for f in files))) or 'everything'}")
    if "--list" in argv:
        print("\n".join(mods))
        return 0
    sys.path.insert(0, str(HERE))
    suite = unittest.TestSuite()
    for m in mods:
        suite.addTests(unittest.defaultTestLoader.loadTestsFromName(m))
    stream = io.StringIO()
    t0 = time.time()
    res = unittest.TextTestRunner(stream=stream, verbosity=2 if verbose else 0).run(suite)
    bad = [(t, tb) for t, tb in res.failures + res.errors]
    new_bad = [(t, tb) for t, tb in bad if t.id().rsplit(".", 1)[-1] not in KNOWN_ERRORS]
    print(f"{res.testsRun} tests, {len(res.failures)} failures, {len(res.errors)} errors "
          f"({len(bad) - len(new_bad)} known), {len(res.skipped)} skipped, {time.time() - t0:.1f}s")
    if verbose:
        print(stream.getvalue())
    for t, tb in new_bad:
        print("FAIL", t.id(), "-", tb.strip().splitlines()[-1])
    return 0 if not new_bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
