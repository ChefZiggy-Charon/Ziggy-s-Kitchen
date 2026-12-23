# Changelog

Ziggy's Kitchen, newest first. Taken from the project outline at 0.12.28.

## 0.12.28

Fondant: new planner, picked areas and redo. Cooking Twine: powered chains. (1) Fondant now fits one part to each section of the surface, with outer faces flush and each part at its own uniform size, so bends and edges are closed. Scale sets the largest part. Gap Fill starts at 100%, which covers everything; lower values leave out parts that would only hide a sliver. Fill Poles, Arrangement, the float / sink report (its red parts and Why lines) and the checked Scale suggestion are gone; pink still marks parts that stand off the surface. Older files still load, with Gap Fill at 100% and Rotation at 0. (2) New Pick Area: click to grow over a surface up to its sharp edges, or paint it. Each piece becomes its own area on a saved list with its own part and settings. Your mesh is not changed. (3) Flip Side puts the parts on the other side, Overhang limits how far parts hang past an open edge, and Follow Edges lays parts along the target's straight open edges. (4) The preview shows whole, shaded parts instead of outlines. (5) Placed parts can be redone, on picked areas and whole meshes: an Out of date sign shows when settings changed, Update Parts replaces the set, and Redo Spot replaces only the parts you pick. Fondant asks about parts you moved, added or deleted by hand. (6) Areas can be renamed, and their patch and the collection of their parts follow; a whole mesh keeps its own name. (7) Fixed: covering a mesh without a usable UV map could crash Blender with some other add-ons installed, or make Base Builder Extended delete parts placed on curves. (8) Cooking Twine: with Node Power on, Teleport Chain and Draw Chain also run a power cable alongside every teleport cable of the chain. With Fondant's preview off, only a very small check for its floating button runs.

## 0.12.27

Fondant plans from the UV map. (1) Fondant wraps cylinders, tubes and bent hulls by planning from the target's UV map; rows follow the UV direction and Rotation turns them. Parts that float off (pink) or sink into (red) the surface are colored and reported with a "Why" line (the curve, or tilted on an edge or a crease). Overlap uses the nearest whole count. UV warnings report stretch, islands and closed loops. (2) New Fill Poles checkbox fills the open pole caps of tubes and spheres. (3) A target with no UV map is planned from a temporary Smart UV Project unwrap that runs only from a click (Preview Coverage, Unwrap Target, Place Parts); editing such a target while the preview runs shows an Unwrap Target button (greyed in Edit Mode). Moving or rotating the target reuses the unwrap. (4) The Plan from / Flat Panel choice is removed from the panel; old files load and plan from the UV map. (5) Checked Scale suggestion: when parts float or sink because of the curve, Fondant replans at smaller Scales (one plan per timer tick, at most 5) and shows "Scale X: no part floats or sinks (checked)"; a trial Scale passes only when no part floats or sinks (on the Serpentine Tube test target the suggestion is now 0.48 with none floating). (6) Fixed a Blender 5.3.1 crash when the temporary unwrap ran from the replan timer.

## 0.12.26

Fondant (new tool) and a Cooking Twine zoom fix. (1) Fondant covers one selected mesh surface with the fewest practical copies of one NMS part or one Base Builder / BBE combined group. Preview Coverage is live and shows each part's outline, the uncovered gaps as orange faces and the part count; settings are Outward, Rotation, Scale, Overlap (up to 50%), Gap Fill and Arrangement (Grid, Rows, Free). A gap enclosed by parts always gets a part when one grid position closes at least 90% of it, whatever Gap Fill is. Place Parts commits ordinary, editable objects into one Fondant collection. A BBE / BB+Charon round trip of a placed group passed in game. Fondant is last in the default tool order and has a tooltip on its header. Nothing runs in the background while the preview is off. (2) Cooking Twine: in Draw Chain and Roll Pipe, Ctrl, Shift or Alt with the mouse wheel now zooms the 3D view (Blender 5.3 zooms only on the plain wheel, so the modified wheel did nothing before).

## 0.12.25

