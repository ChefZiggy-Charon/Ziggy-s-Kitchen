# Fondont ? proposed tool plan

Status: concept and interface mockup only; no code has been built.

## Purpose

Fondont covers a selected mesh surface with the fewest practical copies of one selected NMS part or one combined NMS group made by Base Builder (BB) or BBE. The result should look smooth and continuous at ordinary viewing distance, with a clear preview of remaining gaps and boundary compromises.

The aim is not to place an object at every existing vertex or face center. Those points reflect how the target mesh was authored, so their density may be uneven and their count may be excessive. Fondont should derive placement density from the source part's footprint instead.

## Inputs and first-release scope

- Target: one existing mesh surface or one extracted surface patch.
- Source: one NMS part, or one BB/BBE combined group. A regular multi-object selection as the source is out of scope.
- Coverage target: a single surface at a time. A mesh with faces is required for area coverage. Piping Bag provides a useful edge-picking precedent, but its edge-only extraction has no surface area to cover; Fondont will need a face-bearing target or a separate surface-patch extraction step for coverage.
- Output: individually editable NMS objects/groups, organized together for convenient collection-wide selection. Preserve the part identity or combined-group data through BB/BBE-compatible duplication/serialization; a Blender collection alone is not an NMS group.
- Exclude from the first pass: multiple source types, arbitrary source selections, vertex/face-center scatter, per-anchor clusters, and random variation.

## Coverage approach

1. **Measure the source footprint.** Use the visible/source geometry and its local axes to estimate the area it covers when laid against a surface. For combined groups, account for the full group footprint, not only its root object bounds. Establish which source axis is the outward direction and which axes span the surface.
2. **Sample independently of topology.** Generate candidate anchors across the target at spacing derived from the footprint. Sampling should not inherit dense/irregular vertex spacing. Keep the candidate set bounded and use spatial indexing so candidate evaluation does not become a full comparison against every existing part.
3. **Orient to the surface.** At each anchor, align the chosen source outward axis with the local surface normal. Preserve a consistent tangent direction between neighbors so parts do not spin unpredictably. Let the user set a shared rotation offset around the normal. Avoid random tilt in the initial version.
4. **Greedily cover the largest uncovered region.** Evaluate candidate placements in the target's local surface neighborhood, favoring the placement that covers the most uncovered area. Mark that footprint as covered and repeat. Allow a small configurable overlap to avoid hairline gaps.
5. **Clean up and report.** Remove placements that became redundant after neighbors were added. Revisit boundary candidates to reduce uncovered slivers and excessive overhang. Report estimated/final part count, covered area, and residual uncovered areas. Do not promise mathematically exact minimum coverage for arbitrary 3D meshes; the practical goal is a low part count with a visually smooth result.

The core representation can be a triangulated target surface plus spatial samples and local tangent frames. Footprint checks should be performed in the surface's local 2D neighborhood, with curvature and normal deviation limits preventing a large flat part from being forced across a sharp fold. Highly curved, thin, disconnected, or self-overlapping surfaces may need warnings or separate coverage regions.

## User workflow

1. Select or pick a target mesh; if using a patch, select/extract the face-bearing surface to cover.
2. Choose one NMS part or BB/BBE combined group as the source.
3. Set source-facing axis and rotation offset if the source's own orientation is not the expected one.
4. Set the coverage tradeoff: fewer parts with tolerated gaps/overhang, or tighter coverage with more parts. Start with a practical default that slightly overlaps neighbors.
5. Preview the layout and residual uncovered areas before creating objects. Show a part-count estimate and ask before unusually large outputs.
6. Place the parts into a named Fondont collection and leave the individual placements selectable and transformable.

The initial settings should be deliberately small: source-axis/orientation correction, coverage tolerance/overlap, and preview/commit. Size and rotation variation can be considered later; if added, the base value applies to every placement and the variation is a seeded per-copy deviation. Rotation variation should initially mean spin around the surface normal only.

## Editing and regeneration

This is a key behavior to settle before implementing a persistent controller. BB/BBE Duplicate Along Curves keeps a control curve with linked followers, records whether its source is a part or combined group, and offers child selection/unlink behavior. Fondont can borrow the single-source identity and organized-output pattern, but should not make the placed parts unselectable: independent post-placement adjustment is a core requirement.

Open choice: after manual edits, what does Preview/Update do? Candidate policy: the first release creates a committed collection with no live regeneration. Re-running coverage creates a new result (or asks to replace the previous unedited result) rather than silently overwriting edited instances. A later controller can support explicit unlink/detach for edited items.

## Efficiency and safeguards

- Estimate candidate and output counts before commit; cap or confirm unusually large placements.
- Avoid one persistent dependency-graph handler or whole-scene scan when the tool is closed. Recompute only when the target/source/settings change or the user explicitly previews.
- Cache source footprint and target sampling for repeated setting adjustments; invalidate only when relevant mesh geometry or transforms change.
- Keep preview geometry lightweight and separate from committed NMS objects.
- Make cancel/undo behavior predictable; cancellation must remove the preview and leave the target/source untouched.

## Decisions to resolve before the build

- How to choose a stable tangent direction on curved surfaces and across seams.
- How much overlap/gap tolerance is exposed to the user and what the default should be.
- How boundaries are treated: allow controlled overhang, trim/scale edge parts, or accept visible uncovered slivers.
- Which source axis points out of the target and how BB/BBE combined-group transforms affect it.
- How to detect sharp folds, non-manifold/disconnected areas, and regions where source dimensions exceed curvature limits.
- Whether a later update preserves manually adjusted parts, and how modified placements detach from control.
- Whether face-region extraction belongs in Fondont or the target must be prepared with Blender selection tools.

## Build stages

1. Validate the coverage method on regular panels/tiles over flat and gently curved meshes. Compare part count, uncovered area, overhang, and runtime against a simple grid baseline.
2. Add target/source picking, source-axis controls, candidate-count preview, and residual-area visualization.
3. Generate valid individual NMS objects/groups, maintain BB/BBE identity, organize output, and verify selection/editability.
4. Test edge cases: irregular topology, boundaries, sharp curvature, disconnected patches, repeated points, source groups with unusual origins, cancellation, undo, and large candidate counts.
5. Add face-patch extraction or advanced variation only after the core coverage and output-editing behavior is reliable.

## Reference

Interface sketch: `D:\NMS_DEV\Fondont_mockup.svg`.
