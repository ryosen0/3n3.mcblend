package net.fabricmc.loader.api;
import java.util.Optional;
public class FabricLoader {
 public static String version="0.39.10";
 public static FabricLoader getInstance(){return new FabricLoader();}
 public Optional<Mod> getModContainer(String n){return Optional.of(new Mod());}
 public static class Mod{public Meta getMetadata(){return new Meta();}}
 public static class Meta{public Version getVersion(){return new Version();}}
 public static class Version{public String getFriendlyString(){return version;}}
}