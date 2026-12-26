param([string]$Package = 'dist\InjectionPartAnalyzer-0.3.36-preview')
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $Package).Path
foreach ($name in @('注塑零件分析工具.exe','workbench\注塑零件分析工具.exe','使用说明.md','第三方许可说明.md','licenses\BINARIES.sha256','licenses\DEPENDENCIES.txt','licenses\Python-LICENSE.txt','build.json')) {
    if (-not (Test-Path -LiteralPath (Join-Path $root $name) -PathType Leaf)) { throw "缺少 $name" }
}
$build = Get-Content -LiteralPath (Join-Path $root 'build.json') -Raw -Encoding utf8 | ConvertFrom-Json
if ($build.source_dirty -or $build.version -ne '0.3.36-preview') { throw '构建记录不符合当前发行版' }
$expected = [version]($build.version.Replace('-preview', '') + '.0')
foreach ($name in @('注塑零件分析工具.exe','workbench\注塑零件分析工具.exe')) {
    $exe = Get-Item -LiteralPath (Join-Path $root $name)
    $info = $exe.VersionInfo
    if ($info.FileVersionRaw -ne $expected -or $info.ProductVersionRaw -ne $expected) {
        throw "$name 文件或产品版本不符，应为 $expected，实际 $($info.FileVersionRaw) / $($info.ProductVersionRaw)"
    }
}
if ([Reflection.AssemblyName]::GetAssemblyName((Join-Path $root '注塑零件分析工具.exe')).Version -ne $expected) {
    throw '启动器标题版本与工作台不一致'
}
$files = Get-ChildItem -LiteralPath (Join-Path $root 'workbench') -File -Recurse
$qt = @('Qt6Core','Qt6Gui','Qt6Widgets','Qt6Svg','Qt6Network','Qt6OpenGL')
foreach ($file in $files) {
    if (($file.Name -like 'Qt6*.dll' -and $file.BaseName -notin $qt) -or
        $file.Name -match '^(qtvirtualkeyboardplugin|QtTest|qpdf)\.') { throw "意外组件 $($file.Name)" }
}
foreach ($name in @('Qt6Core.dll','Qt6Gui.dll','Qt6Widgets.dll','Qt6Svg.dll','qwindows.dll')) {
    if ($name -notin $files.Name) { throw "缺少 $name" }
}
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
& $python (Join-Path $PSScriptRoot 'check_versions.py')
if ($LASTEXITCODE) { throw '版本号检查失败' }
& $python (Join-Path $PSScriptRoot 'verify_distribution.py') $root
if ($LASTEXITCODE) { throw '发行包文件检查失败' }
Write-Output "发行组件检查通过 $($build.version)"
