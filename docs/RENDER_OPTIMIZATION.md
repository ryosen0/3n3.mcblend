# Render Optimization (MCBlend v1.1)

This feature integrates the tested Smart Terrain batching engine directly into MCBlend. It is not a second add-on. In the 3D View, open N → MCBlend → Render Optimization. This optimization requires Blender 5.3+ and EEVEE; the rest of MCBlend remains available on its supported older versions.

## Workflow
1. Open and save the original editable replay scene. Activate an imported camera from the selected replay.
2. In Terrain and Block States, fully load all canonical captured source sections, and switch all sampled-preview columns back to exact source. A capture can contain permanently unavailable terrain or surface-only coverage; this feature never invents or upgrades it. Completeness here means every section that the producer actually archived, not every requested world chunk.
3. Render Optimization → Analyze Distant Terrain, then Create Optimized Render Copy. Choose a **new** .blend path. The original is never overwritten. The copy is saved first, then compatible static meshes are batched and the copy saved again.
4. Default merges compatible sampled LOD1+ and canonical exact LOD0 farther than 16 chunks (Chebyshev distance from the shot origin), in spatial 4×4 tiles. Nearby exact LOD0, whole dynamic/protected columns from every take, animated objects, entities, particles and unsupported materials/meshes remain untouched. Hidden sampled alternates are never batched or deleted.
5. The advanced checkbox also batches compatible nearby static LOD0 geometry, but keeps it separate from far groups; even in this mode smart hiding cannot affect near batches. There is no polygon decimation, UV rebaking, quality change or forced render setting.
6. The optimized copy is visibly marked. Source-region switching/loading, replay import, new or alternate camera takes, manual terrain snapshots and additional track loads are locked because deleted individual chunk addresses must never be treated as missing chunks. Open the original editable .blend for those operations. Resource packs, player skins, lighting, materials and ordinary Blender editing remain available in the render copy.

## Optional camera-path hiding
Analyze the current camera across all rendered integer frames. Smart Hide Far Batches (Experimental) is opt-in and limited to the separate optimized copy and its active original camera. The algorithm conservatively keeps batches in the padded camera frustum or directional SUN shadow envelope. Ray tracing/probes, non-SUN lights, complex transform animation, camera cuts, motion blur and DOF block this mode. This is not a guarantee of matching indirect light, reflections, screen-space GI, fog or shading. Compare a real frame before rendering; Restore Smart-Hidden Terrain reverses only this feature's own masks. Restore before changing the camera/timeline/lights/projection. No render handlers or per-frame visibility scripts are installed.

## Source and validation
The tested standalone Smart Terrain 1.1 engine preserves geometry, topology, UV, tint, emission, water, custom corner normals and effective material slots with array-by-array checks before removing chunks from the render copy. The integrated version adds source-completeness validation against the original manifest, explicit preview/protected-column exclusion, far exact support, separate near/far groups and persisted operation guards. The separate Camera Effects Fog/VHS plugin is unchanged.

Legacy imports without a saved manifest checksum may be optimized only if the original manifest is still accessible, has the matching replay identity, and all canonical section identities/tier metadata match. Offline or incomplete archives cannot be certified for final render optimization. Existing older standalone batched copies are recognized as locked, but the integrated smart hiding operator will not edit their masks.

No measured rendering-speed claim is made without matching EEVEE frame timings.

### Native Blender 5.3.1 component QA

A separate factory-startup background process imported an archived replay
subset (997 canonical sections, 83,962 imported quads, 158 camera frames).
Source completeness, active preview/missing section rejection and whole
protected-column exclusion passed. The compatible far static geometry was
batched from 911 meshes to 82, reducing scene object count from 2,144 to
1,315. All 56,039 batch vertices and 41,316 polygons were preserved with zero
measured parent-space position error; 83 nearby objects and 389 dynamic/actor
parts retained their identities. The material backend swapped and restored
561 slots. Camera analysis tested 158 frames; this particular shot had zero
far batches safe to hide. The original scene was not saved/modified.

This was an in-memory structural test. Subsequent integrated saved-copy/reopen and matched EEVEE frame tests are documented in [v1.1 validation](V1.1-VALIDATION.md); those individual timings are not a speed guarantee.

For optional actual polygon reduction on another separate render copy, see
[Actual geometry reduction (experimental)](GREEDY_TERRAIN.md). Batching alone
still preserves polygon counts.
