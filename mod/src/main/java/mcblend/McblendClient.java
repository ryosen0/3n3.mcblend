package mcblend;

import com.mojang.brigadier.arguments.IntegerArgumentType;
import com.mojang.brigadier.arguments.StringArgumentType;
import java.io.IOException;
import java.nio.file.Path;
import java.util.List;
import com.mojang.brigadier.context.CommandContext;
import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.command.v2.ClientCommandManager;
import net.fabricmc.fabric.api.client.command.v2.ClientCommandRegistrationCallback;
import net.fabricmc.fabric.api.client.command.v2.FabricClientCommandSource;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.core.BlockPos;
import net.minecraft.network.chat.Component;

public class McblendClient implements ClientModInitializer {
    private static BlockPos pos1;
    private static BlockPos pos2;
    private static ClientLevel selectionLevel;

    @Override
    public void onInitializeClient() {
        ClientCommandRegistrationCallback.EVENT.register((dispatcher, registryAccess) -> {
            dispatcher.register(ClientCommandManager.literal("worldbridge")
                .then(ClientCommandManager.literal("pos1").executes(McblendClient::setPos1))
                .then(ClientCommandManager.literal("packs").executes(McblendClient::showPacks))
                .then(ClientCommandManager.literal("pos2").executes(McblendClient::setPos2))
                .then(ClientCommandManager.literal("export")
                    .executes(McblendClient::exportSelection)
                    .then(ClientCommandManager.argument("x1", IntegerArgumentType.integer())
                        .then(ClientCommandManager.argument("y1", IntegerArgumentType.integer())
                            .then(ClientCommandManager.argument("z1", IntegerArgumentType.integer())
                                .then(ClientCommandManager.argument("x2", IntegerArgumentType.integer())
                                    .then(ClientCommandManager.argument("y2", IntegerArgumentType.integer())
                                        .then(ClientCommandManager.argument("z2", IntegerArgumentType.integer())
                                            .executes(McblendClient::exportExplicit))))))))
                .then(ClientCommandManager.literal("export_radius")
                    .then(ClientCommandManager.argument("r", IntegerArgumentType.integer(0, 4096))
                        .executes(McblendClient::exportRadius)))
                .then(ClientCommandManager.literal("shot")
                    .executes(McblendClient::shotStatus)
                    .then(ClientCommandManager.literal("start")
                        .executes(ctx -> startShot(ctx, null))
                        .then(ClientCommandManager.argument("radius", IntegerArgumentType.integer(1, 96))
                            .executes(ctx -> startShot(ctx, IntegerArgumentType.getInteger(ctx, "radius")))))
                    .then(ClientCommandManager.literal("start_chunks")
                        .executes(ctx -> startShotChunks(ctx,null))
                        .then(ClientCommandManager.argument("radius_chunks", IntegerArgumentType.integer(1,TerrainLodPlan.MAX_RADIUS))
                            .executes(ctx -> startShotChunks(ctx,IntegerArgumentType.getInteger(ctx,"radius_chunks")))))
                    .then(ClientCommandManager.literal("status").executes(McblendClient::shotStatus))
                    .then(ClientCommandManager.literal("finish").executes(McblendClient::finishShot))
                    .then(ClientCommandManager.literal("retry").executes(McblendClient::retryShot))
                    .then(ClientCommandManager.literal("take").executes(McblendClient::takeShot))
                    .then(ClientCommandManager.literal("cancel").executes(McblendClient::cancelShot)))
                .then(ClientCommandManager.literal("camera")
                    .then(ClientCommandManager.literal("start")
                        .executes(ctx -> startCamera(ctx, CameraCapture.DEFAULT_FPS))
                        .then(ClientCommandManager.argument("fps", IntegerArgumentType.integer(1, 240))
                            .executes(ctx -> startCamera(ctx, IntegerArgumentType.getInteger(ctx, "fps")))))
                    .then(ClientCommandManager.literal("stop")
                        .executes(ctx -> stopCamera(ctx, null))
                        .then(ClientCommandManager.argument("export_folder", StringArgumentType.word())
                            .executes(ctx -> stopCamera(ctx, StringArgumentType.getString(ctx, "export_folder")))))));
        });

        ClientTickEvents.END_CLIENT_TICK.register(mc -> {
            resetSelectionIfNeeded(mc.level);
            WorldBridgeExport.tick(mc);
            ShotExport.tick(mc);
            FlashbackBlenderExport.tick(mc);
            AutoTest.tick(mc);
        });
    }

