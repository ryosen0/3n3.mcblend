# Getting started with 3n3.mcblend RC8 development candidate

## Installation

The tested combination is Minecraft Java 1.21.11, Fabric Loader 0.20.1, Fabric API 0.141.7+1.21.11, Flashback 0.39.10, Java 21 and Blender 5.3.1 on Windows.

Use the candidate bundle from a successful GitHub Actions build. Extract the entire archive, close Minecraft and Blender, and launch INSTALL-MCBLEND.cmd. Select the mods directory of your desired Minecraft profile and Blender executable. The installer checks the prerequisites and backs up existing MCBlend components before installation. It does not install Minecraft or Flashback.

Alternatively:
- Place mcblend-0.8.6.jar into the chosen profile's mods folder.
- In Blender, Edit → Preferences → Add-ons → Install from Disk, select worldbridge_importer-1.11.0.zip, and enable the add-on.

## Capture a shot

In Flashback set the timeline in/out markers with I and O, then choose MCBlend → Export to Blender. The native dialog uses the chosen range and requires at least 16 chunks of full geometry when loaded. After a successful validated capture, import the copied manifest in Blender. The manual commands below remain available.

1. Open a Flashback replay and pause at the terrain frame.
2. Use /worldbridge shot start 32 for compact geometry (the radius is in blocks), or /worldbridge shot start_chunks 128 for a wide, LOD-enabled request (radius in chunks).
3. Wait until terrain capture completes. Render the desired video or PNG sequence using Flashback.
4. Use /worldbridge shot finish and click Copy manifest path.
5. In Blender's 3D viewport press N, choose the MCBlend tab, then Import Copied Export. Alternatively select manifest.json via Import Export.
6. In a scene without lights, use Look Development → Daylight → Apply Look before rendering in EEVEE. Save a separate blend file. The default import packs textures so the file can be edited offline.

Use /worldbridge shot retry when a render does not complete. Use /worldbridge shot take to capture another camera take against a saved terrain snapshot, then Refresh Takes and Load Selected in Blender. Match Shot Settings applies the captured timeline and resolution.

## Edit the scene

- Edit imported geometry, models, per-part keyframes, and the camera using Blender's normal tools.
- Choose Pocket 2012, Cinema, Daylight, Golden Hour, or Moonlit Night in Look Development, or adjust the lighting, water, haze and camera settings independently.
- Texture Pack → Apply Pack ZIP applies a compatible resource pack; Restore Original Textures restores original textures and captured animations. Named modern and supported legacy Java-pack paths can be used. Direct model textures can retain HD dimensions and original UVs.
- Captured particles retain the original orientation by default. Enable Particles face target camera and select your custom camera for eligible camera-aligned particles.
- Optional Replay Environment reference lights start disabled. Enable them if desired, then edit their properties or use separate lights. The recorded sky attributes and lamp direction are preserved, but lamp strengths are not a Minecraft lightmap.

## Large scenes

The world exporter can request up to 128 chunks around the capture camera. Only loaded and recorded columns are exported. Read the actual coverage counter; 65,000 requested columns does not imply that they are present in the replay. Distance LOD is simplified terrain, while detailed regions retain block geometry. See [LOD settings](LOD_SETTINGS.md).

For long, very dense particle scenes or scenes with many animated models, use shorter camera takes. Explicit capture budgets prevent unbounded memory usage. A partial warning indicates part of the capture exceeded a supported renderer or budget.

## Troubleshooting

- If terrain is missing, verify that the relevant chunks exist in the replay at the starting frame and choose a smaller region.
- If a camera or a model track does not import, start a new export using this mod/add-on version pair. Old exports may not contain the new sidecars.
- If a replacement texture fails, restore the original pack and check the archive layout. Shader packs and arbitrary custom models are not automatically translated.
- Check the export manifest and sidecars with tools/validate_export.py. This validates completeness and asset references for a complete export. Check camera, pose and textures separately in EEVEE.
