# MCBlend v1.0.1 RC3 (development source)

This is a development candidate. The producer change requires building Minecraft mod 0.8.2 and validating an actual Flashback capture. RC2 user interface and player skin hot-swap are retained. The separate VHS/compositor project is not part of this package.

## Root cause and correction

A terrain snapshot may have been captured at a paused replay playhead different from the first output frame. The previous exporter only revalidated all detailed sections when their count was 48 or less. A wide shot could have thousands of sections, so the static snapshot was used until the first observed update, leaking future geometry into early playback.

RC3 reconciles every originally captured detailed section (including air-only sections), and each originally captured coarse LOD column at the first committed output frame. A section differing from the static snapshot is emitted as a frame-zero replacement. The 48 dirty-section/LOD-column per-frame cap still applies after startup; the variant count and byte caps are unchanged. Frame-zero validation can extend the first render frame. Explicit metadata records detailed and LOD initialization completion; missing chunks, pack changes, or budget exhaustion stop capture with a warning instead of certifying a false baseline.

The Blender sidebar identifies legacy/unverified frame-zero terrain and asks for a fresh export. An old sidecar without the missing geometry cannot generally be repaired from the Blender scene alone.

## Held block in hand

The public Minecraft mod 0.8.0 omitted held-model submissions under production Fabric name remapping. This was corrected in the previously built RC1/RC2 mod 0.8.1 and is retained in 0.8.2 source. A prior replay subset captured a held block, with matching sampled model vertices, UVs and matrices. Update the Minecraft JAR too; updating only the Blender add-on does not regenerate absent capture data. Re-export the replay.

## Verification

Prior evidence confirmed that an early stale chunk can contain future geometry. Native end-to-end validation of the current candidate, across different replay ranges and cancellation, remains necessary. Original recordings, scenes and private repair tools are not distributed.
