package mcblend;
import net.minecraft.client.Minecraft;
import net.minecraft.network.chat.Component;
import java.nio.file.Path; import java.io.IOException;
public class ShotExport{
 static String id;
 static boolean armed,complete=true,validBaseline=true;
 static int starts,finishes,cancels; static boolean selectedSurface;
 static boolean active(){return id!=null;}
 static boolean ready(String x){return armed && x.equals(id);}
 static String activeId(){return id;}
 static String startChunks(Minecraft mc,Integer radius,Integer detail,boolean surface,Integer maxColumns){selectedSurface=surface;starts++;id="shot"+starts;armed=false;return null;}
 static boolean cancel(String why){cancels++;id=null;armed=false;return true;}
 record FinishResult(Path manifest,Path camera){} static FinishResult finishWithCamera(Minecraft mc) throws IOException{if(!complete)throw new IOException("incomplete");finishes++;String shot=id;id=null;armed=false;Path manifest=mc.gameDirectory.toPath().resolve("manifest.json");Path camera=mc.gameDirectory.toPath().resolve("camera.json");java.nio.file.Files.createDirectories(manifest.getParent());java.nio.file.Files.writeString(manifest,"{}");java.nio.file.Files.writeString(camera,"{}");java.nio.file.Files.writeString(camera.resolveSibling("camera.blocks.json"),String.join("|","wbridge-blocks",shot,Boolean.toString(validBaseline),"false","600","600"));return new FinishResult(manifest,camera);}
 static String status(){return "capturing";}
 static Component resultMessage(Path p){return Component.literal(p.toString());}
}