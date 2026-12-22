package mcblend;
import com.moulberry.flashback.Flashback;
import com.moulberry.flashback.playback.ReplayServer;
import com.moulberry.flashback.exporting.ExportJob;
import com.moulberry.flashback.exporting.ExportSettings;
public class FlashbackHook{
 public static Object getReplayServer(){return Flashback.replay;}
 public static Object currentExportJob(){return Flashback.EXPORT_JOB;}
 public static Object call(String name){return Flashback.getConfig();}
 public static int exportInt(Object o,String n) throws ReflectiveOperationException{return ((Number)o.getClass().getMethod(n).invoke(o)).intValue();}
 public static double exportDouble(Object o,String n) throws ReflectiveOperationException{return ((Number)o.getClass().getMethod(n).invoke(o)).doubleValue();}
 public static int totalReplayTicks(Object o){return ((ReplayServer)o).getTotalReplayTicks();}
 public static int replayTick(Object o){return ((ReplayServer)o).getReplayTick();}
 public static void setReplayPaused(Object o,boolean p){((ReplayServer)o).replayPaused=p;}
 public static void seekReplay(Object o,int tick){((ReplayServer)o).goToReplayTick(tick);}
 public static void setExportJob(Object o){Flashback.EXPORT_JOB=(ExportJob)o;}
 public static int exportExpectedFrames(Object o){return 600;}
 public static boolean isRunning(Object o){return ((ExportJob)o).running;}
}