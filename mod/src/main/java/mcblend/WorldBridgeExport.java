package mcblend;

import com.mojang.blaze3d.platform.TextureUtil;
import com.mojang.blaze3d.vertex.VertexConsumer;
import com.mojang.blaze3d.textures.GpuTexture;
import java.io.BufferedWriter;
import java.io.IOException;
import java.io.Writer;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Set;
import java.util.TreeMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;
import java.util.zip.Deflater;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.SharedConstants;
import net.minecraft.client.Minecraft;
import net.minecraft.client.color.block.BlockColors;
import net.minecraft.client.model.geom.builders.UVPair;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.client.renderer.BiomeColors;
import net.minecraft.client.renderer.ItemBlockRenderTypes;
import net.minecraft.client.renderer.block.BlockRenderDispatcher;
import net.minecraft.client.renderer.block.model.BakedQuad;
import net.minecraft.client.renderer.block.model.BlockModelPart;
import net.minecraft.client.renderer.block.model.BlockStateModel;
import net.minecraft.client.renderer.chunk.ChunkSectionLayer;
import net.minecraft.client.renderer.texture.TextureAtlas;
import net.minecraft.client.renderer.texture.TextureAtlasSprite;
import net.minecraft.client.resources.model.ModelBakery;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.data.AtlasIds;
import net.minecraft.network.chat.Component;
import net.minecraft.tags.FluidTags;
import net.minecraft.util.ARGB;
import net.minecraft.util.RandomSource;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.LiquidBlock;
import net.minecraft.world.level.block.RenderShape;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.material.FluidState;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.phys.Vec3;
import org.joml.Vector3fc;

/** v1 exporter: extracts block geometry section by section and writes manifest.json + chunks/*.wbc + atlas.png. */
public final class WorldBridgeExport {
    public static final String MANIFEST_VERSION = "1.1";
    public static final int WBC_VERSION = 2;
    public static final int SECTION_SIZE = 16;
    private static final int WBC_HEADER_SIZE = 24;
    private static final int MAX_WRITER_PENDING = 16;
    private static final byte[] WBC_MAGIC = {'W', 'B', 'C', '1'};
    private static final DateTimeFormatter TIMESTAMP = DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss");
    private static final RandomSource RANDOM = RandomSource.create(12345L);
    private static Job job;
    private static ShotResult shotResult;
    private static Job retainedShot;
    private static BlockMotion blockMotion;

    record ShotResult(String id, boolean success, int skipped, long quads, String wideCoverage) {}

    static ShotResult lastShotResult(String id) {
        return shotResult != null && id.equals(shotResult.id()) ? shotResult : null;
    }

    static Path currentOutput() {
        return job == null ? null : job.outDir;
    }

    static void cancelShot(String id, String reason) {
        if (job != null && id.equals(job.shotId)) {
            job.fail(reason);
            job = null;
        }
    }

    private WorldBridgeExport() {
    }

    public static boolean isBusy() {
        return job != null;
    }

    private static Integer computeWorldTick(boolean replay) {
        if (!replay) {
            return null;
        }
        Object replayServer = FlashbackHook.getReplayServer();
        return replayServer == null ? 0 : (int) Math.floor(FlashbackHook.partialReplayTick(replayServer));
    }

    public static boolean detectReplay() {
        try {
            Class<?> flashback = Class.forName("com.moulberry.flashback.Flashback");
            return Boolean.TRUE.equals(flashback.getMethod("isInReplay").invoke(null));
        } catch (Throwable ignored) {
            return false;
        }
    }

    /** Client-selected pack IDs in priority order, excluding absolute or URI-like identifiers. */
    static List<String> activePackIds(Minecraft mc) {
        return mc.getResourcePackRepository().getSelectedPacks().stream().map(pack -> pack.getId())
            .filter(id -> id != null && id.length() <= 512 && !id.isBlank()
                && !id.contains("://") && !id.contains("\\") && !id.startsWith("/") && !id.matches("^[A-Za-z]:.*")
                && !id.contains("../") && !id.chars().anyMatch(Character::isISOControl))
            .toList();
    }

    /** Starts an export; returns null on success or a user-facing error message. */
    public static String start(Minecraft mc, BlockPos a, BlockPos b) {
        return startInternal(mc, a, b, null, null, null, null,false);
    }

    static String startShot(Minecraft mc, BlockPos a, BlockPos b, String shotId, Object replay, int tick) {
        return startInternal(mc, a, b, shotId, replay, tick, null,false);
    }

    static String startShotWide(Minecraft mc, String shotId, Object replay, int tick, BlockPos camera,
                                int radius, TerrainLodPlan.Settings settings) {
        return startShotWide(mc,shotId,replay,tick,camera,radius,settings,false);
    }

    static String startShotWide(Minecraft mc,String shotId,Object replay,int tick,BlockPos camera,
                                int radius,TerrainLodPlan.Settings settings,boolean surface) {
        TerrainLodPlan.Plan plan = TerrainLodPlan.create(camera.getX() >> 4, camera.getZ() >> 4,
            radius, mc.level.getMinY(), mc.level.getMaxY(), settings,
            (x,z) -> mc.level.getChunkSource().getChunkNow(x,z)!=null);
        BlockPos a = new BlockPos((plan.cx()-plan.radius())<<4,plan.minY(),(plan.cz()-plan.radius())<<4);
        BlockPos b = new BlockPos(((plan.cx()+plan.radius())<<4)+15,plan.maxY(),((plan.cz()+plan.radius())<<4)+15);
        return startInternal(mc,a,b,shotId,replay,tick,plan,surface);
    }

    private static String startInternal(Minecraft mc, BlockPos a, BlockPos b, String shotId, Object replay, Integer tick,
                                        TerrainLodPlan.Plan wide,boolean surface) {
        if (job != null) {
            return "export already in progress";
        }
        if (mc.level == null || mc.player == null) {
            return "no client world";
        }
        BlockPos min = new BlockPos(Math.min(a.getX(), b.getX()), Math.min(a.getY(), b.getY()), Math.min(a.getZ(), b.getZ()));
        BlockPos max = new BlockPos(Math.max(a.getX(), b.getX()), Math.max(a.getY(), b.getY()), Math.max(a.getZ(), b.getZ()));
        if (min.getX() < -30_000_000 || max.getX() > 30_000_000 || min.getZ() < -30_000_000
            || max.getZ() > 30_000_000 || min.getY() < mc.level.getMinY() || max.getY() > mc.level.getMaxY()) {
            return "Region is outside world coordinates or build height";
        }
        long volume;
        try {
            volume = Math.multiplyExact(
                Math.multiplyExact((long) max.getX() - min.getX() + 1, (long) max.getY() - min.getY() + 1),
                (long) max.getZ() - min.getZ() + 1);
        } catch (ArithmeticException impossibleSize) {
            return "Region exceeds the supported size";
        }
        McblendConfig config = McblendConfig.get();
        if (wide == null && volume > config.maxRegionBlocks) {
            return "region too large (" + volume + " blocks), limit is " + config.maxRegionBlocks
                + " (config/worldbridge.properties max_region_blocks)";
        }
        if (shotId != null && wide == null) {
            int missing = 0;
            for (int z = min.getZ() >> 4; z <= max.getZ() >> 4; z++) {
                for (int x = min.getX() >> 4; x <= max.getX() >> 4; x++) {
                    if (mc.level.getChunkSource().getChunkNow(x, z) == null) {
                        missing++;
                    }
                }
            }
            if (missing > 0) {
                return missing + " chunk columns are not loaded. Load the area or choose a smaller region.";
            }
        }
        Path root = mc.gameDirectory.toPath().resolve("worldbridge_export");
        try {
            Files.createDirectories(root);
            String stamp = TIMESTAMP.format(LocalDateTime.now());
            Path outDir = reserveExport(root, shotId == null ? stamp : "shot_" + stamp);
            Job newJob = new Job(mc, mc.level, min, max, outDir, config, shotId, replay, tick, wide,surface);
            if(newJob.surfaceMode){
                var camera=mc.gameRenderer.getMainCamera().position();
                String problem=newJob.initialSurfaceProblem(camera.x,camera.y,camera.z,"Camera");
                if(problem==null)for(var actor:mc.level.entitiesForRendering()){
                    if(actor==mc.player||actor.isSpectator()||actor.isRemoved()||!(actor instanceof net.minecraft.world.entity.player.Player))continue;
                    var pos=actor.getPosition(1.0F);
                    problem=newJob.initialSurfaceProblem(pos.x,pos.y,pos.z,"Recorded player");
                    if(problem!=null)break;
                }
                if(problem!=null){Files.deleteIfExists(outDir);return problem;}
                // The envelope was sampled before the first paused fingerprint pass. Drop that
                // cache so the actual capture samples only the verified baseline.
                newJob.surfaceProfiles.clear();newJob.surfaceFloors.clear();
            }
            newJob.begin();
            job = newJob;
            System.out.println("[worldbridge] export v1 started region=" + min.toShortString() + ".." + max.toShortString()
                + " sections=" + newJob.totalSections + " sectionsPerTick=" + config.sectionsPerTick + " out=" + outDir);
            return null;
        } catch (Throwable t) {
            t.printStackTrace();
            return "failed to start export: " + t;
        }
    }

    private static Path reserveExport(Path root, String name) throws IOException {
        for (int i = 1; i <= 9999; i++) {
            try {
                return Files.createDirectory(root.resolve(i == 1 ? name : name + "-" + i));
            } catch (FileAlreadyExistsException ignored) {
                // Keep previous shots intact even when two directories have the same timestamp.
            }
        }
        throw new IOException("Too many exports at " + name);
    }

    /** Called on the client thread every tick. */
    public static void tick(Minecraft mc) {
        Job current = job;
        if (current == null) {
            return;
        }
        try {
            if (current.level != mc.level) {
                current.fail("World or dimension changed during terrain capture");
                job = null;
                return;
            }
            if (current.shotId != null) {
                Object replay = FlashbackHook.getReplayServer();
                Integer tick = FlashbackHook.pausedReplayTick(replay);
                if (replay != current.replayIdentity || !current.worldTick.equals(tick) || FlashbackHook.currentExportJob() != null) {
                    current.fail("Replay moved during terrain snapshot. Keep it paused until terrain is ready.");
                    job = null;
                    return;
                }
            }
            if (current.tick()) {
                if (current.shotId != null && shotResult != null && shotResult.success() && current.shotId.equals(shotResult.id())) {
                    retainedShot = current;
                    // No need to retain far surface samples after the initial WBC snapshot.
                    current.lodSamples.clear();
                }
                job = null;
            }
        } catch (Throwable t) {
            t.printStackTrace();
            current.fail("exception: " + t);
            job = null;
        }
    }

    private record Section(int x, int y, int z) {
        String filename() { return x+"_"+y+"_"+z+".wbc"; }
    }
    private record Change(int frame, Section section, Path temporary, int quads, int tier, int stride) {}

