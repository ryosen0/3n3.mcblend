package net.minecraft.client;
import java.io.File;
import net.minecraft.network.chat.Component;
public class Minecraft {
 public static final Minecraft mc=new Minecraft();
 public Level level=new Level(); public GameRenderer gameRenderer=new GameRenderer();
 public Player player=new Player();
 public java.io.File gameDirectory=new File(System.getProperty("qa.root"));
 public Keyboard keyboardHandler=new Keyboard();
 public static Minecraft getInstance(){return mc;}
 public static class Level{public ChunkSource getChunkSource(){return new ChunkSource();}} public static class ChunkSource{public Object getChunkNow(int x,int z){return new Object();}} public static class GameRenderer{public Camera getMainCamera(){return new Camera();}} public static class Camera{public net.minecraft.world.phys.Vec3 position(){return new net.minecraft.world.phys.Vec3(0,0,0);}}
 public static class Player{public String lastMessage;public void displayClientMessage(Component c,boolean b){lastMessage=c.text();}}
 public static class Keyboard{public String value; public void setClipboard(String s){value=s;}}
}