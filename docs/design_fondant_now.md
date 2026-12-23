# Fondant as it works now
Doc revision: 2 (2026-12-23). Owner of how Fondant works now; design_fondant.md holds the history per build. Update it when a build changes something here. Read only the functions you need: `grep -n "^def \|^class \|^    def " <file>`, then `sed -n` that range.

Code state: released 0.12.28 (D:\NMS_DEV\ziggys_kitchen). Build and test in a copy; hold per status.md HOLD AND COMMIT.

## What it does
- Covers a mesh surface (a picked area or a whole mesh) with copies of one NMS part or combined group.
- One part per cell of the surface, outer faces flush, each its own uniform scale (Scale = the largest), full coverage by default.
- Shows the planned parts whole and shaded before anything is added to the scene.
- Remembers what it placed, so parts can be updated or one spot redone without adding a second set.
- Object Mode, any plain mesh; NMS parts and Fondant's patches are looked through when picking.

## Flow
1. Pick Area (view3d.zk_fondant_pick): grow (stops at 35 degree edges) or paint. Each piece that doesn't touch the others becomes a patch object in the collection "Fondant Areas" and an entry in the list. The original mesh is not changed. Parts go on the side the user was looking at; Flip Side changes it. A patch gets the model's own UV map (if it covers) plus a second map "Fondant unwrap".
2. Or set Target to a whole mesh. It joins the list only when parts are first placed on it.
3. Preview Coverage (zk.fondant_preview): _build reads the part's flat face, plans from each map, keeps the one with fewer parts, adds height steps, draws. Settings changes replan after a short pause (timer).
4. Place Parts (zk.fondant_commit): runs any pending replan, copies the Source to each planned place into "Fondant <area or mesh name>", records them on the list entry. The preview ends.
5. Redo: a changed setting shows "Out of date". Update Parts replaces the set. Redo Spot (view3d.zk_fondant_spot) picks placed parts or open places and replaces only those; the other parts count as cover. Parts changed by hand: the user is asked (defaults Keep, Leave Open).
6. Rename: the Name field under the list (or double-click). Renames the patch, its mesh data and the parts collection; a whole mesh keeps its own name. A minus button removes the entry (deletes the patch, never a whole mesh; placed parts stay).

## Module map
Sizes: released files.

