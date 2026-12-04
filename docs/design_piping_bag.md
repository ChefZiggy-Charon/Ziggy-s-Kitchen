# Piping Bag — design (0.10.4)

Moved out of the project's status.md on 2026-11-16 (consolidation). Read this only when working on this tool; update it in the same session as any change to the tool.

- show_preview toggled by view3d.zk_curves_preview. Drawn pink (POLYLINE) from _draw_pick's handler, ONLY while picking and ONLY the chosen lines (preview_sources key ("pick", version, shape)). User rule: never highlight un-picked segments; nothing shows with All Edges and nothing picked.
- curve_samples() reproduces build_curve: Bezier exact (2.5614 formula), NURBS by de Boor (≤ 1.2 cm). Shape settings have update=_redraw.
- Heavy warning: workload() edges > HEAVY_EDGES_ALL 20,000 (All Edges) / HEAVY_EDGES 150,000 → Pick Segments and Extract All ask first (invoke_props_dialog "Pick Anyway"/"Extract Anyway"); red "Heavy" line under the mode dropdown.
