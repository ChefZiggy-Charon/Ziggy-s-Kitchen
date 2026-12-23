# Handoff: Twine chain power (test build out) and Fondant phase C (questions pending)
Written 2026-12-20 by the chat "status / GitHub tags / Twine chain power" (2026-12-16 to 2026-12-20). Add-on is still 0.12.27 public beta.

## Start
1. Read status.md in this project (revision 104 or later) and follow its "HOLD AND COMMIT" section. Re-read D:\NMS_DEV\Claude outputs\unreleased\HELD.md.
2. Held now (one task): cooking_twine.py md5 484f3222 (base 0.12.27 73d80f82), task "Twine chain power 2026-12-20". Working copy: D:\NMS_DEV\Claude outputs\work_twine_power_2026-12-20 (also holds the 4 test files as written).

## Twine chain power (built, held, test build out)
- User request (2026-12-20): with Node Power (the bolt) on, Teleport Chain also lays power cables between the nodes in the same pattern as the teleport cables (Staggered / Zig-Zag).
- Built in build_chain (cooking_twine.py; Teleport Chain button and Draw Chain both use it): a power cable alongside every teleport cable (start -> node 1 A, node i B -> node i+1 A, last B -> end; power socket to power socket), plus the existing link inside each node. N nodes -> 2N+1 power cables. No nodes -> no power cable. Report: "N power cables". Bolt tooltip updated. Still off by default (corvette rule).
- User answers (2026-12-20): KEEP the in-node link. Safe zone: the user will check in game but expects power cables there not to matter.
- Tests: NEW zk_tests\test_twine_power_chain_1220.py (6); counts updated to 2N+1 in test_twine_chain_1204.py, test_twine_round2_1202.py, test_twine_round5_1202.py. Targeted Twine set (container, bpy 5.3.1): 328, 0 failures, 0 errors, 2 skipped (same skips as the 0.12.27 baseline of 322). Note: the Staggered vs Zig-Zag test compares BOTH cable ends; start points alone are the same set in both patterns.
- Overhead: none added (button / Enter only; N+1 more make_cables calls).
- Test zip: D:\NMS_DEV\Claude outputs\test_builds\ziggys_kitchen-0.12.27-twine-power-test-2026-12-20.zip (37 files, 23,956,248 bytes, md5 5bc1e070d1dc99fec4efdb329e87099d) = the 0.12.27 zip with only cooking_twine.py replaced. Install smoke passed (install, enable, both chain operators, disable / enable twice). Full run_all NOT run on it (user rule: targeted tests only until a release).
- Checklist: section "Twine chain power test build (2026-12-20)" at the top of Open checks (7 checks; ids heading mbpjk13cb4q.48548, list .48781; checklist rev 366 after insert). A first tick = looked, "OK" = works; issues come in the chat.
- Docs done: status.md rev 104 (UNRELEASED line), design_teleport_chain.md section "Node Power wires the chain" (project copy brought up to the device master). The outline is NOT updated (released behaviour only: update at the commit).

### If the user reports issues
- Fix in a copy of the held cooking_twine.py (not in unreleased\ directly); targeted tests in the container: pip install bpy==5.3.* --break-system-packages; stage the 0.12.27 zip + zk_tests twine files; ZK_ADDON = extracted add-on in a folder named ziggys_kitchen; run the TWINE list from run_changed.py (it does not need the Base Builder).
- Re-read HELD.md, hold.py with a task name of your own, new test zip (same method: copy the 0.12.27 zip, replace the member), install smoke.

### If the user says "commit" / "go"
release.py dry run then --apply; full run_all.py on the exact release zip (ZK_SOCKETS set; Base Builder from Claude outputs\_to_delete\...work_fondant_d22...\bb.tgz if still there, see release_and_testing.md); install test; then all docs through a Sonnet agent (outline: version, roster, changelog; checklist: new release section; status.md; release_history.md; design_teleport_chain.md mark released; tools_and_parked.md Cooking Twine row; GitHub CHANGELOG.md / README + sync_repo.py; the user commits, pushes and tags).
- GitHub note: on 2026-12-19 local main was 3 commits ahead of origin and tags had been made on the old remote commit. After the next release, remind the user to PUSH main before tagging (the user did: git push origin main, then force-moved tags v0.12.26 -> 04e77e3, v0.12.27 -> 7266cc8).

## Fondant phase C (next build; not started)
- User answers (2026-12-19): goal = BETTER COVERAGE; mixed part sizes AND orientations are wanted.
- Still to ask before building:
  1. Orientation: turning each part about the surface normal to fit gaps (helps non-round parts at edges / curves), or random rotation / size for looks (parked today, works against coverage)? Tilting off the normal is ruled out by Claude (breaks float / sink).
  2. Size steps: 3 fixed uniform steps, largest first (e.g. 1.0 / 0.5 / 0.25); is the smallest a setting, or another floor?
- Constraints: uniform scale only (game reverts non-uniform); round parts cannot reach 0% gaps by shrinking (circle interstices), squares / rectangles can; sampling cost grows ~4x per halving of size (plan in design_fondant.md "Next phase").
- Baseline to beat (Gap Fill, 6 x 4 m panel, 1 m disc, 5% overlap): 35 parts / 4.8% gaps at 50%, 63 / 0% at 100%.
- Build = Opus (fondant_uv.py, fondant_preview.py); docs = Sonnet agent.

## Other open items (unchanged)
Checklist 0.12.27 and 0.12.26 (Zoom to Mouse Position) unchecked; Teleport Chain roll rework (preview of a cased node); Broom / Sieve depsgraph handler overhead review; Kitchen Window rework (unspecified); public beta extras. See status.md Next.
