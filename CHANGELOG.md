# v1.2 — Stable release

**Minecraft exporter 0.8.7 / Blender add-on 1.11.3**

Promotes the verified v1.1.0-rc3 components after production-user acceptance.
The mod and add-on binaries are byte-for-byte identical to the candidate.

- One-button Flashback export with explicit start/end ticks and baseline validation.
- Exact source archive (minimum 16 chunks), coarse preview tiers and editable region restoration.
- Surface or Full/caves capture, shared player-foot origin, block changes and held-item fixes.
- Skin hot swapping, texture-pack workflows, horizon styling and improved Blender controls.
- Separate optimized render copies, optional experimental exact polygon reduction, and the revised Pocket 2012 look.
- EEVEE remains unchanged. For faster rendering, consider 32 samples and 0.5 shadow resolution scale; compare your own frames.
- Automated GitHub builds, integrity-checked installer bundle, and English documentation.

See [native validation](docs/V1.1-VALIDATION.md), [geometry limits](docs/GREEDY_TERRAIN.md) and [Pocket 2012](docs/POCKET_2012.md). Deep caves, ocean fixtures, 64/128-chunk production captures and arbitrary resource packs are not universally validated. Camera FX is a separate project and is not included.

## Development history

## v1.1.0-rc3

- Pocket 2012: optional reversible classic face shading, cooler sky and short distance haze, original captured water, no modern grain or ripples. See docs/POCKET_2012.md.
- Minecraft producer 0.8.7 unchanged; Blender add-on 1.11.3. Visual approximation using existing textures, not historical assets.

## v1.1.0-rc2 (development candidate)
- Experimental actual geometry reduction on a second, separate render copy for compatible horizontal grass/bedrock with recorded texture orientation.
- Preserves the original editable scene and first optimized copy. Dynamic or protected columns are excluded.
- Minecraft producer 0.8.7 unchanged; Blender add-on 1.11.2. No guaranteed render speed improvement.

## Integrated v1.1 development stage
- Reject Flashback 0.39.10 PNG Sequence settings before the upstream initialization failure. Existing supported video containers are unchanged.
- Add optional player selection for the shared frame-zero origin.
- Add native MCBlend Render Optimization for a separate EEVEE render copy with compatible static terrain batches, complete source guards and conservative optional camera-path visibility.
- Component versions: producer 0.8.7, Blender add-on 1.11.1. Native Surface and Full/caves capture, integrated Blender import, animation and EEVEE render-copy verification: see docs/V1.1-VALIDATION.md for the exact test scope and remaining limits.

## Horizon (next development stage)
- Add non-destructive adjustable atmosphere and water horizon styling with captured-edge validation and material/resource-pack inheritance.
- Synthetic native Blender tests passed; actual captured ocean runtime remains pending.

## RC8 (development candidate)
- Independent exact archive and coarse preview geometry; reversible per-region source/preview selection without discarding edits.
- Explicit total/exact radius controls, source storage budget, protected changing columns, and guarded incomplete capture detection.
- Native Blender 5.3.1 controlled and recorded village restoration QA passed. New producer live replay capture is pending.

## RC7 (development candidate)
- Add conservative Surface and Full/caves capture modes, with explicit vertical coverage and guarded early abort when a selected replay crosses omitted geometry.
- Native Fabric compile and mocked planner/export controls passed. Live Flashback replay testing with the new producer is pending.

## RC6 (development candidate)
- Add source-backed region streaming without lossy geometry replacement, preserving resource packs and dynamic sections.
- Anchor the Blender origin to recorded first-frame player feet, with explicit fallback and shared camera/take transforms.
- Native Blender 5.3.1 synthetic and existing captured replay QA passed; new live producer capture and full v1.1 feature validation remain pending.

## v1.0.1 RC5 (source candidate)
- Wide exports guarantee loaded full geometry radius >= 16 at full dimension height, with explicit missing/limit report and no silent detail fallback.
- Budgeted paused source fingerprints and bounded frame-zero reconciliation; queue backpressure.
- Native Flashback export controls placed after Video Options, larger full-detail slider, hook diagnostics.

## v1.0.1 RC4 (source candidate)
- Native Flashback menu/Export to Blender action; paired capture validates RC3 baseline before clipboard.
- Installer validates package add-on version and reports native Blender diagnostics.

# v1.0.1 RC3 (development)

Reconcile full captured terrain baseline at the first output frame (detail + LOD), and warn about unvalidated old snapshots. Retain RC2 sidebar/skin swap and 0.8.1 held-model dispatch fix.

# v1.0.1 RC2 (local)

Correct player and mob world anchors, padded atlas origins, long uniform texture animations and terrain coverage reporting. See [migration notes](docs/RESCUE.md).

# Changelog

## v1.0 — First public release

**Minecraft exporter 0.8.0 / Blender add-on 1.9.0**

- Added synchronized terrain, camera, entity, item, block and particle capture.
- Added exact run-length compression of repeated model poses.
- Added model-backed block entities, moving block geometry, editable sign text, and animated glint approximation.
- Added sampled distant LOD changes and explicit coverage accounting for wide scenes.
- Added camera-facing particle retargeting and captured environment attributes with optional reference lights.
- Added resource-pack swapping for terrain and direct model/particle textures, variable-duration animated textures, reversible changes, and offline-packed assets.
- Added five look presets and detailed control of lighting, haze, camera effects, water and materials.
- Added a Windows installer, English documentation, and source build/validation tools.

The verified target is Minecraft 1.21.11 / Flashback 0.39.10 / Blender 5.3.1. See docs/VALIDATION.md for actual test results and limitations.
