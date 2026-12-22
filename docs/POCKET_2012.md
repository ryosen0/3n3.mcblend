# Pocket 2012 look

In MCBlend, open **Lighting and Camera Look**, choose **Pocket 2012**, then **Apply Look**. The preset is intended to reproduce the aesthetic of early Minecraft Pocket Edition, not its exact renderer or historical texture files.

- Cool pale sky and matching depth haze: begins at 18 blocks, reaches full strength at 64; distance follows the import scale.
- Classic Face Shading uses captured texture/tint and world-face normals instead of modern glossy lighting. Top faces are brightest, side and underside faces darker. Cutout pixels and captured emission are retained.
- Water uses the original captured shader rather than generated modern ripples. Grain and lens softness default to zero.
- **Classic Face Shading** is adjustable from 0 to 1. At 1, captured terrain is intentionally independent of custom light intensity/shadows; set it lower or to 0 for your own custom lighting. **Classic Face Brightness** adjusts the diffuse level.
- This preset changes neither EEVEE engine nor global render samples, shadow resolution, view transform, or your lights. Existing separate horizon/VHS effects stay independent. Disable duplicated atmospheric grades if needed.
- **Disable Look** reconnects the original terrain material and restores prior world/lighting look behavior. Materials shared by other shots are left untouched. Custom/translucent material graphs are not converted. Modern texture packs, biome colors, models, and color management can differ substantially from 2012; select an appropriate authorized resource pack for authentic textures.
- For optional greedy terrain geometry optimization, create the optimized render copy and optimize geometry first, then apply Pocket 2012. The geometry optimizer deliberately skips unfamiliar shader graphs.
- QA: `blender -b --factory-startup --python-exit-code 17 --python qa/pocket/test_pocket.py`. Synthetic, independently authored color/geometry fixture checks alpha, nearest pixel textures, original material bypass, resource-pack remapping, and unchanged EEVEE settings. Actual historical replay and textures are not included. Set POCKET_RENDER=1 for before/after EEVEE images.
