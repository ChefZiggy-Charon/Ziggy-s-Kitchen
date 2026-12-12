# Kitchen Window — camera rule and calibration (BETA, calibration on hold)

Moved out of the project's status.md on 2026-11-16 (consolidation). Read this only when working on this tool; update it in the same session as any change to the tool.

## Camera rule (0.9.9, fits all 8 Chonkster shots within ~1%)
- Anchor = centre of bounds of every part + paragon, EXCEPT a paragon behind the ship (ignored); other parts behind still count.
- back = (lerp(28,40,s) + 18·t_len)·0.78; up = (lerp(2,10,s) + 5·t_h)·0.5; lift = lerp(2,8,s) + 4.4; target = anchor + (0,−4,lift); eye = anchor + (0, back, lift+up); FoV lerp(95,115,s) horizontal (Flight FoV option ignored).
- Screen-right seen from behind = −X.
- 0.10.9: pad_bounds(lo, hi, aim) = landed_bounds x/y but z from the parts only; used for the hangar origin, overlay, landing checks and the report (camera anchor/size still use landed_bounds). So with the paragon below the ship the hangar floor stays above the paragon (user saw this on DeathCycle, round 12 — it matches the game shot where the camera went below the station floor).
- 0.10.12 report: report_lines(state, settings) → [(level, text)] (levels title/info/ok/warn/bad) is the one source for the heads-up (draw_hud colours) and the panel (_draw_report: icons, alert for bad, wrapped at 46 chars by _wrap). New line when the paragon is below the hangar floor (aim.z < floor). Round 12: the panel report had lacked the paragon, camera and paragon-note lines.
- 0.10.12 FILL (from the held task): FILL pill left of 3PV on the D-pad + "Fill" next to 3PV in the panel (view3d.zk_kw_fill): third-person view zoomed/offset so the game screen fills the clear part of the viewport (not under toolbar/sidebar/header, 3 px margin). Zoom fac = (√2 + zoom/50)²/4; first guess frame width = region width·fac/1.25, then draw_hud measures the drawn frame and _fill_check corrects zoom/offset on a timer (≤ 6 tries, ~1.5 px). 3PV returns to normal size. Needs a real-Blender check.
- Calibration status (claude/kitchen_window_calibration.md): small ship (DeathCycle) and large ship (Imperial Cutter) analysed 2026-11-14. Rule unchanged; see that file. Waiting on Sheet rows 27–35 (in-space shots, small ship 20 m behind files, scaled-part test); the user can't take them for now.


## Calibration log

Checklist (Sheet): https://claude.ai/artifact/NUuSAuvLy6HHhdEevh5HV3. Screenshot pairs: D:\NMS_DEV\Screenshots\Game and \Blender, same file names. Ship files: C:\Users\jweav\Videos\No Man's Sky\FAFO_MkI (Chonkster 1.blend, DeathCycle.blend) and ...\1.Someday\EliteDanerous-ImperialCutter (both folders linked to Claude sessions on request).

## Chonkster — COMPLETE (31.4 w x 35.0 l x 14.9 h m; hull y -12.19..22.81, centre (0, 5.31, 7.33))
Measured from the green wing light strips in each game shot (span px; default 783):
| Shot | game ratio | model 0.9.9 |
|---|---|---|
| paragon inside (5 m fwd / back) | 1.000 | 1.000 |
| paragon 20 m behind | 0.999 | 1.000 |
| paragon 50 m behind | 1.000 | 1.000 |
| paragon 20 m ahead of the nose | 1.149 | 1.135 |
| paragon 50 m ahead of the nose | 1.524 | 1.527 |
| sphere (ordinary part) 10 m ahead | 1.037 | 1.045 |
| sphere 20 m behind | 0.681 | 0.687 |
Light-strip rows scale the same as spans in every shot: the camera height doesn't change, only its distance.
Earlier: paragon 10 m up -> view up ~1.3 m; paragon 20 m to the side -> ship ~53 px across.
Parts: 159, scale median 0.53 (0.0–4.14). Sized from parts at full size it would be 33.2 x 36.8 x 16.9 m, camera 33.1 m from the centre instead of 32.4: Chonkster can't tell the two apart.

## Rule (0.9.9) — one rule fits all Chonkster shots within ~1%
- The game's bounds = every part, plus the paragon EXCEPT behind the ship (paragon behind is ignored entirely: view and pad position unchanged). Ordinary parts behind DO count.
- Camera follows the centre of those bounds and pulls back with their length: back = (lerp(28,40,s) + 18·t_len)·0.78, t_len = clamp((L-10)/38); up = (lerp(2,10,s) + 5·t_h)·0.5; lift = lerp(2,8,s) + 4.4; target = anchor + (0, -4, lift); eye = anchor + (0, back, lift + up); FoV lerp(95,115,s).
- Fit: distance scale 0.78 (two independent estimates agree), wing lights at y ≈ 3.2, default camera ≈ 33 m from them; default eye y 36.4, z 16.4, pitch ~4.3°.

