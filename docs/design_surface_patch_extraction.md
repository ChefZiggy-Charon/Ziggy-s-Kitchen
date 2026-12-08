# Surface Patch Extraction — planning brief

Status: planning only. This document proposes a reusable face-bearing surface extraction capability that can serve Fondont and a standalone Blender tool. It does not authorize implementation or select the final integration path.

## Purpose

Fondont needs a target with surface area. Piping Bag extracts edge paths into independent curves; those paths are useful for curve-driven tools, but they do not describe a coverable surface. Surface Patch Extraction should produce a bounded, face-bearing patch from an existing mesh while preserving enough spatial and source information for coverage placement.

The extraction engine should be reusable independently of its user interface. Fondont should be able to request a patch and consume its geometry through a stable result contract. A standalone tool should let users extract and inspect patches without requiring Fondont.

## Existing implementation precedent

`ziggys_kitchen/mesh_curves.py` is the Piping Bag implementation. It places its geometry layer before the UI layer and explicitly documents `MeshEdges`, picking, and `paths_from_edges` as reusable. It welds coincident positions for analysis because NMS meshes split vertices at hard edges; the mesh itself remains untouched. It also has explicit heavy-work thresholds and confirmation dialogs for expensive operations, preview caches, and a cancelable picking state.

Useful patterns to carry forward:

- Keep extraction analysis independent of Blender operators and panels.
- Work on derived data and leave the source mesh untouched.
- Make the user selection/refinement workflow explicit; Piping Bag uses candidate picking followed by optional Edit Mode refinement, and extraction in Edit Mode respects the current selection.
- Cache only derived data with clear invalidation, and keep preview cleanup/cancel behavior predictable.
- Estimate work and warn before expensive scans.

Do not reuse Piping Bag's edge-chain representation as the patch result. A patch needs faces, boundary information, coordinate space, and a defined relationship to its source object. Its weld strategy also needs face-aware safeguards: merging coincident positions is useful for topology analysis but must not silently merge distinct nearby sheets or alter the geometry delivered to consumers.

## Proposed scope

First release should extract one face-bearing region from one mesh object at a time. The result is an analyzed patch with a well-defined boundary, not a new editable NMS part. Multi-object patch fusion, automatic semantic segmentation, remeshing, hole filling, and destructive source editing are out of scope.

The patch should be suitable for Fondont sampling and preview. It should preserve the source's world-space placement and report local/world transforms rather than forcing consumers to infer them. Extraction should not promise that every patch is a single flat or manifold region; it should report relevant conditions so Fondont can decide whether to proceed.

## User intent / selection contract: open design decision

The interaction model needs to be selected before implementation. Plausible inputs include:

1. **Explicit face selection:** extract selected faces, honoring Object/Edit Mode selection. Predictable and easy to integrate, but users must select the region themselves.
2. **Boundary-guided region:** user marks or picks boundary edges, then the engine finds enclosed faces. More convenient for large regions, but needs clear behavior for open, branching, nested, or non-manifold boundaries.
3. **Seeded region growth:** user picks a face and the engine grows across faces according to a chosen stop rule (for example, marked edges, angle threshold, or connected component). Flexible, but the stop rule can surprise users and requires additional controls.

The engine should permit more than one input strategy behind a common extraction request/result contract. The initial UI may expose only one strategy, but that should not bake UI-specific selection state into the core. The product owner should choose the first-release interaction after reviewing this brief.

## Engine design

### Responsibilities

The engine should:

- Read evaluated or original mesh data according to an explicit option; do not silently mix evaluated topology with original face indices.
- Normalize the requested face set into stable patch indices and identify boundary edges, connected components, loose/degenerate faces, and non-manifold conditions.
- Preserve original face/vertex correspondence where possible, plus object identity and transform metadata.
- Provide triangulated sample geometry or an equivalent consumer-ready surface representation without mutating the input mesh.
- Return diagnostics and estimates before expensive preview or placement work.
- Support cancellation/progress checkpoints for large meshes.

### Suggested data contract

`ExtractionRequest` should contain a source mesh reference or immutable mesh snapshot, coordinate-space policy, selection/region strategy and its parameters, triangulation policy, and a cancellation/progress callback. Keep Blender context, operators, and UI property groups outside this request.

`SurfacePatch` should contain:

- vertices and triangles in a documented coordinate space;
- source vertex/face mappings where meaningful;
- boundary loops/chains, with open/closed and manifold status;
- connected-component identifiers;
- per-triangle normals and area or a documented way to derive them;
- source object identity and transform snapshot;
- diagnostics (empty result, degenerate faces, boundary ambiguity, non-manifold edges, disconnected islands, approximate/welded topology warnings).

`ExtractionReport` should include input counts, selected/extracted counts, component count, surface area, boundary count/length, estimated processing work, and warnings. The exact Python types can follow project conventions; these are semantic requirements, not prescribed class names.

### Topology and geometric policy

