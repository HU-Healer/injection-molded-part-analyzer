$ErrorActionPreference='Stop'
$base="https://github.com/$env:GITHUB_REPOSITORY/releases/download/v0.3.26-preview"
$previous=Join-Path $env:RUNNER_TEMP 'ima-old.exe'
Invoke-WebRequest -Uri "$base/InjectionPartAnalyzer-0.3.26-preview-x64-Setup.exe" -OutFile $previous
if ((Get-FileHash -LiteralPath $previous).Hash -ne 'c6d10469c5c17e602e75dc20df1aaca9eb60d79880c8d035c7acd4a8632f565e') { throw 'Old installer digest differs' }
$new=Get-Item -LiteralPath 'dist\InjectionPartAnalyzer-0.3.27-preview-x64-Setup.exe'
if ((Get-FileHash -LiteralPath $new.FullName).Hash -ne $env:CANDIDATE_SHA) { throw 'Candidate digest mismatch' }
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Use only on a disposable GitHub hosted runner' }
$root = Join-Path $env:LOCALAPPDATA 'Programs\注塑零件分析工具'
if (Test-Path -LiteralPath $root) { throw 'Expected a clean machine' }
$program = '注塑零件分析工具.exe'
$reg = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\HU-Healer.InjectionPartAnalyzer.x64_is1'
Add-Type @'
using System;
using System.Text;
using System.Runtime.InteropServices;
[ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IShellLinkW {
  [PreserveSig] int GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder path, int count, IntPtr findData, uint flags);
}
public static class IMAPath {
  public static string ReadShortcut(string shortcut) {
    object link=Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("00021401-0000-0000-C000-000000000046")));
    try {
      ((System.Runtime.InteropServices.ComTypes.IPersistFile)link).Load(shortcut,0);
      StringBuilder buf=new StringBuilder(32768);
      int hr=((IShellLinkW)link).GetPath(buf,buf.Capacity,IntPtr.Zero,4);
      if (hr < 0) Marshal.ThrowExceptionForHR(hr);
      return buf.ToString();
    } finally { Marshal.FinalReleaseComObject(link); }
  }
  [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
  public static extern uint GetLongPathNameW(string path, StringBuilder buffer, uint size);
}
'@
function Resolve-LongPath([string]$path) {
  $expanded = [Environment]::ExpandEnvironmentVariables($path)
  if (!(Test-Path -LiteralPath $expanded -PathType Leaf)) { throw "Shortcut target does not exist: $expanded" }
  $buf = New-Object System.Text.StringBuilder 32768
  $n = [IMAPath]::GetLongPathNameW([IO.Path]::GetFullPath($expanded), $buf, [uint32]$buf.Capacity)
  if (!$n -or $n -ge $buf.Capacity) { throw "Could not normalize path: $expanded" }
  return $buf.ToString()
}
function Install-Release($file, $label, $dirArg) {
  $log = Join-Path $env:RUNNER_TEMP "ima-$label.log"
  $args = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /TASKS=desktopicon /LOG=`"$log`" $dirArg"
  $proc = Start-Process -FilePath $file -ArgumentList $args -Wait -PassThru
  Write-Output "Installer $label exit=$($proc.ExitCode)"
  if ($proc.ExitCode -ne 0) { Get-Content $log -Tail 60; throw "Installer $label failed" }
  Select-String -LiteralPath $log -Pattern 'compression|compact.exe|XPRESS4K' | Select-Object -Last 10 | ForEach-Object { Write-Output $_.Line }
}
function Verify-Install($ver) {
  foreach ($relative in @($program,"workbench\$program")) {
    $exe = Get-Item -LiteralPath (Join-Path $root $relative)
    if ($exe.VersionInfo.FileVersionRaw -ne [version]("$ver.0") -or $exe.VersionInfo.ProductVersionRaw -ne [version]("$ver.0")) { throw "Version mismatch in $relative" }
  }
  $info = Get-ItemProperty $reg
  if ($info.InstallLocation.TrimEnd('\') -ne $root.TrimEnd('\')) { throw "Installer did not retain target path" }
  $shortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) '注塑零件分析工具.lnk'
  if (!(Test-Path -LiteralPath $shortcut)) { throw 'Missing desktop shortcut' }
  $target = [IMAPath]::ReadShortcut($shortcut)
  $expectedPath = Join-Path $root $program
  Write-Output "Desktop shortcut Unicode IShellLinkW target: [$target], expected: [$expectedPath]"
  if ((Resolve-LongPath $target) -ne (Resolve-LongPath $expectedPath)) { throw 'Wrong desktop shortcut target' }
  $menu = Join-Path ([Environment]::GetFolderPath('Programs')) '注塑零件分析工具.lnk'
  if (!(Test-Path -LiteralPath $menu)) { throw 'Missing start-menu shortcut' }
  $menuTarget = [IMAPath]::ReadShortcut($menu)
  Write-Output "Start menu shortcut Unicode IShellLinkW target: [$menuTarget]"
  if ((Resolve-LongPath $menuTarget) -ne (Resolve-LongPath $expectedPath)) { throw 'Wrong start-menu shortcut target' }
  $record = Get-Content -LiteralPath (Join-Path $root 'build.json') -Raw | ConvertFrom-Json
  if ($record.source_dirty -or $record.version -ne "$ver-preview") { throw 'Invalid build metadata' }
  if ($ver -eq '0.3.26' -and $record.source_commit -ne '8639f0f8c0f4a3932e776ffff8a6b5b840dd4450') { throw 'Unexpected baseline build commit' }
  Write-Output "PASS $ver : both EXEs, registry, desktop and Start menu links; build commit $($record.source_commit)"
}
$dir = "/DIR=`"$root`""
Install-Release $previous 'old' $dir
Verify-Install '0.3.26'
$env:IMA_LINK=Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) '注塑零件分析工具.lnk'
function Check-Hashes {
    $inventory = Join-Path $root 'licenses\BINARIES.sha256'
    $all=Get-Content -LiteralPath $inventory -Encoding utf8
    Write-Host "Entries $($all.Count)"
    $index=@{}
    foreach($l in $all) {
        $h,$n=$l -split '  ',2
        $key=$n.Replace('/','\')
        $index[$key]=$h
        $path=Join-Path $root $key
        if(!(Test-Path -LiteralPath $path -PathType Leaf)) { Write-Host "MISSING $key";continue }
        $computed=(Get-FileHash -LiteralPath $path).Hash
        if ($h -ne $computed) {
            Write-Host "UNEQUAL $key $h $computed"
            Select-String -SimpleMatch -Path (Join-Path $env:RUNNER_TEMP 'ima-upgrade.log') -Pattern $key -Context 0,7 -ErrorAction SilentlyContinue | Select-Object -First 1 | ForEach-Object { $_.Context.PostContext }
        }
    }
    Get-ChildItem -LiteralPath (Join-Path $root 'workbench') -Recurse -File | Where-Object { $_.Extension -in '.pyd','.dll','.exe' } | ForEach-Object {
        $rel=$_.FullName.Substring($root.Length+1)
        if(!$index.ContainsKey($rel)){ Write-Host "EXTRA $rel" }
    }
}
Check-Hashes
Install-Release $new.FullName 'upgrade' ''
Verify-Install '0.3.27'
$build=Get-Content -LiteralPath (Join-Path $root 'build.json') -Raw -Encoding utf8|ConvertFrom-Json
if ($build.source_commit -ne $env:EXPECTED_SOURCE) { throw 'Unexpected build SHA' }
$shortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) '注塑零件分析工具.lnk'
"IMA_LINK=$shortcut" >> $env:GITHUB_ENV
$files = @(Get-ChildItem -LiteralPath $root -File -Recurse)
Write-Host "Installed files $($files.Count) logical $(($files|Measure-Object -Property Length -Sum).Sum)"
$volume=Get-Volume -DriveLetter ([IO.Path]::GetPathRoot($root)[0])
$cluster=[long]$volume.AllocationUnitSize
Add-Type @'
using System.Runtime.InteropServices;
public static class FileStorage {
  [DllImport("kernel32.dll", CharSet=CharSet.Unicode,SetLastError=true)]
  public static extern uint GetCompressedFileSizeW(string name, out uint high);
}
'@
$total=0L
$small=0
foreach ($f in $files) {
  [uint32]$high=0
  $low=[FileStorage]::GetCompressedFileSizeW($f.FullName,[ref]$high)
  if ($low -eq [uint32]::MaxValue) { throw 'Could not read file allocation' }
  $bytes=([long]$high -shl 32) + $low
  $total += [long][Math]::Ceiling($bytes/$cluster) * $cluster
  if ($bytes -lt $f.Length) { $small++ }
}
Write-Host "Checked footprint bytes=$total smaller=$small cluster=$cluster filesystem=$($volume.FileSystem)"
Check-Hashes
Get-Content (Join-Path $root 'licenses\BINARIES.sha256') -TotalCount 2
& python scripts/verify_distribution.py $root
if ($LASTEXITCODE) { throw 'Installed inventory mismatch' }
& compact.exe /S:"$root" /Q | Select-Object -Last 4
