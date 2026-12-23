# Ziggy's Kitchen

A Blender add-on with diagnostic, repair and building
tools for No Man's Sky bases and corvettes. It sits beside the other No Man's Sky Blender
add-ons: parts are read by their `ObjectID` (or `nms_id`) and `matrix_world` only.

The manifest declares Blender 4.2.0 as the minimum; development and release notes use Blender 5.3 as the main validation environment. Compatibility across every Blender version from the declared minimum has not been independently certified.

Current version: **0.12.28 public beta**. Release zips are on the Releases page, not in the repo.

Tools: The Pass, Model Monkey, Cooking Twine, Sous Chefs, Sieve, Balance Scale, Z-Referee,
The Cleaver, Chopping Board, Piping Bag, The Broom, Kitchen Window and Fondant. See `docs/` and
`CHANGELOG.md`.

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

Ziggy's Kitchen is licensed under GNU GPL-3.0-or-later, as declared by the Blender extension manifest and matching the companion Blender extension manifests. See the [full license text](https://www.gnu.org/licenses/gpl-3.0.html).
