package mcblend;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;

/** Plans only columns the client actually has. No world generation, replay seeks, or stale packet decoding. */
final class TerrainLodPlan {
    static final int MAX_RADIUS = 128;
    static final int MIN_WORLD = -30_000_000;
    static final int MAX_WORLD = 29_999_999;

    record Settings(int radius, int detailRadius, int lod1Radius, int lod2Radius,
                    int lod1Stride, int lod2Stride, int lod3Stride,
                    Integer minY, Integer maxY, int maxDetailSections, int maxLoadedColumns,
                    int columnsPerTick, int tickBudgetMs) {
        static Settings read(Properties p) {
            int radius = integer(p,"lod_radius_chunks",128,1,128);
            int detail = integer(p,"lod_detail_radius_chunks",4,0,128);
            int lod1 = integer(p,"lod_tier1_radius_chunks",12,0,128);
            int lod2 = integer(p,"lod_tier2_radius_chunks",36,0,128);
            int s1 = stride(p,"lod_tier1_stride",2);
            int s2 = stride(p,"lod_tier2_stride",4);
            int s3 = stride(p,"lod_tier3_stride",8);
            if (!(detail <= lod1 && lod1 <= lod2)) {
                throw new IllegalArgumentException("LOD radii must be ordered: detail <= tier1 <= tier2.");
            }
            if (!(s1 <= s2 && s2 <= s3)) {
                throw new IllegalArgumentException("LOD sample strides must be nondecreasing.");
            }
            Integer lo = height(p,"lod_min_y"), hi = height(p,"lod_max_y");
            if (lo != null && hi != null && lo > hi) {
                throw new IllegalArgumentException("lod_min_y must not exceed lod_max_y.");
            }
            return new Settings(radius, detail, lod1, lod2, s1, s2, s3, lo, hi,
                integer(p,"lod_max_detail_sections",2048,1,16384),
                integer(p,"lod_max_loaded_columns",12000,1,66049),
                integer(p,"lod_columns_per_tick",32,1,256),
                integer(p,"lod_tick_budget_ms",7,1,30));
        }

        private static int integer(Properties p, String key, int fallback, int lo, int hi) {
            String raw = p.getProperty(key);
            int value;
            try {
                value = raw == null ? fallback : Integer.parseInt(raw.strip());
            } catch (NumberFormatException e) {
                throw new IllegalArgumentException(key + " must be an integer: " + lo + ".." + hi + ".");
            }
            if (value < lo || value > hi) {
                throw new IllegalArgumentException(key + " must be within " + lo + ".." + hi + ".");
            }
            return value;
        }

        static Integer height(Properties p, String key) {
            return p.getProperty(key,"auto").strip().equalsIgnoreCase("auto") ? null
                : integer(p,key,0,-4096,4096);
        }

        static int stride(Properties p, String key, int value) {
            int steps = integer(p,key,value,1,16);
            if ((steps & (steps-1)) != 0 || steps == 1) {
                throw new IllegalArgumentException(key + " must be 2, 4, 8, or 16.");
            }
            return steps;
        }

        static void addDefaults(Properties p) {
            String[][] kv={{"lod_radius_chunks","128"},{"lod_detail_radius_chunks","4"},
                {"lod_tier1_radius_chunks","12"},{"lod_tier2_radius_chunks","36"},
                {"lod_tier1_stride","2"},{"lod_tier2_stride","4"},{"lod_tier3_stride","8"},
                {"lod_min_y","auto"},{"lod_max_y","auto"},{"lod_max_detail_sections","2048"},
                {"lod_max_loaded_columns","12000"},{"lod_columns_per_tick","32"},{"lod_tick_budget_ms","7"}};
            for (String[] row:kv) p.putIfAbsent(row[0], row[1]);
        }
    }

