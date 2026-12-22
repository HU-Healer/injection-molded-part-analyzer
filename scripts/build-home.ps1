param([Parameter(Mandatory)][string]$Package)
$ErrorActionPreference='Stop'
$compiler=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$icon=Join-Path $PSScriptRoot '..\src\ima\resources\icons\app.ico'
$entry=Join-Path $Package '注塑零件分析工具.exe'
if (!(Test-Path (Join-Path $Package 'workbench\注塑零件分析工具.exe'))) { throw '缺少工作台' }
$manifest=Join-Path $PSScriptRoot 'FileWindow.manifest'
& $compiler /nologo /target:winexe /platform:x64 /optimize+ /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "/win32manifest:$manifest" "/win32icon:$icon" "/out:$entry" (Join-Path $PSScriptRoot 'FileWindow.cs')
if ($LASTEXITCODE) { throw '编译文件首页失败' }
