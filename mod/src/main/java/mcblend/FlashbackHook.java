package mcblend;

import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.file.Path;
import java.util.List;
import java.util.TreeMap;
import net.minecraft.world.phys.Vec3;

/** Reflection-only bridge to the dev-only Flashback mod (no compile dependency, no Flashback code copied). */
public final class FlashbackHook {
    private static final String FB = "com.moulberry.flashback.Flashback";
    private static Class<?> fbClass;

    private FlashbackHook() {
    }

    private static Class<?> fb() throws Exception {
        if (fbClass == null) {
            fbClass = Class.forName(FB);
        }
        return fbClass;
    }

    public static boolean isAvailable() {
        try {
            fb();
            return true;
        } catch (Throwable t) {
            return false;
        }
    }

    public static Object call(String name, Class<?>[] types, Object... args) throws Exception {
        Method m = fb().getMethod(name, types);
        return m.invoke(null, args);
    }

    public static Object call(String name) throws Exception {
        return call(name, new Class<?>[0]);
    }

    public static Object field(String name) throws Exception {
        Field f = fb().getField(name);
        return f.get(null);
    }

    public static void setField(String name, Object value) throws Exception {
        fb().getField(name).set(null, value);
    }

    public static boolean isInReplay() {
        try {
            return Boolean.TRUE.equals(call("isInReplay"));
        } catch (Throwable t) {
            return false;
        }
    }

    public static Object getReplayServer() {
        try {
            return call("getReplayServer");
        } catch (Throwable t) {
            return null;
        }
    }

    public static double partialReplayTick(Object replayServer) {
        try {
            Object value = replayServer.getClass().getMethod("getPartialReplayTick").invoke(replayServer);
            return ((Number) value).doubleValue();
        } catch (Throwable t) {
            return 0.0;
        }
    }

    public static int totalReplayTicks(Object replayServer) {
        Object v = recordCall(replayServer, "getTotalReplayTicks");
        return v == null ? 0 : ((Number) v).intValue();
    }

    public static int replayTick(Object replayServer) {
        Object v = recordCall(replayServer, "getReplayTick");
        return v == null ? 0 : ((Number) v).intValue();
    }

    /** Null if the expected Flashback API is missing or playback is not paused. */
    static Integer pausedReplayTick(Object replayServer) {
        if (replayServer == null) {
            return null;
        }
        try {
            Class<?> type = replayServer.getClass();
            if (!type.getField("replayPaused").getBoolean(replayServer)) {
                return null;
            }
            return ((Number) type.getMethod("getReplayTick").invoke(replayServer)).intValue();
        } catch (ReflectiveOperationException | ClassCastException e) {
            return null;
        }
    }

    static int exportExpectedFrames(Object job) {
        try {
            return job.getClass().getField("progressOutOf").getInt(job);
        } catch (ReflectiveOperationException e) {
            return 0;
        }
    }

    public static void setReplayPaused(Object replayServer, boolean paused) throws Exception {
        replayServer.getClass().getField("replayPaused").setBoolean(replayServer, paused);
    }

    public static void seekReplay(Object replayServer, int tick) throws Exception {
        replayServer.getClass().getMethod("goToReplayTick", int.class).invoke(replayServer, tick);
    }

    public static Path replayFolder() throws Exception {
        return (Path) call("getReplayFolder");
    }

    public static void startRecording() throws Exception {
        call("startRecordingReplay");
    }

    public static void finishRecording() throws Exception {
        call("finishRecordingReplay");
    }

    public static void setQuickSave() throws Exception {
        Object config = call("getConfig");
        Object controls = config.getClass().getField("recordingControls").get(config);
        controls.getClass().getField("quicksave").setBoolean(controls, true);
    }

    public static void openReplayWorld(Path zip) throws Exception {
        call("openReplayWorld", new Class<?>[]{Path.class}, zip);
    }

    public static Object getEditorState(Object replayServer) throws Exception {
        return replayServer.getClass().getMethod("getEditorState").invoke(replayServer);
    }

