# Teleport Chain: changes and additions (plan agreed 2026-12-04; steps 1-4 released in 0.12.22; step 5 casings 0.12.24; feedback round and casing rework released 0.12.25)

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

## Draw Chain feedback (2026-12-07, released 0.12.24, cooking_twine.py 0e0b82ac, base 0.12.23)
- User: the new end teleporter must not be turned off the line. It now faces the way the run was heading on its last level leg (socket back along the run); replaces "start's turn + 180 degrees".
- User: the node itself must be previewed for roll to be useful. ghost_geometry / ghost_matrices: see-through copies of the teleporter at every node half and new end teleporter, drawn through other parts.
- User: landing on a teleport socket ends the run, as in Free Draw. Clicking an existing end teleporter builds at once; roll must be set before that click ([ ] or buttons).
- Hovering the banner / roll buttons no longer moves the run's end there.
- The banner stays at the top (checklist 0.12.22 wrongly said it follows the mouse).
- Overhead: one more draw handler (POST_VIEW), only while Draw Chain runs; one GPU batch per mesh, drawn once per teleporter; no new scene scans.


## Step 5 casings: rule revisited (user, 2026-12-07, before building)
- Found: the example casing (3 x CORRIDOR_WATER, 16.25 m) has its two outer pieces overlapping its own node by about 27% and 41% of the teleporter height (5.44 m), and at 9.5 m spacing a neighbour casing would overlap a node by about 31%, so the 15% rule could not be met with cables under 10 m.
- User: the casing object may vary. Replace the 15% rule with: (1) each node stays inside ONE casing object, and that object contains the node's central portion completely, with no internal structures in the way (user's screenshot: the box from the top of the base platform to just under the top light bar, full width between the side posts, for each teleporter); (2) an option makes the casings a continuous run; off = one casing per node.
- User: Roll (the Draw Chain roll controls) needs reworking once this is settled: a graphical preview of at least one node on a segment, showing how the rotation will look in game. Added to the plan.
- User: node empties and node teleporters go in the ZK Teleport collection.
- Proposed procedure (Claude, 2026-12-07): a clear zone per teleporter measured once from its mesh (turns with the node); Use as casing checks the casing surrounds the node's clear zone and no piece crosses into it; every run checks that no casing (own, neighbour, bend) crosses into any node's clear zone; Continuous option fills each leg and meets at bends; end teleporters get no casing.
- User answers (2026-12-07): (1) Continuous gaps are filled with more copies of the whole casing. (2) Keep EVERYTHING out of the clear zone, neighbours included; after testing, nodes may also need to be kept from crossing into any other objects. (3) Measure the clear zone from the mesh and show a picture for approval first.
- Status: clear zone being measured; nothing built yet.

## Clear zone measurement (2026-12-07, awaiting the user's approval; nothing built)
- Picture: Claude outputs\work_casing_2026-12-07\clear_zone_proposal.png. Measured on the high-res teleporter cut from TeleportNodeExample.blend (vertices 0-19897). The 867-vertex Base Builder proxy has different heights (base top 0.21, top disk 3.98-4.70).
- Height: 0.37 (platform top) to 3.23 (underside of the lights) above the origin. Depth: +/-0.78 (light fittings).
- Width across the pair, from the node center: A = inside the lower back housings (-0.61..0.53); B = between the cable posts (-1.20..1.13).
- Excluded: beam (TeleporterScrollEffectMAT) and hologram (PowerIndicator_Mat).
- Example casing fails both: A = domed glass at 1.1-1.5 m and a thin crossbar at 0.8 m; B adds two vertical rods.
- To confirm: the 2026-12-04 chat "Teleport Chain build step 5" has the user saying no node at a bend (cable cuts the corner), chain cables under 10 m, and Draw Chain should add a teleporter if the scene has none. None of this is recorded above or in the code.

