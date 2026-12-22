package mcblend;

import java.util.ArrayList;
import java.util.List;

/** A render pose is not a real output frame until its Flashback export commits it. */
final class ShotFrameBuffer<T> {
    private static final int MAX_FRAMES = 500_000;
    private Object owner;
    private Object pendingJob;
    private T pending;
    private boolean missed;
    private final List<T> frames = new ArrayList<>();

    boolean candidateAllowed(Object job) {
        return owner == null || owner == job;
    }

    void sample(Object job, T pose) {
        if (candidateAllowed(job)) {
            pendingJob = job;
            pending = pose;
        }
    }

    void commit(Object job) {
        if (owner == null) {
            owner = job;
        }
        if (owner != job) {
            return;
        }
        if (pendingJob != job || pending == null || frames.size() >= MAX_FRAMES) {
            missed = true;
        } else {
            // Do not collapse equal poses: Flashback freeze/hold frames are real output frames.
            frames.add(pending);
        }
        resetPending();
    }

    void resetPending() {
        pending = null;
        pendingJob = null;
    }

    Object owner() {
        return owner;
    }

    int size() {
        return frames.size();
    }

    boolean complete(int expected) {
        return !missed && expected > 0 && frames.size() == expected;
    }

    List<T> frames() {
        return List.copyOf(frames);
    }

    void clear() {
        owner = null;
        resetPending();
        missed = false;
        frames.clear();
    }
}

