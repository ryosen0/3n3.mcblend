# MCBlend Native Flashback Export — source candidate, not an installed release

Supported target: Minecraft 1.21.11 + Flashback 0.39.10 (exact version examined from actual installed JAR).

## Intended workflow

Open the replay and its native export dialog (MCBlend menu → Export to Blender..., or File → Export Video).
Set Flashback's in/out range, resolution, FPS, video container and render settings as usual.
Set Terrain radius (chunks) (default 16; 1–128) and click **Export to Blender**.
The mod pauses/seeks to the start, checks applied server tick as well as requested tick, waits a stable client window,
requires the exact chosen in/out markers and loaded camera-center chunk, captures terrain, then launches precisely one native Flashback job. It commits native output frames, validates complete capture,
writes the manifest/sidecars, validates the paired RC3 block-motion baseline and complete frame count, and copies the manifest path. Use Blender MCBlend → Import Copied Export.
During preparation: MCBlend menu status/Cancel preparation. During native render: hold ESC.
Your reference video or PNG sequence remains under worldbridge_export/_reference_renders/<unique ID>.
This candidate still performs a normal Flashback render (no unverified encoder bypass).
Normal native export remains available.

## Integration

This implementation is included in the current candidate source. Compile with the bundled Gradle wrapper and Java 21. Do not install an uncompiled patch.

## Actual JAR audit

- StartExportWindow.render() invokes ImGuiHelper.endPopupModalCloseable() exactly twice; ordinal 1 is the final path inside the native popup.
- MainMenuBar.renderInner() is native menu content inside beginMainMenuBar()/endMainMenuBar().
- Native UI uses lambda$createExportSettings$2(FlashbackConfigV1,String,int,String), producing a copied editorState, actual selected start/end or fallback keyframe extent, resolution, FPS, codec, audio, SSA, and camera settings; defaultExportPath is restored immediately.
- ReplayServer.goToReplayTick writes jumpToTick and getReplayTick reads targetTick. Private currentTick is checked in addition to public jumpToTick() and paused state.
- ExportJob.run() is a normal native render lifecycle. Existing MCBlend CameraCapture.finishShot validates committed output count and metadata. No cancellation path silently accepts incomplete camera data.
- The Minecraft official-mapped class exposes public keyboardHandler, whose setClipboard(String) was verified by javap.

## Current verification

The native menu and export modal hook messages were observed in an actual 0.8.4 / 0.39.10 run. Missing I/O markers correctly prevented export. Complete native export, cancellation, nonzero ranges and Blender replay verification remain pending.
