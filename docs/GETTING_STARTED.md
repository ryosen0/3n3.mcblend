# Getting started with 3n3.mcblend

This integrated development candidate contains Minecraft exporter **0.8.7**
and Blender add-on **1.11.3**. Candidate builds are experimental. Do not
overwrite your existing project or a working game profile.

## 1. Install

Use Minecraft Java 1.21.11, Java 21, Fabric Loader 0.20.1 or newer,
Fabric API 0.141.7+1.21.11 and Flashback 0.39.10. Blender 5.3.1 (EEVEE)
is the supported test target; Render Optimization requires Blender 5.3+.

1. Download the full candidate installer package from GitHub Releases or the
   matching successful CI build. Extract the entire ZIP into a new folder.
2. Close Minecraft and Blender. Run `INSTALL-MCBLEND.cmd`, choose the desired
   Minecraft test profile's **mods** folder and Blender executable. The
   installer backs up old MCBlend components; it does not install Flashback.
3. If installing manually, remove the previous MCBlend JAR from that profile,
   place `mcblend-0.8.7.jar` in its mods folder, then use Blender **Edit →
   Preferences → Add-ons → Install from Disk** to select
   `worldbridge_importer-1.11.3.zip`. Enable 3n3.mcblend / WorldBridge.

## 2. Capture one shot from Flashback

1. Open the replay and set its timeline **in** and **out** markers with **I**
   and **O** at the desired start and end. Both boundaries must be explicit.
2. Open **MCBlend → Export to Blender** in Flashback. Use MP4 or another supported video container. Flashback 0.39.10 has an upstream PNG Sequence initialization error; MCBlend rejects that choice clearly rather than silently changing it. Use:
   - **Total terrain radius:** overall requested terrain, in chunks.
   - **Exact source archive radius:** original block/model geometry to retain
     for later editing; minimum 16. The archive radius cannot exceed total.
   - **Surface** for outdoor scenes; **Full/caves** for caves or deep interiors.
   - **Max loaded columns:** cap for captured loaded coverage; cannot silently
     downgrade required loaded exact geometry.
3. For near-player shots, 16 total / 16 exact is a sensible start. For
   wider flyovers, 64 total / 32 exact is an example supported *plan*, not a
   guarantee of available replay chunks, memory or runtime. Exact 64 may
   exceed the conservative section limit. Reduce the radius if warned.
4. Start export and let MCBlend finish its validated terrain and replay pass.
   A successful capture copies the manifest path to the clipboard. If the
   export aborts due to missing exact coverage, increase the exact radius or
   select Full/caves as appropriate and retry. Do not use an incomplete result.

Only loaded, recorded Minecraft chunks are available. Chunky pregeneration
alone does not make absent replay chunks accessible. Keep the export folder
unchanged for later source restoration. See [capture scope](RC7-SURFACE.md)
and [dual source/archive limits](RC8-DUAL-ARCHIVE.md).

## 3. Import into Blender

1. Open a new scene. In the 3D viewport press **N** and select **MCBlend**.
2. Click **Import Copied Export** for the standard import. For explicit
   options click **Browse for Export…** and select the captured manifest.json.
3. Default coordinate behavior places a unique recorded player's initial
   feet at Blender Z=0; the entire scene, cameras, actors and animation use
   the same anchor. In a multiplayer shot, choose **Origin player (feet at
   Z=0)** in the import dialog. Ambiguous automatic selection falls back to
   the region minimum; disabling rebase uses original world coordinates.
4. For a large dual-archive export, optional **Streamed terrain preview**
   loads nearby source plus distant coarse previews. Default full import
   loads canonical geometry. Check the coverage badge and any warnings.
5. Select **Camera View**, then **Lighting and Camera Look → Daylight /
   Apply Look** if needed. Render with EEVEE. Save an editable .blend;
   textures are packed by default. Keep the original capture archive too.

## 4. Adjust level of detail and materials

Under **Terrain and Block States → Source-backed regions**, specify chunk
coordinates and radius or use the **3D Cursor**. Click **Check Source
Coverage**, then **Use Exact Source Region** to load archived geometry.
**Use Coarse Preview Region** switches a static region to its coarse
representation without deleting exact edits. Active changing columns must
remain exact. Sampled-only regions outside the exact archive cannot be
restored without a new export. For the final cinematic render load every
relevant exact source region.

**Texture Pack → Apply Pack ZIP** applies a compatible resource pack.
**Restore Original Textures** returns the captured originals. Player Skins
supports choosing a replacement PNG without re-exporting. Camera takes,
mob/held-item tracks, particles, lighting and camera effects remain editable.

## 5. Hide the map edge

Under **Render Horizon**:
- **Analyze Ocean Boundary** and **Create Ocean Continuation** extend only
  confirmed level captured water boundaries. This is optional background
  geometry, not newly recorded Minecraft terrain.
- **Apply Atmospheric Edge** blends the distant edge into haze; adjust
  color and distance. **Remove Atmospheric Edge** restores the original
  compositor. Check transparent surfaces in an actual rendered frame.
- Use the separate Camera Effects Fog/VHS add-on if desired; the horizon
  feature preserves connected downstream image effects.

See [Horizon](HORIZON.md) for coverage limitations and undo controls.

## 6. Prepare a separate optimized render copy

Keep the editable scene untouched. Complete exact source loading first,
activate the imported camera, and save the editable scene. Under
**Render Optimization**, click **Analyze Distant Terrain**, then
**Create Optimized Render Copy** and choose a new .blend path.

This batches compatible static terrain without polygon decimation, keeps
nearby exact detail, preserves dynamic sections and material/UV attributes,
and locks source editing in the render copy. Reopen the original for replay
imports, additional takes or changing exact/preview regions.

Optional **Analyze Camera Path → Smart Hide Far Batches (Experimental)** can
hide conservative off-camera distant batches only under supported lighting
and camera conditions. Compare an actual frame before rendering, and use
**Restore Smart-Hidden Terrain** before changing camera, lighting or timeline.
No render-speed guarantee is implied. See [Render Optimization](RENDER_OPTIMIZATION.md).

For actual fewer polygons rather than only fewer objects, restore any smart-hidden
terrain, then choose **Create Geometry-Optimized Copy** and another new filename.
This experimental pass merges only compatible static horizontal grass and
bedrock faces, with recorded UV rotations packed into the copy. Dynamic and
protected columns, partial faces, water and other materials remain untouched.
See [Actual Geometry Reduction](GREEDY_TERRAIN.md).

## Troubleshooting and older workflow

- Missing terrain: check actual captured coverage; lower total radius or
  increase exact coverage if the archive has the necessary data.
- Missing blocks/items or unverified initial terrain: update both components
  and make a fresh replay capture. Old sidecars may not contain all data.
- Manual fallback remains available: pause replay, run
  `/worldbridge shot start 32` (blocks) or
  `/worldbridge shot start_chunks 128` (chunks), wait for terrain readiness,
  render through Flashback, run `/worldbridge shot finish`, copy manifest.
- `/worldbridge shot retry` retries an incomplete manual capture; additional
  takes use `/worldbridge shot take` and Blender **Camera Takes → Load Selected**.
- For diagnostics, run `python tools/validate_export.py path/to/export`.
  This checks export data, not complete rendering or live playback.

### Pocket 2012 look

For the optional greedy geometry pass, optimize the separate render copy **before** applying Pocket 2012. Then choose Pocket 2012 in Lighting and Camera Look and apply it. Lower Classic Face Shading to zero to use your own lighting. See [Pocket 2012](POCKET_2012.md).
