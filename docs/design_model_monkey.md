# Model Monkey (ziggys_kitchen/model_monkey.py, mm_texmatch.py, mm_threemf.py)

**Part of Ziggy's Kitchen since 0.11.23 (released 2026-11-25, user: "Bring Model Monkey into this toolkit. Panel Header 'Model Monkey'").** Until then it was the separate add-on model_monkey 1.0.2–1.0.6 (D:\NMS_DEV\model_monkey, docs mm_docs\, tests mm_tests\, tools mm_tools\); that add-on is retired: no more releases from mm_tools. Everything below the next section is the add-on's design as of 1.0.6 and still holds; file names: __init__.py → model_monkey.py, texmatch.py → mm_texmatch.py, threemf.py → mm_threemf.py.

## In Ziggy's Kitchen (0.11.23)

- Tool module KEY "model_monkey", TITLE / panel header "Model Monkey", ICON 'MONKEY'; second in the default order (user, 2026-11-25: The Pass, Model Monkey, Sieve, Balance Scale, Z-Referee, The Cleaver, Chopping Board, Piping Bag, The Broom, Kitchen Window). No scene settings (no scene.ziggys_kitchen.model_monkey); clear_report does nothing (the import report is a Text Editor text).
- Panel body (draw): Import Model Pack (.zip, .rar)... button, the watch-folder box, a pointer to the preferences. While the separate add-on is still enabled (standalone_on: an enabled add-on id "model_monkey" or "*.model_monkey"): a red note to turn it off and a Copy Its Settings button (object.zk_mm_copy_prefs); Ziggy's Kitchen's File > Import entry and watch timer stand aside so nothing imports twice.
- Ids changed so both can be installed at once: import_scene.model_monkey → import_scene.zk_model_monkey (IMPORT_SCENE_OT_zk_model_monkey), mm.pick_models → object.zk_mm_pick_models, MM_ModelItem → ZK_PG_mm_model_item. The "Zip Import" sidebar tab and MM_PT_panel are gone. Extraction marker (.model_monkey.json), report text and log prefix unchanged.
- Current archive limits (static follow-up): 4 GiB combined expanded data per import job, 1 GiB per member, 20,000 entries, and 64 nested archives. ZIP data is counted while streaming. RAR is accepted only through 7z/7zz: its technical listing is preflighted for member paths, types, links and declared sizes before extraction, then temporary output is monitored. The listing parser has not been runtime-validated against 7-Zip output; an unknown listing fails closed. This is not an OS-level disk quota, so a fast external extractor may briefly exceed the sampled limit.
- Preferences: MM_Preferences (AddonPreferences) became ZK_PG_mm_prefs (PropertyGroup) at Ziggy's Kitchen's preferences .model_monkey (ZK_AP_preferences draws it in a "Model Monkey" box). get_prefs() returns it (or _DefaultPrefs headless). Every property has update=_pref_changed → SAVE_HOOK (__init__._save_prefs), so they go into preferences.json under "model_monkey" (KEPT) with show_the_pass and survive updates; _restore_prefs puts them back (_restoring stops saves meanwhile). Registration: model_monkey.register_prefs() before ZK_AP_preferences. The Blender user folder extract location is now Ziggy's Kitchen's extension user folder (models\).
- Manifest: files permission text also names unpacking model packs; tag Import-Export.
- Tests (zk_tests, ported from mm_tests 2026-11-25): test_model_monkey_1125.py (the add-on tests), test_model_monkey_zk_1125.py (tool order, panel, ids, prefs file, stand-aside), test_mm_texmatch_1125.py, test_mm_threemf_1125.py, test_mm_packs_1125.py, test_mm_pack_imports_1125.py (real packs in Test_Data\3D_ModelZips; MM_TESTDATA overrides; packs > 50 MB only with MM_TEST_ALL=1); helpers mm_3mf.py, mm_rar.py, mm_testdata.py. They skip on an add-on without model_monkey.py. mm_docs\testing_plan.md still describes the layers and gaps.

## 0.11.24 (2026-11-25, task "Model Monkey round 2"; released)

