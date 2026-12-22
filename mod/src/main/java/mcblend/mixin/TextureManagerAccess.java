package mcblend.mixin;

import java.util.Map;
import net.minecraft.client.renderer.texture.AbstractTexture;
import net.minecraft.client.renderer.texture.TextureManager;
import net.minecraft.resources.Identifier;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;

/** Read-only access: query only the textures Minecraft already has registered. */
@Mixin(TextureManager.class)
public interface TextureManagerAccess {
    @Accessor("byPath")
    Map<Identifier, AbstractTexture> worldbridge$loadedTextures();
}

