package mcblend.mixin;
import mcblend.ParticleCapture;
import net.minecraft.client.particle.SingleQuadParticle;
import net.minecraft.client.renderer.state.QuadParticleRenderState;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
@Mixin(QuadParticleRenderState.class)
public abstract class QuadParticleStateMixin {
 @Inject(method="add",at=@At("HEAD"))
 private void mcblend$noteQuad(SingleQuadParticle.Layer layer,float x,float y,float z,float qx,float qy,float qz,float qw,
                               float size,float u0,float u1,float v0,float v1,int color,int light,CallbackInfo ci){
   ParticleCapture.noteQuad(layer,x,y,z,qx,qy,qz,qw,size,u0,u1,v0,v1,color,light);
 }
}

