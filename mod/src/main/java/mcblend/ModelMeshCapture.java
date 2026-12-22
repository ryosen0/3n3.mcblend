package mcblend;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import com.google.gson.*;
import com.mojang.blaze3d.vertex.PoseStack;
import mcblend.mixin.ModelPartAccess;
import net.minecraft.client.Minecraft;
import net.minecraft.client.model.Model;
import net.minecraft.client.model.geom.ModelPart;
import net.minecraft.client.model.geom.PartPose;
import net.minecraft.client.renderer.entity.state.EntityRenderState;
import net.minecraft.client.renderer.state.CameraRenderState;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.Identifier;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.player.Player;
import org.joml.Matrix4f;
import org.joml.Vector3f;

public final class ModelMeshCapture {
 private static Session session;
 private static final int MAX_PARTS=4000, MAX_SAMPLES=2_000_000, MAX_STORED_ROWS=300_000;
 private record Info(UUID id,String kind){}
 private record SavedPart(ModelPart part,PartPose pose,boolean visible,boolean skip){}
 private record CubeData(String key,JsonArray verts,JsonArray uv,float[] matrix,String text,boolean exactText,boolean glowing,boolean foil){
  CubeData(String key,JsonArray verts,JsonArray uv,float[] matrix){this(key,verts,uv,matrix,null,false,false,false);}
 }
 private record Sample(Info info,Identifier texture,int tint,double x,double y,double z,List<CubeData> cubes){}
 private static final class PartTrack {
  final String id,kind,texture,name,text; final int tint; final boolean exactText,glowing,foil; final JsonArray verts,uv,frames=new JsonArray();
  int lastFrame=-2;double lastX,lastY,lastZ;float[] lastMatrix;JsonObject lastRow;
  PartTrack(String id,String kind,String texture,int tint,CubeData c){this.id=id;this.kind=kind;this.texture=texture;this.tint=tint;this.name=c.key;verts=c.verts;uv=c.uv;text=c.text;exactText=c.exactText;glowing=c.glowing;foil=c.foil;}
 }
 private static final class Session {
  final String shot;
  final IdentityHashMap<EntityRenderState,Info> states=new IdentityHashMap<>();
  final IdentityHashMap<EntityRenderState,Matrix4f> initial=new IdentityHashMap<>();
  final LinkedHashMap<UUID,Sample> pending=new LinkedHashMap<>();
  final ArrayList<Sample> pendingLayers=new ArrayList<>();
  final HashSet<String> skippedLayers=new HashSet<>();
  final HashSet<UUID> blockSeen=new HashSet<>();
  final SignBitmap signBitmap=new SignBitmap();
  final LinkedHashMap<String,PartTrack> tracks=new LinkedHashMap<>();
  final LinkedHashMap<String,byte[]> textures=new LinkedHashMap<>();
  int samples,storedRows,duplicatePoses,notes,inits,calls,offscreen,accepted,resourceMiss,offscreenBlocks;boolean partialBlocks,accepting;long textureBytes;String warning;
  Session(String shot){this.shot=shot;}
 }
 public static boolean active(){return session!=null&&session.accepting;}
 static void start(String shot){session=new Session(shot);}
 static void stop(){session=null;}
 static void beginRender(boolean accept){if(session!=null){session.accepting=accept;session.states.clear();session.initial.clear();session.pending.clear();session.pendingLayers.clear();session.blockSeen.clear();}}
 public static void noteState(Entity entity,EntityRenderState state){
  if(active() && entity instanceof LivingEntity && !entity.isSpectator()&&WorldBridgeExport.containsEntityInShot(state.x,state.y,state.z))
   {session.notes++;session.states.put(state,new Info(entity.getUUID(),BuiltInRegistries.ENTITY_TYPE.getKey(entity.getType()).toString()));}
 }
 static void sampleMissing(Minecraft mc,Entity entity,float dt){
  Session s=session;
  if(s==null||s.warning!=null||entity.isSpectator()||entity.isInvisible())return;
  try{
   s.offscreen++;var dispatcher=mc.getEntityRenderDispatcher();
   EntityRenderState state=dispatcher.extractEntity(entity,dt);
   noteState(entity,state);
   var renderer=dispatcher.getRenderer(state);
   if(renderer==null)return;
   PoseStack poses=new PoseStack();CameraRenderState camera=new CameraRenderState();
   camera.initialized=true;camera.pos=new net.minecraft.world.phys.Vec3(state.x,state.y,state.z);
   camera.entityPos=camera.pos;camera.orientation=new org.joml.Quaternionf();
   final Info info=new Info(entity.getUUID(),BuiltInRegistries.ENTITY_TYPE.getKey(entity.getType()).toString());
   final int[] order={0},modelOrder={0};
   var collector=(net.minecraft.client.renderer.SubmitNodeCollector) java.lang.reflect.Proxy.newProxyInstance(
    net.minecraft.client.renderer.SubmitNodeCollector.class.getClassLoader(),
    new Class<?>[]{net.minecraft.client.renderer.SubmitNodeCollector.class},
    (proxy,method,args)->{
     if(method.getName().equals("order"))return proxy;
     if(args==null)return null;
     int n=order[0]++;
     if(n>=96)return null;
     if(method.getName().equals("submitItem")&&args.length==9&&args[0] instanceof PoseStack pose&&args[5] instanceof int[] colors&&args[6] instanceof List<?> quads){
      boolean foil=args[8] instanceof net.minecraft.client.renderer.item.ItemStackRenderState.FoilType f&&f!=net.minecraft.client.renderer.item.ItemStackRenderState.FoilType.NONE;
      captureQuads(s,info,state.x,state.y,state.z,pose,quads,q->q.isTinted()&&q.tintIndex()>=0&&q.tintIndex()<colors.length?colors[q.tintIndex()]:-1,"item_"+n,foil);
     }else if(method.getName().equals("submitModel")&&args.length>=8&&args[0] instanceof Model model&&args[2] instanceof PoseStack pose&&args[3] instanceof net.minecraft.client.renderer.rendertype.RenderType type){
      var sprite=args.length>=10&&args[7] instanceof net.minecraft.client.renderer.texture.TextureAtlasSprite sp?sp:null;
      // The first sprite-less living body already comes from LivingModelMixin.
      boolean firstModel=modelOrder[0]++==0;
      if(!(renderer instanceof net.minecraft.client.renderer.entity.LivingEntityRenderer)||!firstModel||sprite!=null){
       if(sprite!=null||!(entity instanceof Player)||!(renderer instanceof net.minecraft.client.renderer.entity.LivingEntityRenderer)){
        captureSubmittedModel(s,info,state.x,state.y,state.z,model,args[1],pose,type,sprite,n,(Integer)args[6],renderer instanceof net.minecraft.client.renderer.entity.LivingEntityRenderer&&sprite==null?"layer_":"special_");
       }
      }
     }else if(method.getName().equals("submitModelPart")&&args.length>=6&&args[0] instanceof ModelPart part&&args[1] instanceof PoseStack pose&&args[2] instanceof net.minecraft.client.renderer.rendertype.RenderType type){
      var sprite=args[5] instanceof net.minecraft.client.renderer.texture.TextureAtlasSprite sp?sp:null;
      int tint=args.length>=9&&args[8] instanceof Integer tintValue?tintValue:-1;
      boolean foil=args.length>=8&&args[7] instanceof Boolean flag&&flag;
      captureSubmittedPart(s,info,state.x,state.y,state.z,part,pose,type,sprite,n,tint,foil,renderer instanceof net.minecraft.client.renderer.entity.LivingEntityRenderer?"item_specialpart_":"specialpart_");
     }else if(method.getName().equals("submitBlock")&&args.length>=2&&args[0] instanceof PoseStack pose&&args[1] instanceof net.minecraft.world.level.block.state.BlockState bs){
      captureBlockQuads(s,info,state.x,state.y,state.z,pose,bs,net.minecraft.core.BlockPos.containing(state.x,state.y,state.z),null,n);
     }else if(method.getName().equals("submitBlockModel")&&args.length>=8&&args[0] instanceof PoseStack pose&&args[2] instanceof net.minecraft.client.renderer.block.model.BlockStateModel model){
      captureRawBlockModel(s,info,state.x,state.y,state.z,pose,model,42L,0xff000000|((Math.round((Float)args[3]*255)&255)<<16)|((Math.round((Float)args[4]*255)&255)<<8)|(Math.round((Float)args[5]*255)&255),n);
     }
     return null;
    });
   // Execute the renderer's actual pose setup with a no-op collector, not an extra GPU draw.
   // This fills models for loaded mobs even when the original camera looked elsewhere.
   renderer.submit(state,poses,collector,camera);
  }catch(RuntimeException ex){System.err.println("[worldbridge] offscreen model skipped: "+ex);}
 }

