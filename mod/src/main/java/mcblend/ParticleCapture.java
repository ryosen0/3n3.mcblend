package mcblend;

import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import javax.imageio.ImageIO;
import com.google.gson.*;
import com.mojang.blaze3d.platform.NativeImage;
import net.minecraft.client.Camera;
import net.minecraft.client.particle.SingleQuadParticle;
import net.minecraft.client.renderer.state.QuadParticleRenderState;
import net.minecraft.client.renderer.texture.TextureAtlasSprite;
import net.minecraft.world.phys.Vec3;
import org.joml.Quaternionf;
import mcblend.mixin.ParticleSpriteAccess;
import mcblend.mixin.ParticleSpriteContentsAccess;

/** Record the real vanilla QuadParticleRenderState.add payload, not a reconstruction of particle simulation.
 *  Pending observations are reset per rendered frame and committed exclusively on Flashback output.
 */
public final class ParticleCapture {
    public static final int MAX_PER_FRAME=768, MAX_TRACKS=4000, MAX_SAMPLES=120_000, MAX_SPRITES=512;
    private static final long MAX_PNG_BYTES=32L*1024*1024;
    private static Session session;
    private static Context context;
    private ParticleCapture() {}
    private record Sprite(String id,String name,int width,int height,byte[] png,boolean animated,String resource){}
    private record Key(int owner,int quad,String sprite,boolean translucent,int u0,int u1,int v0,int v1,boolean follow){}
    private record Observation(Key key,String kind,double x,double y,double z,Quaternionf rotation,Quaternionf camera,
                               Quaternionf relative,float half,int argb,int light,boolean offscreen){}
    private static final class Track {
        final Key key; final String kind; final JsonArray frames=new JsonArray();
        Track(Key key,String kind){this.key=key;this.kind=kind;}
    }
    private static final class Context {
        final SingleQuadParticle particle;final Camera camera;final boolean offscreen;int ordinal;
        Context(SingleQuadParticle p,Camera c,boolean o){particle=p;camera=c;offscreen=o;}
    }
    private static final class Session {
        final String shot; final IdentityHashMap<SingleQuadParticle,Integer> owners=new IdentityHashMap<>();
        final IdentityHashMap<TextureAtlasSprite,Sprite> spriteCache=new IdentityHashMap<>();
        final Set<TextureAtlasSprite> unavailable=Collections.newSetFromMap(new IdentityHashMap<>());
        final Set<SingleQuadParticle> seen=Collections.newSetFromMap(new IdentityHashMap<>());
        final Map<String,Integer> pendingUnsupported=new LinkedHashMap<>(); final Map<String,Long> unsupported=new LinkedHashMap<>(); final List<Sprite> sprites=new ArrayList<>();
        final LinkedHashMap<Key,Track> tracks=new LinkedHashMap<>();
        final LinkedHashMap<Key,Observation> pending=new LinkedHashMap<>();
        long assetBytes;int samples,renderedSamples,offscreenSamples,committedFrames,skipped,animatedSources;
        boolean budget,partial,accepting;int invisibleDraws;
        final Map<String,Integer> skipReasons=new LinkedHashMap<>();
        Session(String id){shot=id;}
    }
    public static boolean active(){return session!=null&&session.accepting;}
    static void start(String id){stop();session=new Session(id);}
    static void stop(){session=null;context=null;}
    static void beginRender(boolean accept){if(session!=null){session.accepting=accept;session.pending.clear();session.seen.clear();session.pendingUnsupported.clear();context=null;}}
    /** Scope the owning particle for the real, potentially overridden, particle.extract call. */
    public static void extract(SingleQuadParticle particle,QuadParticleRenderState state,Camera camera,float dt,boolean offscreen){
        Session s=session;
        if(s==null||!s.accepting){if(!offscreen)particle.extract(state,camera,dt);return;}
        if(offscreen && (s.seen.contains(particle)||!particle.isAlive()))return;
        if(offscreen && (s.pending.size()>=MAX_PER_FRAME||s.samples>=MAX_SAMPLES)){
            s.budget=true;return;
        }
        s.seen.add(particle);
        Context before=context;
        try{
            context=new Context(particle,camera,offscreen);
            particle.extract(state,camera,dt);
        } catch(RuntimeException ex) {
            // Never intercept ordinary vanilla errors; optional offscreen sampling must not crash rendering.
            if(!offscreen)throw ex;
            skip(s,"offscreen_exception");
        } finally { context=before; }
    }
    public static void noteUnsupportedGroup(String type,int count){if(session!=null && count>0)session.pendingUnsupported.merge(type,count,Math::max);}
    public static boolean canSampleOffscreen(){
        Session s=session;
        return s!=null && s.pending.size()<MAX_PER_FRAME && s.samples<MAX_SAMPLES;
    }
    public static boolean seen(SingleQuadParticle particle){return session!=null && session.seen.contains(particle);}
    public static void noteOffscreenBudget(){if(session!=null)session.budget=true;}