    private static int showPacks(CommandContext<FabricClientCommandSource> ctx) {
        List<String> ids=WorldBridgeExport.activePackIds(Minecraft.getInstance());
        return feedback(ctx,ids.isEmpty() ? "No selected pack IDs available."
            : "Active resource packs (low to high priority): "+String.join(", ",ids)
                + ". A shot saves the resolved texture atlas, not the pack ZIPs.");
    }

    private static int setPos1(CommandContext<FabricClientCommandSource> ctx) {
        Minecraft mc = Minecraft.getInstance();
        if (mc.player == null) {
            return 0;
        }
        resetSelectionIfNeeded(mc.level);
        pos1 = mc.player.blockPosition();
        ctx.getSource().sendFeedback(Component.literal("worldbridge: pos1 = " + pos1.toShortString()));
        return 1;
    }

    private static int setPos2(CommandContext<FabricClientCommandSource> ctx) {
        Minecraft mc = Minecraft.getInstance();
        if (mc.player == null) {
            return 0;
        }
        resetSelectionIfNeeded(mc.level);
        pos2 = mc.player.blockPosition();
        ctx.getSource().sendFeedback(Component.literal("worldbridge: pos2 = " + pos2.toShortString()));
        return 1;
    }

    private static int exportSelection(CommandContext<FabricClientCommandSource> ctx) {
        resetSelectionIfNeeded(Minecraft.getInstance().level);
        if (pos1 == null || pos2 == null) {
            ctx.getSource().sendFeedback(Component.literal("worldbridge: set pos1 and pos2 first (or pass coordinates)"));
            return 0;
        }
        return startExport(ctx, pos1, pos2);
    }

    private static int exportExplicit(CommandContext<FabricClientCommandSource> ctx) {
        BlockPos a = new BlockPos(
            IntegerArgumentType.getInteger(ctx, "x1"),
            IntegerArgumentType.getInteger(ctx, "y1"),
            IntegerArgumentType.getInteger(ctx, "z1"));
        BlockPos b = new BlockPos(
            IntegerArgumentType.getInteger(ctx, "x2"),
            IntegerArgumentType.getInteger(ctx, "y2"),
            IntegerArgumentType.getInteger(ctx, "z2"));
        return startExport(ctx, a, b);
    }

    private static int exportRadius(CommandContext<FabricClientCommandSource> ctx) {
        Minecraft mc = Minecraft.getInstance();
        if (mc.player == null || mc.level == null) {
            return 0;
        }
        int r = IntegerArgumentType.getInteger(ctx, "r");
        BlockPos center = mc.player.blockPosition();
        BlockPos a = new BlockPos(center.getX() - r, mc.level.getMinY(), center.getZ() - r);
        BlockPos b = new BlockPos(center.getX() + r, mc.level.getMaxY(), center.getZ() + r);
        return startExport(ctx, a, b);
    }

    private static int startCamera(CommandContext<FabricClientCommandSource> ctx, int fps) {
        if (ShotExport.active()) {
            return error(ctx, "A paired shot is active. Use /worldbridge shot status, finish or cancel.");
        }
        if (CameraCapture.isActive()) {
            ctx.getSource().sendFeedback(Component.literal("worldbridge: camera capture already active (use /worldbridge camera stop)"));
            return 0;
        }
        CameraCapture.start(fps);
        ctx.getSource().sendFeedback(Component.literal(
            "worldbridge: camera capture started (target fps " + fps + "; Flashback export frames are used when an export runs)"));
        return 1;
    }

    private static int stopCamera(CommandContext<FabricClientCommandSource> ctx, String exportFolder) {
        if (ShotExport.active()) {
            return error(ctx, "Use /worldbridge shot finish for the active paired shot.");
        }
        if (!CameraCapture.isActive()) {
            ctx.getSource().sendFeedback(Component.literal("worldbridge: camera capture is not active"));
            return 0;
        }
        java.nio.file.Path file;
        try {
            file = CameraCapture.stopAndWrite(Minecraft.getInstance(), exportFolder);
        } catch (IOException e) {
            ctx.getSource().sendError(Component.literal("worldbridge: " + e.getMessage()
                + " (capture still active; try /worldbridge camera stop)"));
            return 0;
        }
        if (file == null) {
            ctx.getSource().sendFeedback(Component.literal("worldbridge: camera capture stopped with no frames"));
            return 0;
        }
        ctx.getSource().sendFeedback(Component.literal("worldbridge: camera written to " + file));
        return 1;
    }

