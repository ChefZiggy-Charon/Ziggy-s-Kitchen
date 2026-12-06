# Ziggy's Kitchen 0.12.22 Public Beta: User Guide

Dec 5, 2026 · @ChefZiggy

## Welcome

Ziggy's Kitchen is a Blender add-on with a set of tools for designing No Man's Sky bases and corvettes. It is meant to sit beside the other No Man's Sky Blender add-ons, not replace them. The tools fall into three groups: finding problems in a design before it goes into the game (scale issues, Z-fighting, collision), fixing them with a preview before anything changes, and a few building helpers (whole rooms, panel splitting, curve paths, a camera preview).

This guide began with version 0.12.0 and may not cover every feature or behavior in 0.12.22. The add-on declares Blender 4.2.0 as its minimum and uses Blender 5.3 as its main development and validation environment; compatibility across the full version range is not independently certified here. Your base designs, other add-ons and Blender setup will differ, so expect rough edges and please report them (see Feedback). Back up your .blend files and No Man's Sky saves before using anything that writes to them.

## Install and first look

Ziggy's Kitchen declares Blender 4.2.0 as its minimum version. Blender 5.3 is the project's main development and validation environment; compatibility across the full version range is not independently certified here.

1. Download ziggys_kitchen-0.12.22.zip from the Releases page. Do not unzip it.
2. In Blender open Edit > Preferences > Get Extensions, open the arrow menu at the top right and choose Install from Disk, then pick the zip.
3. Open a 3D Viewport, press N for the sidebar and click the Ziggy's Kitchen tab. The title bar shows the installed version when the sidebar is wide enough.
4. Each tool is a panel in that tab. Most interactive scene changes happen when you use a tool. In add-on Preferences under **Existing .blend files**, **Update Old Files on Open** is enabled by default and controls one-time scene migrations and cable refreshes when a .blend is loaded. Turn it off before opening a file to defer those changes. Sous Chefs library setup is a separate opt-in action; removing its Blender library entry leaves the copied library files in place.

Solo Mode shows one tool at a time, which keeps a narrow sidebar tidy. Switch it on in the add-on preferences, along with the other options (some tools, such as The Pass, stay hidden until you enable them there). Preferences are saved between sessions.

## The tools

| Tool | What it does |
| --- | --- |
| The Pass | Keeps save-target information in your .blend and pushes the ship to the game when you choose Order Up!; imports and exports ships. Hidden until you enable it in preferences. A custom save folder and target identifiers may be stored in the .blend; clear the target before sharing if it identifies your local setup. |
| Model Monkey | Imports .zip and .rar model packs, textures included. Due to the wide variety of 3D model types and how each can be saved this is not guaranteed to always produce the results you desire. |
| Cooking Twine | Creates and updates typed cables between device sockets. If file-open updates are enabled, it can refresh cables and node empties when a .blend is loaded. |
| Sous Chefs | Provides reference figures through an optional Asset Browser library setup, which creates local library files and adds a Blender asset-library preference. Removing the preference entry leaves the copied files in place. |
| Sieve | Checks for potential in-game collisions: whether corvettes fit station and Anomaly hangar doorways, etc.  It maintains a list of known problem objects that you can add to or remove items from. |
| Balance Scale | Finds objects with particular or odd scale values and normalizes them. |
| Z-Referee | Finds and fixes Z-fighting (overlapping faces that flicker). |
| The Cleaver | A three-axis cutaway view that cuts away what is in front without hiding or deleting any part. Start and stop it from the green and red button in the panel header. Save and reload cutaway views. |
| Chopping Board | Splits panels into grids of thinner panels. |
| Piping Bag | Makes curves from mesh edges. |
| The Broom | Builds floors, walls and whole rooms. It warns you when you create a room over two storeys tall. |
| Kitchen Window | Corvette third person camera preview and hangar fit check. |

Each tool's panel has its own button labels and hover tooltips; the heads-up icons in the viewport (such as The Cleaver's Shy Mode, Stop, Save and Load) show a short tip after you rest the mouse on them.

## Known limits

This is a beta, and several things have been checked in headless Blender but not yet by many people in real Blender and the game.

- Some tools have not been tested against every other No Man's Sky Blender add-on. Conflicts are possible but every effort has been made to avoid it.
- Solo Mode's panel watcher depends on Blender's internal UI layout information. If it cannot recognize the current layout, the watcher stops and automatic panel collapsing may be unavailable.
- Results in the game (hangar fit, collision, imported ships) depend on your own models and game version.
- Always keep a backup of your .blend files before running anything that edits geometry.

## Feedback

Send bug reports and ideas to: **.chefziggy on discord.**

A useful report has four things:

1. The version shown in the title bar (for example "0.12.22 public beta") and your Blender version.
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

**Build** faster: whole rooms, panels split into thinner grids, curves from mesh edges, a three-axis cutaway view that never hides your parts, and a corvette camera preview.

**Import** model packs (.zip, .rar) with their textures, and push a ship to the game with a saved target in your .blend.

This is a public beta (0.12.22). Please back up your files and report problems; this guide began with 0.12.0 and may not cover every current feature.

Declares Blender 4.2.0 as the minimum; Blender 5.3 is the main development and validation environment. Compatibility across the full version range has not been independently certified here.
```