    public static void noteQuad(SingleQuadParticle.Layer layer,float x,float y,float z,float qx,float qy,float qz,float qw,
                                float half,float u0,float u1,float v0,float v1,int argb,int light){
        Session s=session; Context c=context;
        if(s==null||!s.accepting||c==null)return;
        int ordinal=c.ordinal++;
        if(s.pending.size()>=MAX_PER_FRAME||s.samples>=MAX_SAMPLES){s.budget=true;return;}
        if(!finite(x,y,z,qx,qy,qz,qw,half,u0,u1,v0,v1)||half<0||half>256||ordinal>=32){skip(s,"invalid_quad");return;}
        if(half==0f||((argb>>>24)&255)==0){s.invisibleDraws++;return;}
        try {
            TextureAtlasSprite texture=((ParticleSpriteAccess)(Object)c.particle).mcblend$particleSprite();
            if(texture==null){skip(s,"missing_sprite");return;}
            float du=texture.getU1()-texture.getU0(),dv=texture.getV1()-texture.getV0();
            if(du<=1e-8||dv<=1e-8){skip(s,"invalid_sprite_rect");return;}
            float a=(u0-texture.getU0())/du,b=(u1-texture.getU0())/du,
                  d=(v0-texture.getV0())/dv,e=(v1-texture.getV0())/dv;
            // Do not falsely attribute direct custom atlas draws to the particle's unrelated sprite.
            if(!finite(a,b,d,e)||!validUV(a)||!validUV(b)||!validUV(d)||!validUV(e)){skip(s,"uv_outside");return;}
            Sprite sprite=saveSprite(s,texture);
            if(sprite==null){skip(s,"sprite_copy_failed");return;}
            Quaternionf rotation=new Quaternionf(qx,qy,qz,qw);
            if(rotation.lengthSquared()<1e-8){skip(s,"invalid_quaternion");return;}
            rotation.normalize();
            Quaternionf camera=new Quaternionf(c.camera.rotation()).normalize();
            Quaternionf relative=new Quaternionf(camera).invert().mul(rotation).normalize();
            // The common XYZ aligned mode plus pure local roll can be retargeted to a different camera.
            boolean follow=c.particle.getFacingCameraMode()==SingleQuadParticle.FacingCameraMode.LOOKAT_XYZ
                    && Math.abs(relative.x)<0.0001f && Math.abs(relative.y)<0.0001f;
            Integer owner=s.owners.get(c.particle);
            if(owner==null){
                if(s.owners.size()>=MAX_TRACKS){s.budget=true;return;}
                owner=s.owners.size()+1;s.owners.put(c.particle,owner);
            }
            Key key=new Key(owner,ordinal,sprite.id,layer.translucent(),bits(a),bits(b),bits(d),bits(e),follow);
            Vec3 cam=c.camera.position();
            s.pending.put(key,new Observation(key,c.particle.getClass().getSimpleName(),cam.x+x,cam.y+y,cam.z+z,
                    rotation,camera,relative,half,argb,light,c.offscreen));
        }catch(IOException|RuntimeException ex){skip(s,"exception");}
    }
    private static void skip(Session s,String reason){s.skipped++;s.partial=true;s.skipReasons.merge(reason,1,Integer::sum);}
    private static boolean finite(float... v){for(float f:v)if(!Float.isFinite(f))return false;return true;}
    private static boolean validUV(float v){return v>=-0.002f && v<=1.002f;}
    // Quantization removes insignificant atlas float noise without changing actual texel crop.
    private static int bits(float v){return Math.round(Math.max(0,Math.min(1,v))*1000000f);}
    private static Sprite saveSprite(Session s, TextureAtlasSprite texture)throws IOException{
        Sprite old=s.spriteCache.get(texture);if(old!=null)return old;
        if(s.unavailable.contains(texture))return null;
        if(s.sprites.size()>=MAX_SPRITES||s.assetBytes>=MAX_PNG_BYTES){s.budget=true;return null;}
        var contents=texture.contents();
        NativeImage src=((ParticleSpriteContentsAccess)(Object)contents).mcblend$particleOriginalImage();
        int w=contents.width(),h=contents.height();
        if(src==null||w<1||h<1||w>1024||h>1024||src.getWidth()<w||src.getHeight()<h){
            s.unavailable.add(texture);return null;
        }
        // Copy actual pixel data from loaded sprite contents (works with replaced/generated textures);
        // no resource lookup, no external request. Animated atlas sheets retain frame zero, flagged.
        BufferedImage image=new BufferedImage(w,h,BufferedImage.TYPE_INT_ARGB);
        for(int yy=0;yy<h;yy++)for(int xx=0;xx<w;xx++)image.setRGB(xx,yy,src.getPixel(xx,yy));
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        if(!ImageIO.write(image,"PNG",out))throw new IOException("PNG writer unavailable");
        byte[] png=out.toByteArray();
        if(s.assetBytes+png.length>MAX_PNG_BYTES){s.budget=true;return null;}
        boolean animated=contents.isAnimated()||src.getWidth()!=w||src.getHeight()!=h;
        if(animated){s.animatedSources++;s.partial=true;}
        var name=contents.name();
        String path=(texture.atlasLocation().getPath().contains("particles")?"particle/":"")+name.getPath();
        var resource=net.minecraft.resources.Identifier.fromNamespaceAndPath(name.getNamespace(),"textures/"+path+".png");
        String source=net.minecraft.client.Minecraft.getInstance().getResourceManager().getResource(resource).isPresent()?resource.toString():null;
        Sprite result=new Sprite(String.format(Locale.ROOT,"sprite_%04d",s.sprites.size()+1),name.toString(),w,h,png,animated,source);
        s.assetBytes+=png.length;s.sprites.add(result);s.spriteCache.put(texture,result);return result;
    }
    static void commit(int frame){
        Session s=session;if(s==null)return;
        if(frame!=s.committedFrames){s.partial=true;return;}
        s.committedFrames++;
        for(var e:s.pendingUnsupported.entrySet()){s.partial=true;s.unsupported.merge(e.getKey(),(long)e.getValue(),Long::sum);}
        for(Observation o:s.pending.values()){
            if(s.samples>=MAX_SAMPLES){s.budget=true;break;}
            Track track=s.tracks.get(o.key);
            if(track==null){
                if(s.tracks.size()>=MAX_TRACKS){s.budget=true;continue;}
                track=new Track(o.key,o.kind);s.tracks.put(o.key,track);
            }
            JsonArray row=new JsonArray();row.add(frame);row.add(o.x);row.add(o.y);row.add(o.z);
            quat(row,o.rotation);quat(row,o.camera);quat(row,o.relative);
            row.add(o.half);row.add(Integer.toUnsignedLong(o.argb));row.add(o.light);row.add(o.offscreen?1:0);
            track.frames.add(row);s.samples++;
            if(o.offscreen)s.offscreenSamples++;else s.renderedSamples++;
        }
        s.pending.clear();s.seen.clear();context=null;
    }
    private static void quat(JsonArray a,Quaternionf q){a.add(q.x);a.add(q.y);a.add(q.z);a.add(q.w);}

