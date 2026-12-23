# Handoff: Follow Edges lays long parts the wrong way round

Written 2026-12-22 by the chat that looked into the user's Bow skirt question. For the "Fondant redo 2026-12-22" chat, or the next chat that changes the Fondant planner.

## Start
- Suggested hold.py task name: "Fondant edge side <date>". Small enough for a Sonnet model.

## State
- Found and reproduced, not fixed. Nothing was held or changed in the add-on.
- User's report (2026-12-22): "Follow edges only worked for part of this mesh. Why?"
- Target "Part 02 | Bow skirt" in HoG_Play_Parts.blend (no UV map). STORAGEPANEL, Outward -Y, Rotation 0, Scale 1.50, Overlap 5%, Gap Fill 100%, Overhang 100%, Follow Edges on.
- His panel: 411 placements, part scale 0.39 to 1.53. The rerun gives exactly the same.

## Cause
1. No UV map, so the temporary unwrap makes 3 pieces (UV islands): the bow (piece 0) and the two sides (1 and 2). Follow Edges is decided per piece (fondant_surface._along_edges).
2. The code for courses assumes Plate.length is the part's long side.
   - The frame comes from the Outward Axis only (fondant_link.axes_of: along = the axis after the outward one), so for STORAGEPANEL on -Y length is 1.86 m and width 4.46 m.
   - A course is laid with length along the edge and one width deep (_course_width, _courses), so the parts stand on end: too many parts and a deep strip.
3. That makes courses look too expensive: about 1.9 times the parts on pieces 1 and 2, over the limit COSTLY = 1.5 (times the parts, plus 2), so both lose Follow Edges. Piece 0 comes to about 1.3 times and keeps it, with upright parts.
4. The panel says nothing when a piece is planned without courses.

Ordinary rows are not affected: _choose_layout tries both ways round (ways=2).

## Results
Nothing is uncovered in any of these.

| Run | Parts | Area of parts hanging past the open edge | Courses per piece |
|---|---|---|---|
| Follow Edges off | 356 | 93.8 m2 | |
| On, as built | 411 | 69.8 m2 | 25, 0, 0 |
| On, long side along the edge | 373 | 29.0 m2 | 25, 21, 19 |

Same numbers on the edges test build and on the held redo copies (fondant_surface.py md5 4d0e3a9a, fondant_edges.py e61da683, held 2026-12-22 22:40 America/Chicago).

## What to build
1. Long side along the edge. Recommended place: inside fondant_surface.plan_cells.
   - When plate.width > plate.length, plan with the plate turned a quarter, and turn the anchors back at the end.
   - Tried on the held copies from outside the module: 373 parts, 29.0 m2, every sample covered when tested with the original plate, frames right-handed.
   - Turned plate: length and width swapped; center = (cy, -cx, cz); low = (low_y, -(low_x + size_x)); size swapped; solid (round parts) = solid.T[::-1]. (The solid line is derived, not tested: STORAGEPANEL has no solid.)
   - Anchors back: tangent = -bitangent, bitangent = tangent. Position, normal and size stay.
   - Do NOT turn the frame in fondant_link.axes_of instead: it is also how already placed parts are read back (plate_of, _faces), and it only knows the axis, not the part's shape.
2. Tell the user in the panel when part of a target is planned without Follow Edges because of the COSTLY limit. This is Claude's suggestion; the user has not asked for it or chosen a wording.

## Checks
- Repro, numpy only, runs in the device shell: python repro.py <add-on folder>, in Claude outputs\work_fondant_edge_side_2026-12-22\
  - Files there: repro.py, bow_skirt.npz (the skirt's mesh with its unwrap), Fondant_bow_skirt_follow_edges.png (before and after).
- Only the Bow skirt was tried. Rerun the user's checked shapes listed in design_fondant.md "Follow Edges and two maps: build", "Results"; those that use a part whose length is the shorter side may change.
- Not tried with the change: Rotation, Overhang below 100%, a redo with parts that stay (cover / only), round parts.
- Add a test with a part whose width is the longer side to zk_tests\test_fondant_edges_1222.py.
- Still not perfect after the change: on the bow a few corners of the rows poke past the top edge (visible in the picture).

## Workaround given to the user (works in today's build)
- Add a UV map (Object Data > UV Maps > +). In Edit Mode select all faces, click a side face to make it active, then UV > Follow Active Quads with Length Average.
- The skirt becomes one ring and the rows follow both edges: 312 to 327 parts, 38 to 42 m2 past the edge, depending on the active face.
- Needs an all-quad mesh.
