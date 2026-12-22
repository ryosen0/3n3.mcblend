package mcblend.mixin;

import mcblend.FlashbackBlenderExport;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Pseudo;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Pseudo
@Mixin(targets="com.moulberry.flashback.editor.ui.windows.MainMenuBar", remap=false)
public abstract class FlashbackBlenderMenuMixin {
    @Inject(method="renderInner()V",at=@At("TAIL"),require=0,remap=false)
    private static void mcblend$drawMenu(CallbackInfo ci){
        FlashbackBlenderExport.renderMenu();
    }
}
