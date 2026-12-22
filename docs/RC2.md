# MCBlend v1.0.1 RC2

Historical development candidate notes. The Minecraft exporter is unchanged from RC1 (0.8.1); the Blender add-on is 1.9.2.

## Swap a player skin

In Blender, open the 3D View, press N and choose MCBlend. Select the imported replay and camera. Open Player Skins. If multiple players exist in this take, choose the player first. Click Choose Skin PNG..., select your PNG and confirm the correct layout: Classic (4px arms) or Slim (3px arms). This must match the captured player's layout. The tool preserves the captured mesh, UVs and animation; it does not convert an arm mesh from one layout to another. Supports modern 64x64 to 512x512 square skin PNGs on a 64-pixel grid. Legacy 64x32 skins must be converted first.

Only the selected player's original skin materials and matching fallback rig are updated. The PNG is packed in the .blend file. Save the project normally. Restore Original Skin removes the override; it does not require the source replay or external PNG. Skin changes do not modify Minecraft, the replay, held items, armor or other players. If a capture has an unknown layout or inaccessible custom-edited original material, the add-on refuses an ambiguous swap instead of damaging the model.

## Sidebar

Minecraft Replay shows import, camera preview and shot root. Player Skins contains the skin actions. Resource packs and Lighting and Camera Look are still available in separate collapsible panels. Camera Takes, Terrain and Block States and Replay Data and Effects retain the advanced controls without crowding the default view.
