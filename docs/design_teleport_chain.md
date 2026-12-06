# Teleport Chain: changes and additions (plan agreed 2026-12-04; steps 1-4 released in 0.12.22)

## User requirements
- Option to orient nodes (and casings) along the line between points instead of always up. The two end teleporters stay upright. Cable stair-stepping is fine.
- Draw: pick a start point or start teleporter and drag a line to an end point or existing teleporter. Multi-point preferred.
- Casing option: encases each node (central part including both cable sockets). Not on the two ends of the chain (they stay accessible). Cables stay below 10 m.
- Spacing: divided evenly, fewest nodes without exceeding the set maximum cable length.
- Aligned and drawn chains also work without a casing.
- Reference: D:\NMS_DEV\Test_Data\TeleportNodeExample.blend shows the correct node arrangement. It was grouped only for convenience; grouped parts export fine.

## How the teleporters work (user)
Entering one moves the player to its partner, continuing along the same movement vector. Chains put one's exit right in front of the next's entrance.

## Decided (user, 2026-12-04, second round)
- Orientation: the casing's long axis (node up) lies on the line; sockets face across it.
- Multi-point runs: a node at each bend, each leg spaced evenly on its own.
- Length limiter: keep for later.
- Even spacing is always preferred: it also replaces the greedy spacing of the existing upright Teleport Chain.
- No regression of existing Teleport Chain / cable work.

## To test in game
Same run built two ways: (1) zig-zag: all nodes rolled the same, each cable crosses from one side to the other; (2) staggered: every other node turned 180 degrees about the line, so cables run parallel to the line, alternating sides. Sockets pointing along the line is ruled out (user).

## Code points to protect (read in held cooking_twine.py d247dfdd, 2026-12-04)
- tele_chain_plan turns nodes about world Z only and spaces greedily (full length, short last).
- bind_group assumes an unrotated node empty (parent inverse = translation only).
- node_arrow_size / refresh_nodes size the node arrow along world Z, and refresh_nodes runs on file load and each Cooking Twine run.
- Binding drivers use the full world Euler rotation; tilted nodes still need a test.

## Later (not now)
Length limiter while the tool is active: moving a chain node either cannot make a cable too long or, preferably, re-fits the other nodes.

## Agreed plan (user, 2026-12-04, build task)
P4 was committed first (0.12.21). Hold all chain changes until the user says commit.

