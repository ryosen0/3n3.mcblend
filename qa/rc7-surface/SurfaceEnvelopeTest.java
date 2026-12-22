package mcblend;
public class SurfaceEnvelopeTest {
  static void eq(int value,int expected,String detail){if(value!=expected)throw new AssertionError(detail+": "+value+" != "+expected);}
  public static void main(String[] args){
    int lo=-64,hi=319;
    eq(SurfaceEnvelope.floorSection(0,0,lo,hi,(x,z)->new SurfaceEnvelope.Profile(64,false)),2,"flat at y64; retain 32 below");
    eq(SurfaceEnvelope.floorSection(5,-9,lo,hi,(x,z)->new SurfaceEnvelope.Profile(x==4&&z==-10?4:180,false)),-2,"ravine neighbor lower floor");
    eq(SurfaceEnvelope.floorSection(0,0,lo,hi,(x,z)->x==1&&z==1?null:new SurfaceEnvelope.Profile(200,false)),-4,"missing neighbor retains all height");
    eq(SurfaceEnvelope.floorSection(0,0,lo,hi,(x,z)->new SurfaceEnvelope.Profile(64,x==0&&z==1)),-4,"water/lava neighbor retains all height");
    eq(SurfaceEnvelope.floorSection(-17,20,lo,hi,(x,z)->new SurfaceEnvelope.Profile(-61,false)),-4,"superflat low terrain retains all");
    eq(SurfaceEnvelope.floorSection(0,0,lo,hi,(x,z)->new SurfaceEnvelope.Profile(320,false)),17,"highest build limit remains in retained scope");
    eq(SurfaceEnvelope.floorSection(0,0,lo,hi,(x,z)->new SurfaceEnvelope.Profile(-66,false)),-4,"invalid sample conservatively full");
    if(!SurfaceEnvelope.omitted(2,1)||SurfaceEnvelope.omitted(2,2)||SurfaceEnvelope.omitted(2,19))throw new AssertionError("boundary section test");
    int [] count={0};SurfaceEnvelope.floorSection(0,0,lo,hi,(x,z)->{count[0]++;return new SurfaceEnvelope.Profile(64,false);});eq(count[0],9,"all 3x3 profiles inspected");
    System.out.println("SurfaceEnvelope tests PASS (9 cases)");
  }
}
