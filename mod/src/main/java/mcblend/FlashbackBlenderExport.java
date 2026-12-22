package mcblend;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.UUID;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.client.Minecraft;
import net.minecraft.core.BlockPos;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import net.minecraft.network.chat.Component;

/** Optional native Flashback 0.39.10 one-click paired export. All state belongs to the client thread. */
public final class FlashbackBlenderExport {
    private static final String ROOT = "com.moulberry.flashback.";
    private static final String WINDOW = ROOT + "editor.ui.windows.StartExportWindow";
    private static final String IMGUI = "imgui.moulberry90.ImGui";
    private static final int[] radius = {16};
    private static final int[] fullRadius = {16};
    private static final int[] maxColumns={20000};
    private static boolean surface=true;
    private static boolean archiveFollowsRadius=true;
    private static int previousRadius=16;
    private static int configuredFullRadius=16;
    private static long lastConfigRead;
    private static State state;
    private static String lastStatus = "Open Export to Blender to prepare a paired shot.";
    private static boolean uiFailure;
    private static boolean reportedMenu,reportedControls;
    private enum Phase { SEEK, TERRAIN, SCHEDULED, RUNNING }
    private static final class State {
        final Object replay, settings, job;
        final Path reference;
        final int startTick, endTick, chunks, detailChunks, maxColumns;
        final boolean surface;
        Phase phase = Phase.SEEK;
        String ownedShot;
        String surfaceFailure;
        int stableTicks;
        Object settledLevel;
        long settledChunk;
        long phaseStarted = System.nanoTime();
        State(Object replay, Object settings, Object job, Path reference, int start, int end, int chunks,int detailChunks,boolean surface,int maxColumns) {
            this.replay=replay; this.settings=settings; this.job=job; this.reference=reference;
            this.startTick=start;this.endTick=end;this.chunks=chunks;this.detailChunks=detailChunks;this.surface=surface;this.maxColumns=maxColumns;
        }
        void phase(Phase next) { phase=next; phaseStarted=System.nanoTime(); }
        boolean expired(long seconds) { return System.nanoTime()-phaseStarted > seconds*1_000_000_000L; }
    }

