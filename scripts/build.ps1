param([switch]$FullTests, [switch]$SkipTests)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $taskRoot
$taskPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $taskPython)) { throw '请先运行 scripts/install.ps1 创建隔离环境' }
& $taskPython (Join-Path $PSScriptRoot 'check_versions.py')
if ($LASTEXITCODE) { throw '版本号检查失败' }
$taskCommit = (& git rev-parse HEAD).Trim()
if (& git status --porcelain) { throw '工作区有未提交修改，请先验证并提交后再构建交付包' }
if ($FullTests -and $SkipTests) { throw '测试参数冲突' }
if ($FullTests) {
    $env:IMA_NATIVE_GUI_TESTS = '1'
    $env:IMA_VIEWER_VERIFICATION_TESTS = '1'
    & $taskPython -m pytest -q -p no:cacheprovider --basetemp artifacts/build-tests
    if ($LASTEXITCODE -ne 0) { throw '验证失败，停止构建' }
}
& $taskPython -m PyInstaller --clean --noconfirm --distpath 'dist\InjectionPartAnalyzer-0.3.32-preview' injection_analyzer.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 构建失败' }
$taskDistribution = Join-Path $taskRoot 'dist\InjectionPartAnalyzer-0.3.32-preview'
& (Join-Path $PSScriptRoot 'build-home.ps1') -Package $taskDistribution
Copy-Item -LiteralPath (Join-Path $taskRoot 'docs\11-使用说明.md') -Destination (Join-Path $taskDistribution '使用说明.md')
& $taskPython scripts/package_notices.py $taskDistribution
if ($LASTEXITCODE -ne 0) { throw '依赖许可证收集失败' }
& $taskPython scripts/runtime_files.py $taskDistribution
if ($LASTEXITCODE) { throw '生成运行库清单失败' }
$taskDirty = [bool](& git status --porcelain)
if ($taskDirty -or (& git rev-parse HEAD).Trim() -ne $taskCommit) { throw '构建期间源码已改变，停止生成交付记录' }
$taskBytes = (Get-ChildItem -LiteralPath $taskDistribution -File -Recurse | Measure-Object -Property Length -Sum).Sum
@{ version='0.3.32-preview'; source_commit=$taskCommit; source_dirty=$taskDirty; platform='Windows x64'; bytes=$taskBytes; entry='注塑零件分析工具.exe'; build_time=(Get-Date).ToString('o') } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $taskDistribution 'build.json') -Encoding utf8
& (Join-Path $PSScriptRoot 'verify-package.ps1') -Package $taskDistribution
Write-Output "构建完成：$taskDistribution，$([Math]::Round($taskBytes / 1MB, 1)) MB"