    static void beginBlockMotion(String shotId) {
        cancelBlockMotion();
        if (retainedShot != null && shotId.equals(retainedShot.shotId)) {
            try { blockMotion = new BlockMotion(retainedShot); }
            catch (IOException ex) { System.err.println("[worldbridge] block capture: "+ex); }
        }
    }
    static void cancelBlockMotion() {
        if (blockMotion != null) { blockMotion.cleanup(); blockMotion = null; }
    }
    public static void noteBlockChange(ClientLevel level, BlockPos pos) {
        BlockMotion b=blockMotion;
        if (b==null || b.source.level!=level || b.warning!=null) return;
        b.note(pos);
        for (Direction dir:Direction.values()) b.note(pos.relative(dir));
    }
    static String archiveValidationIssue(){
        BlockMotion b=blockMotion;
        return b!=null&&b.source.wide!=null?b.warning:null;
    }

    static void verifySurfacePosition(double x,double y,double z,String actor) {
        BlockMotion b=blockMotion;
        if(b==null||b.warning!=null||b.source.wide==null)return;
        if(!Double.isFinite(x)||!Double.isFinite(y)||!Double.isFinite(z))return;
        int sx=((int)Math.floor(x))>>4,sy=((int)Math.floor(y))>>4,sz=((int)Math.floor(z))>>4;
        var col=b.source.wide.columns().get(TerrainLodPlan.key(sx,sz));
        if(col==null||col.tier()!=0){b.warning=actor+" entered terrain without an exact source archive. Increase the Exact source archive radius.";return;}
        if(b.source.surfaceOmitted(sx,sy,sz))
            b.warning=actor+" entered uncaptured underground terrain. Re-export in Full/caves mode.";
    }

    static boolean containsEntityInShot(double x,double y,double z){
        Job j=retainedShot;
        if(j==null||!Double.isFinite(x)||!Double.isFinite(y)||!Double.isFinite(z))return false;
        if(x<j.min.getX()-2||x>j.max.getX()+3||y<j.min.getY()-2||y>j.max.getY()+3||z<j.min.getZ()-2||z>j.max.getZ()+3)return false;
        if(j.wide==null)return true;
        long key=TerrainLodPlan.key(((int)Math.floor(x))>>4,((int)Math.floor(z))>>4);
        return j.wide.columns().containsKey(key)&&!j.lostColumns.contains(key);
    }
    static boolean containsBlockInShot(BlockPos pos) {
        Job j=retainedShot;
        return j!=null&&(blockMotion==null||blockMotion.allowed.contains(new Section(pos.getX()>>4,pos.getY()>>4,pos.getZ()>>4)))&&pos.getX()>=j.min.getX()&&pos.getX()<=j.max.getX()&&pos.getY()>=j.min.getY()&&pos.getY()<=j.max.getY()&&pos.getZ()>=j.min.getZ()&&pos.getZ()<=j.max.getZ();
    }

    static void sampleOffscreenBlockModels(Minecraft mc,float dt) {
        BlockMotion b=blockMotion;
        if(b==null||mc.level!=b.source.level)return;
        var dispatcher=mc.getBlockEntityRenderDispatcher();
        var camera=mc.gameRenderer.getMainCamera();
        var state=new net.minecraft.client.renderer.state.CameraRenderState();
        state.initialized=true;state.pos=camera.position();state.blockPos=camera.blockPosition();
        state.entityPos=state.pos;state.orientation=new org.joml.Quaternionf(camera.rotation());
        int attempted=0;
        for(var col:b.columns){
            var chunk=mc.level.getChunkSource().getChunkNow(col.x(),col.z());if(chunk==null)continue;
            for(var entity:chunk.getBlockEntities().values()){
                if(entity.isRemoved()||!containsBlockInShot(entity.getBlockPos()))continue;
                if(attempted++>=256){ModelMeshCapture.blockBudget();return;}
                ModelMeshCapture.sampleMissingBlock(dispatcher,entity,dt,state);
            }
        }
    }

    static void sampleBlockMotion(Minecraft mc,int frame) {
        if (blockMotion != null) {
            var p=mc.gameRenderer.getMainCamera().position();
            verifySurfacePosition(p.x,p.y,p.z,"Camera");
            blockMotion.sample(mc,frame);
        }
    }
    static String publishBlockMotion(Path camera,int frames,double fps) {
        BlockMotion b=blockMotion;
        if (b==null) return "block capture not available";
        try { return b.publish(camera,frames,fps); }
        catch (IOException|RuntimeException ex) { return "block capture failed: "+ex.getMessage(); }
        finally { b.cleanup(); blockMotion=null; }
    }

