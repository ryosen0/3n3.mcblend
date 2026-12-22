# RC5 - Full geometry wide capture and one-click Flashback export

**Development candidate. Not a stable release.**
Minecraft mod 0.8.4, Blender add-on 1.9.3. Flashback 0.39.10, Minecraft 1.21.11, Loader 0.20.1+.
Preserves RC3 stale-frame-zero/held-item producer changes, RC4 native menu workflow, skin hot-swap and installer fixes.

## What changes

- Wide exports always have at least **16 chunks radius of full-detail block geometry**, full actual dimension height.
  With all 1089 requested inner columns loaded and vanilla height 384, this means 26,136 detailed sections.
  You can request total radius 16–128 and larger full-detail radius; LOD is only allowed outside the effective full radius.
  Existing old config 4/12/36 and section budget 2048 are migrated in memory (16/32/64) and the configured budget is raised
  to fit required actual loaded columns, up to 65,536 detailed sections. No required detail silently falls back.
- Existing old height clips are ignored for wide exports deliberately; the manifest records full dimension height.
  Use the separately available compact shot command if you need a genuinely clipped small region.
- Loaded columns missing from the replay cannot be conjured. Full-detail unavailable columns and any far omissions are reported,
  and a required inner chunk unloaded during capture fails rather than becoming a coarse substitute. Larger full detail exceeding the hard cap fails clearly.
- Terrain capture processes cheap air sections in batches and heavy geometry within existing sections/time budget; bounded writer queue.
  It performs budgeted before/after paused checks of serialized block/biome palettes and MOTION_BLOCKING heightmaps, including a one-column dependency halo.
  At frame zero, compares those fingerprints; only affected detailed sections/LOD surfaces are reconciled exactly, within count (256 detailed sections,
  64 LOD columns) and 3-second checked time budget. A single exceptionally expensive operation can exceed that target; this is not a real-time hard scheduler.
  If baseline is incomplete or too large to safely reconcile, the export warns and the one-click workflow does not copy an uncertified manifest.
  This optimization validates deterministic vanilla terrain inputs; arbitrary custom third-party renderer state is not certified.
  Large detail shots may take minutes and consume substantial disk space. Actual live performance is not yet measured.
- Native Flashback menu: MCBlend → Export to Blender... opens native export settings; inside the dialog the MCBlend section appears after Video Options,
  before the lower native Start Export buttons. Choose total/full radius and explicit selected timeline in/out markers, then click Export to Blender.
  Native render outputs a reference video/sequence; holds current replay paused during terrain capture and validates final baseline.
  Logs explicitly identify successful native menu/modal hook invocation.
- Before diagnosing a missing button, inspect the active Minecraft log for **mcblend 0.8.4**. RC4's prior report was on an active profile actually loading
  mcblend 0.8.0, even though a 0.8.3 archive had been built. Replacing the Blender add-on alone does not install the Minecraft mod.

## Build and installation

Download the complete installable candidate bundle from a successful GitHub Actions run. To build locally, see the repository README and CI instructions. Close Minecraft before replacing just the prior mcblend JAR; don't duplicate old/new versions.
If the bundled installer's Blender invocation fails, it reports traceback; existing profiles aren't silently overwritten.
Passing CI can produce a downloadable experimental candidate, not certify production replay behavior.

## Executed QA (not a native replay)

- Java 21 real planner code: radius 16 all loaded → 1089 columns, zero LOD/demotion; 24 sections/column, 26136 detailed sections.
  Old low section/loaded caps raised dynamically, explicit full height retained, radius below16 clamped, 17/32/64/128 tier transitions,
  sparse coverage/missing count, larger explicit detail, safe rejection of oversized detail/tall dimension/world border.
- Java 21 mock API: fingerprint changes with serialized block palette, biome palette and heightmap; unloaded sentinel; signed chunk coords and halo.
- Java 21 mock API: RC4/RC5 UI methods/state lifecycle, selected bounds/FPS/native settings, no early terrain, wait ready, duplicate guard, normal export isolation,
  cancellation on timeline movement, no clipboard on incomplete baseline, and version guard.
- Parse-only Java 21 syntax pass across producer/mixin sources; native UI hooks were observed in a local 0.8.4 run; full live capture, performance and EEVEE checks are not yet verified.

## Required native gate

1. Build on Windows; start test profile with only updated MCBlend JAR (0.8.4), verify exact loaded log version and native hook diagnostics.
2. Open replay at end, select start before building, 16 total/16 full, run button, verify first frame empty site and held item.
3. Test 16 chunk radius with all requested columns loaded. Manifest tier0 counts must be 1089, tier1/2/3 zero; actual missing columns explicitly reported otherwise.
4. Test wider 32 and 64/128 radius with loaded inner geometry and LOD only beyond it. Verify no LOD blocks in radius16 visually.
5. Check native startup snapshot progress and cancel; time first frame verification. If the time budget aborts, report and tune based on actual timing, do not disable the gate.
6. Verify import into Blender 5.3.1, original settings/profile unchanged, actual screenshots.