    private FlashbackBlenderExport() {}
    static boolean owns(String id){return state!=null && id!=null && id.equals(state.ownedShot);}
    public static boolean supported() {
        return FabricLoader.getInstance().getModContainer("flashback")
            .map(mod -> mod.getMetadata().getVersion().getFriendlyString().matches("0\\.39\\.10(?:[-+].*)?"))
            .orElse(false);
    }
    private static Object ui(String name, Class<?>[] types, Object... args) throws ReflectiveOperationException {
        return Class.forName(IMGUI).getMethod(name, types).invoke(null, args);
    }
    private static Object ui(String name) throws ReflectiveOperationException { return ui(name,new Class<?>[0]); }
    private static boolean uiButton(String name) throws ReflectiveOperationException {
        return Boolean.TRUE.equals(ui("button",new Class<?>[]{String.class},name));
    }
    private static boolean uiMenuItem(String name) throws ReflectiveOperationException {
        return Boolean.TRUE.equals(ui("menuItem",new Class<?>[]{String.class},name));
    }
    private static void uiText(String label) throws ReflectiveOperationException {
        ui("textWrapped",new Class<?>[]{String.class},label);
    }
    private static Field declared(Class<?> cls, String name) throws ReflectiveOperationException {
        Field f=cls.getDeclaredField(name); f.setAccessible(true);return f;
    }
    private static Method declared(Class<?> cls, String name, Class<?>... types) throws ReflectiveOperationException {
        Method m=cls.getDeclaredMethod(name,types);m.setAccessible(true);return m;
    }
    private static void message(Minecraft mc,String msg) {
        lastStatus=msg;
        if(mc.player!=null)mc.player.displayClientMessage(Component.literal("MCBlend: "+msg),false);
    }
    private static void uiUnavailable(Exception e) {
        if(!uiFailure) {
            uiFailure=true;
            System.err.println("MCBlend: Flashback menu integration unavailable: "+e);
            message(Minecraft.getInstance(),"Flashback menu integration unavailable; /worldbridge commands still work.");
        }
    }
    /** Called inside StartExportWindow's modal (after native capture/video/audio controls). */
    public static void renderExportControls() {
        if(!supported() || uiFailure)return;
        if(!reportedControls){reportedControls=true;System.out.println("[MCBlend] Native Flashback export modal hook active.");}
        try {
            ui("separator");
            uiText("MCBlend - Export to Blender");
            boolean busy=state!=null || ShotExport.active() || CameraCapture.isActive()
                || WorldBridgeExport.isBusy() || FlashbackHook.currentExportJob()!=null;
            ui("beginDisabled",new Class<?>[]{boolean.class},busy);
            try {
                ui("sliderInt",new Class<?>[]{String.class,int[].class,int.class,int.class},
                    "Total terrain radius (chunks)##mcblend",radius,TerrainLodPlan.MIN_FULL_RADIUS,TerrainLodPlan.MAX_RADIUS);
                radius[0]=Math.max(TerrainLodPlan.MIN_FULL_RADIUS,Math.min(TerrainLodPlan.MAX_RADIUS,radius[0]));
                if(archiveFollowsRadius&&radius[0]!=previousRadius)fullRadius[0]=radius[0];
                previousRadius=radius[0];
                fullRadius[0]=Math.max(TerrainLodPlan.MIN_FULL_RADIUS,Math.min(radius[0],fullRadius[0]));
                int oldArchive=fullRadius[0];
                ui("sliderInt",new Class<?>[]{String.class,int[].class,int.class,int.class},
                    "Exact source archive radius (chunks)##mcblend",fullRadius,TerrainLodPlan.MIN_FULL_RADIUS,radius[0]);
                fullRadius[0]=Math.max(TerrainLodPlan.MIN_FULL_RADIUS,Math.min(radius[0],fullRadius[0]));
                if(oldArchive!=fullRadius[0])archiveFollowsRadius=fullRadius[0]==radius[0];
                long now=System.nanoTime();
                if(now-lastConfigRead>1_000_000_000L){lastConfigRead=now;
                    try{configuredFullRadius=McblendConfig.lodSettings().detailRadius();}catch(java.io.IOException|IllegalArgumentException ignored){}
                }
                ui("sliderInt",new Class<?>[]{String.class,int[].class,int.class,int.class},
                    "Maximum loaded columns (wide coverage budget)##mcblend",maxColumns,1089,66049);
                maxColumns[0]=Math.max(1089,Math.min(66049,maxColumns[0]));
                int effective=fullRadius[0];
                if(uiButton(surface?"Vertical capture: Surface (switch to Full/caves)##mcblend":"Vertical capture: Full/caves (switch to Surface)##mcblend"))surface=!surface;
                uiText("Exact models: first "+effective+" chunks "+(surface?"from conservative surface envelope to world top; underground trips or changes require Full/caves.":"at all heights.")+" Coarse preview beyond 16 can be switched to archived exact geometry in Blender. Beyond archive radius only sampled geometry; changed blocks there require a larger archive. Loaded columns only.");
                uiText("Exact archive columns are guaranteed when loaded; budget limits extra sampled columns. 4 GiB geometry budget; oversized exact requests fail clearly.");
                uiText("Uses selected Flashback range, resolution, FPS and video settings; a reference render is kept.");
                if(uiButton("Export to Blender##mcblend") && !busy) request(Minecraft.getInstance());
            } finally { ui("endDisabled"); }
            if(state!=null)uiText(lastStatus);
        } catch(ReflectiveOperationException | RuntimeException e) { uiUnavailable(e); }
    }

    /** Called inside Flashback's existing main menu bar, with a matching menu/status. */
    public static void renderMenu() {
        if(!supported() || uiFailure)return;
        if(!reportedMenu){reportedMenu=true;System.out.println("[MCBlend] Native Flashback menu hook active.");}
        try {
            if(!Boolean.TRUE.equals(ui("beginMenu",new Class<?>[]{String.class},"MCBlend")))return;
            try {
                if(state==null && uiMenuItem("Export to Blender..."))
                    Class.forName(WINDOW).getMethod("open").invoke(null);
                uiText(lastStatus);
                if(state!=null && (state.phase==Phase.SEEK || state.phase==Phase.TERRAIN)
                        && uiMenuItem("Cancel preparation")) cancel(Minecraft.getInstance(),"Export preparation cancelled.");
                if(state!=null && (state.phase==Phase.SCHEDULED || state.phase==Phase.RUNNING))
                    uiText("Hold ESC during the Flashback render to cancel.");
            } finally {ui("endMenu");}
        }catch(ReflectiveOperationException | RuntimeException e){uiUnavailable(e);}
    }

