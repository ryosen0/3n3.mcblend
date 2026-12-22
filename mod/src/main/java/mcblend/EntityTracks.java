package mcblend;

import java.io.BufferedWriter;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/** Per-take motion streams with bounded heap and a batched binary spill for longer sequences. */
final class EntityTracks implements AutoCloseable {
    private static final int RECORD_BYTES = 76;
    private static final int MAX_TRACKS = 16_384;
    private static final int MAX_SAMPLES = 8_000_000;
    private static final String[] POSES = {
        "standing", "fall_flying", "sleeping", "swimming", "spin_attack", "crouching", "long_jumping",
        "dying", "croaking", "using_tongue", "sitting", "roaring", "sniffing", "emerging", "digging",
        "sliding", "shooting", "inhaling", "unknown"
    };
    static final int VISIBLE = 1, ON_GROUND = 2, GLOWING = 4, BABY = 8;

    private final String shotId;
    private final int spillLimit;
    private final LinkedHashMap<UUID, Track> tracks = new LinkedHashMap<>();
    private final HashMap<String, Integer> poseIds = new HashMap<>();
    private final ArrayList<String> poses = new ArrayList<>();
    private final HashMap<UUID, Integer> ids = new HashMap<>();
    private final ArrayList<String> opaqueIds = new ArrayList<>();
    private final ArrayList<Sample> frame = new ArrayList<>();
    private final ArrayList<Track> frameTracks = new ArrayList<>();
    private String dimension;
    private int recordedFrames;
    private int count;
    private int inMemory;
    private String reason;
    private Path spillPath;
    private RandomAccessFile spill;

    EntityTracks(String shotId, int spillLimit) {
        this.shotId = shotId;
        this.spillLimit = spillLimit;
        for (String pose : POSES) {
            poseId(pose);
        }
    }

    boolean beginFrame(int ordinal, String currentDimension) {
        if (reason != null) {
            return false;
        }
        if (ordinal != recordedFrames) {
            return truncate("missing committed entity frame");
        }
        if (dimension == null) {
            dimension = currentDimension;
        } else if (!dimension.equals(currentDimension)) {
            return truncate("dimension changed during the rendered take");
        }
        frame.clear();
        frameTracks.clear();
        return true;
    }

    void sample(UUID id, String type, float[] channels, double x, double y, double z, String pose, int flags, UUID vehicle) {
        if (reason != null) {
            return;
        }
        if (count + frame.size() >= MAX_SAMPLES) {
            truncate("entity sample limit reached");
            return;
        }
        Track track = tracks.get(id);
        if (track == null) {
            if (tracks.size() >= MAX_TRACKS) {
                truncate("entity track limit reached");
                return;
            }
            track = new Track(index(id), type);
            tracks.put(id, track);
        } else if (!type.equals(track.type)) {
            truncate("an entity UUID changed registry type within this take");
            return;
        }
        if (track.lastOrdinal == recordedFrames) {
            return; // Avoid double registration of the same entity by multiple client sources.
        }
        track.lastOrdinal = recordedFrames;
        frameTracks.add(track);
        frame.add(new Sample(recordedFrames, x, y, z, channels[0], channels[1], channels[2], channels[3],
            channels[4], channels[5], channels[6], channels[7], channels[8],
            poseId(pose), flags, vehicle == null ? -1 : index(vehicle)));
    }

    void endFrame() {
        if (reason != null) {
            frame.clear();
            frameTracks.clear();
            return;
        }
        // Commit a frame all-or-nothing so a truncated tail can't imply false despawns.
        for (int i = 0; i < frame.size(); i++) {
            frameTracks.get(i).tail.add(frame.get(i));
        }
        count += frame.size();
        inMemory += frame.size();
        recordedFrames++;
        frame.clear();
        frameTracks.clear();
        if (inMemory >= spillLimit) {
            try {
                flush();
            } catch (IOException e) {
                truncate("entity cache could not be written");
                System.err.println("[worldbridge] entities: " + e);
            }
        }
    }

    boolean truncate(String why) {
        if (reason == null) {
            reason = why;
        }
        return false;
    }

    String warning(int frameCount) {
        return recordedFrames == frameCount && reason == null ? null
            : reason == null ? "entity frames were not captured for the complete take" : reason;
    }

    String dimension() {
        return dimension;
    }

    private int poseId(String value) {
        return poseIds.computeIfAbsent(value, key -> {
            poses.add(key);
            return poses.size() - 1;
        });
    }

    private int index(UUID id) {
        return ids.computeIfAbsent(id, key -> {
            // Shot-private ID: no raw account UUID, display name, chat or skin URL in the export.
            opaqueIds.add(UUID.nameUUIDFromBytes((shotId + ":" + key).getBytes(StandardCharsets.UTF_8)).toString());
            return opaqueIds.size() - 1;
        });
    }

    private void flush() throws IOException {
        if (spill == null) {
            spillPath = Files.createTempFile("worldbridge-entity-tracks-", ".bin");
            spill = new RandomAccessFile(spillPath.toFile(), "rw");
        }
        for (Track t : tracks.values()) {
            if (t.tail.isEmpty()) {
                continue;
            }
            // Offsets are published only after the whole chunk writes successfully.
            ByteBuffer chunk = ByteBuffer.allocate(Math.multiplyExact(t.tail.size(), RECORD_BYTES));
            for (Sample sample : t.tail) {
                sample.pack(chunk);
            }
            long start = spill.length();
            spill.seek(start);
            spill.write(chunk.array());
            t.chunks.add(new Chunk(start, t.tail.size()));
            inMemory -= t.tail.size();
            t.tail.clear();
        }
    }

    record SkinLink(String file, String model) {}

