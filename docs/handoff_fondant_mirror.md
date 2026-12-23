# Handoff: Fondant step 3, mirroring

> ON HOLD (user, 2026-12-23). Optimize comes first. The held Fondant work is released (0.12.28).

Written 2026-12-22 after the "Fondant redo 2026-12-22" build, updated 2026-12-23 after the "Fondant rename 2026-12-23" build. Suggested hold.py task name: "Fondant mirroring <date>".

## Start
- Read status.md and its HOLD AND COMMIT section.
- Read HELD.md (Claude outputs\unreleased) at the start and right before hold.py.
- Read design_fondant_now.md, then only the functions you need. In design_fondant.md, only "Mesh selection: requirements from the user's interview (2026-12-22)" if needed.
- Read "Blender traps" in release_and_testing.md before writing code.

## State
- 0.12.28 is released (2026-12-23) with all the Fondant work; nothing is held.
- Start from the released add-on (D:\NMS_DEV\ziggys_kitchen), in a copy outside it; hold per HOLD AND COMMIT.

## What to build
Mirroring the parts of an area or of a whole mesh to the other half of a ship, as an option (user, 2026-12-22: "There may be times symmetry isn't called for.").

## Notes
- Parts mirrored with negative scale are wrong for the game: the correctly mirrored part at positive scale is needed (status.md "Negative scale", Balance Scale).
- Placed parts scale uniformly only.
- The mirrored set should belong to the same list entry, area or whole mesh (fondant_link list), so Update Parts and Redo Spot reach both halves.

## Rules that apply
- Previewable before committing.
- Heads-up first.
- Overhead rule.

## Open questions for the user
Ask at the start; not decided.
- Which plane: the world's X, the target object's own axis, or picked.
- Whether the mirrored half is its own area or follows the first one.
- A whole hull often covers both halves already: what should mirroring do there?

## Testing
- Targeted tests only (run_changed.py).
- Container with bpy 5.3.1 and lz4, EGL_PLATFORM=surfaceless.
- Base Builder bundle Claude outputs\work_fondant_r4_2026-12-10\r4_bb.tgz, extracted next to zk_tests.

## Models
- The build: Opus. Docs and test results: a Sonnet agent.
- Say before starting if a cheaper model would do.
- Agents cannot put questions on the user's screen; the main chat has to ask them.
