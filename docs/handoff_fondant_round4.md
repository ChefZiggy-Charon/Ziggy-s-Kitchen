# Handoff: Fondant, round 4 (written 2026-12-10)

## Start here
- Read status.md and follow its HOLD AND COMMIT section.
- Read design_fondant.md sections "Round 3" and "Identifier rename"; read "History moved from status.md" only as needed.
- Doc changes (status.md, release_history.md, tools_and_parked.md, design files, checklist, outline, CHANGELOG, README) go to a Sonnet agent with a complete brief, per the project instructions. The main chat keeps code review, release.py, tests and the install smoke, and does the project_write upload.

## State
- Fondant (new tool) is built and HELD; nothing is released (public release is still 0.12.25).
- Held set (HELD.md, task "Fondant rename 2026-12-10"): __init__.py 651e503f (released base d5db7c12), core.py 878e3b58 (released base ccf9d7cc), fondant.py f2e2de8b, fondant_surface.py ec19f311, fondant_preview.py f04e4a31 (last three are new files).
- Code identifiers were renamed to fondant on 2026-12-10 at the user's request. Settings saved in older test .blend files reset to defaults.
- Test zip 2026-12-10c: Claude outputs\test_builds\ziggys_kitchen-0.12.25-fondant-test-2026-12-10c.zip, md5 07f1e639c6bcd964c48bf24025fd9c31, 36 files. Install smoke passed.
- Tests: full suite 817, 0 failures, 1 known error (test_cleaver_1124), 26 skipped; Fondant tests 31 with the always-run set.
- The BBE / BB+Charon group round trip passed (user, 2026-12-10).

## What the user is checking
Checklist (Open checks tab), section "Fondant test build 2 (2026-12-10b, held, not released)", 9 checks, covering round 3 in real Blender. Use zip 10c; it behaves the same as 10b. This look is blocking before any commit.

## When the user reports
- Feedback: build the change in a copy outside unreleased, run targeted tests with run_changed.py, hold with hold.py after re-reading HELD.md, build a new test zip from the live add-on plus every held file with zklib.addon_files, then hand the docs to a Sonnet agent.
- "commit": release.py dry run, then --apply; full run_all.py; install test; then update the outline, checklist, status, release_history and design file per the commit rule.

## Open / later
- Variable scaling of placed parts: the user wants it eventually; not started. Needs a design note first, because several sizes turn the one-size cover into a multi-size problem.
- Clearing Source keeps the preview on with a message; the user has not said to change it.
- status.md was about 56 KB at rev 85, over its 45 KB target (about 49 KB at rev 86). Keep it lean.

## Gotchas
- hold.py cannot drop a held file: use zklib load_held / save_held and move the copy to Claude outputs\_to_delete.
- Headless bpy cannot draw, so GPU drawing and panel layout are only checkable by the user, or by plotting the preview arrays with matplotlib as in rounds 1-3.
- Outline levels of detail are vertex-clustered low-poly copies, capped at 160 edges per part and 200,000 line points.
- The spelling test in test_fondant_round3_1210.py looks for the old spelling split as "Fond" + "ont".
