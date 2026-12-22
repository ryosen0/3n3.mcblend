package mcblend;
import net.minecraft.client.Minecraft;
import com.moulberry.flashback.Flashback;
import com.moulberry.flashback.editor.ui.windows.StartExportWindow;
import com.moulberry.flashback.exporting.ExportJob;
import imgui.moulberry90.ImGui;
import net.fabricmc.loader.api.FabricLoader;
public class OneButtonMockQA{
 static final Minecraft mc=Minecraft.getInstance();
 static void tick(int n){for(int i=0;i<n;i++)FlashbackBlenderExport.tick(mc);}
 static void require(boolean value,String what){if(!value)throw new IllegalStateException(what);}
 static void click(){ImGui.click="Export to Blender##mcblend";FlashbackBlenderExport.renderExportControls();}
 static void prepare(){click();Flashback.replay.settle();tick(35);ShotExport.armed=true;tick(1);require(Flashback.EXPORT_JOB!=null,"native job scheduled");}
 public static void main(String[] args){
  ImGui.click="Export to Blender...";FlashbackBlenderExport.renderMenu();require(StartExportWindow.opened,"native window opened");
  var exportConfig=Flashback.getConfig().internalExport;
  exportConfig.container=com.moulberry.flashback.configuration.FlashbackConfigV1.Container.PNG_SEQUENCE;
  click();tick(40);
  require(ShotExport.starts==0 && Flashback.EXPORT_JOB==null && StartExportWindow.path==null && mc.player.lastMessage.contains("cannot initialize PNG Sequence"),"PNG sequence rejects explicitly before native settings/capture");
  require(exportConfig.container==com.moulberry.flashback.configuration.FlashbackConfigV1.Container.PNG_SEQUENCE,"PNG choice is not silently changed");
  exportConfig.container=com.moulberry.flashback.configuration.FlashbackConfigV1.Container.MP4;
  ImGui.radius=16;click();require(Flashback.getConfig().internalExport.defaultExportPath.equals("original"),"native config restored");
  require(StartExportWindow.seenBitrate==20_000_000,"native bitrate used");require(StartExportWindow.path.endsWith("reference.mp4"),"unique reference");
  tick(40); require(ShotExport.starts==0,"pending seek blocks terrain");
  Flashback.replay.advanceTargetWithoutApplying();tick(40);require(ShotExport.starts==0,"target without applied tick blocks terrain");
  Flashback.replay.settle();tick(34);require(ShotExport.starts==0,"stable window required");tick(1);require(ShotExport.starts==1,"terrain begins after exact stable tick");
  click();tick(5);require(ShotExport.starts==1 && Flashback.EXPORT_JOB==null,"duplicate click, terrain must be ready");
  ShotExport.armed=true;tick(1);ExportJob job=Flashback.EXPORT_JOB;require(job!=null && job.settings.startTick()==12 && job.settings.endTick()==212 && job.settings.framerate()==60,"native selected job retained");
  FlashbackBlenderExport.onNativeJobStarting(job);job.running=true;tick(3);require(ShotExport.finishes==0,"running job not finalized");job.running=false;Flashback.EXPORT_JOB=null;tick(1);require(ShotExport.finishes==1 && mc.keyboardHandler.value.endsWith("manifest.json"),"manifest finalized and copied");
  prepare();job=Flashback.EXPORT_JOB;FlashbackBlenderExport.onNativeJobStarting(job);ShotExport.complete=false;job.running=false;Flashback.EXPORT_JOB=null;tick(1);require(ShotExport.finishes==1 && ShotExport.cancels==1,"incomplete native export cancelled, no false success");ShotExport.complete=true;
  click();Flashback.replay.settle();tick(35);require(ShotExport.starts==3,"third prep");ImGui.click="Cancel preparation";FlashbackBlenderExport.renderMenu();require(ShotExport.cancels==2,"preparation cancel released owned session");
  click();Flashback.replay.settle();tick(35);ExportJob other=new ExportJob(new com.moulberry.flashback.exporting.ExportSettings(0,2,1920,1080,60));Flashback.EXPORT_JOB=other;FlashbackBlenderExport.onNativeJobStarting(other);require(ShotExport.cancels==3 && Flashback.EXPORT_JOB==other,"normal export not intercepted");Flashback.EXPORT_JOB=null;
  StartExportWindow.bounds(-1,-1);click();tick(40);require(ShotExport.starts==4,"unset bounds do not silently export");StartExportWindow.bounds(12,212);
  prepare();job=Flashback.EXPORT_JOB;FlashbackBlenderExport.onNativeJobStarting(job);ShotExport.validBaseline=false;mc.keyboardHandler.value="untouched";job.running=false;Flashback.EXPORT_JOB=null;tick(1);require(ShotExport.finishes==2 && mc.keyboardHandler.value.equals("untouched"),"incomplete terrain not copied");
  click();Flashback.replay.settle();tick(35);require(ShotExport.starts==6,"terrain prep starts");Flashback.replay.goToReplayTick(55);tick(1);require(!ShotExport.active() && Flashback.EXPORT_JOB==null && mc.keyboardHandler.value.equals("untouched"),"movement during terrain aborted with no job/clipboard");
  ShotExport.validBaseline=true;
  prepare();job=Flashback.EXPORT_JOB;require(ShotExport.selectedSurface,"Surface is the default");FlashbackBlenderExport.onNativeJobStarting(job);
  WorldBridgeExport.warning="Camera entered underground";
  require(!FlashbackBlenderExport.abortOwnedTerrainFrame(other),"unrelated job cannot be stopped");
  require(FlashbackBlenderExport.abortOwnedTerrainFrame(job),"owned surface frame requests native stop");
  job.running=false;Flashback.EXPORT_JOB=null;tick(1);require(!ShotExport.active()&&ShotExport.finishes==2&&mc.keyboardHandler.value.equals("untouched"),"surface failure never publishes clipboard");
  ImGui.click="Vertical capture: Surface (switch to Full/caves)##mcblend";FlashbackBlenderExport.renderExportControls();
  prepare();job=Flashback.EXPORT_JOB;require(!ShotExport.selectedSurface,"Full/caves toggle carried into capture");FlashbackBlenderExport.onNativeJobStarting(job);
  WorldBridgeExport.warning=null;require(!FlashbackBlenderExport.abortOwnedTerrainFrame(job),"Full/caves completes with valid exact source");
  job.running=false;Flashback.EXPORT_JOB=null;tick(1);require(ShotExport.finishes==3,"Full mode completes normally");
  FabricLoader.version="0.39.9";click();tick(40);require(ShotExport.starts==8 && !FlashbackBlenderExport.supported(),"version guard");
  System.out.println("PASS: mock exact seek, terrain ready, duplicate guard, native settings, finalization clipboard, cancellation, native export isolation, version guard");
 }
}