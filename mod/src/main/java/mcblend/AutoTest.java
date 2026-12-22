package mcblend;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import net.fabricmc.fabric.impl.command.client.ClientCommandInternals;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.TitleScreen;
import net.minecraft.core.BlockPos;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.Difficulty;
import net.minecraft.world.flag.FeatureFlags;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.LevelSettings;
import net.minecraft.world.level.WorldDataConfiguration;
import net.minecraft.world.level.gamerules.GameRules;
import net.minecraft.world.level.levelgen.WorldOptions;
import net.minecraft.world.level.levelgen.presets.WorldPresets;

/**
 * Dev-only automation driven by -Dmcblend.autotest=live|replay|scale_live|scale_replay.
 * live/replay: flat verification scene + export (optionally via a short Flashback recording).
 * scale_*: normal terrain, 256x96x256 region around the player, export (optionally via Flashback replay).
 */
public final class AutoTest {
    private static final String WORLD_FLAT = "mcblend_autotest";
    private static final String WORLD_SCALE = "mcblend_scale";
    private static final String FB = "com.moulberry.flashback.Flashback";
    private static final String PREFIX = "[worldbridge-autotest] ";
    private static String mode;
    private static boolean scaleMode;
    private static boolean replayMode;
    private static boolean cameraMode;
    private static boolean existingReplayMode;
    private static boolean fluidsMode;
    private static boolean shotMode;
    private static int camStartTick = 5;
    private static int camEndTick = 110;
    private static double camSX, camSY, camSZ, camEX, camEY, camEZ;
    private static float camSYaw, camSPitch, camSRoll, camEYaw, camEPitch, camERoll;
    private static boolean initialized;
    private static boolean inTick;
    private static int state;
    private static int stateTicks;
    private static BlockPos origin;
    private static BlockPos minPos;
    private static BlockPos maxPos;
    private static boolean exportDone;
    private static Path exportPath;
    private static Path exportRoot;
    private static Set<Path> knownExports = Set.of();
    private static int exportPollTicks;
    private static Path replayZip;
    private static Set<Path> knownReplayZips = Set.of();
    private static long lastZipSize = -1;
    private static int lastZipStable;
    private static boolean failed;
    private static String failureMessage;
    private static Class<?> fbClass;

    private AutoTest() {
    }

