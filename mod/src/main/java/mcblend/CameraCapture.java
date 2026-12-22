package mcblend;

import java.io.BufferedWriter;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import net.minecraft.client.Camera;
import net.minecraft.client.Minecraft;
import net.minecraft.network.chat.Component;
import net.minecraft.util.Mth;
import net.minecraft.world.phys.Vec3;
import net.minecraft.world.entity.player.PlayerSkin;
import org.joml.Matrix3f;
import org.joml.Matrix4f;
import org.joml.Quaternionf;
import org.joml.Vector3f;

/** Samples the final rendered camera (position, orientation, vertical FOV, replay timeline time) into camera.json. */
public final class CameraCapture {
    public static final int DEFAULT_FPS = 30;
    private static final double TICKS_PER_SECOND = 20.0;
    private static final DateTimeFormatter TIMESTAMP = DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss");

    private static boolean active;
    private static int targetFps = DEFAULT_FPS;
    private static float lastFov = Float.NaN;
    private static float lastPartialTick;
    private static final List<Frame> playbackFrames = new ArrayList<>();
    private static final List<Frame> exportFrames = new ArrayList<>();
    private static ExportMeta exportMeta;
    private static String playedSource = "replay";
    private static final ShotFrameBuffer<Frame> shotFrames = new ShotFrameBuffer<>();
    private static String shotId;
    private static Object exportMetaJob;

    private CameraCapture() {
    }

    public static boolean isActive() {
        return active;
    }

    public static void start(int fps) {
        active = true;
        targetFps = Math.max(1, Math.min(240, fps));
        playbackFrames.clear();
        exportFrames.clear();
        exportMeta = null;
        exportMetaJob = null;
        shotId = null;
        shotFrames.clear();
        EntityCapture.stop();
        WorldBridgeExport.cancelBlockMotion();
        ModelMeshCapture.stop();
        ParticleCapture.stop();
        EnvironmentCapture.stop();
        lastFov = Float.NaN;
        playedSource = FlashbackHook.isInReplay() ? "replay" : "live";
    }

    static void startShot(String id) {
        start(DEFAULT_FPS);
        shotId = id;
        EntityCapture.start(id);
        WorldBridgeExport.beginBlockMotion(id);
        ModelMeshCapture.start(id);
        ParticleCapture.start(id);
        EnvironmentCapture.start(id);
    }

    static void cancelShot() {
        if (shotId != null) {
            active = false;
            exportMeta = null;
            exportMetaJob = null;
            shotId = null;
            shotFrames.clear();
            EntityCapture.stop();
            WorldBridgeExport.cancelBlockMotion();
            ModelMeshCapture.stop();
        ParticleCapture.stop();
        EnvironmentCapture.stop();
        }
    }

    static String shotStatus() {
        Object job = shotFrames.owner();
        if (job == null) {
            return "Terrain ready: start one video/PNG export using Flashback's Export button.";
        }
        if (FlashbackHook.isRunning(job)) {
            return "Capturing Flashback output: " + shotFrames.size() + " frames so far.";
        }
        int expected = FlashbackHook.exportExpectedFrames(job);
        return shotFrames.complete(expected)
            ? "Captured " + expected + " frames. Run /worldbridge shot finish to save."
            : "Flashback did not finish cleanly (" + shotFrames.size() + "/" + expected + " frames). "
              + "Use /worldbridge shot retry and export again.";
    }

