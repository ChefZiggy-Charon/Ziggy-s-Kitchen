# Ziggy's Kitchen add-on — start here (2026-12-23; released: 0.12.28 public beta; nothing held)
Doc revision: 117 (2026-12-23). Master copy: D:\NMS_DEV\zk_docs\status.md, mirrored to this project doc (see "Editing project docs" under HOLD AND COMMIT before changing this file).

This project is the add-on only. Model Monkey (model-pack importer) is a Ziggy's Kitchen tool since 0.11.23; its old separate add-on / mm_docs / mm_tests / mm_tools are retired (history only). Collision research (cables, scaling, station doorways, test ships) is its own project, "NMS corvette collision research"; when research produces a Sieve change, the change is built and released here.
If this chat has no device tools (no access to D:\NMS_DEV), say so in the first reply and ask the user to connect the device before doing any add-on work. (If the device is linked but D:\NMS_DEV isn't connected to the task, device_request_folder_access for it, 2026-11-24.)

## Start of a chat (user, 2026-12-23: less read at the start, longer chats)
- Read this file and, for the tool being changed, its design_<tool> file (Fondant: design_fondant_now.md, not design_fondant.md).
- Read HELD.md (Claude outputs\unreleased) with `tail` for the latest entries.
- Read single functions (grep, then sed), not whole modules.
- Read "Blender traps" (release_and_testing.md) only before writing code.
- One feature per chat, with its test results and fixes. Hand off only when the feature is done.
- Sonnet for docs and test results, Opus for planner work.

## Links
- Outline (Claude Doc, released behaviour only): https://claude.ai/artifact/Lwo851Xi6eyK2MSD7gg3YF (updated for 0.12.28, 2026-12-23; each release updates version line, install file name, roster cell, changelog; the architecture caption "One Panel, Many Tools" is the user's wording)
- Checklist (Claude Doc, the user ticks it): https://claude.ai/artifact/HNn9RvUv3MrLSLpEP6PE5m — tabs **Open checks** (first, node 32ec2e22-5b33, file 4fbf25ba-ddbb) and **Archive** (second, node 9c88d311-5423, file 7d235626-4520). New release sections go at the top of Open checks. Read with sinceRev on the tab node (a whole-doc read is ~130k characters). Docs can't move blocks between tabs: to archive a section, copy it to Archive and delete it from Open checks (check sinceRev first: the user ticks while you work). The checklist owns which sections are open.
- **Checklist ticks (user, 2026-12-11):** each check has two ticks: the first = the user looked at it (NOT that it passed); the second, "OK" = the user confirmed it works. Only an OK tick counts as passed; issues are written into the chats. Some 0.12.23 checks need files the user doesn't have: settled together with Claude.
- Research checklist (other project): https://claude.ai/artifact/XExHBmHoind65as7A23wqB
- Plans: The Pass https://claude.ai/artifact/5nRqA2EjW6fapEpxUAddrp (Phase 1 built; 2 and 3 not) · Piping Bag https://claude.ai/artifact/MGoJnFV43emRwqNboDGEiy · The Broom https://claude.ai/artifact/Y1UoxjboBXPTTqxzVaPMUa (not updated since rev 13; the outline is current) · Corvette camera research https://claude.ai/artifact/MPTPaKjsDEoLu7hGaSc6ez · Kitchen Window calibration Sheet https://claude.ai/artifact/NUuSAuvLy6HHhdEevh5HV3 · Solo icon page https://claude.ai/artifact/PJDp5jjW9d5DqjDwHjpfAW · Fondant: D:\NMS_DEV\zk_docs\design_fondant_now.md (draft plan and history: design_fondant.md)
- Overhead work (project docs): claude/cleaver_overhead_changes.md (released 0.12.1) · claude/bb_watchdog_overhead_plan.md (plan only) · claude/bbe_replication_plan.md
- Tools table, parked items, older notes: claude/tools_and_parked.md (master in D:\NMS_DEV\zk_docs).
- GitHub: private repo "Ziggy-s-Kitchen", local folder D:\NMS_DEV\Claude outputs\work_github_2026-11-27\repo_build (the user commits, tags and publishes; Claude never handles credentials). Private until the user decides. Routine and state: claude/github_move.md; last state: tools_and_parked.md section 6.
- Release history: claude/release_history.md (0.12.18 to 0.12.28), claude/release_history_0_12_early.md, claude/release_history_0_11.md; masters of the first two in D:\NMS_DEV\zk_docs. Add each new release there. Past about 45 KB, move its oldest entries verbatim to the archive (a file over about 60 KB cannot be read whole or uploaded from disk).

## Read on demand (D:\NMS_DEV\zk_docs; only the file for what you are changing)
- Tools: design_the_pass.md · design_cooking_twine.md · design_teleport_chain.md · design_sous_chefs.md · design_sieve.md · design_chopping_board.md · design_broom.md · design_model_monkey.md · design_cleaver.md · design_kitchen_window.md · design_piping_bag.md · design_fondant_now.md (history: design_fondant.md) · design_framework.md (core.py, Solo Mode, title bar, D-pad)
- release_and_testing.md: release traps, "Test environment", "Blender traps", the full HOLD AND COMMIT and General rules text.
- tools_and_parked.md: tools table (section 1; update the tool's row after a release), parked items (2), older facts, scratch and data files (5).
- History: release_history*.md · feedback_history.md · archive\

## HOLD AND COMMIT (user rule, 2026-11-14; scripted 2026-11-16)
Full text: release_and_testing.md "HOLD AND COMMIT, full text moved verbatim". Read it before a release.
- Held work lives in D:\NMS_DEV\Claude outputs\unreleased\, never only in a container.
- "Hold until I commit / say go", or changes asked for without "commit": build and test, then for each changed add-on file `python D:\NMS_DEV\zk_tools\hold.py <file> --task "<this task>" --what "<one line>"`. Do NOT touch D:\NMS_DEV\ziggys_kitchen, the version or a zip. List the work under UNRELEASED.
- Start from the held copy, and build and test outside unreleased\ (hold.py on the held copy itself keeps a wrong base). Re-read HELD.md right before hold.py: it copies over the held copy without merging. If the held md5 is not the one you started from, merge, retest, then hold.
- "Commit" / "go" (in ANY task): `python D:\NMS_DEV\zk_tools\release.py` (dry run), then `--apply` (`--version X.Y.Z` for other than a patch bump). From the device shell add `--nms-dev "$HOME/mnt/NMS_DEV"`. If it refuses, merge, hold again and tell the user.
- A commit releases EVERY task's held files: tell the user which other work went out.
- Tests: while building, targeted only (`zk_tests\run_changed.py <files>` or `--held`); add each new test to zk_tests\. At a release, the full run_all.py on the exact zip (0 errors; skipped tests named) and the install smoke.
- A commit is not finished until the docs are: outline, checklist (new section at the top of Open checks), this file, release_history.md, changed tools' design files (then the GitHub repo). Name each as done. This file holds CURRENT STATE ONLY (size budget about 15 KB).
- Editing project docs: change the master in zk_docs by script, never by retyping; check the project copy's "Doc revision" (project_search) equals the one you started from; raise it by one; stage with a NEW stagedPath; the main chat uploads with project_write local_path, then searches the revision again. LF line endings.
- Docs (project docs, Claude Docs, GitHub CHANGELOG / README) go to a Sonnet 5.5 agent.

## General rules (user)
- **Overhead:** every change is checked for background cost before it is held or released. A depsgraph handler, timer, modal, key-map item, draw handler or per-event poll: say what runs, how often, what it costs. No whole-scene work per update or panel draw. Key maps and handlers exist only while the tool is on. Measure with `_stats` on the 3000-part scene (zk_tests\cleaver_bench.py), record before and after in the design file.
- **Watchers:** a handler or timer is fine when it saves work, never whole-scene work for changes that can't matter or while the feature is off.
- **Heads-up first:** controls a tool is worked with go in the viewport; the sidebar keeps exact values and options. A report is in the heads-up OR the panel, never both.
- **UI conventions:** multi-select result lists; secondary lists collapsed; every report clearable; a toggle is labelled with what it will do (exception Collision On/Off); settings previewable before committing; no redundant buttons; short tooltips on small heads-up icons. Full: design_framework.md (moved section).
- **Solo Mode and title bar:** full rules in design_framework.md (moved section); read before changing either or any heads-up corner.
- Every tool panel has a one-line tooltip (core.TOOLTIPS). Search fields match ObjectID, name, category, underscores = spaces; a typed ObjectID finds that part first.
- American English in all user-visible text; keep RNA identifiers so saved files keep their values.
- Works without Charon Forge, with any Base Builder fork (ObjectID or nms_id + matrix_world only), and on other people's machines (no hard-coded D:\NMS_DEV without a fallback).
- **No non-uniform scale** on NMS parts except cable-type objects (cables: X and Y only, equal; never teleport cables).
- Negative scale (Blender mirror) is wrong for the game: use the mirrored part at positive scale (Balance Scale; it ignores cables).
- Teleporters cannot be scaled (the game resets them to 1). Anything in a Teleport Chain node's safe zone makes the teleport unpredictable.
- The add-on is a public beta ("<version> public beta"); tools carry no "(Beta)".
- Default tool order: The Pass, Model Monkey, Sieve, Balance Scale, Z-Referee, The Cleaver, Chopping Board, Piping Bag, The Broom, Kitchen Window, Sous Chefs, Cooking Twine.
- Batch small changes into the next release. The outline describes released behavior only.
- Collision reports from users or the community are anecdotal: don't assume they're valid.
- Before changing a tool, read "User requirements moved verbatim" in its design file: design_the_pass.md, design_cooking_twine.md, design_sieve.md, design_chopping_board.md, design_broom.md, design_model_monkey.md, design_cleaver.md, design_kitchen_window.md, design_sous_chefs.md, design_framework.md. (Fondant: design_fondant_now.md.)

## One owner per fact (user rule, 2026-11-16)
Update only the place that owns a fact; link elsewhere. Tool rows and parked items: tools_and_parked.md. Released behavior: outline. User checks: checklist. Current state, rules, Next: this file. Release contents: release_history.md. How a tool works inside: its design_*.md (Fondant now: design_fondant_now.md). Data files: zk_collision README. GitHub after a release: github_move.md (sync_repo.py, CHANGELOG.md, README).

## Release
- Source D:\NMS_DEV\ziggys_kitchen, Blender 4.2+ extension, v0.12.28 public beta (released 2026-12-23 10:24 America/Chicago). Per-file md5s: zk_tools\releases\0.12.28.txt. Add-on backup: Claude outputs\_release_backups\ziggys_kitchen-0.12.27-before-0.12.28.zip.
- Zip D:\NMS_DEV\ziggys_kitchen-0.12.28.zip (44 files, 24,008,819 bytes, md5 095b8598219f6f92464d881188440fb3). Full run_all.py on the exact zip: 1013 tests, 0 failures, 0 errors, 16 skipped (named in release_history.md). Install smoke passed twice (over 0.12.27 and fresh).
- Previous: 0.12.27, release_history.md.
- Sieve data ships in the add-on since 0.11.9: when research changes collision_catalog.json / hangar_profiles_v2.json / known_issues.json, hold the zk_collision copies (hold.py) for the next release. The user's Sieve still reads D:\NMS_DEV\zk_collision first (live data).
- Still without an OK tick: checklist 0.12.26, Zoom to Mouse Position with modifier + wheel (looked at, not marked OK).
- Distribution (user, 2026-12-06): public distribution approved.

## UNRELEASED (nothing held; last release 0.12.28)
Nothing held. List held work here as: | Held task | Files still held from it (md5) | Tested by user | Details |

## Next (add-on)
1. Nothing is waiting for a release. Candidates, the user picks: Fondant Optimize then mirroring (on hold since 2026-12-23; claude/handoff_fondant_mirror.md), Kitchen Window, Teleport Chain roll rework.
2. Later: reuse Fondant's code in the Chopping Board. tools_and_parked.md section 2.
- Kitchen Window NEEDS WORK (user, 2026-12-07): changes not yet specified; all new calibration shots. tools_and_parked.md section 2.
- Teleport Chain: next the roll rework; possible warning for parts in a node's safe zone. design_teleport_chain.md.
- Cooking Twine: Base Builder rig rebuild of a thick cable untested. tools_and_parked.md section 2.
- Overhead review still open: broom.py and sieve.py depsgraph handlers, panel draws that walk scene.objects. tools_and_parked.md section 6.
- Public beta extras (user guide, feedback route, listing text) not started; ask when relevant. tools_and_parked.md section 6.
- Other parked items (Pass rename question, Model Monkey, checks, Pass Phase 2, Tenderizer...): tools_and_parked.md section 2; read it when the user raises one.
