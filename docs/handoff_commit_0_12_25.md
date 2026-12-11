# Handoff: commit 0.12.25 and update the GitHub repo
Written 2026-12-09 by the chat "Teleport Chain casing rework". The user asked for this commit ("write the handoff to commit and update the repository"): treat this handoff as the user's "commit" for the work held below. Nothing else may be released without asking.

## Model and effort
**Sonnet 5.5, medium effort.** The work is scripted and procedural (release.py, test runs, doc edits by script); no design or geometry decisions. Opus is not needed and costs more. Raise to high effort only if release.py refuses, the full suite shows new failures, or a merge is needed. Doc edits still go to a Sonnet agent per the project instructions (the commit chat may do them itself if it is already Sonnet, but keep the master / revision / upload-from-file rules).

## Start
1. Read status.md (revision 77 or later) and follow HOLD AND COMMIT, especially "A commit is not finished until the docs are". Device folder D:\NMS_DEV must be connected (device_bash, $HOME/mnt/NMS_DEV; scripts need `--nms-dev "$HOME/mnt/NMS_DEV"`).
2. Re-read D:\NMS_DEV\Claude outputs\unreleased\HELD.md and check the md5s below. If anything differs (another task held meanwhile), stop and tell the user what else would go out.

## Held work going out (expected HELD.md, 2026-12-09 15:13)
| File | Held md5 | Task |
|---|---|---|
| collision_catalog.json | 88164270 | Collision data after game patch 2026-12-08 |
| hangar_profiles_v2.json | 822bb6c2 | same |
| known_issues.json | c663ec0b | same |
| cable_rig.py | bb155767 | Cooking Twine Scale section and live Roll Pipe (2026-12-09) |
| cooking_twine.py | d5e82f6b | final merge: feedback round (abc284ce) + Scale / Roll (67dd2f90) + casing rework |
| twine_casing.py | dfeaf6b3 | casing rework (on the feedback round's 27ee261a) |
HELD.md also lists the superseded cooking_twine.py lines (abc284ce, 67dd2f90) and twine_casing.py 27ee261a: release.py handles that; the files on disk are the latest. Dry run on 2026-12-09 15:14: all checks passed, 0.12.24 -> 0.12.25, zip 34 files (33 once twine_snap.py is deleted).

What each task did: status.md UNRELEASED (one bullet per task). Casing design: design_teleport_chain.md "Resolved 2026-12-09"; Scale / Roll: handoff_scale_pipe_roll.md and its UNRELEASED bullet.

## Steps
1. **Delete twine_snap.py first, then release.** twine_snap.py is no longer imported (Show Sockets / Snap Offer were removed) but still sits in D:\NMS_DEV\ziggys_kitchen, and release.py cannot delete files. Ask once with device_request_delete_permission for D:\NMS_DEV (it also covers the repo sync in step 7), then delete D:\NMS_DEV\ziggys_kitchen\twine_snap.py BEFORE `--apply` (if declined, move it to Claude outputs\_to_delete\ and tell the user). This is safe: release.py only compares each held file with the add-on file of the same name, and `--apply` first backs up the add-on as it was (with twine_snap.py) to Claude outputs\_release_backups.
2. `python zk_tools/release.py --nms-dev "$HOME/mnt/NMS_DEV"` (dry run), then `--apply` (patch bump to 0.12.25). `--apply` zips whatever is in the add-on folder at that moment, so the zip leaves twine_snap.py out: expect 33 files (the earlier dry run's 34 included it). No rebuild needed. Confirm the zip's file list has no twine_snap.py.
3. Tests already in zk_tests (nothing to copy or rename): test_twine_casing_1207.py d772f5d8, test_twine_chain_1204.py b2e73eda, test_twine_chain_draw_1204.py 1eb5becd, test_twine_scale_1209.py, test_twine_round_1209.py, test_no_background_cost.py (modal count 4), retired_test_twine_p4_1202.py (already renamed). Check that nothing in zk_tests still imports twine_snap.
4. Full suite in the container on the exact zip: pip install bpy==5.3.* lz4 (Python 3.13), unzip to a folder named ziggys_kitchen, stage zk_tools and zk_tests, run run_all.py with ZK_ADDON pointing at it. Known, not regressions: 2 stale Sous Chefs timer tests (test_sous_chefs_1201 test_no_background_cost, test_sous_chefs_assets_1201 test_register_adds_one_timer...) and 1 preferences error (test_cleaver_1124 test_preferences_survive_updates). 0.12.24 baseline: 754 tests. Last targeted run of the held set: 325 run, 0 failures, 2 skipped.
5. Install smoke (release_and_testing.md): register / unregister twice, core.VERSION "0.12.25 public beta", Use as Casing and Scale Selected (object.zk_twine_scale) registered, twine_snap not imported, no load_post / depsgraph / save_pre handler left after unregister.
6. Docs (a Sonnet agent with a full brief; the main chat uploads with project_write local_path after staging with a NEW stagedPath, checking revisions first):
   - Outline (Claude Doc https://claude.ai/artifact/Lwo851Xi6eyK2MSD7gg3YF): version line, install file name, Cooking Twine roster cell (Scale section, live Roll Pipe, Draw Chain wheel roll + alarm, Show Sockets / Snap Offer removed, casings: one part, never scaled), Sieve / collision data line if the roster mentions the catalog size (2,372 objects, 120 known issues), changelog entry 0.12.25.
   - Checklist (https://claude.ai/artifact/HNn9RvUv3MrLSLpEP6PE5m): new "0.12.25" section at the TOP of the Open checks tab (node 32ec2e22-5b33; read with sinceRev). Checks to add are listed below.
   - status.md: rev + 1, version 0.12.25, changed files + md5s, zip size / md5, the UNRELEASED bullets of the three tasks moved out (summary under "Last release 0.12.25"), Next updated (roll rework next; in-game test of bent cased runs). Keep the file under about 45 KB: move the 0.12.24 detail to release_history.md / tools_and_parked.md if needed.
   - release_history.md: new 0.12.25 entry at the top (rev + 1).
   - Design files: design_teleport_chain.md (casing sections: "held" -> "released 0.12.25"), design_cooking_twine.md (Scale section, live Roll Pipe, Show Sockets / Snap Offer removed, wheel roll, alarm). tools_and_parked.md section 1 Cooking Twine row.
7. GitHub (claude/github_move.md): `python D:\NMS_DEV\zk_tools\sync_repo.py "D:\NMS_DEV\Claude outputs\work_github_2026-11-27\repo_build" --apply`; sync_repo.py --apply removes files that no longer exist in the source, so the repo's ziggys_kitchen\twine_snap.py goes with it (uses the delete permission from step 1); check it is gone. Add the CHANGELOG.md entry (from the outline's changelog) and the README version line. The user commits, tags v0.12.25 and attaches the zip in GitHub Desktop; Claude never handles credentials. Repo is still private.
8. Final reply: name each doc as done (outline, checklist, status.md, release_history.md, design files, tools_and_parked.md, repo files) and say which tasks' work went out.

## Checks for the 0.12.25 checklist section (none seen in real Blender or in game yet)
Collision data
- Sieve on a known ship: report runs, no errors, the 3 changed corvette scenes (cockpit_1x2_e, wing_o_0_l, wing_o_0_r) look right; new DECAL_* entries show as potential issues.
Draw Chain / Teleport Chain
- Mouse wheel over the 3D view rolls the preview by the Rotation Increment; Ctrl / Shift / Alt wheel and the sidebar still zoom / scroll.
- Red alarm triangle at the mouse for a teleport cable over 10 m and for a plan that cannot build.
- Connect Selected with Teleport Chain on makes a chain (no separate Teleport Chain button in the panel).
- Show Sockets / Snap Offer are gone; default click snapping still works.
Casings (new rules)
- Use as Casing with only a part selected: part centered on each node, longest side along the line.
- Use as Casing with a node + part selected: every node gets the part as placed.
- Two parts, or an unevenly scaled / mirrored part: refused with a clear message.
- Built casing pieces all show scale 1 (or the part's own even scale) in the N panel.
- In game: a straight cased run, a BENT cased run (never tested before), and a Continuous run: walk through, check the joints / openings and that nodes work.
Scale section and Roll Pipe
- Thickness field shows the active cable's scale; Scale Selected sets X = Y, length unchanged; teleport cables are skipped and reported.
- A new cable made after a thick one starts at normal thickness; Subdivide / Split keep thickness.
- In game: one thick power or pipe cable through the real export (does the thickness survive?).
- Roll Pipe: wheel rolls the selected pipes live; click / right-click / Enter keeps; Esc restores; Ctrl+Z / Delete do nothing while it runs.
Overhead
- No new lag on a 1500-2000 part ship in Material Preview, BBE on and off, with Cooking Twine open.