    public static void tick(Minecraft mc) {
        if (inTick) {
            return;
        }
        inTick = true;
        try {
        if (!initialized) {
            initialized = true;
            mode = System.getProperty("mcblend.autotest", "").trim();
            if (!mode.equals("live") && !mode.equals("replay") && !mode.equals("scale_live") && !mode.equals("scale_replay")
                && !mode.equals("cmdtest") && !mode.equals("camera") && !mode.equals("camera_replay") && !mode.equals("fluids") && !mode.equals("shot") && !mode.equals("shot_reuse") && !mode.equals("shot_wide")) {
                mode = null;
            } else {
                scaleMode = mode.startsWith("scale");
                existingReplayMode = mode.equals("camera_replay");
                fluidsMode = mode.equals("fluids");
                shotMode=mode.equals("shot")||mode.equals("shot_reuse")||mode.equals("shot_wide");
                replayMode = mode.endsWith("replay") || existingReplayMode;
                cameraMode = mode.equals("camera") || existingReplayMode || fluidsMode || shotMode;
                exportRoot = mc.gameDirectory.toPath().resolve("worldbridge_export");
                log("mode=" + mode + " scale=" + scaleMode + " replay=" + replayMode + " camera=" + cameraMode
                    + " existingReplay=" + existingReplayMode);
            }
        }
        if (mode == null) {
            return;
        }
        stateTicks++;
        if(shotMode && mc.level!=null && mc.screen!=null && mc.screen.isPauseScreen())mc.setScreen(null);
        int timeout = switch (state) {
            case 0, 5, 6, 40 -> 3600;
            case 1 -> scaleMode ? 2400 : 600;
            default -> 1200;
        };
        if (stateTicks > timeout && state < 90) {
            fail("timeout in state " + state + " after " + stateTicks + " ticks");
        }
        if (failed || state >= 90) {
            finish(mc);
            return;
        }

        try {
            switch (state) {
                case 0 -> {
                    if (mc.screen instanceof TitleScreen && mc.level == null && stateTicks > 20) {
                        if (mode.equals("shot_reuse")) {
                            replayZip=Path.of(System.getProperty("mcblend.autotestReplay"));
                            origin=new BlockPos(-13,-60,-6);
                            minPos=origin.offset(-10,-2,-10);maxPos=origin.offset(80,9,14);
                            next(6);
                        } else if (existingReplayMode) {
                            Path zip = mc.gameDirectory.toPath().resolve("flashback").resolve("replays").resolve("dev_user_replay.zip");
                            log("opening existing replay " + zip);
                            FlashbackHook.openReplayWorld(zip);
                            next(1);
                        } else {
                            createWorld(mc);
                            next(1);
                        }
                    }
                }
                case 1 -> {
                    if (existingReplayMode) {
                        if (joined(mc)) {
                            if (mc.screen != null && mc.screen.isPauseScreen()) {
                                mc.setScreen(null);
                            }
                            if (origin == null && stateTicks >= 60) {
                                origin = mc.player.blockPosition();
                                minPos = origin.offset(-64, -40, -64);
                                maxPos = origin.offset(63, 39, 63);
                                Object rs = FlashbackHook.getReplayServer();
                                Object tick = rs == null ? null : FlashbackHook.recordCall(rs, "getReplayTick");
                                log("existing replay ready player=" + origin + " yaw=" + mc.player.getYRot() + " pitch=" + mc.player.getXRot()
                                    + " replayTick=" + tick + " bounds=" + minPos + ".." + maxPos);
                            }
                            if (origin != null) {
                                int[] counts = regionChunkCounts(mc);
                                if (stateTicks % 40 == 0) {
                                    log("existing replay region chunks loaded " + counts[0] + "/" + counts[1]);
                                }
                                if (counts[0] == counts[1] || stateTicks >= 240) {
                                    next(30);
                                }
                            }
                        } else {
                            stateTicks = Math.min(stateTicks, 35);
                        }
                        break;
                    }
                    if (joined(mc)) {
                        if (scaleMode) {
                            if (origin == null) {
                                origin = mc.player.blockPosition();
                                minPos = origin.offset(-128, -72, -128);
                                maxPos = origin.offset(127, 23, 127);
                                log("scale region around player=" + origin + " bounds=" + minPos + ".." + maxPos);
                            }
                            if (stateTicks >= 40 && (stateTicks % 40 == 0 || stateTicks == 41)) {
                                int[] counts = regionChunkCounts(mc);
                                if (stateTicks == 41 || counts[0] == counts[1] || stateTicks >= 1200) {
                                    log("region chunks loaded " + counts[0] + "/" + counts[1] + " at tick " + stateTicks);
                                }
                                if (counts[0] == counts[1] || stateTicks >= 1200) {
                                    next(2);
                                }
                            }
                        } else if (stateTicks >= (fluidsMode ? 120 : 40)) {
                            buildScene(mc);
                            next(2);
                        }
                    } else {
                        stateTicks = Math.min(stateTicks, 35);
                    }
                }
                case 2 -> {
                    if (fluidsMode) {
                        if (stateTicks == 100) {
                            try {
                                FlashbackHook.startRecording();
                            } catch (Throwable t) {
                                fail("fluids start recording: " + t);
                            }
                        }
                        if (stateTicks == 105 && FlashbackHook.field("RECORDER") == null) {
                            fail("Flashback RECORDER is null after startRecordingReplay (fluids test)");
                        }
                        if (stateTicks == 110) {
                            MinecraftServer server = mc.getSingleplayerServer();
                            if (server != null) {
                                server.execute(() -> {
                                    try {
                                        ServerLevel sl = server.getLevel(Level.OVERWORLD);
                                        if (sl != null) {
                                            sl.setDayTime(6000L);
                                            sl.setWeatherParameters(0, 6000, true, true);
                                            log("set dayTime=6000 and raining/thundering on server");
                                        }
                                    } catch (Throwable t) {
                                        log("set weather failed: " + t);
                                    }
                                });
                            }
                        }
                        if (stateTicks >= 180) {
                            knownReplayZips = listReplayZips();
                            FlashbackHook.setQuickSave();
                            FlashbackHook.finishRecording();
                            log("fluids recording finished, waiting for replay zip in " + FlashbackHook.replayFolder());
                            next(5);
                        }
                    } else if (existingReplayMode) {
                        if (stateTicks >= 20) {
                            runExportCommand("replay");
                            if (!failed) {
                                next(8);
                            }
                        }
                    } else if (stateTicks >= 60) {
                        if (mode.equals("cmdtest")) {
                            knownExports = listExportDirs();
                            exportDone = false;
                            exportPath = null;
                            exportPollTicks = 0;
                            boolean a = ClientCommandInternals.executeCommand("worldbridge pos1");
                            boolean b = ClientCommandInternals.executeCommand("worldbridge pos2");
                            boolean c = ClientCommandInternals.executeCommand("worldbridge export");
                            log("cmdtest pos1=" + a + " pos2=" + b + " export(noargs)=" + c);
                            if (!a || !b || !c) {
                                fail("pos1/pos2/export no-args command failed");
                            } else {
                                next(3);
                            }
                        } else {
                            runExportCommand("live");
                            if (!failed) {
                                next(3);
                            }
                        }
                    }
                }
                case 3 -> {
                    pollExport();
                    if (exportDone) {
                        log("live export done: " + exportPath + " " + manifestStats(exportPath));
                        if (mode.equals("cmdtest")) {
                            next(10);
                        } else {
                            next(cameraMode || replayMode ? 4 : 9);
                        }
                    } else {
                        checkExportFailed();
                    }
                }
                case 10 -> {
                    if (stateTicks == 1) {
                        knownExports = listExportDirs();
                        exportDone = false;
                        exportPath = null;
                        exportPollTicks = 0;
                        boolean ok = ClientCommandInternals.executeCommand("worldbridge export_radius 4");
                        log("cmdtest export_radius 4 = " + ok);
                        if (!ok) {
                            fail("export_radius command failed");
                        } else {
                            next(11);
                        }
                    }
                }
                case 11 -> {
                    pollExport();
                    if (exportDone) {
                        log("radius export done: " + exportPath + " " + manifestStats(exportPath));
                        next(12);
                    } else {
                        checkExportFailed();
                    }
                }
                case 12 -> {
                    if (stateTicks == 1) {
                        knownExports = listExportDirs();
                        exportDone = false;
                        exportPath = null;
                        exportPollTicks = 0;
                        boolean ok = ClientCommandInternals.executeCommand("worldbridge export 1000 -61 1000 1015 -50 1015");
                        log("cmdtest unloaded-chunks export = " + ok);
                        if (!ok) {
                            fail("unloaded-chunks command failed");
                        } else {
                            next(13);
                        }
                    }
                }
                case 13 -> {
                    pollExport();
                    if (exportDone) {
                        log("unloaded export done: " + exportPath + " " + manifestStats(exportPath));
                        try {
                            JsonObject root = JsonParser.parseString(Files.readString(exportPath.resolve("manifest.json"))).getAsJsonObject();
                            log("unloaded skipped_sections=" + root.getAsJsonArray("skipped_sections").size()
                                + " chunks=" + root.getAsJsonArray("chunks").size());
                        } catch (Throwable t) {
                            log("unloaded manifest read failed: " + t);
                        }
                        next(9);
                    } else {
                        checkExportFailed();
                    }
                }
                case 4 -> {
                    if (cameraMode) {
                        cameraRecordTick(mc);
                    } else {
                        if (stateTicks == 1) {
                            fbCall("startRecordingReplay");
                        }
                        if (stateTicks == 5 && fbField("RECORDER") == null) {
                            fail("Flashback RECORDER is null after startRecordingReplay (incompatible mods or recording refused)");
                            return;
                        }
                        if (stateTicks >= 100) {
                            knownReplayZips = listReplayZips();
                            setQuickSave();
                            fbCall("finishRecordingReplay");
                            log("recording finished, waiting for new replay zip in " + replayFolder());
                            next(5);
                        }
                    }
                }
                case 5 -> {
                    Path candidate = findNewReplayZip();
                    if (candidate != null) {
                        replayZip = candidate;
                        next(6);
                    }
                }
                case 6 -> {
                    if (stateTicks == 1) {
                        log("opening replay " + replayZip);
                        fbCall("openReplayWorld", Path.class, replayZip);
                    }
                    boolean inReplay = Boolean.TRUE.equals(fbCall("isInReplay"));
                    if (stateTicks % 40 == 0) {
                        log("state6: inReplay=" + inReplay + " level=" + (mc.level == null ? "null" : mc.level.getClass().getName())
                            + " player=" + (mc.player != null) + " screen=" + (mc.screen == null ? "null" : mc.screen.getClass().getName())
                            + " paused=" + mc.isPaused());
                    }
                    if (inReplay && mc.screen != null && mc.screen.isPauseScreen()) {
                        log("closing pause screen " + mc.screen.getClass().getName());
                        mc.setScreen(null);
                    }
                    if (inReplay && joined(mc) && stateTicks >= 40) {
                        if (scaleMode) {
                            int[] counts = regionChunkCounts(mc);
                            if (stateTicks % 80 == 0) {
                                log("replay region chunks loaded " + counts[0] + "/" + counts[1]);
                            }
                            if (counts[0] == counts[1] || stateTicks >= 600) {
                                log("inside Flashback replay: level=" + mc.level.getClass().getName()
                                    + " server=" + (mc.getSingleplayerServer() == null ? "null" : mc.getSingleplayerServer().getClass().getName())
                                    + " regionChunks=" + counts[0] + "/" + counts[1]);
                                next(7);
                            }
                        } else {
                            log("inside Flashback replay: level=" + mc.level.getClass().getName()
                                + " server=" + (mc.getSingleplayerServer() == null ? "null" : mc.getSingleplayerServer().getClass().getName()));
                            next(7);
                        }
                    }
                }
                case 30 -> {
                    if (stateTicks == 1) {
                        runReplayProbe(mc);
                        if (!failed) {
                            next(31);
                        }
                    }
                }
                case 31 -> {
                    Object rs = FlashbackHook.getReplayServer();
                    int tick = rs == null ? 0 : FlashbackHook.replayTick(rs);
                    int[] counts = regionChunkCounts(mc);
                    if (stateTicks % 40 == 0) {
                        log("seeked replay tick=" + tick + " regionChunks=" + counts[0] + "/" + counts[1]);
                    }
                    if (tick >= camStartTick && stateTicks >= 20 && (counts[0] == counts[1] || stateTicks >= 160)) {
                        try {
                            if (rs != null) {
                                FlashbackHook.setReplayPaused(rs, true);
                                log("paused replay at tick=" + tick + " for world export (region chunks " + counts[0] + "/" + counts[1] + ")");
                            }
                        } catch (Throwable t) {
                            log("pause replay failed: " + t);
                        }
                        next(2);
                    }
                }
                case 7 -> {
                    if(shotMode){
                        if(stateTicks==1){
                            Object rs=FlashbackHook.getReplayServer();
                            FlashbackHook.seekReplay(rs,camStartTick);
                            FlashbackHook.setReplayPaused(rs,true);
                        }
                        if(stateTicks>=35){
                            int replayRadius=mode.equals("shot_reuse")?Integer.getInteger("mcblend.autotestRadius",0):0;
                            String error=mode.equals("shot_wide")?ShotExport.startChunks(mc,128)
                                :replayRadius>0?ShotExport.startChunks(mc,Math.min(replayRadius,128)):ShotExport.start(mc,minPos,maxPos);
                            if(error!=null){fail(error);break;}
                            exportPath=WorldBridgeExport.currentOutput();
                            next(40);
                        }
                        break;
                    }
                    if (fluidsMode && stateTicks == 1) {
                        Object rs = FlashbackHook.getReplayServer();
                        if (rs == null) {
                            fail("no replay server for fluid camera setup");
                            return;
                        }
                        int total = FlashbackHook.totalReplayTicks(rs);
                        camStartTick = 5;
                        camEndTick = Math.min(Math.max(camStartTick + 10, 65), Math.max(camStartTick + 1, total - 1));
                        camSX = origin.getX() + 7.0;
                        camSY = origin.getY() + 8.0;
                        camSZ = origin.getZ() + 18.0;
                        camEX = origin.getX() + 1.0;
                        camEY = origin.getY() + 10.5;
                        camEZ = origin.getZ() + 15.0;
                        camSYaw = 165.0F;
                        camSPitch = 25.0F;
                        camSRoll = 0.0F;
                        camEYaw = 205.0F;
                        camEPitch = 32.0F;
                        camERoll = 8.0F;
                        log("fluid camera ticks " + camStartTick + ".." + camEndTick + " (replay total " + total + ")");
                    }
                    if (stateTicks >= (cameraMode ? 60 : 80)) {
                        runExportCommand("replay");
                        if (!failed) {
                            next(8);
                        }
                    }
                }
                case 40 -> {
                    if(ShotExport.status().contains("Terrain ready")){
                        log("native shot ready "+exportPath);
                        next(20);
                    } else if(!ShotExport.active())fail("native shot aborted");
                }
                case 8 -> {
                    pollExport();
                    if (exportDone) {
                        log("replay export done: " + exportPath + " " + manifestStats(exportPath));
                        next(9);
                    } else {
                        checkExportFailed();
                    }
                }
                case 9 -> {
                    if (cameraMode) {
                        if (stateTicks == 1) {
                            boolean ok = ClientCommandInternals.executeCommand("worldbridge camera start 30");
                            log("cmd camera start 30 = " + ok);
                            if (!ok) {
                                fail("camera start command failed");
                            } else {
                                next(20);
                            }
                        }
                    } else if (stateTicks >= 20) {
                        next(100);
                    }
                }
                case 20 -> {
                    if (cameraMode) {
                        if (stateTicks == 1) {
                            runCameraVideoExport(mc);
                            next(21);
                        }
                    } else {
                        next(100);
                    }
                }
                case 21 -> {
                    if (cameraMode) {
                        if (stateTicks >= (shotMode?10:1)) {
                            boolean ok;
                            if(shotMode){
                                try{ShotExport.finish(mc);ok=true;}
                                catch(java.io.IOException ex){if(stateTicks<120&&ex.getMessage().contains("Wait until"))return;fail("shot finish: "+ex);return;}
                            } else ok = ClientCommandInternals.executeCommand("worldbridge camera stop" + (exportPath == null ? "" : " " + exportPath.getFileName()));
                            log("cmd camera stop = " + ok);
                            try {
                                FlashbackHook.setExportJob(null);
                            } catch (Throwable t) {
                                log("clear EXPORT_JOB: " + t);
                            }
                            if (!ok) {
                                fail("camera stop command failed");
                            }
                            if (exportPath != null) {
                                Path cam = exportPath.resolve("camera.json");
                                log("camera.json exists=" + Files.isRegularFile(cam) + " path=" + cam);
                            }
                            next(100);
                        }
                    } else {
                        next(100);
                    }
                }
                case 22 -> {
                    if (stateTicks >= 20) {
                        next(100);
                    }
                }
                default -> {
                    if (state != 100) {
                        next(100);
                    }
                }
            }
        } catch (Throwable t) {
            fail("exception: " + t);
            t.printStackTrace();
        }
        if (state == 100) {
            finish(mc);
        }
        } finally {
            inTick = false;
        }
    }

