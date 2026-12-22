package mcblend.mixin;

import mcblend.FlashbackBlenderExport;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Pseudo;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/** Draw inside the existing Flashback export modal, after its normal controls. */
@Pseudo
@Mixin(targets="com.moulberry.flashback.editor.ui.windows.StartExportWindow", remap=false)
public abstract class FlashbackBlenderOptionsMixin {
    @Inject(method="render()V", at=@At(value="INVOKE",
        target="Lcom/moulberry/flashback/editor/ui/windows/StartExportWindow;renderVideoOptions(Lcom/moulberry/flashback/state/EditorState;Lcom/moulberry/flashback/configuration/FlashbackConfigV1;)V",
        shift=At.Shift.AFTER), require=0, remap=false)
    private static void mcblend$drawExportToBlender(CallbackInfo ci){
        FlashbackBlenderExport.renderExportControls();
    }
}