Cooking Twine and Sieve data. (1) Draw Chain: the mouse wheel over the 3D view rolls the preview by Blender's Rotation Increment (aligned nodes only; with Ctrl, Shift or Alt, over the sidebar, or on upright nodes the wheel zooms or scrolls as before). A red alarm triangle with a short text appears at the mouse for a teleport cable over 10 m (Draw Chain and Free Draw) and for any plan Draw Chain cannot build. (2) New Scale section in the Cooking Twine panel: a Thickness field (it shows the active cable's own scale until you type a value) and Scale Selected, which sets X and Y equal on the selected power, ByteBeat and pipe cables in one undo step. The length is never touched; teleport cables are left alone and reported. A new cable always starts at normal thickness; Subdivide, Split and the Sieve's split keep a cable's thickness. (3) Roll Pipe is now live: the mouse wheel rolls the selected pipes by the panel's Roll (deg) per notch (it follows the Rotation Increment until you type a value); click, right-click or Enter keeps, Esc restores. (4) Connect Selected makes a chain when Teleport Chain is on, and the separate Teleport Chain button is gone from the panel. (5) Show Sockets and Snap Offer (0.12.21) are removed; the default click snapping is unchanged. (6) Casings: Use as Casing takes one part. Alone, the part is placed in the middle of each node's clear zone with its longest side along the line; selected together with a node, it is copied onto every node. Several parts, or an unevenly scaled or mirrored part, are refused. Casing pieces are never scaled: whole pieces slide back along the line at a bend or an end teleporter and overlap their neighbor (or are left out), and Continuous fills each gap with the fewest whole copies, overlap spread evenly. Casings no longer alternate with Staggered nodes and no longer have to close round the node. This replaces the scaled pieces and scaled copies of 0.12.24. (7) Sieve data after the game patch: the collision catalog lists 2,372 objects (was 2,340) and the known-issues list 120 entries (was 102), including 18 new DECAL_* parts flagged above 1x. Nothing new runs in the background.

## 0.12.24

Cooking Twine. (1) Draw Chain: a new end teleporter faces along the last leg, the teleporter preview is see-through, clicking an end teleporter builds the run, and hovering the roll buttons no longer drags the run's end. (2) New Roll Pipe button turns a pipe about its own line (Roll (deg), default 90°), and Repair fixes cables on imported ships; the Sieve's Split Long Cables keeps a pipe's roll. (3) Teleport cables over 10 m get a warning instead of a refusal. Draw Chain turns both end teleporters to face the line, and adds one if the scene has none. Node empties and node teleporters go in ZK Teleport. (4) Casings: select a node and the parts round it, then Use as Casing. It is refused when a part crosses the node's clear zone or the parts do not close round it. With Casing on, Teleport Chain and Draw Chain put a copy round every node they make (not round the end teleporters). With casings no node sits at a bend, and pieces that would run into a bend or an end teleporter are scaled along the line. Continuous fills the gaps between node casings with scaled whole copies. Nothing new runs in the background.

## 0.12.23

Public beta audit follow-up. File-open refreshes and migrations are controlled by a saved Update Old Files on Open preference; Sous Chefs asset-library setup is explicit; Model Monkey bounds nested archive expansion and no longer silently installs lz4; the developer socket override is removed; Solo Mode polling runs only while enabled; The Pass avoids retaining derived absolute save paths; and the Blender manifest declares the Asset Browser file permission. Also fixes the Cooking Twine file-load callback and malformed ZIP error handling.

## 0.12.22

Cooking Twine teleport chains and cable collections. (1) New Draw Chain button (shown while Teleport Chain is on): click a start (a teleporter or any spot), any bends, then the end. A node goes at each bend and each leg is spaced evenly. The viewport previews the node count and longest cable. Enter or right-click builds in one undo step, Backspace removes the last point, Esc cancels. Aligned nodes get heads-up roll buttons in 15° steps. At least one teleporter must already be in the scene to copy. (2) Teleport Chain now uses the fewest nodes that fit the Length, evenly spaced. (3) New Align to Line option stands nodes along the run, Staggered (default) or Zig-Zag. (4) While Teleport Chain is on, Connect Selected and Free Draw refuse a longer teleport cable, and a Free Draw teleport run ends on a socket. (5) Cables and their ends are kept in the collections ZK Power, ZK Teleport, ZK ByteBeat and ZK Piping; The Pass's new-ship import moves the previous cables out of them first. Nothing new runs in the background.

## 0.12.21

Cooking Twine. (1) A new Show Sockets switch (off by default) marks every free socket of the chosen cable type while Click Order or Free Draw runs. (2) A new Snap Offer switch (off by default, and off again after opening a file): while it is on, selecting one free cable end within about 18 cm of a matching socket shows a Snap Endpoint button; clicking it attaches the end using the Ends setting, as one undo step. Nothing moves by itself. With the switch off nothing extra runs; while it is on it adds one viewport draw step and one left-click check.

## 0.12.20

Cooking Twine round 5. (1) A lightning-bolt button to the right of the upper Teleport Chain button switches Node Power. It is off by default: a node's two teleporters are then not wired to each other with a power cable, which matters on corvettes where that cable made the teleporters lose ship power; switch it on to get the power cable between each node's two power terminals as before. The setting is saved in the file. (2) Click Order is no longer shown when the cable type is Teleport, since it does not apply to teleport cables (Connect Selected, Teleport Chain and Free Draw stay). (3) White teleport cables are fixed: a cable made by an older version could lose its material when its mesh was rebuilt and then stayed white; every cable now gets its material back when a file is opened and at the start of each Cooking Twine run, and the Update Cable Looks button forces a full repair of all cables and nodes and reports how many it updated. Nothing new runs in the background.