    /** Bounded section-level geometry changes from replay client block updates.
     *  A changed neighbouring section is captured too because visible faces may change.
     *  This tracks MODEL and fluid geometry, not animated block-entity renderers.
     */
    private static final class BlockMotion {
        private final Job source;
        private final Path staging;
        private record Column(int x,int z){}
        private final java.util.Set<Column> columns=new java.util.LinkedHashSet<>();
        private final java.util.Set<Section> allowed=new java.util.HashSet<>();
        private final java.util.Set<Section> dirty=new java.util.LinkedHashSet<>();
        private final java.util.Set<Column> dirtyLod=new java.util.LinkedHashSet<>();
        private final java.util.Map<Column,java.util.Set<Integer>> lodSections=new java.util.HashMap<>();
        private int lodVariants;
        private int lodColumnsUpdated;
        private final java.util.Map<Section,byte[]> hashes=new java.util.HashMap<>();
        private final java.util.List<Change> changes=new java.util.ArrayList<>();
        private final java.util.List<Path> owned=new java.util.ArrayList<>();
        private long bytes;
        private String warning;
        private int lastFrame=-1;
        private boolean initialSectionsValidated;
        private boolean initialLodValidated;
        BlockMotion(Job source) throws IOException {
            this.source=source;
            staging=Files.createTempDirectory(source.outDir,".block-motion-");
            // The baseline contains only originally captured coverage. Do not
            // claim an initially missing/unloaded section became a valid capture.
            java.util.Set<Section> skipped=new java.util.HashSet<>();
            for(int[] missing:source.skippedSections)skipped.add(new Section(missing[0],missing[1],missing[2]));
            for (int i=0;i<source.sectionCoords.length;i+=3){
                Section section=new Section(source.sectionCoords[i],source.sectionCoords[i+1],source.sectionCoords[i+2]);
                if(source.surfaceOmitted(section.x(),section.y(),section.z())||skipped.contains(section)||source.lostColumns.contains(TerrainLodPlan.key(section.x(),section.z())))continue;
                allowed.add(section);
                columns.add(new Column(section.x(),section.z()));
            }
            if(source.wide!=null){
                for(var result:source.writer.results){
                    var col=source.wide.columns().get(TerrainLodPlan.key(result.cx,result.cz));
                    if(col!=null&&col.tier()>0)lodSections.computeIfAbsent(new Column(result.cx,result.cz),k->new java.util.HashSet<>()).add(result.cy);
                }
            }
        }
        void noteLod(int x,int z){
            if(source.wide==null)return;
            var col=source.wide.columns().get(TerrainLodPlan.key(x,z));
            if(col!=null&&col.tier()>0&&!source.lostColumns.contains(TerrainLodPlan.key(x,z)))dirtyLod.add(new Column(x,z));
        }
        void note(BlockPos pos) {
            if (pos.getX()<source.min.getX()||pos.getX()>source.max.getX()||
                pos.getY()<source.min.getY()||pos.getY()>source.max.getY()||
                pos.getZ()<source.min.getZ()||pos.getZ()>source.max.getZ())return;
            Section s=new Section(pos.getX()>>4,pos.getY()>>4,pos.getZ()>>4);
            if (source.surfaceOmitted(s.x(),s.y(),s.z())) {
                warning="Replay changed geometry outside the surface envelope. Re-export in Full/caves mode.";return;
            }
            if(source.wide!=null){
                var c=source.wide.columns().get(TerrainLodPlan.key(s.x(),s.z()));
                if(c==null||c.tier()>0){warning="Replay changed terrain without an exact source archive. Increase Exact source archive radius; exact dynamic geometry cannot be reconstructed.";return;}
            }
            if (allowed.contains(s))dirty.add(s);
            // The coarse surface and its edge faces depend on neighbouring columns.
            noteLod(s.x(),s.z());noteLod(s.x()-1,s.z());noteLod(s.x()+1,s.z());
            noteLod(s.x(),s.z()-1);noteLod(s.x(),s.z()+1);
        }
        private byte[] digest(Path f)throws IOException {
            if (!Files.isRegularFile(f))return new byte[0];
            try { return java.security.MessageDigest.getInstance("SHA-256").digest(Files.readAllBytes(f)); }
            catch (java.security.NoSuchAlgorithmException ex){throw new IOException(ex);}
        }
        void sample(Minecraft mc,int frame) {
            if (warning!=null)return;
            if (frame!=lastFrame+1||mc.level!=source.level){warning="missing frame or world changed";return;}
            lastFrame=frame;
            // Flashback may start the render at a different replay tick than the
            // paused terrain snapshot. A seek can replace whole chunk sections
            // without a sendBlockUpdated callback. Reconcile every originally
            // captured detailed section AND the sampled far-LOD surface at the
            // first committed output frame; otherwise future blocks leak into
            // early frames. The ordinary per-frame dirty cap applies only after
            // this one-time baseline pass (the shared variant/byte budget stays).
            long baselineDeadline=frame==0?System.nanoTime()+TerrainFingerprint.FRAME_ZERO_BUDGET_NANOS:Long.MAX_VALUE;
            if(frame==0){
                dirty.clear();dirtyLod.clear();
                if(!source.packIds.equals(activePackIds(mc))
                        ||source.atlasGpu!=mc.getAtlasManager().getAtlasOrThrow(AtlasIds.BLOCKS).getTexture()){
                    warning="resource pack or atlas changed before first frame";return;
                }
                if(source.wide!=null){
                    if(source.baselineFingerprints.size()!=source.fingerprintKeys.size()
                           ||source.fingerprintAfterCursor!=source.fingerprintKeys.size()){
                        warning="wide terrain fingerprint baseline was not completed";return;
                    }
                    java.util.Set<Long> changed=new java.util.HashSet<>();
                    for(long key:source.fingerprintKeys){
                        if(System.nanoTime()>baselineDeadline){
                            warning="frame-zero verification exceeded the time budget; export fewer loaded columns or use the compact shot mode";return;
                        }
                        byte[] current=TerrainFingerprint.column(source.level,key);
                        if(!TerrainFingerprint.same(source.baselineFingerprints.get(key),current))
                            TerrainFingerprint.markAffected(changed,key);
                    }
                    if(source.surfaceMode&&!changed.isEmpty()){
                        warning="Surface baseline changed at frame zero; retry exact start or choose Full/caves mode.";return;
                    }
                    for(var col:source.wide.lod())if(changed.contains(TerrainLodPlan.key(col.cx(),col.cz()))){
                        warning="Sampled-only terrain changed at frame zero. Increase Exact source archive radius.";return;
                    }
                    for(Section s:allowed)if(changed.contains(TerrainLodPlan.key(s.x(),s.z())))dirty.add(s);
                    for(var col:source.wide.lod()){
                        long key=TerrainLodPlan.key(col.cx(),col.cz());
                        if(changed.contains(key)&&!source.lostColumns.contains(key))dirtyLod.add(new Column(col.cx(),col.cz()));
                    }
                    // If a captured full-detail column disappears, the old geometry cannot be certified.
                    for(var col:source.wide.detailed())if(source.level.getChunkSource().getChunkNow(col.cx(),col.cz())==null){
                        warning="required full-detail column unavailable at frame zero";return;
                    }
                }else{dirty.addAll(allowed);}
                if(dirty.size()>TerrainFingerprint.MAX_FRAME_ZERO_DETAIL||dirtyLod.size()>TerrainFingerprint.MAX_FRAME_ZERO_LOD){
                    warning="frame-zero geometry differences exceed safe reconciliation budget; prepare at the exact export start";return;
                }
                System.out.println("[worldbridge] validating frame-zero terrain: "+dirty.size()+" changed detailed sections, "+dirtyLod.size()+" changed LOD columns");
            }else if(dirty.size()>48||dirtyLod.size()>48){
                warning="too many changed sections or LOD columns in one frame";return;
            }
            if ((!dirty.isEmpty()||!dirtyLod.isEmpty()) && !source.packIds.equals(activePackIds(mc))){warning="resource pack changed during shot";return;}
            try {
                for (Section section:dirty){
                    if(frame==0&&System.nanoTime()>baselineDeadline){warning="frame-zero geometry reconciliation exceeded the time budget";break;}
                    var chunk=source.level.getChunkSource().getChunkNow(section.x(),section.z());
                    if(chunk==null){
                        warning=frame==0?"frame-zero detailed section unavailable; re-export at the replay start":"dirty section became unloaded";break;
                    }
                    // Air-only sections cannot emit terrain model or fluid faces.
                    var data=chunk.getSection(source.level.getSectionIndex(section.y()<<4)).hasOnlyAir()
                        ?null:source.extractSection(section.x(),section.y(),section.z());
                    if(!captureVariant(frame,section,data,0,1))break;
                }
                if(frame==0&&warning==null)initialSectionsValidated=true;
                if(warning==null&&!dirtyLod.isEmpty()){
                    source.lodSamples.clear(); // invalidate cached surface heights after block updates
                    for(Column c:dirtyLod){
                        if(frame==0&&System.nanoTime()>baselineDeadline){warning="frame-zero LOD reconciliation exceeded the time budget";break;}
                        if(source.level.getChunkSource().getChunkNow(c.x(),c.z())==null){
                            warning=frame==0?"frame-zero LOD column unavailable; re-export at the replay start":"changed LOD column became unloaded";break;
                        }
                        var col=source.wide.columns().get(TerrainLodPlan.key(c.x(),c.z()));
                        if(col==null||col.tier()==0)continue;
                        Map<Integer,SectionData> groups=source.extractLodColumn(col);
                        java.util.Set<Integer> known=lodSections.computeIfAbsent(c,k->new java.util.HashSet<>());
                        java.util.Set<Integer> keys=new java.util.TreeSet<>(known);keys.addAll(groups.keySet());
                        for(int sy:keys){
                            if(!captureVariant(frame,new Section(c.x(),sy,c.z()),groups.get(sy),col.tier(),col.stride()))break;
                        }
                        if(warning!=null)break;
                        known.clear();known.addAll(groups.keySet());if(frame>0)lodColumnsUpdated++;
                    }
                }
                if(frame==0&&warning==null){
                    initialLodValidated=true;
                    System.out.println("[worldbridge] frame-zero terrain baseline validated; "+changes.size()+" replacement sections");
                }
            } catch(IOException|RuntimeException ex){warning="section geometry capture failed: "+ex;}
            finally{dirty.clear();dirtyLod.clear();source.lodSamples.clear();}
        }
        private boolean captureVariant(int frame,Section section,SectionData data,int tier,int stride)throws IOException{
            byte[] prev=hashes.get(section);
            if(prev==null)prev=digest(source.chunksDir.resolve(section.filename()));
            int quads=data==null?0:data.quadCount();
            Path output=null;byte[] next=new byte[0];
            if(quads>0){
                output=Files.createTempFile(staging,"state-",".wbc");owned.add(output);
                writeWbc(output,data);next=digest(output);
            }
            if(java.util.Arrays.equals(prev,next)){
                if(output!=null)Files.deleteIfExists(output);
                return true;
            }
            long n=output==null?0:Files.size(output);
            if(changes.size()>=2048||bytes+n>512L*1024*1024){warning="block capture variant budget exceeded";return false;}
            bytes+=n;hashes.put(section,next);changes.add(new Change(frame,section,output,quads,tier,stride));
            if(tier>0)lodVariants++;
            return true;
        }
        String publish(Path camera,int frames,double fps)throws IOException {
            String stem=camera.getFileName().toString().replaceFirst("\\.json$","");
            Path dir=camera.resolveSibling(stem+".blocks");
            Path sidecar=camera.resolveSibling(stem+".blocks.json");
            if(Files.exists(dir)||Files.exists(sidecar))throw new IOException("block output already exists");
            Files.createDirectory(dir);
            com.google.gson.JsonObject meta=new com.google.gson.JsonObject();
            meta.addProperty("format","wbridge-blocks");meta.addProperty("version",1);
            meta.addProperty("shot_id",source.shotId);meta.addProperty("frame_count",frames);meta.addProperty("fps",fps);
            meta.addProperty("recorded_until_frame_exclusive",Math.max(0,lastFrame+1));
            meta.addProperty("initial_all_sections_validated",initialSectionsValidated);
            meta.addProperty("initial_all_lod_columns_validated",initialLodValidated);
            meta.addProperty("initial_snapshot_complete",initialSectionsValidated&&initialLodValidated);
            meta.addProperty("initial_state_policy",source.wide==null?"bounded_geometry_frame_zero":"paused_column_fingerprints_and_bounded_geometry_frame_zero");
            meta.addProperty("sections_tracked",allowed.size());
            meta.addProperty("coverage",source.wide==null?"compact_model_and_fluid":source.surfaceMode?"surface_envelope_and_sampled_LOD":"detailed_and_sampled_LOD_surface");
            meta.addProperty("vertical_capture_mode",source.surfaceMode?"surface":"full");
            meta.addProperty("lod_variants",lodVariants);meta.addProperty("lod_columns_updated",lodColumnsUpdated);
            meta.addProperty("truncated",warning!=null||lastFrame+1!=frames);
            if(warning!=null)meta.addProperty("warning",warning);
            com.google.gson.JsonArray sprites=new com.google.gson.JsonArray();com.google.gson.JsonObject rects=new com.google.gson.JsonObject();
            for(int i=0;i<source.sprites.size();i++){
                String name=source.sprites.get(i);sprites.add(name);com.google.gson.JsonArray r=new com.google.gson.JsonArray();
                for(int v:source.spriteRects.get(i))r.add(v);rects.add(name,r);
            }
            meta.add("sprites",sprites);meta.add("sprite_rects",rects);
            com.google.gson.JsonArray states=new com.google.gson.JsonArray();int ix=0;
            for(Change change:changes){
                var row=new com.google.gson.JsonObject();var section=change.section();
                row.addProperty("frame",change.frame());row.addProperty("cx",section.x());row.addProperty("cy",section.y());row.addProperty("cz",section.z());
                row.addProperty("quads",change.quads());row.addProperty("lod",change.tier());row.addProperty("sample_stride",change.stride());
                if(change.temporary()!=null){
                    String name=String.format(java.util.Locale.ROOT,"%05d.wbc",++ix);
                    Files.move(change.temporary(),dir.resolve(name));
                    row.addProperty("file",dir.getFileName()+"/"+name);
                }
                states.add(row);
            }
            meta.add("changes",states);
            Files.writeString(sidecar,meta.toString(),java.nio.file.StandardOpenOption.CREATE_NEW);
            System.out.println("[worldbridge] block changes: "+changes.size()+" variants, "+lodVariants+" LOD variants, "+bytes+" bytes -> "+sidecar);
            return warning;
        }
        void cleanup(){
            for(Path f:owned)try{Files.deleteIfExists(f);}catch(IOException ignored){}
            try{Files.deleteIfExists(staging);}catch(IOException ignored){}
        }
    }

    private static final class Job {
        final Minecraft mc;
        final ClientLevel level;
        final BlockPos min;
        final BlockPos max;
        final Path outDir;
        final Path chunksDir;
        final McblendConfig config;
        final BlockRenderDispatcher dispatcher;
        final BlockColors blockColors;
        final String source;
        final String shotId;
        final Object replayIdentity;
        final boolean replay;
        final Integer worldTick;
        final String generatorVersion;
        final TextureAtlasSprite[] fluidSprites;
        final Integer dayTime;
        final Float rainLevel;
        final Float thunderLevel;
        final FluidVertexRecorder fluidRecorder = new FluidVertexRecorder();
        long fluidQuads;
        final List<String> packIds;
        final GpuTexture atlasGpu;
        final int atlasWidth;
        final int atlasHeight;
        final long startNanos;
        final int totalSections;
        final int[] sectionCoords;
        final TerrainLodPlan.Plan wide;
        final boolean surfaceMode;
        final Map<Long,SurfaceEnvelope.Profile> surfaceProfiles=new HashMap<>();
        final Map<Long,Integer> surfaceFloors=new HashMap<>();
        final List<TerrainLodPlan.Column> previewColumns;
        final Map<Long,TerrainLodPlan.Column> previewByColumn=new HashMap<>();
        Set<Long> sourceGeometryColumns;
        int previewCursor;
        int surfaceOmittedSections;
        final List<Long> fingerprintKeys;
        final Map<Long,byte[]> baselineFingerprints = new HashMap<>();
        int fingerprintBeforeCursor, fingerprintAfterCursor;
        final Set<Long> lostColumns = new HashSet<>();
        final Map<Long, Surface> lodSamples = new HashMap<>();
        final long[] tierQuads = new long[4];
        int lodCursor;
        int cursor;
        int processed;
        int skipped;
        int empty;
        int submitted;
        final List<int[]> skippedSections = new ArrayList<>();
        final Map<String, Integer> spriteIds = new HashMap<>();
        final List<String> sprites = new ArrayList<>();
        final List<int[]> spriteRects = new ArrayList<>();
        final List<BlockModelPart> partScratch = new ArrayList<>();
        SectionWriter writer;
        boolean atlasReady;
        long lastAtlasSize = -1;
        int atlasWaitTicks;
        long lastProgressNanos;
        long totalBatchNanos;
        long maxBatchNanos;
        int batches;
        boolean finalized;
        boolean failed;

