package mcblend;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Properties;
import net.fabricmc.loader.api.FabricLoader;

/** Small properties config at config/worldbridge.properties (legacy mcblend.properties fallback). */
public final class McblendConfig {
    private static final long DEFAULT_MAX_REGION_BLOCKS = 33_554_432L;
    private static final int DEFAULT_SECTIONS_PER_TICK = 6;
    private static McblendConfig loaded;

    public final long maxRegionBlocks;
    public final int sectionsPerTick;

    private McblendConfig(long maxRegionBlocks, int sectionsPerTick) {
        this.maxRegionBlocks = maxRegionBlocks;
        this.sectionsPerTick = sectionsPerTick;
    }

    public static synchronized McblendConfig get() {
        if (loaded != null) {
            return loaded;
        }
        Path configDir = FabricLoader.getInstance().getConfigDir();
        Path file = configDir.resolve("worldbridge.properties");
        Path legacy = configDir.resolve("mcblend.properties");
        Properties props = new Properties();
        boolean writeNew = false;
        if (Files.exists(file)) {
            try (InputStream in = Files.newInputStream(file)) {
                props.load(in);
            } catch (IOException e) {
                System.err.println("[worldbridge] failed to read config " + file + ": " + e);
            }
        } else if (Files.exists(legacy)) {
            try (InputStream in = Files.newInputStream(legacy)) {
                props.load(in);
            } catch (IOException e) {
                System.err.println("[worldbridge] failed to read legacy config " + legacy + ": " + e);
            }
            System.out.println("[worldbridge] WARNING: using legacy config file " + legacy.getFileName()
                + "; migrating to " + file.getFileName());
            writeNew = true;
        } else {
            props.setProperty("max_region_blocks", Long.toString(DEFAULT_MAX_REGION_BLOCKS));
            props.setProperty("sections_per_tick", Integer.toString(DEFAULT_SECTIONS_PER_TICK));
            writeNew = true;
        }
        if (!props.containsKey("max_region_blocks")) {
            props.setProperty("max_region_blocks", Long.toString(DEFAULT_MAX_REGION_BLOCKS));
        }
        if (!props.containsKey("sections_per_tick")) {
            props.setProperty("sections_per_tick", Integer.toString(DEFAULT_SECTIONS_PER_TICK));
        }
        if (writeNew) {
            TerrainLodPlan.Settings.addDefaults(props);
            try {
                Files.createDirectories(file.getParent());
                try (OutputStream out = Files.newOutputStream(file)) {
                    props.store(out, "worldbridge exporter settings");
                }
            } catch (IOException e) {
                System.err.println("[worldbridge] failed to write config " + file + ": " + e);
            }
        }
        long maxBlocks = parseLong(props.getProperty("max_region_blocks"), DEFAULT_MAX_REGION_BLOCKS);
        int perTick = parseInt(props.getProperty("sections_per_tick"), DEFAULT_SECTIONS_PER_TICK);
        if (maxBlocks < 4096L) {
            maxBlocks = DEFAULT_MAX_REGION_BLOCKS;
        }
        if (perTick < 1) {
            perTick = DEFAULT_SECTIONS_PER_TICK;
        }
        loaded = new McblendConfig(maxBlocks, perTick);
        return loaded;
    }

    /** Re-read only LOD controls at each wide export; ordinary settings retain their existing behavior. */
    static TerrainLodPlan.Settings lodSettings() throws IOException {
        get(); // Ensure normal first-run/legacy migration has occurred.
        Path file = FabricLoader.getInstance().getConfigDir().resolve("worldbridge.properties");
        Properties props = new Properties();
        if (Files.exists(file)) {
            try (InputStream in = Files.newInputStream(file)) {
                props.load(in);
            }
        }
        return TerrainLodPlan.Settings.read(props);
    }

    private static long parseLong(String value, long fallback) {
        try {
            return value == null ? fallback : Long.parseLong(value.trim());
        } catch (NumberFormatException e) {
            return fallback;
        }
    }

    private static int parseInt(String value, int fallback) {
        try {
            return value == null ? fallback : Integer.parseInt(value.trim());
        } catch (NumberFormatException e) {
            return fallback;
        }
    }
}

