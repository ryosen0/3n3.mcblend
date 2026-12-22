[CmdletBinding()]
param([string]$ModsDirectory,[string]$BlenderExe,[switch]$DryRun)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.Windows.Forms
$jar=Join-Path $PSScriptRoot 'mcblend-0.8.7.jar'
$addon=Join-Path $PSScriptRoot 'worldbridge_importer-1.11.3.zip'
if(!(Test-Path -LiteralPath $jar -PathType Leaf) -or !(Test-Path -LiteralPath $addon -PathType Leaf)){throw 'Extract the entire MCBlend archive into a separate folder first.'}
function Get-FabricMeta([string]$File){
 $z=$null;$reader=$null
 try{$z=[IO.Compression.ZipFile]::OpenRead($File);$e=$z.GetEntry('fabric.mod.json');if(!$e -or $e.Length -gt 1048576){return $null};$reader=[IO.StreamReader]::new($e.Open());return ($reader.ReadToEnd()|ConvertFrom-Json)}
 catch{return $null}
 finally{if($reader){$reader.Dispose()};if($z){$z.Dispose()}}
}
$meta=Get-FabricMeta $jar
if($meta.id -ne 'mcblend' -or $meta.version -ne '0.8.7'){throw 'The mod JAR version check failed.'}
$zip=[IO.Compression.ZipFile]::OpenRead($addon)
try {
 $entry=$zip.GetEntry('worldbridge_importer/__init__.py')
 if(!$entry -or $entry.Length -gt 1048576){throw 'Missing Blender add-on metadata.'}
 $reader=[IO.StreamReader]::new($entry.Open())
 try {$header=$reader.ReadToEnd()} finally {$reader.Dispose()}
 if($header -notmatch '"version"\s*:\s*\(1,\s*11,\s*3\)'){throw 'Expected Blender add-on 1.11.3.'}
} finally {$zip.Dispose()}
Write-Host 'Requires Minecraft 1.21.11 and Fabric Loader 0.20.1 or later. Confirm the loader version in your launcher.'
if(!$ModsDirectory){
 $d=[Windows.Forms.FolderBrowserDialog]::new();$d.Description='Select the mods folder of a Minecraft 1.21.11 + Fabric + Flashback profile.'
 $default=Join-Path $env:APPDATA '.minecraft\mods';if(Test-Path -LiteralPath $default){$d.SelectedPath=$default}
 if($d.ShowDialog() -ne [Windows.Forms.DialogResult]::OK){exit 0};$ModsDirectory=$d.SelectedPath
}
$mods=(Resolve-Path -LiteralPath $ModsDirectory).Path
if((Split-Path $mods -Leaf) -ne 'mods'){
 $c=Join-Path $mods 'mods';if(Test-Path -LiteralPath $c -PathType Container){$mods=(Resolve-Path -LiteralPath $c).Path}else{throw 'Select an existing mods folder.'}
}
$entries=@(Get-ChildItem -LiteralPath $mods -File -Filter '*.jar'|ForEach-Object{[PSCustomObject]@{File=$_.FullName;Meta=(Get-FabricMeta $_.FullName)}})
$flashback=@($entries|Where-Object{$_.Meta.id -eq 'flashback' -and $_.Meta.version -match '^0\.39\.10(?:[-+].*)?$'})
$fabric=@($entries|Where-Object{$_.Meta.id -eq 'fabric-api'})
if(!$flashback.Count -or !$fabric.Count){throw 'The selected folder does not contain Fabric API or Flashback 0.39.10. Install them for Minecraft 1.21.11 first.'}
$existing=@($entries|Where-Object{$_.Meta.id -eq 'mcblend'})
if(!$BlenderExe){
 $candidates=@();$command=Get-Command blender.exe -ErrorAction SilentlyContinue;if($command){$candidates+=$command.Source}
 $steam=(Get-ItemProperty 'HKCU:\Software\Valve\Steam' -ErrorAction SilentlyContinue).SteamPath
 if($steam){
  $candidates+=(Join-Path $steam 'steamapps\common\Blender\blender.exe')
  $vdf=Join-Path $steam 'steamapps\libraryfolders.vdf'
  if(Test-Path -LiteralPath $vdf){foreach($match in [regex]::Matches([IO.File]::ReadAllText($vdf),'"path"\s+"([^"]+)"')){$candidates+=(Join-Path ($match.Groups[1].Value.Replace('\\','\')) 'steamapps\common\Blender\blender.exe')}}
 }
 $candidates+=@('D:\Program Files\Steam\steamapps\common\Blender\blender.exe','C:\Program Files\Steam\steamapps\common\Blender\blender.exe')
 $BlenderExe=$candidates|Where-Object{$_ -and (Test-Path -LiteralPath $_ -PathType Leaf)}|Select-Object -First 1
 if(!$BlenderExe){$pick=[Windows.Forms.OpenFileDialog]::new();$pick.Title='Select blender.exe';$pick.Filter='Blender|blender.exe';if($pick.ShowDialog() -ne [Windows.Forms.DialogResult]::OK){exit 0};$BlenderExe=$pick.FileName}
}
$BlenderExe=(Resolve-Path -LiteralPath $BlenderExe).Path
$version=(& $BlenderExe --version 2>&1|Select-Object -First 1)
if($version -notmatch 'Blender (\d+)\.(\d+)'){throw 'Unable to determine the Blender version.'}
if([int]$Matches[1] -lt 4 -or ([int]$Matches[1] -eq 4 -and [int]$Matches[2] -lt 5)){throw 'Blender 4.5 or later is required. The tested version is Blender 5.3.1.'}
Write-Host "Minecraft mods: $mods";Write-Host "Flashback: $($flashback[0].Meta.version)";Write-Host "Blender: $version ($BlenderExe)";Write-Host "Old MCBlend JARs: $($existing.Count)"
if($DryRun){Write-Host 'DRY RUN: no files were changed.';exit 0}
if(Get-Process -Name blender -ErrorAction SilentlyContinue){throw 'Close all Blender windows before installing so preferences are not overwritten.'}
if([Windows.Forms.MessageBox]::Show("Install MCBlend in the selected profile only? $mods  Blender: $version. Existing MCBlend JARs will be moved to a backup folder. Close Minecraft before continuing.","MCBlend Installation",[Windows.Forms.MessageBoxButtons]::OKCancel,[Windows.Forms.MessageBoxIcon]::Question) -ne [Windows.Forms.DialogResult]::OK){exit 0}
$backup=Join-Path (Split-Path $mods -Parent) ('mcblend-backup-'+(Get-Date -Format 'yyyyMMdd-HHmmssfff'))
New-Item -ItemType Directory -Path $backup|Out-Null
$target=Join-Path $mods (Split-Path $jar -Leaf);$moved=@();$installed=$false
try{
 foreach($entry in $existing){$dest=Join-Path $backup (Split-Path $entry.File -Leaf);Move-Item -LiteralPath $entry.File -Destination $dest;$moved+=[PSCustomObject]@{From=$entry.File;To=$dest}}
 if(Test-Path -LiteralPath $target){throw 'A JAR with the same name but an unknown mod ID exists. It will not be overwritten.'}
 Copy-Item -LiteralPath $jar -Destination $target;$installed=$true
 $py=Join-Path $PSScriptRoot 'install_addon.py'
 if(!(Test-Path -LiteralPath $py -PathType Leaf)){throw 'install_addon.py was not found.'}
 $savedErrorAction=$ErrorActionPreference
 try {
  # Windows PowerShell native stderr can become ErrorRecord objects; retain traceback instead of stopping before exit status is captured.
  $ErrorActionPreference='Continue'
  $log=@(& $BlenderExe -b --python-exit-code 1 --python $py -- $addon $backup 2>&1 | ForEach-Object { $_.ToString() })
  $blenderExit=$LASTEXITCODE
 } finally { $ErrorActionPreference=$savedErrorAction }
 $log|ForEach-Object { Write-Host $_ }
 if($blenderExit -ne 0 -or !($log -match 'MCBLEND_INSTALL_OK')){
  $details=($log | Select-Object -Last 12) -join "`n"
  throw "The Blender add-on installation could not be verified (exit $blenderExit). `n$details"
 }
 Write-Host 'Done. Launch the selected Minecraft profile and Blender.'
 if($existing.Count){Write-Host "Backup: $backup"}
}catch{
 if($installed -and (Test-Path -LiteralPath $target)){Remove-Item -LiteralPath $target}
 foreach($row in $moved){if(Test-Path -LiteralPath $row.To){Move-Item -LiteralPath $row.To -Destination $row.From}}
 throw
}
