# Ziggy's Kitchen 0.12.23 Public Beta: User Guide

Dec 7, 2026 · @ChefZiggy

## Welcome

**Welcome to Ziggy’s Kitchen**

Ziggy’s Kitchen is a Blender add-on for performing diagnostic and design functions for No Man’s Sky bases and corvettes. The tools it provides help you spot common problems, preview fixes, and speed up a few building tasks. It’s meant to work alongside other No Man’s Sky Blender add-ons, not compete. Besides, everyone had their favorite tools and likes to keep them handy.

The diagnostic tools cover checks like scale, Z-fighting, collision, and hangar fit. Helper Tools offer functions for cut-away views, part splitting, and building entire rooms. Also included (as an option) is a direct push to the NMS save file. Each tool has its own section below, with what it does, how to use it, and any quirks worth knowing before Blender gets creative.

This is a beta. Make backups before using tools that change geometry or write to files, and treat in-game results as the final test. Blender is excellent at many things. Knowing what your base will do in No Man’s Sky is not one of them.

## Install and first look

Ziggy's Kitchen needs Blender 4.2 or newer (it is built and tested on 5.3).

1. Download ziggys_kitchen-0.12.23.zip. Do not unzip it.
2. In Blender open Edit > Preferences > Get Extensions, open the arrow menu at the top right and choose Install from Disk, then pick the zip.
3. Open a 3D Viewport, press N for the sidebar and click the Ziggy's Kitchen tab. The title bar shows "0.12.23 public beta" when the sidebar is wide enough.
4. Each tool is a panel in that tab. Expand only the ones you need; they do not touch your scene until you press their buttons.

Solo Mode shows one tool at a time, which keeps a narrow sidebar tidy. Switch it on in the add-on preferences, along with the other options (some tools, such as The Pass, stay hidden until you enable them there). Preferences are saved between sessions.

## Finding the tools

In a 3D Viewport, press **N** to open the sidebar and choose the **Ziggy’s Kitchen** tab. Each tool has a panel. Expand the one you need. 

The Pass is hidden until you enable it in the add-on preferences. Solo Mode is also in the preferences. It keeps one tool panel open at a time, which is handy when the sidebar is narrow. Additionally, Model Monkey has several settings found in Preferences. It is always a good idea to look in there after installing an add-on.

Most tool settings are stored with the current Blender file. Some add-on preferences are global. Hover over the small information icons and buttons for short tooltips. Blender does not automatically put a tooltip on every panel header, so the more important ones got an icon for that.

## The tools

### The Pass

The Pass sends a ship from Blender to a selected No Man’s Sky save. It can also import and export ship data. Enable **The Pass** in Ziggy’s Kitchen’s add-on preferences, then open its panel and choose a target save, slot, and ship. The target is stored in the `.blend` file, so you do not have to select it again every time you make a change.

Use **Order Up!** to push the current ship to the target. The tool makes backups before writing and checks the save after the write. Hidden parts are skipped unless **Push hidden parts** is enabled. Import and export controls are in the panel’s **Import / Export** section. You can import from the target save, clipboard, or file, and export to the clipboard or a file.

The Pass currently works with Steam saves. Other save formats will be added. Writing saves requires the `lz4` Python package and the panel provides installation instructions if it is missing. Check the target carefully before pushing. A one-click save edit is still a save edit.  (But there are backups.)

The reason for The Pass is simple. When working on a build or testing a ship, you often have to go back and forth between the game and Blender to check how something looks or behaves in game. Even files pinned by Base Builder or Base Builder Extended still need to be checked before saving. This is a sharp, pointy tool that does what it is told, assuming you know what you are doing. Use it accordingly.

### Model Monkey

Model Monkey imports model packs from `.zip` or `.rar` archives, including their textures. Use the panel’s **Import Model Pack** button. If the pack contains multiple models, choose which ones to import. Imported models are placed in their own collections, and the importer connects supported texture maps to materials.

The pack can contain common formats such as FBX, OBJ, glTF/GLB, DAE, STL, PLY, USD, Blender, and 3MF. Model packs are not all organized alike, so the result depends on what is inside. The tool makes a good attempt, but it does not make every format or material setup identical by force of optimism.