    void write(Path file, double fps, int frameCount) throws IOException {
        write(file, fps, frameCount, Map.of());
    }

    void write(Path file, double fps, int frameCount, Map<UUID, SkinLink> skins) throws IOException {
        try (BufferedWriter out = Files.newBufferedWriter(file, StandardCharsets.UTF_8)) {
            out.write("{\"format\":\"wbridge-entities\",\"version\":1,\"shot_id\":");
            quote(out, shotId);
            out.write(",\"frame_count\":" + frameCount + ",\"fps\":" + fps + ",\"dimension\":");
            if (dimension == null) {
                out.write("null");
            } else {
                quote(out, dimension);
            }
            String problem = warning(frameCount);
            out.write(",\"coordinate_system\":\"minecraft\",\"truncated\":" + (problem != null)
                + ",\"recorded_until_frame_exclusive\":" + recordedFrames);
            if (problem != null) {
                out.write(",\"truncation_reason\":");
                quote(out, problem);
            }
            out.write(",\"tracks\":[\n");
            boolean firstTrack = true;
            for (var entry : tracks.entrySet()) {
                Track t = entry.getValue();
                if (t.chunks.isEmpty() && t.tail.isEmpty()) {
                    continue;
                }
                if (!firstTrack) {
                    out.write(",\n");
                }
                firstTrack = false;
                out.write("{\"id\":");
                quote(out, opaqueIds.get(t.id));
                out.write(",\"type\":");
                quote(out, t.type);
                SkinLink skin = skins.get(entry.getKey());
                if (skin != null) {
                    out.write(",\"skin\":{\"file\":");
                    quote(out, skin.file);
                    out.write(",\"model\":");
                    quote(out, skin.model);
                    out.write('}');
                }
                out.write(",\"samples\":[");
                boolean first = true;
                for (Chunk chunk : t.chunks) {
                    byte[] data = new byte[chunk.size * RECORD_BYTES];
                    spill.seek(chunk.offset);
                    spill.readFully(data);
                    ByteBuffer p = ByteBuffer.wrap(data);
                    while (p.hasRemaining()) {
                        first = writeSample(out, Sample.unpack(p), first);
                    }
                }
                for (Sample sample : t.tail) {
                    first = writeSample(out, sample, first);
                }
                out.write("]}");
            }
            out.write("\n]}\n");
        }
    }

    private boolean writeSample(BufferedWriter out, Sample s, boolean first) throws IOException {
        if (!first) {
            out.write(',');
        }
        out.write("{\"frame\":" + s.frame + ",\"x\":" + s.x + ",\"y\":" + s.y + ",\"z\":" + s.z
            + ",\"yaw\":" + s.yaw + ",\"pitch\":" + s.pitch + ",\"body_yaw\":" + s.bodyYaw
            + ",\"head_yaw\":" + s.headYaw + ",\"walk_phase\":" + s.walkPhase
            + ",\"walk_speed\":" + s.walkSpeed + ",\"attack\":" + s.attack
            + ",\"width\":" + s.width + ",\"height\":" + s.height
            + ",\"visible\":" + ((s.flags & VISIBLE) != 0) + ",\"on_ground\":" + ((s.flags & ON_GROUND) != 0)
            + ",\"baby\":" + ((s.flags & BABY) != 0) + ",\"glowing\":" + ((s.flags & GLOWING) != 0)
            + ",\"pose\":");
        quote(out, poses.get(s.pose));
        if (s.vehicle >= 0) {
            out.write(",\"vehicle_id\":");
            quote(out, opaqueIds.get(s.vehicle));
        }
        out.write('}');
        return false;
    }

    private static void quote(BufferedWriter out, String text) throws IOException {
        out.write('"');
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (c == '"' || c == '\\') {
                out.write('\\');
                out.write(c);
            } else if (c < 0x20) {
                out.write(String.format("\\u%04x", (int) c));
            } else {
                out.write(c);
            }
        }
        out.write('"');
    }

    @Override
    public void close() {
        if (spill != null) {
            try {
                spill.close();
            } catch (IOException e) {
                System.err.println("[worldbridge] entities: cannot close cache: " + e);
            }
        }
        if (spillPath != null) {
            try {
                Files.deleteIfExists(spillPath);
            } catch (IOException e) {
                System.err.println("[worldbridge] entities: cannot remove temporary cache: " + e);
            }
        }
    }

    private static final class Track {
        final int id;
        final String type;
        final List<Chunk> chunks = new ArrayList<>();
        final List<Sample> tail = new ArrayList<>();
        int lastOrdinal = -1;

        Track(int id, String type) {
            this.id = id;
            this.type = type;
        }
    }

    private record Chunk(long offset, int size) {}

    private record Sample(int frame, double x, double y, double z, float yaw, float pitch, float bodyYaw,
                          float headYaw, float walkPhase, float walkSpeed, float attack, float width,
                          float height, int pose, int flags, int vehicle) {
        void pack(ByteBuffer b) {
            // Double precision positions are preserved separately from the compact animation channels.
            b.putInt(frame).putDouble(x).putDouble(y).putDouble(z)
                .putFloat(yaw).putFloat(pitch).putFloat(bodyYaw).putFloat(headYaw).putFloat(walkPhase)
                .putFloat(walkSpeed).putFloat(attack).putFloat(width).putFloat(height)
                .putInt(pose).putInt(flags).putInt(vehicle);
        }

        static Sample unpack(ByteBuffer b) {
            return new Sample(b.getInt(), b.getDouble(), b.getDouble(), b.getDouble(),
                b.getFloat(), b.getFloat(), b.getFloat(), b.getFloat(), b.getFloat(), b.getFloat(),
                b.getFloat(), b.getFloat(), b.getFloat(), b.getInt(), b.getInt(), b.getInt());
        }
    }
}

