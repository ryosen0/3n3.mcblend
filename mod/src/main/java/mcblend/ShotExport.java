package mcblend;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.UUID;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.core.BlockPos;
import net.minecraft.network.chat.ClickEvent;
import net.minecraft.network.chat.Component;
import net.minecraft.network.chat.MutableComponent;
import net.minecraft.ChatFormatting;
import net.fabricmc.loader.api.FabricLoader;

/** A single replay, terrain snapshot and Flashback video export; never guesses the target folder. */
final class ShotExport {
    private static Session session;
    private static Session lastFinished;

    private ShotExport() {}

    static boolean active() {
        return session != null;
    }

    static String activeId() { return session == null ? null : session.id; }
    static boolean ready(String id) { return session != null && id != null && id.equals(session.id) && session.armed; }

    static String start(Minecraft mc, BlockPos a, BlockPos b) {
        return startInternal(mc,a,b,null,0,false);
    }

    static String startChunks(Minecraft mc, Integer requested) {
        return startChunks(mc,requested,null);
    }

    static String startChunks(Minecraft mc, Integer requested, Integer detail) {
        return startChunks(mc,requested,detail,false);
    }

    static String startChunks(Minecraft mc,Integer requested,Integer detail,boolean surface) {
        return startChunks(mc,requested,detail,surface,null);
    }

    static String startChunks(Minecraft mc,Integer requested,Integer detail,boolean surface,Integer maxColumns) {
        try {
            var settings=McblendConfig.lodSettings();
            if(detail!=null)settings=settings.withSelectedDetailRadius(detail);
            if(maxColumns!=null)settings=settings.withSelectedLoadedLimit(maxColumns);
            return startInternal(mc,null,null,settings,requested==null?settings.radius():requested,surface);
        } catch (IOException | IllegalArgumentException e) {
            return e.getMessage();
        }
    }

    private static String startInternal(Minecraft mc, BlockPos a, BlockPos b, TerrainLodPlan.Settings lod, int radius,boolean surface) {
        if (session != null) {
            return "A shot is already active. Use /worldbridge shot status, finish or cancel.";
        }
        if (WorldBridgeExport.isBusy() || CameraCapture.isActive()) {
            return "Finish the previous WorldBridge export or camera capture first.";
        }
        Object replay = FlashbackHook.getReplayServer();
        if (replay == null || mc.level == null || mc.player == null) {
            return "Open a Flashback replay and pause at the terrain frame first.";
        }
        if (!FabricLoader.getInstance().getModContainer("flashback")
            .map(mod -> mod.getMetadata().getVersion().getFriendlyString().matches("0\\.39\\.10(?:[-+].*)?"))
            .orElse(false)) {
            return "The shot workflow is verified for Flashback 0.39.10. Other versions can try /worldbridge export and /worldbridge camera.";
        }
        Integer tick = FlashbackHook.pausedReplayTick(replay);
        if (tick == null) {
            return "Pause Flashback at the terrain frame before starting a shot.";
        }
        if (FlashbackHook.currentExportJob() != null) {
            return "Wait for the current Flashback export to finish.";
        }
        String id = UUID.randomUUID().toString();
        String error;
        if (lod==null) {
            error=WorldBridgeExport.startShot(mc,a,b,id,replay,tick);
        } else {
            BlockPos camera=BlockPos.containing(mc.gameRenderer.getMainCamera().position());
            error=WorldBridgeExport.startShotWide(mc,id,replay,tick,camera,radius,lod,surface);
        }
        if (error == null) {
            session = new Session(mc.level, replay, tick, id, WorldBridgeExport.currentOutput());
        }
        return error;
    }

    /** Called after the terrain exporter has advanced one step. */
    static void tick(Minecraft mc) {
        if (lastFinished != null && !sameWorld(mc, lastFinished)) {
            lastFinished = null;
        }
        Session s = session;
        if (s == null) {
            return;
        }
        if (!sameWorld(mc, s)) {
            cancel("Shot stopped because the replay or dimension changed. Existing files are unchanged.");
            message(mc, "Shot stopped: the replay or dimension changed. Existing files are unchanged.");
            return;
        }
        if (s.armed || WorldBridgeExport.isBusy()) {
            return;
        }
        var result = WorldBridgeExport.lastShotResult(s.id);
        if (result == null || !result.success() || !Files.isRegularFile(s.folder.resolve("manifest.json"))) {
            session = null;
            message(mc, "Terrain snapshot did not complete. Pause and try /worldbridge shot start again.");
            return;
        }
        if (result.skipped() > 0 && result.wideCoverage().isEmpty()) {
            session = null;
            message(mc, "Terrain snapshot contains " + result.skipped() + " unloaded sections. "
                + "Load those chunks or use a smaller region, then start a new shot.");
            return;
        }
        if (result.quads() == 0) {
            session = null;
            message(mc, "Terrain snapshot contains no geometry. Choose a region with visible blocks.");
            return;
        }
        s.armed = true;
        s.wideCoverage = result.wideCoverage();
        if (!s.wideCoverage.isEmpty()) message(mc,s.wideCoverage);
        CameraCapture.startShot(s.id);
        if (!FlashbackBlenderExport.owns(s.id)) message(mc, "Terrain is ready. Start one video/PNG export in Flashback, "
            + "then run /worldbridge shot finish. Timeline scrubbing is safe now.");
    }