## 0.12.19

Cooking Twine round 4. (1) Click Order uses the socket nearest the point you click, so you choose the side of a device; a click within about 28 px of another device's socket snaps to it, small dots show the sockets under the mouse, and clicking the current device again picks the side the next cable leaves from. Free Draw snaps the same way and binds the snapped end to the device (hold Alt to turn snapping off). Ends you drag by hand do not snap. (2) The teleporter node empty is now a tall Single Arrow, reaching above the teleporters so one click from above selects it. (3) Old files now get the current cable looks: cables, pipes and node empties are updated once when a file is opened, at the start of each Cooking Twine run, and by a new Update Cable Looks button next to Bind Together. One light file-load step is new; nothing else runs in the background.

## 0.12.18

Cooking Twine look fixes. (1) New cables no longer show Base Builder's electrical connector ends: they used to copy the mesh of a cable already in the scene, and now always use Cooking Twine's own shapes. Power is the dark blue round line, as thick as the teleport cable. Cables already in a file keep their old shape until reconnected. (2) The pipe is two parallel round tubes, as in the game, with a collar every 0.25 m and at both ends. (3) Teleport cables are a deep emerald and ByteBeat cables a deep magenta, both darker and glowing less. Nothing runs in the background.

## 0.12.17

Cooking Twine feedback round 2. (1) Power cables are a darker blue and teleport cables the green of the teleporter field. Power and ByteBeat cables are as thick as teleport cables. (2) The pipe now has a procedural metal look (no game files needed); older files refresh their cable materials and meshes on the next draw. (3) Teleport Chain is an option: off by default, so base teleporters have no length limit; when on, the Length field and the Teleport Chain button appear. (4) Teleport Chain binds each node's two teleporters to one empty so they move and turn as one, keeps every socket on its teleporter, and links the node's two power terminals with a power cable. A Bind Together button does the same for selected devices. (5) New Delete Cables and Clean Up Ends buttons remove a cable together with its ends. Nothing runs in the background; plain X or Delete still leaves the ends until Clean Up Ends is used.

## 0.12.16

Cooking Twine feedback round and a Sous Chefs pilot card fix. (1) Teleport sockets take one cable and are never subdivided or segmented. A Segments option (length 0.5 to 50 m) cuts power, ByteBeat and pipe runs into pieces of the length you choose. Teleport Chain runs teleport cables between two teleporters: from the active one, a cable up to the Max Length, then a two-teleporter node (the teleporters back to back, origins 20 cm apart, the cable connections on the backs facing outward), and so on; the last cable is the short one. (2) Cables now have a color per type (power green, teleport blue, ByteBeat pink, pipe grey) and shapes approximating the game's conduit parts: a flat chamfered band with collars for pipe, a thin diamond for ByteBeat, an octagon for the portal wire. (3) Click Order shows a banner, a ring on the last device and a rubber band, and right-click ends it. The Route button is named by type: Route Power, Route Byte Beat or Route Piping. (4) New Free Draw: click two arbitrary points to draw a cable or pipe between them with no snapping to anything (for decoration); the run goes on from the last point, N starts a new run, and Segments still apply. (5) Fix: the Sous Chefs pilot card now stays 20 px clear of Blender's Move / Rotate / Scale gizmo and The Cleaver's arrows, so hovering the card no longer lights the gizmo.

## 0.12.15

New tool Cooking Twine (last in the default order, after Sous Chefs) and a Cleaver fix. (1) Cooking Twine connects devices with power, teleport, ByteBeat or pipe cables that follow the devices' sockets. Connect Selected joins two selected devices at their nearest sockets, taken or not (several cables can share a socket). Route Power chains the selected devices from the active one, nearest first, ties broken by name with the number of ties reported; Click Order routes in the order you click the devices instead. Subdivide splits a cable into pieces; Disconnect removes the selected cables. A setting picks how the cable ends follow a device: Follow Device (drivers), Parent (Light) or Free (like plain Base Builder). The cables are the same rigs Base Builder makes, so they export and open there. Nothing runs between button presses. (2) Fix: with a Cleaver cut on, a click on the Sous Chefs pilot card or tray is no longer lost (the Cleaver used to reselect the part behind the card first). Also, new cables are named faster in files with many cables.

## 0.12.14

Sous Chefs. (1) The pilot card sits twice as far from the seat (60 px at UI scale 1, on the left when the right side does not fit) so it no longer covers the cockpit. (2) The card's text is 30% larger. The release also carries two files for the coming Cooking Twine cable tool, a socket data file and a cable helper module; nothing uses them yet, so nothing else changes in Blender.