    record Column(int cx, int cz, int distance, int tier, int stride) {}
    record Plan(int cx, int cz, int radius, int minY, int maxY, int requested, int loaded,
                int budgetOmitted, int detailFallback, Settings settings,
                List<Column> detailed, List<Column> lod, Map<Long,Column> columns) {
        int cutoff(int tier) {
            return Math.min(radius,switch (tier) { case 0 -> settings.detailRadius; case 1 -> settings.lod1Radius;
                case 2 -> settings.lod2Radius; default -> radius; });
        }
        int stride(int tier) {
            return switch (tier) { case 0 -> 1; case 1 -> settings.lod1Stride; case 2 -> settings.lod2Stride;
                default -> settings.lod3Stride; };
        }
        int minSection() { return minY >> 4; }
        int maxSection() { return maxY >> 4; }
        int sectionCount() { return maxSection() - minSection() + 1; }
    }

    @FunctionalInterface interface Loaded { boolean has(int x,int z); }

    static long key(int x,int z) { return (((long)x)<<32)|(z & 0xFFFF_FFFFL); }

    static Plan create(int cx, int cz, int radius, int worldMinY, int worldMaxY, Settings settings, Loaded has) {
        if (radius < 1 || radius > MAX_RADIUS) throw new IllegalArgumentException("LOD radius must be 1..128 chunks.");
        if (((long)cx-radius)*16<MIN_WORLD || ((long)cz-radius)*16<MIN_WORLD ||
            ((long)cx+radius)*16+15>MAX_WORLD || ((long)cz+radius)*16+15>MAX_WORLD) {
            throw new IllegalArgumentException("The selected chunk radius extends past the world border.");
        }
        int minY = Math.max(worldMinY, settings.minY != null ? settings.minY : worldMinY);
        int maxY = Math.min(worldMaxY, settings.maxY != null ? settings.maxY : worldMaxY);
        if (maxY < minY) throw new IllegalArgumentException("Configured LOD height does not intersect this dimension.");
        int sectionsPerColumn = (maxY >> 4)-(minY >> 4)+1;
        List<Column> present = new ArrayList<>();
        for (int z=cz-radius; z<=cz+radius; z++) {
            for (int x=cx-radius; x<=cx+radius; x++) {
                if (has.has(x,z)) {
                    present.add(new Column(x,z, Math.max(Math.abs(x-cx),Math.abs(z-cz)),0,1));
                }
            }
        }
        present.sort(Comparator.comparingInt(Column::distance)
            .thenComparingInt(c -> (c.cx-cx)*(c.cx-cx)+(c.cz-cz)*(c.cz-cz))
            .thenComparingInt(Column::cz).thenComparingInt(Column::cx));
        if (present.isEmpty()) throw new IllegalArgumentException("No recorded chunk columns are loaded near this camera.");
        int take = Math.min(present.size(),settings.maxLoadedColumns);
        List<Column> near = new ArrayList<>(), far = new ArrayList<>();
        Map<Long,Column> index = new LinkedHashMap<>();
        int fallback=0;
        for (int i=0;i<take;i++) {
            Column c = present.get(i);
            boolean nearBand = c.distance<=settings.detailRadius;
            if (nearBand && (near.size()+1L)*sectionsPerColumn<=settings.maxDetailSections) {
                near.add(c);
            } else {
                if (nearBand) fallback++;
                int tier = c.distance<=settings.lod1Radius ? 1 : c.distance<=settings.lod2Radius ? 2 : 3;
                c = new Column(c.cx,c.cz,c.distance,tier,switch(tier){case 1->settings.lod1Stride;
                    case 2->settings.lod2Stride;default->settings.lod3Stride;});
                far.add(c);
            }
            index.put(key(c.cx,c.cz), c);
        }
        return new Plan(cx,cz,radius,minY,maxY,(2*radius+1)*(2*radius+1),present.size(),
            present.size()-take,fallback,settings,List.copyOf(near),List.copyOf(far),Map.copyOf(index));
    }
}