    static String status() {
        Session s = session;
        if (s == null) {
            return "No active shot. Pause a replay; use /worldbridge shot start <radius in blocks> "
                + "or /worldbridge shot start_chunks [radius in chunks] for detailed terrain + far LOD.";
        }
        if (!s.armed) {
            return "Capturing terrain at replay tick " + s.tick + ". Keep the replay paused.";
        }
        return (s.wideCoverage.isEmpty()?"":s.wideCoverage+" ")+CameraCapture.shotStatus();
    }

    static boolean cancel(String reason) {
        Session s = session;
        if (s == null) {
            return false;
        }
        WorldBridgeExport.cancelShot(s.id, reason);
        if (s.armed) {
            CameraCapture.cancelShot();
        }
        session = null;
        return true;
    }

    static String retry(Minecraft mc) {
        Session s = session;
        if (s == null || !s.armed || !sameWorld(mc, s)) {
            return "No valid terrain snapshot to reuse. Start a new shot.";
        }
        if (FlashbackHook.currentExportJob() != null) {
            return "Wait for the Flashback render to finish first.";
        }
        CameraCapture.startShot(s.id);
        return null;
    }

    static String take(Minecraft mc) {
        Session previous = lastFinished;
        if (session != null || CameraCapture.isActive() || WorldBridgeExport.isBusy()) {
            return "Finish or cancel the active capture first.";
        }
        if (previous == null || !sameWorld(mc, previous) || !Files.isRegularFile(previous.folder.resolve("manifest.json"))) {
            return "No saved shot to reuse in the current replay/dimension.";
        }
        if (FlashbackHook.currentExportJob() != null) {
            return "Wait for the Flashback render to finish first.";
        }
        session = new Session(previous.level, previous.replay, previous.tick, previous.id, previous.folder);
        session.armed = true;
        CameraCapture.startShot(session.id);
        return null;
    }

    record FinishResult(Path manifest, Path camera) {}
    static Path finish(Minecraft mc) throws IOException { return finishWithCamera(mc).manifest(); }

    static FinishResult finishWithCamera(Minecraft mc) throws IOException {
        Session s = session;
        if (s == null) {
            throw new IOException("No active shot.");
        }
        if (!sameWorld(mc, s)) {
            cancel("Replay or dimension changed.");
            throw new IOException("Replay or dimension changed. Start a new shot.");
        }
        if (!s.armed) {
            throw new IOException("Terrain snapshot is still running.");
        }
        Path camera = CameraCapture.finishShot(mc, s.folder.getFileName().toString());
        lastFinished = s;
        session = null;
        return new FinishResult(camera.getParent().resolve("manifest.json").toAbsolutePath().normalize(), camera.toAbsolutePath().normalize());
    }

    static MutableComponent resultMessage(Path manifest) {
        return Component.literal("WorldBridge shot saved. ")
            .append(Component.literal("[Copy manifest path]").withStyle(style -> style
                .withColor(ChatFormatting.AQUA)
                .withUnderlined(true)
                .withClickEvent(new ClickEvent.CopyToClipboard(manifest.toString()))))
            .append(Component.literal("  " + manifest.getParent().getFileName()));
    }

    private static boolean sameWorld(Minecraft mc, Session s) {
        return mc.level == s.level && FlashbackHook.getReplayServer() == s.replay;
    }

    private static void message(Minecraft mc, String text) {
        if (mc.player != null) {
            mc.player.displayClientMessage(Component.literal("worldbridge: " + text), false);
        }
    }

    private static final class Session {
        final ClientLevel level;
        final Object replay;
        final int tick;
        final String id;
        final Path folder;
        boolean armed;
        String wideCoverage = "";

        Session(ClientLevel level, Object replay, int tick, String id, Path folder) {
            this.level = level;
            this.replay = replay;
            this.tick = tick;
            this.id = id;
            this.folder = folder;
        }
    }
}

