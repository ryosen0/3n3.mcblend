package mcblend.mixin;
import com.mojang.blaze3d.platform.NativeImage;
import net.minecraft.client.renderer.texture.SpriteContents;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;
@Mixin(SpriteContents.class)
public interface ParticleSpriteContentsAccess {
 @Accessor("originalImage") NativeImage mcblend$particleOriginalImage();
}

