package mcblend;

import java.io.IOException;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;

final class CapturePaths {
    private CapturePaths() {}

    static Path checkedExportFolder(Path root, String folder) throws IOException {
        if (!folder.matches("[A-Za-z0-9][A-Za-z0-9_-]{0,127}")) {
            throw new IOException("Give the export folder name only (no path)");
        }
        Path candidate = root.resolve(folder);
        if (!Files.isDirectory(candidate, LinkOption.NOFOLLOW_LINKS)
            || !Files.isRegularFile(candidate.resolve("manifest.json"), LinkOption.NOFOLLOW_LINKS)
            || !candidate.toRealPath().getParent().equals(root.toRealPath())) {
            throw new IOException("Export not found or incomplete: " + folder);
        }
        return candidate;
    }

    static Path reserveCameraFile(Path folder) throws IOException {
        for (int i = 1; i <= 9999; i++) {
            Path file = folder.resolve(i == 1 ? "camera.json" : "camera_" + i + ".json");
            try {
                return Files.createFile(file);
            } catch (FileAlreadyExistsException ignored) {
                // Preserve previous captures.
            }
        }
        throw new IOException("Too many camera files in " + folder);
    }

}
