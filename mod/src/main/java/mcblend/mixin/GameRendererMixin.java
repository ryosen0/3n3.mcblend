package mcblend.mixin;

import net.minecraft.client.Camera;
import net.minecraft.client.DeltaTracker;
import net.minecraft.client.renderer.GameRenderer;
import org.spongepowered.asm.mixin.Final;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import mcblend.CameraCapture;

@Mixin(GameRenderer.class)
public abstract class GameRendererMixin {
    @Shadow
    @Final
    private Camera mainCamera;

    @Shadow
    private float getFov(Camera camera, float partialTick, boolean useFovSetting) {
        throw new AssertionError();
    }

    @Inject(method = "render", at = @At("HEAD"))
    private void worldbridge$beginFrame(DeltaTracker deltaTracker, boolean renderLevel, CallbackInfo ci) {
        CameraCapture.onGameRenderStart();
    }

    @Inject(method = "renderLevel", at = @At("HEAD"))
    private void worldbridge$captureFov(DeltaTracker deltaTracker, CallbackInfo ci) {
        if (!CameraCapture.isActive()) {
            return;
        }
        float partialTick = deltaTracker.getGameTimeDeltaPartialTick(true);
        float fov = this.getFov(this.mainCamera, partialTick, true);
        CameraCapture.setFrameFov(fov, partialTick);
    }
}