- Watch folder removed (user): prefs watch_enabled / watch_dir, watch_tick timer, _import_with_window and the panel box are gone (KEPT no longer lists them; an old preferences.json entry is ignored). The operator's remember_dir option stays.
- Model picker: Select All (ZK_OT_mm_pick_models.select_all, a get/set BoolProperty over items: reads ticked when every model is, ticking it sets them all). Draws under the "N models in ..." line.
- sams-lightcycle.zip came in white: textures LightCycleSam_color_BLUE_light.png / _light1.png (type word "color" followed by a variant) and NormalMap_(3).png (no name); FBX with no materials, parts body / brake_* / LightCycleSam_WHEEL_*.
  - texmatch.classify: when the name doesn't end in a type word, a type word followed only by VARIANT_TOKENS (colours, light/dark, alt, v2, a/b/c, digits) counts, rank + 1 (the plain map wins). Only base / normal / rough / metal / emit / ao / spec / gloss / height / opacity.
  - build_sets → _merge_unnamed: a root set (no name, no folder name) beside exactly one named set, with no slot in common, joins it.
  - import_models (bare meshes): when the pack has exactly one texture set with a base colour, parts whose names didn't match it share it too (before, only the matching wheels got it).
  - On every pack in Test_Data only sams-lightcycle's sets changed. Tests: test_colour_variant_names_and_lone_atlas_for_bare_parts, test_picker_select_all, test_watch_folder_removed (test_model_monkey_1125.py), VariantsAfterTheTypeWord (test_mm_texmatch_1125.py), sams-lightcycle in test_mm_pack_imports_1125.py CASES. Suite 311. A Cycles render of the pack shows the black body with blue light lines.

## Design as of the separate add-on 1.0.6

Baseline: v1.0.2 from an earlier chat; the tool was called Model Monkey from 1.0.3. Read this only when working on the importer; update it in the same session as any change.

- Purpose: import a zip of a 3D model, extract it safely, import the model(s) with Blender's own importers and wire up the textures found in the zip. Surfaces: File > Import > Model Pack (.zip) (`import_scene.model_monkey`), sidebar panel `MM_PT_panel`, optional folder watcher timer (`watch_tick`, 2 s). Class prefix MM_, picker operator `mm.pick_models`, report text "Model Monkey Import Report", extraction marker `.model_monkey.json` (zips extracted by 1.0.2 have the old marker and are extracted again once).
- texmatch.py (pure Python, no bpy): tokenize file names (camelCase / separators / atomic srgb, opengl, directx, NK resolutions), `classify` a texture stem to (slot, rank, prefix tokens, DX/GL flip), `scan_textures` (skips preview/render/doc folders), `build_sets` groups textures by name prefix (or folder name), `match_material` scores a material name against sets (cover > 0.5 required), `name_index` / `pick_nearest` relink missing images. Slots: base, metal, rough, gloss, spec, normal, height, bump, ao, emit, opacity, orm, mr.
- Historical standalone 1.0.6 behavior: `safe_extract` rejected `..`, absolute and drive paths, limited ZIP/RAR expansion to 24 GB, and skipped __MACOSX / .DS_Store / Thumbs.db; `extract_zip` reused a previous extraction via the marker (zip size + mtime); `prepare_job` unpacked nested zips one level. The current integrated archive limits and RAR flow are described above.
- `_ensure_nodes(mat)` (1.0.3): the only place that touches `Material.use_nodes`, and only on Blender < 5.0 (5.x deprecates it and always has a node tree).
- Preferences (`MM_Preferences`): extract location (beside zip / beside blend / custom / Blender user folder), AO, normal convention, emission, lone-set assignment, pack images, material preview, frame imported, watch folder.
- File dialog start folder (1.0.4): `remember_dir()` stores the folder of the zip being imported in `MM_Preferences.last_dir` (hidden) and the session fallback `_LAST_DIR`; `last_dir()` returns it if it still exists; `invoke` sets `filepath` / `directory` to it before `fileselect_add`. The watcher passes `remember_dir=False`.
- Import result (1.0.4): `import_models` counts every new material and every one with a linked image texture (`_has_image`); `_fix_metallic` (pref `fix_metallic`, FBX/OBJ/DAE only) zeroes Metallic 1.0 on textured materials with no metallic map; `no_model_hint` explains a zip with no importable model (.rar/.7z archives, .alo/.3ds/... formats).
- texmatch 1.0.4: second pass `_short_pass` accepts single-letter suffixes n/d/r/m/e and a bare-named base colour only when the same folder + name prefix has a recognised texture, a bare sibling, or two letters including n; 'merged' / 'combined' trailing words are flags, 'mixed' / 'merged' are stop words; new slot `ms` (Unity MetallicSmoothness) wired as Separate Color Red -> Metallic and image Alpha -> Invert -> Roughness (image alpha mode STRAIGHT).
- Behaviours pinned by tests: "hull4k" is not a resolution (needs a separator); plural stemming leaves "ss" words alone; the bigger file wins a tie within a texture set; a set needs a base/normal/rough/gloss/metal/orm/mr texture to be usable; textures reach a material by name match, by relinking the model's own image references, or by the lone-set rule.
- Known gaps: see mm_docs\testing_plan.md (lone textures with no type word, .rar/.alo packs, file types not yet tested).
- Not yet verified in real Blender UI (tests are headless): the panel, picker dialog, watcher.

