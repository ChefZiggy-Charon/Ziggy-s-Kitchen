# Sous Chef figures: how sous_chefs_figures.npz is made (dev only, 2026-12-01)

The add-on ships the finished file `ziggys_kitchen/sous_chefs_figures.npz` (14 figures, about 7,200 triangles
each, 28 arrays "<RACE>_<POSE>_v" / "_f"). Users never extract anything. These scripts rebuild it when the game
changes or the part lists change. They are NOT part of the add-on.

Needs: HGPAKtool (`pip install hgpaktool`), MBINCompiler (github.com/monkeyman192/MBINCompiler, a .NET build
matching the game version), numpy; the decimation step needs Blender's bpy (container: `pip install bpy==5.3.*`).

1. Unpack with hgpaktool: NMSARC.MeshCommon.pak (models/common/player/playercharacter/playercharacter.scene.mbin,
   .geometry.mbin, .geometry.data.mbin.pc) and NMSARC.AnimMBIN.pak (anims/interaction/cockpit/cockpit_sit_loop.anim.mbin,
   cockpit_sit_loop_gek.anim.mbin, anims/idles/0h_idle_weight_shift_heads.anim.mbin).
2. Convert the .scene, .geometry and .anim .mbin files to MXML with MBINCompiler (`convert -y -q -d <out> <file>`).
3. dec.py (set `base` to the folder that holds raw/ and mxml/): decodes the geometry stream (half4 positions, UBYTE4
   joint indices, half4 weights), the skeleton (Euler order Y X Z; InvBindMatrix is stored transposed) and the
   animation frame 0 (index below the frame's own count = per-frame data, else still data), skins every mesh.
   Bind-pose skinning reproduces the stored vertices to 0.7 mm.
4. sets.py: the default parts of each race (chosen by eye against Base Builder Extended's reference figures).
5. buildfig.py (bpy): per part Decimate to the share of 7,200 triangles (min 40), weld 1 mm (2 mm for the Armoured
   Anomaly), join, scale uniformly to the measured height (Gek about 0.75-0.82 and Vy'keen about 1.13-1.15: the game's
   appearance morphs, not applied here), feet on z = 0, game horizontal origin kept. Writes figures.npz.

Known limits: appearance morphs are not applied (width and depth follow the game's own pose); Base Builder's extras
(the floating item, straps, jetpack) are not included; the Autophage's cloak and the Armoured Anomaly's spikes are rough.

## Textures (2026-12-01, held after 0.12.8)
6. Unpack the materials: NMSARC.MetadataEtc.pak, filter `models/common/player/playercharacter/playercharacter/*.material.mbin`; convert with MBINCompiler. part_mats.json (part -> material) comes from the scene's MATERIAL attribute.
7. Unpack the textures each material names (gDiffuseMap, gNormalMap) from NMSARC.TexPlayer / TexRobots / TexPlanetNPCS (use exact filters: a whole-folder filter on TexPlayer writes ~7 GB). Unpack outside D:\NMS_DEV when you can.
8. textures.py <dds root> part_mats.json <material mxml dir> <out>: WebP color + normal (normal Z rebuilt, green flipped where the map tests as DirectX), textures.json.
9. dec.read_mesh gives each part's UVs (all_uv.npz); buildfig2.py (bpy) writes figures.npz with UVs, slots and texture keys. Zip the .webp files (stored, no folders) as sous_chefs_textures.pack.

## Pilot extras and head pictures (2026-12-01, held after 0.12.11)
10. pilot_extras_a.py <out> (device, numpy + PIL): the backpack / extra parts per race (EXTRAS), posed (all_seat.npz), faces and UVs (dec.read_mesh), textures from the raw material .mbin strings + the 0.12.9 DDS extraction -> <out>/pilot_raw.npz, pilot_raw.json, tex/*.webp. A small script wrote <out>/fit.json (per race: height fit s, raw_ymin) from all_seat.npz and the shipped figures npz.
11. pilot_extras_b.py -- <out> <dst.npz> (bpy): decimate, place in each seated figure's frame, pack with the textures -> ziggys_kitchen/sous_chefs_pilot_extras.npz.
12. build_head_pictures.py -- <add-on folder> (bpy): sous_chefs_heads.npz (128 px head pictures for the pilot card). Rebuild after any figure or texture change.


## Backpacks on every figure (2026-12-01, 0.12.12)
10 (changed). pilot_extras_a.py now also writes fit.json for both poses and the raw standing positions; the Autophage textures come from NMSARC.TexRobots.pak (`hgpaktool -U -f "*ROBOTGREEBLEPOM*" -f "*CLOTHTILEABLEPADDING*" -O <out> <PCBANKS>\NMSARC.TexRobots.pak`, copy the .dds into rawtex\textures\common\robots).
11 (changed). pilot_extras_b.py writes `<RACE>_SEATED_*` and `<RACE>_STANDING_*`; the add-on joins them into the figures itself (sous_chefs.build_data_mesh). Then rebuild build_picker_pictures.py, build_head_pictures.py and build_asset_file.py (their source stamps include the extras file md5).
