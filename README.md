# 3n3.mcblend

**Bring Minecraft Flashback replays into Blender as editable scenes.**

3n3.mcblend captures the replay world's terrain, camera, entity geometry, props, animation tracks, and visual details, then imports them into Blender. Change the camera, lighting, texture packs, materials, and compositing without re-recording gameplay.

Integrated v1.1 development candidate • Minecraft mod **0.8.7** and Blender add-on **1.11.3**. Candidate builds are not stable releases. See [migration and QA notes](docs/RESCUE.md).

[Previous release v1.0](https://github.com/ryosen0/3n3.mcblend/releases/tag/v1.0) · [Getting started](docs/GETTING_STARTED.md) · [v1.1 validation and limits](docs/V1.1-VALIDATION.md)

## Features

- Terrain geometry with native UVs, texture atlases, and distance-based level of detail (LOD).
- Independent exact source archive and coarse preview tiers, with reversible Blender region restoration. See [dual archive workflow and limits](docs/RC8-DUAL-ARCHIVE.md).
- Default Surface capture and optional Full/caves capture with explicit underground coverage boundaries. See [capture scope and limitations](docs/RC7-SURFACE.md).
- Optional source-backed region streaming, per-region source coverage checks, and a shared origin based on the selected recorded player's first-frame feet. See [region workflow and verification](docs/RC6-REGIONS.md).
- Flashback camera tracks and separate camera takes with matching frame rate.
- Editable player and mob models, skins, held and dropped items, and per-part animation.
- Captured block-entity models, opening chests, moving blocks, signs, and approximated enchanted-item glint.
- Animated terrain and sampled distant LOD changes, including fluid geometry.
- Actual quad particles with sprite assets, transforms, color, transparency, and optional camera-facing behavior.
- Original and replacement resource packs, animated texture metadata, offline-packed images, and reversible material changes.
- Five editable look presets, camera effects, water controls, and optional animated environment-reference lighting.
- Optional [Render Optimization](docs/RENDER_OPTIMIZATION.md) for a separate EEVEE render-only copy, grouping distant static terrain without discarding editable source.
- Experimental [actual polygon reduction](docs/GREEDY_TERRAIN.md) for compatible static grass tops and bedrock undersides with packed recorded UV orientation, creating another separate copy. No guaranteed render speed improvement.
- Non-destructive horizon styling, adjustable atmosphere and ocean extension only from observed captured water edges. See [Horizon](docs/HORIZON.md).

## Tested compatibility

| Component | Version |
| --- | --- |
| Minecraft Java Edition | 1.21.11 |
| Fabric | Loader 0.20.1 and Fabric API 0.141.7+1.21.11 |
| Flashback | 0.39.10 |
| Java | 21 |
| Blender | 5.3.1 (Windows/Steam) |

## Quick start

1. Download the candidate bundle from the successful [GitHub Actions run](https://github.com/ryosen0/3n3.mcblend/actions/workflows/candidate.yml?query=branch%3Arc%2Fv1.0.1) and extract it in a new directory. Install Fabric API and Flashback 0.39.10 in the Minecraft 1.21.11 profile.
2. Run the Windows installer, or copy the mod JAR into the profile's mods folder and install the add-on ZIP from Blender Preferences → Add-ons → Install from Disk.
3. Open a replay in Flashback. Use I and O on the timeline to set explicit in/out points, then MCBlend → Export to Blender. Set the total and full-detail radii and export.
4. After a successful validated capture, the manifest path is copied to the clipboard. For the manual workflow, see the full guide.
5. In Blender, open the N sidebar → MCBlend → Import Copied Export. In an unlit scene, choose Daylight and Apply Look before rendering in EEVEE. Save the editable scene as a blend file.

See [the full guide](docs/GETTING_STARTED.md) for workflow, resource packs, LOD settings and troubleshooting.

## Build from source

The mod uses Java 21 and the included Gradle wrapper.

    cd mod
    ./gradlew build

On Windows, run gradlew.bat build. The JAR is written to mod/build/libs. Minecraft, Fabric and Flashback binaries are not included in this repository.

Build the add-on ZIP with Python 3:

    python tools/build_blender_addon.py

The result is written to dist/. Install it in Blender without extracting it. The source validator can be used on your own complete export:

    python tools/validate_export.py path/to/export

## Important limitations

This is a replay-to-scene bridge, not a complete port of Minecraft's renderer. It cannot reconstruct unrecorded chunks; distance LOD is simplified geometry. Custom shaders, arbitrary mod renderers, some special particles and GPU effects may not translate exactly. Lights, glint and some visual effects are editable approximations. See the [validation report](docs/VALIDATION.md) for tested scope and documented bounds.

**Chunky and external world files:** Chunky may pre-generate a world, but MCBlend only exports chunks available in the active Minecraft/Flashback client. Loading unrecorded chunks directly from a saved world, including generated trees and structures beyond client render distance, is not implemented.

## Repository contents

- mod/ — Fabric exporter.
- blender_addon/ — standalone Blender add-on.
- installer/ — Windows installation scripts.
- tools/ — build and validation utilities.
- docs/ — workflow, testing and known limitations.

Replay recordings, world saves, captured texture atlases, Minecraft/Flashback binaries, and personal test assets are deliberately excluded.

No license file is included in this release. Minecraft, Flashback and Blender are separate third-party projects; 3n3.mcblend is not affiliated with Mojang or the Blender Foundation.

RC3 development candidate: see [frame-zero baseline fix and build instructions](docs/RC3.md).

RC4: [One-button native Flashback export](docs/RC4_ONE_BUTTON.md).

RC5: [Full geometry, 16 chunks minimum](docs/RC5_WIDE_DETAIL.md). Native menu hooks were observed in Flashback; complete live replay QA is still pending.

See [candidate CI and Git workflow](docs/CANDIDATE_CI.md).
