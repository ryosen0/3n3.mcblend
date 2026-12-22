# Candidate builds and Git workflow

The main branch tracks the newest stable release; older stable tags remain immutable. Experimental candidates are developed on a separate RC branch. v1.2 promotes the verified v1.1.0-rc3 components without rebuilding them.

For each coherent feature or fix, make a small commit after the relevant source-level tests pass. Push only reviewed source and documentation. Never commit captured game assets, skins, replays, saves, logs, local configs, generated build outputs, API credentials or third-party JARs. The existing Gradle wrapper JAR is the sole committed build-tool executable.

A push to an `rc/*` branch starts the **Candidate build** workflow. It verifies Python syntax and installer version alignment, runs the standalone Java terrain-planning regression, compiles the Fabric exporter with the included Gradle wrapper and Java 21, builds the Blender add-on ZIP, checks component metadata and excludes external game classes/assets from the delivered mod. The workflow uploads separate components, one installable bundle, and SHA-256 checksums only after those checks pass.

## Download a build

1. Open [Candidate builds](https://github.com/ryosen0/3n3.mcblend/actions/workflows/candidate.yml?query=branch%3Arc%2Fv1.0.1).
2. Select the successful run for the desired commit; do not use a failed run.
3. Under Artifacts, download `mcblend-candidate-<commit SHA>`. GitHub may require signing in. Unpack the outer artifact ZIP and the inner candidate archive.
4. Close Minecraft and Blender; run INSTALL-MCBLEND.cmd or install the supplied mod and add-on manually in a separate test profile.

Artifacts are retained for 30 days. Actions CI is not a replacement for live replay, rendering, installer and resource-pack regression checks on the supported local versions. Stable releases are promoted separately after production validation.

## Local source check

```sh
python3 tools/package_candidate.py --check-source
javac --release 21 -d /tmp/mcblend-planner mod/src/main/java/mcblend/TerrainLodPlan.java tests/java/mcblend/PlannerQA.java
java -cp /tmp/mcblend-planner mcblend.PlannerQA
cd mod && bash ./gradlew --no-daemon build && cd ..
python3 tools/build_blender_addon.py
python3 tools/package_candidate.py
```

When changing mod or add-on versions, update installer metadata checks alongside the source version. The packaging script refuses mismatched combinations. The candidate build workflow does not install or publish releases.

## Approved prereleases

A separate candidate-branch workflow reads `.github/prereleases.json`. Each
entry explicitly pins the approved release tag, source commit, successful build
run and the SHA-256 of each of its two CI artifacts. Publication validates both
downloaded artifact archives and every installer/component checksum, and creates
a **prerelease** without changing the latest stable release.

Add entries only after the matching build and scoped QA are green. Do not reuse
a release tag, modify the stable release, or add an untested candidate to the
manifest. Existing prereleases are never overwritten. The release workflow uses
the repository's normal GitHub Actions token with only contents-write and
actions-read permissions; a repository policy denial stops publication.
