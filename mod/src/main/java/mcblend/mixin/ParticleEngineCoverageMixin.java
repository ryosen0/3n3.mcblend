package mcblend.mixin;
import java.util.Map;
import mcblend.ParticleCapture;
import net.minecraft.client.Camera;
import net.minecraft.client.particle.*;
import net.minecraft.client.renderer.culling.Frustum;
import net.minecraft.client.renderer.state.ParticlesRenderState;
import org.spongepowered.asm.mixin.Final;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
@Mixin(ParticleEngine.class)
public abstract class ParticleEngineCoverageMixin {
 @Shadow @Final private Map<ParticleRenderType,ParticleGroup<?>> particles;
 @Inject(method="extract",at=@At("HEAD"))
 private void mcblend$coverage(ParticlesRenderState state,Frustum frustum,Camera camera,float dt,CallbackInfo ci){
   if(!ParticleCapture.active())return;
   for(var e:particles.entrySet()){
     if(!e.getKey().equals(ParticleRenderType.SINGLE_QUADS)&&!e.getKey().equals(ParticleRenderType.NO_RENDER))
       ParticleCapture.noteUnsupportedGroup(e.getKey().name(),e.getValue().size());
   }
 }
}