        Job(Minecraft mc, ClientLevel level, BlockPos min, BlockPos max, Path outDir, McblendConfig config,
            String shotId, Object replayIdentity, Integer shotTick, TerrainLodPlan.Plan wide,boolean surface) throws IOException {
            this.mc = mc;
            this.level = level;
            this.min = min;
            this.max = max;
            this.outDir = outDir;
            this.chunksDir = outDir.resolve("chunks");
            this.config = config;
            this.wide = wide;
            this.surfaceMode=surface&&wide!=null;
            if(wide==null)previewColumns=List.of();
            else {
                List<TerrainLodPlan.Column> plannedPreviews=new ArrayList<>();
                for(var c:wide.detailed())if(c.distance()>TerrainLodPlan.MIN_FULL_RADIUS){
                    int tier=c.distance()<=32?1:c.distance()<=64?2:3;
                    var proxy=new TerrainLodPlan.Column(c.cx(),c.cz(),c.distance(),tier,wide.stride(tier));
                    plannedPreviews.add(proxy);previewByColumn.put(TerrainLodPlan.key(c.cx(),c.cz()),proxy);
                }
                previewColumns=List.copyOf(plannedPreviews);
            }
            this.fingerprintKeys = wide!=null && shotId!=null ? TerrainFingerprint.withHalo(wide) : List.of();
            this.dispatcher = mc.getBlockRenderer();
            this.blockColors = mc.getBlockColors();
            this.shotId = shotId;
            this.replayIdentity = replayIdentity;
            this.replay = shotId != null || detectReplay();
            this.source = replay ? "replay" : "live";
            this.worldTick = shotId == null ? computeWorldTick(replay) : shotTick;
            this.generatorVersion = FabricLoader.getInstance().getModContainer("mcblend")
                .map(c -> c.getMetadata().getVersion().getFriendlyString()).orElse("unknown");
            TextureAtlas atlas = mc.getAtlasManager().getAtlasOrThrow(AtlasIds.BLOCKS);
            GpuTexture atlasTexture = atlas.getTexture();
            this.atlasGpu = atlasTexture;
            this.packIds = activePackIds(mc);
            this.atlasWidth = atlasTexture.getWidth(0);
            this.atlasHeight = atlasTexture.getHeight(0);
            var materials = mc.getAtlasManager();
            this.fluidSprites = new TextureAtlasSprite[]{
                materials.get(ModelBakery.WATER_STILL), materials.get(ModelBakery.WATER_FLOW),
                materials.get(ModelBakery.WATER_OVERLAY), materials.get(ModelBakery.LAVA_STILL),
                materials.get(ModelBakery.LAVA_FLOW)
            };
            int dayTimeValue = (int) Math.floorMod(level.getDayTime(), 24000L);
            float rainValue = level.getRainLevel(1.0F);
            float thunderValue = level.getThunderLevel(1.0F);
            this.dayTime = dayTimeValue;
            this.rainLevel = rainValue;
            this.thunderLevel = thunderValue;

            int minSx = min.getX() >> 4, maxSx = max.getX() >> 4;
            int minSy = min.getY() >> 4, maxSy = max.getY() >> 4;
            int minSz = min.getZ() >> 4, maxSz = max.getZ() >> 4;
            int nx = maxSx - minSx + 1, ny = maxSy - minSy + 1, nz = maxSz - minSz + 1;
            this.totalSections = wide == null ? nx * ny * nz : wide.detailed().size() * ny;
            this.sectionCoords = new int[totalSections * 3];
            int idx = 0;
            if (wide != null) {
                for (var col:wide.detailed()) {
                    for (int sy=minSy;sy<=maxSy;sy++) {
                        sectionCoords[idx++] = col.cx();
                        sectionCoords[idx++] = sy;
                        sectionCoords[idx++] = col.cz();
                    }
                }
            } else for (int sy = minSy; sy <= maxSy; sy++) {
                for (int sz = minSz; sz <= maxSz; sz++) {
                    for (int sx = minSx; sx <= maxSx; sx++) {
                        sectionCoords[idx++] = sx;
                        sectionCoords[idx++] = sy;
                        sectionCoords[idx++] = sz;
                    }
                }
            }
            this.startNanos = System.nanoTime();
            this.lastProgressNanos = startNanos;
        }

        void begin() throws IOException {
            Files.createDirectories(chunksDir);
            TextureUtil.writeAsPNG(outDir, "atlas", atlasGpu, 0, i -> i);
            this.writer = new SectionWriter(chunksDir,outDir.resolve("preview_chunks"));
        }

        boolean tick() {
            if (atlasGpu != mc.getAtlasManager().getAtlasOrThrow(AtlasIds.BLOCKS).getTexture()
                    || !packIds.equals(activePackIds(mc))) {
                fail("Resource pack changed during terrain capture. Keep packs unchanged until the export is ready.");
                return true;
            }
            pollAtlas();
            if (failed) {
                return true;
            }
            if(fingerprintBeforeCursor<fingerprintKeys.size()){
                fingerprintBatch(false);
                if(failed)return true;
                fingerprintProgress();
                return false;
            }
            long batchStart = 0;
            if (cursor < totalSections || wide != null && (lodCursor < wide.lod().size()||previewCursor<previewColumns.size())) {
                batchStart = System.nanoTime();
                int budget = config.sectionsPerTick;
                long limit = wide == null ? Long.MAX_VALUE : wide.settings().tickBudgetMs()*1_000_000L;
                int scans=0,heavy=0;
                while(cursor<totalSections && heavy<budget && scans<(wide==null?budget:256)
                       && writer.pending.get()<MAX_WRITER_PENDING
                       && (scans==0||System.nanoTime()-batchStart<limit)){
                    scans++;
                    if(processNextSection())heavy++;
                    if(failed)return true;
                    if (writer.error != null) {
                        fail("writer error: " + writer.error);
                        return true;
                    }
                }
                if (wide != null && cursor>=totalSections) {
                    for (int i=0; i<wide.settings().columnsPerTick() && lodCursor<wide.lod().size()
                            && writer.pending.get()<MAX_WRITER_PENDING
                            && (i==0 || System.nanoTime()-batchStart<limit); i++) {
                        processNextLodColumn();
                        if(failed)return true;
                        if (writer.error != null) {
                            fail("writer error: " + writer.error);
                            return true;
                        }
                    }
                }
                if(wide!=null&&cursor>=totalSections&&lodCursor>=wide.lod().size()&&(sourceGeometryColumns!=null||writer.idle())){
                    if(sourceGeometryColumns==null){sourceGeometryColumns=new HashSet<>();for(var result:writer.results){var c=wide.columns().get(TerrainLodPlan.key(result.cx,result.cz));if(c!=null&&c.tier()==0)sourceGeometryColumns.add(TerrainLodPlan.key(result.cx,result.cz));}}
                    for(int i=0;i<wide.settings().columnsPerTick()&&previewCursor<previewColumns.size()
                            &&writer.pending.get()<MAX_WRITER_PENDING&&(i==0||System.nanoTime()-batchStart<limit);i++){
                        processNextPreviewColumn();if(failed)return true;
                        if(writer.error!=null){fail("writer error: "+writer.error);return true;}
                    }
                }
                long batchNanos = System.nanoTime() - batchStart;
                totalBatchNanos += batchNanos;
                maxBatchNanos = Math.max(maxBatchNanos, batchNanos);
                batches++;
            }

            long now = System.nanoTime();
            if (now - lastProgressNanos >= 2_000_000_000L) {
                lastProgressNanos = now;
                sendProgress(now);
            }

            if (cursor >= totalSections && (wide == null || lodCursor >= wide.lod().size()&&previewCursor>=previewColumns.size()) && writer.idle()) {
                if (writer.error != null) {
                    fail("writer error: " + writer.error);
                    return true;
                }
                if (!atlasReady) {
                    atlasWaitTicks++;
                    if (atlasWaitTicks > 600) {
                        fail("atlas dump timed out (atlas_0.png not produced)");
                        return true;
                    }
                    return false;
                }
                if(fingerprintAfterCursor<fingerprintKeys.size()){
                    fingerprintBatch(true);
                    if(failed)return true;
                    fingerprintProgress();
                    return false;
                }
                if (!finalized) {
                    finalized = true;
                    try {
                        writer.closeAndWait();
                        writeAnimatedPack();
                        writeManifest();
                        if (shotId != null) {
                            shotResult = new ShotResult(shotId, true, skipped, writer.quadsTotal.get(), wideSummary());
                        }
                        double seconds = (System.nanoTime() - startNanos) / 1_000_000_000.0;
                        String summary = String.format(
                            "worldbridge: done - sections %d (written %d, empty %d, skipped %d), quads %d, %.2fs -> %s",
                            totalSections, writer.results.size(), empty, skipped, writer.quadsTotal.get(), seconds, outDir);
                        System.out.println("[worldbridge] " + summary);
                        if (mc.player != null) {
                            mc.player.displayClientMessage(Component.literal(summary), false);
                        }
                    } catch (Throwable t) {
                        t.printStackTrace();
                        fail("finalize failed: " + t);
                    }
                    return true;
                }
            }
            return false;
        }

        void pollAtlas() {
            if (atlasReady) {
                return;
            }
            Path raw = outDir.resolve("atlas_0.png");
            if (!Files.exists(raw)) {
                return;
            }
            long size = raw.toFile().length();
            if (size <= 0 || size != lastAtlasSize) {
                lastAtlasSize = size;
                return;
            }
            try {
                Files.move(raw, outDir.resolve("atlas.png"), StandardCopyOption.REPLACE_EXISTING);
                atlasReady = true;
            } catch (IOException e) {
                fail("failed to move atlas: " + e);
            }
        }

        void fingerprintProgress(){
            long now=System.nanoTime();
            if(now-lastProgressNanos>=2_000_000_000L){lastProgressNanos=now;sendProgress(now);}
        }

        void fingerprintBatch(boolean after){
            long start=System.nanoTime(),limit=wide.settings().tickBudgetMs()*1_000_000L;
            for(int count=0;count<wide.settings().columnsPerTick()&&(count==0||System.nanoTime()-start<limit);count++){
                int next=after?fingerprintAfterCursor:fingerprintBeforeCursor;
                if(next>=fingerprintKeys.size())break;
                long key=fingerprintKeys.get(next);
                byte[] fingerprint=TerrainFingerprint.column(level,key);
                TerrainLodPlan.Column planned=wide.columns().get(key);
                if(planned!=null&&planned.tier()==0&&fingerprint.length==0){
                    fail("Required full-detail chunk unloaded during capture. Keep replay paused and chunks loaded.");return;
                }
                if(after){
                    if(!TerrainFingerprint.same(baselineFingerprints.get(key),fingerprint)){
                        fail("Terrain changed during paused snapshot. Wait for loaded replay chunks and retry.");return;
                    }
                    fingerprintAfterCursor++;
                }else{
                    baselineFingerprints.put(key,fingerprint);fingerprintBeforeCursor++;
                }
            }
        }

        SurfaceEnvelope.Profile surfaceProfile(int cx,int cz) {
            long key=TerrainLodPlan.key(cx,cz);
            if(surfaceProfiles.containsKey(key))return surfaceProfiles.get(key);
            var chunk=level.getChunkSource().getChunkNow(cx,cz);
            if(chunk==null){surfaceProfiles.put(key,null);return null;}
            int lowest=max.getY();boolean liquid=false;
            BlockPos.MutableBlockPos pos=new BlockPos.MutableBlockPos();
            for(int z=cz<<4;z<(cz<<4)+16;z++)for(int x=cx<<4;x<(cx<<4)+16;x++){
                int height=chunk.getHeight(Heightmap.Types.MOTION_BLOCKING,x,z);
                lowest=Math.min(lowest,height);
                // Sample both height conventions; water/lava columns conservatively keep depth.
                for(int y=Math.min(max.getY(),height);y>=Math.max(min.getY(),height-1);y--){
                    pos.set(x,y,z);
                    if(!chunk.getBlockState(pos).getFluidState().isEmpty())liquid=true;
                }
            }
            var p=new SurfaceEnvelope.Profile(lowest,liquid);surfaceProfiles.put(key,p);return p;
        }

        int surfaceFloor(int cx,int cz) {
            if(!surfaceMode)return min.getY()>>4;
            long key=TerrainLodPlan.key(cx,cz);
            return surfaceFloors.computeIfAbsent(key,k->SurfaceEnvelope.floorSection(cx,cz,min.getY(),max.getY(),this::surfaceProfile));
        }

