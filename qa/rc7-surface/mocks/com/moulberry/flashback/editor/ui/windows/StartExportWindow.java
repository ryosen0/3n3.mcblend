package com.moulberry.flashback.editor.ui.windows;
import com.moulberry.flashback.configuration.FlashbackConfigV1;
import com.moulberry.flashback.exporting.ExportSettings;
import imgui.moulberry90.type.ImString;
public class StartExportWindow { private static boolean close; private static int[] startEndTick={12,212}; public static void bounds(int a,int b){startEndTick=new int[]{a,b};start=a;end=b;} private static ImString bitrate=new ImString();
public static boolean opened; public static int start=12,end=212; public static int seenBitrate; public static String path;
public static void open(){opened=true;}
private static int stringToBitrate(String s){return 20_000_000;}
private static ExportSettings lambda$createExportSettings$2(FlashbackConfigV1 cfg,String name,int bw,String p){cfg.internalExport.defaultExportPath="changed"; seenBitrate=bw;path=p; return new ExportSettings(start,end,1920,1080,60);}
}