The engine must distinguish geometric coincidence from topological identity. If a welding tolerance is offered to identify seams, it should be an analysis-only option, bounded and visible, and must not collapse separate nearby surfaces. Original Blender topology should remain available in the result mappings. Boundary reconstruction should handle boundaries shared by one face, marked cuts, and user-selected edges distinctly.

Triangulation must be deterministic for a given source and settings so Fondont previews do not jitter. Preserve n-gon provenance. Avoid relying on arbitrary vertex ordering for tangent direction; stable frames belong to Fondont's placement layer unless extraction explicitly supplies a deterministic local frame.

## Integration options

### Fondont integration

Fondont would call the extraction engine as a target-preparation stage. Its adapter would translate the selected target/patch into `ExtractionRequest`, show diagnostics and warnings, and pass `SurfacePatch` to coverage sampling. Fondont remains responsible for source footprint, candidate placement, curvature fit, orientation, gap/overhang reporting, and NMS-compatible output.

This path favors a focused workflow and direct patch-to-coverage handoff. It also means extraction controls and debugging affordances may be less useful outside Fondont.

### Standalone tool

A separate Blender tool would expose patch selection, preview, extraction/reporting, and a non-destructive result representation. It could save the patch as a separate mesh object or provide a reusable selection/metadata artifact. A thin Fondont adapter could then consume the same core result. The standalone output format must preserve source mappings and transforms if it is expected to round-trip into Fondont; a plain duplicate mesh alone may lose that provenance.

This path makes extraction independently discoverable and reusable by future tools, with additional UI, lifecycle, naming, and output-format decisions.

### Shared core requirement

Regardless of which UI ships first, both paths should use the same geometry engine and diagnostics. Do not implement extraction twice or make Fondont depend on a standalone operator invocation. The final choice between shipping Fondont-only controls first and a standalone tool is intentionally left to the owner.

## Workflow and safety

Proposed high-level sequence:

1. Choose a target mesh and extraction intent.
2. Analyze the requested region and report components, area, boundaries, and warnings.
3. Preview the patch boundary and included faces; allow cancel without changing the source.
4. Confirm extraction or pass the preview result to Fondont coverage preview.
5. Commit only when the user explicitly creates a standalone patch object or Fondont placements.

Cache snapshots only while source geometry, transforms, selection, and extraction settings match. Avoid persistent handlers or whole-scene scans while the tool is closed. Clear preview draw handlers and temporary geometry on cancel, file load, unregister, or source invalidation. For large meshes, estimate work before extraction and use confirmation thresholds modeled on Piping Bag's heavy-work guard, with thresholds based on actual face/edge work rather than copied constants.

## Fondont handoff considerations

The patch contract should make it possible to:

- sample by surface area rather than vertex density;
- build consistent local neighborhoods and normals;
- identify separate islands and boundaries;
- reject or warn about high curvature, thin regions, self-overlap, and non-manifold geometry;
- report residual uncovered area back in the same coordinate system.

Patch extraction should not own coverage tolerances, candidate placement spacing, source-axis correction, overlap cleanup, or output serialization. Those remain Fondont responsibilities as described in `design_fondont.md`.

## Failure behavior

Return actionable diagnostics for empty selections, edge-only inputs, invalid/deleted source objects, unsupported topology, ambiguous boundary loops, degenerate or zero-area faces, and cancellation. Do not silently substitute the whole mesh when a requested selection is empty. Where a patch contains disconnected islands, preserve them as separate components and let the caller decide whether to process all, choose one, or refuse.

## Staged plan

1. Decide the first-release extraction interaction and whether the first UI is Fondont-integrated, standalone, or both.
2. Specify the result contract, coordinate space, original/evaluated mesh policy, and selection mapping semantics.
3. Prototype the geometry core against selected-face and boundary cases, including hard-edge split vertices, disconnected islands, n-gons, non-manifold edges, and nearby coincident sheets.
4. Validate preview/cancel/cache invalidation and workload safeguards in Blender.
5. Add the chosen adapter(s); verify Fondont receives stable face-bearing patches and can report area/boundary diagnostics.
6. Decide separately whether standalone extraction commits a mesh object, metadata-bearing asset, or both.

## Decisions for review

- Which extraction intent should be the first-release default: selected faces, boundary-guided, or seeded growth?
- Should target geometry come from the original mesh or evaluated mesh, and how should source-face mappings behave with modifiers?
- Should outputs remain virtual/in-memory for Fondont, be committed as a separate mesh object, or support both through adapters?
- Should a standalone tool ship in the same add-on or remain a later option?
- What conditions should block Fondont use versus produce warnings?

## References

- `ziggys_kitchen/mesh_curves.py` — Piping Bag implementation and reusable geometry/UI separation.
- `zk_docs/design_piping_bag.md` — Piping Bag design notes.
- `zk_docs/design_fondont.md` — Fondont coverage proposal and stated need for a face-bearing target.
- `D:\NMS_DEV\Fondont_mockup.svg` — Fondont interface sketch.