 public static void initial(EntityRenderState state,PoseStack poses){
  Session s=session;if(s!=null && s.states.containsKey(state)){s.inits++;s.initial.put(state,new Matrix4f(poses.last().pose()));}
 }
 @SuppressWarnings({"rawtypes","unchecked"})
 public static void capture(EntityRenderState state,Model model,PoseStack poses,CameraRenderState camera,Identifier texture){
  Session s=session;if(s==null||s.warning!=null||state.isInvisible)return;s.calls++;
  Info info=s.states.get(state);Matrix4f initial=s.initial.get(state);
  if(info==null || initial==null || texture==null || s.pending.containsKey(info.id()))return;
  if(!saveModelTexture(s,texture))return;
  ArrayList<SavedPart> saved=new ArrayList<>();
  ModelPart root=model.root();
  for(ModelPart part:root.getAllParts())saved.add(new SavedPart(part,part.storePose(),part.visible,part.skipDraw));
  try{
   model.setupAnim(state);
   PoseStack stack=new PoseStack();
   Matrix4f relative=new Matrix4f(initial).invert().mul(poses.last().pose());
   stack.mulPose(relative);
   ArrayList<CubeData> cubes=new ArrayList<>();
   visit(root,stack,"root",cubes);
   // Recover true renderer-origin offset from its initial camera-relative translation when possible.
   Vector3f ip=initial.getTranslation(new Vector3f());
   double x=state.x,y=state.y,z=state.z;
   if(camera!=null && camera.pos!=null){
    double ox=camera.pos.x+ip.x,oy=camera.pos.y+ip.y,oz=camera.pos.z+ip.z;
    if(Math.abs(ox-x)<5 && Math.abs(oy-y)<5 && Math.abs(oz-z)<5){x=ox;y=oy;z=oz;}
   }
   if(!cubes.isEmpty()){s.accepted++;s.pending.put(info.id(),new Sample(info,texture,-1,x,y,z,cubes));}
  }catch(RuntimeException ex){if(s.skippedLayers.add("body:"+info.kind+":"+ex.getClass().getSimpleName()))System.err.println("[worldbridge] model body skipped "+info.kind+": "+ex);}
  finally{for(SavedPart part:saved){part.part.loadPose(part.pose);part.part.visible=part.visible;part.part.skipDraw=part.skip;}}
 }
 @SuppressWarnings({"rawtypes","unchecked"})
 private static void captureLayer(Session s,Info info,EntityRenderState state,Model model,Object layerState,PoseStack pose,net.minecraft.client.renderer.rendertype.RenderType type,int order,int tint){
  if(s.pendingLayers.size()>=512)return;
  try{
   var setup=((mcblend.mixin.RenderTypeAccess)(Object)type).mcblend$setup();
   var bindings=((mcblend.mixin.RenderSetupAccess)(Object)setup).mcblend$textures();
   Object binding=bindings.get("Sampler0");
   if(binding==null&&!bindings.isEmpty())binding=bindings.values().iterator().next();
   if(binding==null)return;
   Identifier texture=((mcblend.mixin.TextureBindingAccess)binding).mcblend$location();
   if(texture==null||!texture.getPath().startsWith("textures/entity/"))return;
   String key=texture.toString();
   if(!s.textures.containsKey(key)){
    var res=Minecraft.getInstance().getResourceManager().getResource(texture);if(res.isEmpty())return;
    byte[] bytes;try(var in=res.get().open()){bytes=in.readNBytes(8*1024*1024+1);}
    if(bytes.length>8*1024*1024||bytes.length<24||s.textureBytes+bytes.length>64L*1024*1024)return;
    s.textures.put(key,bytes);s.textureBytes+=bytes.length;
   }
   ModelPart root=model.root();ArrayList<SavedPart> saved=new ArrayList<>();
   for(ModelPart part:root.getAllParts())saved.add(new SavedPart(part,part.storePose(),part.visible,part.skipDraw));
   try{
    model.setupAnim(layerState);
    PoseStack stack=new PoseStack();stack.mulPose(pose.last().pose());
    ArrayList<CubeData> cubes=new ArrayList<>();visit(root,stack,"layer_"+order,cubes);
    if(!cubes.isEmpty())s.pendingLayers.add(new Sample(info,texture,tint,state.x,state.y,state.z,cubes));
   }finally{for(SavedPart part:saved){part.part.loadPose(part.pose);part.part.visible=part.visible;part.part.skipDraw=part.skip;}}
  }catch(IOException|RuntimeException ex){if(s.skippedLayers.add(info.kind+":"+ex.getClass().getSimpleName()))System.err.println("[worldbridge] layer skipped "+info.kind+": "+ex);}
 }
 static void blockBudget(){if(session!=null)session.partialBlocks=true;}
 private static Info blockInfo(net.minecraft.world.level.block.entity.BlockEntityType<?> type,net.minecraft.core.BlockPos pos){
  String key=BuiltInRegistries.BLOCK_ENTITY_TYPE.getKey(type).toString();
  String dimension=Minecraft.getInstance().level==null?"unknown":Minecraft.getInstance().level.dimension().identifier().toString();
  return new Info(UUID.nameUUIDFromBytes((dimension+"|block|"+pos.asLong()).getBytes(StandardCharsets.UTF_8)), "mcblend:block_entity/"+key.replace(':','/'));
 }
 @SuppressWarnings({"rawtypes","unchecked"})
 static void sampleMissingBlock(net.minecraft.client.renderer.blockentity.BlockEntityRenderDispatcher dispatcher,net.minecraft.world.level.block.entity.BlockEntity entity,float dt,CameraRenderState camera){
  Session s=session;if(s==null||s.warning!=null||s.blockSeen.contains(blockInfo(entity.getType(),entity.getBlockPos()).id()))return;
  try{
   var renderer=dispatcher.getRenderer(entity);if(renderer==null)return;
   var state=renderer.createRenderState();
   ((net.minecraft.client.renderer.blockentity.BlockEntityRenderer)renderer).extractRenderState(entity,state,dt,camera.pos,null);
   int before=s.pendingLayers.size();captureBlock(dispatcher,state,camera);
   if(s.pendingLayers.size()>before)s.offscreenBlocks++;
  }catch(RuntimeException ex){if(s.skippedLayers.add("offscreen_block:"+entity.getType()+":"+ex.getClass().getSimpleName()))System.err.println("[worldbridge] offscreen block skipped "+entity.getType()+": "+ex);}
 }
 /** Capture the model-backed block entity submission independently of the GPU.
  * Sprite UVs are local to the original sprite, so the exported original PNG
  * is paired with original model UVs (not atlas coordinates).
  * Unsupported special geometry is deliberately not synthesized.
  */
 @SuppressWarnings({"rawtypes","unchecked"})
 public static void captureBlock(net.minecraft.client.renderer.blockentity.BlockEntityRenderDispatcher dispatcher,
     net.minecraft.client.renderer.blockentity.state.BlockEntityRenderState state,CameraRenderState camera){
  Session s=session;
  if(s==null||s.warning!=null||state.blockPos==null||state.blockEntityType==null||s.pendingLayers.size()>=512)return;
  String type=BuiltInRegistries.BLOCK_ENTITY_TYPE.getKey(state.blockEntityType).toString();
  var pos=state.blockPos;
  Info info=blockInfo(state.blockEntityType,pos);
  if(!s.blockSeen.add(info.id()))return;
  if(!WorldBridgeExport.containsBlockInShot(pos))return;
  final int[] ordinal={0};
  try{
   var renderer=dispatcher.getRenderer(state);if(renderer==null)return;
   var collector=(net.minecraft.client.renderer.SubmitNodeCollector)java.lang.reflect.Proxy.newProxyInstance(
    net.minecraft.client.renderer.SubmitNodeCollector.class.getClassLoader(),
    new Class<?>[]{net.minecraft.client.renderer.SubmitNodeCollector.class},
    (proxy,method,args)->{
     if(method.getName().equals("order"))return proxy;
     int n=ordinal[0]++;
     if(n>=64||args==null)return null;
     if(method.getName().equals("submitMovingBlock")&&args.length==2&&args[0] instanceof PoseStack pose&&args[1] instanceof net.minecraft.client.renderer.block.MovingBlockRenderState moving){
      if(moving.blockState!=null&&moving.randomSeedPos!=null)captureBlockQuads(s,info,pos.getX(),pos.getY(),pos.getZ(),pose,moving.blockState,moving.randomSeedPos,moving,n);
     }else if(method.getName().equals("submitText")&&args.length==10&&args[0] instanceof PoseStack pose&&args[3] instanceof net.minecraft.util.FormattedCharSequence line){
      captureSignText(s,info,pos.getX(),pos.getY(),pos.getZ(),pose,(Float)args[1],(Float)args[2],line,(Integer)args[6],(Integer)args[9],(Integer)args[8],n);
     }else if(method.getName().equals("submitItem")&&args.length==9&&args[0] instanceof PoseStack pose&&args[5] instanceof int[] colors&&args[6] instanceof List<?> quads){
      boolean foil=args[8] instanceof net.minecraft.client.renderer.item.ItemStackRenderState.FoilType f&&f!=net.minecraft.client.renderer.item.ItemStackRenderState.FoilType.NONE;
      captureQuads(s,info,pos.getX(),pos.getY(),pos.getZ(),pose,quads,q->q.isTinted()&&q.tintIndex()>=0&&q.tintIndex()<colors.length?colors[q.tintIndex()]:-1,"item_"+n,foil);
     }else if(method.getName().equals("submitBlock")&&args.length>=2&&args[0] instanceof PoseStack pose&&args[1] instanceof net.minecraft.world.level.block.state.BlockState bs){
      captureBlockQuads(s,info,pos.getX(),pos.getY(),pos.getZ(),pose,bs,pos,null,n);
     }else if(method.getName().equals("submitModel")&&args.length>=8&&args[0] instanceof Model model&&args[2] instanceof PoseStack pose&&args[3] instanceof net.minecraft.client.renderer.rendertype.RenderType renderType){
      var sprite=args.length>=10&&args[7] instanceof net.minecraft.client.renderer.texture.TextureAtlasSprite sp?sp:null;
      Identifier texture=blockTexture(sprite,renderType);
      if(texture==null||!saveModelTexture(s,texture))return null;
      ModelPart root=model.root();ArrayList<SavedPart> saved=new ArrayList<>();
      for(ModelPart part:root.getAllParts())saved.add(new SavedPart(part,part.storePose(),part.visible,part.skipDraw));
      try{
       model.setupAnim(args[1]);
       PoseStack stack=new PoseStack();stack.mulPose(pose.last().pose());
       ArrayList<CubeData> cubes=new ArrayList<>();visit(root,stack,"block_"+n,cubes);
       if(!cubes.isEmpty())s.pendingLayers.add(new Sample(info,texture,(Integer)args[6],pos.getX(),pos.getY(),pos.getZ(),cubes));
      }finally{for(SavedPart part:saved){part.part.loadPose(part.pose);part.part.visible=part.visible;part.part.skipDraw=part.skip;}}
     }else if(method.getName().equals("submitModelPart")&&args.length>=6&&args[0] instanceof ModelPart part&&args[1] instanceof PoseStack pose&&args[2] instanceof net.minecraft.client.renderer.rendertype.RenderType renderType){
      var sprite=args[5] instanceof net.minecraft.client.renderer.texture.TextureAtlasSprite sp?sp:null;
      Identifier texture=blockTexture(sprite,renderType);
      if(texture==null||!saveModelTexture(s,texture))return null;
      PoseStack stack=new PoseStack();stack.mulPose(pose.last().pose());
      ArrayList<CubeData> cubes=new ArrayList<>();visit(part,stack,"blockpart_"+n,cubes);
      int tint=args.length>=9&&args[8] instanceof Integer tintValue?tintValue:-1;
      boolean foil=args.length>=8&&args[7] instanceof Boolean flag&&flag;
      if(foil)cubes=foilCubes(s,cubes);
      if(!cubes.isEmpty())s.pendingLayers.add(new Sample(info,texture,tint,pos.getX(),pos.getY(),pos.getZ(),cubes));
     }
     return null;
    });
   renderer.submit(state,new PoseStack(),collector,camera);
  }catch(RuntimeException ex){if(s.skippedLayers.add("block:"+type+":"+ex.getClass().getSimpleName()))System.err.println("[worldbridge] block model skipped "+type+": "+ex);}
 }
 private static Identifier blockTexture(net.minecraft.client.renderer.texture.TextureAtlasSprite sprite,net.minecraft.client.renderer.rendertype.RenderType type){
  if(sprite!=null){
   Identifier name=sprite.contents().name();
   return Identifier.fromNamespaceAndPath(name.getNamespace(),"textures/"+name.getPath()+".png");
  }
  var bindings=((mcblend.mixin.RenderSetupAccess)(Object)((mcblend.mixin.RenderTypeAccess)(Object)type).mcblend$setup()).mcblend$textures();
  Object b=bindings.get("Sampler0");if(b==null&&!bindings.isEmpty())b=bindings.values().iterator().next();
  if(b==null)return null;
  Identifier name=((mcblend.mixin.TextureBindingAccess)b).mcblend$location();
  return name!=null&&name.getPath().startsWith("textures/")&&name.getPath().endsWith(".png")?name:null;
 }
 private static boolean saveModelTexture(Session s,Identifier texture){
  String key=texture.toString();if(s.textures.containsKey(key))return true;
  try{
   var mc=Minecraft.getInstance();
   var res=mc.getResourceManager().getResource(texture);
   byte[] bytes;
   if(res.isPresent()){try(var in=res.get().open()){bytes=in.readNBytes(8*1024*1024+1);}}
   else {
    // Use only already-resolved skin pixels, never getTexture/load or a network request.
    var tex=((mcblend.mixin.TextureManagerAccess)mc.getTextureManager()).worldbridge$loadedTextures().get(texture);
    if(!(tex instanceof net.minecraft.client.renderer.texture.DynamicTexture dynamic)){s.resourceMiss++;return false;}
    var pixels=dynamic.getPixels();
    if(pixels==null||pixels.getWidth()!=64||pixels.getHeight()!=64){s.resourceMiss++;return false;}
    var image=new java.awt.image.BufferedImage(64,64,java.awt.image.BufferedImage.TYPE_INT_ARGB);
    image.setRGB(0,0,64,64,pixels.getPixels(),0,64);
    var out=new ByteArrayOutputStream();if(!javax.imageio.ImageIO.write(image,"PNG",out))return false;
    bytes=out.toByteArray();
   }
   if(bytes.length>8*1024*1024||bytes.length<24||(bytes[0]&255)!=137||bytes[1]!=80||s.textureBytes+bytes.length>64L*1024*1024||s.textures.size()>=256)return false;
   s.textures.put(key,bytes);s.textureBytes+=bytes.length;return true;
  }catch(IOException ex){return false;}
 }
 private static final Identifier GLINT_TEXTURE=Identifier.withDefaultNamespace("textures/misc/enchanted_glint_item.png");
 private static ArrayList<CubeData> foilCubes(Session s,List<CubeData> cubes){
  ArrayList<CubeData> result=new ArrayList<>();
  boolean ok=saveModelTexture(s,GLINT_TEXTURE);
  for(var c:cubes)result.add(new CubeData(c.key,c.verts,c.uv,c.matrix,c.text,c.exactText,c.glowing,ok));
  return result;
 }
 @SuppressWarnings({"rawtypes","unchecked"})
 private static void captureSubmittedModel(Session s,Info info,double x,double y,double z,Model model,Object state,PoseStack pose,net.minecraft.client.renderer.rendertype.RenderType type,net.minecraft.client.renderer.texture.TextureAtlasSprite sprite,int order,int tint,String prefix){
  if(s.pendingLayers.size()>=512)return;
  Identifier texture=blockTexture(sprite,type);if(texture==null||!saveModelTexture(s,texture))return;
  ModelPart root=model.root();ArrayList<SavedPart> saved=new ArrayList<>();
  for(ModelPart part:root.getAllParts())saved.add(new SavedPart(part,part.storePose(),part.visible,part.skipDraw));
  try{
   model.setupAnim(state);
   PoseStack stack=new PoseStack();stack.mulPose(pose.last().pose());
   ArrayList<CubeData> cubes=new ArrayList<>();visit(root,stack,prefix+order,cubes);
   if(!cubes.isEmpty())s.pendingLayers.add(new Sample(info,texture,tint,x,y,z,cubes));
  }finally{for(SavedPart part:saved){part.part.loadPose(part.pose);part.part.visible=part.visible;part.part.skipDraw=part.skip;}}
 }
 private static void captureSubmittedPart(Session s,Info info,double x,double y,double z,ModelPart part,PoseStack pose,net.minecraft.client.renderer.rendertype.RenderType type,net.minecraft.client.renderer.texture.TextureAtlasSprite sprite,int order,int tint,boolean foil,String prefix){
  if(s.pendingLayers.size()>=512)return;
  Identifier texture=blockTexture(sprite,type);if(texture==null||!saveModelTexture(s,texture))return;
  PoseStack stack=new PoseStack();stack.mulPose(pose.last().pose());
  ArrayList<CubeData> cubes=new ArrayList<>();visit(part,stack,prefix+order,cubes);
  if(foil)cubes=foilCubes(s,cubes);
  if(!cubes.isEmpty())s.pendingLayers.add(new Sample(info,texture,tint,x,y,z,cubes));
 }
 private static void captureBlockQuads(Session s,Info info,double x,double y,double z,PoseStack pose,net.minecraft.world.level.block.state.BlockState bs,net.minecraft.core.BlockPos seedPos,net.minecraft.world.level.BlockAndTintGetter moving,int order){
  var mc=Minecraft.getInstance();var model=mc.getBlockRenderer().getBlockModel(bs);
  List<net.minecraft.client.renderer.block.model.BakedQuad> quads=new ArrayList<>();
  for(var part:model.collectParts(net.minecraft.util.RandomSource.create(bs.getSeed(seedPos)))){
   quads.addAll(part.getQuads(null));for(var direction:net.minecraft.core.Direction.values())quads.addAll(part.getQuads(direction));
  }
  var level=moving!=null?moving:mc.level;
  var tintPos=moving instanceof net.minecraft.client.renderer.block.MovingBlockRenderState ms?ms.blockPos:seedPos;
  captureQuads(s,info,x,y,z,pose,quads,q->q.isTinted()?mc.getBlockColors().getColor(bs,level,tintPos,q.tintIndex()):-1,"moving_"+order,false);
 }
 private static void captureRawBlockModel(Session s,Info info,double x,double y,double z,PoseStack pose,net.minecraft.client.renderer.block.model.BlockStateModel model,long seed,int tint,int order){
  List<net.minecraft.client.renderer.block.model.BakedQuad> quads=new ArrayList<>();
  for(var part:model.collectParts(net.minecraft.util.RandomSource.create(seed))){
   quads.addAll(part.getQuads(null));for(var direction:net.minecraft.core.Direction.values())quads.addAll(part.getQuads(direction));
  }
  captureQuads(s,info,x,y,z,pose,quads,q->q.isTinted()?tint:-1,"blockmodel_"+order,false);
 }
 private static void captureSignText(Session s,Info info,double x,double y,double z,PoseStack pose,float tx,float ty,net.minecraft.util.FormattedCharSequence seq,int color,int outline,int light,int order){
  if(s.pendingLayers.size()>=512)return;
  SignBitmap.Line line=s.signBitmap.render(seq,color,outline,light==15728880);
  if(line==null||line.text().isBlank())return;
  Identifier texture=Identifier.fromNamespaceAndPath("mcblend","generated/sign/"+SignBitmap.hash(line.png())+".png");
  String key=texture.toString();
  if(!s.textures.containsKey(key)){
   if(s.textures.size()>=256||s.textureBytes+line.png().length>64L*1024*1024)return;
   s.textures.put(key,line.png());s.textureBytes+=line.png().length;
  }
  JsonArray v=new JsonArray(),u=new JsonArray();
  float ax=tx-line.padding(),ay=ty-line.padding(),bx=ax+line.width(),by=ay+line.height();
  for(float f:new float[]{ax,ay,0,ax,by,0,bx,by,0,bx,ay,0})v.add(f);
  for(float f:new float[]{0,0,0,1,1,1,1,0})u.add(f);
  float[] mat=new float[16];pose.last().pose().get(mat);
  var cube=new CubeData("signtext_"+order+"/"+SignBitmap.hash(line.png()),v,u,mat,line.text(),line.nativeBitmap(),line.glowing(),false);
  s.pendingLayers.add(new Sample(info,texture,-1,x,y,z,List.of(cube)));
 }
 private record ItemGroup(Identifier texture,int tint){}
 private static void captureQuads(Session s,Info info,double x,double y,double z,PoseStack pose,List<?> quads,java.util.function.ToIntFunction<net.minecraft.client.renderer.block.model.BakedQuad> color,String prefix,boolean foil){
  if(quads.size()>4096||s.pendingLayers.size()>=512)return;
  boolean actualFoil=foil&&saveModelTexture(s,GLINT_TEXTURE);
  LinkedHashMap<ItemGroup,List<net.minecraft.client.renderer.block.model.BakedQuad>> groups=new LinkedHashMap<>();
  for(Object raw:quads){
   if(!(raw instanceof net.minecraft.client.renderer.block.model.BakedQuad quad))continue;
   var sprite=quad.sprite();if(sprite==null)continue;
   Identifier name=sprite.contents().name();Identifier texture=Identifier.fromNamespaceAndPath(name.getNamespace(),"textures/"+name.getPath()+".png");
   int tint=color.applyAsInt(quad);
   if(!saveModelTexture(s,texture))continue;
   groups.computeIfAbsent(new ItemGroup(texture,tint),k->new ArrayList<>()).add(quad);
  }
  float[] mat=new float[16];pose.last().pose().get(mat);
  for(var group:groups.entrySet()){
   ArrayList<CubeData> chunks=new ArrayList<>();int n=0;
   List<net.minecraft.client.renderer.block.model.BakedQuad> list=group.getValue();
   for(int start=0;start<list.size();start+=24){
    JsonArray v=new JsonArray(),u=new JsonArray();
    for(var quad:list.subList(start,Math.min(start+24,list.size()))){
     var sprite=quad.sprite();float du=sprite.getU1()-sprite.getU0(),dv=sprite.getV1()-sprite.getV0();if(du<=0||dv<=0)continue;
     for(int i=0;i<4;i++){
      var p=quad.position(i);v.add(p.x());v.add(p.y());v.add(p.z());
      long packed=quad.packedUV(i);u.add((net.minecraft.client.model.geom.builders.UVPair.unpackU(packed)-sprite.getU0())/du);u.add((net.minecraft.client.model.geom.builders.UVPair.unpackV(packed)-sprite.getV0())/dv);
     }
    }
    if(v.size()>0)chunks.add(new CubeData(prefix+"/"+n+++"/"+Integer.toHexString(Objects.hash(v.toString(),u.toString())),v,u,mat,null,false,false,actualFoil));
   }
   if(!chunks.isEmpty()&&s.pendingLayers.size()<512)s.pendingLayers.add(new Sample(info,group.getKey().texture(),group.getKey().tint(),x,y,z,chunks));
  }
 }
 private static void visit(ModelPart part,PoseStack stack,String path,List<CubeData> out){
  if(!part.visible || out.size()>=512)return;
  stack.pushPose();part.translateAndRotate(stack);
  try{
   ModelPartAccess a=(ModelPartAccess)(Object)part;
   if(!part.skipDraw){
    int i=0;for(ModelPart.Cube cube:a.mcblend$cubes()){
     JsonArray v=new JsonArray(),u=new JsonArray();
     for(var polygon:cube.polygons)for(var vert:polygon.vertices()){
      v.add(vert.worldX());v.add(vert.worldY());v.add(vert.worldZ());u.add(vert.u());u.add(vert.v());
     }
     if(v.size()==0||v.size()%12!=0)continue;
     float[] mat=new float[16];stack.last().pose().get(mat);
     String id=path+"/"+(i++)+"/"+Integer.toHexString(Objects.hash(v.toString(),u.toString()));
     out.add(new CubeData(id,v,u,mat));
    }
   }
   for(var child:a.mcblend$children().entrySet())visit(child.getValue(),stack,path+"/"+child.getKey(),out);
  }finally{stack.popPose();}
 }
 static void commit(int frame){
  Session s=session;if(s==null||s.warning!=null)return;
  ArrayList<Sample> combined=new ArrayList<>(s.pending.values());combined.addAll(s.pendingLayers);
  for(Sample sample:combined){
   String id=UUID.nameUUIDFromBytes((s.shot+":"+sample.info.id()).getBytes(StandardCharsets.UTF_8)).toString();
   for(CubeData cube:sample.cubes){
    String key=id+"|"+sample.texture+"|"+sample.tint+"|"+cube.key+"|"+cube.foil;
    if((!s.tracks.containsKey(key)&&s.tracks.size()>=MAX_PARTS)||s.samples>=MAX_SAMPLES){s.warning="model track/sample budget reached";return;}
    PartTrack track=s.tracks.computeIfAbsent(key,k->new PartTrack(id,sample.info.kind,sample.texture.toString(),sample.tint,cube));
    if(track.lastFrame==frame){s.duplicatePoses++;continue;}
    boolean exactRepeat=track.lastFrame==frame-1&&track.lastRow!=null&&Double.compare(track.lastX,sample.x)==0&&Double.compare(track.lastY,sample.y)==0&&Double.compare(track.lastZ,sample.z)==0&&Arrays.equals(track.lastMatrix,cube.matrix);
    if(exactRepeat){
     track.lastRow.addProperty("end_frame",frame);
    }else{
     if(s.storedRows>=MAX_STORED_ROWS){s.warning="stored model pose budget reached";return;}
     JsonObject row=new JsonObject();row.addProperty("frame",frame);row.addProperty("x",sample.x);row.addProperty("y",sample.y);row.addProperty("z",sample.z);
     JsonArray matrix=new JsonArray();for(float v:cube.matrix)matrix.add(v);row.add("matrix",matrix);track.frames.add(row);
     track.lastRow=row;track.lastX=sample.x;track.lastY=sample.y;track.lastZ=sample.z;track.lastMatrix=cube.matrix.clone();s.storedRows++;
    }
    track.lastFrame=frame;s.samples++;
   }
  }
 }
 static String publish(Path camera,int frames,double fps){
  Session s=session;if(s==null)return "render model capture unavailable";
  System.out.println("[worldbridge] body capture diagnostic: notes="+s.notes+" initial="+s.inits+" submit="+s.calls+" offscreen="+s.offscreen+" accepted="+s.accepted+" missingTextures="+s.resourceMiss+" offscreenBlockSamples="+s.offscreenBlocks+" samples="+s.samples+" warning="+s.warning);
  if(s.tracks.isEmpty())return s.warning;
  try{
   String stem=camera.getFileName().toString().replaceFirst("\\.json$","");
   Path dir=camera.resolveSibling(stem+".models");Files.createDirectory(dir);
   Path file=camera.resolveSibling(stem+".models.json");
   JsonObject doc=new JsonObject();doc.addProperty("format","wbridge-entity-models");doc.addProperty("version",2);doc.addProperty("source_pose_samples",s.samples);doc.addProperty("stored_pose_rows",s.storedRows);doc.addProperty("duplicate_pose_submissions",s.duplicatePoses);
   doc.addProperty("shot_id",s.shot);doc.addProperty("fps",fps);doc.addProperty("frame_count",frames);
   doc.addProperty("partial_base_models_only",false);doc.addProperty("partial_model_layers",true);doc.addProperty("offscreen_block_samples",s.offscreenBlocks);doc.addProperty("block_entity_budget_reached",s.partialBlocks);if(s.warning!=null)doc.addProperty("warning",s.warning);
   JsonObject textures=new JsonObject();int i=0;
   for(var e:s.textures.entrySet()){
    String name=String.format(Locale.ROOT,"texture_%03d.png",++i);Files.write(dir.resolve(name),e.getValue(),StandardOpenOption.CREATE_NEW);
    textures.addProperty(e.getKey(),dir.getFileName()+"/"+name);
   }
   JsonArray tracks=new JsonArray();for(PartTrack t:s.tracks.values()){
    JsonObject o=new JsonObject();o.addProperty("id",t.id);o.addProperty("type",t.kind);if(t.kind.startsWith("mcblend:block_entity/"))o.addProperty("category","block_entity");else if(t.name.startsWith("item_"))o.addProperty("category","item");o.addProperty("name",t.name);o.addProperty("texture",t.texture);o.addProperty("tint",t.tint);if(t.text!=null){o.addProperty("text",t.text);o.addProperty("text_native_bitmap",t.exactText);o.addProperty("text_glowing",t.glowing);}if(t.foil)o.addProperty("glint_texture",GLINT_TEXTURE.toString());
    o.add("vertices",t.verts);o.add("uv",t.uv);o.add("frames",t.frames);tracks.add(o);
   }
   doc.add("textures",textures);doc.add("parts",tracks);
   Files.writeString(file,doc.toString(),StandardOpenOption.CREATE_NEW);
   System.out.println("[worldbridge] real mob body parts="+s.tracks.size()+" pose samples="+s.samples+" stored rows="+s.storedRows+" -> "+file);
   return s.warning;
  }catch(IOException|RuntimeException ex){return "mob model export failed: "+ex;}
 }
}