    private static Object createNativeSettings(Minecraft mc, Path reference) throws Exception {
        Class<?> window=Class.forName(WINDOW);
        Object config=FlashbackHook.call("getConfig");
        Object internal=config.getClass().getField("internalExport").get(config);
        Field defaultPath=internal.getClass().getField("defaultExportPath");
        Object oldPath=defaultPath.get(internal);
        int bitrate=0;
        if(!internal.getClass().getField("useMaximumBitrate").getBoolean(internal)){
            Object imString=declared(window,"bitrate").get(null);
            Class<?> helper=Class.forName(ROOT+"editor.ui.ImGuiHelper");
            String value=(String)helper.getMethod("getString",Class.forName("imgui.moulberry90.type.ImString")).invoke(null,imString);
            bitrate=(Integer)declared(window,"stringToBitrate",String.class).invoke(null,value);
        }
        // This is the exact settings factory used by the inspected 0.39.10 UI after its file dialog.
        // Its transient defaultExportPath write is restored: no change to the user's normal export directory.
        try {
            return declared(window,"lambda$createExportSettings$2",config.getClass(),String.class,int.class,String.class)
                .invoke(null,config,"MCBlend export",bitrate,reference.toString());
        } finally { defaultPath.set(internal,oldPath); }
    }

    private static void request(Minecraft mc) {
        if(state!=null || ShotExport.active() || CameraCapture.isActive()
                || WorldBridgeExport.isBusy() || FlashbackHook.currentExportJob()!=null)return;
        try {
            Object replay=FlashbackHook.getReplayServer();
            if(replay==null || mc.level==null || mc.player==null)throw new IllegalStateException("Open a Flashback replay first.");
            int[] bounds=(int[])declared(Class.forName(WINDOW),"startEndTick").get(null);
            if(bounds==null || bounds.length!=2 || bounds[0]<0 || bounds[1]<=bounds[0])
                throw new IllegalStateException("Select explicit start and end ticks in Flashback first.");
            Object cfg=FlashbackHook.call("getConfig");
            Object in=cfg.getClass().getField("internalExport").get(cfg);
            Object container=in.getClass().getField("container").get(in);
            if(container==null)throw new IllegalStateException("Select a Flashback video container first.");
            String ext=(String)container.getClass().getMethod("extension").invoke(container);
            Path dir=mc.gameDirectory.toPath().resolve("worldbridge_export").resolve("_reference_renders").resolve(UUID.randomUUID().toString());
            boolean png=((Enum<?>)container).name().equals("PNG_SEQUENCE");
            if(png)throw new IllegalStateException("Flashback 0.39.10 cannot initialize PNG Sequence export settings. Select MP4 or another supported video container.");
            // Refuse malformed extension and never overwrite any user path.
            if(!png && (ext==null || !ext.matches("[A-Za-z0-9]{1,12}")))throw new IllegalStateException("Unsupported video extension.");
            Path reference=png?dir.resolve("frames"):dir.resolve("reference."+ext);
            Object settings=createNativeSettings(mc,reference);
            if(settings==null)throw new IllegalStateException("Flashback did not create export settings.");
            int start=FlashbackHook.exportInt(settings,"startTick"), end=FlashbackHook.exportInt(settings,"endTick");
            double fps=FlashbackHook.exportDouble(settings,"framerate");
            if(start<0 || end<=start || end>FlashbackHook.totalReplayTicks(replay)
                    || !Double.isFinite(fps) || fps<1 || fps>240
                    || FlashbackHook.exportInt(settings,"resolutionX")<=0
                    || FlashbackHook.exportInt(settings,"resolutionY")<=0)
                throw new IllegalStateException("Choose a non-empty replay range and 1-240 FPS.");
            Object job=Class.forName(ROOT+"exporting.ExportJob").getConstructor(settings.getClass()).newInstance(settings);
            Files.createDirectories(png?reference:reference.getParent());
            State s=new State(replay,settings,job,reference,start,end,radius[0],fullRadius[0],surface,maxColumns[0]);
            FlashbackHook.setReplayPaused(replay,true);
            FlashbackHook.seekReplay(replay,start);
            state=s;
            declared(Class.forName(WINDOW),"close").setBoolean(null,true);
            message(mc,"Preparing Blender export at replay tick "+start+" ("+s.chunks+" chunks). Keep the timeline paused.");
        }catch(Exception e){
            if(state!=null)cancel(mc,"Could not start Blender export: "+reason(e));
            else message(mc,"Could not start Blender export: "+reason(e));
        }
    }