    static Path finishShot(Minecraft mc, String folder) throws IOException {
        if (shotId == null) {
            throw new IOException("Shot capture is not active");
        }
        Object job = shotFrames.owner();
        if (job == null) {
            throw new IOException("No output frames yet. Export one shot in Flashback 0.39.10 first");
        }
        if (FlashbackHook.isRunning(job)) {
            throw new IOException("Wait until Flashback finishes rendering");
        }
        int expected = FlashbackHook.exportExpectedFrames(job);
        if (!shotFrames.complete(expected) || exportMeta == null
            || !Double.isFinite(exportMeta.fps) || exportMeta.fps < 1 || exportMeta.fps > 240
            || exportMeta.width <= 0 || exportMeta.height <= 0) {
            throw new IOException("Camera export was incomplete or unsupported. Use /worldbridge shot retry");
        }
        Path root = mc.gameDirectory.toPath().resolve("worldbridge_export");
        Path out = CapturePaths.checkedExportFolder(root, folder);
        if (!shotId.equals(readShotId(out))) {
            throw new IOException("Target shot manifest changed or is not the original snapshot");
        }
        List<Frame> frames = shotFrames.frames();
        Path file = writeReserved(out, "replay", "flashback_export", exportMeta.fps, exportMeta.aspect,
            exportMeta.width, exportMeta.height, exportMeta.startTick, exportMeta.endTick, frames, shotId);
        String entityWarning = EntityCapture.warning(frames.size());
        if (entityWarning != null && mc.player != null) {
            mc.player.displayClientMessage(Component.literal("WorldBridge: entity tracks are partial: " + entityWarning), false);
        }
        String blockWarning=WorldBridgeExport.publishBlockMotion(file,frames.size(),exportMeta.fps);
        if(blockWarning!=null && mc.player!=null)mc.player.displayClientMessage(Component.literal("WorldBridge: block tracks partial: "+blockWarning),false);
        String modelWarning=ModelMeshCapture.publish(file,frames.size(),exportMeta.fps);
        if(modelWarning!=null && mc.player!=null)mc.player.displayClientMessage(Component.literal("WorldBridge: real mob bodies partial: "+modelWarning),false);
        String particleWarning=ParticleCapture.publish(file,frames.size(),exportMeta.fps);
        if(particleWarning!=null&&mc.player!=null)mc.player.displayClientMessage(Component.literal("WorldBridge: "+particleWarning),false);
        String envWarning=EnvironmentCapture.publish(file,frames.size(),exportMeta.fps);
        if(envWarning!=null&&mc.player!=null)mc.player.displayClientMessage(Component.literal("WorldBridge: "+envWarning),false);
        cancelShot();
        return file;
    }

    /** Clear the last candidate before each top-level render (including overlay-only renders). */
    public static void onGameRenderStart() {
        if (active && shotId != null) {
            shotFrames.resetPending();
            EntityCapture.beginRender();
            Object job=FlashbackHook.currentExportJob();
            boolean accept=job!=null&&FlashbackHook.isRunning(job)&&shotFrames.candidateAllowed(job);
            ModelMeshCapture.beginRender(accept);
            ParticleCapture.beginRender(accept);
        }
    }

    /** Receives only skin choices resolved by vanilla when extracting an avatar for rendering. */
    public static void onAvatarSkinResolved(UUID player, PlayerSkin skin) {
        if (active && shotId != null) {
            EntityCapture.noteRenderSkin(player, skin);
        }
    }

    /** Called only by Flashback's output-frame hook, not by normal client renders. */
    public static void onFlashbackFrameCommitted(Object job) {
        if (active && shotId != null) {
            int before = shotFrames.size();
            shotFrames.commit(job);
            if (shotFrames.size() == before + 1) {
                EntityCapture.sample(Minecraft.getInstance(), before, lastPartialTick);
                WorldBridgeExport.sampleBlockMotion(Minecraft.getInstance(),before);
                WorldBridgeExport.sampleOffscreenBlockModels(Minecraft.getInstance(),Math.max(0,Math.min(1,lastPartialTick)));
                ModelMeshCapture.commit(before);
                ParticleCapture.commit(before);
                EnvironmentCapture.sample(Minecraft.getInstance(),before,lastPartialTick);
            }
        }
    }

