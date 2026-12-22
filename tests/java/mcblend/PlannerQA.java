package mcblend;
import java.util.Properties;
public class PlannerQA{
 static void require(boolean v,String s){if(!v)throw new IllegalStateException(s);}
 static void expectFail(Runnable r,String reason){try{r.run();throw new IllegalStateException("Expected failure: "+reason);}catch(IllegalArgumentException ok){System.out.println("Expected: "+ok.getMessage());}}
 public static void main(String[] args){
  Properties old=new Properties();
  old.setProperty("lod_radius_chunks","128");old.setProperty("lod_detail_radius_chunks","4");old.setProperty("lod_tier1_radius_chunks","12");
  old.setProperty("lod_tier2_radius_chunks","36");old.setProperty("lod_max_detail_sections","2048");old.setProperty("lod_max_loaded_columns","10");
  old.setProperty("lod_min_y","0");old.setProperty("lod_max_y","64");
  var s=TerrainLodPlan.Settings.read(old);
  var p=TerrainLodPlan.create(0,0,16,-64,319,s,(x,z)->true);
  require(p.detailed().size()==1089&&p.lod().isEmpty()&&p.detailFallback()==0,"full radius16");
  require(p.sectionCount()==24&&p.minY()==-64&&p.maxY()==319,"full dimension height, ignore old crop");
  require(p.settings().maxDetailSections()==26136&&p.settings().maxLoadedColumns()==1089,"dynamic old budgets");
  require(p.detailed().size()*p.sectionCount()==26136,"full section count");
  System.out.println("radius16 full loaded: "+p.detailed().size()+" columns, "+p.sectionCount()+" sections/column, 26136 detailed sections, zero demotion");
  var clamp=TerrainLodPlan.create(0,0,1,-64,319,s,(x,z)->true);
  require(clamp.radius()==16&&clamp.detailed().size()==1089,"minimum total radius");
  var sparse=TerrainLodPlan.create(0,0,16,-64,319,s,(x,z)->x==0&&z==0);
  require(sparse.detailed().size()==1&&sparse.unavailableDetailedColumns()==1088&&sparse.loaded()==1,"missing chunks explicit");
  expectFail(()->TerrainLodPlan.create(0,0,16,-64,319,s,(x,z)->false),"no load");
  Properties large=new Properties();large.putAll(old);large.setProperty("lod_max_loaded_columns","66049");
  var huge=TerrainLodPlan.Settings.read(large);
  var outer=TerrainLodPlan.create(0,0,128,-64,319,huge,(x,z)->true);
  require(outer.detailed().size()==1089&&outer.lod().size()==66049-1089,"outer radius128");
  require(outer.columns().get(TerrainLodPlan.key(16,16)).tier()==0&&outer.columns().get(TerrainLodPlan.key(17,0)).tier()==1,"detail boundary");
  require(outer.columns().get(TerrainLodPlan.key(32,0)).tier()==1&&outer.columns().get(TerrainLodPlan.key(33,0)).tier()==2,"first lod boundary");
  require(outer.columns().get(TerrainLodPlan.key(64,0)).tier()==2&&outer.columns().get(TerrainLodPlan.key(65,0)).tier()==3,"second lod boundary");
  require(outer.columns().get(TerrainLodPlan.key(128,0)).tier()==3,"max radius");
  var detail20=TerrainLodPlan.create(0,0,32,-64,319,huge.withDetailRadius(20),(x,z)->true);
  require(detail20.cutoff(0)==20&&detail20.detailed().size()==1681&&detail20.detailFallback()==0,"larger explicit detail");
  var archive32=TerrainLodPlan.create(0,0,32,-64,319,huge.withDetailRadius(32),(x,z)->true);require(archive32.detailed().size()==4225&&archive32.lod().isEmpty(),"32 exact archive preserves all loaded columns");
  var wide64=TerrainLodPlan.create(0,0,64,-64,319,huge.withSelectedDetailRadius(32),(x,z)->true);
  require(wide64.detailed().size()==4225&&wide64.lod().size()==12416&&wide64.budgetOmitted()==0,"64 total / 32 exact / 12416 sampled");
  var chosen=TerrainLodPlan.create(0,0,64,-64,319,huge.withDetailRadius(64).withSelectedDetailRadius(32),(x,z)->true);
  require(chosen.cutoff(0)==32,"explicit UI slider overrides larger old config");
  expectFail(()->TerrainLodPlan.create(0,0,64,-64,319,huge.withDetailRadius(64),(x,z)->true),"section hard cap");
  expectFail(()->TerrainLodPlan.create(0,0,16,-4096,4095,huge,(x,z)->true),"tall dimension exceeds hard cap");
  var hugeSparse=TerrainLodPlan.create(0,0,128,-512,511,huge.withDetailRadius(64),(x,z)->x==0&&z==0);
  require(hugeSparse.detailed().size()==1&&hugeSparse.sectionCount()==64,"sparse tall allowed if actual loaded budget fits");
  expectFail(()->TerrainLodPlan.create(1_875_000,0,16,-64,319,huge,(x,z)->true),"world border");
  System.out.println("PASS: minimum 16, all loaded details, old budgets, full dimension height, 17/32/64/128 tiers, explicit larger detail, sparse missing, hard bounds.");
 }
}