    static String publish(Path camera,int frames,double fps){
        Session s=session;if(s==null)return "Particle capture unavailable";
        if(s.committedFrames!=frames)s.partial=true;
        Path folder=camera.getParent();String stem=camera.getFileName().toString().replaceFirst("\\.json$","");
        Path assets=folder.resolve(stem+".particles"),sidecar=folder.resolve(stem+".particles.json"),staged=null;
        List<Path> owned=new ArrayList<>();
        try{
            if(Files.exists(sidecar,LinkOption.NOFOLLOW_LINKS))throw new IOException("Particle sidecar already exists");
            JsonObject doc=new JsonObject();doc.addProperty("format","wbridge-particles");doc.addProperty("version",1);
            doc.addProperty("coordinate_system","minecraft");doc.addProperty("shot_id",s.shot);
            doc.addProperty("frame_count",frames);doc.addProperty("fps",fps);doc.addProperty("committed_frames",s.committedFrames);
            doc.addProperty("partial",s.partial||s.budget);doc.addProperty("budget_reached",s.budget);
            doc.addProperty("skipped_draws",s.skipped);doc.addProperty("invisible_degenerate_draws",s.invisibleDraws);JsonObject reasons=new JsonObject();s.skipReasons.forEach(reasons::addProperty);doc.add("skip_reasons",reasons);doc.addProperty("animated_sprite_sources_first_frame",s.animatedSources);
            JsonObject unsupported=new JsonObject();for(var e:s.unsupported.entrySet())unsupported.addProperty(e.getKey(),e.getValue());doc.add("unsupported_group_samples",unsupported);
            doc.addProperty("samples",s.samples);doc.addProperty("rendered_samples",s.renderedSamples);doc.addProperty("offscreen_samples",s.offscreenSamples);
            doc.addProperty("row_layout","frame,x,y,z,qx,qy,qz,qw,cqx,cqy,cqz,cqw,rqx,rqy,rqz,rqw,half_size,argb,light,offscreen");
            JsonArray sprites=new JsonArray();
            if(!s.sprites.isEmpty()){Files.createDirectory(assets);owned.add(assets);}
            for(Sprite sprite:s.sprites){
                Path p=assets.resolve(sprite.id+".png");Files.write(p,sprite.png,StandardOpenOption.CREATE_NEW);owned.add(p);
                JsonObject entry=new JsonObject();entry.addProperty("id",sprite.id);entry.addProperty("name",sprite.name);
                entry.addProperty("file",assets.getFileName()+"/"+p.getFileName());entry.addProperty("width",sprite.width);
                entry.addProperty("height",sprite.height);entry.addProperty("animated_first_frame",sprite.animated);if(sprite.resource!=null)entry.addProperty("texture_resource",sprite.resource);sprites.add(entry);
            }
            doc.add("sprites",sprites);
            JsonArray tracks=new JsonArray();
            int idx=0;for(Track t:s.tracks.values()){
                Key k=t.key;JsonObject obj=new JsonObject();obj.addProperty("id",++idx);obj.addProperty("particle",k.owner);
                obj.addProperty("quad",k.quad);obj.addProperty("kind",t.kind);obj.addProperty("sprite",k.sprite);
                obj.addProperty("translucent",k.translucent);obj.addProperty("camera_billboard",k.follow);
                JsonArray uv=new JsonArray();uv.add(k.u0/1000000.0);uv.add(k.u1/1000000.0);uv.add(k.v0/1000000.0);uv.add(k.v1/1000000.0);
                obj.add("uv",uv);obj.add("frames",t.frames);tracks.add(obj);
            }
            doc.add("tracks",tracks);
            staged=Files.createTempFile(folder,".particles-",".json");
            Files.writeString(staged,doc.toString(),StandardCharsets.UTF_8);
            try{Files.move(staged,sidecar,StandardCopyOption.ATOMIC_MOVE);}catch(AtomicMoveNotSupportedException ex){Files.move(staged,sidecar);}
            staged=null;
            System.out.printf(Locale.ROOT,"[worldbridge] particle capture: %d tracks, %d sprites, %d samples (%d rendered / %d offscreen), %d frames, partial=%s%n",
                    s.tracks.size(),s.sprites.size(),s.samples,s.renderedSamples,s.offscreenSamples,s.committedFrames,s.partial||s.budget);
            return s.partial||s.budget?"particle coverage partial; see camera.particles.json counters":null;
        }catch(IOException|RuntimeException ex){
            if(staged!=null)try{Files.deleteIfExists(staged);}catch(IOException ignored){}
            for(int i=owned.size()-1;i>=0;i--)try{Files.deleteIfExists(owned.get(i));}catch(IOException ignored){}
            return "particle publication failed: "+ex.getMessage();
        }
    }
}

