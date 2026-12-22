# Historical v1.0 verification and supported scope

For current candidate tests see [v1.0.1 QA](RESCUE.md).

The release was validated using actual local Minecraft 1.21.11 / Fabric / Flashback 0.39.10 recordings and the installed Steam build of Blender 5.3.1, not only synthetic data.

## Integrated replay

- 158 committed Flashback frames at 30 FPS.
- 150 captured model parts; 18,193 frame-sampled poses compressed into 6,910 exact pose rows.
- Seven vanilla mob families: chicken, cow, pig, sheep, spider, villager and zombie. One actual player model; original local skin and per-part poses.
- Nine model-backed block entities; chest motion, signs and moving piston geometry. Three captured sign lines, ten moving-block parts and four enchanted-item parts.
- 10,036 recorded particle samples, including 7,317 offscreen samples, with 1,477 tracks and ten original sprites. No partial flag or budget exhaustion in the integrated fixture.
- 158 sampled environment frames; actual sun/moon angles and camera-environment color values.
- 12 terrain geometry variants.
- A separate 128-chunk request captured all 1,024 actually loaded columns out of 66,049 requested, with 83,663 quads and three distant LOD variants.
- The final native Blender import completed, direct resource-pack texture replacement/restoration worked, and a packed editable scene rendered and saved.

A separate visual check of the final sheep and pig models confirmed the correct wool layer, face and legs. The public release omits captured game assets and test worlds.

## Regression coverage

12 of 12 installed add-on regression scenarios passed: scene import, UI/takes, entity tracks, block states, texture packs, replay camera QA, clipboard import, direct model resource packs and offline restoration, variable animation metadata, particle fixture, special renderer fixture, and native large-world LOD.

The Java mod built successfully. The Windows installation script was validated against an isolated Minecraft profile and Blender resource directory. The English UI localization changes labels only; a native import/look smoke test verifies the localized ZIP.

## Known boundaries

- Unrecorded or unloaded chunks cannot be recovered. The 128-chunk request is a maximum requested radius, not a promise of complete terrain.
- Distant LOD is a sampled surface, not full-detail underground geometry at every distance.
- Chunky can pre-generate world data, but v1.0 does not read unloaded saved chunks or reconstruct terrain omitted from a replay.
- Separate EEVEE visual QA rendered an actual natural 64-chunk-radius terrain scene and a captured player model on the detailed spawn terrain in Blender 5.3.1. The test used a standalone surface-LOD capture for distant columns and is not evidence that the released exporter can recover unloaded columns.
- Some custom GPU renderers, arbitrary modded shaders, render passes, non-quad particle groups, and animated atlas sprites may be partial or unsupported.
- Enchantment glint and physical reference-light energy are editable approximations; they do not reproduce the original Minecraft shader pipeline pixel for pixel.
- Supported skin and texture assets are copied only when already local/loaded. This bridge does not fetch private player data.
- The animated texture sequence starts at Blender timeline frame one; exact original Minecraft animation phase is not guaranteed. Sequence length, decoded image and capture budgets are bounded.
- Long, dense scenes should be split into takes. Partial flags and diagnostic counters are surfaced rather than silently claiming complete capture.
- The automated Minecraft development harness terminates after successful artifact publication; Windows may report a forced-exit status. Validation is based on the saved exporter status and independently imported files, not a clean JVM exit.