## Matching without type words (released in 1.0.5)

- `texmatch.loose_set(material, loose_paths, taken)`: images not classified as a texture are offered to a material whose name tokens all appear in the file name (`skin_Anakin_Skywalker.png` -> Skin base; `skinE.png` -> Skin emission via the single-letter rule). Runs when no set matched, or the matched set has no base color.
- `_pair_leftover_sets`: texture sets nobody used are given to the material they would complete best (score = maps the set holds that the material still lacks, at least 2; ties go to the material with more faces). Glassy materials (name tokens glass/window/trans..., or alpha < 1) are skipped. Preference `pair_leftover_sets` (default on) switches it off.
- `build_sets` drops duplicate sets (same slot + file-name stems), keeping the deepest folder, so a pack that ships its maps twice no longer looks like two competing sets.
- The "only one set left, so guess" rule no longer applies to glassy materials.

## .rar packs and numbered sets (released in standalone 1.0.6; historical extraction flow)

- Historical standalone workflow tried 7-Zip, unrar/WinRAR, and bsdtar, then checked paths and size after extraction. The current extension intentionally declines those non-7-Zip paths: only 7z/7zz are offered, and every member must pass the technical-listing preflight described above. Real 7-Zip listing compatibility remains unverified; the code fails closed if fields are missing or the listing format differs. The current implementation still accepts .rar through the importer and nested-archive path.
- Test fixtures need no rar program: `mm_tests\mm_rar.make_rar` writes a stored RAR 4 archive.
- `texmatch`: a set whose prefix is only a number (`Material__2_*`) keeps that number (`TexSet.nums`) so it stays apart from `Material__3_*`; `Material #2` matches it by number. Digits inside a name (`r2`, `eta2`) are not used.
- `name_index` / `index_lookup`: relinking treats space, dash and underscore alike (`energy beam alpha.jpg` finds `energy_beam_alpha.jpg`).
- `_image_ok` requires a file (an FBX path of `..` is a folder); `_drop_dead_images` unhooks and removes image nodes whose file is missing after wiring.

## Blank opacity maps and the shared atlas (released in 1.0.6)

- `_is_black_image(path)`: a 32x32 shrunk copy of an Opacity map with every RGB value below 0.02 is a blank export; wiring it to Alpha makes the object invisible, so the wirer skips it and says so in the report.
- Single atlas: when the pack has exactly one texture set, no material claimed it and none matched anything, every non-glassy material gets it (`assign_lone_set` preference). SpecMap-only extras are not used yet.

## .3mf packages (released in 1.0.6)

- `threemf.read_3mf(path)` (pure Python): finds the root model through `_rels/.rels`, parses with ElementTree (DOCTYPE/ENTITY refused, 800 MB part cap, 30 M triangle cap), resolves build items and (nested, production-extension) components with row-vector 3x4 transforms, applies the unit (mm default) to get metres, drops degenerate triangles, and resolves each triangle's `pid`/`p1..p3` into a material key and UVs (texture2dgroup), a base material or a colour group. Colours are converted sRGB to linear. `extract_textures` writes the used textures (URL-decoded names, no path escapes).
- `import_3mf` (__init__): objects named after the 3MF object (or `<Title>_<id>`), materials only for keys in use, tiling from tilestyleu (wrap/mirror/clamp/none), UVs set per loop.
- Not supported: slicer paint data, composite materials, multiproperties, beam lattices, per-vertex colours (first corner's colour is used), vertical tile style differing from horizontal.
- `scan_models` drops a .stl/.ply that sits beside a .3mf of the same name.

