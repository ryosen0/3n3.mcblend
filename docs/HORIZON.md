# Render Horizon

Open the MCBlend sidebar, select a replay shot, expand **Render Horizon**.

## Ocean extension
After loading the full exact capture, click **Analyze Ocean Boundary**. A side can be extended automatically only when source coverage is complete and every boundary interval has a verified level, topmost water surface. Set the extent in Minecraft blocks, then create the continuation. Generated geometry is outside the recorded rectangle only, driven by measured water elevation, the captured material, atlas sprite and per-vertex tint. It repeats the same water tile; material noise based on generated coordinates can differ. The captured scene is unchanged. Disable or remove the generated geometry to revert. This is a visual background, not additional recorded Minecraft chunks.

If only part of the world was captured, a preview is loaded, or any interval is land, stepped, uncertain or incomplete, automatic continuation will not guess. Explicit manual mode accepts one selected, flat, verified water surface face on an imported chunk, and extends the chosen side(s) outside the capture bounds. Treat that as a deliberate artistic background, not reconstructed terrain. Never use it to imply an unrecorded landscape is real.

## Atmospheric edge
For terrain, choose a horizon color, start/end distance in Blender units, and strength, then apply the atmospheric fade. The render compositor inserts it ahead of the existing connected Render Layers image chain, preserving downstream effects including VHS. It needs one unambiguous linked Render Layers source and enables its Depth pass. It is an image-space fade rather than physical volume fog. It does not change EEVEE quality or lighting. Toggle off for original image, or remove to undo the link insertion and restore the old depth pass when unused. Transparent surfaces, render passes and complex multi-layer compositors may have different depth behavior; inspect a frame.

## QA
Run `blender -b --factory-startup --python-exit-code 17 --python qa/horizon/test_horizon.py` from repository root. Tests use synthetic captured water geometry, validate exact coordinates, coverage rejection, pack atlas remapping and compositor link restoration. This does not constitute a real in-game ocean export test.