## 0.12.13

Sous Chefs. (1) The pilot card now hangs off the seat instead of the cockpit's box or origin: it sits a short distance to the side of the seat, level with it, with its leader line starting at the seat, so it stays close on large cockpits such as B_COK_E. (2) The head chips on the card are 25% larger (50 px). (3) Fix: figures dragged from the Asset Browser before any figure had been added from the panel now find the backpack textures.

## 0.12.12

Sous Chefs. (1) Every figure, standing and seated, now carries the game's backpack (the Armoured Anomaly its own style; the Autophage its hood ring and skirt, with the game's textures); figures already in a file switch to the new model in place, and pilots pick it up too. (2) Preferences > Sous Chefs > Pilot Rig Empty chooses the empty's look for the Pilot Rig (Plain Axes by default; also Arrows, Single Arrow, Circle, Cube, Sphere, Cone); changing it restyles the rigs in the open file. (3) Dragging a figure from the picker tray shows a ring on the first cockpit's seat; let go within about 60 pixels of it and a pilot is seated, whatever the pose; a seated figure let go anywhere on the first cockpit (also on a mesh parented to it) seats too. (4) The pilot card's race chips are the races' heads, larger. (5) Figures added from the picker tray face along the Y axis of the selected object (Z for Base Builder parts), else toward you. Blender's own asset shelf drop is unchanged.

## 0.12.11

Sous Chefs cockpit pilot. (1) Seat Pilot in First Cockpit (panel) or the new heads-up pilot card puts a seated figure in the first cockpit (lowest Base Builder order, like BBE). An empty, "Pilot Rig", sits at the cockpit's origin: the cockpit and the pilot are its children, so moving, turning or scaling the empty moves both. The pilot follows the seat and always stays full size, however the cockpit or the empty is scaled. The cockpit's own Location / Rotation / Scale and its exported position are unchanged; deleting the empty leaves the cockpit in place; Remove takes the empty, the pilot and its seat marker out. (2) Pilot card: while the first cockpit, its Pilot Rig or its pilot is selected (Sous Chefs panel open), a card beside the cockpit with seven race chips (click = seat or swap the race), an eye to hide / show the pilot, Remove, and Move Pilot when another cockpit has become first. (3) Drag a seated figure from the picker tray onto the first cockpit: it lights up and the figure shows on the seat; let go to seat it. Over another cockpit a tip says only the first cockpit gets a pilot. (4) The panel keeps Seat Again, Hide / Show and Remove as a fallback. No drivers, handlers or timers: three constraints on the pilot.

## 0.12.10

Sous Chefs: (1) a picker tray at the bottom of the viewport while the Sous Chefs panel is open: the seven races side by side at their true heights, Seated / Standing, Shy Mode. Click a figure to add it at the 3D cursor; with Sous Chefs selected, a click swaps them for that figure where they stand (Shift-click adds instead); drag a figure out of the tray to stand it on the surface under the mouse. The readout above the tray gives the selected figure's sizes (no longer in the panel); the panel adds Swap Selected. The tray stacks above The Cleaver's tray. (2) The Asset Browser library ships ready-made and is set up when the add-on is enabled ("Ziggy's Kitchen", catalogs Seated and Standing); the Add Figures to Asset Browser button is gone (Rebuild Sous Chefs Asset Library stays in F3). (3) Asset shelf: Show / Hide Asset Shelf in the panel puts the 14 figures along the bottom of the viewport to drag in (tick the Standing and Seated catalogs once in the shelf). (4) Fix: Add Sous Chef no longer fails in a file holding a figure linked from another file. Nothing runs in the background while the panel is closed.

## 0.12.9

Sous Chefs: the figures carry the game's own color and normal textures (default suit colors; about 14 MB, the add-on zip is now about 18 MB). They show in Material Preview and renders; the Solid view keeps the race colors. The textures are unpacked once into the add-on's user folder the first time a figure is added. Figures already in a file switch to the textured model when that race and pose is added again (or all at once with Add Figures to Asset Browser), keeping their place and name. Asset Browser previews show the textures.

## 0.12.8

Sous Chefs: the 14 figures are now built from the game's own character models (decoded, posed standing or seated, cut to the same measured sizes, about 7,200 triangles each), shipped as a finished data file inside the add-on, so users need no game extraction. If the data file is missing the tool falls back to the simple box figures. Not included: appearance morphs, items and jetpack, materials.

## 0.12.7

Sous Chefs: the figures are now the full models (about 3,600 triangles each: rounded torso, pack with tanks, helmet and visor, jointed limbs, knee and shoulder pads, gloves with fingers; same measured sizes), and the Asset Browser entries show preview pictures (press Add Figures to Asset Browser again to refresh the file).

## 0.12.6