### Sieve

Sieve checks a ship for collision problems using the collision shapes available to the add-on. It can flag known problem parts, long cables, and parts that do not have collision data. It also checks whether a corvette fits the selected station or Anomaly hangar profile.

Run the collision check from the top of the panel, then inspect the report in the viewport or panel. Select reported parts from the list to find them in the scene. You can add or remove entries in **Known Problem Parts**. Use the hangar controls to choose a profile and rerun the fit check.

The report is a prediction based on the collision data and hangar dimensions available to Sieve. Missing collision data means the tool cannot check that part. The game remains the final authority, as usual.

### Balance Scale

Balance Scale finds objects whose scale matches a value or falls into a chosen comparison range. Set the threshold and comparison, choose whether to use world-space scale, and optionally limit the search to the current selection. Press **Filter By Scale** to list matches. With **Live** enabled, the list updates when you change the filter settings.

The results distinguish negative scale (mirrored objects) from non-uniform scale (different X, Y, and Z values). Select the rows you want to change, then use the normalization or mirror-fix controls shown with the results. Review the suggested values before applying them. Scale is one of those numbers that looks harmless right up until the game doesn’t like what you’ve given it.

### Z-Referee

Z-Referee scans meshes for likely Z-fighting: faces that overlap or sit close enough to flicker in the game. Choose whether to scan the whole scene or just a selection, adjust the tolerances if needed, and press **Scan for Z-Fighting**. The results list conflicting objects and estimates how far the largest fix may move geometry.

Selecting a result highlights the pair of objects and shows where the potential for Z-fighting exists. Select one or more results and choose **Resolve Selected**, or resolve all listed conflicts. The tool can nudge geometry apart and handle detected duplicate faces. If two overlapping surfaces/objects are intentional or won’t be seen by the player, you add that pair to the **Allowed Conflicts** list so it is skipped by later scans.

Inspect the preview estimate and save a backup before resolving a large batch. Just in case.  (Again, the Pass saves backups for you, but…)

### The Cleaver

The Cleaver gives you a three-axis cutaway view of the scene. Start it from the panel header button, then adjust the cut planes to reveal what’s inside. The cutaway changes what the viewport displays. It does not delete or permanently hide the parts behind the cut.

Use **Cut to Selection** to move the cut to selected geometry. Save useful setups in the saved cuts list, then load them later. The viewport controls include options such as Shy Mode and Save/Load. Hover over them for their tooltips. The Cleaver is a viewing aid, not a dramatic delete key.

Note: The Cleaver uses a fair share of system resources while it is active. It uses none when it is off, which is at least polite. Material Preview can lag on less capable systems or in scenes with many parts.

### Chopping Board

Chopping Board splits supported panel parts into a grid of thinner pieces. Select the panels to split, choose a split count or maximum thickness, and set which face stays in place. Turn on **Preview Tiles** to inspect the planned result, then run **Split Panels** when it looks right.

The panel includes a list of splittable part types. Parts outside that list, or parts that do not meet the tool’s geometry checks, are skipped with a reason shown in the panel. Splitting can create many objects, so check the preview and part count before asking Blender to dice an entire base.

### Piping Bag

Piping Bag turns paths along mesh edges into curves. Select one or more mesh objects, choose how edges should be found, set the curve type and smoothing, then use **Pick** to click the paths you want. Ctrl-click removes a picked path. Choose **Make Curves** to create curves from the picked paths. **Extract All** builds curves from all eligible paths in the selected meshes without picking each one manually. This can create a lot of objects. The tool warns you, but it cannot stop you from ignoring the warning.

Use the preview to see what the picked lines will become. Sharp-angle, marked-edge, through-surface, weld, and simplification settings control which paths are found and how they are cleaned up. Large meshes can mean a lot of edges to inspect. The warning is not decorative.

### The Broom

The Broom builds No Man’s Sky rooms from supported building parts. Its panel has sections for the room type, materials, shape, and room tools. Choose the parts and room shape, set the number of stories and which floors, walls, and ceiling to include, then inspect the viewport preview. Press **Sweep** to build the room.