    private static String reason(Throwable e){
        while(e instanceof java.lang.reflect.InvocationTargetException x && x.getCause()!=null)e=x.getCause();
        return e.getMessage()==null?e.getClass().getSimpleName():e.getMessage();
    }

    /**
     * Native replay getReplayTick() reads TARGET tick, not applied tick. Check currentTick and jumpToTick,
     * then wait 35 consecutive client ticks on the same loaded level (same settling window as live QA).
     */
    private static boolean settled(State s,Minecraft mc) throws ReflectiveOperationException {
        Class<?> cls=s.replay.getClass();
        if(mc.level==null || mc.player==null || !cls.getField("replayPaused").getBoolean(s.replay))return false;
        int pending=((Number)cls.getMethod("jumpToTick").invoke(s.replay)).intValue();
        int applied=declared(cls,"currentTick").getInt(s.replay);
        return pending<0 && applied==s.startTick && FlashbackHook.replayTick(s.replay)==s.startTick;
    }

    private static Long readyCameraChunk(Minecraft mc) {
        if(mc.level==null || mc.gameRenderer==null)return null;
        var camera=mc.gameRenderer.getMainCamera();
        if(camera==null)return null;
        var pos=camera.position();
        if(!Double.isFinite(pos.x) || !Double.isFinite(pos.y) || !Double.isFinite(pos.z))return null;
        BlockPos b=BlockPos.containing(pos);
        int x=b.getX()>>4,z=b.getZ()>>4;
        if(mc.level.getChunkSource().getChunkNow(x,z)==null)return null;
        return ((long)x<<32)^(z&0xffffffffL);
    }

    /** Require the exact persisted paired camera sidecar and successful RC3 initial-state validation. */
    private static void validatePublished(ShotExport.FinishResult finished,State s) throws Exception {
        Path manifest=finished.manifest(),camera=finished.camera();
        if(!Files.isRegularFile(manifest)||!Files.isRegularFile(camera))
            throw new java.io.IOException("Published manifest or camera was not found.");
        String file=camera.getFileName().toString();
        if(!file.endsWith(".json"))throw new java.io.IOException("Invalid camera path.");
        Path blocks=camera.resolveSibling(file.substring(0,file.length()-5)+".blocks.json");
        if(!Files.isRegularFile(blocks))throw new java.io.IOException("Block-motion metadata was not saved.");
        try(var reader=Files.newBufferedReader(blocks)){
            JsonObject b=JsonParser.parseReader(reader).getAsJsonObject();
            int expected=FlashbackHook.exportExpectedFrames(s.job);
            if(!"wbridge-blocks".equals(b.get("format").getAsString())
               || !s.ownedShot.equals(b.get("shot_id").getAsString())
               || !b.get("initial_snapshot_complete").getAsBoolean() || b.get("truncated").getAsBoolean()
               || expected<=0 || b.get("frame_count").getAsInt()!=expected
               || b.get("recorded_until_frame_exclusive").getAsInt()!=expected)
                throw new java.io.IOException("Terrain baseline or block-motion track is incomplete; manifest not copied.");
        }
    }