    private static String readShotId(Path folder) throws IOException {
        try (var lines = Files.lines(folder.resolve("manifest.json"), StandardCharsets.UTF_8)) {
            // Generated manifests write the optional shot ID near the header before the section data.
            for (String line : (Iterable<String>) lines.limit(16)::iterator) {
                String candidate = line.trim();
                if (candidate.startsWith("\"shot_id\":")) {
                    int open = candidate.indexOf('"', candidate.indexOf(':') + 1);
                    int close = candidate.indexOf('"', open + 1);
                    if (open < 0 || close <= open + 1) {
                        throw new IOException("Invalid shot ID in the manifest");
                    }
                    return candidate.substring(open + 1, close);
                }
            }
        }
        return null;
    }

    public static void setFrameFov(float fov, float partialTick) {
        lastFov = fov;
        lastPartialTick = partialTick;
    }

    /** Called at the head of GameRenderer.renderLevel (before the frame is drawn). */
    public static void onRenderFrame(Minecraft mc, Camera camera, Matrix4f viewRotation) {
        if (!active || mc.level == null || Float.isNaN(lastFov)) {
            return;
        }
        Object exportJob = FlashbackHook.currentExportJob();
        boolean exporting = exportJob != null && FlashbackHook.isRunning(exportJob);
        if (shotId != null && (!exporting || !shotFrames.candidateAllowed(exportJob))) {
            return;
        }
        Matrix3f m3 = viewRotation.get3x3(new Matrix3f());
        Quaternionf viewQ = m3.getNormalizedRotation(new Quaternionf());
        Quaternionf camQ = viewQ.conjugate(new Quaternionf());
        Vector3f euler = camQ.getEulerAnglesYXZ(new Vector3f());
        float yaw = Mth.wrapDegrees(180.0F - (float) Math.toDegrees(euler.y));
        float pitch = -(float) Math.toDegrees(euler.x);
        float roll = (float) Math.toDegrees(euler.z);
        Vec3 pos = camera.position();

        if (exporting) {
            if (shotId == null && FlashbackHook.extraDummyFrames(exportJob) > 0) {
                return;
            }
            if (mc.screen != null || mc.getOverlay() != null) {
                return;
            }
            if (exportMeta == null || (shotId != null && exportMetaJob != exportJob)) {
                Object settings = FlashbackHook.exportSettings(exportJob);
                if (settings == null) {
                    return;
                }
                exportMetaJob = exportJob;
                int width = FlashbackHook.exportInt(settings, "resolutionX");
                int height = FlashbackHook.exportInt(settings, "resolutionY");
                exportMeta = new ExportMeta(
                    FlashbackHook.exportInt(settings, "startTick"),
                    FlashbackHook.exportInt(settings, "endTick"),
                    FlashbackHook.exportDouble(settings, "framerate"),
                    width, height, width <= 0 || height <= 0 ? 16.0 / 9.0 : (double) width / height);
            }
            double tickDouble = exportMeta.startTick + FlashbackHook.exportRelativeTick(exportJob);
            int dayTime = (int) Math.floorMod(mc.level.getDayTime(), 24000L);
            float rain = mc.level.getRainLevel(lastPartialTick);
            float thunder = mc.level.getThunderLevel(lastPartialTick);
            Frame pose = new Frame(shotId == null ? exportFrames.size() : shotFrames.size(),
                tickDouble, pos.x, pos.y, pos.z, yaw, pitch, roll, lastFov, dayTime, rain, thunder);
            if (shotId != null) {
                if (Double.isFinite(tickDouble) && Double.isFinite(pos.x) && Double.isFinite(pos.y) && Double.isFinite(pos.z)
                    && Float.isFinite(yaw) && Float.isFinite(pitch) && Float.isFinite(roll)
                    && Float.isFinite(lastFov) && lastFov > 0 && lastFov < 180
                    && Float.isFinite(rain) && Float.isFinite(thunder)) {
                    shotFrames.sample(exportJob, pose);
                }
            } else {
                exportFrames.add(pose);
            }
            return;
        }

        double tickDouble;
        String source;
        Object replayServer = FlashbackHook.getReplayServer();
        if (replayServer != null) {
            tickDouble = FlashbackHook.partialReplayTick(replayServer);
            source = "replay";
        } else {
            tickDouble = mc.level.getGameTime() + lastPartialTick;
            source = "live";
        }
        playedSource = source;
        int dayTime = (int) Math.floorMod(mc.level.getDayTime(), 24000L);
        float rain = mc.level.getRainLevel(lastPartialTick);
        float thunder = mc.level.getThunderLevel(lastPartialTick);
        playbackFrames.add(new Frame(playbackFrames.size(), tickDouble, pos.x, pos.y, pos.z, yaw, pitch, roll, lastFov,
            dayTime, rain, thunder));
    }

