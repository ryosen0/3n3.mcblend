package mcblend;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;

/** Plans only columns the client actually has. No world generation or silent detail demotion. */
final class TerrainLodPlan {
    static final int MIN_FULL_RADIUS = 16;
    static final int MAX_RADIUS = 128;
    static final int MAX_DETAIL_SECTIONS = 262_144;
    static final int MIN_WORLD = -30_000_000;
    static final int MAX_WORLD = 29_999_999;

    record Settings(int radius, int detailRadius, int lod1Radius, int lod2Radius,
                    int lod1Stride, int lod2Stride, int lod3Stride,
                    Integer minY, Integer maxY, int maxDetailSections, int maxLoadedColumns,
                    int columnsPerTick, int tickBudgetMs) {
        static Settings read(Properties p) {
            int radius = Math.max(MIN_FULL_RADIUS,integer(p,"lod_radius_chunks",16,1,128));
            int rawDetail=integer(p,"lod_detail_radius_chunks",16,0,128);
            int raw1=integer(p,"lod_tier1_radius_chunks",32,0,128);
            int raw2=integer(p,"lod_tier2_radius_chunks",64,0,128);
            int detail=Math.max(MIN_FULL_RADIUS,rawDetail);
            // Migrate old 4/12/36 defaults in memory, and never reduce an explicit larger radius.
            int lod1=Math.max(detail,(rawDetail<16 && raw1==12)?32:raw1);
            int lod2=Math.max(lod1,(rawDetail<16 && raw1==12 && raw2==36)?64:raw2);
            int s1 = stride(p,"lod_tier1_stride",2);
            int s2 = stride(p,"lod_tier2_stride",4);
            int s3 = stride(p,"lod_tier3_stride",8);
            if (!(s1 <= s2 && s2 <= s3)) {
                throw new IllegalArgumentException("LOD sample strides must be nondecreasing.");
            }
            Integer lo = height(p,"lod_min_y"), hi = height(p,"lod_max_y");
            if (lo != null && hi != null && lo > hi) {
                throw new IllegalArgumentException("lod_min_y must not exceed lod_max_y.");
            }
            return new Settings(radius, detail, lod1, lod2, s1, s2, s3, lo, hi,
                integer(p,"lod_max_detail_sections",32768,1,MAX_DETAIL_SECTIONS),
                integer(p,"lod_max_loaded_columns",12000,1,66049),
                integer(p,"lod_columns_per_tick",32,1,256),
                integer(p,"lod_tick_budget_ms",7,1,30));
        }

        Settings withDetailRadius(int requested) {
            int detail=Math.max(detailRadius,Math.max(MIN_FULL_RADIUS,Math.min(MAX_RADIUS,requested)));
            return new Settings(radius,detail,Math.max(lod1Radius,detail),Math.max(lod2Radius,Math.max(lod1Radius,detail)),
                lod1Stride,lod2Stride,lod3Stride,minY,maxY,maxDetailSections,maxLoadedColumns,columnsPerTick,tickBudgetMs);
        }

        // A visible GUI slider is an explicit choice; do not silently raise it from old config.
        Settings withSelectedDetailRadius(int requested) {
            int detail=Math.max(MIN_FULL_RADIUS,Math.min(MAX_RADIUS,requested));
            return new Settings(radius,detail,Math.max(lod1Radius,detail),Math.max(lod2Radius,Math.max(lod1Radius,detail)),
                lod1Stride,lod2Stride,lod3Stride,minY,maxY,maxDetailSections,maxLoadedColumns,columnsPerTick,tickBudgetMs);
        }

        Settings withSelectedLoadedLimit(int requested) {
            int limit=Math.max(1,Math.min(66049,requested));
            return new Settings(radius,detailRadius,lod1Radius,lod2Radius,lod1Stride,lod2Stride,lod3Stride,
                minY,maxY,maxDetailSections,limit,columnsPerTick,tickBudgetMs);
        }

        Settings withEffectiveBudget(int detailSections,int loadedColumns) {
            return new Settings(radius,detailRadius,lod1Radius,lod2Radius,lod1Stride,lod2Stride,lod3Stride,
                minY,maxY,Math.max(maxDetailSections,detailSections),Math.max(maxLoadedColumns,loadedColumns),
                columnsPerTick,tickBudgetMs);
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
            String[][] kv={{"lod_radius_chunks","16"},{"lod_detail_radius_chunks","16"},
                {"lod_tier1_radius_chunks","32"},{"lod_tier2_radius_chunks","64"},
                {"lod_tier1_stride","2"},{"lod_tier2_stride","4"},{"lod_tier3_stride","8"},
                {"lod_min_y","auto"},{"lod_max_y","auto"},{"lod_max_detail_sections","32768"},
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
        int requestedDetailedColumns() { int r=cutoff(0);return (2*r+1)*(2*r+1); }
        int unavailableDetailedColumns() { return requestedDetailedColumns()-detailed.size(); }
    }

    @FunctionalInterface interface Loaded { boolean has(int x,int z); }

    static long key(int x,int z) { return (((long)x)<<32)|(z & 0xFFFF_FFFFL); }

    static Plan create(int cx, int cz, int requestedRadius, int worldMinY, int worldMaxY, Settings input, Loaded has) {
        if (requestedRadius < 1 || requestedRadius > MAX_RADIUS) throw new IllegalArgumentException("Wide radius must be 1..128 chunks.");
        int radius=Math.max(MIN_FULL_RADIUS,requestedRadius);
        Settings settings=input.withDetailRadius(MIN_FULL_RADIUS);
        if (((long)cx-radius)*16<MIN_WORLD || ((long)cz-radius)*16<MIN_WORLD ||
            ((long)cx+radius)*16+15>MAX_WORLD || ((long)cz+radius)*16+15>MAX_WORLD) {
            throw new IllegalArgumentException("The selected chunk radius extends past the world border.");
        }
        // Wide shots always use actual full dimension height. No old vertical crop can silently remove terrain.
        int minY=worldMinY,maxY=worldMaxY;
        if(maxY<minY)throw new IllegalArgumentException("Invalid dimension height.");
        int sectionsPerColumn = (maxY >> 4)-(minY >> 4)+1;
        List<Column> present = new ArrayList<>();
        int requiredCols=0;
        int detail=Math.min(radius,settings.detailRadius);
        for (int z=cz-radius; z<=cz+radius; z++) {
            for (int x=cx-radius; x<=cx+radius; x++) {
                if (has.has(x,z)) {
                    int d=Math.max(Math.abs(x-cx),Math.abs(z-cz));
                    present.add(new Column(x,z,d,0,1));
                    if(d<=detail)requiredCols++;
                }
            }
        }
        present.sort(Comparator.comparingInt(Column::distance)
            .thenComparingInt(c -> (c.cx-cx)*(c.cx-cx)+(c.cz-cz)*(c.cz-cz))
            .thenComparingInt(Column::cz).thenComparingInt(Column::cx));
        if (present.isEmpty() || requiredCols==0) throw new IllegalArgumentException("No recorded full-detail chunk columns are loaded near this camera.");
        long requiredSections=(long)requiredCols*sectionsPerColumn;
        if(requiredSections>MAX_DETAIL_SECTIONS){
            throw new IllegalArgumentException("Full geometry requires "+requiredSections+" detailed sections for "+requiredCols+" loaded columns at radius "+detail
                +" and dimension height "+((long)worldMaxY-worldMinY+1)+". Safe limit is "+MAX_DETAIL_SECTIONS
                +". Reduce the requested full-detail radius (minimum 16) or use a compact shot; no detail will be demoted.");
        }
        // Existing config budgets (old default 2048 / cap 16384) must not demote or exclude required detail.
        settings=settings.withEffectiveBudget((int)requiredSections,requiredCols);
        int take = Math.min(present.size(),settings.maxLoadedColumns);
        List<Column> near = new ArrayList<>(), far = new ArrayList<>();
        Map<Long,Column> index = new LinkedHashMap<>();
        for (int i=0;i<take;i++) {
            Column c = present.get(i);
            if (c.distance<=detail) {
                near.add(c);
            } else {
                int tier = c.distance<=settings.lod1Radius ? 1 : c.distance<=settings.lod2Radius ? 2 : 3;
                c = new Column(c.cx,c.cz,c.distance,tier,switch(tier){case 1->settings.lod1Stride;
                    case 2->settings.lod2Stride;default->settings.lod3Stride;});
                far.add(c);
            }
            index.put(key(c.cx,c.cz), c);
        }
        if(near.size()!=requiredCols)throw new IllegalStateException("Internal safety: required full geometry was omitted.");
        return new Plan(cx,cz,radius,minY,maxY,(2*radius+1)*(2*radius+1),present.size(),
            present.size()-take,0,settings,List.copyOf(near),List.copyOf(far),Map.copyOf(index));
    }
}