## User decisions (2026-12-07, after the clear zone picture)
- Clear zone = box B, matching the user's own screenshot: across the pair +/-1.18 m from the node center; height 0.25 to 3.48 m above the teleporter origin. The user's screenshot replaces the heights in "Clear zone measurement".
- Depth (the other horizontal axis) is Claude's choice, not the user's. Use +/-0.50 m: the user saw the top-down view and believes the casing's vertical rods are OUTSIDE the zone; at the drawn +/-0.78 they were inside (they start 0.51 m out). Tell the user; 1 cm margin.
- Example casing at that box: only the glass domes cross it (0.4-1.48 m and 3.23-4.31 m above the origin). The user: the example works; those pieces snap together and leave an opening in game when spaced right. So a corridor end cap lying inside a joined corridor piece does not count.
- The 15% rule is dropped.
- With casings: NO node at a bend; casings form the corner as cleanly as possible; the cable crosses the corner within the Length. Without casings: node at bend unchanged (not asked).
- Cables never longer than the Length when chaining. 10 m = recommended maximum and warning point; a warning, never a refusal.
- Draw Chain starts and ends with a teleporter, openings looking down the line.

## Built 2026-12-07, released 0.12.24: length warning, end teleporters
- TELE_WARN 10 m: Connect Selected, Click Order, Free Draw make the cable and warn; chain report, banner and panel warn.
- Draw Chain: both end teleporters (new or existing and unparented) yawed so the socket faces the cable; adds U_MINIPORTAL through Base Builder (broom._from_builder) when the scene has none, removed on exit. Node empties and teleporters go in ZK Teleport.
- Teleport Chain button (two selected) still moves nothing.
- Overhead: no new handlers, timers or key maps; planning computes at most two more matrices.

## Open before building casings (answered 2026-12-07, see "Built: casings")
- Corners with the 16.25 m example casing: it reaches 5.77 m behind and 10.48 m ahead of the node origin along the line. A whole copy near a bend overshoots the corner unless the node is that far back, and then the cable across a 90 degree corner can exceed 10 m. Ask the user: shorter corner casing, or allow single casing pieces at corners.
- Continuous: joint spacing between whole casing copies (corridor snap overlap) not known.

