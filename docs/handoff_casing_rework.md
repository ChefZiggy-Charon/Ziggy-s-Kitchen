# Handoff: Teleport Chain casing rework (Opus chat)
**Done 2026-12-09 (held, not committed): see status.md UNRELEASED.** Q2 answered: Both.
Written 2026-12-09 by the chat "Cooking Twine feedback on 0.12.24". Run this on **Opus** (geometry planning; the hard one of the split). The sister handoff is claude/handoff_scale_pipe_roll.md (Sonnet): both change cooking_twine.py, see "Shared file" below.

## Start
1. Read status.md (revision 75 or later) and follow HOLD AND COMMIT. Device folder D:\NMS_DEV must be connected (device_bash, mounted at $HOME/mnt/NMS_DEV).
2. Re-read D:\NMS_DEV\Claude outputs\unreleased\HELD.md. Held from the last round (task "Cooking Twine feedback on 0.12.24 (2026-12-09)"): cooking_twine.py abc284ce, twine_casing.py 27ee261a. **Start from the held copies** in unreleased\ziggys_kitchen\, build in your own work folder (Claude outputs\work_<name>_<date>\).
3. First message to the user: ask question Q2 below (it decides the Use as Casing design). Build the scaling fix (decision A) meanwhile; it does not depend on Q2.

## Decided by the user (2026-12-09)
- **NMS parts cannot be scaled non-uniformly, except cable-type objects.** In game a non-uniformly scaled part reverts to 1x. (status.md General rules.)
- **Casings: option A — whole pieces at 1x only.** No piece is ever scaled. Where a piece would run into a bend's limit or an end teleporter's body, it overlaps its neighbour instead (slide it back along the line) or is left out. Continuous fills: whole pieces with whatever overlap fits the gap (no stretching). Uniform scaling (option B) was rejected.
- **Use as Casing: the user chooses or selects ONE NMS part**, not a casing set built round a node first. The user's example node (TeleportNodeExample.blend) showed one casing object used as a chain, not three pieces forming one casing.
- The user did NOT test bent runs because of the scaling problem: bends are untested in game.

## Q2 to ask the user (restated after "not sure I follow")
When you pick a part for Use as Casing, where should Draw Chain / Teleport Chain put it on each node?
- **(a) Automatic:** the part is centred on the node, its longest side along the line. You only choose the part (and roll it with the mouse wheel in the Draw Chain preview if needed).
- **(b) Copy my placement:** you place one copy of the part around one node exactly how you want it (shifted, turned), select the node and the part, press Use as Casing, and every node gets the part in that same position relative to it.
- (c) Both: (a) when only a part is selected, (b) when a node is selected with it.
Recommendation to give: (c) — (a) is quick, (b) keeps today's flexibility.

## Code map (held copies)
twine_casing.py:
- `Template.placed(frame, node, label, clip=None, along=None)`: `clip` and `along` scale pieces along the frame Z with `Matrix.Diagonal((1, 1, f/g, 1))` — the non-uniform scaling to remove. Replace with translation only (slide) or drop; keep the "core piece cannot fit" ValueError when a node's own zone needs a dropped piece.
- `plan_cased_run(...)`: `lim` (casing limits per leg: end-teleporter bodies + END_CLEAR, bend outer corner `over`), `room` (where node middles may go), `MIN_SCALE` (remove its meaning), `stagger` (new last round: even nodes' casing frames turned pi about Z; keep).
- `_fills(...)`: computes a scale factor `f` per gap and `along=(f, 0.0)` → must become whole copies with overlap: m = ceil(gap / (length - min_overlap)), overlap spread evenly; a gap shorter than one piece: one piece, centred or slid to a limit, overlapping neighbours.
- `check_template` (closure check removed last round; zone check stays), `crossing`, `mark_joined` (joined end caps may sit in a zone), clear zone `ZONES["U_MINIPORTAL"] = (1.18, 0.50, 0.25, 3.48)`.
- Module docstring describes the scaling rules: rewrite it.
cooking_twine.py:
- `ZK_OT_twine_use_casing` (selects node + parts; records `casing_pieces` with `rel` 4x4 in the node frame, `casing_tele`, `casing_length`) → rework per Q2.
- `casing_template`, `plan_casing` (passes `stagger=s.tele_pattern == 'STAGGERED'`).
- Draw Chain (`ZK_OT_twine_chain_draw`): `_plan` replans on throttled mouse move (HOVER_GAP 0.1 s); the wheel already rolls the aligned nodes by `snap_step()` (Blender's major Rotation Increment) and casings follow the node frames. The alarm at the mouse (`Hud.alarm`, `alarm_short`) already shows plan errors such as a casing in a clear zone.
- The `casing` / `casing_continuous` property descriptions mention "scaled along the line": update.

## Tests
- test_twine_casing_1207.py asserts end pieces were scaled (`any(abs(p.m.to_scale().z - 1.0) > 1e-3 ...)` in test_straight_run_cables_within_the_length_and_nothing_in_any_zone) and has bend tests built on scaling: change them to assert every piece has scale (1, 1, 1) (or the source part's own uniform scale) and nothing crosses a zone.
- Add a test that no planned piece is ever non-uniformly scaled, for straight, bent and Continuous runs, both patterns.
- The latest versions of the changed tests are in Claude outputs\work_r25_2026-12-09\zk_tests_for_commit\ (NOT yet in zk_tests: copy them in first and work from those, including test_twine_round_1209.py). zk_tests\test_twine_p4_1202.py is to be retired (Show Sockets / Snap Offer removed).
- Run bpy tests in the container (pip install bpy==5.3.* lz4), ZK_ADDON pointing at a copy named ziggys_kitchen; `python run_changed.py cooking_twine.py twine_casing.py`. Last round: 295 run, 0 failures.

## Shared file
The Sonnet task (Scale section, pipe roll mode) also edits cooking_twine.py. Before running hold.py, re-read HELD.md: if cooking_twine.py's held md5 is no longer abc284ce, merge your changes onto the newer held copy, rerun the tests, then hold.

## Finish
Hold (do not commit unless the user says commit). Hand the doc changes to a Sonnet agent as the project instructions say (status.md UNRELEASED + Next, design_teleport_chain.md "Open: non-uniform scale" / "Open: Use as Casing" sections now resolved). Overhead: planning runs only on button press / Enter / throttled Draw Chain hover; keep it that way and record counts in design_teleport_chain.md.