    private static boolean joined(Minecraft mc) {
        return mc.level != null && mc.player != null && mc.screen == null
            && mc.getSingleplayerServer() != null && mc.getSingleplayerServer().isReady();
    }

    private static void createWorld(Minecraft mc) {
        String worldName = shotMode ? "mcblend_shot_"+System.currentTimeMillis() : (scaleMode ? WORLD_SCALE : WORLD_FLAT);
        GameRules rules = new GameRules(FeatureFlags.DEFAULT_FLAGS);
        if(shotMode)rules.set(GameRules.SPAWN_MOBS,false,null);
        LevelSettings settings = new LevelSettings(worldName, GameType.CREATIVE, false, (shotMode?Difficulty.NORMAL:Difficulty.PEACEFUL), true, rules,
            WorldDataConfiguration.DEFAULT);
        log("creating " + (scaleMode ? "normal terrain" : "flat") + " world '" + worldName + "'");
        if (scaleMode) {
            WorldOptions options = new WorldOptions(123456789L, true, false);
            mc.createWorldOpenFlows().createFreshLevel(worldName, settings, options,
                WorldPresets::createNormalWorldDimensions, mc.screen);
        } else {
            mc.createWorldOpenFlows().createFreshLevel(worldName, settings, WorldOptions.testWorldWithRandomSeed(),
                WorldPresets::createFlatWorldDimensions, mc.screen);
        }
    }

