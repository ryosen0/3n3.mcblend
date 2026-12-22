package mcblend;

import java.io.IOException;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.util.Mth;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.player.PlayerSkin;
import net.minecraft.world.phys.Vec3;

/** Reads the replay client's interpolated entity state only when Flashback commits a rendered frame. */
final class EntityCapture {
    private static final int SPILL_AT = 50_000;
    private static EntityTracks data;
    private static SkinCapture skins;

    private EntityCapture() {}

    static void start(String shotId) {
        stop();
        data = new EntityTracks(shotId, SPILL_AT);
        skins = new SkinCapture();
    }

    static void stop() {
        if (skins != null) {
            skins.close();
            skins = null;
        }
        if (data != null) {
            data.close();
            data = null;
        }
    }

    static void beginRender() {
        if (skins != null) {
            skins.beginRender();
        }
    }

    static void noteRenderSkin(UUID uuid, PlayerSkin skin) {
        if (skins != null) {
            skins.noteRenderSkin(uuid, skin);
        }
    }

    static String dimension() {
        return data == null ? null : data.dimension();
    }

    static String warning(int frames) {
        return data == null ? "entity capture was not started" : data.warning(frames);
    }

    static void sample(Minecraft mc, int frame, float partialTick) {
        ClientLevel level = mc.level;
        if (data == null) {
            return;
        }
        if (level == null || !Float.isFinite(partialTick)) {
            data.truncate("no replay client view was available for an output frame");
            return;
        }
        float dt = Mth.clamp(partialTick, 0.0F, 1.0F);
        if (!data.beginFrame(frame, level.dimension().identifier().toString())) {
            return;
        }
        try {
            for (Entity entity : level.entitiesForRendering()) {
                if (entity == mc.player || entity.isSpectator() || entity.isRemoved()) {
                    continue; // Do not export the Flashback viewer's synthetic spectator.
                }
                Vec3 pos = entity.getPosition(dt);
                if(!WorldBridgeExport.containsEntityInShot(pos.x,pos.y,pos.z))continue;
                if(entity instanceof net.minecraft.world.entity.player.Player)WorldBridgeExport.verifySurfacePosition(pos.x,pos.y,pos.z,"Recorded player");
                float yaw = Mth.rotLerp(dt, entity.yRotO, entity.getYRot());
                float pitch = Mth.rotLerp(dt, entity.xRotO, entity.getXRot());
                float bodyYaw = yaw, headYaw = yaw, phase = 0, speed = 0, attack = 0;
                float width = entity.getBbWidth(), height = entity.getBbHeight();
                int flags = (!entity.isInvisible() ? EntityTracks.VISIBLE : 0)
                    | (entity.onGround() ? EntityTracks.ON_GROUND : 0)
                    | (entity.isCurrentlyGlowing() ? EntityTracks.GLOWING : 0);
                if (entity instanceof LivingEntity living) {
                    bodyYaw = Mth.rotLerp(dt, living.yBodyRotO, living.yBodyRot);
                    headYaw = Mth.rotLerp(dt, living.yHeadRotO, living.yHeadRot);
                    phase = living.walkAnimation.position(dt);
                    speed = living.walkAnimation.speed(dt);
                    attack = living.getAttackAnim(dt);
                    if (living.isBaby()) {
                        flags |= EntityTracks.BABY;
                    }
                }
                float[] channels = {yaw, pitch, bodyYaw, headYaw, phase, speed, attack, width, height};
                for (float v : channels) {
                    if (!Float.isFinite(v)) {
                        data.truncate("invalid entity transform");
                        return;
                    }
                }
                if (!Double.isFinite(pos.x) || !Double.isFinite(pos.y) || !Double.isFinite(pos.z)) {
                    data.truncate("invalid entity position");
                    return;
                }
                Entity vehicle = entity.getVehicle();
                data.sample(entity.getUUID(), BuiltInRegistries.ENTITY_TYPE.getKey(entity.getType()).toString(),
                    channels, pos.x, pos.y, pos.z, entity.getPose().getSerializedName(), flags,
                    vehicle == null || vehicle == mc.player ? null : vehicle.getUUID());
                ModelMeshCapture.sampleMissing(mc,entity,dt);
                if (skins != null) {
                    skins.sample(mc, entity.getUUID());
                }
            }
            data.endFrame();
        } catch (RuntimeException e) {
            data.truncate("entity state could not be read for a rendered frame");
            System.err.println("[worldbridge] entities: " + e);
        }
    }

    /** Writes the companion data and camera as one reserved, non-overwriting take. */
    static Path publishPair(Path directory, Path stagedCamera, double fps, int frames) throws IOException {
        if (data == null) {
            throw new IOException("Entity capture was not started");
        }
        Path stagedEntities = Files.createTempFile(directory, ".entities-", ".tmp");
        Path camera = null;
        Path entities = null;
        List<Path> ownedAssets = new ArrayList<>();
        try {
            for (int n = 1; n <= 9999; n++) {
                String stem = n == 1 ? "camera" : "camera_" + n;
                Path cameraTarget = directory.resolve(stem + ".json");
                Path entityTarget = directory.resolve(stem + ".entities.json");
                Path assets = directory.resolve(stem + ".assets");
                if (Files.exists(assets, LinkOption.NOFOLLOW_LINKS)) {
                    continue;
                }
                try {
                    Files.createFile(entityTarget);
                } catch (FileAlreadyExistsException occupied) {
                    continue;
                }
                entities = entityTarget;
                try {
                    Files.createFile(cameraTarget);
                } catch (FileAlreadyExistsException occupied) {
                    Files.delete(entities);
                    entities = null;
                    continue;
                }
                camera = cameraTarget;
                var skinLinks = skins == null ? Map.<UUID, EntityTracks.SkinLink>of() : skins.copyCompleted(assets, ownedAssets);
                data.write(stagedEntities, fps, frames, skinLinks);
                moveReserved(stagedEntities, entities);
                moveReserved(stagedCamera, camera);
                return camera;
            }
            throw new IOException("Too many camera/entity takes in " + directory);
        } catch (IOException | RuntimeException e) {
            for (int i = ownedAssets.size() - 1; i >= 0; i--) {
                cleanOnFailure(ownedAssets.get(i), e);
            }
            cleanOnFailure(entities, e);
            cleanOnFailure(camera, e);
            cleanOnFailure(stagedEntities, e);
            throw e;
        }
    }

    private static void moveReserved(Path source, Path target) throws IOException {
        try {
            Files.move(source, target, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
        } catch (AtomicMoveNotSupportedException unsupported) {
            Files.move(source, target, StandardCopyOption.REPLACE_EXISTING);
        }
    }

    private static void cleanOnFailure(Path path, Exception initiatingError) {
        if (path != null) {
            try {
                Files.deleteIfExists(path);
            } catch (IOException cleanup) {
                initiatingError.addSuppressed(cleanup);
            }
        }
    }
}

