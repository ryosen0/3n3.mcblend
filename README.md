# 3n3.mcblend

**Bring Minecraft Flashback replays into Blender as editable scenes.**

3n3.mcblend captures the replay world's terrain, camera, entity geometry, props, animation tracks, and visual details, then imports them into Blender. Change the camera, lighting, texture packs, materials, and compositing without re-recording gameplay.

The first public release is **v1.0**. Its two components are the Minecraft mod **0.8.0** and the Blender add-on **1.9.0**.

[Download v1.0](https://github.com/ryosen0/3n3.mcblend/releases/tag/v1.0) · [Getting started](docs/GETTING_STARTED.md) · [Validation and limitations](docs/VALIDATION.md)

## Features

- Terrain geometry with native UVs, texture atlases, and distance-based level of detail (LOD).
- Flashback camera tracks and separate camera takes with matching frame rate.
- Editable player and mob models, skins, held and dropped items, and per-part animation.
- Captured block-entity models, opening chests, moving blocks, signs, and approximated enchanted-item glint.
- Animated terrain and sampled distant LOD changes, including fluid geometry.
- Actual quad particles with sprite assets, transforms, color, transparency, and optional camera-facing behavior.
- Original and replacement resource packs, animated texture metadata, offline-packed images, and reversible material changes.
- Five editable look presets, camera effects, water controls, and optional animated environment-reference lighting.

## Tested compatibility

| Component | Version |
| --- | --- |
| Minecraft Java Edition | 1.21.11 |
| Fabric | Loader and Fabric API compatible with 1.21.11 |
| Flashback | 0.39.10 |
| Java | 21 |
| Blender | 5.3.1 (Windows/Steam) |

## Quick start

1. Download and extract the v1.0 installation bundle. Install Fabric API and Flashback 0.39.10 in the Minecraft 1.21.11 profile.
2. Run the Windows installer, or copy the mod JAR into the profile's mods folder and install the add-on ZIP from Blender Preferences → Add-ons → Install from Disk.
3. Open and pause a replay, then run /worldbridge shot start 32, or /worldbridge shot start_chunks 128 for a larger terrain request.
4. Render the desired take in Flashback, run /worldbridge shot finish, and copy the manifest path.
5. In Blender, open the N sidebar → MCBlend → Import Copied Export. Save the editable scene as a blend file.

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

**Chunky and external world files:** Chunky may pre-generate a world, but v1.0 only exports chunks available in the active Minecraft/Flashback client. Loading unrecorded chunks directly from a saved world, including generated trees and structures beyond client render distance, is not implemented.

## Repository contents

- mod/ — Fabric exporter.
- blender_addon/ — standalone Blender add-on.
- installer/ — Windows installation scripts.
- tools/ — build and validation utilities.
- docs/ — workflow, testing and known limitations.

Replay recordings, world saves, captured texture atlases, Minecraft/Flashback binaries, and personal test assets are deliberately excluded.

No license file is included in this release. Minecraft, Flashback and Blender are separate third-party projects; 3n3.mcblend is not affiliated with Mojang or the Blender Foundation.