Build order: (1) tests recording current Teleport Chain placement; (2) even spacing, fewest nodes within the maximum (also replaces the upright chain's greedy spacing); (3) align-to-line option with zig-zag and staggered patterns, plus a test .blend for the in-game stair-step test; (4) multi-point drawing, a node at each bend, live preview (node count, longest cable), heads-up roll control, Enter = one undo step, Esc cancels; (5) casings. Every step gets tests and an overhead check.

### Decisions
- Casing setup: select one node plus its casing parts, press "Use as casing"; copied to every node; warn if it does not cover the node and both sockets. No casing on the two end teleporters.
- Casings may overlap each other, but each node must stay inside a single casing object, and an adjacent casing object must not overlap a node's teleporters by more than 15% on either end. MUST BE TESTED.
- Bends: casings come together at the bend point; nodes still follow the node rules. (Proposed node angle: halfway between the legs; the user did not object or confirm.)
- Default roll: sockets face left and right (level).
- End teleporter: upright, turned 180 degrees from the starting one. No starting teleporter: place one upright at the start point.
- Length = the longest teleport cable segment when using the chain tool; without the chain tool there is no practical limit.
- The field allows up to 50 m today; the earlier proposal to warn above 10 m was not answered.

### Notes
- Example casing is about 16.25 m long; cables stay below 10 m, so neighboring casings overlap on straight runs.
- Tilted nodes need: bind_group no longer assuming an unrotated empty; node arrow sized along the node's axis (refresh_nodes runs on load); binding drivers tested with tilt.

### Measured from Test_Data\TeleportNodeExample.blend (read 2026-12-04 with bpy)
- The file holds one grouped object (child_cache lists 2 U_MINIPORTAL + 3 CORRIDOR_WATER) and two cable ends. All scales are 1.0 in world terms.
- Teleporters upright (local Y = world up), back to back, origins 0.20 m apart along world Y; teleport sockets face outward, 1.98 m apart, 1.59 m above the origins.
- CORRIDOR_WATER origins relative to the node center (midpoint of the two teleporter origins), world axes: (1.685, 0.038, -2.149), (1.685, 0.038, 2.051), (1.685, 0.038, 6.851). Their local X = world +Z, local Y = world -X, local Z = world -Y.
- Whole casing about 16.25 m long, 3.3 to 3.5 m across.

### Code
Released cooking_twine.py (d247dfdd, 0.12.21) is the base: tele_chain_plan, copy_teleporter, ZK_OT_twine_tele_chain (object.zk_twine_tele_chain), bind_group, node_arrow_size, style_node, refresh_nodes; s.tele_chain, s.segment_length, s.tele_power (Node Power, default off). Existing plan test: zk_tests\test_twine_feedback_1202.py. See also design_cooking_twine.md.

## Built: steps 1-3 (2026-12-04, held, cooking_twine.py 4ad80086)
- User answers (2026-12-04): the casing 15% rule gets BOTH tests and an in-game check (step 5). The Length is an overall limiter / warning system, not only for the chain button and drawing tool.
- over_length() is the one rule: Connect Selected, Click Order and Free Draw refuse a longer teleport cable while Teleport Chain is on. Cables made longer afterwards (moving devices or ends) are not yet warned about ("Later").
- Upright: tele_chain_plan spaces evenly (all cables the same vector), fewest nodes.
- Aligned: tele_align_plan, s.tele_align (default off), s.tele_pattern ZIGZAG / STAGGERED. Teleporter local Y on the line, entry socket left, exit right, level; the middle of each node's sockets is on the line and divides it evenly. End cables differ slightly in length from the inner ones. Nodes are never closer than the teleporter's height (U_MINIPORTAL 5.44 m), else refused.
- bind_group(turn=) turns the node empty so its arrow follows the line; node_arrow_size(devs, center, axis) measures along it.
- Overhead: no new handlers, timers, key maps or draw handlers; planning runs on the button press only; the panel adds two properties; refresh_nodes does one more matrix read per node.
- Observed in the test file's geometry: in Zig-Zag each cable between nodes passes through the far end of the node it leaves. To judge in game.
- Tests: zk_tests\test_twine_chain_1204.py (20).

## Step 4: Draw Chain (released 0.12.22, 2026-12-04, cooking_twine.py c0775cca)
- User in-game result (2026-12-04): zig-zag and staggered both work as expected. "Use staggered to keep nodes farther apart": taken as Staggered being the default pattern.
- view3d.zk_twine_chain_draw (button under Teleport Chain). Clicks: start (teleporter or any spot), bends, end (teleporter or spot). Enter / right-click builds in one undo step; Backspace removes a point; Esc cancels; Alt = no snapping; [ ] or heads-up buttons roll aligned nodes 15 degrees (per run, level at start).
- A free click is a stand point (teleporter origin level); the run is at socket height above it. Free start: upright, socket towards the run. Free end: upright, start's turn + 180 degrees. Copies the start teleporter, else the end one, else the active / first unparented one: the scene needs at least one.
- Planning: plan_aligned_run / plan_upright_run. Node at each bend, axis (or heading) half way between the legs (proposed to the user, not confirmed). Each leg even, fewest nodes. Staggered alternates along the whole run. Two-point runs equal the Teleport Chain button (3000 random aligned runs identical to the held planner).
- Overhead: no handlers, timers or key maps. While the modal runs: one draw handler; mouse move replans at most every 0.1 s / 4 px, looking only at the teleporters found at start (one scene pass) plus at most 2 rays. Planning a 20-node, 3-leg run: 0.15 ms. 200 moves in a burst: 0 scene scans, <= 3 plans.
- Tests: zk_tests\test_twine_chain_draw_1204.py (17). Not seen in real Blender.
- Remaining: step 5 (casings), then the later length limiter.
