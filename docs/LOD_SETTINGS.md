# Terrain LOD settings

The mod reads config/worldbridge.properties from the selected Minecraft profile. A wide export builds a coverage plan for loaded columns only. Pre-generating a world with Chunky does not make all of those chunks available in a Flashback replay; the candidate does not import unloaded world-save terrain directly.

| Setting | Default | Description |
| --- | ---: | --- |
| lod_radius_chunks | 16 | Requested radius in chunks |
| lod_detail_radius_chunks | 16 | Full detailed geometry radius |
| lod_tier1_radius_chunks | 32 | Near simplified band |
| lod_tier2_radius_chunks | 64 | Middle simplified band |
| lod_tier1_stride | 2 | Near block sampling stride |
| lod_tier2_stride | 4 | Middle block sampling stride |
| lod_tier3_stride | 8 | Far block sampling stride |
| lod_min_y / lod_max_y | auto | Legacy settings; wide capture retains full dimension height |
| lod_max_detail_sections | 32768 | Raised as necessary for loaded full-detail columns, up to the 65,536 section hard limit |
| lod_max_loaded_columns | 12000 | Loaded column budget |
| lod_columns_per_tick | 32 | LOD work allocation per tick |
| lod_tick_budget_ms | 7 | LOD main-thread time target |
| sections_per_tick | 6 | Detailed export allocation |

The manifest reports requested, loaded, captured, unloaded, omitted and lost columns. Distant LOD approximates the upper visible terrain surface. The exporter records changed detailed sections and sampled distant surface variants, including disappearing variants. Blender's Terrain controls retain separate viewport/render visibility for each LOD tier.

RC5 does not silently demote loaded columns inside the effective full-detail radius. Far LOD remains sampled surface geometry. Full replay validation and performance measurements remain pending.
