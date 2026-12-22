package mcblend.mixin;
import java.util.Map;
import net.minecraft.client.renderer.rendertype.RenderSetup;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;
@Mixin(RenderSetup.class)
public interface RenderSetupAccess {@Accessor("textures") Map<String,?> mcblend$textures();}
