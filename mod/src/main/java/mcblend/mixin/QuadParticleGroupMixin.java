package mcblend.mixin;
import mcblend.ParticleCapture;
import net.minecraft.client.Camera;
import net.minecraft.client.particle.*;
import net.minecraft.client.renderer.state.*;
import net.minecraft.client.renderer.culling.Frustum;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Redirect;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;
@Mixin(QuadParticleGroup.class)
public abstract class QuadParticleGroupMixin {
 @Redirect(method="extractRenderState",at=@At(value="INVOKE",target="Lnet/minecraft/client/particle/SingleQuadParticle;extract(Lnet/minecraft/client/renderer/state/QuadParticleRenderState;Lnet/minecraft/client/Camera;F)V"))
 private void mcblend$extract(SingleQuadParticle p,QuadParticleRenderState state,Camera camera,float partialTick){
     ParticleCapture.extract(p,state,camera,partialTick,false);
 }
 @Inject(method="extractRenderState",at=@At("RETURN"))
 private void mcblend$offscreen(Frustum frustum,Camera camera,float partialTick,CallbackInfoReturnable<ParticleGroupRenderState> cir){
     if(!ParticleCapture.active())return;
     // Same vanilla extraction contract, but a disposable CPU state. Never submits to GPU.
     @SuppressWarnings("unchecked") var group=(ParticleGroup<SingleQuadParticle>)(Object)this;
     QuadParticleRenderState scratch=null;
     int attempts=0;
     for(SingleQuadParticle p:group.getAll()){
         if(ParticleCapture.seen(p))continue;
         if(++attempts>ParticleCapture.MAX_PER_FRAME || !ParticleCapture.canSampleOffscreen()){ParticleCapture.noteOffscreenBudget();break;}
         if(scratch==null)scratch=new QuadParticleRenderState();
         ParticleCapture.extract(p,scratch,camera,partialTick,true);scratch.clear();
     }
 }
}

