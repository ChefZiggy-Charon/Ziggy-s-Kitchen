zk_tests - the permanent test suite (2026-11-16)

python run_all.py [-v]
- test_tools.py: hold.py, release.py, shiplib.py on throwaway folders (no Blender).
- test_addon_smoke.py: registers D:\NMS_DEV\ziggys_kitchen with Blender's Python module
  (pip install bpy==5.3.*); skipped without bpy. ZK_ADDON=<folder> tests another copy.

Every headless test a session writes for the add-on goes here as test_<tool>_*.py, so the
next session can rerun it instead of rebuilding it in its own container.
- test_kitchen_window_1118.py: Kitchen Window stations (fake Charon Forge), outlying parts, D-pad Commit View,
  player camera settings from a synthetic Steam account. Needs bpy (+ lz4 for one case).
- test_broom_room.py: The Broom - room plans (rect/round/outline, patterns, wall styles, other parts), build +
  Sweep Again (fake parts in the game frame, fake Base Builder build operator), two-storey warning on plans
  and on built parts, panel draw with a stub layout. Needs bpy.
- test_cleaver_1124.py: The Cleaver - planes, storeys, slider plate + key-map input, gizmo maths, material mask (Cycles renders), BBE stand-back, panel. Needs bpy.
- test_broom_round10_1124.py: The Broom round 10 - Add/Remove Tiles keeps the old pick, sub-panel order. Needs bpy.
- test_r20_1118.py: round 20 (0.11.9) - Balance Scale mirrored parts (twin swap, same part, half turn, plain object,
  Charon nms_id, shared mesh, normals), Sieve built-in data + Data Folder fallback + known issues saved
  outside the add-on, The Broom Beta label / eyedropper with nothing active / Delete Room by selection. Needs bpy.
- test_sieve_split_1124.py: Sieve Split Long Cables - piece counts, plain / Charon / parented lines end to end, teleport cables
  skipped, Max Piece, Selected Only, Base Builder rig (controls chained, drivers, end control still drags), collision +
  cable report after a split, panel, cut dots with stubbed gpu. Needs bpy.
  (+ test_bbe_bound_controls, 2026-11-25: Base Builder Extended controls bound to device sockets by matrix drivers.)
- test_the_pass_rename_1125.py: The Pass Order Up! invoke asks "Rename the ship?" when scene.nms_base_tool.string_base
  differs from the save's name, pushes straight away when equal. Needs bpy.
- Model Monkey (part of Ziggy's Kitchen from 0.11.23; ported from mm_tests 2026-11-25; skip on an add-on without model_monkey.py):
  test_model_monkey_1125.py (safe extraction, ZIP/RAR preflight limits, nested zips / .rar, synthetic OBJ / 3MF imports, texture wiring,
  last folder, metallic fix), test_model_monkey_zk_1125.py (default tool order, panel "Model Monkey", operator ids, prefs in
  preferences.json, stands aside for the separate add-on), test_mm_texmatch_1125.py and test_mm_threemf_1125.py (pure Python),
  test_mm_packs_1125.py (texmatch on every pack in Test_Data\3D_ModelZips, pure Python) and test_mm_pack_imports_1125.py
  (real Blender imports of those packs; MM_TESTDATA=<folder>, MM_TEST_ALL=1 for packs over 50 MB). Helpers mm_3mf.py,
  mm_rar.py, mm_testdata.py. RAR extraction requires 7z/7zz; other extractors are declined. Needs bpy except where noted.
- test_cleaver_overhead_1129.py (+ helper cleaver_bench.py): The Cleaver overhead work (2026-11-29) - depsgraph flags in bpy 5.3,
  incremental prepare (no walk on transform / selection updates, new parts + materials still wrapped, undo / load / save full),
  numpy counts vs 0.12.0's cut_counts + throttle, pick_through vs 0.12.0's (random slabs / rays / culling), click casts,
  box select ray cap + time slices + giving way to a new press, key-map items only while a cut is on. Asserts on cleaver._stats.
  "python cleaver_bench.py [N]" prints the before / after table (works on 0.12.0 + counters too). Needs bpy.
  (Released in 0.12.1.)
- test_round_1129.py: 0.12.1 user round - Sieve Max Piece 1-10 m / 0.1 m step / 9.5 default, Clear Collision and Report, "i" after the Sieve title (HEADER_INFO, zk_title); The Cleaver Snap off once for old files, Shy Mode not in the panel. Needs bpy.
- test_forward_1129.py: Forward indicator overhead (released in 0.12.2) - same placement as the old loop, no re-measure on selection / other objects / eye off, re-measure on part move / add / remove, timing. Needs bpy.
- test_round2_1129.py: user round 2 on 0.12.1 (released in 0.12.2) - Sieve Max Piece one decimal + old 10 m default moved once, collision deleted in one batch (timing), Kitchen Window ship line = old functions + throttled + not worked out on every redraw, core realign panel. test_cleaver_overhead_1129.py gained the quick hidden test and circle select. Needs bpy.
- test_handlers_persist_1130.py: every app handler the add-on adds is @persistent (marker = the _bpy_persistent attribute exists; its value is None) and survives File > Open; an older file with Snap stored on opens with Snap off. Test file for the user: Test_Data\cleaver_old_snap_test.blend (Snap stored on, never migrated). Needs bpy.
- test_ui_round_1130.py (2026-11-30 UI round): tool tooltips on the header icons (wm.zk_tool_tip, core.TOOLTIPS), preferences
  (Enable The Pass (Quick Save), The Cleaver section + defaults + Cut Final Renders), The Cleaver "i" / Snap + Story Height
  on one line / no "storey" in its UI / apply_defaults / defaults_once / cut_renders preference, Sieve Collision Map labels,
  click hint only above found parts, top folds while the report is in the panel, Balance Scale sorting + select-all on top. Needs bpy.
- run_changed.py (2026-12-02): runs only the tests mapped to the files you changed (python run_changed.py cleaver.py | --held | --diff <folder> | --list | --all); shared files (core.py, __init__.py) or unknown files run everything. Keep MODULE_TESTS current. Releases still use run_all.py.
- test_no_background_cost.py (2026-12-02): Cooking Twine / cable_rig overhead rule - enabling adds only its load_post, every operator leaves handlers and timers as they were, a transform / frame / selection update on 25 bound cables runs no tool Python (sys.setprofile), bound drivers are simple expressions, panel draw walks no objects, the click modals' Hud adds and removes its one draw handler (also on cancel). Needs bpy.