Sous Chefs: the Remove button is gone (delete a figure like any object); new Add Figures to Asset Browser button writes the 14 figures to an asset file and adds it as the "Ziggy's Kitchen" asset library, so a figure can be dragged from the Asset Browser into the viewport. Nothing runs in the background.

## 0.12.5

New tool Sous Chefs (last in the default order, after Kitchen Window): seated or standing scale reference figures for each of the 7 races (14 figures, about 400 triangles each, flat colours), added at the 3D cursor; Remove deletes the selected figures, or all when none is selected; a height / width / depth readout for the active figure. The figures are tagged reference-only and excluded from NMS export, and carry no ObjectID, so the other tools ignore them. Nothing runs in the background. Sieve: the fold triangle fix.

## 0.12.4

Tool tooltips are a single line (no "About This Tool" above them). The Pass target box reads the ship name and "Ship Slot N" with a jet symbol, then "Acct.: `<Steam name>` (…nnn)", then "Save Slot: N. `<save name>`"; the save-file names line is gone, and Take from Pin shows the Steam name instead of the st_ folder.

## 0.12.3

Every tool's header icon shows a one-line tooltip on hover (Blender has no tooltip for a panel header itself). Preferences: "Enable The Pass (Quick Save)"; The Cleaver gets its own box with Cut Final Renders (now only there), Shy Mode Delay and defaults for new files (axes, Snap, Story Height, planes, opacity, Shy Mode), plus Apply to This File and Use This File's Settings. The Cleaver: "i" after its title (it adds to system load, may lag with Material Preview on), Snap Z to Stories and Story Height on one line, "story" / "stories" throughout; its file-load handling now survives File > Open (old files open with Snap off). Sieve: Show / Rebuild Collision Map; "Click collision to find its part" only when problem parts are found, right above them; with the report in the sidebar the top part folds under "Collision Map". Balance Scale: sort by Name, Scale or Uneven, reversible; select-all, count and sort under the Clear button. The forward ship keeps following parts after File > Open. American spellings in the interface (The Broom Stories / Center On, Kitchen Window Ship Center).

## 0.12.2

