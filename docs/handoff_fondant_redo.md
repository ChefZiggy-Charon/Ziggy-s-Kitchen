# Handoff: Fondant redo, mesh selection step 2

> Step 1 (Pick Area, saved areas) and the follow edges build are both tested and passed, including in game (2026-12-22), except check g, which this step solves. This can start now.

Written 2026-12-22 by the "Fondant mesh selection 2026-12-22" chat. Suggested hold.py task name: "Fondant redo <date>".

## Start
- Read status.md and its HOLD AND COMMIT section.
- Read HELD.md (Claude outputs\unreleased) at the start and right before hold.py.
- Read design_fondant.md, sections "Mesh selection: requirements from the user's interview (2026-12-22)" and "Mesh selection step 1: build (held 2026-12-22)" and "Follow Edges and two maps: build (held 2026-12-22)".
- Read "Blender traps" in release_and_testing.md before writing code.

## State
- 0.12.27 is released.
- Four held tasks: Twine chain power, Fondant cell fitting (passed the user's test), Fondant mesh selection step 1 (tested) and Fondant follow edges (passed the user's test).
- Test zip: Claude outputs\test_builds\ziggys_kitchen-0.12.27-fondant-edges-test-2026-12-22.zip (md5 85acbede54838ef145a8241ad5bbae42).
- The results of checklist "Fondant follow edges test build (2026-12-22)" are in (a to f, h, i OK). Nothing has to be fixed before starting.
- The UV map question is answered (user, 2026-12-22: try both, keep fewer parts) and built.
- Start from the held copies, in a copy outside unreleased\.

## What to build
1. Full-object preview (user, 2026-12-22: "switch to full object previews. The wireframe is just too confusing with complex objects."). Do this first. It is separate from the redo and makes its result easier to judge (Claude's suggestion).
   - It replaces the outlines. It is not an extra mode unless the user asks.
   - Today fondant_preview draws the part's edges as lines: a simplified copy (LOD_STEPS, _cluster_wire), at most 200 edges per part (PART_EDGES) and 250,000 line points for all parts together (WIRE_POINTS).
   - Keep: pink for parts that stand off the surface, orange for uncovered surface, the live replan, and nothing left in the file or in an export.
   - Needs shading, or solid parts read as one flat shape.
   - To decide by testing, not tried yet: draw the part's own triangles with the GPU from the existing draw handler, or use temporary objects. The GPU way adds nothing to the scene, but needs a triangle budget for complex parts and many placements. Temporary objects would be seen by Base Builder and every add-on's depsgraph handlers, and could be saved or exported.
   - Try the GPU way first. Measure it with a complex part and with several hundred placements (overhead rule).
2. Redo. Changing an area's part or settings has to be able to reach the parts already placed (user, 2026-12-22, checklist g: "I can change those values but it does not get reflected in the placed parts."). Today placing again puts a second set on top of the first.
   - Redo a bad spot (the other parts stay put and count as cover), or the whole area with new settings. The user chooses.
   - Parts moved or deleted by hand: a redo asks each time.

Open question for the user: should placed parts update by themselves with every change, or only with a button? Claude suggests a button ("Update Parts") plus a clear sign that the placed parts no longer match the area's settings, because an update replaces parts and could undo hand edits.

## Notes
- Areas don't yet remember which parts were placed (only the collection name "Fondant <area name>"). Step 2 needs a link from area to parts that survives moves, renames and Base Builder rebuilds, without a custom property that would reach an export.
- fondant_pick.Picking can be reused to pick the spot.
- plan_cells has no notion of existing cover yet.
- Courses along edges exist now (Anchor.edge). A spot redo has to decide what happens to a course that crosses the spot.
- A picked patch has two UV maps (fondant_uv.target_maps). The redo should stay on the map that was used.
- Step 3, after this: optional mirroring.

## Rules that apply
- Heads-up first.
- Previewable before committing.
- Never highlight what the user hasn't picked.
- Overhead rule: handlers, key maps and modals exist only while picking.
- Placed parts scale uniformly only.
- The goal is selected meshes, sometimes with different parts, not a whole ship at once. Output is a first pass the user refines.

## Testing
- Targeted tests only (run_changed.py).
- Test files include test_fondant_cellfit_1222.py, test_fondant_areas_1222.py and test_fondant_edges_1222.py.
- Container with bpy 5.3.1 and lz4, ZK_ADDON set to a folder named ziggys_kitchen.
- Base Builder bundle for test_fondant_blender: Claude outputs\work_fondant_r4_2026-12-10\r4_bb.tgz.

## Models
- The build: Opus. Docs and recording test results: a Sonnet agent.
- Say before starting if a cheaper model would do.
- Agents cannot put questions on the user's screen; the main chat has to ask them.