        String initialSurfaceProblem(double x,double y,double z,String actor){
            if(!Double.isFinite(x)||!Double.isFinite(y)||!Double.isFinite(z))return null;
            return surfaceOmitted(((int)Math.floor(x))>>4,((int)Math.floor(y))>>4,((int)Math.floor(z))>>4)
                ?actor+" starts below the surface envelope. Choose Full/caves mode before exporting.":null;
        }

        boolean surfaceOmitted(int sx,int sy,int sz) {
            if(!surfaceMode)return false;
            var column=wide.columns().get(TerrainLodPlan.key(sx,sz));
            return column!=null&&column.tier()==0&&SurfaceEnvelope.omitted(surfaceFloor(sx,sz),sy);
        }

        boolean processNextSection() {
            int idx = cursor * 3;
            int sx = sectionCoords[idx], sy = sectionCoords[idx + 1], sz = sectionCoords[idx + 2];
            cursor++;
            processed++;
            var chunk = level.getChunkSource().getChunkNow(sx, sz);
            if (chunk == null) {
                skipped++;
                skippedSections.add(new int[]{sx, sy, sz});
                if (wide != null) {
                    lostColumns.add(TerrainLodPlan.key(sx,sz));
                    fail("Required full-detail chunk unloaded during capture; no detail will be demoted or silently omitted.");
                }
                return false;
            }
            if(surfaceOmitted(sx,sy,sz)){surfaceOmittedSections++;return false;}
            if (wide != null && chunk.getSection(level.getSectionIndex(sy << 4)).hasOnlyAir()) {
                empty++;
                return false;
            }
            SectionData data = extractSection(sx, sy, sz);
            if (data.quadCount() == 0) {
                empty++;
                return true;
            }
            submitted++;
            writer.submit(sx, sy, sz, data);
            tierQuads[0] += data.quadCount();
            return true;
        }

        SectionData extractSection(int sx, int sy, int sz) {
            int ox = sx << 4, oy = sy << 4, oz = sz << 4;
            int x0 = Math.max(ox, min.getX()), x1 = Math.min(ox + 15, max.getX());
            int y0 = Math.max(oy, min.getY()), y1 = Math.min(oy + 15, max.getY());
            int z0 = Math.max(oz, min.getZ()), z1 = Math.min(oz + 15, max.getZ());
            SectionData data = new SectionData(sx, sy, sz);
            if (x0 > x1 || y0 > y1 || z0 > z1) {
                return data;
            }
            BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
            for (int y = y0; y <= y1; y++) {
                for (int z = z0; z <= z1; z++) {
                    for (int x = x0; x <= x1; x++) {
                        pos.set(x, y, z);
                        BlockState state = level.getBlockState(pos);
                        FluidState fluidState = state.getFluidState();
                        if (!fluidState.isEmpty()) {
                            captureFluid(data, state, fluidState, pos);
                        }
                        if (state.isAir() || state.getRenderShape() != RenderShape.MODEL) {
                            continue;
                        }
                        BlockStateModel model = dispatcher.getBlockModel(state);
                        RANDOM.setSeed(0x5EEDL ^ pos.asLong());
                        partScratch.clear();
                        model.collectParts(RANDOM, partScratch);
                        if (partScratch.isEmpty()) {
                            continue;
                        }
                        Vec3 blockOffset = state.getOffset(pos);
                        int material = materialIndex(ItemBlockRenderTypes.getChunkRenderType(state));
                        SectionData.Bucket bucket = data.buckets[material];
                        for (BlockModelPart part : partScratch) {
                            for (Direction dir : Direction.values()) {
                                List<BakedQuad> quads = part.getQuads(dir);
                                if (quads.isEmpty()) {
                                    continue;
                                }
                                BlockState neighbor = level.getBlockState(pos.relative(dir));
                                if (!Block.shouldRenderFace(state, neighbor, dir)) {
                                    continue;
                                }
                                for (BakedQuad quad : quads) {
                                    addQuad(bucket, state, pos, blockOffset, quad, ox, oy, oz);
                                }
                            }
                            for (BakedQuad quad : part.getQuads(null)) {
                                addQuad(bucket, state, pos, blockOffset, quad, ox, oy, oz);
                            }
                        }
                    }
                }
            }
            return data;
        }

        void addQuad(SectionData.Bucket bucket, BlockState state, BlockPos pos, Vec3 offset, BakedQuad quad,
                     int ox, int oy, int oz) {
            int tint = -1;
            if (quad.tintIndex() != -1) {
                tint = blockColors.getColor(state, level, pos, quad.tintIndex());
            }
            byte cr = (byte) channel(tint == -1 ? 1.0F : ARGB.redFloat(tint));
            byte cg = (byte) channel(tint == -1 ? 1.0F : ARGB.greenFloat(tint));
            byte cb = (byte) channel(tint == -1 ? 1.0F : ARGB.blueFloat(tint));
            for (int i = 0; i < 4; i++) {
                Vector3fc p = quad.position(i);
                bucket.positions.add((float) (pos.getX() - ox + offset.x + p.x()));
                bucket.positions.add((float) (pos.getY() - oy + offset.y + p.y()));
                bucket.positions.add((float) (pos.getZ() - oz + offset.z + p.z()));
                long packedUv = quad.packedUV(i);
                bucket.uvs.add(UVPair.unpackU(packedUv));
                bucket.uvs.add(UVPair.unpackV(packedUv));
                bucket.colors.add(cr);
                bucket.colors.add(cg);
                bucket.colors.add(cb);
                bucket.colors.add((byte) 255);
            }
            bucket.sprites.add(spriteId(quad.sprite()));
            bucket.directions.add((byte) quad.direction().ordinal());
            bucket.emissions.add((byte) emission(state.getLightEmission(), quad.lightEmission()));
        }

        void captureFluid(SectionData data, BlockState state, FluidState fluidState, BlockPos pos) {
            FluidVertexRecorder recorder = fluidRecorder;
            recorder.reset();
            dispatcher.renderLiquid(pos, level, recorder, state, fluidState);
            int n = recorder.count;
            if (n < 4) {
                return;
            }
            int material = materialIndex(ItemBlockRenderTypes.getRenderLayer(fluidState));
            SectionData.Bucket bucket = data.buckets[material];
            int emission = emission(state.getLightEmission(), 0);
            for (int q = 0; q + 3 < n; q += 4) {
                TextureAtlasSprite sprite = fluidSprite(recorder.uu[q], recorder.vv[q]);
                for (int v = 0; v < 4; v++) {
                    int i = q + v;
                    bucket.positions.add(recorder.px[i]);
                    bucket.positions.add(recorder.py[i]);
                    bucket.positions.add(recorder.pz[i]);
                    bucket.uvs.add(recorder.uu[i]);
                    bucket.uvs.add(recorder.vv[i]);
                    bucket.colors.add(recorder.cr[i]);
                    bucket.colors.add(recorder.cg[i]);
                    bucket.colors.add(recorder.cb[i]);
                    bucket.colors.add(recorder.ca[i]);
                }
                bucket.sprites.add(spriteId(sprite));
                bucket.directions.add((byte) directionIndex(recorder.nx[q], recorder.ny[q], recorder.nz[q]));
                bucket.emissions.add((byte) emission);
                fluidQuads++;
            }
        }

        TextureAtlasSprite fluidSprite(float u, float v) {
            for (TextureAtlasSprite sprite : fluidSprites) {
                if (u >= sprite.getU0() - 1e-4F && u <= sprite.getU1() + 1e-4F
                    && v >= sprite.getV0() - 1e-4F && v <= sprite.getV1() + 1e-4F) {
                    return sprite;
                }
            }
            TextureAtlasSprite best = fluidSprites[0];
            float bestDist = Float.MAX_VALUE;
            for (TextureAtlasSprite sprite : fluidSprites) {
                float cu = (sprite.getU0() + sprite.getU1()) * 0.5F - u;
                float cv = (sprite.getV0() + sprite.getV1()) * 0.5F - v;
                float d = cu * cu + cv * cv;
                if (d < bestDist) {
                    bestDist = d;
                    best = sprite;
                }
            }
            return best;
        }

        static int directionIndex(float nx, float ny, float nz) {
            float ax = Math.abs(nx), ay = Math.abs(ny), az = Math.abs(nz);
            if (ay >= ax && ay >= az) {
                return ny < 0 ? 0 : 1;
            }
            if (az >= ax) {
                return nz < 0 ? 2 : 3;
            }
            return nx < 0 ? 4 : 5;
        }

        static int emission(int blockLight, int quadLight) {
            int e = Math.max(blockLight, quadLight);
            return Math.max(0, Math.min(15, e));
        }

        int spriteId(TextureAtlasSprite sprite) {
            var contents = sprite.contents();
            String name = contents.name().toString();
            Integer id = spriteIds.get(name);
            if (id == null) {
                id = sprites.size();
                if (id > 0xFFFF) {
                    throw new IllegalStateException("The block atlas uses too many sprites for WorldBridge WBC2.");
                }
                // getX/getY point at the padded allocation on mipmapped atlases.
                // Use the same content origin as the vertex UVs.
                int x=Math.round(sprite.getU0()*atlasWidth), y=Math.round(sprite.getV0()*atlasHeight);
                int w=contents.width(), h=contents.height();
                if (x<0 || y<0 || w<=0 || h<=0 || (long)x+w>atlasWidth || (long)y+h>atlasHeight) {
                    throw new IllegalStateException("Invalid block atlas rectangle for " + name);
                }
                spriteIds.put(name, id);
                sprites.add(name);
                spriteRects.add(new int[]{x,y,w,h});
            }
            return id;
        }

        static int channel(float value) {
            int i = Math.round(value * 255.0F);
            return Math.max(0, Math.min(255, i));
        }

        void sendProgress(long now) {
            double seconds = (now - startNanos) / 1_000_000_000.0;
            String text = String.format("WorldBridge export: %d/%d sections, %d quads, %.0fs",
                processed, totalSections, writer.quadsTotal.get(), seconds);
            if (wide != null) text += " | LOD " + lodCursor + "/" + wide.lod().size() + " | Preview " + previewCursor + "/" + previewColumns.size() + " columns";
            if(!fingerprintKeys.isEmpty()){
                text+=" | source check "+fingerprintBeforeCursor+"/"+fingerprintKeys.size()+" | stability "+fingerprintAfterCursor+"/"+fingerprintKeys.size();
            }
            text+=" | writer queue "+writer.pending.get();
            if (mc.player != null) {
                mc.player.displayClientMessage(Component.literal(text), true);
            }
            System.out.println("[worldbridge] progress " + text);
        }


        /** Height sampled from the still-paused loaded client chunk; null means air or unavailable. */
        Surface lodSurface(TerrainLodPlan.Column column, int x, int z) {
            int step = column.stride();
            int sampleX = Math.floorDiv(x,step)*step + step/2;
            int sampleZ = Math.floorDiv(z,step)*step + step/2;
            long key = TerrainLodPlan.key(sampleX,sampleZ);
            if (lodSamples.containsKey(key)) {
                return lodSamples.get(key);
            }
            var chunk = level.getChunkSource().getChunkNow(column.cx(),column.cz());
            Surface surface = null;
            if (chunk != null) {
                int top = Math.min(max.getY(), chunk.getHeight(Heightmap.Types.MOTION_BLOCKING,sampleX,sampleZ));
                BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos(sampleX,top,sampleZ);
                for (int y=top; y>=min.getY();y--) {
                    pos.setY(y);
                    BlockState state = chunk.getBlockState(pos);
                    if (state.blocksMotion() || !state.getFluidState().isEmpty()) {
                        surface = lodSurfaceMaterial(state,pos);
                        break;
                    }
                }
            }
            lodSamples.put(key,surface);
            return surface;
        }

