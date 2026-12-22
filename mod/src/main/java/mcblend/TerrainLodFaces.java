package mcblend;

/** Outward CCW faces in Minecraft (+x east, +y up, +z south); no skirts at unknown boundaries. */
final class TerrainLodFaces {
    static float[] top(int x,int z,int step,float h) {
        return new float[]{x,h,z+step, x+step,h,z+step, x+step,h,z, x,h,z};
    }

    /** side indexes match Minecraft Direction ordinal. x,z are the lower corner of the edge. */
    static float[] side(int side,int x,int z,int span,float lo,float hi) {
        return switch(side) {
            case 2 -> new float[]{x,lo,z, x,hi,z, x+span,hi,z, x+span,lo,z}; // north -z
            case 3 -> new float[]{x,lo,z, x+span,lo,z, x+span,hi,z, x,hi,z}; // south +z
            case 4 -> new float[]{x,lo,z, x,lo,z+span, x,hi,z+span, x,hi,z}; // west -x
            case 5 -> new float[]{x,lo,z, x,hi,z, x,hi,z+span, x,lo,z+span}; // east +x
            default -> throw new IllegalArgumentException("Invalid LOD edge " + side);
        };
    }

    /** Split each riser at section boundaries so WBC vertices remain local to the section. */
    static void split(float lo,float hi, Slice writer) {
        for (float y=lo;y<hi;) {
            int section = Math.floorDiv((int)Math.floor(y),16);
            float next = Math.min(hi,(section+1)*16);
            writer.emit(section,y,next);
            y=next;
        }
    }

    @FunctionalInterface interface Slice { void emit(int section,float lo,float hi); }
}