    /** Writes a capture either to an explicitly chosen export or to its own folder. */
    public static Path stopAndWrite(Minecraft mc, String exportFolder) throws IOException {
        if (!active) {
            return null;
        }
        Path root = mc.gameDirectory.toPath().resolve("worldbridge_export");
        Path outDir = exportFolder == null ? null : CapturePaths.checkedExportFolder(root, exportFolder);
        if (shotId != null) {
            throw new IOException("Use /worldbridge shot finish for the active shot");
        }
        if (outDir != null && readShotId(outDir) != null) {
            throw new IOException("This terrain belongs to a paired shot; use /worldbridge shot take on the same replay");
        }
        if (exportFrames.isEmpty() && playbackFrames.isEmpty()) {
            active = false;
            return null;
        }
        List<Frame> out = new ArrayList<>();
        String source;
        String mode;
        double fps;
        double aspect;
        int width;
        int height;
        int startTick;
        int endTick;

        if (!exportFrames.isEmpty()) {
            int before = exportFrames.size();
            out.addAll(dedupeExportFrames());
            int skipped = before - out.size();
            if (skipped > 0) {
                System.out.println("[worldbridge] camera: collapsed " + skipped + " duplicate warm-up export frames");
            }
            source = "replay";
            mode = "flashback_export";
            fps = exportMeta.fps > 0 ? exportMeta.fps : DEFAULT_FPS;
            aspect = exportMeta.aspect;
            width = exportMeta.width;
            height = exportMeta.height;
            startTick = exportMeta.startTick;
            endTick = exportMeta.endTick;
        } else if (!playbackFrames.isEmpty()) {
            source = playedSource;
            mode = "playback_resampled";
            fps = targetFps;
            width = mc.getWindow().getWidth();
            height = mc.getWindow().getHeight();
            aspect = height > 0 ? (double) width / height : 16.0 / 9.0;
            double t0 = playbackFrames.getFirst().tickDouble;
            double tLast = playbackFrames.getLast().tickDouble;
            startTick = (int) Math.floor(t0 + 1e-6);
            endTick = (int) Math.floor(tLast + 1e-6);
            out = resample(playbackFrames, t0, tLast, fps);
        } else {
            return null;
        }

        if (outDir == null) {
            Files.createDirectories(root);
            outDir = Files.createTempDirectory(root, "camera_" + TIMESTAMP.format(LocalDateTime.now()) + "_");
        }
        Path file = writeReserved(outDir, source, mode, fps, aspect, width, height, startTick, endTick, out, null);
        active = false;
        exportFrames.clear();
        playbackFrames.clear();
        exportMeta = null;
        System.out.println("[worldbridge] camera.json written (" + mode + ", " + out.size() + " frames, fps=" + fps
            + ", aspect=" + aspect + ") -> " + file);
        return file;
    }