## Built: casings (2026-12-07, released 0.12.24, cooking_twine.py ed0519fd + NEW twine_casing.py f0eeeae1, base held bd31a16e)
SUPERSEDED (user decision 2026-12-09, released 0.12.25): casing pieces are NEVER scaled and Use as Casing takes ONE part; see "Resolved 2026-12-09" below. Everything in this section about scaled pieces, scaled fill copies, "casing objects may be scaled", several parts and the parts closing round the node is the 0.12.24 behaviour, kept as history.
- User answers (2026-12-07): no partial objects (NMS won't accept them); casing objects may be scaled as needed.
- Use as Casing (object.zk_twine_use_casing): select a node (empty or both teleporters) plus the parts round it. Recorded in the scene (casing_pieces: object pointer + 4x4 in the node frame). Refused, naming the part, when a part crosses the clear zone, when the parts do not close round it (8 rays at 3 heights) or when the node is not U_MINIPORTAL (the only measured zone).
- Node frame: origin = middle of the two teleporter origins; Z = first teleporter's up; X = its socket side. Equal to an aligned node's turn, so roll and Staggered carry the casing round.
- Clear zone: X +/-1.18, Y +/-0.50, Z 0.25..3.48 above the origin. Joined end caps (last END_CAP 1.15 m of a piece's long axis, where that end lies inside another parallel piece) do not count; everything else must stay out: own casing, neighbours, fills.
- Panel (Teleport Chain on): Casing and Continuous toggles (Continuous needs Align to Line), Use as Casing, a "Casing: N parts, L m" line.
- Aligned runs with Casing: twine_casing.plan_cased_run replans the nodes. No node at a bend. A node's middle stays where its zone is ZONE_ROOM (1.2 m) clear of the limits: end teleporter body + 0.10 m, and the bend's corner (r tan(angle/2), r = casing radius). Legs spaced evenly where the casing allows; a cable across a bend first pins the nearest nodes to their limits, then nodes are added. Pieces crossing a limit are scaled along the line to stop there; under 35% of their length they are left out unless the node needs them.
- Continuous: from the first node's casing to the last one's, each leg runs to the bend's outer corner; gaps get whole casing copies scaled along the line (joints overlap like the casing's own pieces: median overlap, 2.75 m in the example); a fill piece that would cross a zone is left out.
- Upright nodes: one unscaled casing per node; bends keep their nodes (vertical casings have no corner problem; not asked).
- Built pieces: copies sharing the part's mesh, in the part's collections, tagged zk_casing; a node's pieces are parented to its empty, fills stand alone. The chain report counts them.
- Overhead: no handlers, timers or key maps. Planning runs on the button, on Enter, and on Draw Chain's throttled replans. Triangles are read once per mesh (cache); a piece is tested against a zone only when their spheres meet. Synthetic casing (60-tri tubes): 200 m continuous run, 20 nodes, 60 pieces: 23.6 ms, 1200 zone tests, 7020 triangle tests, 0 mesh reads. Bend run, 11 nodes: 13-25 ms. Real corridor meshes have more triangles: not measured.
- Picture: Claude outputs\work_casing_2026-12-07\casing_plan_topview.png (top view, test casing).
- Tests: zk_tests\test_twine_casing_1207.py (20); targeted twine set 279 tests, 0 failures, 2 skipped. Not seen in real Blender or in game.
- Open: in-game check of scaled corridor pieces and corner overlaps; whether joints between fill copies open in game; the roll rework (preview of a cased node) comes next; nodes kept out of other objects (later, after testing).

## Feedback on 0.12.24 (2026-12-09)
- Casings keep one way round with Staggered nodes (plan_cased_run(stagger=True)): an even node's casing frame is turned pi about the node Z; the clear zone is symmetric so the test is unchanged.
- check_template no longer requires the casing to close round the zone (RAY_DIRS / _side_name removed; ray_hits kept).
- Released in 0.12.25 (cooking_twine.py d5e82f6b, twine_casing.py dfeaf6b3).

### Resolved 2026-12-09 (released 0.12.25): non-uniform scale
NMS parts cannot be scaled non-uniformly, except cable-type objects (user, 2026-12-09; status.md General rules). User decision: option A, whole pieces at 1x only. Nothing in twine_casing scales a piece: pieces keep the part's own uniform scale and are moved and turned only; MIN_SCALE removed.
- Template.placed() slides a piece back along the line to stop at a limit (a bend's outer corner, or an end teleporter's body + END_CLEAR), overlapping its neighbor. A piece longer than its leg's room is left out, or the plan is refused when the node's zone needs it ("does not fit between a bend and an end: move the points apart").
- Continuous: whole copies at 1x, the fewest that cover each gap with at least the casing's own overlap, overlap spread evenly. A gap shorter than one copy gets one copy centered on the gap, slid inside the leg's limits. Fill pieces that would cross a zone are left out.
- Casings recorded by 0.12.24 with several parts still plan (not scaled).

### Resolved 2026-12-09 (released 0.12.25): Use as Casing
Q2 answered by the user: "Both" ("1 with clearance checks"). Use as Casing takes ONE part.
- Only the part selected = automatic (twine_casing.auto_placement): the part's middle at the middle of the node's clear zone, its longest side along the line (node frame Z), the other two sides across / deep in their own cyclic order (a turn, never a mirror), the part's own uniform scale kept. Roll with the wheel in Draw Chain as before.
- Node (empty or its two teleporters) + part selected = copy that placement onto every node.
- Both are checked against the clear zone (check_template, the existing zone check).
- Refused: more than one part, a part scaled unevenly or mirrored (twine_casing.uniform_scale; the message says the game would put it back to 1x).
- Panel line "Casing: <part name>, N m"; the Casing / Continuous property tooltips and the operator tooltip no longer say "scaled".
- User confirmed (2026-12-10): casing pieces take the chosen part's own uniform scale ("unexpected but desired behavior"); as designed in 0.12.25, unevenly scaled or mirrored parts are refused.

### Casing rework: overhead (2026-12-09, released 0.12.25)
No new handler, timer, key map, modal or draw handler. Planning still runs only on the Teleport Chain button, Enter in Draw Chain and Draw Chain's throttled hover replans (at most every 0.1 s). Counts (twine_casing._stats), 200 m straight aligned run, Length 10 m, test casing = one 7.25 m tube, 16 segments (117 triangles):
- One casing per node: 20 nodes, 20 pieces, 400 zone tests, 2,340 triangle tests, 0 mesh reads, 1 plan.
- Continuous: 20 nodes, 39 pieces, 1,160 zone tests, 6,900 triangle tests, 0 mesh reads, 1 plan.
- Tests: zk_tests\test_twine_casing_1207.py rewritten (one-part casing; every plan asserts no piece scaled unevenly and no zone crossed); targeted twine set 325 tests, 0 failures, 2 skipped. Not seen in real Blender. In game (user, 2026-12-09): a bent cased run works.

Released 0.12.25 (2026-12-09, with the collision data and the Cooking Twine Scale / feedback work): cooking_twine.py d5e82f6b (hold chain abc284ce -> 67dd2f90 -> d5e82f6b), twine_casing.py dfeaf6b3 (27ee261a -> dfeaf6b3). Zip tests: 799, 2 known stale Sous Chefs failures, 1 known error. Still not seen in real Blender; in game (user, 2026-12-09): bent cased runs WORK (see "Node safe zone" below).

### Node safe zone (user, 2026-12-09)
Bent cased runs confirmed in game 2026-12-09. Caveat from the user: NOTHING else may be in a node's safe zone (its clear zone), or the teleport becomes unpredictable. This is anything at all inside the zone, not specifically casing pieces or cables clipping into things. Our casing planner already refuses a casing part that crosses the clear zone; whether Draw Chain / Teleport Chain warn about an unrelated part already inside a node's zone has NOT been checked in code. Possible follow-up (not built): warn when any part is in a node's safe zone.

## Node Power wires the chain (user, 2026-12-20; held 2026-12-20) [released 0.12.28]
Released in 0.12.28 (2026-12-23). The user's checks are OK, including the two pattern checks (Staggered, Zig-Zag; ticked 2026-12-23, the user says he reported on them at the time).
- Task "Twine chain power 2026-12-20", held 2026-12-20 16:50 America/Chicago with hold.py. Not released; add-on is still 0.12.27. cooking_twine.py held md5 484f3222e88fa18f5c429011ddccda33 (base: released 0.12.27 md5 73d80f82). Working copy D:\NMS_DEV\Claude outputs\work_twine_power_2026-12-20.
- User request (2026-12-20, verbatim): "Teleport section - Chain Teleport - When Power is selected the chain should be created with electrical cables between the nodes following the same pattern as the teleport cables. (Staggered or Zig-zag)"
- Change: with Node Power (tele_power, the bolt) on, build_chain (used by both Teleport Chain and Draw Chain) now also makes a power cable alongside every teleport cable of the chain: start -> node 1 A, node i B -> node i+1 A, last node B -> end, power socket to power socket (U_MINIPORTAL POWER_A). The teleporters are already turned by the pattern, so the power run follows Staggered (runs along one side) or Zig-Zag (crosses side to side) like the teleport cables.
- The existing cable between each node's two teleporters is KEPT (without it only one teleporter of each node would get power). Claude's choice, to confirm with the user.
- A chain with no nodes gets no power cable (unchanged). A start / end device without a power socket only loses its own power cable. Power count with N nodes: 2N+1 (was N). The report now says "N power cables" (was "power links"). Tooltip of Node Power updated. Still off by default (corvette rule: these cables make teleporters lose ship power).
- Overhead: no new handlers, timers, key maps, draw handlers or polls; work runs only on the button press / Draw Chain confirm: N+1 more make_cables calls and one socket lookup per start / end device.
- Tests: NEW zk_tests\test_twine_power_chain_1220.py (6 tests: upright, Staggered, Zig-Zag pair sets and ends on power sockets and parallel to the teleport cable, Staggered vs Zig-Zag differ, report wording, off makes none). Counts updated to 2N+1 in test_twine_chain_1204.py, test_twine_round2_1202.py, test_twine_round5_1202.py. Targeted Twine tests (TWINE map of run_changed.py) in the container, bpy 5.3.1, on 0.12.27 with the held cooking_twine.py: 328 tests, 0 failures, 0 errors, 2 skipped (same 2 skips as the 0.12.27 baseline run of 322).
- Not checked in real Blender yet, nor in game.
- Open for the user: confirm keeping the in-node link; in-game check that the power cables don't upset the node safe zone.
- User answers (2026-12-20): keep the in-node link; safe zone: the user will check in game but expects power cables there not to matter. Test zip ziggys_kitchen-0.12.27-twine-power-test-2026-12-20.zip (md5 5bc1e070), install smoke passed.
