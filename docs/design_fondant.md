# Fondant ? proposed tool plan

Status: RELEASED in 0.12.26 (2026-12-10; rounds 1-4 and the identifier rename); built and held from 2026-12-09. Cell fitting, picked areas, redo and rename released in 0.12.28. Modules: fondant.py (solver, footprint mask), fondant_surface.py (panel sampling, plan_mesh), fondant_preview.py (panel, live preview, Place Parts).

How Fondant works now is in design_fondant_now.md (read that first; this file holds the history per build).

## Purpose

Fondant covers a selected mesh surface with the fewest practical copies of one selected NMS part or one combined NMS group made by Base Builder (BB) or BBE. The result should look smooth and continuous at ordinary viewing distance, with a clear preview of remaining gaps and boundary compromises.

The aim is not to place an object at every existing vertex or face center. Those points reflect how the target mesh was authored, so their density may be uneven and their count may be excessive. Fondant should derive placement density from the source part's footprint instead.

## Inputs and first-release scope

- Target: one existing mesh surface or one extracted surface patch.
- Source: one NMS part, or one BB/BBE combined group. A regular multi-object selection as the source is out of scope.
- Coverage target: a single surface at a time. A mesh with faces is required for area coverage. Piping Bag provides a useful edge-picking precedent, but its edge-only extraction has no surface area to cover; Fondant will need a face-bearing target or a separate surface-patch extraction step for coverage.
- Output: individually editable NMS objects/groups, organized together for convenient collection-wide selection. Preserve the part identity or combined-group data through BB/BBE-compatible duplication/serialization; a Blender collection alone is not an NMS group.
- Exclude from the first pass: multiple source types, arbitrary source selections, vertex/face-center scatter, per-anchor clusters, and random variation.

## Coverage approach

1. **Measure the source footprint.** Use the visible/source geometry and its local axes to estimate the area it covers when laid against a surface. For combined groups, account for the full group footprint, not only its root object bounds. Establish which source axis is the outward direction and which axes span the surface.
2. **Sample independently of topology.** Generate candidate anchors across the target at spacing derived from the footprint. Sampling should not inherit dense/irregular vertex spacing. Keep the candidate set bounded and use spatial indexing so candidate evaluation does not become a full comparison against every existing part.
3. **Orient to the surface.** At each anchor, align the chosen source outward axis with the local surface normal. Preserve a consistent tangent direction between neighbors so parts do not spin unpredictably. Let the user set a shared rotation offset around the normal. Avoid random tilt in the initial version.
4. **Greedily cover the largest uncovered region.** Evaluate candidate placements in the target's local surface neighborhood, favoring the placement that covers the most uncovered area. Mark that footprint as covered and repeat. Allow a small configurable overlap to avoid hairline gaps.
5. **Clean up and report.** Remove placements that became redundant after neighbors were added. Revisit boundary candidates to reduce uncovered slivers and excessive overhang. Report estimated/final part count, covered area, and residual uncovered areas. Do not promise mathematically exact minimum coverage for arbitrary 3D meshes; the practical goal is a low part count with a visually smooth result.

The core representation can be a triangulated target surface plus spatial samples and local tangent frames. Footprint checks should be performed in the surface's local 2D neighborhood, with curvature and normal deviation limits preventing a large flat part from being forced across a sharp fold. Highly curved, thin, disconnected, or self-overlapping surfaces may need warnings or separate coverage regions.

## User workflow

1. Select or pick a target mesh; if using a patch, select/extract the face-bearing surface to cover.
2. Choose one NMS part or BB/BBE combined group as the source.
3. Set source-facing axis and rotation offset if the source's own orientation is not the expected one.
4. Set the coverage tradeoff: fewer parts with tolerated gaps/overhang, or tighter coverage with more parts. Start with a practical default that slightly overlaps neighbors.
5. Preview the layout and residual uncovered areas before creating objects. Show a part-count estimate and ask before unusually large outputs.
6. Place the parts into a named Fondant collection and leave the individual placements selectable and transformable.

The initial settings should be deliberately small: source-axis/orientation correction, coverage tolerance/overlap, and preview/commit. Size and rotation variation can be considered later; if added, the base value applies to every placement and the variation is a seeded per-copy deviation. Rotation variation should initially mean spin around the surface normal only.

## Editing and regeneration

This is a key behavior to settle before implementing a persistent controller. BB/BBE Duplicate Along Curves keeps a control curve with linked followers, records whether its source is a part or combined group, and offers child selection/unlink behavior. Fondant can borrow the single-source identity and organized-output pattern, but should not make the placed parts unselectable: independent post-placement adjustment is a core requirement.

Open choice: after manual edits, what does Preview/Update do? Candidate policy: the first release creates a committed collection with no live regeneration. Re-running coverage creates a new result (or asks to replace the previous unedited result) rather than silently overwriting edited instances. A later controller can support explicit unlink/detach for edited items.

## Efficiency and safeguards

- Estimate candidate and output counts before commit; cap or confirm unusually large placements.
- Avoid one persistent dependency-graph handler or whole-scene scan when the tool is closed. Recompute only when the target/source/settings change or the user explicitly previews.
- Cache source footprint and target sampling for repeated setting adjustments; invalidate only when relevant mesh geometry or transforms change.
- Keep preview geometry lightweight and separate from committed NMS objects.
- Make cancel/undo behavior predictable; cancellation must remove the preview and leave the target/source untouched.

## Decisions to resolve before the build

- How to choose a stable tangent direction on curved surfaces and across seams.
- How much overlap/gap tolerance is exposed to the user and what the default should be.
- How boundaries are treated: allow controlled overhang, trim/scale edge parts, or accept visible uncovered slivers.
- Which source axis points out of the target and how BB/BBE combined-group transforms affect it.
- How to detect sharp folds, non-manifold/disconnected areas, and regions where source dimensions exceed curvature limits.
- Whether a later update preserves manually adjusted parts, and how modified placements detach from control.
- Whether face-region extraction belongs in Fondant or the target must be prepared with Blender selection tools.

## Build stages

1. Validate the coverage method on regular panels/tiles over flat and gently curved meshes. Compare part count, uncovered area, overhang, and runtime against a simple grid baseline.
2. Add target/source picking, source-axis controls, candidate-count preview, and residual-area visualization.
3. Generate valid individual NMS objects/groups, maintain BB/BBE identity, organize output, and verify selection/editability.
4. Test edge cases: irregular topology, boundaries, sharp curvature, disconnected patches, repeated points, source groups with unusual origins, cancellation, undo, and large candidate counts.
5. Add face-patch extraction or advanced variation only after the core coverage and output-editing behavior is reliable.

## Reference

Interface sketch: `D:\NMS_DEV\Fondont_mockup.svg`.

## Feedback round 1 (user test 2026-12-09, held 2026-12-09) [released 0.12.26]

User findings: the preview's flat rectangles did not show whether the Outward Axis was right and were rectangles even for non-rectangular parts; the preview reset on every change (it is needed live to dial in parameters); no orange gap mark ever appeared; scaling and density options wanted; rotation other than 0 raised coverage / part count in some cases; BBE export with a group pending.

Causes found in the held build: coverage used the source's bounding rectangle, so a part counted as covering its whole rectangle and gaps were almost never found (and the orange ticks were 3% of the part size, hard to see); every setting update and every depsgraph update of the target or source called clear_report; Rotation spun the footprints but the sampling / candidate grid stayed unrotated.