    @SuppressWarnings("unchecked")
    public static void configureFovTrack(Object replayServer, int startTick, int endTick, float startFov, float endFov) throws Exception {
        Object state = getEditorState(replayServer);
        Class<?> stateClass = state.getClass();
        long stamp = (long) stateClass.getMethod("acquireWrite").invoke(state);
        try {
            Object scene = stateClass.getMethod("getCurrentScene", long.class).invoke(state, stamp);
            List<Object> tracks = (List<Object>) scene.getClass().getField("keyframeTracks").get(scene);
            Class<?> trackClass = Class.forName("com.moulberry.flashback.state.KeyframeTrack");
            Class<?> keyframeTypeClass = Class.forName("com.moulberry.flashback.keyframe.KeyframeType");
            Class<?> interpClass = Class.forName("com.moulberry.flashback.keyframe.interpolation.InterpolationType");
            Object linear = Enum.valueOf((Class) interpClass, "LINEAR");
            Object fovType = Class.forName("com.moulberry.flashback.keyframe.types.FOVKeyframeType").getField("INSTANCE").get(null);
            Object fovTrack = trackClass.getConstructor(keyframeTypeClass).newInstance(fovType);
            trackClass.getField("enabled").setBoolean(fovTrack, true);
            TreeMap<Integer, Object> fovKeys = (TreeMap<Integer, Object>) trackClass.getField("keyframesByTick").get(fovTrack);
            Class<?> fovKeyframeClass = Class.forName("com.moulberry.flashback.keyframe.impl.FOVKeyframe");
            Constructor<?> fovCtor = fovKeyframeClass.getConstructor(float.class, interpClass);
            fovKeys.put(startTick, fovCtor.newInstance(startFov, linear));
            fovKeys.put(endTick, fovCtor.newInstance(endFov, linear));
            tracks.add(fovTrack);
        } finally {
            stateClass.getMethod("release", long.class).invoke(state, stamp);
        }
    }

    /** Adds linear FOV and camera keyframe tracks to the replay editor state (test scene for camera export). */
    @SuppressWarnings("unchecked")
    public static void configureCameraPath(Object replayServer, int startTick, int endTick,
                                           double sx, double sy, double sz, float startYaw, float startPitch, float startRoll,
                                           double ex, double ey, double ez, float endYaw, float endPitch, float endRoll,
                                           float startFov, float endFov) throws Exception {
        Object state = getEditorState(replayServer);
        Class<?> stateClass = state.getClass();
        long stamp = (long) stateClass.getMethod("acquireWrite").invoke(state);
        try {
            Object scene = stateClass.getMethod("getCurrentScene", long.class).invoke(state, stamp);
            List<Object> tracks = (List<Object>) scene.getClass().getField("keyframeTracks").get(scene);
            Class<?> trackClass = Class.forName("com.moulberry.flashback.state.KeyframeTrack");
            Class<?> keyframeTypeClass = Class.forName("com.moulberry.flashback.keyframe.KeyframeType");
            Class<?> interpClass = Class.forName("com.moulberry.flashback.keyframe.interpolation.InterpolationType");
            Object linear = Enum.valueOf((Class) interpClass, "LINEAR");

            Object fovType = Class.forName("com.moulberry.flashback.keyframe.types.FOVKeyframeType").getField("INSTANCE").get(null);
            Object fovTrack = trackClass.getConstructor(keyframeTypeClass).newInstance(fovType);
            trackClass.getField("enabled").setBoolean(fovTrack, true);
            TreeMap<Integer, Object> fovKeys = (TreeMap<Integer, Object>) trackClass.getField("keyframesByTick").get(fovTrack);
            Class<?> fovKeyframeClass = Class.forName("com.moulberry.flashback.keyframe.impl.FOVKeyframe");
            Constructor<?> fovCtor = fovKeyframeClass.getConstructor(float.class, interpClass);
            fovKeys.put(startTick, fovCtor.newInstance(startFov, linear));
            fovKeys.put(endTick, fovCtor.newInstance(endFov, linear));
            tracks.add(fovTrack);

            Object camType = Class.forName("com.moulberry.flashback.keyframe.types.CameraKeyframeType").getField("INSTANCE").get(null);
            Object camTrack = trackClass.getConstructor(keyframeTypeClass).newInstance(camType);
            trackClass.getField("enabled").setBoolean(camTrack, true);
            TreeMap<Integer, Object> camKeys = (TreeMap<Integer, Object>) trackClass.getField("keyframesByTick").get(camTrack);
            Class<?> camKeyframeClass = Class.forName("com.moulberry.flashback.keyframe.impl.CameraKeyframe");
            Constructor<?> camCtor = camKeyframeClass.getConstructor(org.joml.Vector3d.class, float.class, float.class, float.class, interpClass);
            camKeys.put(startTick, camCtor.newInstance(new org.joml.Vector3d(sx, sy, sz), startYaw, startPitch, startRoll, linear));
            camKeys.put(endTick, camCtor.newInstance(new org.joml.Vector3d(ex, ey, ez), endYaw, endPitch, endRoll, linear));
            tracks.add(camTrack);

            Object visuals = stateClass.getField("replayVisuals").get(state);
            visuals.getClass().getField("overrideRoll").setBoolean(visuals, false);
            visuals.getClass().getField("overrideRollAmount").setFloat(visuals, 0.0F);
        } finally {
            stateClass.getMethod("release", long.class).invoke(state, stamp);
        }
    }