    private static int[] regionChunkCounts(Minecraft mc) {
        if (mc.level == null || minPos == null || maxPos == null) {
            return new int[]{0, 0};
        }
        int loaded = 0;
        int total = 0;
        for (int cz = maxPos.getZ() >> 4; cz >= (minPos.getZ() >> 4); cz--) {
            for (int cx = maxPos.getX() >> 4; cx >= (minPos.getX() >> 4); cx--) {
                total++;
                if (mc.level.getChunkSource().getChunkNow(cx, cz) != null) {
                    loaded++;
                }
            }
        }
        return new int[]{loaded, total};
    }

    private static void buildScene(Minecraft mc) {
        MinecraftServer server = mc.getSingleplayerServer();
        server.execute(() -> {
            try {
                ServerLevel level = server.getLevel(Level.OVERWORLD);
                List<ServerPlayer> players = server.getPlayerList().getPlayers();
                if (level == null || players.isEmpty()) {
                    fail("no server level or server player");
                    return;
                }
                ServerPlayer player = players.getFirst();
                // Fixed absolute origin matching the spike regression exports (random UV/model variants depend on block pos).
                origin = new BlockPos(-13, -60, -6);
                if (fluidsMode) {
                    SceneBuilder.buildFluidScene(level, origin);
                    minPos = origin.offset(-4, -2, -3);
                    maxPos = origin.offset(18, 13, 22);
                } else {
                    SceneBuilder.build(level, origin);
                    if (cameraMode) {
                        SceneBuilder.buildCameraCourse(level, origin);
                        if(shotMode){
                            SceneBuilder.buildFluidScene(level,origin.offset(-3,0,-7));
                            level.setBlock(origin.offset(3,1,2),net.minecraft.world.level.block.Blocks.CHEST.defaultBlockState(),3);
                            level.setBlock(origin.offset(4,1,2),net.minecraft.world.level.block.Blocks.ENDER_CHEST.defaultBlockState(),3);
                            level.setBlock(origin.offset(75,1,-9),net.minecraft.world.level.block.Blocks.CHEST.defaultBlockState(),3);
                            level.setBlock(origin.offset(128,1,-9),net.minecraft.world.level.block.Blocks.GOLD_BLOCK.defaultBlockState(),3);
                            var cmd=server.getCommands();var sender=server.createCommandSourceStack();
                            String sign=(origin.getX()+4)+" "+(origin.getY()+1)+" "+(origin.getZ()+4);
                            var signPos=origin.offset(4,1,4);
                            level.setBlock(signPos,net.minecraft.world.level.block.Blocks.OAK_SIGN.defaultBlockState(),3);
                            if(level.getBlockEntity(signPos) instanceof net.minecraft.world.level.block.entity.SignBlockEntity board){
                                board.setText(board.getFrontText().setMessage(0,net.minecraft.network.chat.Component.literal("MCBlend!")).setMessage(1,net.minecraft.network.chat.Component.literal("Hello World")).setMessage(2,net.minecraft.network.chat.Component.literal("1.9")).setColor(net.minecraft.world.item.DyeColor.BLUE).setHasGlowingText(true),true);
                            }
                            String piston=(origin.getX()+7)+" "+(origin.getY()+1)+" "+(origin.getZ()+3);
                            cmd.performPrefixedCommand(sender,"setblock "+piston+" minecraft:piston[facing=east]");
                            level.setBlock(origin.offset(8,1,3),net.minecraft.world.level.block.Blocks.STONE.defaultBlockState(),3);
                            level.setBlock(origin.offset(5,1,5),net.minecraft.world.level.block.Blocks.STONE.defaultBlockState(),3);
                            cmd.performPrefixedCommand(sender,"summon minecraft:item_frame "+(origin.getX()+5)+" "+(origin.getY()+1)+" "+(origin.getZ()+6)+" {Facing:3b,Item:{id:\"minecraft:apple\",count:1}}");
                            level.setBlock(origin.offset(2,1,2),net.minecraft.world.level.block.Blocks.RED_BED.defaultBlockState(),3);
                            level.setBlock(origin.offset(1,1,2),net.minecraft.world.level.block.Blocks.SHULKER_BOX.defaultBlockState(),3);
                            
                        }
                        minPos = origin.offset(-10, -2, -10);
                        maxPos = origin.offset(shotMode?80:15, 9, 14);
                    } else {
                        SceneBuilder.Bounds bounds = SceneBuilder.Bounds.around(origin);
                        minPos = bounds.min();
                        maxPos = bounds.max();
                    }
                }
                log("scene built at origin=" + origin + " player=" + player.blockPosition() + " bounds=" + minPos + ".." + maxPos);
            } catch (Throwable t) {
                fail("buildScene: " + t);
                t.printStackTrace();
            }
        });
    }

