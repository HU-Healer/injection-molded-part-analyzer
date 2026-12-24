param([Parameter(Mandatory)][string]$Package)
$ErrorActionPreference='Stop'
$compiler=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$icon=Join-Path $PSScriptRoot '..\src\ima\resources\icons\app.ico'
$entry=Join-Path $Package '注塑零件分析工具.exe'
$core = Get-Item -LiteralPath (Join-Path $Package 'workbench\注塑零件分析工具.exe')
$version = $core.VersionInfo.FileVersion
if ($version -notmatch '^\d+\.\d+\.\d+\.0$' -or $version -eq '0.0.0.0') { throw '工作台缺少有效的文件版本' }
# Generate the assembly attributes outside the package from the compiled workbench.
$buildDir = New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot '..\build')
$attributes = Join-Path $buildDir.FullName 'LauncherVersion.g.cs'
@"
[assembly: System.Reflection.AssemblyVersion("$version")]
[assembly: System.Reflection.AssemblyFileVersion("$version")]
"@ | Set-Content -LiteralPath $attributes -Encoding ascii
$manifest=Join-Path $PSScriptRoot 'FileWindow.manifest'
& $compiler /nologo /target:winexe /platform:x64 /optimize+ /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "/win32manifest:$manifest" "/win32icon:$icon" "/out:$entry" $attributes (Join-Path $PSScriptRoot 'FileWindow.cs')
if ($LASTEXITCODE) { throw '编译文件首页失败' }
