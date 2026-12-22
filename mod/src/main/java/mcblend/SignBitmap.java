package mcblend;

import java.awt.*;
import java.awt.image.BufferedImage;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import javax.imageio.ImageIO;
import com.google.gson.*;
import net.minecraft.client.Minecraft;
import net.minecraft.network.chat.FontDescription;
import net.minecraft.network.chat.Style;
import net.minecraft.resources.Identifier;
import net.minecraft.util.FormattedCharSequence;

/** Reconstruct sign line bitmaps from the selected resource pack's bitmap providers.
 *  Native text, positions and colors come from submitText; uncommon font providers
 *  are explicitly flagged as fallback, not represented as a native glyph match.
 */
final class SignBitmap {
 record Glyph(BufferedImage image,int x,int y,int w,int h,int logicalHeight,int ascent){}
 record CharacterRun(int codepoint,Style style){}
 record Line(String text,byte[] png,int width,int height,int padding,boolean nativeBitmap,boolean glowing){}
 private final Map<Integer,Glyph> glyphs=new HashMap<>();
 private final Map<String,Line> lines=new LinkedHashMap<>();
 private boolean initialized;
 private void prepare(){
  if(initialized)return;initialized=true;
  loadFont(Identifier.withDefaultNamespace("default"),new HashSet<>(),0);
 }
 private void loadFont(Identifier id,Set<Identifier> visited,int depth){
  if(depth>8||!visited.add(id)||glyphs.size()>20000)return;
  var rm=Minecraft.getInstance().getResourceManager();
  try(var stream=rm.open(Identifier.fromNamespaceAndPath(id.getNamespace(),"font/"+id.getPath()+".json"));
      var reader=new InputStreamReader(stream,StandardCharsets.UTF_8)){
   var doc=JsonParser.parseReader(reader).getAsJsonObject();
   for(var raw:doc.getAsJsonArray("providers")){
    var p=raw.getAsJsonObject();String type=p.get("type").getAsString();
    if(type.equals("reference")){loadFont(Identifier.parse(p.get("id").getAsString()),visited,depth+1);continue;}
    if(!type.equals("bitmap"))continue;
    Identifier file=Identifier.parse(p.get("file").getAsString());
    BufferedImage image;
    try(var in=rm.open(Identifier.fromNamespaceAndPath(file.getNamespace(),"textures/"+file.getPath()))){image=ImageIO.read(in);}
    if(image==null||image.getWidth()>4096||image.getHeight()>4096)continue;
    var rows=p.getAsJsonArray("chars");if(rows.isEmpty())continue;
    int count=rows.get(0).getAsString().codePointCount(0,rows.get(0).getAsString().length());
    if(count==0||image.getWidth()%count!=0||image.getHeight()%rows.size()!=0)continue;
    int cw=image.getWidth()/count,ch=image.getHeight()/rows.size(),logical=p.has("height")?p.get("height").getAsInt():8,ascent=p.get("ascent").getAsInt();
    if(logical<1||logical>64||ascent<0||ascent>64)continue;
    for(int y=0;y<rows.size();y++){
     int[] code=rows.get(y).getAsString().codePoints().toArray();
     for(int x=0;x<Math.min(code.length,count);x++)if(code[x]!=0)glyphs.putIfAbsent(code[x],new Glyph(image,x*cw,y*ch,cw,ch,logical,ascent));
    }
   }
  }catch(IOException|RuntimeException ex){/* unsupported provider; explicit fallback below */}
 }
 private static int opaque(int c){return (c>>>24)==0?c|0xff000000:c;}
 private static String keyOf(ArrayList<CharacterRun> runs,int color,int outline,boolean glow){
  StringBuilder b=new StringBuilder();b.append(color).append('|').append(outline).append('|').append(glow);
  for(var c:runs)b.append('|').append(c.codepoint()).append(':').append(c.style().getColor()).append(':').append(c.style().isBold()).append(c.style().isItalic()).append(c.style().isObfuscated()).append(c.style().isUnderlined()).append(c.style().isStrikethrough()).append(c.style().getFont());
  return b.toString();
 }
 Line render(FormattedCharSequence sequence,int color,int outline,boolean glow){
  ArrayList<CharacterRun> runs=new ArrayList<>();
  sequence.accept((i,style,codepoint)->{if(runs.size()>=256)return false;runs.add(new CharacterRun(codepoint,style));return true;});
  if(runs.isEmpty())return null;
  String key=keyOf(runs,color,outline,glow);
  if(lines.containsKey(key))return lines.get(key);
  if(lines.size()>=512)return null;
  prepare();
  var font=Minecraft.getInstance().font;
  int advance=font.width(sequence),padding=3,height=20,width=Math.max(1,advance)+padding*2+8;
  if(width>1024)return null;
  BufferedImage result=new BufferedImage(width,height,BufferedImage.TYPE_INT_ARGB);
  boolean exact=true;int cursor=padding;
  StringBuilder text=new StringBuilder();
  for(var run:runs){
   int code=run.codepoint();Style style=run.style();text.appendCodePoint(code);
   int a=font.width(FormattedCharSequence.codepoint(code,style));
   int c=opaque(style.getColor()!=null?(color&0xff000000)|style.getColor().getValue():color);
   if(code!=32&&code!=0x200c){
    Glyph g=style.getFont().equals(FontDescription.DEFAULT)?glyphs.get(code):null;
    if(g!=null&&!style.isObfuscated()){
     int h=g.logicalHeight,w=Math.max(1,Math.round((float)g.w*g.logicalHeight/g.h));
     int by=padding+7-g.ascent;
     for(int yy=0;yy<h;yy++)for(int xx=0;xx<w;xx++){
      int pix=g.image.getRGB(g.x+xx*g.w/w,g.y+yy*g.h/h);
      int alpha=(pix>>>24)*(c>>>24)/255;if(alpha==0)continue;
      int dx=cursor+xx+(style.isItalic()?Math.round((h-yy-4)*0.25f):0),dy=by+yy;
      int out=(alpha<<24)|((((pix>>16)&255)*((c>>16)&255)/255)<<16)|((((pix>>8)&255)*((c>>8)&255)/255)<<8)|((pix&255)*(c&255)/255);
      put(result,dx,dy,out);if(style.isBold())put(result,dx+1,dy,out);
     }
    } else {
     exact=false;
     Graphics2D gr=result.createGraphics();
     try{gr.setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING,RenderingHints.VALUE_TEXT_ANTIALIAS_OFF);gr.setColor(new Color(c,true));gr.setFont(new Font(Font.SANS_SERIF,style.isBold()?Font.BOLD:Font.PLAIN,8));gr.drawString(new String(Character.toChars(code)),cursor,padding+7);}finally{gr.dispose();}
    }
   }
   if(style.isUnderlined())for(int x=0;x<a;x++)put(result,cursor+x,padding+8,c);
   if(style.isStrikethrough())for(int x=0;x<a;x++)put(result,cursor+x,padding+4,c);
   if(style.isItalic()||style.isBold()||style.isUnderlined()||style.isStrikethrough())exact=false;
   cursor+=a;
  }
  if(outline!=0){
   BufferedImage outlined=new BufferedImage(width,height,BufferedImage.TYPE_INT_ARGB);
   for(int y=0;y<height;y++)for(int x=0;x<width;x++)if((result.getRGB(x,y)>>>24)>0)
    for(int dy=-1;dy<=1;dy++)for(int dx=-1;dx<=1;dx++)put(outlined,x+dx,y+dy,opaque(outline));
   Graphics2D g=outlined.createGraphics();g.drawImage(result,0,0,null);g.dispose();result=outlined;
  }
  try{
   var bytes=new ByteArrayOutputStream();if(!ImageIO.write(result,"png",bytes))return null;
   Line l=new Line(text.toString(),bytes.toByteArray(),width,height,padding,exact,glow);lines.put(key,l);return l;
  }catch(IOException ex){return null;}
 }
 private static void put(BufferedImage image,int x,int y,int argb){if(x>=0&&y>=0&&x<image.getWidth()&&y<image.getHeight())image.setRGB(x,y,argb);}
 static String hash(byte[] bytes){try{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes)).substring(0,32);}catch(java.security.NoSuchAlgorithmException e){throw new AssertionError(e);}}
}

