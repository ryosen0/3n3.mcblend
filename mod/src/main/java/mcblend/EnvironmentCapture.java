package mcblend;
import com.google.gson.*;
import net.minecraft.client.Minecraft;
import net.minecraft.world.attribute.EnvironmentAttributes;
import java.nio.file.*;
import java.io.IOException;

/** Actual interpolated camera environment attributes, sampled on committed output frames.
 * No baked vanilla lightmap: the Blender reference lights are optional and editable.
 */
final class EnvironmentCapture {
    private static Session session;
    private static final class Session{
        final String shot; final JsonArray frames=new JsonArray(); String warning;
        Session(String id){shot=id;}
    }
    static void start(String id){session=new Session(id);}
    static void stop(){session=null;}
    private static void color(JsonObject row,String name,int rgb){row.addProperty(name,Integer.toUnsignedLong(rgb));}
    private static void number(JsonObject row,String name,float value){if(Float.isFinite(value))row.addProperty(name,value);}
    static void sample(Minecraft mc,int frame,float dt){
        Session s=session;if(s==null||s.warning!=null)return;
        if(mc.level==null||frame!=s.frames.size()||frame>=50000){s.warning="environment frame gap or budget reached";return;}
        try{
            float tick=Math.max(0,Math.min(1,dt));
            var level=mc.level;var p=mc.gameRenderer.getMainCamera().attributeProbe();
            JsonObject row=new JsonObject();row.addProperty("frame",frame);
            row.addProperty("day_tick",Math.floorMod(level.getDayTime(),24000L));row.addProperty("dimension",level.dimension().identifier().toString());
            row.addProperty("has_sky_light",level.dimensionType().hasSkyLight());
            number(row,"sun_angle_degrees",p.getValue(EnvironmentAttributes.SUN_ANGLE,tick));
            number(row,"moon_angle_degrees",p.getValue(EnvironmentAttributes.MOON_ANGLE,tick));
            number(row,"star_brightness",p.getValue(EnvironmentAttributes.STAR_BRIGHTNESS,tick));
            number(row,"sky_light_factor",p.getValue(EnvironmentAttributes.SKY_LIGHT_FACTOR,tick));
            number(row,"sky_light_level",p.getValue(EnvironmentAttributes.SKY_LIGHT_LEVEL,tick));
            number(row,"rain",level.getRainLevel(tick));number(row,"thunder",level.getThunderLevel(tick));
            number(row,"fog_start",p.getValue(EnvironmentAttributes.FOG_START_DISTANCE,tick));
            number(row,"fog_end",p.getValue(EnvironmentAttributes.FOG_END_DISTANCE,tick));
            number(row,"cloud_height",p.getValue(EnvironmentAttributes.CLOUD_HEIGHT,tick));
            color(row,"sky_color",p.getValue(EnvironmentAttributes.SKY_COLOR,tick));
            color(row,"fog_color",p.getValue(EnvironmentAttributes.FOG_COLOR,tick));
            color(row,"sky_light_color",p.getValue(EnvironmentAttributes.SKY_LIGHT_COLOR,tick));
            color(row,"cloud_color",p.getValue(EnvironmentAttributes.CLOUD_COLOR,tick));
            color(row,"water_fog_color",p.getValue(EnvironmentAttributes.WATER_FOG_COLOR,tick));
            row.addProperty("moon_phase",p.getValue(EnvironmentAttributes.MOON_PHASE,tick).name());
            s.frames.add(row);
        }catch(RuntimeException ex){s.warning="environment attributes unavailable: "+ex.getClass().getSimpleName();}
    }
    static String publish(Path camera,int count,double fps){
        Session s=session;if(s==null)return null;
        if(s.frames.isEmpty())return s.warning;
        try{
            String stem=camera.getFileName().toString().replaceFirst("\\.json$","");
            var doc=new JsonObject();doc.addProperty("format","wbridge-environment");doc.addProperty("version",1);doc.addProperty("shot_id",s.shot);
            doc.addProperty("frame_count",count);doc.addProperty("fps",fps);doc.addProperty("partial",s.warning!=null||s.frames.size()!=count);
            if(s.warning!=null)doc.addProperty("warning",s.warning);doc.add("frames",s.frames);
            Files.writeString(camera.resolveSibling(stem+".environment.json"),doc.toString(),StandardOpenOption.CREATE_NEW);
            System.out.println("[worldbridge] captured environment "+s.frames.size()+" frames; partial="+(s.warning!=null));
            return s.warning;
        }catch(IOException|RuntimeException ex){return "environment export failed: "+ex;}
    }
}

