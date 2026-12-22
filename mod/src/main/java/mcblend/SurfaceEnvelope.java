package mcblend;

/** A conservative vertical capture envelope; never decimates geometry inside it. */
final class SurfaceEnvelope {
    static final int BELOW_SURFACE_BLOCKS=32;
    record Profile(int lowestSurface, boolean conservativeFullHeight) {}
    @FunctionalInterface interface Profiles { Profile get(int cx,int cz); }
    private SurfaceEnvelope() {}

    static int floorSection(int cx,int cz,int minY,int maxY,Profiles profiles) {
        if(maxY<minY)throw new IllegalArgumentException("Invalid dimension height");
        int lowest=maxY;
        // Neighbor minima preserve exposed cliff walls across chunk boundaries. If
        // a neighbor is not present, or has liquid at its top, do not cut depth.
        for(int z=cz-1;z<=cz+1;z++)for(int x=cx-1;x<=cx+1;x++){
            Profile p=profiles.get(x,z);
            if(p==null||p.conservativeFullHeight()||p.lowestSurface()<minY||p.lowestSurface()>maxY+1L)return minY>>4;
            lowest=Math.min(lowest,p.lowestSurface());
        }
        return (int)(Math.max((long)minY,(long)lowest-BELOW_SURFACE_BLOCKS)>>4);
    }

    static boolean omitted(int floorSection,int sy){return sy<floorSection;}
}