        Surface lodSurfaceMaterial(BlockState state,BlockPos pos) {
            FluidState fluid = state.getFluidState();
            if (!fluid.isEmpty() && (state.getBlock() instanceof LiquidBlock || state.getRenderShape()==RenderShape.INVISIBLE)) {
                boolean water = fluid.is(FluidTags.WATER);
                TextureAtlasSprite sprite = fluidSprites[water?0:3];
                int tint = water ? BiomeColors.getAverageWaterColor(level,pos) : -1;
                return new Surface(pos.getY()+fluid.getHeight(level,pos),sprite,tint,
                    materialIndex(ItemBlockRenderTypes.getRenderLayer(fluid)),emission(state.getLightEmission(),0));
            }
            BlockStateModel model = dispatcher.getBlockModel(state);
            RANDOM.setSeed(0x5EEDL ^ pos.asLong());
            partScratch.clear();
            model.collectParts(RANDOM,partScratch);
            BakedQuad best = null;
            for (BlockModelPart part:partScratch) {
                List<BakedQuad> up = part.getQuads(Direction.UP);
                if (!up.isEmpty()) {
                    best = up.getFirst();
                    break;
                }
                for (BakedQuad q:part.getQuads(null)) {
                    if (q.direction()==Direction.UP) {
                        best=q;
                        break;
                    }
                }
                if (best!=null) break;
            }
            float unitY=1.0F;
            if (best != null) {
                // Top of slabs and staircase surfaces are closer to the actual shape than y+1.
                unitY=0;
                for (int v=0;v<4;v++) unitY=Math.max(unitY,best.position(v).y());
                if (unitY<=0 || unitY>1) unitY=1.0F;
            }
            int tint = best == null || best.tintIndex()==-1 ? -1
                : blockColors.getColor(state,level,pos,best.tintIndex());
            TextureAtlasSprite sprite=best==null?model.particleIcon():best.sprite();
            return new Surface(pos.getY()+unitY,sprite,tint,
                materialIndex(ItemBlockRenderTypes.getChunkRenderType(state)),
                emission(state.getLightEmission(), best==null?0:best.lightEmission()));
        }

        void processNextLodColumn() {
            TerrainLodPlan.Column column = wide.lod().get(lodCursor++);
            if (level.getChunkSource().getChunkNow(column.cx(),column.cz())==null) {
                lostColumns.add(TerrainLodPlan.key(column.cx(),column.cz()));
                return;
            }
            lodSamples.clear();
            Map<Integer,SectionData> groups=extractLodColumn(column);
            lodSamples.clear();
            for (var entry:groups.entrySet()) {
                writer.submit(column.cx(),entry.getKey(),column.cz(),entry.getValue());
                tierQuads[column.tier()]+=entry.getValue().quadCount();
            }
        }
        void processNextPreviewColumn(){
            var column=previewColumns.get(previewCursor++);
            if(!sourceGeometryColumns.contains(TerrainLodPlan.key(column.cx(),column.cz())))return;
            if(level.getChunkSource().getChunkNow(column.cx(),column.cz())==null){fail("Exact archive column unloaded before preview was captured");return;}
            lodSamples.clear();
            Map<Integer,SectionData> groups=extractLodColumn(column);
            lodSamples.clear();
            for(var entry:groups.entrySet())writer.submitPreview(column.cx(),entry.getKey(),column.cz(),entry.getValue());
        }
        Map<Integer,SectionData> extractLodColumn(TerrainLodPlan.Column column){
            int bx=column.cx()<<4,bz=column.cz()<<4,stride=column.stride();
            Map<Integer,SectionData> groups=new TreeMap<>();
            for (int z=bz;z<bz+16;z+=stride) {
                for (int x=bx;x<bx+16;x+=stride) {
                    Surface top = lodSurface(column,x,z);
                    if (top==null) continue;
                    int sy = Math.floorDiv((int)Math.floor(Math.nextDown(top.height)),16);
                    lodQuad(groups,column,sy,top,1,TerrainLodFaces.top(x-bx,z-bz,stride,top.height));
                    for (int side=2;side<=5;side++) {
                        int nx=x+(side==4?-1:side==5?stride:0);
                        int nz=z+(side==2?-1:side==3?stride:0);
                        TerrainLodPlan.Column neighbour=wide.columns().get(TerrainLodPlan.key(nx>>4,nz>>4));
                        if (neighbour==null || level.getChunkSource().getChunkNow(neighbour.cx(),neighbour.cz())==null) {
                            continue; // Do not infer ground in unavailable or intentionally omitted terrain.
                        }
                        int edgeStep=Math.min(stride,neighbour.stride());
                        for (int d=0;d<stride;d+=edgeStep) {
                            Surface below=lodSurface(neighbour,nx+(side<=3?d:0),nz+(side>=4?d:0));
                            if (below==null || below.height>=top.height-1e-4F) continue;
                            final int sideIndex=side;
                            int edgeX=x+(side<=3?d:side==5?stride:0);
                            int edgeZ=z+(side>=4?d:side==3?stride:0);
                            TerrainLodFaces.split(below.height,top.height,(section,lo,hi) -> lodQuad(
                                groups,column,section,top,sideIndex,TerrainLodFaces.side(sideIndex,edgeX-bx,edgeZ-bz,edgeStep,lo,hi)));
                        }
                    }
                }
            }
            return groups;
        }

        void lodQuad(Map<Integer,SectionData> groups,TerrainLodPlan.Column c,int sy,Surface material,int direction,float[] positions) {
            SectionData data=groups.computeIfAbsent(sy,y -> new SectionData(c.cx(),y,c.cz()));
            SectionData.Bucket b = data.buckets[material.material];
            var sprite=material.sprite;
            float u0=sprite.getU0(), u1=sprite.getU1(), v0=sprite.getV0(), v1=sprite.getV1();
            int tint=material.tint;
            byte cr=(byte)channel(tint==-1?1.0F:ARGB.redFloat(tint));
            byte cg=(byte)channel(tint==-1?1.0F:ARGB.greenFloat(tint));
            byte cb=(byte)channel(tint==-1?1.0F:ARGB.blueFloat(tint));
            for (int v=0;v<4;v++) {
                b.positions.add(positions[v*3]);
                b.positions.add(positions[v*3+1]-(sy<<4));
                b.positions.add(positions[v*3+2]);
                b.uvs.add(v==0||v==3?u0:u1);
                b.uvs.add(v<2?v1:v0);
                b.colors.add(cr);
                b.colors.add(cg);
                b.colors.add(cb);
                b.colors.add((byte)255);
            }
            b.sprites.add(spriteId(sprite));
            b.directions.add((byte)direction);
            b.emissions.add((byte)material.emission);
        }

        record Surface(float height,TextureAtlasSprite sprite,int tint,int material,int emission) {}

        String wideSummary() {
            if (wide==null) return "";
            int captured=wide.columns().size()-lostColumns.size();
            int unavailable=wide.requested()-captured;
            return "Full geometry: "+wide.detailed().size()+"/"+wide.requestedDetailedColumns()+" requested inner columns, radius "+wide.cutoff(0)
                +", missing "+wide.unavailableDetailedColumns()+" unloaded; "+(surfaceMode?"captured surface envelope ("+surfaceOmittedSections+" underground sections omitted)":"captured at full dimension height")+". Terrain coverage: "
                + captured + "/" + wide.requested() + " requested columns, "
                + unavailable + " omitted (unloaded " + (wide.requested()-wide.loaded())
                + ", far budget " + wide.budgetOmitted() + ", lost " + lostColumns.size() + ").";
        }

        void writeWideManifest(Writer w) throws IOException {
            if (wide==null) return;
            int[] counts = new int[4];
            for (var col:wide.columns().values()) {
                if (!lostColumns.contains(TerrainLodPlan.key(col.cx(),col.cz()))) counts[col.tier()]++;
            }
            w.write("\"terrain_coverage\":{\"mode\":\"loaded_chunk_lod\",\"grid\":\"chebyshev\","
                +"\"radius_chunks\":"+wide.radius()+",\"center_chunk\":["+wide.cx()+","+wide.cz()+"],"
                +"\"requested_columns\":"+wide.requested()+",\"loaded_columns\":"+wide.loaded()+","
                +"\"captured_columns\":"+(wide.columns().size()-lostColumns.size())+","
                +"\"unloaded_columns\":"+(wide.requested()-wide.loaded())+",\"lost_columns\":"+lostColumns.size()+","
                +"\"full_detail_radius_chunks\":"+wide.cutoff(0)+",\"full_detail_requested_columns\":"+wide.requestedDetailedColumns()+","
                +"\"full_detail_unloaded_columns\":"+wide.unavailableDetailedColumns()+",\"full_height_geometry\":"+(!surfaceMode)+","
                +"\"vertical_capture_mode\":\""+(surfaceMode?"surface":"full")+"\",\"surface_omitted_sections\":"+surfaceOmittedSections+","
                +"\"budget_omitted_columns\":"+wide.budgetOmitted()+",\"detail_budget_demoted_columns\":"+wide.detailFallback()+","
                +"\"y_min\":"+wide.minY()+",\"y_max\":"+wide.maxY()+","
                +"\"max_detail_sections\":"+wide.settings().maxDetailSections()+",\"max_loaded_columns\":"+wide.settings().maxLoadedColumns()+","
                +"\"columns_per_tick\":"+wide.settings().columnsPerTick()+",\"tick_budget_ms\":"+wide.settings().tickBudgetMs()+",\"tiers\":[");
            for (int i=0;i<4;i++) {
                if (i>0) w.write(',');
                w.write("{\"tier\":"+i+",\"max_distance_chunks\":"+wide.cutoff(i)+",\"sample_stride\":"+wide.stride(i)
                    +",\"columns\":"+counts[i]+",\"quads\":"+tierQuads[i]+"}");
            }
            w.write("],\"exact_archive_radius_chunks\":"+wide.cutoff(0)+",\"preview_full_radius_chunks\":"+TerrainLodPlan.MIN_FULL_RADIUS+",\"preview_columns\":"+previewColumns.size()+",\"archive_disk_limit_bytes\":"+SectionWriter.DISK_LIMIT+",\"archive_bytes_written\":"+writer.bytesWritten+",\"captured_runs\":[");
            boolean first=true;
            for(int z=wide.cz()-wide.radius();z<=wide.cz()+wide.radius();z++) {
                int runStart=0, runTier=-1;
                for(int x=wide.cx()-wide.radius();x<=wide.cx()+wide.radius()+1;x++) {
                    long key=TerrainLodPlan.key(x,z);
                    TerrainLodPlan.Column col=wide.columns().get(key);
                    int tier=col==null||lostColumns.contains(key)?-1:col.tier();
                    if(tier!=runTier) {
                        if(runTier>=0) {
                            if(!first) w.write(',');
                            first=false;
                            w.write("["+z+","+runStart+","+(x-1)+","+runTier+"]");
                        }
                        runStart=x;
                        runTier=tier;
                    }
                }
            }
            w.write("]");
            if(surfaceMode){
                w.write(",\"surface_floor_sections\":[");boolean firstFloor=true;
                for(var col:wide.detailed()){
                    if(!firstFloor)w.write(',');firstFloor=false;
                    w.write("["+col.cx()+","+col.cz()+","+surfaceFloor(col.cx(),col.cz())+"]");
                }
                w.write("]");
            }
            w.write("},\n");
        }


