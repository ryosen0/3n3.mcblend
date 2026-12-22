# Terrain LOD settings

The mod reads config/worldbridge.properties from the selected Minecraft profile. A wide export builds a coverage plan for loaded columns only. Pre-generating a world with Chunky does not make all of those chunks available in a Flashback replay; v1.0 does not import unloaded world-save terrain directly.

| Setting | Default | Description |
| --- | ---: | --- |
| lod_radius_chunks | 128 | Requested radius in chunks |
| lod_detail_radius_chunks | 4 | Full detailed geometry radius |
| lod_tier1_radius_chunks | 12 | Near simplified band |
| lod_tier2_radius_chunks | 36 | Middle simplified band |
| lod_tier1_stride | 2 | Near block sampling stride |
| lod_tier2_stride | 4 | Middle block sampling stride |
| lod_tier3_stride | 8 | Far block sampling stride |
| lod_min_y / lod_max_y | auto | World height bounds |
| lod_max_detail_sections | 2048 | Detailed section budget |
| lod_max_loaded_columns | 12000 | Loaded column budget |
| lod_columns_per_tick | 32 | LOD work allocation per tick |
| lod_tick_budget_ms | 7 | LOD main-thread time target |
| sections_per_tick | 6 | Detailed export allocation |

The manifest reports requested, loaded, captured, unloaded, omitted and lost columns. Distant LOD approximates the upper visible terrain surface. The exporter records changed detailed sections and sampled distant surface variants, including disappearing variants. Blender's Terrain controls retain separate viewport/render visibility for each LOD tier.