The Cleaver: circle select with the cut on now leaves out hidden parts (the circle tool's press never reached The Cleaver); hidden parts drop out of a big box select much sooner. Sieve: Max Piece shows one decimal (9.5, not "10 m"), and files saved with 10 m move to 9.5 once; Clear, Build and switching tools with collision on are much quicker (collision is deleted in one go, meshes included). Solo Mode: no gap above the Kitchen Window after switching to it, and the Kitchen Window panel draws quickly. The forward indicator no longer re-measures the ship on every selection click, and does nothing while it is off.

## 0.12.1

The Cleaver is lighter with the cut on: moving parts or changing the selection no longer re-checks every part, the parts count updates a few times a second, a click casts 1–2 rays, and a big box select no longer freezes Blender (hidden parts drop out a moment later; visible parts seen only in slivers are now kept). Its mouse hooks are only there while a cut is on. Snap to Storeys is switched off once in files saved with it on; Shy Mode is only on the tray. Sieve: Max Piece runs 1–10 m in 0.1 m steps (9.5 m by default); a Clear button deletes the collision and the whole report; an "i" after the Sieve title explains that most of the report lists potential problems, while cables are known issues.

## 0.12.0 (public beta)

First public beta release. The title bar's version reads "0.12.0 public beta" and the extension tagline says "Public beta". The Cleaver: the panel header's Start / Stop button now shows its icons (they were blank in 0.11.28).

## 0.11.28

The Cleaver: tooltips on the tray's small icons (Shy Mode, Stop, Save, Load); the panel header's eye is now a Start / Stop button (green round button to start, red stop sign to stop); Fold Tray Away is called Shy Mode.

## 0.11.27

The Cleaver: double-clicking a cut in the Load list now loads it (two quick clicks on the same row, timed by the add-on).

## 0.11.26

The Cleaver: tray buttons act on mouse release (Save / Load no longer lose their dialog); Save, Load and Rename open heads-up boxes in the viewport instead of Blender dialogs; double-click loads a saved cut; Rename button in the panel list; Stop is an octagon and clears the cut at once; clipping left behind by The Cleaver is cleared when the cut is off; Snap to Storeys starts off and the cut-plane Opacity starts at 0.001.

## 0.11.25

The Cleaver: saved cuts with their view angle, kept in the .blend (tray Save / Load, Saved Cuts list in the panel above Cut to Selection); the tray's empty space above the storey arrows holds Eye + Stop (X row) and Save + Load (Y row); OFF in the top bar became a second Eye; the Eye folds the tray down to its top bar while the mouse is away (Fold Delay in the preferences).

## 0.11.24

Model Monkey: the watch folder is gone; the list of models in a pack has Select All; texture names with a colour variant after the type word (LightCycleSam_color_BLUE_light) are read as that map, a lone unnamed normal map joins the pack's one named set, and when a pack has a single texture set every bare part gets it (sams-lightcycle no longer comes in white).

## 0.11.23

Model Monkey joins Ziggy's Kitchen (its own panel, "Model Monkey"; File > Import > Model Pack; settings in Ziggy's Kitchen's preferences, kept across updates); it replaces the separate Model Monkey add-on. New default tool order: The Pass, Model Monkey, Sieve, Balance Scale, Z-Referee, The Cleaver, Chopping Board, Piping Bag, The Broom, Kitchen Window. The Cleaver: box select with the cut on no longer picks parts hidden behind or below what you see.

## 0.11.22

The Cleaver: selecting works again with the cut on in Material Preview (since 0.11.18 the cut's click handler held every mouse press, so nothing could be selected). Click, Shift-click, box, lasso and circle select now let Blender select first and then keep the parts you can see inside the cut; box select works zoomed right in.

## 0.11.21

Sieve: Split Long Cables works with Base Builder Extended's wiring (cables tied to device sockets). The new middle points are free junctions, like BBE's own Subdivide; before, they copied the start's tie to its device, so the pieces piled up on one device and looked like duplicate cables.

## 0.11.20

Sieve: Split Long Cables cuts power lines, bytebeat cables and supply pipes longer than Max Piece (10 m by default) into equal pieces end to end; teleport cables are left alone (a cut one stops working). Show Cuts marks the cuts in the viewport first; Selected Only keeps to the selection; Base Builder lines keep their rig, so the run stays editable. The Cleaver: Cut Final Renders no longer crashes F12 (nothing is made in the render thread); undo is lighter; box select checks the parts' vertices inside the cut and works after Transform-tool drags.

## 0.11.19

The Cleaver: F12 no longer crashes with Cut Final Renders off (the cut is just switched off for the render); Ctrl+Z is fast again in Material Preview (undo leaves the materials alone); box select drops cut-away parts; panning and zooming in Material Preview no longer act as if inside the hull (Auto Depth and Zoom to Mouse off while cut); EEVEE: cut-away parts cast no shadow (a sun no longer looks clipped). The Broom: a Picked room's floors and ceilings copy the picked tiles, triangles included, instead of refilling the outline (Copy Picked Tiles, on by default).

## 0.11.18

No tool marked beta any more (The Broom, Kitchen Window, Sieve, The Pass, The Cleaver). The Pass came back: its preference is kept in the add-on's own user folder, so updates no longer switch it off. The Cleaver: click-select through the cut in Material Preview works (it fixes the selection after Blender's own click, skips culled back faces); Cut to Selection keeps 3 m round the selection and zooms in; + / − grow or shrink the cut on every side; changes to the cut are undo steps.

## 0.11.17

The Cleaver cuts in Material Preview and Rendered too (a cut node per material, only while such a view is open, never saved), click-selects through the cut there, takes everything out for saves, renders, undo and file loads (Cut Final Renders option), no longer gets stuck after a file load, steps aside for Order Up! / Sweep / the D-pad, stands back while BBE's slicer cuts, theme axis colours, cut-plane opacity. The Broom: Materials sub-panel before Room Shape; Add/Remove Tiles keeps the tiles picked before.

## 0.11.16

new tool The Cleaver (beta): a slab per axis cuts the viewport away without hiding parts (everything still exported); heads-up slider plate with two-handle sliders, storey steps and snap, arrow handles on the cut planes, Cut to Selection.

## 0.11.15

The Broom: the ring sits above the floor with every family (measured on the models' walking surfaces; Timber, Metal and Concrete were under); scaled gap tiles keep the real walking surface and are sized on the models' own widths; Picked handles separate buildings, quarter and triangle tiles, sets the family from the first pick, outlines spots where full walls don't fit, and has Add/Remove Tiles; power doors per family (Power Door slot and paint role); Corners get In From Wall; Ctrl+Z while painting undoes the last stroke, and Sweep ends painting first.

## 0.11.14

The Broom: new Picked room shape (walls round the outer edge of selected floor tiles); the ring's top always above every floor tile it overlaps; L-shaped and tilted rooms no longer leave a gap at the inside corner (a gap tile is tucked into the corner of two others; gap tiles next to a wall reach the wall).

## 0.11.13

The Broom: Ring Scale for round and curved rooms (default 1.2) closes the small gaps beside the ring; curved-room edges filled with half tiles lined up with the whole tiles (no shifted overlapping extras); fixed the Sweep Again crash after painting a door variant that wasn't in the scene yet.

## 0.11.12

The Broom: the full border ring on round floors again, flat 1 cm above the squares; round-room corners all filled alike (a half tile in each inner corner); no holes left in L-shaped rooms; gap bands along walls as whole strips (fewer tiles); Paint Walls only reaches the first wall under the mouse; double-click Wall / Window / Doorway for the family's variants.

## 0.11.11

The Broom: rooms centred on the 3D cursor or active object; whole tiles first (never turned), ring triangles with Ring Accuracy and Match Walls, one-size scaled gap tiles; Fewest Parts tiles up to 1.5×; Done and Edit another room; floating Sweep while editing; Check Scene by room (covered floors beside walls only) with Clear; sub-panels always solo; preview eye in the panel header; wall previews drawn over built rooms. Balance Scale ignores cables.

## 0.11.10

The Broom panel in four collapsing sub-panels with one Sweep button (panel header + floating viewport button). Floors squares-first: grid lined up with a wall, last rows flush and overlapping, gaps patched with squares, triangles only for curves or where squares can't reach. Second floor of another size fills tiles n × n or scales to fit. Last straight wall flush at the corner. Eyedropper picks any visible part in the viewport and refuses non-parts. Paint Walls no longer blocks the sidebar (keys 1–4 switch role). Other Parts rotate about X, Y and Z.

## 0.11.9

Balance Scale flags mirrored parts (negative scale) and Fix Mirrored places the mirror twin at positive scale; Ignore Sign removed. Sieve's collision data ships inside the add-on (0.11.8 only looked in D:\\NMS_DEV\\zk_collision, so Show Collision and the station models failed on other machines). The Broom marked Beta; round 2: round and outline rooms follow the curve, outlines from any mesh, curve or text, Fewest Parts, painted doors, windows and openings, no Base/Corvette choice, Delete Room for the selected room, Start Over; eyedropper traceback with nothing active fixed.

## 0.11.8

new tool The Broom: rooms for bases and corvettes from rectangle, round or outline footprints; floors, walls, windows, doorways, ceilings and any other part; families or any part per slot; floor and wall patterns; preview and heads-up; Sweep Again from the room's empty; two-storey warning on the plan and a room-height check for parts already built.

## 0.11.7

Kitchen Window brings in any Charon Forge hangar (Round, Square, Triangle) and, optionally, any of its six exteriors, swappable while open; the roof check uses each hangar's measured roof (Round's warnings now start near 58 m, not 77.4 m). COMMIT VIEW button on the D-pad. Outlying parts selectable from the panel, with a line to each. The report shows your own camera settings from the pinned save.

## 0.11.6

The title bar stays at the top with no dropdown arrow and isn't part of Solo Mode. The Pass is a normal tool panel again (draggable, part of Solo Mode) with Order Up! still in its header. The floating Order Up! waits for the mouse release, so the rename question no longer gets confirmed by the click.

## 0.11.5

Show Forward is an eye icon right of the Solo icon (Fighter only; it hides when the sidebar is narrow) and the main panel is just its header. The Pass has its own panel under the main one, styled like the tools and kept in place; Order Up! moved into its header, and a floating Order Up! button sits in the lower-right corner of the viewport (75% opacity, adjustable).

## 0.11.4

Sieve checks cables and pipes by length and direction (long lines hang the station exit, block re-entry or stop planet landing; keep each at 5 m or less), counts enlarged and shrunk corvette parts (a ship with both failed in game; with either kind alone it passed), and words the doorway fit as a guide ("overlaps the frame by") because the game has let overlapping ships through.

## 0.11.3

The Pass can push to (and rename in) a save that holds a ship name the game cut mid-character; before, such a push failed with a text-encoding error and wrote nothing. Data, no version needed: Sieve's known problem parts now list power lines, teleport cables, bytebeat cables and supply pipes as confirmed in game (long lines hang the station exit and block planet landing; short ones are fine).

## 0.11.2

Sieve's hangars are now every doorway a corvette uses: Cosmos tubes A, B and C (different ceilings), Outlaw / Abandoned (the old classic shape) and the Anomaly; the plain classic station has no corvette pads. The Pass asks before renaming the ship when the Base Builder's Name changed, and has a Clear Target button. Solo Mode keeps the uppermost open tool when turned on.

## 0.11.1

The Pass moved under Show Forward (fixed, not in Solo Mode); corvette-only target picker, read once and remembered (the 0.11.0 pick could silently not stick); only the target's part list is read and replaced in the save (fast, rest of the save untouched); heads-up next to the navigation gizmo; Replace ship clears the scene first. Solo Mode watches the panels and no longer switches itself off after one bad reading. Sieve: station tubes' torn ends cut cleanly instead of pixelated.

## 0.11.0

The Pass, Phase 1 (beta, expert, off until turned on in the add-on preferences): save target kept in the .blend, Order Up! push with backups, rollback and read-back check, hidden-parts warning, import/export by clipboard and file. Tool panels can now be hidden by a preference (core.make_tool_panel poll).

## 0.10.14

Sieve: hidden parts hide their collision (and leave the report); station hangars cut to about 300 m with a torn end; see-through materials for Material Preview.

## 0.10.13

Chopping Board: starting list of 36: C_WALL, the legacy short, small and thin walls, and every triangle floor (legacy concrete, metal, wood included) added back; a saved 0.10.12 list gets them once.

## 0.10.12

Chopping Board: starting list cut to 17 plain parts (detailed walls and framed floors repeat their trim in every tile; they warn instead), C_WALL-style searches find the ObjectID, the Add Anyway tick box removed (warnings show, Add adds), GRAV_FLOOR known. Kitchen Window: FILL button; the panel report matches the heads-up; note for a paragon below the floor.

## 0.10.11

Chopping Board: Splittable Parts list (ObjectID + description; Add Part live-searches every NMS part; remove), all floors and walls added (122 parts), safety checks when adding and splitting (groups, parts with a job in game and non-flat parts are never split; corvette parts, openings and unknown parts need confirming), a confirm above 500 new parts, tooltip on Split Panels.

## 0.10.10

Sieve: Opacity slider for the collision (Solid at the slider's value, the fainter kinds in proportion).

## 0.10.9

Sieve removes its collision and hangars when another tool opens. Kitchen Window: report in the viewport or the panel, not both; the hangar floor stays under the ship's parts when the paragon is below it (from the small-ship screenshots).

## 0.10.8

Sieve: the Picked line clears once the picked part is no longer what's selected.

## 0.10.7

Solo Mode collapses Blender's own panels directly, so the look and order never change; Solo button is the Outliner icon.

## 0.10.6

Solo Mode keeps the tools in your order (each panel draws its own header instead of being renamed). Sieve: the Anomaly's mouth moved to the ship's middle; known problem parts show in the heads-up or the panel, not both.

## 0.10.5

Piping Bag out of beta. Sieve: Known Problem Parts section (whole list; add the selected parts, remove entries); the Anomaly turned round to face like the stations. Solo Mode keeps each tool's own panel and is a star icon next to the title (the version gives way first when narrow).

## 0.10.4

Sieve: collision of a deleted part goes with it; Known problem parts list; station fit at the game's corvette hover height (4.5 m); static physics read from the game files. Solo Mode as sections of the main panel (click a header to switch). Piping Bag: preview only of picked lines; asks before heavy work on complex models.

## 0.10.3

Piping Bag curve preview (the finished curves drawn live as settings change); Solo Mode (one tool panel at a time, picked from a row of icons); Sieve hangars as radio buttons, placed so the ship floats in the doorway at its best crossing height.

## 0.10.2

Sieve collision placed at each part's placement locator (corner and edge pieces were up to 12 m off, e.g. B_STR_M_NW); one default orientation for face-mounted parts; report button names its action; bin button removed; parts-without-collision list optional. Piping Bag curve smoothing (Smooth, Keep Corners, Roundness, Order); tool panel contents indented under their headers.

## 0.10.1

Sieve from first feedback: click collision to select and name its part, kind switches only for kinds present, Wire removed, one switch per hangar above the report, report in the viewport or the panel, Game Data section explained.

## 0.10.0

Sieve (beta): the game's collision per part, hangar doorway fit, All Parts or Selected Parts.

## 0.9.9

One camera rule fits all 8 Chonkster shots; a paragon behind the ship is ignored.

## 0.9.4–0.9.8

Graphic on-screen D-pad (drag, scroll step), 3PV button that works after orbiting, Left/Right fixed, pad kept clear of toolbar and sidebar, version in the panel header, camera calibrated from in-game screenshots.

## 0.9.0–0.9.3

Kitchen Window (beta): hangar, pad checks, labelled HUD, camera follows the ship's bounds centre. 0.8.x: Piping Bag picking: wireframe overlay, Waypoints and Steer, visible edges with Pick Through Surfaces, Straight Through, Poly/Bezier/NURBS; beta from 0.8.3.

## 0.7.1–0.7.2

Z-Referee collapsible Tolerance box and background scan with progress; version read from the manifest.

## 0.7.0

Spread Both Ways and the move estimate (Z-Referee); Piping Bag phase 1.

## 0.6.1

One-click Resolve plans every move first, deletes duplicates once, auto passes.

## 0.6.0

Multi-select results lists; Balance Scale's button renamed Filter By Scale.

## 0.5.0

Forward indicator ships rebuilt from rounded shapes.

## 0.4.2

Chopping Board handles triangular panels (all 14 triangle floors).

## 0.4.1

Each tool gets its own sidebar panel; Chopping Board's thickness report removed.

## 0.4.0

Z-Referee highlight and allowed conflicts.

## 0.2.0

Balance Scale gets the Exact compare mode.