    private static double[] cameraPose(int tick) {
        double u = Math.max(0.0, Math.min(1.0, tick / 130.0));
        double cx = origin.getX() + 3.0;
        double cz = origin.getZ() + 2.0;
        double phi = Math.toRadians(-65.0 + 130.0 * u);
        double radius = 11.0;
        double camX = cx + radius * Math.sin(phi);
        double camZ = cz + radius * Math.cos(phi);
        double camY = origin.getY() + 5.5 + 1.5 * Math.sin(u * Math.PI);
        double tx = cx;
        double ty = origin.getY() + 1.5;
        double tz = cz;
        double dx = tx - camX;
        double dy = ty - camY;
        double dz = tz - camZ;
        double horiz = Math.hypot(dx, dz);
        double yaw = Math.toDegrees(Math.atan2(-dx, dz));
        double pitch = -Math.toDegrees(Math.atan2(dy, horiz));
        return new double[]{camX, camY, camZ, yaw, pitch};
    }

    private static void cameraRecordTick(Minecraft mc) {
        try {
            if (stateTicks == 1) {
                FlashbackHook.startRecording();
            }
            if (stateTicks == 5 && FlashbackHook.field("RECORDER") == null) {
                fail("Flashback RECORDER is null after startRecordingReplay (camera test)");
                return;
            }
            int animTick = stateTicks - 5;
            if (animTick >= 0 && animTick <= 135) {
                double[] pose = cameraPose(animTick);
                MinecraftServer server = mc.getSingleplayerServer();
                if (server != null) {
                    server.execute(() -> {
                        try {
                            if(shotMode&&(animTick==30||animTick==75||animTick==110)){
                                server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"time set "+(animTick==30?6000:animTick==75?13000:1000));
                            }
                            if(shotMode && (animTick==25 || animTick==45 || animTick==70 || animTick==90)){
                                String near=(origin.getX()+3)+" "+(origin.getY()+3)+" "+(origin.getZ()+2);
                                String far=(origin.getX()+12)+" "+(origin.getY()+4)+" "+(origin.getZ()-8);
                                for(String effect:new String[]{"minecraft:flame","minecraft:heart","minecraft:smoke","minecraft:dust{color:[1.0,0.2,0.3],scale:1.0}"}){
                                    server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"particle "+effect+" "+near+" 0.3 0.2 0.3 0.02 12 force");
                                    server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"particle "+effect+" "+far+" 0.2 0.2 0.2 0.01 8 force");
                                }
                            }
                            if(shotMode&&(animTick==40||animTick==55||animTick==85||animTick==100)){
                                var sl=server.getLevel(Level.OVERWORLD);
                                if(sl!=null)sl.setBlock(origin.offset(7,1,2),(animTick==40||animTick==85)?net.minecraft.world.level.block.Blocks.REDSTONE_BLOCK.defaultBlockState():net.minecraft.world.level.block.Blocks.AIR.defaultBlockState(),3);
                            }
                            if(shotMode && (animTick==35 || animTick==80)){
                                var sl=server.getLevel(Level.OVERWORLD);
                                if(sl!=null){
                                    sl.blockEvent(origin.offset(3,1,2),net.minecraft.world.level.block.Blocks.CHEST,1,animTick==35?1:0);
                                    sl.blockEvent(origin.offset(4,1,2),net.minecraft.world.level.block.Blocks.ENDER_CHEST,1,animTick==35?1:0);
                                }
                            }
                            if(shotMode && (animTick==25 || animTick==60 || animTick==100)){
                                var sl=server.getLevel(Level.OVERWORLD);
                                if(sl!=null){
                                    sl.setBlock(origin.offset(3,1,4),animTick==25 ? net.minecraft.world.level.block.Blocks.DIAMOND_BLOCK.defaultBlockState() : animTick==60 ? net.minecraft.world.level.block.Blocks.AIR.defaultBlockState() : net.minecraft.world.level.block.Blocks.GOLD_BLOCK.defaultBlockState(),3);
                                    sl.setBlock(origin.offset(128,1,-9),animTick==25 ? net.minecraft.world.level.block.Blocks.DIAMOND_BLOCK.defaultBlockState() : animTick==60 ? net.minecraft.world.level.block.Blocks.AIR.defaultBlockState() : net.minecraft.world.level.block.Blocks.GOLD_BLOCK.defaultBlockState(),3);
                                    if(animTick==25){
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"summon minecraft:pig "+(origin.getX()+2)+" "+(origin.getY()+1)+" "+(origin.getZ()+2));
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"summon minecraft:sheep "+(origin.getX()+4)+" "+(origin.getY()+1)+" "+(origin.getZ()+3));
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"summon minecraft:zombie "+(origin.getX()+5)+" "+(origin.getY()+1)+" "+(origin.getZ()+2)+" {NoAI:1b,PersistenceRequired:1b}");
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"item replace entity @e[type=minecraft:zombie,limit=1,sort=nearest] weapon.mainhand with minecraft:diamond_pickaxe");
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"item replace entity @e[type=minecraft:zombie,limit=1,sort=nearest] armor.head with minecraft:iron_helmet");
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"summon minecraft:cow "+(origin.getX()+6)+" "+(origin.getY()+1)+" "+(origin.getZ()+2)+" {NoAI:1b}");
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"summon minecraft:chicken "+(origin.getX()+6)+" "+(origin.getY()+1)+" "+(origin.getZ()+3)+" {NoAI:1b}");
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"summon minecraft:spider "+(origin.getX()+6)+" "+(origin.getY()+1)+" "+(origin.getZ()+4)+" {NoAI:1b}");
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"summon minecraft:villager "+(origin.getX()+7)+" "+(origin.getY()+1)+" "+(origin.getZ()+2)+" {NoAI:1b}");
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"item replace entity @a[limit=1] weapon.mainhand with minecraft:diamond_pickaxe");
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"enchant @a[limit=1] minecraft:efficiency 3");
                                        server.getCommands().performPrefixedCommand(server.createCommandSourceStack(),"summon minecraft:item "+(origin.getX()+3)+" "+(origin.getY()+3)+" "+(origin.getZ()+1)+" {Item:{id:\"minecraft:golden_apple\",count:1}}");
                                    }
                                }
                            }
                            List<ServerPlayer> players = server.getPlayerList().getPlayers();
                            if (!players.isEmpty()) {
                                ServerPlayer p = players.getFirst();
                                p.connection.teleport(pose[0], pose[1], pose[2], (float) pose[3], (float) pose[4]);
                            }
                        } catch (Throwable t) {
                            log("camera teleport failed: " + t);
                        }
                    });
                }
            }
            if (stateTicks >= 145) {
                knownReplayZips = listReplayZips();
                FlashbackHook.setQuickSave();
                FlashbackHook.finishRecording();
                log("camera recording finished, waiting for replay zip in " + FlashbackHook.replayFolder());
                next(5);
            }
        } catch (Throwable t) {
            fail("camera recording: " + t);
            t.printStackTrace();
        }
    }

    private static void runReplayProbe(Minecraft mc) {
        try {
            Object replayServer = FlashbackHook.getReplayServer();
            if (replayServer == null) {
                fail("no replay server for probe");
                return;
            }
            int totalTicks = FlashbackHook.totalReplayTicks(replayServer);
            Path probeDir = mc.gameDirectory.toPath().resolve("camera_probe_frames");
            deleteDirectory(probeDir);
            Files.createDirectories(probeDir);
            CameraCapture.start(30);
            Object job = FlashbackHook.createPngExportJob(probeDir, FlashbackHook.getEditorState(replayServer),
                mc.player.position(), mc.player.getYRot(), mc.player.getXRot(), 0, Math.max(1, totalTicks - 1), 2.0, 64, 36);
            FlashbackHook.setExportJob(job);
            long t0 = System.nanoTime();
            FlashbackHook.runJob(job);
            double seconds = (System.nanoTime() - t0) / 1_000_000_000.0;
            List<double[]> frames = CameraCapture.stopProbeFrames();
            FlashbackHook.setExportJob(null);
            log("replay probe finished in " + String.format("%.2f", seconds) + "s, poseFrames=" + frames.size()
                + " totalTicks=" + totalTicks);
            StringBuilder dump = new StringBuilder();
            for (double[] f : frames) {
                dump.append(String.format(java.util.Locale.ROOT, "%.3f,%.3f,%.3f,%.3f,%.4f,%.4f,%.4f,%.4f%n",
                    f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7]));
            }
            Files.writeString(mc.gameDirectory.toPath().resolve("probe_poses.csv"), dump.toString());
            if (frames.size() < 4) {
                fail("replay probe too few frames");
                return;
            }
            int span = Math.min(8, frames.size() - 1);
            int best = 0;
            int bestWraps = 0;
            double bestScore = -1.0;
            for (int i = 0; i + span < frames.size(); i++) {
                double minX = 1e18, maxX = -1e18, minY = 1e18, maxY = -1e18, minZ = 1e18, maxZ = -1e18;
                double rot = 0.0;
                int wraps = 0;
                for (int j = i; j <= i + span; j++) {
                    double[] f = frames.get(j);
                    minX = Math.min(minX, f[1]);
                    maxX = Math.max(maxX, f[1]);
                    minY = Math.min(minY, f[2]);
                    maxY = Math.max(maxY, f[2]);
                    minZ = Math.min(minZ, f[3]);
                    maxZ = Math.max(maxZ, f[3]);
                    if (j > i) {
                        double[] p = frames.get(j - 1);
                        double dyaw = Math.abs(f[4] - p[4]);
                        if (dyaw > 180.0) {
                            wraps++;
                            dyaw = 360.0 - dyaw;
                        }
                        rot += dyaw + Math.abs(f[5] - p[5]);
                    }
                }
                double score = (maxX - minX) + (maxZ - minZ) + 0.5 * (maxY - minY) + rot + wraps * 500.0;
                if (score > bestScore) {
                    bestScore = score;
                    best = i;
                    bestWraps = wraps;
                }
            }
            double minX = 1e18, maxX = -1e18, minY = 1e18, maxY = -1e18, minZ = 1e18, maxZ = -1e18;
            for (int j = best; j <= best + span; j++) {
                double[] f = frames.get(j);
                minX = Math.min(minX, f[1]);
                maxX = Math.max(maxX, f[1]);
                minY = Math.min(minY, f[2]);
                maxY = Math.max(maxY, f[2]);
                minZ = Math.min(minZ, f[3]);
                maxZ = Math.max(maxZ, f[3]);
            }
            double[] first = frames.get(best);
            double[] last = frames.get(best + span);
            camStartTick = Math.max(0, (int) Math.floor(first[0]) + 1);
            camEndTick = Math.min(totalTicks - 1, camStartTick + 75);
            if (camEndTick <= camStartTick + 5) {
                camEndTick = Math.min(totalTicks - 1, camStartTick + 50);
            }
            // Deterministic editor-camera move above the recorded camera position: pan across +-180, pitch/roll/FOV animation.
            camSX = first[1];
            camSY = first[2] + 4.0;
            camSZ = first[3];
            camEX = first[1] + 8.0;
            camEY = first[2] + 8.0;
            camEZ = first[3] + 6.0;
            camSYaw = 162.0F;
            camSPitch = 28.0F;
            camSRoll = 0.0F;
            camEYaw = 198.0F;
            camEPitch = 38.0F;
            camERoll = 12.0F;
            minPos = new BlockPos((int) Math.floor(Math.min(camSX, camEX)) - 40, (int) Math.floor(first[2]) - 50,
                (int) Math.floor(Math.min(camSZ, camEZ)) - 40);
            maxPos = new BlockPos((int) Math.ceil(Math.max(camSX, camEX)) + 40, (int) Math.ceil(first[2]) + 18,
                (int) Math.ceil(Math.max(camSZ, camEZ)) + 40);
            log("probe chose window ticks " + camStartTick + ".." + camEndTick + " wraps=" + bestWraps
                + " score=" + String.format("%.1f", bestScore) + " acting-camera bounds=" + minPos + ".." + maxPos);
            log("probe window recorded pose first=" + String.format("(%.2f,%.2f,%.2f yaw=%.2f pitch=%.2f)", first[1], first[2], first[3], first[4], first[5])
                + " last=" + String.format("(%.2f,%.2f,%.2f yaw=%.2f pitch=%.2f)", last[1], last[2], last[3], last[4], last[5]));
            log(String.format("acting camera path start=(%.2f,%.2f,%.2f yaw=%.1f pitch=%.1f roll=%.1f) end=(%.2f,%.2f,%.2f yaw=%.1f pitch=%.1f roll=%.1f)",
                camSX, camSY, camSZ, camSYaw, camSPitch, camSRoll, camEX, camEY, camEZ, camEYaw, camEPitch, camERoll));
            if (mc.level != null) {
                mc.level.tickRateManager().setFrozen(false);
                mc.level.tickRateManager().setTickRate(20.0F);
            }
            FlashbackHook.setReplayPaused(replayServer, false);
            FlashbackHook.seekReplay(replayServer, camStartTick);
        } catch (Throwable t) {
            fail("replay probe: " + t);
            t.printStackTrace();
        }
    }

    private static void deleteDirectory(Path dir) {
        if (Files.isDirectory(dir)) {
            try (var stream = Files.walk(dir)) {
                stream.sorted(java.util.Comparator.reverseOrder()).forEach(p -> {
                    try {
                        Files.delete(p);
                    } catch (Throwable ignored) {
                    }
                });
            } catch (Throwable ignored) {
            }
        }
    }

    private static void runCameraVideoExport(Minecraft mc) {
        try {
            Object replayServer = FlashbackHook.getReplayServer();
            if (replayServer == null) {
                fail("no replay server for camera video export");
                return;
            }
            Object editorState = FlashbackHook.getEditorState(replayServer);
            Path framesDir = mc.gameDirectory.toPath().resolve("camera_export_frames");
            deleteDirectory(framesDir);
            Files.createDirectories(framesDir);
            var pos = mc.player.position();
            float yaw = mc.player.getYRot();
            float pitch = mc.player.getXRot();
            int startTick = camStartTick;
            int endTick = camEndTick;
            if (existingReplayMode || fluidsMode) {
                FlashbackHook.configureCameraPath(replayServer, startTick, endTick,
                    camSX, camSY, camSZ, camSYaw, camSPitch, camSRoll,
                    camEX, camEY, camEZ, camEYaw, camEPitch, camERoll, 70.0F, 100.0F);
                log("camera export ticks " + startTick + ".." + endTick + " editor camera path + FOV 70->100, roll 0->12");
            } else {
                // Generated flat scene: keep the recorded player path and only animate FOV via the editor state.
                FlashbackHook.configureFovTrack(replayServer, startTick, endTick, 70.0F, 100.0F);
            }
            Object job = FlashbackHook.createPngExportJob(framesDir, editorState, pos, yaw, pitch, startTick, endTick, 30.0, 640, 360);
            FlashbackHook.setExportJob(job);
            long t0 = System.nanoTime();
            FlashbackHook.runJob(job);
            // runJob was invoked synchronously by the dev test. Prevent the normal
            // client tick from executing the same export job a second time.
            log("manual export returned running="+FlashbackHook.isRunning(job)+" status="+CameraCapture.shotStatus());
            if(!FlashbackHook.isRunning(job))FlashbackHook.setExportJob(null);
            double seconds = (System.nanoTime() - t0) / 1_000_000_000.0;
            long pngCount;
            try (var stream = Files.list(framesDir)) {
                pngCount = stream.filter(p -> p.getFileName().toString().endsWith(".png")).count();
            }
            log("Flashback PNG export finished in " + String.format("%.2f", seconds) + "s, pngFrames=" + pngCount
                + " dir=" + framesDir);
        } catch (Throwable t) {
            fail("camera video export: " + t);
            t.printStackTrace();
        }
    }

    private static void runExportCommand(String tag) {
        knownExports = listExportDirs();
        exportDone = false;
        exportPath = null;
        exportPollTicks = 0;
        String command = "worldbridge export " + minPos.getX() + " " + minPos.getY() + " " + minPos.getZ()
            + " " + maxPos.getX() + " " + maxPos.getY() + " " + maxPos.getZ();
        log("running /" + command + " (" + tag + ")");
        if (!ClientCommandInternals.executeCommand(command)) {
            fail("client command failed: /" + command);
        }
    }

    private static Set<Path> listExportDirs() {
        Set<Path> result = new HashSet<>();
        if (exportRoot != null && Files.isDirectory(exportRoot)) {
            try (var stream = Files.list(exportRoot)) {
                stream.filter(Files::isDirectory).forEach(result::add);
            } catch (Throwable t) {
                log("listExportDirs: " + t);
            }
        }
        return result;
    }

    private static void pollExport() {
        exportPollTicks++;
        if (exportRoot == null || !Files.isDirectory(exportRoot)) {
            return;
        }
        try (var stream = Files.list(exportRoot)) {
            for (Path dir : (Iterable<Path>) stream::iterator) {
                if (!Files.isDirectory(dir) || knownExports.contains(dir)) {
                    continue;
                }
                if (Files.isRegularFile(dir.resolve("manifest.json"))
                    && Files.isRegularFile(dir.resolve("atlas.png"))
                    && !Files.exists(dir.resolve("atlas_0.png"))) {
                    exportPath = dir;
                    exportDone = true;
                    return;
                }
            }
        } catch (Throwable t) {
            log("pollExport: " + t);
        }
    }

    private static void checkExportFailed() {
        if (exportPollTicks > 10 && !WorldBridgeExport.isBusy()) {
            fail("exporter stopped without writing manifest.json");
        }
        int limit = scaleMode ? 6000 : 400;
        if (exportPollTicks > limit) {
            fail("command export timed out after " + exportPollTicks + " ticks");
        }
    }

    private static String manifestStats(Path dir) {
        try {
            JsonObject root = JsonParser.parseString(Files.readString(dir.resolve("manifest.json"))).getAsJsonObject();
            JsonObject s = root.getAsJsonObject("stats");
            return "sections=" + s.get("sections_written").getAsInt() + "/" + s.get("sections_total").getAsInt()
                + " skipped=" + s.get("sections_skipped").getAsInt()
                + " quads=" + s.get("quads_total").getAsLong()
                + " seconds=" + s.get("export_seconds").getAsDouble()
                + " maxBatchMs=" + s.get("main_thread_max_batch_ms").getAsDouble();
        } catch (Throwable t) {
            return "manifest stats unreadable: " + t;
        }
    }

    private static void finish(Minecraft mc) {
        if (state == 101) {
            return;
        }
        state = 101;
        String status = failed ? "FAILED: " + failureMessage : "OK";
        StringBuilder sb = new StringBuilder();
        sb.append("mode=").append(mode).append('\n');
        sb.append("status=").append(status).append('\n');
        sb.append("export=").append(exportPath == null ? "" : exportPath.toAbsolutePath()).append('\n');
        sb.append("replay_zip=").append(replayZip == null ? "" : replayZip.toAbsolutePath()).append('\n');
        sb.append("origin=").append(origin == null ? "" : origin.toShortString()).append('\n');
        sb.append("min=").append(minPos == null ? "" : minPos.toShortString()).append('\n');
        sb.append("max=").append(maxPos == null ? "" : maxPos.toShortString()).append('\n');
        try {
            Path resultDir = mc.gameDirectory.toPath().resolve("worldbridge_export");
            Files.createDirectories(resultDir);
            Path resultFile = resultDir.resolve("autotest_" + mode + ".txt");
            Files.writeString(resultFile, sb.toString());
            log("wrote " + resultFile + " status=" + status);
        } catch (Throwable t) {
            log("failed to write result: " + t);
        }
        Thread watchdog = new Thread(() -> {
            try {
                Thread.sleep(8000L);
            } catch (InterruptedException ignored) {
            }
            Runtime.getRuntime().halt(0);
        }, "mcblend-autotest-exit");
        watchdog.setDaemon(true);
        watchdog.start();
        if (cameraMode) {
            log("stopping client (halt)");
            Runtime.getRuntime().halt(0);
        }
        log("stopping client");
        mc.stop();
    }

    private static void next(int s) {
        state = s;
        stateTicks = 0;
    }

    private static void fail(String message) {
        log("FAILED: " + message);
        failed = true;
        failureMessage = message;
        if (state < 90) {
            state = 100;
            stateTicks = 0;
        }
    }

    private static void log(String message) {
        System.out.println(PREFIX + message);
    }

    private static Class<?> fbClass() throws Exception {
        if (fbClass == null) {
            fbClass = Class.forName(FB);
        }
        return fbClass;
    }

    private static Object fbCall(String name) throws Exception {
        return fbCall(name, new Class<?>[0]);
    }

    private static Object fbCall(String name, Class<?> argType, Object arg) throws Exception {
        return fbCall(name, new Class<?>[]{argType}, arg);
    }

    private static Object fbCall(String name, Class<?>[] types, Object... args) throws Exception {
        Method m = fbClass().getMethod(name, types);
        return m.invoke(null, args);
    }

    private static Object fbField(String name) throws Exception {
        Field f = fbClass().getField(name);
        return f.get(null);
    }

    private static Path replayFolder() throws Exception {
        return (Path) fbCall("getReplayFolder");
    }

    private static void setQuickSave() throws Exception {
        Object config = fbCall("getConfig");
        Object controls = config.getClass().getField("recordingControls").get(config);
        controls.getClass().getField("quicksave").setBoolean(controls, true);
    }

    private static Set<Path> listReplayZips() throws Exception {
        Path folder = replayFolder();
        Set<Path> result = new HashSet<>();
        if (Files.isDirectory(folder)) {
            try (var stream = Files.list(folder)) {
                stream.filter(p -> p.getFileName().toString().endsWith(".zip")).forEach(result::add);
            }
        }
        return result;
    }

    private static Path findNewReplayZip() {
        try {
            Path folder = replayFolder();
            if (!Files.isDirectory(folder)) {
                return null;
            }
            Path newest = null;
            long newestTime = Long.MIN_VALUE;
            try (var stream = Files.list(folder)) {
                for (Path p : (Iterable<Path>) stream::iterator) {
                    String name = p.getFileName().toString();
                    if (!name.endsWith(".zip") || knownReplayZips.contains(p)) {
                        continue;
                    }
                    long size = Files.size(p);
                    long time = Files.getLastModifiedTime(p).toMillis();
                    if (size > 0 && time > newestTime) {
                        newest = p;
                        newestTime = time;
                    }
                }
            }
            if (newest == null) {
                return null;
            }
            long size = Files.size(newest);
            if (size == lastZipSize) {
                lastZipStable++;
            } else {
                lastZipSize = size;
                lastZipStable = 0;
            }
            return lastZipStable >= 4 ? newest : null;
        } catch (Throwable t) {
            log("findNewReplayZip: " + t);
            return null;
        }
    }
}