Changes:
- Footprint mask: fondont.FootprintMask / rasterize_mask build a 48 x 48 cell mask from the source's loop triangles projected onto the footprint plane (along Outward). footprint_hits and solve take mask=; a sample counts as covered only inside the mask. Without a mask the full rectangle is used (bench, older callers).
- min_gain: solve skips a placement that would newly cover less than min_gain (plan_panel: 10% of the footprint's masked area, min_gain_fraction). Slivers stay as reported gaps instead of costing a part each. Disc test (1 m disc on 6 x 4.3 m): 51 parts, 2.4% gaps at 5% overlap (70 parts to close every gap without min_gain).
- Rotation: plan_panel turns the layout frame (tangent) about the panel normal before projecting, so the grid follows the parts. 6 x 4.3 m panel, 1.15 x 0.85 tile: 0 deg 36, 15 deg 39, 30 deg 40 (was 59), 45 deg 41 (was 55), 90 deg 32 (was 64) parts; at 15-45 deg 1.7-2.8% edge gaps are reported.
- 3D outline: the preview draws the source's edges, in its placed pose, at every placement (teal, lifted 0.2% of the part size), so Outward shows at a glance (the part stands up from or sinks into the surface). Sources over 1,500 edges keep only sharp (face angle > 0.5 rad) and open edges; if fewer than 12 remain (smooth parts) an even share of all edges is kept. Over 400,000 line points in total the parts are drawn as boxes and the panel says so.
- Gaps: up to 4,000 uncovered samples drawn as orange dots (6 px) plus ticks along the normal, 12% of the part's smaller side.
- Live preview: Preview Coverage starts it; any setting change, or a depsgraph update whose id is the target, the source or their meshes, schedules a one-shot replan 0.25 s later (debounced). Clear Preview, Place Parts (which first runs a pending replan), switching tool panels and load_pre end it; undo_post / redo_post schedule a replan. Errors (no source, flat source along Outward, surface too large) show in the panel and the preview stays live. The preview keeps only the scene name (no object references), so undo cannot leave dangling pointers.
- Scale: uniform FloatProperty (0.05-20, default 1, 0.1 per arrow), multiplies the source frame; placed copies carry it (uniform only: NMS parts cannot be scaled non-uniformly).
- Density: became Gap Fill in the next round (below).
- Speed: the coverage test (footprint hits, gains, pruning) uses numpy. fondont_bench.py greedy 230 ms -> 28 ms with identical results. Live replan times (container, Python 3.13, 1 m smooth sphere source, 4,032 edges): 5 x 5 m 74 ms, 10 x 10 m 163 ms, 20 x 20 m about 600 ms. Anchor raster limit raised 5,000 -> 20,000, solver candidate limit 10,000 -> 20,000; about 1,000 parts of one size per surface is the practical ceiling (sample limit 100,000), with the message "Surface too large for this part size: raise Scale or cover a smaller patch".

Overhead (overhead rule): nothing runs while the preview is off. While on: one POST_VIEW draw handler drawing three cached GPU batches (built once per plan, never per frame); one depsgraph_update_post handler that only compares each update's id with the target, the source and their meshes (no scene walk); one one-shot timer per burst of changes. The source shape (size, mask, wire) is cached per source / axis / scale and rebuilt only when those change or the source is edited. Counters (fondont_preview._stats, test_fondont_live_1209.py): 50 transforms of an unrelated object -> 0 replans scheduled, 0 plans, 0 shape builds; a Rotation change -> 1 plan, 0 shape builds.

Not checkable headless: the GPU drawing (line / point batches) and the panel layout. The user checks them in real Blender before commit.

## Gap Fill (user, 2026-12-10; held 2026-12-10) [released 0.12.26]

The user defined density as "how hard the planner works to close the gaps, trading more parts for fewer gaps". Setting Gap Fill (%, default 50, 5 per arrow). fondont_preview.gap_fraction maps it to min_gain_fraction (the share of a part's masked footprint a new placement must newly cover): 0.5 x 0.02^(Gap Fill / 100), and 0 at 100% (close every gap). 0% -> 0.5, 25% -> 0.19, 50% -> 0.071, 80% -> 0.022. Logarithmic because a straight-line mapping put every in-between layout into the last fifth of the slider (disc test: nothing changed from 0 to 80%). choose_layout now scores a layout as uncovered area + min_gain x part count (each part must pay for itself), ties by part count; at 100% it is the old rule (least uncovered area, then fewest parts).

Measured (6 x 4 m panel, 5% overlap): 1 m disc: 0-50% 35 parts / 4.8% gaps, 75% 57 / 0.5%, 90% 62 / 0%, 100% 63 / 0%. 1 m cube: 0% 20 / 24.5%, 25% and up 35 / 0%. Layouts change in steps set by the geometry. Overhead unchanged (a setting change is one more debounced replan, same as every setting).

## Round 3 (user test of the 2026-12-10 test zip; held 2026-12-10) [released 0.12.26]

User findings: detailed parts (BUILDLABLAMP) were drawn as boxes at 1x and only became usable at 1.3x; outlines could be simpler; orange ticks hard to see; collapsing the panel did not end the preview; Place Parts should be the last button; asked for more rectilinear layouts; variable scaling of placed parts wanted later; the name is Fondant. BBE / BB+Charon round trip with a grouped source passed in game.

- Outline level of detail: _wire_levels builds, once per source / axis / scale, low-poly copies of the part by vertex clustering (vertices snapped to an n x n x n grid over the part, n in 2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 24, 32; merged per cell at the cell's mean; edges kept between different cells) plus the part's own edges as the finest level. _geometry draws, for every part, the finest level with at most min(160, 200,000 / (2 x parts)) edges. The box is only the fallback for a source with no edges. Two rejected tries, both checked on a plotted lamp-like part: keeping only the sharpest edges (the smooth dome vanished) and mixing sharp edges with an even spread of smooth ones (scattered fragments, noisier than before).
- Gaps as faces: _gap_cells draws each uncovered sample as a quad the size of its sample cell (Coverage.cell, along Coverage.tangent, the layout direction plan_panel now returns), lifted 0.6% of the part size, orange at 55% opacity, up to 20,000 cells (40,000 triangles) in one batch built once per plan. Cost: a few ms of numpy per plan; drawing one cached batch; about 1-2 MB at the cap. The ticks and dots are gone.
- Panel collapse: the POST_VIEW draw checks core.is_open(KEY) each frame; when false it registers a one-shot timer that runs clear_report (handlers are not removed from inside a draw). Hiding the whole sidebar does not end it (headers stop drawing, so the open state does not change).
- Arrangement (plan_panel arrangement=): GRID = candidates are the grid only; ROWS (default) = the grid plus candidates at a third of a part along each grid row with the grid's row spacing, so rows stay straight; FREE = the old staggered candidates (a third of a part both ways).
- Buttons: Clear Preview, then Place Parts (last). Panel title and collection Fondant; error texts no longer name the tool.
- Measured: 1 m disc on 6 x 4 m, Rows: Gap Fill 0% 33 / 7.8%, 25% 35 / 4.8%, 50% 45 / 1.8%, 75% 53 / 0.7%, 90% 56 / 0.2%, 100% 58 / 0%. Replans with a 4,032-edge source: 10 x 10 m 159 ms (203 parts), 20 x 20 m about 530 ms (809 parts, 194,160 line points). Overhead otherwise unchanged.
- Later (user): variable scaling of placed parts (after D2, see Next phase). Not started: choosing among several part sizes turns the one-size cover into a multi-size one (more candidates per spot, a cost per size); worth a design note before building.

## History moved from status.md (2026-12-10)
Moved verbatim from status.md UNRELEASED (rev 85) on 2026-12-10; old md5s and module names are as they were at the time.

- **Held: Fondant (new tool, 2026-12-09, task "Fondont reconcile 2026-12-09").** Built in another workspace straight into the live add-on folder (against HOLD AND COMMIT); reconciled 2026-12-09: the live D:\NMS_DEV\ziggys_kitchen is back to the released 0.12.25 __init__.py (d5db7c12), fondont*.py taken out of it (working copy Claude outputs\work_fondont_2026-12-09\, originals in its moved_from_live\), stale fondont .pyc moved to Claude outputs\_to_delete\fondont_live_pyc_2026-12-09\. Held (hold.py): __init__.py 1387194c (base d5db7c12), core.py 259a13ef (base ccf9d7cc: core.TOOLTIPS entry for fondont), fondont.py f2e2de8b (round 3, task "Fondant round 3 2026-12-10"; was 4ef0c2c7) (Gap Fill, task "Fondont gap fill 2026-12-10"; was e53d5d1e, before that d33ed768) (new: sample-based coverage solver), fondont_surface.py 9f86e131 (round 3, task "Fondant round 3 2026-12-10"; was 791dffc7) (feedback round, task "Fondont feedback 2026-12-09"; was f7bdcc2f) (new: panel projection / sampling, plan_mesh), fondont_preview.py 9b16d0c7 (round 3, task "Fondant round 3 2026-12-10"; was 03ff0f27) (Gap Fill, task "Fondont gap fill 2026-12-10"; was 45f9a6b7, before that 2c84bca8) (new: panel, preview overlay, Place Parts; its transient app handlers marked @persistent). Fondant is last in the default tool order (after Cooking Twine). Tests (Python 3.13.18 / bpy 5.3.1, ZK_ADDON = the working copy): run_all.py 800 tests, 0 failures, 1 known error (test_cleaver_1124 test_preferences_survive_updates), 26 skipped. Test changes in zk_tests: test_fondont_blender.py made a unittest using ZK_ADDON (b6b65c79); fondont_bench.py honors ZK_ADDON; four order / panel-count tests now expect fondont last and 13 panels (test_sous_chefs_1201 f6f3e9ac, test_cooking_twine_1202 38efe26a, test_model_monkey_zk_1125 3deddae0, test_ui_round_1130 ed9e8389); run_changed.py maps fondont*.py to test_fondont_*. Release dry run passed. **Blocking before commit (user, 2026-12-09):** look at the live preview in real Blender (round 3: low-poly outlines, orange gap faces); the BBE export with a real combined group PASSED (user, 2026-12-10). **User test of the held build (2026-12-09, "0.12.25-Fondont Test"):** preview rectangles gave no clue whether Outward was right and were rectangles for non-rectangular parts; the preview reset on every change; no orange gap mark ever appeared; scaling and density options wanted; rotation other than 0 raised the part count in some cases (overlap not excessive); BBE export with a group still pending. **Feedback round held 2026-12-09 (task "Fondont feedback 2026-12-09", working copy Claude outputs\work_fondont_fb_2026-12-09\):** coverage uses the part's real footprint shape (a 48x48 mask from the source's triangles projected along Outward), so gaps are found and drawn (orange dots plus ticks 12% of the part size; before, the bounding rectangle counted as covered, so gaps were never found); the preview draws every part as a 3D wireframe of the source (sources with more than 1,500 edges show only sharp / open edges, or an even share of edges for smooth parts; boxes past 400,000 line points, the panel says so); the preview is live (a change to any setting, or an edit to the target or source, replans after 0.25 s; Clear Preview, Place Parts, switching tools or opening a file ends it; undo replans; errors show in the panel and keep it live); the layout grid turns with Rotation (6 x 4.3 m panel, 1.15 x 0.85 tile: 90 degrees now 32 parts, was 64; 30 degrees 40, was 59; 15-45 degrees still a few more parts than 0 because turned tiles cannot follow a straight edge, and those gaps are now shown); new uniform Scale (0.05-20, default 1) reaches the placed parts; placements that would newly cover under 10% of a part are skipped and left as reported gaps. Coverage test rewritten with numpy (bench greedy 230 ms -> 28 ms, same results). Density = Gap Fill (user, 2026-12-10: "how hard the planner works to close the gaps, trading more parts for fewer gaps"), held 2026-12-10: a Gap Fill % setting (default 50%) sets how much new area a placement must cover to be made (logarithmic: 0% half a part, 50% 7%, 80% 2.2%, 100% everything) and the grid-or-greedy choice charges each part that much area. 1 m disc on 6 x 4 m: 0-50% 35 parts / 4.8% gaps, 75% 57 / 0.5%, 90% 62 / 0%; 1 m cube: 0% 20 / 24.5%, 25% and up 35 / 0%. Steps follow the geometry, so a slider move can change nothing until the next layout pays off. Tests: test_fondont_live_1209.py now 10 tests (ac356c23); run_changed.py on the Fondant modules 24 tests, 0 failures. **Test zip for the user's BBE group export test (2026-12-10):** Claude outputs\test_builds\ziggys_kitchen-0.12.25-fondont-test-2026-12-10.zip (36 files = 0.12.25's 33 + the three Fondant modules, 23,931,571 bytes, md5 c4756b7ce3e191f4c476751418e0bdac; the live add-on plus every held file; version still reads 0.12.25 public beta, not a release). Install smoke on the exact zip (Python 3.13.18 / bpy 5.3.1): register / unregister twice, handler counts unchanged; Fondant tests 24, 0 failures. Tests (Python 3.13.18 / bpy 5.3.1): run_changed.py on the three modules 23 tests, 0 failures; new zk_tests\test_fondont_live_1209.py (9 tests, 5e7832d3); test_fondont_blender.py updated for the live preview (d383bf15). Release dry run passed. Not checkable headless: the GPU drawing itself and the panel. **User test of the 2026-12-10 test zip (user, 2026-12-10):** BBE / BB+Charon round trip PASSED: a grouped object placed by Fondant in a BB+Charon file saved, pushed and looked right in game; the file opened in BBE with groups intact; a new Fondant layout made in BBE (works the same) saved, pushed and checked in game; reopened under BB+Charon with no issues (the BBE export blocking item is cleared). Findings: outlines were still boxes for detailed parts at 1x (BUILDLABLAMP; usable only from 1.3x, the old 400,000-point cutoff) and could be simpler; orange ticks very hard to see (asked what orange faces would cost); clearing Source hides the preview while it stays on (as designed); collapsing the panel did not end the preview; Place Parts should be the last button; asked whether greedy can be forced into more rectilinear layouts; variable scaling of placed parts wanted eventually (to cut part use and raise coverage); the name is spelled Fondant (docs, checklist and outline fixed 2026-12-10 by a docs pass; code identifiers keep fondont). **Round 3 held 2026-12-10 (task "Fondant round 3 2026-12-10", working copy Claude outputs\work_fondont_fb_2026-12-09\r3_fondant\):** outlines are low-poly copies of the part (vertex clustering at 2 to 32 cells per side, computed once per source; the finest level within 160 edges per part and 200,000 line points in all is drawn; never boxes; 10 x 10 m with a 4,032-edge source: 203 parts, 48,720 points); gaps are orange faces (one quad per uncovered sample cell, up to 20,000 cells, one cached triangle batch, about 1-2 MB at most; no measurable cost: built with numpy once per plan, drawn as one batch); collapsing the panel ends the preview (the draw handler checks core.is_open, a small dict scan per frame, and ends it from a timer); new Arrangement setting: Grid (even grid only), Rows (default: rows stay on the grid's rows, parts slide along them), Free (old staggered greedy); Clear Preview now above Place Parts; panel title and collection named Fondant, messages reworded without the old spelling. With Rows, Gap Fill steps more smoothly (1 m disc on 6 x 4 m: 0% 33 parts / 7.8% gaps, 25% 35 / 4.8%, 50% 45 / 1.8%, 75% 53 / 0.7%, 90% 56 / 0.2%, 100% 58 / 0% (Free needed 63)). Replan 10 x 10 m 159 ms, 20 x 20 m about 530 ms (809 parts). Tests: new zk_tests\test_fondont_round3_1210.py (7 tests, a8afbaa3); test_fondont_live_1209.py b8e3235b and test_fondont_blender.py 149938a8 updated (collection name Fondant, gap faces); run_changed.py on the three modules 31 tests, 0 failures; release dry run passed. **Test zip 2026-12-10b:** Claude outputs\test_builds\ziggys_kitchen-0.12.25-fondant-test-2026-12-10b.zip (36 files, 23,932,794 bytes, md5 19a91123945369745e637f077eb8ff8f; live add-on plus every held file; title bar still 0.12.25 public beta); install smoke on the exact zip passed, Fondant tests 31, 0 failures. Open: the user's look at round 3; code identifiers still spelled fondont (asked the user whether to rename them before release).

## Identifier rename (user, 2026-12-10; held 2026-12-10) [released 0.12.26]
The user asked to rename the code identifiers from the old spelling to fondant. Modules are now fondant.py, fondant_surface.py and fondant_preview.py. Operators are zk.fondant_preview, zk.fondant_clear and zk.fondant_commit; the property group is ZK_PG_fondant; the setting is scene.ziggys_kitchen.fondant; the core.TOOLTIPS key and the tool KEY are "fondant". Fondant settings saved in the user's older test .blend files under the old name reset to defaults.
- Tests renamed: zk_tests\test_fondant_blender.py (md5 5d73a15b), test_fondant_live_1209.py (c13638b5), test_fondant_round3_1210.py (504ae738; its spelling check now looks for the old spelling in all five held modules), fondant_bench.py (ee78c8c7). run_changed.py (9d46490d) maps fondant*.py to test_fondant_*. Order tests updated: test_model_monkey_zk_1125.py (7032afb9), test_sous_chefs_1201.py (1fe1d792), test_cooking_twine_1202.py (7bcd0b31). Old test files moved to Claude outputs\_to_delete\fondont_rename_2026-12-10\zk_tests\.
- Held set (HELD.md, task "Fondant rename 2026-12-10"): __init__.py 651e503f (base held 1387194c, released base d5db7c12), core.py 878e3b58 (base held 259a13ef, released base ccf9d7cc), fondant.py f2e2de8b, fondant_surface.py ec19f311, fondant_preview.py f04e4a31 (last three new files). The 11 old held.json entries for the old-spelling files were dropped with zklib's load_held / save_held (hold.py has no way to drop a file); the old held copies moved to Claude outputs\_to_delete\fondont_rename_2026-12-10\unreleased\. Release dry run passed (zip would hold 33 + 3 new files).
- Tests (Python 3.13.18 / bpy 5.3.1): full suite (run_changed.py on __init__.py / core.py) 817 tests, 0 failures, 1 known error (test_cleaver_1124 test_preferences_survive_updates), 26 skipped.
- Test zip 2026-12-10c (behaves the same as 10b): Claude outputs\test_builds\ziggys_kitchen-0.12.25-fondant-test-2026-12-10c.zip, 36 files, 23,932,793 bytes, md5 07f1e639c6bcd964c48bf24025fd9c31; install smoke on the exact zip passed (register / unregister twice, handler counts unchanged); Fondant tests 31, 0 failures. Older test zips 2026-12-10 and 10b are superseded.
- Working copies: Claude outputs\work_fondont_fb_2026-12-09\ (r2_gapfill, r3_fondant, r4_rename = current), kept until Fondant is released.

## Round 4 (user test of the 2026-12-10b/c test zips; held 2026-12-10) [released 0.12.26]
User feedback on test build 2 (zips 10b / 10c), 2026-12-10, and what was built. Held 2026-12-10 22:33 with hold.py (task "Fondant round 4 2026-12-10"); not released then (released in 0.12.26 the same day, see the end of this section).

1. Outlines: "may still be too simple, improve triangle count by 25%". fondant_preview.PART_EDGES 160 -> 200 edges per part, WIRE_POINTS 200,000 -> 250,000 line points in all. Overhead: up to 25% more line points in the one cached line batch (drawn once per frame as one batch); nothing new runs in the background.
2. Overlap: "increase the allowable overlap, but that may be changed with UV unwrapping". Overlap max 35% -> 50% (default still 5%). Revisit with D2.
3. Enclosed gaps: "any gaps surrounded by parts should be filled in regardless of the rules". Built as: a gap with target surface on every side (4-neighborhood on the sample raster; a gap touching the target's edge or a hole in the target does not count) gets one more part when ONE position of the layout's even grid closes at least 90% of it, whatever Gap Fill says. Gaps touching the edge still follow Gap Fill. New fondant_surface.fill_enclosed + _enclosed; fondant.choose_layout(finish=...) applies it to both the greedy layout and the grid baseline before comparing them, so the added parts count in the choice. Coverage.filled / Preview.filled count those parts; the panel shows "N of them close gaps enclosed by parts" under the placement count.
   - Rejected version (a): fill every enclosed gap with a part centered on it. It nearly doubled part counts for round parts, because almost every gap between round parts is enclosed (1 m disc on 10 x 10 m, Grid, overlap 5%: 121 -> 221 parts), and Gap Fill 0% then gave MORE parts than 50% (20 x 20 m Free: 1,018 vs 860).
   - Rejected version (b): use all Arrangement positions (Rows / Free sliding positions). These also closed the small gaps: Rows at Gap Fill 50% 197 -> 273 parts, more than Gap Fill 100% (243).
   - A size threshold cannot separate the two cases: gaps between round parts are about 15% of a part and the user's screenshot hole was under 19%. The distinguishing fact is that the user's hole sat where a grid part was missing, hence the even-grid rule.
   - Results (1 m part, planner with no fill -> with fill, parts / uncovered): disc on 10 x 10 m, overlap 5%: Grid 121 / 11.88% -> 121 / 11.88% (unchanged), Rows at Gap Fill 50% 197 / 1.39% -> 223 / 1.04%, Free at 50% 212 / 0.36% -> 216 / 0.28%, Gap Fill 100% Rows 243 / 0%. Square on 6 x 4 m, overlap 35%, Gap Fill 25% (the user's screenshot settings): Grid 35 / 7.00% -> 55 / 5.00%, Rows 33 / 6.67% -> 46 / 5.33%; disc, same settings: Grid 37 / 6.75% -> 57 / 4.75%. Triangle: unchanged (no single grid spot closes its gaps). The live test's Gap Fill series (disc, Rows) is monotone again.
   - Replan time, 20 x 20 m, 1 m disc: Grid about 0.37-0.47 s, Rows 0.46-0.67 s, Free 0.6-0.8 s (round 3: about 0.53 s). Only grid positions within a part's reach of an enclosed gap are tested.
   - The user's real case (B_DECO_V_0, Grid, Overlap 35%, Gap Fill 25%, SurfPatch.001; one interior hole left, 53 parts, 0.7% uncovered) could not be reproduced headless (no part mesh): checklist item "Fondant test build 3".
   - Why that hole was left (answered in the chat): Gap Fill 25% means a new part must newly cover at least about 19% of its own area (gap_fraction: 0% -> 50%, 25% -> about 19%, 40% -> about 10%, 50% default -> about 7%, 100% -> 0).
4. PARKED (tools_and_parked.md, Fondant): "need to be able to choose / change which side of the mesh things get built on" (user: can be held for later). Today the side comes from the target's averaged face normal. Not started.

Held set (HELD.md): __init__.py 651e503f (released base d5db7c12), core.py 878e3b58 (released base ccf9d7cc), fondant.py 13192330 (was f2e2de8b), fondant_surface.py 44abe1ee (was ec19f311), fondant_preview.py d71b0dbf (was f04e4a31), cooking_twine.py 73d80f82 (NEW in the held set; released base 0.12.25 d5e82f6b). A commit therefore releases the Cooking Twine wheel fix (design_cooking_twine.md "Modifier wheel zoom") together with Fondant.
- Tests (zk_tests): NEW test_fondant_round4_1210.py md5 1ccc0eb5 (10 tests: outline caps, Overlap max, enclosed-gap fill, round-part gaps not filled, never more parts than Gap Fill 100%, _enclosed edge rule, zoom_delta direction, view3d.zoom arguments, no-window zoom returns False); test_twine_round_1209.py 0f7ff230 (Wheel test now expects Ctrl / Shift / Alt + wheel to zoom, RUNNING_MODAL); test_twine_scale_1209.py 3e2161d0 (Roll Pipe: same; test renamed test_a_modifier_zooms_and_the_sidebar_passes_the_wheel_through); run_changed.py 01591206 (cooking_twine.py also runs test_fondant_round4_1210).
- Results (Python 3.13.18 / bpy 5.3.1): run_changed.py on fondant.py, fondant_surface.py, fondant_preview.py, cooking_twine.py: 22 test files, 353 tests, 0 failures, 0 errors, 2 skipped, on the working copy and on the exact zip. Release dry run passed (6 held files; its "Zip will hold 33 files" is the known undercount, the new modules make 36). The full run_all.py was not run this round (targeted rule).
- Test zip 2026-12-10d: Claude outputs\test_builds\ziggys_kitchen-0.12.25-fondant-test-2026-12-10d.zip, 36 files, 23,935,045 bytes, md5 37d905cc8f4adba1be12c30485286864 (the live add-on plus every held file; the title bar still reads 0.12.25 public beta; not a release). Install smoke on the exact zip: register / unregister twice, handler counts unchanged, VERSION "0.12.25 public beta". Zip 10c (md5 07f1e639...) is superseded.
- Working copy (scratch, delete after Fondant is released): Claude outputs\work_fondant_r4_2026-12-10\ (ziggys_kitchen, incoming_a, r4_bundle_a.tgz, r4_bb.tgz, pycache_copy). For testing: test_fondant_blender.py needs <NMS_DEV>/nms-base-builder/src/addons staged into the container, else it errors and the rest of the run cascades with "already registered".

Released: 0.12.26 (2026-12-10 19:18 America/Chicago); the held set above went out as listed (zip md5 01288d87, 36 files). Tests on the exact zip: full suite 827 tests, 0 failures, 1 known error (test_preferences_survive_updates), 26 skipped.
User's answers on test build 3 (2026-12-10; all 8 checklist boxes ticked, which means looked at): (1) B_DECO_V_0 case (Grid, Overlap 35%, Gap Fill 25%): the middle hole gets a part: YES. (2) Zoom direction in Draw Chain / Roll Pipe: YES. (3) Zoom to Mouse Position with modifier + wheel: NOT CHECKED (carried to the 0.12.26 section of the checklist). (4) Outline detail: OK for now; the user wants to revisit it later (parked in tools_and_parked.md section 2). The BBE / BB+Charon round trip passed earlier (2026-12-10).

## Next phase (user, 2026-12-10) [D2-2 built and held 2026-12-10]
Order: A (release Fondant) = DONE, released in 0.12.26 on 2026-12-10 -> D2 -> C. B (fill enclosed holes) was built in round 4 (above). D1 (split the target into near-flat patches) is superseded by D2: UV islands are the patches.
- Today's limit (fondant_surface.plan_panel): every target face must be within about 37 degrees (0.65 rad) of the averaged normal ("The target must be one gently curved panel..."); the target is flattened onto ONE plane and the layout grid is laid out there (spacing stretches with slope); a part only counts surface within about 20 degrees (0.35 rad) of its own normal and within 8% of its size off its plane.
- D2 = UV-based planning (the user chose D2: cylinders, tubes and bent hulls; domes are possible but cannot come out clean). The planner takes each triangle's 2D coordinates from the target's UV map instead of the single plane; each UV island is scaled back to meters (3D area vs UV area); each part's facing and row direction come from the surface at its spot; on a closed loop (a tube) Grid / Rows space the parts so a whole number fits round (overlap varies slightly); coverage is judged in UV space, with a separate report of how many parts float / sink and by how much; the worst stretch is shown for domes; seams between islands are planned separately.
- Physical limit to state in the panel and docs: a flat part sticks out from a curve by width^2 / (8 x radius). With the 8% tolerance, parts wider than about 0.64 x radius count as floating (a 2 m radius tube: up to about 1.3 m wide).
- User decisions: (1) use the target's existing UV map and warn when it has none (Fondant does not unwrap; whether Blender's unwrap can run without edit-mode context is unchecked). (2) Rows follow the UV direction by default and Rotation turns them from there ("Yes. Let's see how that works out.").
- Steps: D2-1 design note + headless prototype on a cylinder, a bent hull panel and a hemisphere (part count, gap %, worst float / sink, replan time vs today) = go / no-go; D2-2 build; D2-3 the user's checklist pass, then release. D2-1 DONE 2026-12-10: GO (next section).
- C = variable scaling after D2: fixed size steps, at most 3, largest first, uniform only. Speed risk: multi-size sampling is sized for the smallest part (0.5x = about 4x samples). Open questions to the user: is the goal fewer parts or better coverage? Are mixed sizes of decorative parts acceptable?
- Still parked: keeping hand edits on re-run; random rotation / size variation; choosing which side of the surface parts are built on (round 4, item 4).
- Parked (user, 2026-12-10): revisit the outline detail later (build 3: OK for now); today up to 200 edges per part and 250,000 line points in all (PART_EDGES / WIRE_POINTS in fondant_preview.py).

## D2-1 prototype: UV-based planning (2026-12-10) - GO
Headless prototype, not add-on code: Claude outputs\work_fondant_d2_2026-12-10\fondant_uv_proto.py (plan_uv, numpy only; run `python fondant_uv_proto.py <ziggys_kitchen folder>`; it imports fondant.py / fondant_surface.py through a stub package, so no bpy) and edge_cases.py. Results: results_run2.txt (shapes vs today) and results_edge.txt (edge cases, speed). Device Python 3.10 / numpy 2.2.6. Settings unless stated: Overlap 5%, Gap Fill 50% (gap_fraction 0.071), Rotation 0.

How plan_uv works:
- Per triangle: the 3D directions of the UV axes (dP/du, dP/dv) from the triangle's UVs. UV islands = triangles joined across edges whose two UV corners match. Each island gets its own meters-per-UV-unit along U and along V (area-weighted median of |dP/du| and |dP/dv|), so a stretched cylinder-project UV (1 x 1 square on a 12.6 x 4 m tube) plans the same as a proportional unwrap.
- Closed loop (tube): an edge that appears twice in one island with both ends shifted by the same UV offset is a seam; one consistent axis-aligned offset = a loop with that period. An edge where only one end shifts is a pinch (the pole of a lat-long sphere) and is ignored. The grid spacing round the loop is fitted so a whole number of parts goes round; coverage wraps across the seam.
- Samples: a raster in the island's meter-UV space (cell = part size / 10, as today), each sample carrying its true 3D area, 3D position and face normal. Anchors: the Arrangement's lattices in the island's meter-UV space turned by Rotation, spacing fitted to the island's span exactly as plan_panel does. Each part faces the interpolated vertex normal at its spot; its row direction is the UV U direction (turned by Rotation) carried into 3D.
- Coverage is judged in UV space (no 20 degree / 8% depth limit as today); greedy + grid baseline choice and Gap Fill as today. Separate report: worst float (part edge above the surface), worst sink (surface above the part), parts beyond today's 8% tolerance, worst / 95th-percentile UV stretch, and a 3D cross-check (what each part really covers looking along its normal: 3D gap % and mean layers).
- Not in the prototype (port in D2-2): round 4's enclosed-gap fill (its sample raster maps onto UV cells; neighbors must wrap on a loop), gap-cell drawing (sample 3D positions are available), live preview.

Results (parts / gap %; "refused" = today's plan_panel refuses the target as not one gently curved panel):
- Same as today where today works: bent panel R5 m, 60 degree arc: 1 m square Grid 42 / 0% (today 42 / 0%), 2 m square Grid 12 / 0% (today 12). Doubly curved hull 8 x 6 m, planar UV: 1 m square Grid 63 / 0% (today 63), 2 m Grid 20 / 0% (today 20), 1 m disc Grid 63 / 9.4% (today 63 / 10.3%). Free differs slightly because the UV planner has no normal / depth limit (bent panel, 1 m disc Free: 60 / 1.8% vs today 82 / 0%; hull 1 m disc Free 100 / 1.4% vs 135 / 0.6%).
- Targets today refuses: tube R2 x 4 m (loop 12.56 m detected): 1 m square Grid 70 / 0%, worst float 0.064 m, 0 parts beyond tolerance; 2 m square Grid 21 / 0%, float 0.243 m, all 21 beyond tolerance (physics: 2 m > 0.64 x R). Cylinder-project UV gives the same results as a proportional unwrap. Tube R1: 1 m square floats 0.125 m on every part (as width^2 / 8R predicts). Bent panel R4, 120 degree arc: 1 m square Grid 63 / 0%, float 0.032 m. Dome R3, azimuthal (polar) UV: 1 m square Grid 80 / 1.6% (3D 0.9%), 1.37 layers, stretch max 1.49. Dome R3, lat-long UV: 1 m square Grid 90 / 0% (3D 0.7%) but 1.63 layers (parts pile up near the pole), stretch max 6.63 / p95 3.35: domes are not clean, as expected; the stretch figure is the warning to show.
- Edge cases: a tube unwrapped as 2 UV islands: 70 parts, 0% gap, 1.39 layers (seams planned separately, fine here). Rotation 90 on a tube: same as 0 (loop fit kept). Rotation 45 on a tube: loop fit lost (3.0% gap) and every part floats about twice as much (its diagonal lies across the curve). Rows: same as Grid on the tube. No UV map: error "The target has no UV map: unwrap it first".
- Sphere limit (new): on a dome a square's DIAGONAL lies across the curve, so the float limit is about w <= 0.32 x R for squares (R3 dome: 1 m squares just exceed it: 22-23 parts beyond tolerance). Cylinder limit unchanged: w <= 0.64 x R.
- Speed (12,800 triangles): tube R4 x 10 m, 1 m square: Grid 0.61 s, Free 0.82 s. Flat 20 x 20 m sheet: UV Grid 0.63 s vs today 0.34 s; Free 0.95 s vs 0.56 s (same 484 parts both). Profile: 60% the per-triangle sampling loop, 24% UV-island analysis, 12% the diagnostic 3D cross-check. In D2-2: cache the island analysis and samples per target mesh (only Overlap / Rotation / Arrangement / Gap Fill changes then replan anchors and hits), vectorize the sampling, keep the 3D cross-check out of the live replan; expected replan time at or below today's.

Finding beyond D2 (today's planner does the same): Grid fits a whole number of parts across each span, rounding UP, so a small Overlap can tip a span over the next whole part. Tube R2 x 4 m, 1 m square: Overlap 0% = 52 parts (13 x 4), Overlap 5% = 70 parts (14 x 5), +35%. Possible change: treat Overlap as a target and use the nearest whole count that keeps overlap at or above 0 (13 round = 3.4% overlap). Not changed; question for the user.

Decision: GO for D2-2. Questions for the user before building:
1. Target with no UV map: refuse with the warning, or fall back to today's single-plane planner with a warning (keeps today's behavior on gently curved panels)?
2. Planner choice: always plan from the UV map when there is one, or a radio choice (UV map / Flat panel) defaulting to UV? A junk or stretched UV map would plan badly; the stretch figure would warn.
3. Parts beyond the float / sink tolerance: report only (count + worst in the heads-up / panel), or also draw them in a warning color in the preview?
4. Overlap rounding (above): keep rounding up, or nearest whole count with overlap at or above 0?

## D2-1 decisions (user, 2026-12-10 20:13 America/Chicago) [built in D2-2, held]
Answers to the four questions above, with how D2-2 reads them:
1. (Reversed 2026-12-11, see D2 round 2: a temporary Smart UV Project unwrap is used instead.) No UV map: fall back to today's flat-panel planner (plan_panel) with a warning ("No UV map: planned as one flat panel"). If plan_panel also refuses, its error shows as today.
2. Planner choice: keep a choice, default UV map. A "Plan from" radio pair (UV Map / Flat Panel) in the Fondant panel; a .blend saved before D2 gets UV Map too (no migration needed unless the default is stored).
3. Float / sink: parts beyond the tolerance (8% of the part's smaller side) are drawn in a warning color in the preview, and the report expands on "Float or Sink" (user's words). Reading used for D2-2, to confirm at the D2-3 checklist pass: two colors, one for floating parts (the part's edges stand off the surface: a convex curve too tight for the part) and one for sinking parts (the surface pokes up through the part: a concave curve); the report says how many parts do each, by how much at worst, why, and a suggested part size that would sit within tolerance (float grows with width squared and the tolerance with width, so about width x tolerance / worst).
4. Overlap rounding: nearest whole count. Per span (and round a closed loop) the part count is round(span / (size x (1 - Overlap))), but never fewer than ceil(span / size), so parts still meet (overlap never below 0). Applies to both planners, so flat-panel results change too (tube R2 x 4 m, 1 m squares at Overlap 5%: 70 -> 52 parts). Existing tests that assert part counts may need new numbers; record each change.

## D2-2 build (held 2026-12-10) [released 0.12.27]
Task "Fondant D2-2 2026-12-10" (handoff claude/handoff_fondant_d2_2.md). The add-on stays 0.12.26 public beta; nothing is released. Held with hold.py 2026-12-11 03:18 UTC (2026-12-10 21:18 America/Chicago).

Held set (HELD.md; no other task holds anything): fondant_uv.py c32b5027 (NEW module), fondant.py a4fadfdb (base 0.12.26 13192330), fondant_surface.py 15129d9e (base 44abe1ee), fondant_preview.py 0bc3ea97 (base d71b0dbf).

What was built:
1. fondant_uv.py: port of the D2-1 prototype's plan_uv. Vectorized: the lattice of all triangles at once; island analysis by sorting edges and numpy component labeling; hit tests through a dense sample raster per island (each part tests only the raster cells within its reach; wraps across a closed loop's seam). Cache: the mesh analysis is keyed by a blake2b hash of world vertices, triangles and UVs; the samples by the cell size (part size / 10); one entry each; dropped with the preview (clear_report). So Overlap / Rotation / Arrangement / Gap Fill changes replan only anchors, hits and the solve. Port check: identical part counts, gap % and worst float to the prototype on all 144 cases (8 shapes x 1 m square / 1 m disc / 2 m square x Grid / Rows / Free x Rotation 0 / 90), with the old rounding and no enclosed fill.
2. Round 4's enclosed-gap fill ported to UV sample cells (fondant_uv._fill_enclosed / _enclosed): even-grid positions only, a position must close at least 90% of the gap, 2 rounds; on a closed loop the neighbor across the seam wraps.
3. "Plan from": radio pair UV Map (default) / Flat Panel, shown under Target. UV Map on a target with no UV map falls back to the flat-panel planner with the warning "No UV map: planned as one flat panel". Flat Panel on a tube gives today's error ("The target must be one gently curved panel..."). RNA default UV, so older .blend files get UV Map with no migration.
4. Overlap whole count in BOTH planners: fondant.whole_count(span, size, overlap) = max(1, ceil(span / size), nearest whole number to span / (size x (1 - overlap))). Found during the build: plan_panel measured spans on its projected plane, so on a curved panel parts no longer met (bent panel R5 m 60 degrees, 1 m square, Grid: 42 parts / 0% gap became 30 / 4.4%); plan_panel now measures each span along the surface (the longest sample row / column, each cell stretched by the slope, never less than the projected span): 36 / 0%, the same as the UV planner.
5. Float / sink (decision 3): per part, worst float and sink measured at the part's own outline (each sample in the outer fifth of the part has its offset carried out to the outline in its direction, growing with distance squared, factor at most 1.56; the outline of a part with a footprint mask comes from the mask). Found during the build: measured at sample centers, an R1.4 m tube with 1 m cubes came out with alternate columns pink and teal (sample alignment decided); now all 27 parts float alike (0.093 to 0.102 m; true edge offset 0.092 m). Tolerance 8% of the part's smaller side. Colors: teal = within tolerance (0.20, 0.82, 0.75), pink = floats (1.0, 0.30, 0.90), red = sinks (1.0, 0.12, 0.12); orange gap cells unchanged. A part beyond tolerance both ways counts as whichever is larger. Panel report (the panel only, as the rest of Fondant's report; nothing heads-up), under the uncovered line:
   - "N parts float (pink): edges up to X m off the surface" + "Why: the curve is too tight for the part (convex)"
   - "N parts sink (red): surface up to X m through the part" + "Why: the surface curves up into the part (concave)"
   - "Scale S or less keeps parts within T m" (S = Scale x tolerance / worst; the offset grows with width squared, the tolerance with width)
   - "UV map: N island(s), M closed loop(s)"
6. Warnings (panel, error icon, above the counts): "UV map stretched (up to Nx): parts bunch up where the UV map is stretched" (95th-percentile stretch above 1.3 or worst above 2); "Rotation is not 0 or 90 on a closed loop: spacing round the loop can't be even"; "N UV island(s) have seams that don't form a clean loop". Physical limits for the docs: tubes, part width up to about 0.64 x radius; domes (squares), about 0.32 x radius.
7. Gap cells on a UV target are drawn with the cell's own U / V edges on the surface (they follow a tube).
8. Overhead: no new handler, timer or key map (a test asserts the handler counts are as before D2); the existing draw handler draws up to 3 cached line batches instead of 1 (built once per plan). Replan times (container, whole fondant_preview._build in Blender, 20 x 20 m grid of 13,122 triangles, 1 m cube; first plan / replan after an Overlap change): UV Map Grid 0.09 / 0.04 s, Rows 0.14 / 0.08 s, Free 0.23 / 0.20 s; Flat Panel Grid 0.51 / 0.50 s, Rows 0.67 / 0.66 s, Free 0.85 / 0.77 s. Planner only (numpy, the D2-1 20 x 20 m sheet, 12,800 triangles): UV cold 0.06 / 0.10 / 0.22 s, cached 0.02 / 0.07 / 0.16 s; plan_panel 0.50 / 0.59 / 0.72 s (D2-1 measured plan_panel at 0.34 / 0.56 s on the device: the container is slower). Tube R4 x 10 m, 12,800 triangles, cached: 0.02 / 0.05 / 0.12 s.
9. Part counts changed by the whole-count rule: tube R2 x 4 m, 1 m square, Overlap 5%: 70 -> 52. Flat 6 x 4 m, 1 m square, Grid: 35 -> 24. Bent panel R5 60 degrees, Grid: 1 m 42 -> 36, 2 m 12 -> 9 (both planners agree). Hull 8 x 6 m: 63 and 20 unchanged (both planners agree). 20 x 20 m, 1 m square: 484 -> 441. 1 x 0.5 m part on 6 x 4 m, Rotation 0 / 90: 63 / 65 -> 48 / 52.
10. OPEN QUESTION for the user at D2-3 (not changed): round parts do worse under the whole-count rule. 1 m disc on 6 x 4 m at Overlap 5%: Grid 35 parts / 4.75% gap -> 24 / 20%; Rows 46 / 1.5% -> 52 / 3.3%; Free 35 / 4.75% -> 56 / 0%. Discs end up exactly touching (6 / 0.95 = 6.3 rounds to 6) and their corner gaps are then filled with extra parts. Possible remedy, not built: keep rounding up for parts whose footprint does not fill its rectangle (mask fill below about 0.95), or make Overlap a minimum for them.

Tests (written directly to D:\NMS_DEV\zk_tests): NEW test_fondant_uv_1210.py 17c63c62 (26 tests: 19 numpy-only planner tests + 7 Blender tests). Changed: test_fondant_live_1209.py 320b7f93 (was c13638b5: the disc gap test now sets Arrangement Grid; the rotation test allows a 10% difference, 48 vs 52 parts), test_fondant_round3_1210.py f23dc8e6 (was 504ae738: gap-cells test sets Arrangement Grid), run_changed.py 37e308d3 (was 01591206: fondant_uv.py mapped to test_fondant_*).

Results (container, Python 3.13.18 / bpy 5.3.1 / lz4 4.4.5, on the EXACT test zip extracted to a folder named ziggys_kitchen, ZK_ADDON set, ZK_SOCKETS and MM_TESTDATA unset): full run_all.py 853 tests in 106 s, 0 failures, 1 known error (test_cleaver_1124 test_preferences_survive_updates), 26 skipped (0.12.26 baseline 827). run_changed.py on the four Fondant modules: 67 tests, 0 failures. Release dry run passed (4 held files; its "Zip will hold 36 files" is the known undercount; the zip has 37). Install smoke on the exact zip: register / unregister twice, VERSION "0.12.26 public beta", the three Fondant operators registered, Plan from defaults to UV Map, handler counts identical before and after. On the device (no bpy) run_changed --held cannot run these tests: test_fondant_round3 / round4 import bpy unguarded (pre-existing) and without ZK_ADDON test_fondant_uv_1210 tests the released add-on, which has no fondant_uv.py yet.

Test zip: D:\NMS_DEV\Claude outputs\test_builds\ziggys_kitchen-0.12.26-fondant-d2-test-2026-12-10.zip, 37 files, 23,947,828 bytes, md5 69d2151ffc557608483450adc9970977 (live add-on plus the four held files; title bar still reads 0.12.26 public beta; not a release).
Working copy (scratch, delete after D2 is released): D:\NMS_DEV\Claude outputs\work_fondant_d22_2026-12-10\ (bundle_a.tgz, bb.tgz, d22_files_a.tgz, incoming_a, zipsrc).

Next: D2-3 = the user's checklist pass (checklist section "Fondant D2 test build 1"), then release on "commit".

## D2 round 2 (held 2026-12-11) [released 0.12.27; superseded as the test build by D2-4]
Task "Fondant D2 round 2 2026-12-11". The add-on stays 0.12.26 public beta; nothing is released. Held with hold.py 2026-12-11 15:41 UTC (09:41 America/Chicago), on top of the held D2-2 copies.

User's pass on checklist "Fondant D2 test build 1" (2026-12-11 08:20 America/Chicago):
1. A target with no UV map fell back to Flat Panel, which refused ("The target must be one gently curved panel with consistent normals.").
2. Open tube (Blender cylinder, caps deleted, part BUILDLIGHTTABLE about 0.8 m, Grid, Gap Fill 25%): 2 parts floated at the open rims, worst 0.065 m against a tolerance of 0.064 m. Scale 0.99 as suggested removed them, but 0.95 and 0.9 left one that moved.
3. Bent hull (Viper MK1 polySurface1720.001, 43 faces, Overlap 35.29%, Rotation 90, Gap Fill 77%): could not be compared, because Flat Panel refuses it.
4. Dome: the pole caps were left open.

User decisions 2026-12-11:
- (a) REVERSES the D2-1 decision 1 and the 2026-12-10 "no unwrapping" decision ("made without full information"): when the target has no UV map and Plan from = UV Map, plan from a temporary Smart UV Project unwrap, only when necessary, with a warning / info line.
- (b) A "Fill Poles" checkbox.

Measurement behind (a) (headless, bpy 5.3.1, Fondant_D2_bends_test.blend, 1 m squares, Grid): Smart UV Project takes 10-31 ms on 2.4k-10.5k faces. Against the hand-built UV maps: S Wave 64 -> 80 parts (5 islands); Zigzag 52 -> 81 parts (12 islands; float 16 -> 0); Serpentine Tube 138 -> 164 parts (8.4% gap, loop lost); Bellows Tube 110 -> 169 (4.4% gap, loop lost); Egg Crate identical (121). So an unwrap costs parts and loops on bent shapes, but plans where the old fallback refused.

Root cause of the rim floaters (two placement artifacts, not curvature):
- Vertex normals were area-weighted. On a cylinder the rim vertices touch 2 triangles of one quad and 1 of the next, so every rim normal leaned (rim rows tilted 1.25 degrees). Normals are now weighted by corner angle (as Blender's own).
- Float / sink were extrapolated from samples near the part edge as distance squared, reading up to 14% high on R1.25 and 26% high on R2. They are now measured on the surface under the part's outline (64 directions) plus every sample under the part, pulled back to the edge where a part overhangs an open edge. Measured now: 1.00-1.05 of the exact offset.
- Evidence (Blender cylinder R1.5 x 2 m, caps deleted, 0.8 m part, Grid, Gap Fill 25%): pink parts at Scale 1.0 / 0.99 / 0.95 / 0.9 were 22 / 30 / 19 / 12 in the D2-2 build, 0 / 0 / 0 / 0 now; worst float / tolerance 0.959 / 0.950 / 0.910 / 0.855.

"Why" lines: each part records how much of its float / sink the curve causes. "Why: the curve is too tight..." and the suggested scale appear only for those; other parts get "Why: tilted on uneven surface (an edge or a crease), not the curve" and no suggested scale.

Fill Poles: checkbox "Fill Poles", default off, shown only when Plan from = UV Map. Pole vertices come from the edges _wrap_of ignores as seams. The open area round each pole is planned with plan_panel on its uncovered triangles (two retries with a smaller cap if too curved, then the warning "Fill Poles: a pole cap is too curved for flat parts: left open"). The cap parts are merged into the preview, float / sink colors, Place Parts and the uncovered %. Panel lines: "N of them fill K pole cap(s) (Fill Poles)" or "Fill Poles: no open pole caps". Reported in the panel only, like the rest of Fondant's report.

Temporary unwrap (no UV map): Smart UV Project (angle limit 66 degrees, island margin 0, scale_to_bounds False) on a copy of the evaluated mesh, in a temporary scene "ZK Fondant unwrap" (so an object the user has in Edit Mode is not unwrapped too). No window override (it crashes in 5.3); area / region cleared. The temporary scene, object and mesh are removed with batch_remove. Python operator calls push no undo step. Cached by the mesh key, so settings changes do not unwrap again. If it cannot run, the old flat-panel fallback and warning apply. Warning text: "No UV map: planned from a temporary unwrap. Add your own UV map for fewer parts and clean loops." The Flat Panel choice is unchanged.

fondant.py whole_count tolerance 1e-9 -> 1e-6: float32 UVs read a 2 m span as 2.0000001 m and gave 3 parts across; a 3 x 2 m panel got 9 parts instead of 6.

Overhead: no new handlers, timers, modals, key maps or draw handlers. Replan times (whole preview build, median of 5, container), before -> after: 1 m open cylinder first plan 6-8 -> 8-15 ms, replan after an Overlap change 3-5 -> 4-7 ms; 05_Serpentine_Tube (10,464 faces) 58 -> 65 ms, replan 33 -> 37 ms; 09_Control_S_Wave_NoUV (2,384 faces) was an error, now 36-37 ms first plan (including the unwrap), 19-20 ms replan (87 parts). The new float / sink measurement costs about +6 ms per 234 parts.

Held set: fondant_uv.py 95a8a4ee (base held c32b5027), fondant_preview.py 3960746c (base held 0bc3ea97), fondant.py b9d997d4 (base held a4fadfdb); fondant_surface.py 15129d9e (D2-2, unchanged).

Tests (zk_tests): NEW test_fondant_uv_1211.py ea3ae3dc (15 tests: TubeFloater 5, FillPoles 4, NoUVMap 6; the TubeFloater tests fail on the D2-2 build, as intended). test_fondant_uv_1210.py 3da46267 (was 17c63c62): test_no_uv_map_falls_back_with_a_warning now expects the temporary-unwrap warning, info["unwrapped"] and no UV layer left on the user's mesh. run_changed.py 6b6834fa (comment only).

Test zip: D:\NMS_DEV\Claude outputs\test_builds\ziggys_kitchen-0.12.26-fondant-d2-test-2026-12-11.zip (37 files, 23,953,325 bytes, md5 03616e9418ff5888bd2358f550ceea33; not a release; title bar still 0.12.26 public beta; same file list as the D2-2 zip). Full run_all.py on the exact zip (Python 3.13.18, bpy 5.3.1, lz4, Base Builder from work_fondant_d22_2026-12-10\bb.tgz with models\fossil_parts created): 868 tests, 0 failures, 1 known error (test_cleaver_1124 test_preferences_survive_updates), 26 skipped (D2-2 baseline 853). Without the Base Builder bundle and lz4 the suite cascades (53 errors): environment, not the build. Install smoke: extensions.package_install_files FINISHED, VERSION "0.12.26 public beta", fondant_preview / fondant_commit / fondant_clear registered, fill_poles default False, handler counts identical before and after; register / unregister twice OK.

Test file: D:\NMS_DEV\Test_Data\Fondant_D2_bends_test.blend (md5 57e8edaf) with its build script Fondant_D2_bends_test_build.py (2922bcec): 9 targets with arc-length UVs, drastic bends and alternating curve directions (01 S Wave Panel, 02 Corrugated Tight, 03 S Bend Hull, 04 Zigzag Folds, 05 Serpentine Tube, 06 Bellows Tube, 07 Saddle Hull, 08 Egg Crate, 09 Control S Wave with no UV map); each object has a zk_test_note property; no NMS part inside (append one).

Not checkable headless (for the checklist): whether the temporary scene flickers in the scene selector during an unwrap; the unwrap from a real timer while the user is in Edit Mode in the GUI.

Open: wording for the user to confirm ("Why: tilted on uneven surface (an edge or a crease), not the curve", "N of them fill K pole cap(s) (Fill Poles)", "Fill Poles: no open pole caps", the unwrap warning). Still open from D2-2: round parts under the whole-count Overlap rule ("D2-2 build" item 10).

Next: D2-3 = the user's pass on checklist "Fondant D2 test build 2", then release on "commit". Scratch: keep Claude outputs\work_fondant_d23_2026-12-11 until D2 is released.

## Held-work notes moved verbatim from status.md UNRELEASED (2026-12-11)
- **Held: Fondant D2-2 (task "Fondant D2-2 2026-12-10", 2026-12-10 21:18 America/Chicago).** fondant_uv.py c32b5027 (NEW), fondant.py a4fadfdb, fondant_surface.py 15129d9e, fondant_preview.py 0bc3ea97 (bases 13192330 / 44abe1ee / d71b0dbf as in HELD.md): UV-based planning (Plan from), float / sink colors, whole-count Overlap, UV warnings. Superseded as the test build by D2 round 2 below (D2-2 zip md5 69d2151f). Open question for the user: round parts under the whole-count Overlap rule (1 m discs on 6 x 4 m at Overlap 5%: Grid 35 -> 24 parts with a 20% gap, Free 35 -> 56). Details: design_fondant.md "D2-2 build".
- **Held: Fondant D2 round 2 (task "Fondant D2 round 2 2026-12-11", 2026-12-11 09:41 America/Chicago).** On top of the held D2-2 copies: fondant_uv.py 95a8a4ee (base held c32b5027), fondant_preview.py 3960746c (base held 0bc3ea97), fondant.py b9d997d4 (base held a4fadfdb); fondant_surface.py 15129d9e unchanged. What it is: the fixes for the user's build 1 pass: rim floaters on open tubes (angle-weighted vertex normals, float / sink measured under the part outline), "Why" lines that separate curve from edge / crease tilt, a temporary Smart UV Project unwrap when the target has no UV map (reverses the no-unwrap decision), a "Fill Poles" checkbox, whole_count tolerance 1e-6. Test zip Claude outputs\test_builds\ziggys_kitchen-0.12.26-fondant-d2-test-2026-12-11.zip (37 files, md5 03616e94; not a release; replaces the 2026-12-10 zip). Tests on the exact zip: 868, 0 failures, 1 known error (D2-2 baseline 853). To check: checklist "Fondant D2 test build 2". Details: design_fondant.md "D2 round 2".

## Next-phase notes moved verbatim from status.md Next (2026-12-11)
- Fondant (new tool; **released in 0.12.26**): cover one selected mesh surface with the fewest practical copies of one NMS part or one BB/BBE combined group; see design_fondant.md. BBE group export passed (user, 2026-12-10); the user's build-3 answers are under UNRELEASED. **Phase order (user, 2026-12-10, unchanged): A release Fondant = DONE -> D2 -> C.** B (fill enclosed holes) is built (round 4); D1 (near-flat patches) is superseded by D2. D2 = plan from the target's UV map (cylinders, tubes, bent hulls; domes not clean). Decisions: use the existing UV map and warn when there is none (no unwrapping); rows follow the UV direction, Rotation turns them; overlap may need revisiting. Steps: D2-1 design note + headless prototype on a cylinder, a bent hull panel and a hemisphere (go / no-go), D2-2 build, D2-3 checklist pass. **D2-1 DONE 2026-12-10: GO** (prototype and results in Claude outputs\work_fondant_d2_2026-12-10\: fondant_uv_proto.py, edge_cases.py, results_run2.txt, results_edge.txt; findings in design_fondant.md "D2-1 prototype"; the user answered its four questions 2026-12-10 20:13 America/Chicago: no UV map = fall back to the flat-panel planner with a warning; a "Plan from" choice, default UV map; parts beyond the float / sink tolerance in a warning color with the report spelling out float and sink; Overlap uses the nearest whole count (design_fondant.md "D2-1 decisions")). **D2-2 BUILT and HELD 2026-12-10** (handoff claude/handoff_fondant_d2_2.md done; see UNRELEASED). **User decisions 2026-12-11 (after build 1): when the target has no UV map, plan from a temporary Smart UV Project unwrap, only when necessary, with a warning (reverses the no-unwrap decision above and D2-1 decision 1); a "Fill Poles" checkbox. Built and held as D2 round 2 (see UNRELEASED).** **Next: D2-3 = the user's pass on checklist "Fondant D2 test build 2" (build 1 findings fixed in D2 round 2); then release on "commit".** Handoff: claude/handoff_fondant_d2_3.md. Open question for the user: round parts under the whole-count Overlap rule (design_fondant.md "D2-2 build"); wording to confirm in design_fondant.md "D2 round 2". C = variable scaling after D2 (ask the user: fewer parts or better coverage? mixed sizes OK?). Parked (tools_and_parked.md section 2): which side of the target parts are built on; revisit the outline detail (user, 2026-12-10). Details: design_fondant.md "Next phase".

## D2-4 (user's pass on test build 2; held 2026-12-11) [released 0.12.27]
Task "Fondant D2-4 2026-12-11". The add-on stays 0.12.26 public beta; nothing is released. Held 2026-12-11 15:29 America/Chicago, on top of the D2 round 2 copies.

Findings (user's pass on test build 2, 2026-12-11):
1. Crash (Blender 5.3.1, EXCEPTION_ACCESS_VIOLATION in deg_update_eval_copy_datablock). The backtrace: a Python timer called an operator; inside that operator's depsgraph update a depsgraph_update_post handler ran another operator; Blender read a null pointer. The only Fondant timer that called operators was the D2 round 2 temporary unwrap (Edit Mode toggle + Smart UV Project from the replan timer). The info log matched: plan_from = 'UV', then editmode_toggle, then the crash. Whose handler made the inner call is unknown: the Python backtrace was empty, and ZK's five depsgraph handlers call no operators. Not reproducible headless (an operator inside a depsgraph handler during the unwrap only recursed). Fix: the unwrap runs only from a click (Preview Coverage, Unwrap Target, Place Parts), never from the replan timer. Only the user can confirm in real Blender that this ends the crash (confirmed 2026-12-22). Cause found 2026-12-22: see "Unwrap crash: add-on handlers in the temporary scene".
2. S-tube (Serpentine Tube) floaters: "Using the suggested scale didn't eliminate all floaters. Going smaller does." Cause: the suggestion was a one-shot estimate (scale x tolerance / worst float). A new Scale moves the parts (whole-count Overlap), so a new worst part appears.

User decisions (2026-12-11):
- Keep Blender's own Smart UV Project, not a numpy unwrap of our own, because "we are eventually going to pull 3d ship models apart to feed into this so clean meshes may not always be available."
- Flat Panel is removed from the panel: "It only works for a very limited set of circumstances. Keep the logic but lose the buttons." Every target plans from its own UV map or from a temporary Smart UV Project unwrap. The flat-panel planner code stays (Fill Poles uses it for pole caps).
- Drop the "no new lag" check from the checklist: "We're doing a good job of resource management." The automatic overhead counters (_stats on the synthetic scenes, before/after numbers in this file) stay.

What changed:
- fondant_uv.py (base: held copy 95a8a4ee from D2 round 2): the temporary unwrap of a target with no UV map runs only from a click. The unwrap is cached by the target's LOCAL mesh, so moving or rotating the target needs no new unwrap. New NeedsUnwrap error, message "No UV map: click Unwrap Target to plan from a temporary unwrap". The flat-panel fallback is gone: an unwrap that cannot be made is an error ("No UV map, and a temporary unwrap could not be made: add a UV map to the target").
- fondant_preview.py (base: held copy 3960746c): "Unwrap Target" button (shown with that error). The "Plan from" row (UV Map / Flat Panel) is removed from the panel and Fill Poles is always shown. plan_from stays as a hidden property so older files load; it is ignored. The suggested Scale is now checked by replanning (below).
- fondant.py (b9d997d4) and fondant_surface.py (15129d9e): unchanged, still held from D2 round 2 / D2-2. HELD.md owns the md5s.

Checked Scale: replan at the estimate in whole hundredths (so the Scale shown is the Scale checked) and step down (next estimate, at least 5% smaller; when a trial passes the planner's part limit, try halfway) until no part floats or sinks because of the curve. At most 5 trial plans (SCALE_TRIES); one trial per timer tick, 0.05 s apart; only while parts are off because of the curve. Any replan or Clear Preview cancels it. The planner's sample cache is restored after each trial. Panel lines: "Checking a Scale that keeps the parts on the curve..." while it runs; then "Scale X: no part floats or sinks from the curve (checked)", or "Checked down to Scale X: parts still float or sink from the curve", or "Checked down to Scale X: smaller needs more parts than Fondant can plan" (06 Bellows Tube shows the latter two).

Measurements:
- Flat vs UV (before removing Flat Panel): the UV planner matched the flat-panel planner on 6 x 4 m and 7.3 x 5.1 m flat panels and an R10 m bend, with and without a UV map, 1 m and 0.8 m parts, Grid / Rows / Free (24 / 48 / 40 / 70 parts, 0% uncovered, identical). On an R4 m bend Flat Panel refused while UV planned 32 / 55 parts.
- One-shot vs checked Scale, on Fondant_D2_bends_test.blend (cubes, Overlap 5%, Gap Fill 50%). One-shot left curve floaters: 01 S Wave 1 m: 0.67 -> 24 left; 1.25 m: 0.49 -> 14; 05 Serpentine Tube 0.8 m: 0.45 -> 22; 1 m: 0.38 -> 84; 1.25 m: 0.30 -> 84. Checked suggestion: S Wave 0.71 / 0.66 / 0.48, Serpentine 0.42 / 0.34 / 0.27, each with 0 curve floaters when set.
- Overhead: the only new background cost is the Scale-check timer: one-shot, one trial plan per tick, at most 5 per replan, only while the preview shows parts off because of the curve. Trial times on 05_Serpentine_Tube (10,464 faces): 85-140 ms Grid, 150-260 ms Rows per trial (smaller trials plan more parts); 01 S Wave 22-58 ms. The main replan is unchanged (before -> after, median of 5, 1 m cube): 05_Serpentine_Tube first plan 75 -> 76 ms, replan 43 -> 43 ms; 09_Control_S_Wave_NoUV first plan (with unwrap) 34 -> 38 ms, replan 16 -> 18 ms. No new handlers, key maps or draw handlers.

Tests (D:\NMS_DEV\zk_tests, not held): NEW test_fondant_d24_1211.py (12 tests: unwrap only on a click, moving the target reuses the unwrap, Place Parts may unwrap, checked Scale, cancel on replan / clear, part-limit message, flat targets plan as before, no Plan from row). test_fondant_uv_1210.py and test_fondant_uv_1211.py updated for the removed fallback / Flat Panel and the checked Scale line. Targeted Fondant run (run_changed.py): 94 tests, 0 failures.

Test zip: D:\NMS_DEV\Claude outputs\test_builds\ziggys_kitchen-0.12.26-fondant-d2-test-2026-12-11b.zip (37 files, 23,935,405 bytes, md5 ecc2e9ad83b0a414c83f23540ec1bddb; not a release; replaces the 2026-12-11 test zip as the test build). run_all.py on that exact zip (bpy 5.3.1, Python 3.13, container; ZK_ADDON = the extracted zip, ZK_SOCKETS = its twine_sockets.json, MM_TESTDATA not staged): 880 tests, 0 failures, 0 errors, 26 skipped (1 test_twine_p5_1207 RealBaseBuilder needs ZK_BB; 6 Model Monkey .rar tests: no .rar tool in the container; 18 Model Monkey pack tests: model packs not staged; 1 test_cleaver_1124 test_preferences_survive_updates: obsolete, verified by the user). Install smoke passed (package_install_files, VERSION "0.12.26 public beta", operators present, depsgraph handlers 4 before and after, disable / enable twice, no leftover Scale-check timer).

Only the user can check in real Blender: the crash (does it stop), the Unwrap Target button, and the timing of the Scale line (each checking step can take up to about 0.25 s on the Serpentine Tube; the viewport should stay usable).

Still open:
- Round parts under the whole-count Overlap rule (this file, "D2-2 build" item 10).
- Wording questions from claude/handoff_fondant_d2_3.md: "Why: tilted on uneven surface (an edge or a crease), not the curve"; "N of them fill K pole cap(s) (Fill Poles)"; "Fill Poles: no open pole caps"; the unwrap warning "No UV map: planned from a temporary unwrap. Add your own UV map for fewer parts and clean loops."
- New wording from D2-4: the three Scale-check lines above and "No UV map: click Unwrap Target to plan from a temporary unwrap".

## D2-5 (held and released 2026-12-11) [released 0.12.27]
Task "Fondant D2-5 2026-12-11". Released with D2-2, D2 round 2 and D2-4 as 0.12.27 (2026-12-11 19:53 America/Chicago).

Finding (user's pass on test build 3, Serpentine Tube with BUILDLIGHTTABLE, Overlap 26.42%): the checked Scale suggestion ended on 0.50 but 2 parts still floated 0.0322 m against a 0.0321 m tolerance at a facet edge.
Root cause: the trial Scale passed when no part floated or sank because of the curve; a part tilted on a facet edge that the curve check ignored still floated.
Fix (fondant_preview.py): a trial Scale passes only when NO part floats or sinks, whatever the cause. Result on the same target: 0.48 with none floating or sinking, from start Scales 1.0, 0.75 and 0.6. Test build 4 = Claude outputs\test_builds\ziggys_kitchen-0.12.26-fondant-d2-test-2026-12-11c.zip (md5 041a5327); the user's reproduction confirmed it.
Tests: NEW zk_tests\test_fondant_d25_1211.py (3 tests); test_fondant_d24_1211.py updated (checked Scale asserts no floating or sinking part at all, new wording). The user's rule: no full suite for fixes, only targeted tests.

Unwrap Target clarification: it works with the preview running (the check passed once done that way); it is greyed in Edit Mode by design and works in Object Mode.

Decision closed (user, 2026-12-11): round parts under the whole-count Overlap rule are acceptable (the open question in "D2-2 build" item 10 and in "D2-4" Still open).

## Phase C: Auto Turn, Mixed Sizes, height steps (held 2026-12-22) [never released; replaced by cell fitting, only the height steps are kept] [superseded before release; only the height steps went out, in 0.12.28]
Task "Fondant phase C 2026-12-22", held 2026-12-22. Nothing released; version stays 0.12.27.

### Decisions (user, 2026-12-22)
- Approved building Auto Turn, Mixed Sizes at 100/75/50% (off by default) and the 1.1 mm height steps.
- The ship hulls (Highwind, Heart of Gold) were an iterative process, refining areas where the user saw problems over several sessions; so Fondant's output is a first pass to refine, not a finished hull.

### Held files and test build
- fondant.py ac1dc851 (base 0.12.27 b9d997d4), fondant_uv.py e7e4a2d1 (base ec2c20c2), fondant_preview.py e3e801d8 (base aa9664d2), fondant_mix.py a0b079f1 (NEW). fondant_surface.py unchanged.
- Test zip: Claude outputs\test_builds\ziggys_kitchen-0.12.27-fondant-c-test-2026-12-22.zip, 38 files, 23,942,463 bytes, md5 50f02e5ec5082c563e06e7af6648abdf (live add-on plus every held file, so the held Twine chain power is in it; title bar still reads 0.12.27 public beta).
- Tests: run_changed.py on the four files, 108 tests, 0 failures, 0 errors, 0 skipped (NEW zk_tests\test_fondant_c_1222.py, 11 tests; run_changed.py maps fondant_mix.py). Full run_all.py not run (targeted rule). Install smoke on the exact zip passed; handler counts unchanged. Not seen in real Blender or in game.

### What was built
1. Auto Turn, checkbox, default ON: when parts float or sink at the chosen Rotation, a second plan a quarter turn on is tried and the better one kept (cost = parts off the surface + uncovered area in parts). A layout with none off is planned once.
2. Mixed Sizes, checkbox, default OFF:
   - Full-size parts within tolerance stay, parts past it come out. Open surface is filled largest first at 100/75/50%, each also a quarter turn on, only parts within tolerance.
   - A part that came out returns where smaller ones left its area open; redundant parts are pruned.
   - Coverage is judged in 3D (across UV islands), so its "uncovered" is stricter than the one-size UV figure; the panel's "One size:" line gives the one-size layout on the same 3D measure.
   - Fillers must newly cover 1.7 x Gap Fill's share (2% to 50%) of their own area.
   - No Scale check runs while it is on. Anchor.size carries the size; placed copies are scaled uniformly.
3. Height steps (always on): at Place Parts, overlapping parts in one plane are stepped 1.1 mm apart (fondant_mix.step_heights).

### Results, built version
3.0 x 1.25 m panel, one size with Auto Turn -> Mixed Sizes (placements / 3D gap / off surface):

| Target | One size, Auto Turn | Mixed Sizes |
|---|---|---|
| HoG neck | 344 / 2.7% / 47 | 404 / 0.2% / 0 |
| HoG bow | 457 / 2.7% / 31 | 535 / 0.6% / 0 |
| HoG aft side | 340 / 3.0% / 161 | 514 / 2.1% / 32 |

- Panel at 0.4: Serpentine Tube 209 / 5.3% / 200 -> 445 / 5.6% / 78 (tight tubes stay weak).
- In Blender with BUILDFLATPANEL (+Y, Scale 1, Rows, Overlap 5, Gap Fill 50): 01 S Wave 75 -> 91 placements, 12 -> 0 off; 07 Saddle 90 -> 126, 18 -> 0 off; 03 S Bend unchanged at 96.

### Overhead
No handler, timer or key map added. Replan (container): Auto Turn adds one plan only when parts are off (0.03 -> 0.06 s to 0.2 -> 0.37 s); Mixed Sizes 0.1 to 2.6 s, inside the replan only while on; the replan delay is 0.7 s instead of 0.25 s while it is on.

### Study results (prototype numbers, before the build)
Copied from Claude outputs\work_fondant_c_2026-12-22\FINDINGS.md.

#### Rotation 0 -> 90, parts off the surface
S Wave 80 -> 0 | S Bend 156 -> 0 | Serpentine 230 -> 200 | Saddle 0 -> 0 | HoG neck 210 -> 47 | bow 129 -> 31 | aft side 290 -> 161

#### Better rotation, then mixed sizes 100/75/50 with quarter turns (parts / gap / off)
| Target | Today | Mixed | Whole layout at x0.5 |
|---|---|---|---|
| HoG neck | 344 / 2.9% / 47 | 407 / 0.2% / 0 | 1443 / 1.3% / 97 |
| HoG bow | 457 / 2.6% / 31 | 538 / 0.4% / 0 | 1795 / 2.8% / 1 |
| HoG aft side | 340 / 3.0% / 161 | 509 / 1.6% / 26 | 1289 / 3.7% / 272 |
| Saddle | 144 / 2.3% / 0 | 194 / 0.7% / 0 | 555 / 3.5% / 0 |
| Serpentine tube | 209 / 5.3% / 200 | 434 / 5.3% / 78 | 798 / 5.5% / 315 |

### Tried, not worth building
- 3D pruning across UV islands of today's layout: saves 0 to 3 parts.
- Tighten pass (shrink each part to what only it covers): saves no parts, layers 1.32 -> 1.29.
- Overlap penalty: 2-9% fewer parts on the hull sections, but more gap.
- 35% size step: more parts for small gains, except on tight tubes.

## Mesh selection: requirements from the user's interview (2026-12-22) [step 1 built and held 2026-12-22, see "Mesh selection step 1: build"; step 2 built and held 2026-12-22, see "Redo and whole-part preview: build"; whole meshes got the redo on 2026-12-23, see "Whole meshes: build"] [released 0.12.28]
Today: Target takes one whole mesh object; faces have to be separated by hand in Blender first. Step 1 is built and held (see "Mesh selection step 1: build"); steps 2 and 3 are not built.

User's answers:
- Cover whole objects or faces inside a big mesh, depending on size and surface needs.
- Picking an area: click and grow (stops at sharp edges), paint in the viewport, by material or loose piece. Blender's Edit Mode selection was offered and not chosen.
- By material: only the piece that was clicked; the material sets where the selection stops.
- Each piece that doesn't touch the others is its own area.
- The picked area becomes a separate patch object; the original stays whole.
- A saved list of areas; each keeps its own part and settings and can be reopened.
- Redoing a bad spot: the user chooses between replacing only that spot (the other parts stay put and count as cover) and redoing the whole area with new settings.
- Parts moved or deleted by hand: a redo asks each time.
- Overhang past an area's edge: set per area.
- Side: automatic, with a flip button shown live (replaces the parked "which side" item).
- Mirroring the parts to the other half of a ship: as an option ("There may be times symmetry isn't called for.").
- Most annoying today: separating faces by hand, fixing bad spots after placing, messy downloaded meshes. ("One source part per run" was offered and not picked.)

Proposed order (Claude, for the user to confirm):
1. Pick an area (grow, paint, material / loose piece limits), patch object, saved list with part and settings per area, flip side, overhang per area.
2. Redo: the spot or the whole area, asking about hand-edited parts.
3. Mirror option.

To check first (Claude): downloaded meshes often have split vertices along edges, so growing over connected faces may stop early; grow by vertex position and test on a real imported model. Overhang per area needs a new rule in the planner, which has none today.

## Cell-fit planner: study and decisions (2026-12-22) [built and held 2026-12-22, see "Cell-fit planner: build"] [released 0.12.28]

### User test of the phase C build
- Zigzag (STORAGEPANEL -Y, Scale 0.45, Overlap 30, Rows, Gap Fill 50, Mixed Sizes, Auto Turn off): 664 parts with visible gaps at bends, though the panel said 0.2%.
- Saddle (BUILDFLATPANEL +Y, Scale 1, Overlap 26.42, Grid, Gap Fill 25): 152 parts / 36 off; with Mixed Sizes 144 / 0 off (reproduced headless). The checklist's 90 / 126 numbers assumed Overlap 5, Rows, Gap Fill 50.
- Verdict: coverage not close enough.

### User decisions (2026-12-22 08:58 America/Chicago)
Replace Fondant's planner with cell fitting, build a new test zip, and do this BEFORE mesh selection.
1. Outer faces flush with the surface, as in the Codex file.
2. Free per-part uniform scale. REVERSES the fixed 100/75/50% steps decided earlier the same day.
3. Messy areas: full coverage by default; Gap Fill controls skipping tiny slivers.

Reference: D:\Claude_Blender\Fondant\Fondant_D2C_Codex_Fitted.blend ("That's how I want the coverage"), with build.py and verify.py beside it. The folder is read-only for us.

### Causes
- The coverage test looks along the PART's normal, so wedges on convex bends count as covered.
- Nothing makes neighboring edges meet.
- Parts stand on the surface instead of sitting flush. Flush alone doesn't fix gaps (S Bend 1.6% -> 18.6% open).
- Greedy with a true coverage test still leaves 0.25-1.05% open on the bends shapes and 6.65% on s_shoulder.

### What Codex does
One part per cell of a curvature-sized grid: a plane raised over the cell, the cell projected along surface normals, the part scaled and centered to cover it. It uses hand-written formulas for three test shapes, never the mesh.

### Study and prototype (mesh + UV only)
In Claude outputs\work_fondant_cellfit_2026-12-22\: cellfit.py (planner; numpy only, uses fondant_uv's mesh / sample helpers; dense prototype code, to be rewritten readably), common.py, run.py, extras.py, sweeps.py, render.py, picture.py (harness; container paths), results.txt, results_extras.txt, results_sweeps.txt, comparison.png.

### Results (parts / open)
| Case | Today, Mixed Sizes | Cell fit | Codex |
| --- | --- | --- | --- |
| Zigzag, user settings | 664 / 2.5% | 449 / 0.05% | none |
| Serpentine, STORAGEPANEL | 871 / 8.1% | 447 / 0% | 476 / 0% |
| Saddle, user settings | 144 / 0.3% | 105 / 0% | 112 / 0% |
| S Bend, STORAGEPANEL | 92 / 1.6% | 96 / 0% | 96 / 0% |
| Bellows | refused ("Surface too large") | 953 / 0% | |
| hull s_neck | 77 / 2.2% | 95 / 0% | |
| s_bownose | 163 / 1.7% | 106 / 0% | |
| s_aft | 102 / 2.7% | 82 / 0% | |
| s_shoulder | 97 / 2.0% | 197 / 0% | |
| HoG_NeckTop | 428 / 1.3% | 448 / 0% | |
| HoG_BowUpper | 538 / 1.3% | 494 / 0% | |
| HoG_AftSide | 538 / 2.9% | 771 / 0% | |

- The main chat re-tested six cell-fit layouts with an independent face-by-face ray test: it agrees.
- Time: 0.07-0.30 s on small patches, 0.4 s Zigzag, 0.7 s Serpentine, 1.3 s Bellows, 1.4 s AftSide.

### Algorithm
1. Outer plate = the largest solid rectangle of the part's outward side, from a height map.
2. Weld vertices by position (mandatory: s_aft with split vertices went from 82 to 631 parts, 8 s) and split UV islands that fold over themselves.
3. Per island choose the direction (UV axes or best-scoring), long side along or across, fewest cells.
4. Cut rows, then columns per row, by part size and surface turn (22.5 degrees per cell).
5. Clip triangles to each cell, raise the plane over them, project along surface normals, size and center one part, choose the in-plane angle needing the smallest part, slide spare size off open edges.
6. Cut again where too big, too bent or overhanging.
7. Drop parts whose cell others already hide (across islands), then apply height steps on the outer faces.

### Settings
- Scale = the largest part.
- Overlap = minimum overlap where size sets the spacing.
- Gap Fill = skip parts that would newly hide less than a share of a part. 100% must mean full coverage and the default must be full coverage: choose the mapping and say so to the user. Skipping under 2% gave s_shoulder 161 parts / 0.70% and AftSide 647 / 0.13%.
- Mixed Sizes, Auto Turn, Arrangement and Fill Poles lose their purpose: remove them from the panel, keep hidden properties so old files load (the rule used for plan_from).
- Possible stand-off limit setting: 8 / 11 / 16% gave Zigzag 524 / 449 / 395 parts. Prototype default 11%; keep it internal unless the user asks.

### Keep / replace
- fondant_uv.py: keep mesh analysis, islands, vertex normals, samples, caches, temporary unwrap (only from a click: crash rule). Replace _anchors, _hits, _fill_enclosed, the plan_uv solve, Fill Poles.
- fondant_mix.py: keep step_heights (fed outer-face planes); drop _mix, _fillers, Auto Turn.
- fondant_preview.py: place by the outer plate, not the contact point.
- The panel's "uncovered" must be the surface-normal test.
- The float / sink report and the checked Scale need rethinking (the new planner bounds stand-off itself).

### Weak spots and unverified
- Creases: s_shoulder takes 2x the parts, sizes down to 0.12, up to 0.32 m proud.
- Jagged outlines: s_neck 26.5% overhang (was 31.1%).
- Round parts: 1.6x the parts.
- Part backs show on the far side of thin open sheets (accepted by the user's decision 1).
- Tiny parts: consider a minimum size.
- Not run in the add-on, the live preview, on the user's PC or in game.
- No raw downloaded ship tested (Test_Data viper-mk1.zip, viper-mk-2.zip, yts-27).
- Same-plane overlaps not counted.
- Not run at the user's Overlap 30 / 26.42.

### Held work
The held set stays as is: Fondant phase C (fondant.py ac1dc851, fondant_uv.py e7e4a2d1, fondant_preview.py e3e801d8, fondant_mix.py a0b079f1) and Twine chain power (cooking_twine.py 484f3222). A commit now would release both: do NOT commit until the new planner replaces phase C.

## Cell-fit planner: build (held 2026-12-22) [released 0.12.28]

### Held files and test build
Task "Fondant cell-fit 2026-12-22", held 2026-12-22 16:12. Nothing released; version stays 0.12.27.

| File | md5 | Base |
|---|---|---|
| fondant.py | 65e24331 | held copy ac1dc851 |
| fondant_uv.py | d3f6b93b (task "Fondant unwrap crash 2026-12-22", held 22:01) | held copy baa18238 |
| fondant_surface.py (now the planner) | ddbdf725 | 0.12.27 15129d9e |
| fondant_mix.py (only step_heights left) | 7523f421 | held copy a0b079f1 |
| fondant_preview.py | 6ebd2242 | held copy e3e801d8 |

Twine chain power stays held unchanged (cooking_twine.py 484f3222).

- Test zip: Claude outputs\test_builds\ziggys_kitchen-0.12.27-fondant-cellfit-test-2026-12-22b.zip, 38 files, md5 86212e6caf5c1d000defc9ba3f96c2a0 (only fondant_uv.py differs from the first cell-fit zip, md5 96b804e0c6e0930b845d8aa7659d885b, which it replaces; not install-smoked). It is the live add-on plus every held file, so Twine chain power is in it. The title bar still reads 0.12.27 public beta.
- Tests on the first zip's files: run_changed.py on all six held files, 386 tests, 0 failures, 0 errors, 1 skipped (test_twine_p5_1207 RealBaseBuilder.test_export_import_repair: needs ZK_BB). Full run_all.py not run (targeted rule).
- Install smoke on the first zip passed (install, Fondant preview + Place Parts, disable / enable twice, handler counts unchanged). release.py dry run passes.
- User's test PASSED (checklist "Fondant cell-fit test build (2026-12-22)", all 12 checks with the OK tick, read 2026-12-22, doc rev 423): the No UV retest of the unwrap crash fix (no crash, Outliner Pro on), the teal outlines, a mesh of the user's own, and in game (faces flush, no gaps, no flicker). Cell fitting is seen in real Blender and in game.
- New test file: zk_tests\test_fondant_cellfit_1222.py (29 tests, includes its own ray test).
- Edited: test_fondant_blender, _live_1209, _round3_1210, _round4_1210, _uv_1211, _d24_1211.
- Retired (renamed retired_*, not collected): test_fondant_uv_1210, test_fondant_d25_1211, test_fondant_c_1222, fondant_bench. Originals: Claude outputs\_to_delete\fondant_grid_tests_2026-12-22\.
- Bundle, harness and picture: Claude outputs\work_fondant_cellfit_2026-12-22\build\bundle_a\ (harness\ needs container paths; Fondant_cellfit_before_after.png).

### What was built
In fondant_surface.plan_cells:

1. outer_plate: the part's outer face is the largest solid rectangle of its outward side, from a 64 x 64 height map. Round parts also keep the shape of their face for the coverage test.
2. Vertices are welded by position (also before the temporary Smart UV unwrap). An edge sharper than 35 degrees ends an island. Islands that fold over themselves are split. A mirrored target object keeps facing outward. A UV map that misses more than 1% of the surface is replaced by a temporary unwrap (less than that counts as uncovered).
3. Rows, then cells, by part size and surface turn (22.5 degrees per cell). Of up to four layouts per island, the one needing the fewest parts is kept.
4. One part per cell, projected along the surface's own normals, uniform scale. It is cut again when too large, too far off or more than 35% past an edge.
5. Overlap is real overlap: parts grow over their neighbors where the surface is flat enough.
6. Parts whose cell the others hide are dropped. A part counts as hiding a spot only when it lies at least 3 mm over it.
7. "Uncovered" is measured along the surface normals. It agrees with the ray test (within 0.05 point in every full-coverage run).

### Settings
- Panel: Target, Source, Outward Axis, Rotation, Scale, Overlap, Gap Fill.
- Gone from the panel: Fill Poles, Auto Turn, Arrangement, Mixed Sizes, the float / sink report and the checked Scale (its one-shot timer is gone too).
- Hidden properties kept so older files load: plan_from, fill_poles, auto_turn, mixed_sizes, arrangement, rotation, gap_fill.
- Gap Fill (new property "fill", default 100 = full coverage) leaves out parts that alone would hide less than 20% x (1 - Gap Fill)^2 of a full part: 75% -> 1.25%, 50% -> 5%, 0% -> 20%. It has a new property name because an old saved 50 would have meant gaps, so every older file opens at 100.
- Rotation (new property "turn") turns the rows from the direction Fondant picks; 0 = its pick.
- Scale = the largest part. A part may come out up to 2% larger when that saves a row.
- Overlap keeps its saved value in older files (30 in the user's Zigzag file, 26.42 in the Saddle file). Set it to 5 for the fewest parts; gaps are closed at any Overlap.
- Report lines: placements, uncovered (two decimals), Part scale from-to, pink parts "up to N m off the surface, at creases or folds".
- Limit: 3000 parts, else "Surface too large for this part size: raise Scale or cover a smaller patch".

### Results
In the add-on itself, parts placed and ray tested with the real part meshes. All at Rotation 0, Overlap 5, Gap Fill 100 unless noted. Columns: placements / panel uncovered / ray test open / part scales.

| Target | Source, axis, Scale | Result |
|---|---|---|
| 04_Zigzag_Folds | STORAGEPANEL -Y 0.45 | 454 / 0.00% / 0.000% / 0.39-0.45 |
| 04_Zigzag_Folds, Overlap 30 | same | 652 / 0.00% / 0.000% / 0.30-0.45 |
| 04_Zigzag_Folds, Overlap 30, Gap Fill 50 | same | 626 / 0.10% / 0.050% |
| 04_Zigzag_Folds, Gap Fill 0 | same | 414 / 0.00% / 0.100% |
| 07_Saddle_Hull | BUILDFLATPANEL +Y 1 | 105 / 0.00% / 0.000% / 0.97-1.01 |
| 07_Saddle_Hull, Overlap 26.42 | same | 160 / 0.00% / 0.000% |
| 07_Saddle_Hull | BUILDLIGHTTABLE +Y 1 | 312 / 0.00% / 0.000% |
| 03_S_Bend_Hull | STORAGEPANEL -Y 1.02 | 96 / 0.00% / 0.000% |
| 03_S_Bend_Hull, Rotation 90 | same | 180 / 0.00% / 0.000% |
| 05_Serpentine_Tube | STORAGEPANEL -Y 0.58 | 447 / 0.00% / 0.000% / 0.50-0.59 |
| 01_S_Wave_Panel | STORAGEPANEL -Y 0.45 | 336 / 0.00% / 0.000% |
| 02_Corrugated_Tight | same | 354 / 0.00% / 0.000% |
| 06_Bellows_Tube | same | 949 / 0.00% / 0.000% |
| 08_Egg_Crate | same | 869 / 0.00% / 0.000% |
| 09_Control_S_Wave_NoUV (temporary unwrap) | same | 408 / 0.00% / 0.000% |
| hull patches s_neck / s_bownose / s_aft / s_shoulder (no UV map) | STORAGEPANEL -Y 2 | 94 / 107 / 80 / 204, all 0.00% / 0.000% |
| downloaded Viper Mk1 (viper-mk1.zip, polySurface1720, scaled to 8.2 m), nose piece | STORAGEPANEL -Y 0.3 | 606 / 0.00% / 0.000%; at Scale 0.6: 280 / 0.00% / 0.050% |

- Study comparison (harness, larger hull pieces): HoG_NeckTop 455, HoG_BowUpper 508, HoG_AftSide 715 parts, 0.00-0.02% open.
- Last build at the user's settings: Zigzag 664 parts / 2.5% open, Saddle 144 / 0.3% open.

### Overhead
- No handler, timer or key map added. One timer removed (the Scale check).
- Replan delay 0.25 s, or as long as the last plan took if longer (at most 1 s).
- Replan times in the container: small hull patches 0.09-0.32 s, Saddle 0.2 s, Zigzag 0.5 s, Serpentine 0.8 s, Bellows 1.4 s.
- Settings changes reuse the cached analysis and samples.

### Weak spots and unverified
- s_shoulder keeps 4 parts up to 0.32 m off the surface, HoG_AftSide 7 parts up to 0.75 m (surface crumpled within one cell).
- Narrow ledges on low-poly downloads get many small, overhanging parts.
- Round parts still need more parts than square ones.
- The ends of overlapping parts can share a plane along an open edge and might flicker (height steps only separate outer faces). The user saw no flicker in game.
- Outlines sit 3% of the part's smaller side above the target; the teal outlines passed the user's test.
- The whole Viper body at Scale 0.3 is refused (too many parts).
- Seen in real Blender and in game by the user (2026-12-22, passed).

### Changed from the prototype
- Sharp edges (35 degrees) end an island. This is new: on a downloaded Viper Mk1 piece it cut 998 parts to about 300, because smoothed normals made flat faces look curved.
- Overlap grows parts. In the prototype, a high Overlap only made more, smaller parts.
- The 3 mm hiding rule closed the last 0.1-0.2% at folds.
- Vertices are welded before the temporary unwrap too.
- The panel's uncovered figure is measured along the surface normals.
- Mirrored target objects keep facing outward.

### Unwrap crash: add-on handlers in the temporary scene (held 2026-12-22)
Task "Fondant unwrap crash 2026-12-22", held 2026-12-22 22:01 (HELD.md clock). Work folder: Claude outputs\work_fondant_unwrap_crash_2026-12-22.

- Crash (user, 2026-12-22 about 15:50 America/Chicago, cell-fit test build): Blender 5.3.1, EXCEPTION_ACCESS_VIOLATION in deg_update_eval_copy_datablock, right after clicking Preview / Unwrap on 09_Control_S_Wave_NoUV (Fondant_D2_bends_test.blend). Last info-log line: editmode_toggle, the first operator of the temporary unwrap. Same crash as 2026-12-11 (D2-4 finding 1); that fix (unwrap only from a click) removed one trigger, not the cause.
- Cause: bpy.ops updates the active view layer before and after every operator (bpy_op_fn_call -> bpy_op_view_layer_update, Blender v5.3.1 source). That calls every add-on's depsgraph handlers with OUR temporary scene. A depsgraph_update_post handler that itself runs an operator re-enters the update.
- Handler: Outliner Pro 0.1.1 (installed), log_selection -> centrar_outliner -> bpy.ops.outliner.show_one_level / show_active. Its own code, run headless on the user's file, segfaulted bpy 5.3.1 at the editmode_toggle call every time before the fix. It is the only depsgraph_update_post handler found in extensions\user_default that calls operators directly on this path.
- NOT proven that it was the handler in the user's session: extensions\blender_org and scripts\addons were not read, and in the headless run the crash comes in the update before the toggle finishes, while the user's log shows the toggle finished. Screencast Keys' auto_save is on depsgraph_update_pre (the backtrace is a post handler). A save or undo push from a post handler did not crash.
- Second problem, same cause: Base Builder Extended 18.2.48's udpates_handler takes every known curve for deleted when the scene it sees is the temporary one, and removes the parts on them from the whole file. Its rule was tested in isolation (5 of 5 parts would be removed), not the add-on itself. The installed Base Builder 7.1.8 looks only in the current scene (0 removed). Released 0.12.27 has the same unwrap, so BBE users of 0.12.27 are exposed.
- Fix (held): fondant_uv._quiet_handlers() empties depsgraph_update_pre / _post in place while the temporary scene exists and refills them in the same order, also after an error. _temporary_unwrap wraps the old body, now _unwrap_in_scene. Overhead: no new handler, timer or key map; two list copies per unwrap (a click).
- Tests: 2 new in zk_tests\test_fondant_cellfit_1222.py (class UnwrapHandlers; md5 4bf2491cfb208337deb71f821ee8167d); they fail on the old code. run_changed.py fondant_uv.py: 76 tests, 0 failures, 0 errors, 0 skipped.
- Headless run of the user's next test on their file (STORAGEPANEL, -Y, Scale 0.45, Overlap 5, Gap Fill 100, target 09_Control_S_Wave_NoUV) with Outliner Pro's handler armed: 408 parts, 0.00% uncovered, 0.86 s. User retest in real Blender passed 2026-12-22 (no crash, Outliner Pro on).

## Mesh selection step 1: build (held 2026-12-22) [released 0.12.28]

### Held files and test build
Task "Fondant mesh selection 2026-12-22", held 2026-12-22 18:01 America/Chicago (HELD.md clock 2026-12-23 00:01). Nothing released; version stays 0.12.27.

| File | md5 | Base |
|---|---|---|
| fondant_area.py | c6a3783d | new file |
| fondant_pick.py | f44e7e72 | new file |
| fondant_preview.py | a49fbf8e | held copy 6ebd2242 |
| fondant_surface.py | e4f61aec | held copy ddbdf725 |
| fondant_uv.py | 1305a387 | held copy d3f6b93b |
| __init__.py | a9ca2859 | 0.12.27 651e503f |

Unchanged held: fondant.py 65e24331, fondant_mix.py 7523f421 (cell fitting), cooking_twine.py 484f3222 (Twine chain power).

- Test zip: Claude outputs\test_builds\ziggys_kitchen-0.12.27-fondant-areas-test-2026-12-22.zip, 40 files, 23,952,803 bytes, md5 2794a0fff3e3a1f7a7d21c125f0506f8. It is the live add-on plus every held file, so Twine chain power and cell fitting are in it. The title bar still reads 0.12.27 public beta. It replaces the cell-fit test zip.
- Tests: run_changed.py on the five Fondant files, 116 tests, 0 failures, 0 errors, 0 skipped (bpy 5.3.1, container).
- New test file: zk_tests\test_fondant_areas_1222.py (40 tests, md5 9ee184a383b18759496c17becbe58b00).
- Edited: test_fondant_cellfit_1222.py (md5 3cc11fec, panel list), test_fondant_round4_1210.py (md5 d3bf2b0b), run_changed.py (md5 45ed9c12, maps the two new modules).
- Full run_all.py not run. __init__.py changed by one line, so the full suite is due at the release anyway.
- Install smoke on the exact zip passed (install, pick, flip, Place Parts, remove area, handler counts unchanged, disable / enable twice). release.py dry run passes.
- NOT seen in real Blender's viewport, NOT in game.

### What was built
1. Pick Area (view3d.zk_fondant_pick, button at the top of the Fondant panel). Runs in Object Mode on any plain mesh in view. NMS parts (ObjectID, GroupID, nms_id) and Fondant's own patches are looked through, so an area can be picked again after its parts are placed. It works on the mesh as shown (with modifiers), several objects in one go.
   - Grow (default): a click adds everything up to sharp edges (35 degrees; [ ] or Shift+wheel changes it in 5 degree steps and regrows the last click). Toggles in the heads-up: Sharp Edges, Material. Both off = the whole loose piece.
   - Paint: drag; [ ] or Shift+wheel changes the brush size. Same limits, plus Same Piece (default on: a stroke stays on the loose piece it began on). A stroke always stays on the object it began on. The brush does not reach round a thin edge.
   - Ctrl+click / Ctrl+drag removes; Backspace or Ctrl+Z undoes a step; Tab switches Grow / Paint; Enter, right-click or Make Areas finishes; Esc or Cancel ends without a change.
   - Heads-up plate at the top center (as Draw Chain): areas, faces and m2 picked, what a click does now, the keys, and the buttons.
2. Growing goes by vertex position (two shifted grids), not by shared vertices. A Viper Mk2 hull piece has 1000 open edges as downloaded, 34 after matching. Faces wound the wrong way, sheets modeled from both sides (the back is never taken with the front) and slivers without area are handled.
3. Each piece that doesn't touch the others (not even at a corner) becomes a patch object of its own in the collection "Fondant Areas": wire display, never rendered, named "<object> 1", "<object> 2". The original is not changed. At most 50 areas in one go.
4. Side: parts go on the side of the surface the user was looking at when picking. The mesh's own normals are not trusted. Flip Side: a floating button (gizmo, lower right, above Order Up! and Sweep) while the preview is on, and the arrows next to Target in the panel. It works for plain targets too; choosing another plain target resets it.
5. Saved list of areas (scene.ziggys_kitchen.fondant.areas): each keeps its part, Outward Axis, Rotation, Scale, Overlap, Gap Fill, Overhang and side. Clicking one loads them; while its patch is the Target, every change in the panel is stored with it. New areas start with the panel's current part and settings. If a Source is set, the preview starts by itself. Remove Area deletes the patch; placed parts stay. Place Parts names its collection "Fondant <area name>".
6. Overhang (new panel setting, 0-100%, default 100 = as before): the most of a part's footprint that may hang past the target's open edge. Below 100% the cell is cut smaller first, then the part is pulled in; what no part can reach stays open and is reported (orange). Creases inside an area do not count as its edge. fondant_surface._Edge; the old MAX_OVERHANG 0.35 recut rule is unchanged.
7. A patch keeps the original's UV map when that covers the surface (user decision 2026-12-10: laid out by the UV map). Otherwise it gets a Smart UV map of its own at once, so choosing it in the list never asks for Unwrap Target.
8. __init__.py's reload list now names every Fondant module. Before, updating without restarting Blender kept the old fondant_uv and fondant_mix in memory (gap since 0.12.26 / 0.12.27). twine_casing and chefs_tray are still missing from that list (not touched).

### Results
- Real downloads (STORAGEPANEL -Y, picks by click at 35 degrees, checked with an independent ray test): Viper Mk1, Viper Mk2 and the yts-27 freighter, every pick 0.00% open at Overhang 100 (ray test 0.00 to 0.01%).
- Viper Mk1, 8 areas at Scale 0.35: Overhang 100 = 679 parts, 0.00% open; Overhang 10 = 799 parts, 0.00 to 0.69% open.
- Overhang 0 on ragged outlines: up to 3.3% open.
- UV map: on 16 patches from downloads, a fresh Smart UV unwrap never needed more parts than the download's own texture UV map. Viper Mk1 10 to 21% fewer (e.g. 551 -> 457, 252 -> 216), freighter 0 to 7% fewer. On the user's own bends test the hand-made map wins (S Wave 336 with its map, 408 unwrapped).
- The user's checked cell-fit results are unchanged at the default settings: Zigzag 454, Saddle 105, Serpentine 447, S Bend 96, No UV 408.
- Picture and study scripts: Claude outputs\work_fondant_meshsel_2026-12-22\ (Fondant_pick_area_viper.png, study\).

### Overhead
- Outside picking: nothing except the Flip Side gizmo group's poll (one comparison while the preview is off).
- While picking: one modal and two draw handlers; no timer, app handler or key map. A mouse move casts no ray.
- Reading a 193,000-face hull takes 0.5 to 0.65 s once; later clicks about 20 ms.
- Painting on 180,000 faces: 0.9 / 3.7 / 13.9 ms per mouse move at a 30 / 120 / 300 px brush.
- A click with 3000 NMS parts in the scene: 6 ms.

### Weak spots and unverified
- Growing stops where faces don't share whole edges (T-junctions): click or paint the rest.
- The freighter's hull is thousands of small raised panels, so Grow takes one panel at a time there: use Paint.
- Area strips narrower than about 1/8 of the part are refused ("lower Scale").
- Changing the panel always changes the area being shown, so pick or choose the next area before changing its part.
- Not seen in real Blender's viewport (heads-up plate, highlight, brush ring, Flip Side button, list), not in game.

### Open question
For the user: should a patch compare its own UV map with a fresh Smart UV unwrap and keep the one with fewer parts?

Answer (user, 2026-12-22): yes, "a picked area should try both the model's own UV map and a fresh unwrap, and keep whichever needs fewer parts." Built, see "Follow Edges and two maps: build".

### User's test (2026-12-22)
Checklist "Fondant areas test build (2026-12-22)".
- OK: a, b, c, d, e, f, g, h, j, k (k in game).
- i (pick the same surface again through placed parts): looked at, no OK. "Surface is often covered so it can't be picked directly."

## Follow Edges and two maps: build (held 2026-12-22) [released 0.12.28]

### Held files and test build
Task "Fondant follow edges 2026-12-22", held 2026-12-22, evening (America/Chicago). Nothing released; version stays 0.12.27.

| File | md5 | Base |
|---|---|---|
| fondant_edges.py | 66040c7c | new file |
| fondant.py | 2d1916f5 | held copy 65e24331 |
| fondant_surface.py | 93946660 | held copy e4f61aec |
| fondant_mix.py | cc26973c | held copy 7523f421 |
| fondant_uv.py | d5eb923d | held copy 1305a387 |
| fondant_pick.py | 3f8953f8 | held copy f44e7e72 |
| fondant_preview.py | 98108bab | held copy a49fbf8e |
| __init__.py | dab373f0 | held copy a9ca2859 |

Unchanged held: fondant_area.py c6a3783d, cooking_twine.py 484f3222.

- Test zip: Claude outputs\test_builds\ziggys_kitchen-0.12.27-fondant-edges-test-2026-12-22.zip, 41 files, 23,983,371 bytes, md5 85acbede54838ef145a8241ad5bbae42. It is the live add-on plus every held file. The title bar still reads 0.12.27 public beta. It replaces the areas test zip.
- Tests: run_changed.py on the seven Fondant files, on the files of the exact zip: 139 tests, 0 failures, 0 errors, 0 skipped (bpy 5.3.1, container, Base Builder bundle present).
- New test file: zk_tests\test_fondant_edges_1222.py (23 tests, md5 777a63c6).
- Edited: test_fondant_areas_1222.py (md5 b4535cd0), test_fondant_cellfit_1222.py (md5 40597de9), run_changed.py (md5 7fd3f3d6, maps fondant_edges.py).
- Full run_all.py not run (targeted rule). It is due at the release because __init__.py changed.
- Install smoke on the exact zip passed (install, pick, Follow Edges off/on, flip, Place Parts, save and reopen with the area list intact, handler counts unchanged, disable / enable twice). release.py dry run passes.
- Seen in real Blender and in game by the user on 2026-12-22.
- Work folder: Claude outputs\work_fondant_edges_2026-12-22\ (study\ has the scripts and Fondant_follow_edges.png, the before / after picture of the user's panel).

### User's wishes (2026-12-22)
- "A picked area should try both the model's own UV map and a fresh unwrap, and keep whichever needs fewer parts."
- "I would want the tool to rotate pieces near the edge of an area to align with that edge instead of stair stepping."
- The 2.3 degree Rotation in his screenshot was an accident.

### What was built
1. Follow Edges (new checkbox under Overhang, on by default, kept per area).
   - The target's open edge is read as straight runs on the UV map (fondant_edges.straight_runs). An edge that wanders less than 6% of the part's smaller side is straight. Runs shorter than 30% of the part's length are left to the rows.
   - Along every run the rows don't follow anyway, a strip one part wide is cut off the island (fondant_edges.Trimmed) and becomes a course of parts parallel to that edge. The ordinary rows fill the rest and end under it. At a corner the longer run goes through.
   - Rows may take the direction of the two longest runs (score: fewest parts, with up to 5% in favor of rows that follow more of the edge).
   - Parts next to an edge end on it (0.4% of the smaller side over it).
   - Only open edges count, not creases and not UV seams. A ragged edge is covered as before.
   - When courses would take more than 1.5x the parts (areas hardly wider than a part) the area is planned without them.
   - plan_cells(follow=...) defaults to False; the panel passes the setting.
2. Placed heights: courses lie over the ends of the rows (Anchor.edge, fondant_mix.step_heights).
3. Two maps: every picked patch keeps the model's own UV map (active) and gets a second one, "Fondant unwrap" (Smart UV Project), at pick time. The preview plans from both and keeps the one with fewer parts. A map that leaves over 0.5 points more surface open loses. A tie keeps the model's own. The panel says which one was used and how many parts the other takes. Patches from the previous test build get the second map at the next click on Preview Coverage. Plain targets (not picked areas) still use their own map only.
4. Pick Area: the highlight now shows through placed parts, fainter. Before, it was drawn but hidden behind them, so a pick on a covered surface looked like nothing had happened. The first banner line says "Looks through placed parts".
5. The row chooser no longer counts a part up to 2% over Scale as two (it is allowed that size), which finds better rows: the user's panel at Rotation 0 went from 47 to 41 parts with Follow Edges off.

Bug found and fixed while building: on mirrored UV maps and with Flip Side, "inward" from an edge ran the wrong way (test test_mirrored_maps_and_the_other_side).

### Results
Parts / area hanging past the edge. Ray test open 0.00% on all of these, except the few small patches noted.
- User's panel, rebuilt from his screenshot (9.3 m2, part 0.80 x 0.335 m): areas test build 47 parts / 0.61 m2 at Rotation 0 (41 / 0.58 at his accidental 2.3 degrees, the same count as in his scene). New build, Follow Edges off: 41 / 0.67. On: 46 / 0.01.
- 53 patches picked from downloaded Viper Mk1 and Mk2: 2754 parts and 3.59% of the area past the edge with it off; 2926 parts (+6%) and 1.22% with it on. A few very small patches (2 to 5 cm wide areas on the unscaled Mk2) show 0.1 to 0.5% open in the ray test.
- The user's checked cell-fit results are unchanged with Follow Edges on: Zigzag 454, Saddle 105, Serpentine 447, S Bend 96, S Wave 336, Corrugated 354, Bellows 949, Egg Crate 869.
- Changed: 09_Control_S_Wave_NoUV 436 (408 with it off; its unwrapped pieces have slanted edges), Zigzag at Overlap 30 656 (was 652), Saddle with BUILDLIGHTTABLE 313 (was 312).

### Overhead
- No new handler, timer or key map.
- A replan of a picked area takes about 1.5 to 2.5 times as long as before (two maps, more row directions): 0.1 to 0.2 s for the user's panel, 0.2 to 0.7 s at about 100 parts, 1.5 to 2.5 s at 300 to 480 parts (container).
- While picking: one extra draw pass of the highlight.

### Weak spots and unverified
- Sharp corners (under 90 degrees) still have a part reaching past the tip. Overhang below 100% trims it.
- Round outlines are followed in straight pieces, so parts stick out a little between them.
- On small-part layouts Follow Edges costs up to about 20% more parts.
- New areas copy the panel's current Rotation, so an accidental value carries over.
- Seen in real Blender and in game by the user on 2026-12-22.

### User's test (2026-12-22)
- Checklist "Fondant follow edges test build (2026-12-22)" (doc rev 462): OK on a, b, c, d, e, f, h, i (i in game), so Follow Edges, the two maps and the covered-surface picking passed. See claude/handoff_fondant_redo.md.
- g looked at, no OK: "I can change those values but it does not get reflected in the placed parts." Not a fault in the build: placed parts are independent copies with no link to their area, and Place Parts always makes a new collection, so placing again after a change puts a second set on top of the first. The redo (step 2) has to solve it, see claude/handoff_fondant_redo.md. Built 2026-12-22, see "Redo and whole-part preview: build".
- New wish: "switch to full object previews. The wireframe is just too confusing with complex objects." See claude/handoff_fondant_redo.md. Built 2026-12-22, see "Redo and whole-part preview: build".

## Redo and whole-part preview: build (held 2026-12-22) [released 0.12.28]

### Held files and test build
Task "Fondant redo 2026-12-22", held 2026-12-22 22:40 America/Chicago. Nothing released; version stays 0.12.27.

| File | md5 | Base |
|---|---|---|
| fondant_solid.py | f0d4c925 | new file |
| fondant_link.py | 851c47b1 | new file |
| fondant_spot.py | ad3d7dee | new file |
| fondant_preview.py | 31034428 | held copy 98108bab |
| fondant_surface.py | 4d0e3a9a | held copy 93946660 |
| fondant_edges.py | e61da683 | held copy 66040c7c |
| fondant_mix.py | 7b25d89c | held copy cc26973c |
| fondant_pick.py | 5f1b3845 | held copy 3f8953f8 |
| the_pass.py | 040c6fa2 | 0.12.27 482cbf4d |
| __init__.py | 3ea3cdf6 | held copy dab373f0 |

Unchanged held: fondant.py 2d1916f5, fondant_uv.py d5eb923d, fondant_area.py c6a3783d, cooking_twine.py 484f3222.

- Test zip: Claude outputs\test_builds\ziggys_kitchen-0.12.27-fondant-redo-test-2026-12-22.zip, 44 files, 24,007,292 bytes, md5 2ca7e2bad6af15b21d51362a5485c4ac (replaced by ...22b.zip, see "Edge side"). It is the live add-on plus every held file. The title bar still reads 0.12.27 public beta. It replaces the edges test zip.
- Tests: run_changed.py on the nine Fondant files and the_pass.py, on the files of the exact zip: 234 tests, 0 failures, 0 errors, 0 skipped (bpy 5.3.1, container, Base Builder bundle present, EGL_PLATFORM=surfaceless).
- New test file: zk_tests\test_fondant_redo_1222.py (md5 4122f6bf).
- Edited (they checked the old outlines): test_fondant_edges_1222.py (be39acbc), test_fondant_cellfit_1222.py (dd870d11), test_fondant_live_1209.py (fe539f1b), test_fondant_round3_1210.py (d53710a9), test_fondant_round4_1210.py (b1c7af49), test_fondant_blender.py (9b356e8b). run_changed.py (e6014f97) maps the three new modules.
- Full run_all.py not run (targeted rule). It is due at the release because __init__.py changed. release.py dry run passes.
- Install smoke on the exact zip passed: installed over the previous test build in one Blender session without a restart; a file from that build whose area had been placed twice (160 parts) opened, showed "Placed by an earlier version", and Update Parts left one set (108); then a changed Scale, a spot redo, save and reopen with the list intact, handler counts unchanged, disable / enable twice.
- NOT seen in real Blender's viewport, NOT in game. Drawn for real only with a software graphics driver (Vulkan) in the container; OpenGL and the user's graphics card are untested. (As of the build. The user tested it 2026-12-23, see "User's test (2026-12-23)" below.)
- Work folder: Claude outputs\work_fondant_redo_2026-12-22\ (new\ = the files as held; study\ = pictures Fondant_whole_part_preview.png, Fondant_redo_flow.png, Fondant_redo_spot.png and scripts in study.tgz; test_env\ = scratch, can go).

### User's decisions (2026-12-22)
- Placed parts update with a button, not by themselves: "\"Update Parts\" button plus a clear \"out of date\" sign."
- No commit yet: "No, let's finish up first." Fondant gets finished before a release.

### What was built
1. Whole-part preview (fondant_solid.py), in place of the outlines (user's wish of 2026-12-22).
   - The graphics card gets the part's own triangles once and draws them at every placement (instancing; places and colors in a small texture). Nothing is added to the scene, the file or an export.
   - Shaded; neighbors get slightly different tones, so flush parts still read as single parts. Pink (stands off the surface) and orange (uncovered) are kept.
   - The preview now shows the height steps too, exactly as placed.
   - At most 6 million triangles per redraw; past that a coarser copy of the part is drawn ("Shown simplified, placed in full"). If a graphics card can't run the shader the panel says so.
2. The area remembers its parts (fondant_link.py): a list on the area (name, kind, place) plus the settings used.
   - Nothing is written on the parts, so nothing can reach an export.
   - Parts are found again by place (same kind of part where one was put: survives renames, other collections, a base rebuilt from its save, and the whole model being moved with its patch), then by name within the area's collection (= moved by hand).
   - Left over on the list = deleted; left over in the collection = added by hand.
3. "Out of date" sign: in the area list (row turns red, "Out of date"), in the panel ("Out of date: Scale, Overlap", names what changed; else "47 placements, up to date"), and an amber floating button in the viewport.
4. Update Parts: Place Parts becomes Update Parts when the area has parts, and replaces them; it never adds a second set. Works with or without the preview on. The same button floats in the lower right of the viewport, above Flip Side (it also reads Place Parts and Replace Spot).
5. While a preview shows what would replace them, the old parts are hidden. Clear Preview, saving, errors, choosing another area and undo show them again. No file is saved with them hidden. The Pass still counts them as visible (the_pass.visible), so Order Up! leaves nothing out.
6. Changed by hand: every update asks.
   - Moved / added / kept before / redone as a spot: Keep or Replace. Deleted: Leave Open or Cover Again. Keep and Leave Open are the defaults. Kept parts count as cover.
   - The choices are also in the panel while the preview is on, and the preview follows them. Recolored parts are mentioned (new parts get the Source's color).
7. Redo Spot (fondant_spot.py, view3d.zk_fondant_spot; button in the panel once an area has parts).
   - Click or drag over placed parts, or an open place, in the viewport (picked ones red; Ctrl removes, Backspace undoes, [ ] or Shift+wheel brush size, Enter / right-click / Preview Spot goes on, Esc cancels).
   - Then the preview shows only the spot's new parts; the panel's settings are the spot's until Replace Spot or Cancel Spot, after which the area's own come back. Settings changed before Redo Spot count for the spot only.
   - The area's other parts stay untouched and count as cover. A spot stays on the UV map its area was laid out by.
8. Planner (fondant_surface.plan_cells: cover, leave, only).
   - Only the surface the staying parts don't hide is laid out (fondant_edges.Cut), its edge followed to 1/80 of a part's smaller side.
   - Straight open edges are followed inside a spot too, so a course that crosses the spot is continued along the edge.
   - New parts take height steps around the ones that stay. In a redo a part may be 3.5% larger than Scale (2% otherwise), so one part fits in the place of one.
9. Parts placed with the earlier test builds (collections "Fondant <area>", "Fondant <area>.001" ...) are taken over at the first preview or update: "Placed by an earlier version".

Bug found and fixed while building: a surface cut twice (spot or kept parts, then Follow Edges strips) gave its samples to the wrong piece; 1 to 4% stayed open and up to 40% more parts were used (tests test_cover_everywhere, test_a_spot_is_closed_again).

### Results
- Spot redo on six shapes (user's panel, notch, bend, folds, saddle, flat), 1 / 4 / 12 parts, same Scale and 0.5 / 1.4: independent ray test 0.00% open (test limit 0.1%). On flat, bend and saddle 1 -> 1 or 2, 4 -> 4, 12 -> 12 parts; on slanted panels a spot takes about 15 to 30% more parts than it had.
- Whole area again around two parts that stay: 0.00% open, part count within a few of a plan from scratch.
- Without a redo every plan is unchanged.
- Real parts on the bends test: PALLET on the S bend 85 parts, 4 picked, redone at half size with 15; then Scale 1.1 around those 15: 51 new parts, 0.00% open.

### Overhead
- Preview off, not picking: nothing new except the button's check while the Fondant panel is open (compares two short texts, 14 microseconds; one of the area list per redraw).
- Preview on: two more app handlers (save_pre, save_post), gone with it. One draw call per redraw. Triangles per redraw with BUILDed parts of 4,412 triangles: 0.35 million at 80 placements, 1.4 at 312, 4.9 at 1105.
- Finding an area's parts: 1.2 / 5.7 / 16.5 ms at 85 / 360 / 1230 parts, only when a preview is planned or at a click.
- Replan of a redo: 0.4 / 0.7 / 1.6 s at 85 / 360 / 1230 parts (container).
- Redo Spot: one modal, two draw handlers; mouse moves cast no ray unless the button is down.

### Weak spots and unverified
- OpenGL. (Speed on the user's graphics card: check b OK, 2026-12-23.)
- Only saved areas (Pick Area) were linked: a plain target got a new collection at every Place Parts. Solved 2026-12-23, see "Whole meshes: build".
- A combined group comes back from a rebuilt save as single parts, so it is not found and counts as deleted.
- A part both renamed and moved, or moved and put in another collection, counts as deleted (and stays).
- Larger new parts can reach over parts that were kept.
- Anything parented to a replaced part loses its parent.
- An update gives the parts the Source's color.

### User's test (2026-12-23)
All checks a to l of the checklist section "Fondant redo test build (2026-12-22)" are OK (b = smooth on the user's graphics card; l = in game). Check m belongs to "Edge side".

## Edge side: courses by the part's long side (held 2026-12-22) [released 0.12.28]

### Held files and test build
Task "Fondant edge side 2026-12-22", held 2026-12-22 23:21 America/Chicago. It carries out the project doc claude/handoff_fondant_edge_side.md, items 1 and 2 (user, 2026-12-22: "build item 1 on top of the held Fondant files and item 2"). Nothing released; version stays 0.12.27.

| File | md5 | Base |
|---|---|---|
| fondant_surface.py | 607ac43c | held copy 4d0e3a9a |
| fondant_edges.py | c6c6f269 | held copy e61da683 |
| fondant_preview.py | d28c53b2 | held copy 31034428 |

Every other held file of the redo task is unchanged.

- Test zip: Claude outputs\test_builds\ziggys_kitchen-0.12.27-fondant-redo-test-2026-12-22b.zip, 44 files, 24,007,810 bytes, md5 25b46c993f3eae3148c3480014aa76c0. It holds the redo and this change and replaces the zip of the same name without the b (md5 2ca7e2ba).
- Tests: run_changed.py on the three files, on the files of the exact zip: 193 tests, 0 failures, 0 errors, 0 skipped.
- Edited tests: test_fondant_edges_1222.py (12e0bd3e: classes LongSide, LeftOut), test_fondant_redo_1222.py (874ed98d: a redo with such a part).
- Install smoke on the exact zip passed (over the older test build, without a restart). release.py dry run passes.
- Not seen in real Blender, not in game at build time. The user tested it 2026-12-23, see "User's test (2026-12-23)" below.
- Work folder: Claude outputs\work_fondant_edge_side_2026-12-22\ (new\ = the files as held, study_b.tgz = scripts, Fondant_edge_side_before_after.png = the skirt before and after, drawn with the add-on's own preview code).

### Cause
- User's report: "Follow edges only worked for part of this mesh. Why?" (Part 02 | Bow skirt, STORAGEPANEL, Outward -Y).
- The Outward Axis alone decides which side of a part counts as its length. For STORAGEPANEL on -Y that is the short side.
- Courses were laid with that side along the edge, so parts stood on end and took nearly twice as many. They were dropped as too costly on two of the skirt's three UV islands.

### What was built
1. Courses go by the part's long side, whichever way round the Outward Axis puts it (fondant_surface.Plate.upright / longer; _course_width, _courses, _follows; fondant_edges straight_runs, clipped_runs). When rows and courses are laid together, the rows' direction also means the long side (_choose_layout).
   - Differs from the handoff, which recommended turning the whole plan a quarter and turning the parts back. That was tried first and gave the same skirt (373 parts, 29.0 m2), but it also changed ordinary rows on shapes the user had checked (Egg Crate 869 -> 879, Zigzag 453 -> 451, S Wave No UV with Follow Edges off 405 -> 414).
   - The planner can already lay parts crosswise, so only the courses were changed and nothing has to be turned back.
2. The panel's report has a line when Follow Edges was left out because courses would take over 1.5 times the parts (COSTLY): "Follow Edges left out: over 1.5x the parts", or "Follow Edges left out on 2 of 3 UV islands: over 1.5x the parts". Not red. Plan info "stepped". The wording is Claude's.
   - It will be rare now: on about 1,250 random flat outlines with five part shapes it came up 8 times, all on areas less than about three parts across.

### Results
- Bow skirt: 411 parts and 69.8 m2 past the edge -> 373 parts and 29.0 m2 (Follow Edges off: 356 and 93.8). Courses per UV island 25, 0, 0 -> 25, 21, 19.
- Independent ray test 0.00% open; also 0.00% with Rotation 0.2 rad (381 parts), Overlap 20% (422) and Overhang 20% (373).
- The user's checked shapes, rerun before and after: all counts unchanged, except S Wave No UV with Follow Edges on, 433 -> 426 parts (0.18 -> 0.26 m2 past the edge). Ray test 0.00% open on all.
- On the test file used, Fondant_D2_bends_test.blend, Zigzag gives 453 and S Wave No UV 433 also with the older edges build. The 454 and 436 in "Follow Edges and two maps: build" came from another copy of the file.
- The same part standing or lying (0.335 x 0.80 or 0.80 x 0.335 m) now gives the same plan on six straight-edged outlines.
- Round parts that are longer one way, Overhang 10%, and a redo of a spot or of the whole area with such a part: tested, closed.

### Overhead and weak spots
- Overhead: nothing new (same replan, no handler, timer or key map).
- On the bow a few corners of the rows still poke past the top edge.
- A round outline (disc) still differs by a part or so between standing and lying.

### User's test (2026-12-23)
Check m of the checklist section "Fondant redo test build (2026-12-22)" (Follow Edges on the Bow skirt) is OK.

## Whole meshes: build (held 2026-12-23) [released 0.12.28]

Later the same day the rename build superseded this build's test zip and its fondant_preview.py and fondant_link.py (see "Rename and names used again: build").

### Held files and test build
Task "Fondant whole meshes 2026-12-23", held 2026-12-23 08:42 America/Chicago (HELD.md clock 14:42). Nothing released; version stays 0.12.27.

| File | md5 | Base |
|---|---|---|
| fondant_preview.py | eaece730 | held copy d28c53b2 |
| fondant_pick.py | 60575e0c | held copy 5f1b3845 |
| fondant_spot.py | a5c4e87f | held copy ad3d7dee |

Every other held file unchanged: fondant.py 2d1916f5, fondant_area.py c6a3783d, fondant_edges.py c6c6f269, fondant_link.py 851c47b1, fondant_mix.py 7b25d89c, fondant_solid.py f0d4c925, fondant_surface.py 607ac43c, fondant_uv.py d5eb923d, the_pass.py 040c6fa2, __init__.py 3ea3cdf6, cooking_twine.py 484f3222.

- Test zip: Claude outputs\test_builds\ziggys_kitchen-0.12.27-fondant-whole-test-2026-12-23.zip, 44 files, 23,988,186 bytes, md5 bd4545d0d4e5d3fcd052ed8bc72309b0. It is the live add-on plus every held file. The title bar still reads 0.12.27 public beta. It replaces the redo test zip (...22b.zip).
- Tests: run_changed.py on the three files, on the files of the exact zip: 212 tests, 0 failures, 0 errors, 0 skipped (bpy 5.3.1, container, EGL_PLATFORM=surfaceless). Full run_all.py not run (targeted rule; due at the release). release.py dry run passes.
- New test file: zk_tests\test_fondant_whole_1223.py (20 tests, md5 3a1aa832).
- Edited: test_fondant_redo_1222.py (484e502a, the test "a target that is no area is placed as before" removed), test_fondant_live_1209.py (2e0c79d5), test_fondant_cellfit_1222.py (46ad095a), test_fondant_blender.py (adbadaa4) for the new collection name, run_changed.py (8e985447).
- Install smoke on the exact zip passed: over the redo test build in one Blender session without a restart; whole mesh placed, Scale changed, Update Parts, spot redo, save and reopen, removed from the list (mesh and parts stayed), handler counts unchanged, disable / enable twice.
- NOT seen in real Blender's viewport, NOT in game, not yet tested by the user.
- Work folder: Claude outputs\work_fondant_whole_2026-12-23\ (new\ = the files as held, tests, smoke_whole.py, cost_whole.py).

### User's request
2026-12-23: "Why do only picked areas get the redo? I need it to work on whole selected meshes as well."

### Cause
- What was placed is remembered on the entry of the saved area list, and only Pick Area made entries. A whole mesh had none, so nothing could be found again and every Place Parts added a set.
- Not a limit of the planner. It was listed only as a weak spot in the design notes and had not been raised with the user.

### What was built
1. A Target that is not a picked area goes on the saved list when parts are first placed on it (a preview alone does not), named after the mesh, with a mesh icon. From then on Update Parts, the "Out of date" sign, the questions about parts changed by hand, hiding while previewing and Redo Spot work as on an area. Each whole mesh keeps its own part and settings; choosing it in the list or as the Target loads them. No new button.
2. New property `whole` on the list entry (ZK_PG_fondant_area): its patch is the user's own mesh. That mesh is never changed (no second UV map is written to it) and never deleted: the minus button only takes it off the list, with its own tooltip.
3. Whole meshes are still planned from their own UV map only (or a temporary unwrap when they have none), as before.
4. Pick Area still picks on a whole mesh that is on the list.
5. Placed parts go in a collection "Fondant <mesh name>" (was "Fondant", "Fondant.001" ...).
6. Redo Spot also works when the mesh is hidden, in a collection that is off, or deleted from the scene (the list still holds the mesh, so it also stays in the file). Bug found and fixed while building: Object.ray_cast fails on a mesh that is not in the scene; its triangles are searched instead (fondant_spot.Picking._on_surface).

### Overhead
- No new handler, timer, modal, draw handler or key map. Out of date check 8 microseconds, as before.
- Timings in the container (sphere): 512 faces / 386 parts: replan 0.50 s, Redo Spot starts in 0.15 s; 92,400 faces / 380 parts: 3.9 s and 0.56 s; 92,400 faces / 1412 parts: 6.1 s and 1.0 s (the time goes into the mesh's face count, as for any preview of a whole mesh).
- With a deleted mesh the first click takes about 90 ms more.

### Weak spots and unverified
- Parts placed on whole meshes with earlier builds (collections "Fondant", "Fondant.001" ...) are not linked: nothing says which mesh they belong to. Delete that set by hand once before placing again.
- After taking a mesh off the list, placing on it again adds a second set.
- Editing the mesh's shape is not noticed by the "Out of date" sign (the same for areas); Update Parts follows the new shape.
- One set of parts per whole mesh: placing with another Source replaces the first.

### Open question
Does the user also want a button that puts several selected meshes on the list at once? (Not built.)

## Rename and names used again: build (held 2026-12-23) [released 0.12.28]

### Held files and test build
Task "Fondant rename 2026-12-23", held 2026-12-23 09:20 America/Chicago (HELD.md clock 15:20). Nothing released; version stays 0.12.27.

| File | md5 | Base |
|---|---|---|
| fondant_preview.py | 50b9eb71 (full 50b9eb7159caccb5dc345d7cef0623dc) | held copy eaece730 |
| fondant_link.py | dd49954e (full dd49954e3256d55091250fb71c537f36) | held copy 851c47b1 |

Every other held file unchanged: fondant.py 2d1916f5, fondant_area.py c6a3783d, fondant_edges.py c6c6f269, fondant_mix.py 7b25d89c, fondant_pick.py 60575e0c, fondant_solid.py f0d4c925, fondant_spot.py a5c4e87f, fondant_surface.py 607ac43c, fondant_uv.py d5eb923d, the_pass.py 040c6fa2, __init__.py 3ea3cdf6, cooking_twine.py 484f3222.

- Test zip: Claude outputs\test_builds\ziggys_kitchen-0.12.27-fondant-rename-test-2026-12-23.zip, 44 files, md5 eb0b40c455627abbb186b2bd482ce1f5. It is everything held. It replaces the whole-mesh test zip.
- Tests: run_changed.py on the two files, 221 tests, 0 failures, 0 errors, 0 skipped (bpy 5.3.1, container, EGL_PLATFORM=surfaceless). Full run_all.py not run (due at the release). release.py dry run passes.
- New test file: zk_tests\test_fondant_rename_1223.py (9 tests, md5 a73b5895).
- Edited: test_fondant_redo_1222.py (f7dc6223, one line: listed = False in the earlier-build test).
- Install smoke on the exact zip passed (install, version 0.12.27 public beta, operators, handler counts back to the start after disable, enabled / disabled twice).
- NOT seen in real Blender's viewport, not tested by the user.
- Work folder: Claude outputs\work_fondant_rename_2026-12-23\ (new\ = the files as held).

### User's request
2026-12-23: "Also need a way to rename areas. The ones created from downloaded meshes can be long and not very descriptive."

### What was built
1. Double-clicking a name in the list already worked but changed only the list label and was easy to miss. Now a "Name" field sits under the list for the chosen entry (panel only, exact value).
2. Either way, renaming an area also renames its patch object, the patch's mesh data and the collection of its parts ("Fondant <name>"). A whole mesh keeps its own name; only the list label and the collection change.
3. An empty name goes back to the patch's name. A name another object already has is numbered by Blender (.001) and the list shows that.
4. name on ZK_PG_fondant_area is now our own StringProperty with update=_renamed. Checked: a file saved with the whole-mesh build opens with its names intact.

### Bug found and fixed
In every held build since the redo build (never released): parts placed before areas kept a list were looked for by the collection name "Fondant <area name>". Area names are used again after an area is removed (_patch_name takes the first free number). Place parts on an area, remove the area (its parts are meant to stay), Pick Area somewhere else on the same mesh: the new area had the same name, the button said "Update Parts", and pressing it deleted the old area's parts (reproduced headless: 32 of 32 gone).
Fix: new BoolProperty listed on the entry, set for every area picked and every whole mesh added from now on; fondant_link.earlier() returns nothing for those. Areas in older test files (listed False) are still found by name, and a rename carries that over.

### Overhead
- Nothing new runs in the background; _renamed runs only when a name is edited. No handler, timer, modal, draw handler or key map added.

### Weak spots and unverified
- Renaming while Pick Area or Redo Spot is running, tested headless (2026-12-23, throwaway probe, not kept as a test): during Redo Spot the spot still replaces 1 part and the count stays 32; during Pick Area the new area is made and both entries keep their names. Not seen in real Blender.

## Released in 0.12.28
Released 2026-12-23 10:24 America/Chicago (release_history.md). The user's tests of the whole meshes and rename test build, checks a to k, passed (2026-12-23). Statements above that a build is held or not tested are as of that build.

## Optimize step: findings and decisions (2026-12-23) [parked]
Parked with mirroring (user, 2026-12-23): "For now, let's put mirror and optimize on hold and get what we have working so it can be released." Order when picked up again: Optimize, then mirroring.

### User's wish
2026-12-23: before mirroring, an optimize step, "Something like the reverse of the Chopping Board tool" (many small parts to fewer large ones).

### Finding
In the held planner Scale is the LARGEST part; parts get smaller only where the surface bends or ends. So raising Scale already merges. Test on a made-up hull section (10 m flat, quarter bend of 2 m radius, 6 m flat, 12 m long; part 1 x 0.75 m, Overlap 5%), 0 uncovered in every run:

| Scale | Parts | Farthest off the surface at the bend |
|---|---|---|
| 1 | 351 (286 flat, 65 at the bend) | 4.2 cm |
| 1.5 | 152 | 4.6 cm |
| 2 | 90 | 6.4 cm |
| 3 | 45 (29 flat, 16 bend) | 6.5 cm |
| 4 | 34 | 12.2 cm |

The allowed stand-off grows with the part (STANDOFF is a share of its smaller side), so bends get coarser too.

### Proposal (not built, not decided)
- A second Scale for flat areas (big parts on flats, Scale on bends): about 94 parts at 4.2 cm for that hull (estimate: 29 + 65, not run).
- Inside the planner, not a merge after placing: Update Parts would see merged parts as deleted by hand.
- Bigger parts also enlarge trim and texture (same concern as the Chopping Board's plain-parts list).

### Later
- Reuse Fondant's code in the Chopping Board (user, 2026-12-23: "I would like to reuse the code we develop for Fondant in Chopping Board at a later date."). broom.py merge_blocks already groups full cells into k x k blocks and could be reused for hand-placed panels.