    public static Object currentExportJob() {
        try {
            return field("EXPORT_JOB");
        } catch (Throwable t) {
            return null;
        }
    }

    public static void setExportJob(Object job) throws Exception {
        setField("EXPORT_JOB", job);
    }

    public static boolean isRunning(Object exportJob) {
        try {
            return Boolean.TRUE.equals(exportJob.getClass().getMethod("isRunning").invoke(exportJob));
        } catch (Throwable t) {
            return false;
        }
    }

    public static int extraDummyFrames(Object exportJob) {
        try {
            Field f = exportJob.getClass().getDeclaredField("extraDummyFrames");
            f.setAccessible(true);
            return f.getInt(exportJob);
        } catch (Throwable t) {
            return 0;
        }
    }

    public static double exportRelativeTick(Object exportJob) {
        try {
            return ((Number) exportJob.getClass().getMethod("getCurrentTickDouble").invoke(exportJob)).doubleValue();
        } catch (Throwable t) {
            return 0.0;
        }
    }

    public static Object exportSettings(Object exportJob) {
        try {
            return exportJob.getClass().getMethod("getSettings").invoke(exportJob);
        } catch (Throwable t) {
            return null;
        }
    }

    public static Object recordCall(Object target, String name) {
        try {
            return target.getClass().getMethod(name).invoke(target);
        } catch (Throwable t) {
            return null;
        }
    }

    public static int exportInt(Object settings, String name) {
        Object v = recordCall(settings, name);
        return v == null ? 0 : ((Number) v).intValue();
    }

    public static double exportDouble(Object settings, String name) {
        Object v = recordCall(settings, name);
        return v == null ? 0.0 : ((Number) v).doubleValue();
    }

    /** Creates a Flashback ExportJob (PNG sequence, deterministic frames) via reflection. */
    public static Object createPngExportJob(Path outputDir, Object editorState, Vec3 initialPos, float initialYaw,
                                            float initialPitch, int startTick, int endTick, double fps, int width,
                                            int height) throws Exception {
        String prefix = "com.moulberry.flashback.";
        Class<?> settingsClass = Class.forName(prefix + "exporting.ExportSettings");
        Class<?> editorStateClass = Class.forName(prefix + "state.EditorState");
        Class<?> containerClass = Class.forName(prefix + "combo_options.VideoContainer");
        Class<?> codecClass = Class.forName(prefix + "combo_options.VideoCodec");
        Class<?> audioClass = Class.forName(prefix + "combo_options.AudioCodec");
        Object png = Enum.valueOf((Class) containerClass, "PNG_SEQUENCE");
        Object h264 = Enum.valueOf((Class) codecClass, "H264");
        Object aac = Enum.valueOf((Class) audioClass, "AAC");
        Constructor<?> ctor = settingsClass.getConstructor(
            String.class, editorStateClass, Vec3.class, float.class, float.class, int.class, int.class, int.class, int.class,
            double.class, boolean.class, containerClass, codecClass, String.class, int.class, boolean.class, boolean.class,
            boolean.class, boolean.class, boolean.class, audioClass, Path.class, String.class);
        Object settings = ctor.newInstance("worldbridge_camera", editorState, initialPos, initialYaw, initialPitch,
            width, height, startTick, endTick, fps, true, png, h264, null, 1000, false, false, true, false, false, aac,
            outputDir, "%04d");
        Class<?> jobClass = Class.forName(prefix + "exporting.ExportJob");
        Constructor<?> jobCtor = jobClass.getConstructor(settingsClass);
        return jobCtor.newInstance(settings);
    }

    public static void runJob(Object exportJob) throws Exception {
        exportJob.getClass().getMethod("run").invoke(exportJob);
    }
}
