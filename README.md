# Ziggy's Kitchen

A Blender add-on (Blender 4.2+, built and tested on 5.3) with diagnostic, repair and building
tools for No Man's Sky bases and corvettes. It sits beside the other No Man's Sky Blender
add-ons: parts are read by their `ObjectID` (or `nms_id`) and `matrix_world` only.

Current version: **0.12.20 public beta**. Release zips are on the Releases page, not in the repo.

Tools: The Pass, Model Monkey, Sieve, Balance Scale, Z-Referee, The Cleaver, Chopping Board,
Piping Bag, The Broom, Kitchen Window. See `docs/` and `CHANGELOG.md`.

## Install

Download `ziggys_kitchen-<version>.zip` from Releases (do not unzip), then in Blender:
Edit > Preferences > Get Extensions > arrow menu > Install from Disk.

## Layout

| Folder | What |
|---|---|
| `ziggys_kitchen/` | add-on source, `parts_table.json`, Sieve data files |
| `zk_tools/` | `hold.py`, `release.py`, `shiplib.py`, `sync_repo.py`, `releases/*.txt` |
| `zk_tests/` | test suite (`python zk_tests/run_all.py`; Blender tests need `pip install bpy==5.3.*` and skip without it) |
| `docs/` | design notes per tool, release and testing notes |

Tests that need third-party or large material (model packs, floor meshes) skip when it is missing.

## License

Not chosen yet. (The extension manifest declares GPL-3.0-or-later; a `LICENSE` file is to be added.)