fondant.py (1 KB): data classes only. SurfaceSample; Anchor (center of a part's outer face, with size, edge); Coverage (the plan).

fondant_area.py (16 KB, numpy only): which faces belong together, matched by vertex position.
- Surface: one clicked object read once; grow (click), dab (brush), pieces (separate areas), toward / turned_over (side), patch (faces for the patch mesh).
- _matched: welds vertices by position. sharp_enough: the edge angle limit.

fondant_pick.py (33 KB): Pick Area in the viewport.
- ZK_OT_fondant_pick: the modal. Picking: its state (click, stroke, undo, regrow). Target: one object being picked.
- surface_under: ray cast through parts and patches. plain_meshes, is_part.
- make_patch / make_patches: patch objects. add_fresh_map: the second UV map.
- banner, buttons, draw_heads_up, _draw_highlight: heads-up.

fondant_preview.py (59 KB): panel, data, live preview, placing, buttons.
- PartSettings, ZK_PG_fondant, ZK_PG_fondant_area: the data. KEPT: the settings each entry keeps.
- _changed, _target_changed, _area_chosen, _renamed: property updates. active_area: the entry whose patch is the Target.
- start_preview, _build, _plan (best map), _redo (what a redo replaces), _replan, flush.
- _drawing, _gap_cells, _draw_preview, _depsgraph_changed, _preview_handlers: the preview.
- _place, _copies, _whole_mesh, _collection_for, _remember: placing.
- out_of_date, is_placed, commit_label, report_lines, draw_questions, draw (the panel), ZK_UL_fondant_areas.
- ZK_OT_fondant_commit, ZK_OT_fondant_area_remove, ZK_OT_fondant_flip, ZK_OT_fondant_commit_button, ZK_GGT_fondant_flip (floating buttons).

fondant_surface.py (70 KB): the planner (cell fitting).
- plan_cells: entry. Args overlap, rotation, skip, overhang, follow; redo: cover, leave, only. MAX_PARTS 3000.
- outer_plate: the part's flat face (Plate). _Layout: rows and cells on a UV island. _choose_layout: fewest parts of a few directions.
- _courses / _along_edges: Follow Edges. _fit: one part to a cell. _slide, _recut, _grow, _prune: clean-up.
- _Edge: Overhang limit. _left_over: redo surface. _coverage: the report.
- Tunables are constants at the top (STANDOFF, TURN, OVERSIZE, MAX_OVERHANG, COSTLY...).

fondant_edges.py (20 KB, numpy only): straight_runs of the open edge; Trimmed (strips cut off for courses); Cut (only the surface a redo still needs); clipped_runs.

fondant_uv.py (27 KB): mesh and UV reading, cached.
- analyze (weld, islands, SHARP 35 degrees, folds split), sample, mesh_arrays, target_mesh, target_maps.
- _temporary_unwrap (with _quiet_handlers), unwrap_mesh, add_fresh_map. clear_cache.

fondant_mix.py (5 KB): step_heights, so overlapping parts in one plane don't flicker (1.1 mm).

fondant_link.py (15 KB): which placed parts belong to an entry.
- Record (the stored list), read, find (by place, then by name inside the entry's collection), Found.
- earlier / adopt: parts from test builds before the list. signature / changes / as_placed: "Out of date".
- faces_of, places_of: cover and leave for the planner. veil / unveil: hide parts a preview replaces.

fondant_solid.py (10 KB): Shape, Drawing, shape_of, part_shader: instanced shaded preview, nothing in the scene.

fondant_spot.py (22 KB): Redo Spot. ZK_OT_fondant_spot (modal), Picking (parts and open places under the mouse; _on_surface), Spot.

## Data (scene.ziggys_kitchen.fondant)
ZK_PG_fondant: the panel's PartSettings (source, axis, turn, scale, overlap, fill, overhang, follow, flip), target, areas, area_index, redo_own, redo_deleted, pick_tool, pick_sharp, pick_angle, pick_material, pick_piece, pick_brush, spot_brush. Unused, kept so old files load: plan_from, fill_poles, auto_turn, mixed_sizes, arrangement, rotation, gap_fill.

ZK_PG_fondant_area (one list entry, with its own copy of PartSettings):
- name (update=_renamed), patch, whole (patch is the user's own mesh).
- listed: picked or added since entries keep a part list; fondant_link.earlier returns nothing for it.
- placed (the part list, JSON), placed_with (settings used), placed_source, placed_count, collection.
- veiled: names of its parts a preview has hidden.

## Rules and traps (don't break these)
- Parts scale uniformly only. Negative scale is wrong for the game.
- Nothing is written on placed parts (a custom property could end up in an export). Parts are never taken as "the placed one" by name alone: names are handed out again.
- A whole mesh is the user's: never changed (no second UV map), never deleted, never renamed.
- Update Parts replaces; it never adds a second set. It runs from a button, not by itself (user). Changed-by-hand parts are asked about.
- Previewable before committing. The preview adds nothing to the scene. No file is saved with parts left hidden (save, undo, errors and Clear Preview show them); The Pass still counts hidden-by-preview parts as visible (the_pass.visible).
- Temporary unwrap: only from a click, never the replan timer, with all depsgraph handlers set aside (_quiet_handlers), else crashes or other add-ons delete parts.
- A stored setting whose meaning changes gets a new property name (turn, fill); saved files keep old values.
- A new module goes into __init__.py's reload list.
- Overhead: nothing runs while the preview is off and nothing is being picked. No handler, timer or key map without the overhead note (status.md General rules).
- Heads-up first; American English; no hard-coded D:\NMS_DEV paths; works with any Base Builder fork (ObjectID / GroupID, matrix_world).
- Object.ray_cast fails on a mesh that is not in the view layer (fondant_spot.Picking._on_surface has the fallback).

## Tests (zk_tests)
Any fondant*.py change runs all test_fondant_*. test_fondant_blender.py needs the Base Builder bundle. EGL_PLATFORM=surfaceless draws for real in the container.
- test_fondant_cellfit_1222: the planner (own ray test), unwrap handlers.
- test_fondant_areas_1222: Pick Area, patches, the list, side, Overhang.
- test_fondant_edges_1222: Follow Edges, two maps, long side.
- test_fondant_redo_1222: Update Parts, Redo Spot, the part link, shaded preview.
- test_fondant_whole_1223: the redo on whole meshes.
- test_fondant_rename_1223: renaming; names used again.
- test_fondant_live_1209, _round3_1210, _round4_1210, _uv_1211, _d24_1211, _blender: live preview, buttons, unwrap, Place Parts smoke.

## Open weak spots
- Whole-mesh parts from builds before 2026-12-23 ("Fondant", "Fondant.001") are not linked: delete that set by hand once.
- Editing a target's shape is not noticed by "Out of date" (Update Parts follows the new shape).
- A combined group rebuilt from a save comes back as single parts and counts as deleted. A part both renamed and moved counts as deleted (and stays).
- Parts reach past sharp corners and round outlines; narrow ledges get many small parts.
- Surfaces crumpled within one cell keep a few parts up to 0.75 m off.
- OpenGL preview drawing is untested.
- Open question to the user: a button that puts several selected meshes on the list at once? (Not built.)

## Parked (on hold, user 2026-12-23)
- Optimize step (many small parts to fewer large ones), comes first: design_fondant.md "Optimize step: findings and decisions".
- Mirroring: claude/handoff_fondant_mirror.md (master zk_docs\handoff_fondant_mirror.md).
- Reuse of Fondant's code in the Chopping Board, later (user): design_fondant.md, same section.