You can edit an existing room, adjust its tiles and wall placements, and paint wall slots with doors, windows, and other variants. The room-height check warns when a room exceeds two stories. A warning is much cheaper than finding out the hard way after placing several hundred parts.

### Kitchen Window

Still a work in progress, the Kitchen Window previews a corvette’s third-person camera and checks where and how the ship fits a hangar landing pad. Open it from the panel after a ship is in the scene. The view controls adjust the camera aim, follow behavior, and flight speed. Use the on-screen D-pad or the panel controls to move the aim point. **3PV** previews the view, and **Fill** frames the viewport to the in-game view. (Approximately.)

Choose a hangar and pad to see the fit report. The optional station interior and exterior models come from Charon Forge. The camera and fit check can still be used without those models, but the viewport will have less scenery to judge by. Use **Commit View** to keep the preview setup or **Cancel** to close it without committing.

### Sous Chefs

Sous Chefs adds scale-reference characters modeled on No Man’s Sky player figures. Choose a race and seated or standing pose, then press **Add** to place a figure at the 3D cursor. Select existing Sous Chefs and use **Swap Selected** to change their race or pose while keeping their placement.

The figures are references, not game parts. Ziggy’s Kitchen’s own tools and exporters identify and skip them. You can also show the optional Asset Shelf and drag figures into the scene, or set up the optional Asset Browser library from the panel. **Seat Pilot** adds a seated figure to the first cockpit in the ship. It follows the cockpit as it moves, because pilots should not be left behind during routine editing.

### Cooking Twine

Cooking Twine draws cables between supported device sockets. Choose a cable type and end behavior, then select two devices and press **Connect Selected**. For more control, use **Route in Click Order** or **Free Draw** and click the sockets in the viewport. Turn on **Show Sockets** to mark available connection points while routing.

Power, ByteBeat, and pipe cables can be drawn in segments of a chosen length. Subdivide, disconnect, delete, and clean up cable ends with the other panel buttons.

Teleport cables are not segmented because that breaks the teleport function. If you enable **Teleport Chain**, the tool inserts intermediate teleporter pairs to keep each run under the chosen maximum length. There is an option to include an electrical connection between the two teleporters in a node pair. This is only needed if you are powering the chain from a discrete power supply. Normal ship power is usually enough.

## Known limits

This is a beta, and several things have been checked in headless Blender but not yet by many people in real Blender and the game.

- Some tools have not been tested against every other No Man's Sky Blender add-on. Conflicts are possible but every effort has been made to avoid it.
- Results in the game (hangar fit, collision, imported ships) depend on your own models and game version.
- Always keep a backup of your .blend files before running anything that edits geometry.

## Feedback

Send bug reports and ideas to: **.chefziggy on discord.**

A useful report has four things:

1. The version shown in the title bar (for example "0.12.23 public beta") and your Blender version.
2. The tool you were using and the steps that led to the problem.
3. What you expected and what happened instead; a screenshot helps.
4. Any red error text from Blender's console (Window > Toggle System Console on Windows).

Ideas and "it would be nice if" notes are just as welcome as bugs.

## Extensions-site listing text

Short description (one line):

```markdown
Public beta: diagnostic, repair and building tools for No Man's Sky bases and corvettes.
```

Long description:

```markdown
**Ziggy's Kitchen** is a toolbox for designing No Man's Sky bases and corvettes in Blender. It works alongside the other No Man's Sky Blender add-ons.

**Check** your design before it goes in game: find Z-fighting, scaled objects and collision problems, and test whether a corvette fits a station or Anomaly hangar doorway.

**Fix** what you find, with previews before anything changes.

**Build** faster with whole rooms, thinner panel grids, curves from mesh edges, scale-reference figures, and cables between supported devices. Inspect ships with a three-axis cutaway view and a corvette camera preview.

**Import** model packs (.zip, .rar) with their textures, and push ships to Steam saves with a saved target in your .blend.

This is a public beta (0.12.23). Please back up your files and report problems; the user guide explains how.

Requires Blender 4.2 or newer.
```