        int animatedSprites;
        void writeAnimatedPack() {
            // Copy only animation sources actually referenced by captured geometry,
            // not the full installed resource pack or unrelated files.
            Path temp=null;
            try {
                temp=Files.createTempFile(outDir,".animated-pack-",".zip");
                long total=0;
                try(var zip=new java.util.zip.ZipOutputStream(Files.newOutputStream(temp))){
                    for(String sprite:sprites){
                        if(animatedSprites>=64)break;
                        int split=sprite.indexOf(':');if(split<=0)continue;
                        String ns=sprite.substring(0,split),name=sprite.substring(split+1);
                        String resource=ns+":textures/"+name+".png";
                        var manager=mc.getResourceManager();
                        var info=manager.getResource(net.minecraft.resources.Identifier.parse(resource+".mcmeta"));
                        if(info.isEmpty())continue;
                        byte[] meta;try(var stream=info.get().open()){meta=stream.readNBytes(65537);}
                        if(meta.length>65536)continue;
                        com.google.gson.JsonObject obj;
                        try{obj=com.google.gson.JsonParser.parseString(new String(meta,StandardCharsets.UTF_8)).getAsJsonObject();}
                        catch(RuntimeException bad){continue;}
                        if(!obj.has("animation"))continue;
                        var img=manager.getResource(net.minecraft.resources.Identifier.parse(resource));
                        if(img.isEmpty())continue;
                        byte[] bytes;try(var stream=img.get().open()){bytes=stream.readNBytes(8*1024*1024+1);}
                        if(bytes.length>8*1024*1024||total+bytes.length>32L*1024*1024)continue;
                        String entry="assets/"+ns+"/textures/"+name+".png";
                        zip.putNextEntry(new java.util.zip.ZipEntry(entry));zip.write(bytes);zip.closeEntry();
                        zip.putNextEntry(new java.util.zip.ZipEntry(entry+".mcmeta"));zip.write(meta);zip.closeEntry();
                        animatedSprites++;total+=bytes.length;
                    }
                }
                if(animatedSprites>0){Files.move(temp,outDir.resolve("original-animations.zip"));temp=null;
                    System.out.println("[worldbridge] saved "+animatedSprites+" original animated sprite sources");}
            }catch(IOException|RuntimeException ex){animatedSprites=0;System.err.println("[worldbridge] animation sources unavailable: "+ex);}
            finally{if(temp!=null)try{Files.deleteIfExists(temp);}catch(IOException ignored){}}
        }

        void writeManifest() throws IOException {
            List<ChunkResult> results = new ArrayList<>(writer.results);
            results.sort(Comparator.comparingInt((ChunkResult r) -> r.cx).thenComparingInt(r -> r.cy).thenComparingInt(r -> r.cz));
            List<int[]> skippedSorted = new ArrayList<>(skippedSections);
            skippedSorted.sort(Comparator.comparingInt((int[] p) -> p[0]).thenComparingInt(p -> p[1]).thenComparingInt(p -> p[2]));
            long totalQuads = writer.quadsTotal.get();
            double seconds = (System.nanoTime() - startNanos) / 1_000_000_000.0;
            int sizeX = max.getX() - min.getX() + 1;
            int sizeY = max.getY() - min.getY() + 1;
            int sizeZ = max.getZ() - min.getZ() + 1;
            Path manifest = outDir.resolve("manifest.json");
            Path pending = outDir.resolve("manifest.tmp");
            try (BufferedWriter w = Files.newBufferedWriter(pending, StandardCharsets.UTF_8)) {
                JsonSink j = new JsonSink(w);
                w.write("{\n\"format\":\"wbridge\",\n\"version\":");
                w.write(MANIFEST_VERSION);
                w.write(",\n\"minecraft_version\":");
                j.string(SharedConstants.getCurrentVersion().name());
                w.write(",\n\"source\":");
                j.string(source);
                w.write(",\n\"is_replay\":" + replay);
                if (shotId != null) {
                    w.write(",\n\"shot_id\":");
                    j.string(shotId);
                }
                w.write(",\n\"world_tick\":" + (worldTick == null ? "null" : worldTick.toString()));
                w.write(",\n\"day_time\":" + (dayTime == null ? "null" : dayTime.toString()));
                w.write(",\n\"rain_level\":" + (rainLevel == null ? "null" : rainLevel.toString()));
                w.write(",\n\"thunder_level\":" + (thunderLevel == null ? "null" : thunderLevel.toString()));
                w.write(",\n\"created_at\":");
                j.string(LocalDateTime.now().toString());
                w.write(",\n\"generator\":{\"name\":\"mcblend\",\"version\":");
                j.string(generatorVersion);
                w.write("},\n");
                w.write("\"region\":{\"min\":[" + min.getX() + "," + min.getY() + "," + min.getZ() + "],\"max\":["
                    + max.getX() + "," + max.getY() + "," + max.getZ() + "],\"size\":[" + sizeX + "," + sizeY + "," + sizeZ + "]},\n");
                writeWideManifest(w);
                w.write("\"chunk_size\":16,\n");
                w.write("\"coordinate_system\":\"Minecraft world coords: +X east, +Y up, +Z south; chunk coords are section coords (block>>4), chunk origin = (cx*16,cy*16,cz*16); .wbc positions are float32 relative to chunk origin; quad vertices 0,1,2,3 are CCW seen from outside; UV origin is top-left of atlas.png\",\n");
                w.write("\"atlas\":{\"file\":\"atlas.png\",\"width\":" + atlasWidth + ",\"height\":" + atlasHeight
                    + ",\"source\":\"TextureAtlas(LOCATION_BLOCKS).getTexture() copied from GPU via TextureUtil.writeAsPNG(mip 0)\",\"sprite_rects\":{");
                for (int i=0;i<sprites.size();i++) {
                    if (i>0) w.write(',');
                    j.string(sprites.get(i));
                    int[] rect=spriteRects.get(i);
                    w.write(":["+rect[0]+","+rect[1]+","+rect[2]+","+rect[3]+"]");
                }
                w.write("}},\n");
                if(animatedSprites>0)w.write("\"animated_pack\":\"original-animations.zip\",\n");
                w.write("\"resource_pack_ids\":[");
                for (int i=0;i<packIds.size();i++) {
                    if (i>0) w.write(',');
                    j.string(packIds.get(i));
                }
                w.write("],\n");
                w.write("\"materials\":["
                    + "{\"name\":\"opaque\",\"render_type\":\"opaque\",\"atlas\":\"atlas.png\"},"
                    + "{\"name\":\"cutout\",\"render_type\":\"cutout\",\"atlas\":\"atlas.png\"},"
                    + "{\"name\":\"translucent\",\"render_type\":\"translucent\",\"atlas\":\"atlas.png\"}"
                    + "],\n");
                w.write("\"sprites\":[");
                for (int i = 0; i < sprites.size(); i++) {
                    if (i > 0) w.write(',');
                    j.string(sprites.get(i));
                }
                w.write("],\n");
                w.write("\"stats\":{\"sections_total\":" + totalSections
                    + ",\"sections_processed\":" + processed
                    + ",\"sections_written\":" + results.size()
                    + ",\"sections_empty\":" + empty
                    + ",\"sections_skipped\":" + skipped
                    + ",\"sections_surface_omitted\":" + surfaceOmittedSections
                    + ",\"quads_total\":" + totalQuads
                    + ",\"fluid_quads\":" + fluidQuads
                    + ",\"export_seconds\":" + round3(seconds)
                    + ",\"main_thread_ms\":" + round3(totalBatchNanos / 1e6)
                    + ",\"main_thread_max_batch_ms\":" + round3(maxBatchNanos / 1e6)
                    + ",\"writer_ms\":" + round3(writer.writeNanos / 1e6)
                    + ",\"sections_per_tick\":" + config.sectionsPerTick
                    + ",\"max_region_blocks\":" + config.maxRegionBlocks + "},\n");
                w.write("\"chunks\":[");
                for (int i = 0; i < results.size(); i++) {
                    ChunkResult r = results.get(i);
                    if (i > 0) w.write(',');
                    w.write("{\"cx\":" + r.cx + ",\"cy\":" + r.cy + ",\"cz\":" + r.cz + ",\"quads\":" + r.quads
                        + ",\"file\":\"chunks/" + r.fileName + "\"");
                    if (wide != null) {
                        var col=wide.columns().get(TerrainLodPlan.key(r.cx,r.cz));
                        w.write(",\"lod\":"+col.tier()+",\"sample_stride\":"+col.stride());
                    }
                    w.write('}');
                }
                w.write("],\n\"preview_chunks\":[");
                var previewResults=new ArrayList<>(writer.previewResults);
                previewResults.sort(java.util.Comparator.comparingInt((ChunkResult r)->r.cz).thenComparingInt(r->r.cx).thenComparingInt(r->r.cy));
                for(int i=0;i<previewResults.size();i++){
                    var r=previewResults.get(i);if(i>0)w.write(',');var p=previewByColumn.get(TerrainLodPlan.key(r.cx,r.cz));
                    w.write("{\"cx\":"+r.cx+",\"cy\":"+r.cy+",\"cz\":"+r.cz+",\"quads\":"+r.quads+",\"file\":\"preview_chunks/"+r.fileName+"\",\"lod\":"+p.tier()+",\"sample_stride\":"+p.stride()+"}");
                }
                w.write("],\n\"skipped_sections\":[");
                for (int i = 0; i < skippedSorted.size(); i++) {
                    int[] p = skippedSorted.get(i);
                    if (i > 0) w.write(',');
                    w.write("[" + p[0] + "," + p[1] + "," + p[2] + "]");
                }
                w.write("]\n}\n");
            }
            try {
                Files.move(pending, manifest, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException unsupported) {
                Files.move(pending, manifest);
            }
        }

        static double round3(double v) {
            return Math.round(v * 1000.0) / 1000.0;
        }

        void fail(String message) {
            if (failed) {
                return;
            }
            failed = true;
            if (shotId != null) {
                shotResult = new ShotResult(shotId, false, skipped, 0, wideSummary());
            }
            System.err.println("[worldbridge] " + message);
            if (mc.player != null) {
                mc.player.displayClientMessage(Component.literal("worldbridge: " + message), false);
            }
            if (writer != null) {
                writer.abort();
            }
        }
    }

    private static int materialIndex(ChunkSectionLayer layer) {
        return switch (layer) {
            case SOLID -> 0;
            case CUTOUT, TRIPWIRE -> 1;
            case TRANSLUCENT -> 2;
        };
    }

    private static final class SectionData {
        final int cx, cy, cz;
        final Bucket[] buckets = {new Bucket(), new Bucket(), new Bucket()};

        SectionData(int cx, int cy, int cz) {
            this.cx = cx;
            this.cy = cy;
            this.cz = cz;
        }

