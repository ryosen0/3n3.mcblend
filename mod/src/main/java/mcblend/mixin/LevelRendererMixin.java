package mcblend.mixin;

import com.mojang.blaze3d.buffers.GpuBufferSlice;
import com.mojang.blaze3d.resource.GraphicsResourceAllocator;
import mcblend.CameraCapture;
import net.minecraft.client.Camera;
import net.minecraft.client.DeltaTracker;
import net.minecraft.client.Minecraft;
import net.minecraft.client.renderer.LevelRenderer;
import org.joml.Matrix4f;
import org.joml.Vector4f;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(LevelRenderer.class)
public abstract class LevelRendererMixin {
    @Inject(method = "renderLevel", at = @At("HEAD"))
    private void worldbridge$captureCamera(GraphicsResourceAllocator allocator, DeltaTracker deltaTracker, boolean renderBlockOutline,
                                           Camera camera, Matrix4f viewRotation, Matrix4f projection, Matrix4f cullingProjection,
                                           GpuBufferSlice fogBuffer, Vector4f fogColor, boolean bl2, CallbackInfo ci) {
        if (!CameraCapture.isActive()) {
            return;
        }
        CameraCapture.onRenderFrame(Minecraft.getInstance(), camera, viewRotation);
    }
}
