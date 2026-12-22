# MCBlend v1.0.1 RC1

This is a local candidate. Keep your original replay, export and Blender project.

## Install and migrate

Use Minecraft 1.21.11, Fabric Loader 0.20.1, Fabric API 0.141.7+1.21.11, Flashback 0.39.10 and Java 21. Check Loader in the launcher. The installer checks the JAR, add-on, Fabric API presence, Flashback and Blender version. It cannot determine the launcher loader version from a mods directory. Fabric enforces the minimum when launching.

For legacy v1.0 scenes, import the original manifest into a separate file to rebuild native body positions from the entity tracks. Reapplying the ZIP alone only changes materials. For an edited scene, work on a copy. Never overwrite your only edited project. Keep the full original export folder for reimport and new takes.

## What changed

- Body motion uses the entity render state's world position. The renderer's local part matrices, geometry and UVs remain intact. The former camera offset could move every body part several blocks.
- Atlas origins now come from sprite UVs. In legacy scenes, the add-on checks full-tile mesh UVs for consistent mipmap padding. At least two distinct matching rectangles are needed to infer padding. Re-export ambiguous, heavily edited or single-tile legacy scenes.
- Uniform animations support up to 1,024 frames within the strip size and pixel limits. Variable-duration sequences remain limited to 64. Pack swapping preserves UVs and resamples block textures to the existing atlas resolution. A ZIP must contain textures for blocks or entities actually present in the shot.
- Import results show captured versus requested columns where available. Chunky can generate terrain on disk. MCBlend only captures chunks loaded in the client. It cannot fetch absent replay chunks from a save.

## Scope

Prior isolated Blender import and resource-pack tests were performed without distributing private recording assets. Native slim replay comparison, arbitrary shader-pack lighting and third-party renderers remain outside tested scope. Re-import an export containing valid current sidecars and retain the original scene.