## Small ship — DeathCycle (3.7 x 6.0 x 1.9 m, 43 parts with ObjectID), 2026-11-14
Game shots are in the classic station hangar (arched roof), pad 2. Compared by overlaying the Blender "Game screen" frame on the game frame.
| Shot | Result |
|---|---|
| Default (paragon at the cockpit) | LANDED (user: this ship hovers slightly when landed; the engine glow is normal). Game camera further away and wider than the model: ship ~0.57x the model's size on screen, far end of the hangar ~0.8x (FoV ≈ 107° vs 95°); about 32 m from the ship vs the model's 23 m. |
| Paragon 20 / 50 m ahead | Camera moves forward with the bounds centre, ship at the bottom of the frame, as the model says. |
| Paragon 20 m behind | Ticked in the Sheet, but no SmallShip_20_Behind files were found. |
| Paragon 50 ahead + 50 up | View rises and looks down the hangar, as the model says. |
| Paragon 50 ahead + 50 down | Game camera drops BELOW the hangar floor (docking screen, planet and space visible under the station). The ship is NOT lifted to stand on the paragon. Fixed in 0.10.9 (pad_bounds). |

DeathCycle.blend checked (user asked whether it was built off centre to bring the camera closer):
- NOT off centre: the parts' box runs x -1.86..1.86, y -3.41..2.64, z -0.05..1.84, centre (0, -0.39, 0.90). Every part with an ObjectID is a mesh and counted; none hidden.
- Two meshes with no ObjectID ("Grouped_Objects", "Grouped_Objects.001", at x ±1.28) are skipped by Kitchen Window; they sit inside the box anyway.
- What stands out: it is built from scaled-down parts, median scale 0.10 (0.01–0.27). At full size its parts would span 13.0 x 21.9 x 11.1 m. If the game sized the ship from parts at full size, the model's camera would be 27.6 m from the centre instead of 23.1, part of the way to the ~32 m seen. Not proven: Sheet row 35 is a test for it (one B_STR_AD_N at scale 0.1 at the nose, pointing forward).
- Other readings still open: a larger minimum size for the camera than the 10 m length assumed, or the station changing the camera (Sheet rows 33–34).

## Large ship — Imperial Cutter (109.4 x 155.8 x 40.3 m, 194 parts), 2026-11-14
Game shots: pad 2, classic station. All are almost black, with a few pink lit station panels and the hangar's centre roof strip.
- Default, paragon 20 m inside forward, 20 / 50 m behind, 20 / 50 m ahead: the game frames are pixel-identical (mean difference < 0.1 / 765). The model predicts the same view for inside and behind (agrees) but 10.2 m / 25.1 m closer for 20 / 50 m ahead (disagrees).
- Paragon 20 m inside, towards the back (taken first, 17:04): different from all the others. The model predicts no change. Unexplained; possibly the camera hadn't settled, or the base changed before the next shot (.blend1 saved 17:07).
- The model's default camera (35.9 m back, 30 m above the floor) puts it among the ship's own hull panels; a workbench render from there sees only hull. The game view is dark station structure, so the game camera is somewhere else, probably pressed against or inside station geometry.
- Reading: past the camera's max ship size (48 m) the game camera seems pinned (by the station, or by a cap on the anchor as well as the distance), so nothing the paragon does moves it. Not enough to change the rule.

## Still needed (Sheet rows 27–35)
- Large ship in space (stopped, exit and re-enter the cockpit so no engines fire): default, paragon 20 m inside toward the back, 20 / 50 m ahead, 50 m behind.
- Small ship 20 m behind: the files (or a re-shoot).
- Small ship in space, default: does the station change the camera?
- Chonkster in space, default: ties the in-space shots to the calibrated in-station ones.
- Small ship scaled-part test (row 35): does the game size ships from parts at full size?