    private static Path writeReserved(Path outDir, String source, String mode, double fps, double aspect,
                                      int width, int height, int startTick, int endTick, List<Frame> frames,
                                      String pairedId) throws IOException {
        Path pending = Files.createTempFile(outDir, ".camera-", ".tmp");
        Path file = null;
        try {
            writeJson(pending, source, mode, fps, aspect, width, height, startTick, endTick, frames, pairedId);
            if (pairedId != null) {
                return EntityCapture.publishPair(outDir, pending, fps, frames.size());
            }
            file = CapturePaths.reserveCameraFile(outDir);
            try {
                Files.move(pending, file, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException unsupported) {
                Files.move(pending, file, StandardCopyOption.REPLACE_EXISTING);
            }
            return file;
        } catch (IOException | RuntimeException e) {
            try {
                if (file != null) {
                    Files.deleteIfExists(file); // Only this capture's newly reserved output.
                }
            } catch (IOException cleanup) {
                e.addSuppressed(cleanup);
            }
            try {
                Files.deleteIfExists(pending);
            } catch (IOException cleanup) {
                e.addSuppressed(cleanup);
            }
            throw e;
        }
    }

    /** Stops a probe capture and returns deduplicated export frames as {tickDouble,x,y,z,yaw,pitch,roll,fov}. */
    public static List<double[]> stopProbeFrames() {
        active = false;
        List<double[]> result = new ArrayList<>();
        List<Frame> unique = dedupeExportFrames();
        for (Frame f : unique) {
            result.add(new double[]{f.tickDouble, f.x, f.y, f.z, f.yaw, f.pitch, f.roll, f.fov});
        }
        exportFrames.clear();
        playbackFrames.clear();
        exportMeta = null;
        return result;
    }

    private static List<Frame> dedupeExportFrames() {
        List<Frame> unique = new ArrayList<>();
        for (Frame f : exportFrames) {
            if (!unique.isEmpty()) {
                Frame p = unique.getLast();
                boolean same = Math.abs(f.tickDouble - p.tickDouble) < 1e-9
                    && Math.abs(f.x - p.x) < 1e-6 && Math.abs(f.y - p.y) < 1e-6 && Math.abs(f.z - p.z) < 1e-6
                    && Math.abs(f.yaw - p.yaw) < 1e-5 && Math.abs(f.pitch - p.pitch) < 1e-5
                    && Math.abs(f.roll - p.roll) < 1e-5 && Math.abs(f.fov - p.fov) < 1e-5
                    && f.dayTime == p.dayTime && Math.abs(f.rainLevel - p.rainLevel) < 1e-5
                    && Math.abs(f.thunderLevel - p.thunderLevel) < 1e-5;
                if (same) {
                    continue;
                }
            }
            unique.add(new Frame(unique.size(), f.tickDouble, f.x, f.y, f.z, f.yaw, f.pitch, f.roll, f.fov,
                f.dayTime, f.rainLevel, f.thunderLevel));
        }
        return unique;
    }

    private static List<Frame> resample(List<Frame> raw, double t0, double tLast, double fps) {
        List<Frame> result = new ArrayList<>();
        double stepTicks = TICKS_PER_SECOND / fps;
        int count;
        if (tLast <= t0 + 1e-9) {
            Frame f = raw.getLast();
            result.add(new Frame(0, t0, f.x, f.y, f.z, f.yaw, f.pitch, f.roll, f.fov,
                f.dayTime, f.rainLevel, f.thunderLevel));
            return result;
        }
        count = (int) Math.floor((tLast - t0) / stepTicks + 1e-6) + 1;
        int ptr = 0;
        for (int k = 0; k < count; k++) {
            double target = t0 + k * stepTicks;
            while (ptr + 1 < raw.size() && raw.get(ptr + 1).tickDouble <= target) {
                ptr++;
            }
            Frame a = raw.get(ptr);
            Frame b = (ptr + 1 < raw.size() && raw.get(ptr + 1).tickDouble > a.tickDouble) ? raw.get(ptr + 1) : a;
            double alpha = b == a ? 0.0 : (target - a.tickDouble) / (b.tickDouble - a.tickDouble);
            alpha = Math.max(0.0, Math.min(1.0, alpha));
            double x = lerp(a.x, b.x, alpha);
            double y = lerp(a.y, b.y, alpha);
            double z = lerp(a.z, b.z, alpha);
            float yaw = Mth.wrapDegrees(a.yaw + Mth.wrapDegrees(b.yaw - a.yaw) * (float) alpha);
            float pitch = (float) lerp(a.pitch, b.pitch, alpha);
            float roll = Mth.wrapDegrees(a.roll + Mth.wrapDegrees(b.roll - a.roll) * (float) alpha);
            float fov = (float) lerp(a.fov, b.fov, alpha);
            int dayDiff = Math.floorMod(b.dayTime - a.dayTime + 12000, 24000) - 12000;
            int dayTime = Math.floorMod(Math.round(a.dayTime + dayDiff * alpha), 24000);
            float rain = (float) lerp(a.rainLevel, b.rainLevel, alpha);
            float thunder = (float) lerp(a.thunderLevel, b.thunderLevel, alpha);
            result.add(new Frame(k, target, x, y, z, yaw, pitch, roll, fov, dayTime, rain, thunder));
        }
        return result;
    }

    private static double lerp(double a, double b, double t) {
        return a + (b - a) * t;
    }

    private static float lerp(float a, float b, float t) {
        return a + (b - a) * t;
    }

    /** Writes a standalone camera or one explicitly paired to its terrain snapshot. */
    private static void writeJson(Path file, String source, String mode, double fps, double aspect, int width, int height,
                                  int startTick, int endTick, List<Frame> frames, String pairedId) throws IOException {
        try (BufferedWriter w = Files.newBufferedWriter(file, StandardCharsets.UTF_8)) {
            w.write("{\n");
            w.write("\"format\":\"wbridge-camera\",\n");
            w.write("\"version\":1,\n");
            if (pairedId != null) {
                w.write("\"shot_id\":\"" + pairedId + "\",\n");
                String dimension = EntityCapture.dimension();
                if (dimension != null) {
                    // Minecraft dimension identifiers are resource locations (restricted character set).
                    w.write("\"dimension\":\"" + dimension + "\",\n");
                }
            }
            w.write("\"source\":\"" + source + "\",\n");
            w.write("\"mode\":\"" + mode + "\",\n");
            w.write("\"fps\":" + fps + ",\n");
            w.write("\"target_fps\":" + targetFps + ",\n");
            w.write("\"frame_count\":" + frames.size() + ",\n");
            w.write("\"aspect\":" + aspect + ",\n");
            w.write("\"width\":" + width + ",\n");
            w.write("\"height\":" + height + ",\n");
            w.write("\"replay_start_tick\":" + startTick + ",\n");
            w.write("\"replay_end_tick\":" + endTick + ",\n");
            w.write("\"frames\":[\n");
            for (int i = 0; i < frames.size(); i++) {
                Frame f = frames.get(i);
                w.write("{\"frame\":" + i
                    + ",\"tick\":" + (int) Math.floor(f.tickDouble + 1e-9)
                    + ",\"time\":" + (f.tickDouble / TICKS_PER_SECOND)
                    + ",\"x\":" + f.x + ",\"y\":" + f.y + ",\"z\":" + f.z
                    + ",\"yaw\":" + f.yaw + ",\"pitch\":" + f.pitch + ",\"roll\":" + f.roll
                    + ",\"fov\":" + f.fov
                    + ",\"day_time\":" + f.dayTime
                    + ",\"rain_level\":" + f.rainLevel
                    + ",\"thunder_level\":" + f.thunderLevel + "}");
                w.write(i + 1 < frames.size() ? ",\n" : "\n");
            }
            w.write("]\n}\n");
        }
    }

    private static final class Frame {
        final int frame;
        final double tickDouble;
        final double x, y, z;
        final float yaw, pitch, roll, fov;
        final int dayTime;
        final float rainLevel, thunderLevel;

        Frame(int frame, double tickDouble, double x, double y, double z, float yaw, float pitch, float roll, float fov,
              int dayTime, float rainLevel, float thunderLevel) {
            this.frame = frame;
            this.tickDouble = tickDouble;
            this.x = x;
            this.y = y;
            this.z = z;
            this.yaw = yaw;
            this.pitch = pitch;
            this.roll = roll;
            this.fov = fov;
            this.dayTime = dayTime;
            this.rainLevel = rainLevel;
            this.thunderLevel = thunderLevel;
        }
    }

    private record ExportMeta(int startTick, int endTick, double fps, int width, int height, double aspect) {
    }
}

