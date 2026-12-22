package mcblend;

import com.mojang.blaze3d.platform.NativeImage;
import com.mojang.blaze3d.systems.RenderSystem;
import com.mojang.blaze3d.textures.GpuTexture;
import java.awt.image.BufferedImage;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import javax.imageio.ImageIO;
import mcblend.mixin.TextureManagerAccess;
import net.minecraft.client.Minecraft;
import net.minecraft.client.renderer.texture.AbstractTexture;
import net.minecraft.client.renderer.texture.DynamicTexture;
import net.minecraft.core.ClientAsset;
import net.minecraft.resources.Identifier;
import net.minecraft.world.entity.player.PlayerModelType;
import net.minecraft.world.entity.player.PlayerSkin;

/** Optional copy of player skin pixels already selected and submitted by vanilla rendering. */
final class SkinCapture implements AutoCloseable {
    private static final int MAX_SKINS = 128;
    private final Map<UUID, Hint> hints = new HashMap<>();
    private final Map<UUID, List<Skin>> players = new HashMap<>();
    private final Map<Hint, Skin> textures = new HashMap<>();
    private final List<Path> owned = new ArrayList<>();
    private Path scratch;
    private boolean disabled;

    void beginRender() {
        hints.clear();
    }

    void noteRenderSkin(UUID uuid, PlayerSkin skin) {
        if (skin == null || skin.body() == null) {
            return;
        }
        ClientAsset.Texture body = skin.body();
        hints.put(uuid, new Hint(body.texturePath(), skin.model() == PlayerModelType.SLIM ? "slim" : "classic",
            body instanceof ClientAsset.DownloadedTexture));
    }

    void sample(Minecraft mc, UUID entity) {
        if (disabled || !RenderSystem.isOnRenderThread()) {
            return;
        }
        Hint hint = hints.get(entity);
        if (hint == null || hint.path == null) {
            return;
        }
        List<Skin> choices = players.computeIfAbsent(entity, key -> new ArrayList<>(2));
        if (choices.size() >= 4 || choices.stream().anyMatch(s -> s.hint.equals(hint))) {
            return;
        }
        Skin cached = textures.get(hint);
        if (cached != null) {
            choices.add(cached);
            return;
        }
        if (textures.size() >= MAX_SKINS) {
            return;
        }
        try {
            // Accessor bypasses TextureManager#getTexture's load-on-miss. No URLs, requests, or new skins.
            AbstractTexture texture = ((TextureManagerAccess) mc.getTextureManager()).worldbridge$loadedTextures().get(hint.path);
            if (texture == null) {
                return;
            }
            GpuTexture gpu = texture.getTexture();
            if (gpu.isClosed()) {
                return;
            }
            int width = gpu.getWidth(0), height = gpu.getHeight(0);
            if (width != 64 || height != 64) {
                return;
            }
            if (scratch == null) {
                scratch = Files.createTempDirectory("mcblend-player-skins-");
            }
            String name = String.format(java.util.Locale.ROOT, "skin_%03d", textures.size() + 1);
            Path file = scratch.resolve(name + ".png");
            if (texture instanceof DynamicTexture decoded) {
                // Vanilla SkinTextureDownloader registers a DynamicTexture and keeps its normalized CPU pixels.
                NativeImage pixels = decoded.getPixels();
                if (pixels == null || pixels.getWidth() != 64 || pixels.getHeight() != 64) {
                    return;
                }
                owned.add(file);
                pixels.writeToFile(file);
            } else if (!hint.downloaded) {
                // Vanilla/built-in fallbacks can be copied from the local active ResourceManager only.
                try (InputStream input = mc.getResourceManager().open(hint.path)) {
                    byte[] png = input.readNBytes(524_289);
                    if (png.length > 524_288) {
                        return;
                    }
                    owned.add(file);
                    Files.write(file, png);
                } catch (IOException notLocalOrNotPng) {
                    return;
                }
            } else {
                // A custom renderer may not retain CPU pixels. Never trigger a download or force a GPU read.
                return;
            }
            Skin s = new Skin(hint, name + ".png", file, width);
            choices.add(s);
            textures.put(hint, s);
        } catch (IOException | RuntimeException e) {
            disabled = true;
            System.err.println("[worldbridge] optional local skin copy unavailable: " + e);
        }
    }

    /** Publishes only validated PNGs; incomplete or unavailable local assets are optional. */
    Map<UUID, EntityTracks.SkinLink> copyCompleted(Path destination, List<Path> ownedDestination) throws IOException {
        Map<UUID, EntityTracks.SkinLink> links = new HashMap<>();
        Map<Skin, String> completed = new HashMap<>();
        boolean created = false;
        for (Skin s : textures.values()) {
            try {
                if (!Files.isRegularFile(s.file)) {
                    continue;
                }
                BufferedImage img = ImageIO.read(s.file.toFile());
                if (img == null || img.getWidth() != s.size || img.getHeight() != s.size) {
                    continue;
                }
                if (!created) {
                    Files.createDirectory(destination);
                    ownedDestination.add(destination); // Before its children; cleanup removes in reverse order.
                    created = true;
                }
                Path target = destination.resolve(s.name);
                ownedDestination.add(target); // This freshly created directory is private to the take.
                Files.copy(s.file, target);
                completed.put(s, destination.getFileName() + "/" + s.name);
            } catch (IOException ex) {
                // Skins are optional; do not make a valid camera/entity capture fail on a missing PNG.
                System.err.println("[worldbridge] optional skin PNG skipped: " + ex);
            }
        }
        for (var entry : players.entrySet()) {
            List<Skin> choices = entry.getValue();
            Skin best = null;
            for (Skin s : choices) {
                if (completed.containsKey(s) && (best == null || (!best.hint.downloaded && s.hint.downloaded))) {
                    best = s;
                }
            }
            if (best != null) {
                links.put(entry.getKey(), new EntityTracks.SkinLink(completed.get(best), best.hint.model));
            }
        }
        return links;
    }

    @Override
    public void close() {
        for (Path path : owned) {
            try {
                Files.deleteIfExists(path);
            } catch (IOException e) {
                System.err.println("[worldbridge] could not clean temporary skin snapshot: " + e);
            }
        }
        if (scratch != null) {
            try {
                Files.deleteIfExists(scratch);
            } catch (IOException e) {
                System.err.println("[worldbridge] could not clean temporary skin folder: " + e);
            }
        }
    }

    private record Hint(Identifier path, String model, boolean downloaded) {}
    private record Skin(Hint hint, String name, Path file, int size) {}
}

