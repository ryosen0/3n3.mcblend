package mcblend;

import io.netty.buffer.Unpooled;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.network.FriendlyByteBuf;
import net.minecraft.world.level.levelgen.Heightmap;

/** Compact, deterministic serialized palette/biome + heightmap fingerprints.
 * A one-column halo covers neighbouring block/fluid/biome inputs to vanilla geometry.
 * Different network palette layouts can cause conservative false positives; deterministic vanilla input equality is the scope.
 */
final class TerrainFingerprint {
    static final int MAX_FRAME_ZERO_DETAIL = 256;
    static final int MAX_FRAME_ZERO_LOD = 64;
    static final long FRAME_ZERO_BUDGET_NANOS = 3_000_000_000L;
    static final byte[] MISSING = new byte[0];

    private TerrainFingerprint() {}

    static List<Long> withHalo(TerrainLodPlan.Plan plan){
        Set<Long> keys=new HashSet<>();
        for(var c:plan.columns().values()){
            for(int dz=-1;dz<=1;dz++)for(int dx=-1;dx<=1;dx++)
                keys.add(TerrainLodPlan.key(c.cx()+dx,c.cz()+dz));
        }
        List<Long> ordered=new ArrayList<>(keys);
        ordered.sort(Long::compare);
        return List.copyOf(ordered);
    }

    static int x(long key){return (int)(key>>32);}
    static int z(long key){return (int)key;}

    static void markAffected(Set<Long> affected,long changed){
        int x=x(changed),z=z(changed);
        for(int dz=-1;dz<=1;dz++)for(int dx=-1;dx<=1;dx++)
            affected.add(TerrainLodPlan.key(x+dx,z+dz));
    }

    static boolean same(byte[] a,byte[] b){return Arrays.equals(a,b);}

    private static void integer(MessageDigest digest,int v){
        digest.update((byte)(v>>>24));digest.update((byte)(v>>>16));
        digest.update((byte)(v>>>8));digest.update((byte)v);
    }
    private static void longValue(MessageDigest digest,long v){
        integer(digest,(int)(v>>>32));integer(digest,(int)v);
    }

    static byte[] column(ClientLevel level,long key){
        var chunk=level.getChunkSource().getChunkNow(x(key),z(key));
        if(chunk==null)return MISSING;
        MessageDigest digest;
        try{digest=MessageDigest.getInstance("SHA-256");}
        catch(NoSuchAlgorithmException unavailable){throw new IllegalStateException(unavailable);}
        FriendlyByteBuf buf=new FriendlyByteBuf(Unpooled.buffer(8192));
        try{
            int count=level.getSectionsCount();
            integer(digest,count);
            for(int index=0;index<count;index++){
                buf.clear();
                chunk.getSection(index).write(buf);
                int bytes=buf.writerIndex();
                integer(digest,bytes);
                digest.update(buf.nioBuffer(0,bytes));
            }
            // LOD extraction uses MOTION_BLOCKING heightmap; include the actual values.
            chunk.getHeight(Heightmap.Types.MOTION_BLOCKING,0,0);
            boolean found=false;
            for(var h:chunk.getHeightmaps()){
                if(h.getKey()!=Heightmap.Types.MOTION_BLOCKING)continue;
                found=true;
                long[] raw=h.getValue().getRawData();
                integer(digest,raw.length);
                for(long value:raw)longValue(digest,value);
                break;
            }
            if(!found)integer(digest,-1);
            return digest.digest();
        }finally{buf.release();}
    }
}
