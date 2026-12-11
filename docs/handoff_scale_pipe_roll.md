# Handoff: Cooking Twine Scale section + live pipe roll (Sonnet chat)
Written 2026-12-09 by the chat "Cooking Twine feedback on 0.12.24". Suitable for **Sonnet 5.5** (straightforward operators and a small modal). The sister handoff is claude/handoff_casing_rework.md (Opus): both change cooking_twine.py, see "Shared file" below.

## Start
1. Read status.md (revision 75 or later) and follow HOLD AND COMMIT. Device folder D:\NMS_DEV must be connected (device_bash, mounted at $HOME/mnt/NMS_DEV).
2. Re-read D:\NMS_DEV\Claude outputs\unreleased\HELD.md. Held from the last round: cooking_twine.py abc284ce, twine_casing.py 27ee261a. **Start from the held cooking_twine.py** in unreleased\ziggys_kitchen\, build in your own work folder.

## Decided by the user (2026-12-09)
- NMS parts cannot be scaled non-uniformly, **except cable-type objects**: scaling a cable's X and Y thickens it and works in game (user's experience).
- **Scale section** in the Cooking Twine panel, where Show Sockets / Snap Offer used to be (that row was removed last round: between the Free Draw button and the Subdivide / Disconnect / Repair row). Contents: a **number field** and a **"Scale Selected"** button.
  - The field **starts with the existing X/Y scale** of the cable (the active one). X and Y **must stay the same magnitude** (one value for both).
  - Scale Selected sets X and Y of the selected cables to the field's value. Z is the cable's length stretch: never touch it.
  - **Teleport cables are left out** (invisible in game). Power, ByteBeat and pipe cables only.
- **Live pipe roll:** Roll Pipe becomes a short live mode: press it, the mouse wheel rolls the selected supply pipes, click or Enter keeps the result, Esc puts every pipe back. User said yes, 2026-12-09.

## To check before building (report to the user if any of these resets the thickness)
- cable_rig.py: does the rig drive or reset an object's scale (drivers, constraints, `refresh_all` restyling, `connect_segments`)? Cables stretch along Z by design (Balance Scale ignores cables for that reason).
- Does a thickness survive: Subdivide, Sieve Split Long Cables (sieve.py; it already keeps a pipe's roll), Repair, Update Cable Looks (`refresh_all(force=True)`), file load with "Update Old Files on Open", and a Base Builder rig rebuild / export (Base Builder 7.0.2 scripts were used in Claude outputs\work_twine_2026-12-01)? New pieces made from a thick cable should keep its X/Y.
- A cable whose existing X and Y differ: show X in the field and say so in the panel line; Scale Selected makes them equal.

## Design notes to settle in the build (ask the user only if unclear)
- The field: a FloatProperty with get/set (as `roll_angle` does since last round, see `_roll_get` / `_roll_set`): show the active cable's X scale until the user types a value; reset to following the active cable when the active object changes. Panel draws may read the active object only, never walk the scene (General rules).
- Field range and step: e.g. 0.1–10, arrows in 0.1 steps, shown with one or two decimals (status.md: "Value arrows must make a change big enough to notice, and the field must show it").
- Scale Selected: one undo step; report how many cables changed and how many were skipped (teleport, not a cable).
- Pipe roll mode: build it on the existing click-modal pieces (`_RunModal`, `Hud` banner + status text, `cancel()` on file load). Step per wheel notch = the panel's Roll (deg) field (`roll_angle`, which follows Blender's major Rotation Increment until typed, `snap_step()`). Remember each pipe's roll at the start (`cable_rig.restore_roll`, `get_roll`, `set_roll`, as `ZK_OT_twine_roll.execute` does) for Esc. The wheel over the sidebar or with a modifier passes through (copy Draw Chain's wheel rule in `ZK_OT_twine_chain_draw.modal`). Right-click = keep (the click modals finish on right-click RELEASE). Keep the plain execute path (angle property) for the redo panel / scripts.

## Tests
- The latest changed tests are in Claude outputs\work_r25_2026-12-09\zk_tests_for_commit\ (NOT yet in zk_tests: copy them in first, including test_twine_round_1209.py and run_changed.py). zk_tests\test_twine_p4_1202.py is to be retired.
- New test file (e.g. test_twine_scale_1209.py): field follows the active cable, X == Y after Scale Selected, Z untouched, teleport cables skipped, thickness kept through Subdivide / Sieve split / Repair / refresh_all; pipe roll mode: wheel steps, Esc restores, Enter keeps, sidebar wheel passes through. Add it to run_changed.py's TWINE list.
- Run bpy tests in the container (pip install bpy==5.3.* lz4), ZK_ADDON pointing at a copy named ziggys_kitchen; `python run_changed.py cooking_twine.py` (add cable_rig.py / sieve.py if touched).

## Shared file
The Opus task (casing rework) also edits cooking_twine.py (Use as Casing operator, plan_casing). Before running hold.py, re-read HELD.md: if cooking_twine.py's held md5 is no longer abc284ce, merge onto the newer held copy, rerun the tests, then hold.

## Finish
Hold (do not commit unless the user says commit). Overhead: no new handler, timer or key-map item; the roll modal exists only while it runs. Hand the doc changes to a Sonnet agent as the project instructions say (status.md UNRELEASED + Next, design_cooking_twine.md).
