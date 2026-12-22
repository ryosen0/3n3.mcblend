package net.minecraft.client.multiplayer; import java.util.*;import net.minecraft.network.FriendlyByteBuf;import net.minecraft.world.level.levelgen.Heightmap;
public class ClientLevel{
 public final Chunk chunk=new Chunk();public boolean loaded=true;
 public ChunkSource getChunkSource(){return new ChunkSource();}
 public int getSectionsCount(){return 24;}
 public class ChunkSource{public Chunk getChunkNow(int x,int z){return loaded?chunk:null;}}
 public static class Chunk{public int palette;public int biome;public long height;
 public Section getSection(int i){return new Section(palette,biome);}
 public int getHeight(Heightmap.Types t,int x,int z){return (int)height;}
 public Collection<Map.Entry<Heightmap.Types,Heightmap>> getHeightmaps(){return List.of(Map.entry(Heightmap.Types.MOTION_BLOCKING,new Heightmap(height)));}
 }
 public record Section(int palette,int biome){public void write(FriendlyByteBuf buf){buf.put(palette);buf.put(biome);}}
}