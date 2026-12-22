package mcblend.mixin;

import mcblend.CameraCapture;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Pseudo;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Optional Flashback 0.39.10 hook: this method is reached for output frames, not dummy renders. */
@Pseudo
@Mixin(targets = "com.moulberry.flashback.exporting.ExportJob", remap = false)
public abstract class FlashbackExportMixin {
    @Inject(method = "run()V", at = @At("HEAD"), require = 0, remap = false)
    private void mcblend$nativeJobStarting(org.spongepowered.asm.mixin.injection.callback.CallbackInfo ci) {
        mcblend.FlashbackBlenderExport.onNativeJobStarting(this);
    }
    @Inject(method = "finishFrameNormal", at = @At("HEAD"), cancellable = true, require = 0, remap = false)
    private void worldbridge$commitOutputFrame(CallbackInfoReturnable<Boolean> ci) {
        CameraCapture.onFlashbackFrameCommitted(this);
        if(mcblend.FlashbackBlenderExport.abortOwnedSurfaceFrame(this))ci.setReturnValue(true);
    }
}

