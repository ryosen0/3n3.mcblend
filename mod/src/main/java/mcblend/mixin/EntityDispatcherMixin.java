package mcblend.mixin;
import mcblend.ModelMeshCapture;
import net.minecraft.client.renderer.entity.EntityRenderDispatcher;
import net.minecraft.client.renderer.entity.state.EntityRenderState;
import net.minecraft.world.entity.Entity;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;
@Mixin(EntityRenderDispatcher.class)
public abstract class EntityDispatcherMixin {
 @Inject(method="extractEntity",at=@At("RETURN"))
 private void mcblend$noteState(Entity entity,float partial,CallbackInfoReturnable<EntityRenderState> cir){
   ModelMeshCapture.noteState(entity,cir.getReturnValue());
 }
}
