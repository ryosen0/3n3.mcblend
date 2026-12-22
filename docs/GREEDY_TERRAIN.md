# Actual geometry reduction (experimental)

Smart Terrain batching merges objects but preserves polygon counts. The optional
**Create Geometry-Optimized Copy** action inside MCBlend > Render Optimization
actually reduces the number of polygons. It creates another new Blend, never
overwriting the editable scene or original render copy.

1. Complete exact source loading, then Create Optimized Render Copy as usual.
2. Restore Smart-Hidden Terrain if it was previously enabled.
3. Choose Create Geometry-Optimized Copy and a new filename.
4. Default: far static exact terrain only. Enable "Include nearby static surfaces"
   for an advanced topology reduction on the new render copy. All dynamic or
   protected columns, entities, partial faces, water and sampled LOD are excluded.
5. Check the report for the actual saved polygon count and skipped meshes.
   Reapply Smart Hide independently if desired. The editable source and prior
   render copy remain untouched. Reopen them for arbitrary terrain edits/takes.

## Exact recorded texture orientation

This deliberately narrow prototype only merges unit horizontal full-block bedrock
undersides and grass top faces when the captured and active sprite rectangles are
validated, the pixels are opaque and the shader/face data pass the supported
guards. Both original and active animated sprites are excluded. It does not
guess Minecraft's random rotations or use a decimator. Every original block
cell's orientation and reflection are encoded in a single packed, nearest,
Non-Color lookup image with replicated one-cell rectangle borders. The merged
surface uses a local block grid and original atlas sprite origin/extent. Nearest
sampling clamps to the source sprite's outer pixel centers to prevent atlas
bleed. The rest of the original UVs stay on UVMap. Pack swapping replaces the
actual atlas and retains the packed orientation mapping. New animation overlays
continue to see the reconstructed atlas UV.

Every unchanged face is re-read and checked for position, UV, tint, material
index, water, emission and corner normals. If a mesh cannot meet the existing
normal tolerance (1e-4) it is skipped in full, not approximated. No backface
deletion, sampled LOD edits, transparency removal, or hidden geometry deletion
is involved. One packed orientation image is capped at 2048×2048 cells; very
large scenes may be rejected before change. This technique adds shader work, so
a polygon count reduction is not a guaranteed render-time improvement.

## QA

Run the synthetic directional 8-orientation shader pixel test in Blender:

```
blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python qa/render_optimization/test_greedy_shader.py -- /repo /new/test/output
```

The test renders before and after 64 → 1 quads, verifies small pixel-difference
bounds and confirms the packed lookup survives a saved Blend reopen. It was
exercised in Blender 4.3.2 software EEVEE; the feature's supported entry point
remains Blender 5.3+ EEVEE.

For a real saved MCBlend render copy and an unused output path:

```
blender -b /render-copy.blend --disable-autoexec --python-exit-code 1 --python qa/render_optimization/test_greedy_native.py -- /repo /new/test/output
```

This saves matched warmed 10%, 50%, 90% frames, a separate optimized Blend,
pixel differences, pack-restore/reopen results, and checks the input SHA-256.
Output is PNG; camera, render engine and resolution are unchanged. Any
compositor File Output nodes are muted in QA memory to avoid unrelated file
writes. Native geometry results vary by world and recorded texture data.

### Observed native replay result

On a real 1920×1080 EEVEE replay in Blender 5.3.1, the advanced all-static
option reduced 1,074,609 polygons to 224,017 (850,592 removed, 79.15%).
Two meshes were deliberately skipped because their reconstructed custom normals
failed the preservation check. One orientation lookup of 1024×1065 pixels was
packed. Three warmed matched frames averaged 5.642 s before and 5.523 s after
(about 2.1% faster, not a substantial rendering speed improvement). Mean RGB
absolute difference per frame was 0.000041–0.000051, and at most 0.0067% of
pixels exceeded 1/255 channel difference. The separate Blend reopened and
the original resource pack atlas restored without removing the packed orientation
mapping. Input file SHA-256 remained unchanged.

The independent source review added explicit rejection of custom raw-UV
consumers and reversed geometric winding; the source plan for the new copy is
constructed after the save-as operation instead of relying on face IDs from before
save handlers. The synthetic fixture directly tests both additional guards.

The final reviewed guard revision was re-planned in native Blender 5.3.1
against the same captured scene. The accepted candidate plan was identical:
851,463 planned polygon reductions over 853,895 cells in 1,143 meshes. The
actual visual benchmark above precedes the additional rejection guards, which
leave the accepted plan and rendering algorithm unchanged.