        int quadCount() {
            int n = 0;
            for (Bucket b : buckets) {
                n += b.quads();
            }
            return n;
        }

        static final class Bucket {
            final FloatList positions = new FloatList();
            final FloatList uvs = new FloatList();
            final ByteList colors = new ByteList();
            final IntList sprites = new IntList();
            final ByteList directions = new ByteList();
            final ByteList emissions = new ByteList();

            int quads() {
                return sprites.size;
            }
        }
    }

    private static final class ChunkResult {
        final int cx, cy, cz, quads;
        final String fileName;

        ChunkResult(int cx, int cy, int cz, int quads, String fileName) {
            this.cx = cx;
            this.cy = cy;
            this.cz = cz;
            this.quads = quads;
            this.fileName = fileName;
        }
    }

    private static final class SectionTask {
        final int cx, cy, cz;
        final SectionData data;
        final boolean preview;

        SectionTask(int cx, int cy, int cz, SectionData data,boolean preview) {
            this.cx = cx;
            this.cy = cy;
            this.cz = cz;
            this.data = data;this.preview=preview;
        }
    }

    private static final class SectionWriter {
        static final SectionTask POISON = new SectionTask(0, 0, 0, null,false);
        static final long DISK_LIMIT=4L*1024*1024*1024;
        static final long DISK_RESERVE=1024L*1024*1024;
        final Path chunksDir,previewDir;
        final BlockingQueue<SectionTask> queue = new LinkedBlockingQueue<>();
        final ConcurrentLinkedQueue<ChunkResult> results = new ConcurrentLinkedQueue<>();
        final ConcurrentLinkedQueue<ChunkResult> previewResults=new ConcurrentLinkedQueue<>();
        long bytesWritten;
        final AtomicInteger pending = new AtomicInteger();
        final AtomicLong quadsTotal = new AtomicLong();
        volatile long writeNanos;
        volatile Throwable error;
        volatile boolean stopped;
        final Thread thread;

        SectionWriter(Path chunksDir,Path previewDir) throws IOException {
            this.chunksDir = chunksDir;this.previewDir=previewDir;Files.createDirectories(previewDir);
            if(Files.getFileStore(chunksDir).getUsableSpace()<DISK_RESERVE)throw new IOException("Terrain archive needs at least 1 GiB free disk space");
            this.thread = new Thread(this::run, "mcblend-writer");
            this.thread.setDaemon(true);
            this.thread.start();
        }

        void submit(int cx, int cy, int cz, SectionData data) {
            pending.incrementAndGet();
            queue.add(new SectionTask(cx, cy, cz, data,false));
        }

        void submitPreview(int cx,int cy,int cz,SectionData data){pending.incrementAndGet();queue.add(new SectionTask(cx,cy,cz,data,true));}

        boolean idle() {
            return pending.get() == 0;
        }

        void run() {
            while (true) {
                SectionTask task;
                try {
                    task = queue.take();
                } catch (InterruptedException e) {
                    break;
                }
                if (task == POISON) {
                    break;
                }
                try {
                    if (error == null) {
                        long t0 = System.nanoTime();
                        String fileName = task.cx + "_" + task.cy + "_" + task.cz + ".wbc";
                        if(Files.getFileStore(chunksDir).getUsableSpace()<DISK_RESERVE)throw new IOException("Terrain archive stopped before disk reserve was exhausted");
                        Path file=(task.preview?previewDir:chunksDir).resolve(fileName);
                        int quads = writeWbc(file, task.data);
                        long bytes=Files.size(file);if(bytesWritten+bytes>DISK_LIMIT){Files.deleteIfExists(file);throw new IOException("Terrain archive exceeds 4 GiB budget; reduce Exact source archive radius");}bytesWritten+=bytes;
                        writeNanos += System.nanoTime() - t0;
                        (task.preview?previewResults:results).add(new ChunkResult(task.cx, task.cy, task.cz, quads, fileName));
                        if(!task.preview)quadsTotal.addAndGet(quads);
                    }
                } catch (Throwable t) {
                    error = t;
                } finally {
                    pending.decrementAndGet();
                }
            }
            stopped = true;
        }

        void closeAndWait() {
            try {
                queue.add(POISON);
                thread.join();
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }

        void abort() {
            queue.clear();
            queue.add(POISON);
        }
    }

    /** Writes one .wbc file: 24-byte little-endian header + zlib-compressed arrays grouped by material. */
    private static int writeWbc(Path file, SectionData data) throws IOException {
        int n0 = data.buckets[0].quads();
        int n1 = data.buckets[1].quads();
        int n2 = data.buckets[2].quads();
        int nq = n0 + n1 + n2;
        int posBytes = nq * 48;
        int uvBytes = nq * 32;
        int colBytes = nq * 16;
        int metaBytes = nq * 6;
        int payloadSize = posBytes + uvBytes + colBytes + metaBytes;
        ByteBuffer buf = ByteBuffer.allocate(payloadSize).order(ByteOrder.LITTLE_ENDIAN);
        FloatBuffer fb = buf.asFloatBuffer();
        for (SectionData.Bucket b : data.buckets) {
            if (b.positions.size > 0) {
                fb.put(b.positions.data, 0, b.positions.size);
            }
        }
        for (SectionData.Bucket b : data.buckets) {
            if (b.uvs.size > 0) {
                fb.put(b.uvs.data, 0, b.uvs.size);
            }
        }
        buf.position(posBytes + uvBytes);
        for (SectionData.Bucket b : data.buckets) {
            if (b.colors.size > 0) {
                buf.put(b.colors.data, 0, b.colors.size);
            }
        }
        buf.position(posBytes + uvBytes + colBytes);
        for (int mat = 0; mat < 3; mat++) {
            SectionData.Bucket b = data.buckets[mat];
            for (int i = 0; i < b.quads(); i++) {
                buf.putShort((short) mat);
                buf.putShort((short) b.sprites.data[i]);
                buf.put(b.directions.data[i]);
                buf.put(b.emissions.data[i]);
            }
        }
        byte[] payload = buf.array();
        byte[] compressed = zlibCompress(payload);
        ByteBuffer out = ByteBuffer.allocate(WBC_HEADER_SIZE + compressed.length).order(ByteOrder.LITTLE_ENDIAN);
        out.put(WBC_MAGIC);
        out.putShort((short) WBC_VERSION);
        out.putShort((short) 0);
        out.putInt(nq);
        out.putInt(n0);
        out.putInt(n1);
        out.putInt(n2);
        out.put(compressed);
        Files.write(file, out.array());
        return nq;
    }

    private static byte[] zlibCompress(byte[] data) {
        Deflater deflater = new Deflater(6);
        try {
            deflater.setInput(data);
            deflater.finish();
            byte[] out = new byte[Math.max(64, data.length / 2)];
            int len = 0;
            while (!deflater.finished()) {
                if (len == out.length) {
                    out = Arrays.copyOf(out, out.length * 2);
                }
                len += deflater.deflate(out, len, out.length - len);
            }
            return Arrays.copyOf(out, len);
        } finally {
            deflater.end();
        }
    }

    /** Recording VertexConsumer used to call the vanilla LiquidBlockRenderer for each fluid block. */
    private static final class FluidVertexRecorder implements VertexConsumer {
        float[] px = new float[64], py = new float[64], pz = new float[64];
        float[] uu = new float[64], vv = new float[64];
        float[] nx = new float[64], ny = new float[64], nz = new float[64];
        byte[] cr = new byte[64], cg = new byte[64], cb = new byte[64], ca = new byte[64];
        int count;

        void reset() {
            count = 0;
        }

        private void ensure() {
            if (count == px.length) {
                int nlen = px.length * 2;
                px = Arrays.copyOf(px, nlen); py = Arrays.copyOf(py, nlen); pz = Arrays.copyOf(pz, nlen);
                uu = Arrays.copyOf(uu, nlen); vv = Arrays.copyOf(vv, nlen);
                nx = Arrays.copyOf(nx, nlen); ny = Arrays.copyOf(ny, nlen); nz = Arrays.copyOf(nz, nlen);
                cr = Arrays.copyOf(cr, nlen); cg = Arrays.copyOf(cg, nlen); cb = Arrays.copyOf(cb, nlen); ca = Arrays.copyOf(ca, nlen);
            }
        }

        private static byte clampByte(int v) {
            return (byte) Math.max(0, Math.min(255, v));
        }

        @Override
        public VertexConsumer addVertex(float x, float y, float z) {
            ensure();
            int i = count++;
            px[i] = x; py[i] = y; pz[i] = z;
            uu[i] = 0.0F; vv[i] = 0.0F;
            nx[i] = 0.0F; ny[i] = 1.0F; nz[i] = 0.0F;
            cr[i] = (byte) 255; cg[i] = (byte) 255; cb[i] = (byte) 255; ca[i] = (byte) 255;
            return this;
        }

        @Override
        public VertexConsumer setColor(int r, int g, int b, int a) {
            if (count > 0) {
                int i = count - 1;
                cr[i] = clampByte(r);
                cg[i] = clampByte(g);
                cb[i] = clampByte(b);
                ca[i] = clampByte(a);
            }
            return this;
        }

        @Override
        public VertexConsumer setColor(int argb) {
            return setColor((argb >> 16) & 255, (argb >> 8) & 255, argb & 255, (argb >>> 24) & 255);
        }

        @Override
        public VertexConsumer setUv(float u, float v) {
            if (count > 0) {
                int i = count - 1;
                uu[i] = u;
                vv[i] = v;
            }
            return this;
        }

        @Override
        public VertexConsumer setUv1(int u, int v) {
            return this;
        }

        @Override
        public VertexConsumer setUv2(int u, int v) {
            return this;
        }

        @Override
        public VertexConsumer setNormal(float x, float y, float z) {
            if (count > 0) {
                int i = count - 1;
                nx[i] = x; ny[i] = y; nz[i] = z;
            }
            return this;
        }

        @Override
        public VertexConsumer setLineWidth(float width) {
            return this;
        }
    }

    private static final class FloatList {
        float[] data = new float[256];
        int size;

        void add(float v) {
            if (size == data.length) {
                data = Arrays.copyOf(data, data.length * 2);
            }
            data[size++] = v;
        }
    }

    private static final class IntList {
        int[] data = new int[128];
        int size;

        void add(int v) {
            if (size == data.length) {
                data = Arrays.copyOf(data, data.length * 2);
            }
            data[size++] = v;
        }
    }

    private static final class ByteList {
        byte[] data = new byte[256];
        int size;

        void add(byte v) {
            if (size == data.length) {
                data = Arrays.copyOf(data, data.length * 2);
            }
            data[size++] = v;
        }
    }

    private static final class JsonSink {
        private final Writer w;

        JsonSink(Writer w) {
            this.w = w;
        }

        void string(String value) throws IOException {
            w.write('"');
            for (int i = 0; i < value.length(); i++) {
                char c = value.charAt(i);
                switch (c) {
                    case '"' -> w.write("\\\"");
                    case '\\' -> w.write("\\\\");
                    case '\n' -> w.write("\\n");
                    case '\r' -> w.write("\\r");
                    case '\t' -> w.write("\\t");
                    default -> {
                        if (c < 0x20) {
                            w.write(String.format("\\u%04x", (int) c));
                        } else {
                            w.write(c);
                        }
                    }
                }
            }
            w.write('"');
        }
    }
}




