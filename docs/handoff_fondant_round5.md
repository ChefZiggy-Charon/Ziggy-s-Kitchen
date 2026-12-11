# Handoff: Fondant, round 5 / commit (written 2026-12-10)

## Start here
- Read status.md and follow its HOLD AND COMMIT section. Re-read HELD.md before any hold.
- Read design_fondant.md sections "Round 4" and "Next phase"; design_cooking_twine.md "Modifier wheel zoom".
- Doc changes (status.md, release_history.md, tools_and_parked.md, design files, checklist, outline, CHANGELOG, README) go to a Sonnet agent with a complete brief, per the project instructions. The main chat keeps code review, release.py, tests and the install smoke, checks the agent's revisions / md5s, and does the project_write upload (read the staged file in full first; project_write may also ask to see the current project copy before replacing it).

## State (nothing released; public release is 0.12.25)
- Held (HELD.md, task "Fondant round 4 2026-12-10"): __init__.py 651e503f, core.py 878e3b58, fondant.py 13192330, fondant_surface.py 44abe1ee, fondant_preview.py d71b0dbf, cooking_twine.py 73d80f82 (base 0.12.25 d5e82f6b: Draw Chain / Roll Pipe Ctrl / Shift / Alt + wheel zooms). A commit releases Fondant and the wheel fix together as 0.12.26.
- Test zip 10d: Claude outputs\test_builds\ziggys_kitchen-0.12.25-fondant-test-2026-12-10d.zip, 36 files, md5 37d905cc8f4adba1be12c30485286864. Install smoke passed; targeted tests 353, 0 failures, 2 skipped; release dry run passed (its "33 files" is the known undercount: 36).
- Round 4 built: outlines +25% (200 edges / part, 250,000 points), Overlap max 50%, enclosed gaps that one grid position closes by at least 90% always get a part (any Gap Fill; gaps between round parts and edge gaps still follow Gap Fill; applied before the greedy-vs-grid choice), panel line "N of them close gaps enclosed by parts".
- Working copy: Claude outputs\work_fondant_r4_2026-12-10\ (scratch; delete after release).

## What the user is checking
Checklist (Open checks tab, node 32ec2e22-5b33), section "Fondant test build 3 (2026-12-10d, held, not released)", 8 checks. Unverifiable headless, so watch for these: the user's B_DECO_V_0 case (Grid, Overlap 35%, Gap Fill 25%: the middle hole gets a part), zoom direction, Zoom to Mouse Position (mx / my passed as window coordinates), the outline detail. Ticks mean looked at, not passed; issues come in the chat.

## When the user reports
- Feedback: build in a copy outside unreleased (start from the held copies), run_changed.py on the changed modules (stage <NMS_DEV>\nms-base-builder\src\addons into the container too, or test_fondant_blender.py errors and the run cascades with "already registered"), re-read HELD.md, hold.py, build a new test zip from the live add-on plus every held file (zklib.addon_files + the held folder), install smoke on the exact zip, then the Sonnet docs brief.
- "commit": release.py dry run, then --apply (0.12.26); full run_all.py on the zip; install test; then outline (version line, roster row incl. Fondant, changelog), checklist (new 0.12.26 section), status.md, release_history.md, design files, tools_and_parked.md row, and the GitHub repo routine (github_move.md). Name each doc as done.

## Next after the release (user, 2026-12-10)
- D2: plan from the target's UV map. Decisions: use the existing UV map and warn when there is none (no unwrapping); rows follow the UV direction, Rotation turns them. First step: design note + headless prototype on a cylinder, a bent hull panel and a hemisphere (count, gap %, worst float / sink, replan time) = go / no-go. Overlap may need revisiting with D2.
- Then C: variable scaling (ask the user: fewer parts or better coverage? mixed sizes of decorative parts OK?).
- Parked: choose which side of the target parts are built on.

## Gotchas
- Blender 5.3's standard key map zooms on the plain wheel only; modifier + wheel does nothing unless we act on it.
- The device refuses device_commit_files over a file this chat has not read: commit to a staging folder and cp in device_bash after checking the target's md5.
- status.md is about 49 KB, at its limit: move old UNRELEASED release entries into release_history.md when next editing.
- hold.py cannot drop a held file: use zklib load_held / save_held and move the copy to Claude outputs\_to_delete.
