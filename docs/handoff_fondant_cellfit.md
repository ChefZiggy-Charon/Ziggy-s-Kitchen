# Handoff: Fondant cell-fit planner and test zip
> DONE 2026-12-22: built and held; see design_fondant.md "Cell-fit planner: build".

Written 2026-12-22. Suggested hold.py task name: "Fondant cell-fit 2026-12-22" (use the actual date).

## Start
- Read status.md and its HOLD AND COMMIT section.
- Read HELD.md at the start and again right before hold.py.
- Read "Blender traps" in release_and_testing.md before writing code.
- Read design_fondant.md "Cell-fit planner: study and decisions (2026-12-22) [not built]" (results table, causes).

## Decisions (user, 2026-12-22 08:58 America/Chicago)
Replace Fondant's planner with cell fitting and build a new test zip, BEFORE mesh selection.
1. Outer faces flush with the surface, as in the Codex file.
2. Free per-part uniform scale (REVERSES the fixed 100/75/50% steps decided earlier that day).
3. Messy areas: full coverage by default; Gap Fill controls skipping tiny slivers.

Reference: D:\Claude_Blender\Fondant\Fondant_D2C_Codex_Fitted.blend ("That's how I want the coverage"), with build.py and verify.py beside it. That folder is read-only for us.

## State
- The phase C build failed the user's test: coverage not close enough (gaps at bends while the panel said 0.2%).
- Held: Fondant phase C (fondant.py ac1dc851, fondant_uv.py e7e4a2d1, fondant_preview.py e3e801d8, fondant_mix.py a0b079f1) and Twine chain power (cooking_twine.py 484f3222).
- Do NOT commit until the new planner replaces phase C: a commit releases both.
- Prototype and results: Claude outputs\work_fondant_cellfit_2026-12-22\ (cellfit.py = planner; common.py, run.py, extras.py, sweeps.py, render.py, picture.py = harness with container paths; results*.txt; comparison.png). cellfit.py is numpy only, works from mesh + UV, and is dense prototype code: rewrite it readably.

## Build steps
1. Outer plate = the largest solid rectangle of the part's outward side, from a height map.
2. Weld vertices by position (mandatory: s_aft with split vertices went from 82 to 631 parts) and split UV islands that fold over themselves.
3. Per island choose the direction (UV axes or best-scoring), long side along or across, fewest cells.
4. Cut rows, then columns per row, by part size and surface turn (22.5 degrees per cell).
5. Clip triangles to each cell, raise the plane over them, project along surface normals, size and center one part, choose the in-plane angle needing the smallest part, slide spare size off open edges.
6. Cut again where too big, too bent or overhanging.
7. Drop parts whose cell others already hide (across islands), then apply height steps on the outer faces.

## Settings
- Scale = the largest part.
- Overlap = minimum overlap where size sets the spacing.
- Gap Fill = skip parts that would newly hide less than a share of a part. 100% must mean full coverage and the default must be full coverage: choose the mapping and tell the user. (Skipping under 2% gave s_shoulder 161 parts / 0.70%, AftSide 647 / 0.13%.)
- Mixed Sizes, Auto Turn, Arrangement, Fill Poles: remove from the panel; keep hidden properties so old files load (the rule used for plan_from).
- Stand-off limit: prototype default 11% (8 / 11 / 16% gave Zigzag 524 / 449 / 395 parts). Keep it internal unless the user asks.

## Keep / replace
- fondant_uv.py: keep mesh analysis, islands, vertex normals, samples, caches, temporary unwrap (only from a click: crash rule). Replace _anchors, _hits, _fill_enclosed, the plan_uv solve, Fill Poles.
- fondant_mix.py: keep step_heights (fed outer-face planes); drop _mix, _fillers, Auto Turn.
- fondant_preview.py: place by the outer plate, not the contact point.
- The panel's "uncovered" must be the surface-normal test.
- Rethink the float / sink report and the checked Scale (the new planner bounds stand-off itself).

## Limits (weak or unverified)
- Creases: s_shoulder takes 2x the parts, sizes down to 0.12, up to 0.32 m proud.
- Jagged outlines: s_neck 26.5% overhang (was 31.1%). Round parts: 1.6x the parts.
- Part backs show on the far side of thin open sheets (accepted by decision 1).
- Tiny parts: consider a minimum size.
- Not run in the add-on, the live preview, on the user's PC or in game. Not run at the user's Overlap 30 / 26.42.
- No raw downloaded ship tested (Test_Data viper-mk1.zip, viper-mk-2.zip, yts-27). Same-plane overlaps not counted.

## Acceptance
- Bends shapes and s_* patches: at most 0.1% open by ray test along surface normals with real part meshes.
- Part counts near the study's.
- The panel figure agrees with the ray test within 0.1 point.
- Small patches replan in under 0.5 s.
- Uniform positive scale and proper rotation on every part.
- No new handlers, timers or key maps beyond today's.
- One raw downloaded ship patch tested before handing over.
- Also run the user's exact settings: Zigzag (STORAGEPANEL -Y, Scale 0.45, Overlap 30, Rows, Gap Fill 50, Mixed Sizes, Auto Turn off) and Saddle (BUILDFLATPANEL +Y, Scale 1, Overlap 26.42, Grid, Gap Fill 25).

## Testing
- Container with bpy 5.3.1 and lz4; targeted tests with run_changed.py.
- Update the test_fondant_* tests that assert the old planner; add a new test file.
- Base zip = the live add-on plus every held file. Claude outputs\work_fondant_c_2026-12-22\base_live_plus_held.zip holds live + Twine.
- Base Builder bundle: Claude outputs\work_fondant_r4_2026-12-10\r4_bb.tgz.
- Run the install smoke, then hold with hold.py on top of the held Fondant copies. Test zip goes in Claude outputs\test_builds\.

## After
- Docs through a Sonnet agent, including a checklist section whose expected numbers state EVERY setting.
- Models: Opus 5.6, High effort, for the planner; Sonnet for docs.
- Next, after it passes the user's test: claude/handoff_fondant_mesh_selection.md.