    /** Called after WorldBridgeExport & ShotExport have advanced, before developer AutoTest. */
    static void tick(Minecraft mc) {
        State s=state;
        if(s==null)return;
        try{
            if(FlashbackHook.getReplayServer()!=s.replay || mc.level==null || mc.player==null){
                cancel(mc,"Replay closed or changed. Blender export cancelled.");return;
            }
            Object current=FlashbackHook.currentExportJob();
            if((s.phase==Phase.SEEK || s.phase==Phase.TERRAIN) && current!=null){
                cancel(mc,"A normal Flashback export started; Blender preparation cancelled.");return;
            }
            switch(s.phase){
                case SEEK -> {
                    if(s.expired(90)){cancel(mc,"Timed out seeking to the export start.");return;}
                    Long chunk=readyCameraChunk(mc);
                    if(!settled(s,mc)||chunk==null){s.stableTicks=0;s.settledLevel=null;return;}
                    if(s.settledLevel!=mc.level||s.settledChunk!=chunk){s.stableTicks=0;s.settledLevel=mc.level;s.settledChunk=chunk;}
                    if(++s.stableTicks<35)return;
                    String error=ShotExport.startChunks(mc,s.chunks,s.detailChunks,s.surface,s.maxColumns);
                    if(error!=null){cancel(mc,error);return;}
                    s.ownedShot=ShotExport.activeId();
                    if(s.ownedShot==null){cancel(mc,"Terrain snapshot did not start.");return;}
                    s.phase(Phase.TERRAIN);
                    message(mc,"Capturing terrain at tick "+s.startTick+"...");
                }
                case TERRAIN -> {
                    if(s.expired(3600)){cancel(mc,"Terrain capture timed out.");return;}
                    if(!settled(s,mc)||mc.level!=s.settledLevel){cancel(mc,"Timeline moved during terrain snapshot.");return;}
                    if(!s.ownedShot.equals(ShotExport.activeId())){cancel(mc,"Terrain capture did not complete.");return;}
                    if(!ShotExport.ready(s.ownedShot)){lastStatus=ShotExport.status();return;}
                    s.phase(Phase.SCHEDULED);
                    FlashbackHook.setExportJob(s.job);
                    message(mc,"Terrain ready. Flashback is rendering; hold ESC to cancel.");
                }
                case SCHEDULED -> {
                    if(s.expired(60))cancel(mc,"Flashback did not start the render.");
                    else if(current!=null && current!=s.job)cancel(mc,"Another Flashback export replaced the Blender job.");
                }
                case RUNNING -> {
                    if(FlashbackHook.isRunning(s.job))return;
                    if(s.surfaceFailure!=null){cancel(mc,"Terrain export stopped: "+s.surfaceFailure);return;}
                    // The run hook records start. Native cancellation/error may return or throw; finishShot
                    // rejects incomplete frame counts and exact owner/metadata mismatches.
                    if(!s.ownedShot.equals(ShotExport.activeId())){cancel(mc,"Capture session was interrupted.");return;}
                    ShotExport.FinishResult finished=ShotExport.finishWithCamera(mc);
                    try{ validatePublished(finished,s); }
                    catch(Exception invalid){ state=null;message(mc,"Export files were kept but not copied to the clipboard: "+reason(invalid));return; }
                    Path manifest=finished.manifest();
                    boolean copied=false;
                    try { mc.keyboardHandler.setClipboard(manifest.toString()); copied=true; } catch(RuntimeException ignored) {}
                    if(mc.player!=null)mc.player.displayClientMessage(ShotExport.resultMessage(manifest),false);
                    state=null;
                    lastStatus=copied?"Blender export complete; manifest path copied.":"Blender export complete; use the chat Copy manifest path link.";
                    message(mc,lastStatus+" Reference render: "+s.reference);
                }
            }
        }catch(Exception e){cancel(mc,"Blender export failed: "+reason(e));}
    }

    /** Mixin at ExportJob.run HEAD: unrelated native jobs are never made part of the automatic take. */
    public static void onNativeJobStarting(Object job){
        State s=state;
        if(s==null)return;
        if(job!=s.job || s.phase!=Phase.SCHEDULED){
            cancel(Minecraft.getInstance(),"Another Flashback export started; Blender capture cancelled.");
            return;
        }
        s.phase(Phase.RUNNING);
    }

    /** Exact 0.39.10 finishFrameNormal returns true for native graceful early exit;
     * the loop drains queued frames and finalizes VideoWriter. Do not stop unrelated jobs. */
    public static boolean abortOwnedTerrainFrame(Object job){
        State s=state;
        if(s==null||s.phase!=Phase.RUNNING||s.job!=job)return false;
        String warning=WorldBridgeExport.archiveValidationIssue();
        if(warning==null)return false;
        s.surfaceFailure=warning;
        System.out.println("[MCBlend] Stopping owned terrain render: "+warning);
        return true;
    }

    private static void cancel(Minecraft mc,String why){
        State s=state;
        state=null;
        if(s!=null){
            if(s.ownedShot!=null && s.ownedShot.equals(ShotExport.activeId()))ShotExport.cancel(why);
            // Never interrupt a running native job, and never clear someone else's job.
            if(s.phase==Phase.SCHEDULED && FlashbackHook.currentExportJob()==s.job && !FlashbackHook.isRunning(s.job)){
                try{FlashbackHook.setExportJob(null);}catch(Exception ignored){}
            }
        }
        message(mc,why+" Existing exports and any reference render files were kept.");
    }
}