## 0.11.7 (released 2026-11-18; task "Kitchen Window changes 2026-11-18")
- Stations: settings.station (ROUND / SQUARE / TRI, default ROUND) and settings.exterior (NONE / DISK / EX / OCT / SIMPLE / TET / TRI). open_window → bring_in_station(): interior via import_part(INTERIOR, kind), exterior via import_part(EXTERIOR, kind) at the SAME origin (Charon Forge files share the station origin; exteriors span ~-680..2400 m in Y round the hangar). state: hangar, exterior, station, exterior_kind, hangar_origin; _move_hangar moves both; _on_station_changed swaps either one in place while the window is open; close removes both. The hangar choice also works without Charon Forge (checks only; report says "(checks only: not brought in)").
- Measured on Charon Forge 0.2.1's interiors (2026-11-18, bpy ray casts, scripts in the task only): floor, pads, side walls (60 m), launch-tube edge and back of station are identical in all three; only the runway roof differs. Along the centre line there is a narrow light slot (79.4 m ROUND/SQUARE, 98.6 m TRI) — the old HANGAR_ROOF 77.4 was that slot. Real clear heights (lowest over all four pads) at |x| from the centre line are in ROOF_PROFILES: ROUND 59 m at the middle → 46 at 35 m → 18 at 47.5; SQUARE flat 47.7 to 35 m → 36.7 at 47.5; TRI 87 at the middle falling ~1.6 m per m → 17 at 47.5; all three 15 m ledge from 50 m to the wall. landing(..., kind) checks the ship box height against roof_at(kind, half width) (conservative: a narrow tall fin on a wide ship is judged at the full width). ROUND roof warnings now trigger lower than in 0.11.6 (≈58 m instead of 77.4 m).
- Outlying parts: the report line says "... (N listed under Outlying Parts in the panel)"; the names are no longer report lines. Panel: collapsed layout.panel ZK_kw_outliers "Outlying Parts (N)" (only when outliers_shown: they shift the hull), one toggle button per part (view3d.zk_kw_select_outlier: click = select only it, Shift/Ctrl+click = toggle; name "" = all), Select All, Frame (view3d.zk_kw_frame_outliers: view_selected; 3PV returns). Selected outliers get an orange line from the hull centre + "name  d m" label, drawn even with Pad Outline off. Hidden parts are counted and reported, not selected.
- Player's camera settings (game_camera / game_camera_soon, re-checked every 2 s, cached by mtimes): source = The Pass target (target_files) else the Base Builder pin (scene.nms_save_data pinned_base_save_1/2). Save top (CommonStateData "<h0"): UsesThirdPersonShipCam "Wh<", ...CharacterCam "kPF", ...VehicleCam "wb:". accountdata.hg (Steam: plain JSON + \0, also handles lz4 blocks) UserSettingsData "B89": CamerShakeStrength "rfa", HeadBob "mTk", MotionBlurAmount "53F". PC Flight/On-foot FoV is NOT in the save: read from <Steam library>/steamapps/common/No Man's Sky/Binaries/SETTINGS/TKGRAPHICSSETTINGS.MXML (Property names containing FoV + Ship/Flight or Foot; libraries from libraryfolders.vdf; ZK_STEAM_ROOT env for tests) — the real file has not been seen yet. Report lines: "Your settings (<source>): ship camera third/first person, camera shake N, motion blur N", "Your Flight FoV X (... the model keeps 95)" or "Flight FoV isn't in the save ...", warn when the save flies in first person. Read only; the model is not changed (calibration: FoV 95 whatever the Flight FoV). Keys from MBINCompiler mapping.json 7.14.0.1. The user's newest save (slot 1, 2026-11-18) has Wh< false.
- D-pad: COMMIT pill (label "COMMIT VIEW") centred along the bottom; dpad.DPad grows by COMMIT_ROW (30) when 'COMMIT' is labelled (lift/height properties). Press highlights, RELEASE over the pill runs view3d.zk_kw_close(commit=True) (undoable); releasing elsewhere cancels. Check image: Claude outputs\_to_delete\work_kw_stations_2026-11-18 (not kept).
- Tests: zk_tests/test_kitchen_window_1118.py (12; fake station_library, blf/gpu not needed; lz4 for the compressed-save case).
- Needs a real-Blender check: real Charon Forge import of SQUARE/TRI + an exterior (load time ~25 MB each), the Outlying Parts toggles, Commit View on the pad, the FoV file path on the user's PC.

## 0.12.2 (released 2026-11-30; built 2026-11-29)
The panel (window closed) worked out "Ship: N parts, w x l x h m" and the paragon on every sidebar redraw with ship_parts + ship_bounds (a Python walk of 8 box corners per part: tens of ms on a 2100-part ship, on every redraw and every frame of the panel slide). ship_summary(scene): one numpy pass (foreach_get matrix_world / bound_box over scene.objects, ObjectID mask, paragon found in the same loop), at most every SUMMARY_EVERY 0.5 s with a one-shot redraw so the line catches up. ship_parts / ship_bounds stay for opening the window. The slow draw was what left a gap under the Kitchen Window when Solo Mode switched to it (design_framework.md). Test zk_tests/test_round2_1129.py.

## User requirements moved verbatim from status.md General rules (2026-12-11)
- Corvettes do NOT dock in a freighter's hangar: they use a floating, glowing docking point above the freighter, one per side, usually near the bridge (user, 2026-11-18). The freighter reference is only a flat AVERAGE surface below that point (the hull top, nothing below deck, no hull detail).
