# Handoff: Fondant mesh selection, step 1

> DONE 2026-12-22: step 1 is built and held (design_fondant.md "Mesh selection step 1: build"). Next: handoff_fondant_redo.md.

> Cell fitting is built and held (2026-12-22). This may start once the user's test of it passes.

Written 2026-12-22 by the "Fondant phase C 2026-12-22" chat. Suggested hold.py task name: "Fondant mesh selection 2026-12-22" (use the actual date).

## Start
- Read status.md and its HOLD AND COMMIT section.
- Re-read HELD.md at the start and right before hold.py.
- Read design_fondant.md, sections "Mesh selection: requirements from the user's interview (2026-12-22) [not built]" (the spec) and "Cell-fit planner: build (held 2026-12-22)".
- Read "Blender traps" in release_and_testing.md before writing code.

## State
- 0.12.27 is released.
- Held, not released: Twine chain power (cooking_twine.py 484f3222) and Fondant cell fitting (fondant.py 65e24331, fondant_uv.py d3f6b93b, fondant_surface.py ddbdf725, fondant_mix.py 7523f421, fondant_preview.py 6ebd2242).
- Test zip: Claude outputs\test_builds\ziggys_kitchen-0.12.27-fondant-cellfit-test-2026-12-22b.zip (md5 86212e6caf5c1d000defc9ba3f96c2a0).
- A crash in the temporary unwrap (No UV target) is fixed and held (task "Fondant unwrap crash 2026-12-22"); the user's retest is pending.
- Waiting for the user's test (checklist "Fondant cell-fit test build (2026-12-22)").
- FIRST ask for / read the results. Findings may change the planner that step 1 builds on; fix those before step 1.
- Start from the held copies, in a copy outside unreleased\.

## Build order (confirmed by the user 2026-12-22)
1. Pick an area: click and grow to sharp edges, paint add / remove in the viewport, material or loose piece as the limit (only the piece clicked). Separate patch object, with the original left whole. Saved list of areas, each with its own part and settings. Automatic side with a live flip button. Overhang per area.
2. Redo a spot or the whole area, asking about hand-edited parts.
3. Optional mirroring.

This handoff covers step 1 only.

## Check before building
- Downloaded meshes often have split vertices, so growing over connected faces may stop early. Test on a real imported model, growing by vertex position. Test_Data has viper-mk1.zip, viper-mk-2.zip and the yts-27 freighter. HoG.blend's MainShell in D:\Claude_Blender\HeartOfGold2 is a real ship mesh with no UV map (that folder is read-only for us).
- The planner already welds vertices by position and ends islands at 35 degree edges (fondant_uv.SHARP). It has an overhang limit constant (fondant_surface.MAX_OVERHANG 0.35) that per-area overhang can build on.
- The preview runs only in Object Mode, and picking must work there (the user didn't choose Blender's Edit Mode). Piping Bag (mesh_curves.py, Pick Segments) is the in-add-on precedent for picking in the viewport.

## Rules that apply
- Heads-up first.
- Previewable before committing.
- Never highlight what the user hasn't picked.
- Overhead rule: handlers, key maps and modals exist only while picking.
- Placed parts scale uniformly only.
- The goal is selected meshes, sometimes with different parts, not a whole ship at once. Output is a first pass the user refines.

## Testing
- Targeted tests only (run_changed.py; fondant_mix.py is mapped).
- Test files now include test_fondant_cellfit_1222.py.
- Container with bpy 5.3.1 and lz4, ZK_ADDON set to a folder named ziggys_kitchen.
- Base Builder bundle for test_fondant_blender: Claude outputs\work_fondant_r4_2026-12-10\r4_bb.tgz.
- Study and prototype: Claude outputs\work_fondant_c_2026-12-22 (FINDINGS.md).

## Models
- Picking and planner work: Opus. Docs: a Sonnet agent, per the project instructions.
- Say before starting if a cheaper model would do.
- Agents cannot put questions on the user's screen; the main chat has to ask them.