    private static void resetSelectionIfNeeded(ClientLevel level) {
        if (selectionLevel != level) {
            pos1 = null;
            pos2 = null;
            selectionLevel = level;
        }
    }

    private static int startShot(CommandContext<FabricClientCommandSource> ctx, Integer radius) {
        Minecraft mc = Minecraft.getInstance();
        if (mc.level == null) {
            return error(ctx, "Open a Flashback replay first.");
        }
        resetSelectionIfNeeded(mc.level);
        BlockPos a = pos1, b = pos2;
        if (radius != null) {
            BlockPos center = BlockPos.containing(mc.gameRenderer.getMainCamera().position());
            int y = Math.max(mc.level.getMinY(), Math.min(mc.level.getMaxY(), center.getY()));
            a = new BlockPos(center.getX() - radius, Math.max(mc.level.getMinY(), y - radius), center.getZ() - radius);
            b = new BlockPos(center.getX() + radius, Math.min(mc.level.getMaxY(), y + radius), center.getZ() + radius);
        } else if (a == null || b == null) {
            return error(ctx, "Set pos1 and pos2, or try /worldbridge shot start 32 around the camera.");
        }
        String result = ShotExport.start(mc, a, b);
        return result == null ? feedback(ctx, ShotExport.status()) : error(ctx, result);
    }

    private static int startShotChunks(CommandContext<FabricClientCommandSource> ctx, Integer radius) {
        String result=ShotExport.startChunks(Minecraft.getInstance(),radius);
        return result==null ? feedback(ctx,ShotExport.status()) : error(ctx,result);
    }

    private static int shotStatus(CommandContext<FabricClientCommandSource> ctx) {
        return feedback(ctx, ShotExport.status());
    }

    private static int finishShot(CommandContext<FabricClientCommandSource> ctx) {
        try {
            Path manifest = ShotExport.finish(Minecraft.getInstance());
            ctx.getSource().sendFeedback(ShotExport.resultMessage(manifest));
            return 1;
        } catch (IOException e) {
            return error(ctx, e.getMessage());
        }
    }

    private static int retryShot(CommandContext<FabricClientCommandSource> ctx) {
        String result = ShotExport.retry(Minecraft.getInstance());
        return result == null ? feedback(ctx, ShotExport.status()) : error(ctx, result);
    }

    private static int takeShot(CommandContext<FabricClientCommandSource> ctx) {
        String result = ShotExport.take(Minecraft.getInstance());
        return result == null ? feedback(ctx, ShotExport.status()) : error(ctx, result);
    }

    private static int cancelShot(CommandContext<FabricClientCommandSource> ctx) {
        return ShotExport.cancel("Shot canceled by user.")
            ? feedback(ctx, "Shot canceled. Existing exports were not changed.") : error(ctx, "No active shot.");
    }

    private static int feedback(CommandContext<FabricClientCommandSource> ctx, String text) {
        ctx.getSource().sendFeedback(Component.literal("worldbridge: " + text));
        return 1;
    }

    private static int error(CommandContext<FabricClientCommandSource> ctx, String text) {
        ctx.getSource().sendError(Component.literal("worldbridge: " + text));
        return 0;
    }

    private static int startExport(CommandContext<FabricClientCommandSource> ctx, BlockPos a, BlockPos b) {
        Minecraft mc = Minecraft.getInstance();
        if (ShotExport.active()) {
            return error(ctx, "Finish or cancel the current shot before starting another terrain export.");
        }
        String error = WorldBridgeExport.start(mc, a, b);
        if (error != null) {
            ctx.getSource().sendFeedback(Component.literal("worldbridge: " + error));
            return 0;
        }
        int sx = Math.abs(a.getX() - b.getX()) + 1;
        int sy = Math.abs(a.getY() - b.getY()) + 1;
        int sz = Math.abs(a.getZ() - b.getZ()) + 1;
        ctx.getSource().sendFeedback(Component.literal(
            "worldbridge: export started (" + sx + "x" + sy + "x" + sz + " blocks); progress in action bar"));
        return 1;
    }
}
