param([string]$Package = 'dist\InjectionPartAnalyzer-0.3.12-preview', [string]$Output = 'artifacts\package-verification-0.3.12', [string]$ImportModel = '', [switch]$ViewerChecks, [switch]$PerformanceChecks)
$ErrorActionPreference = 'Stop'
if ($ViewerChecks -and $ImportModel) { throw '查看合成验证与本机输入验证请分别执行，避免混淆输出' }
if ($PerformanceChecks -and ($ViewerChecks -or -not $ImportModel)) { throw '性能验证需要单独指定 -ImportModel' }
$taskRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $taskRoot
$taskExecutable = (Resolve-Path -LiteralPath (Join-Path $Package '注塑零件分析工具.exe')).Path
$taskOutput = [IO.Path]::GetFullPath((Join-Path $taskRoot $Output))
$taskWorking = Join-Path $taskOutput 'isolated-working-directory'
New-Item -ItemType Directory -Force -Path $taskWorking | Out-Null
$taskArguments = '--smoke-dir "' + $taskOutput + '"'
if ($ImportModel) {
    $taskInput = (Resolve-Path -LiteralPath $ImportModel).Path
    $taskArguments = '--verify-import "' + $taskInput + '" --verify-output "' + $taskOutput + '"'
}
if ($ViewerChecks) { $taskArguments = '--verify-viewer "' + $taskOutput + '"' }
if ($PerformanceChecks) { $taskArguments = '--verify-performance "' + $taskInput + '" --verify-output "' + $taskOutput + '"' }
$env:PYTHONPATH = ''
$env:PYTHONHOME = ''
$env:QT_PLUGIN_PATH = ''
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
$taskRun = Start-Process -FilePath $taskExecutable -ArgumentList $taskArguments -WorkingDirectory $taskWorking -WindowStyle Hidden -PassThru
$taskDeadline = [DateTime]::UtcNow.AddSeconds($(if ($PerformanceChecks) { 630 } elseif ($ImportModel) { 330 } elseif ($ViewerChecks) { 180 } else { 45 }))
while (-not $taskRun.WaitForExit(1000)) {
    if ([DateTime]::UtcNow -ge $taskDeadline) { Stop-Process -Id $taskRun.Id -Force; throw '独立包验证超时' }
}
if ($taskRun.ExitCode -ne 0) { throw "独立包退出码 $($taskRun.ExitCode)" }
if ($PerformanceChecks) {
    $taskResult = Get-Content -LiteralPath (Join-Path $taskOutput 'performance-verification.json') -Raw -Encoding utf8 | ConvertFrom-Json
    if ($taskResult.status -ne 'passed' -or $taskResult.version -ne '0.3.12' -or -not $taskResult.source_unchanged -or -not $taskResult.source_faces_unchanged -or -not $taskResult.project_unchanged -or -not $taskResult.measurement_process_released -or $taskResult.imports.Count -ne 2 -or $taskResult.imports[1].timings.cache_reuse_hit -ne 1) { throw '独立包性能与源身份验证不匹配' }
    Write-Output "独立包性能验证通过：$taskExecutable；首次 $($taskResult.imports[0].timings.ui_import_total_s) s，再次 $($taskResult.imports[1].timings.ui_import_total_s) s。"
    return
}
if ($ViewerChecks) {
    $taskResult = Get-Content -LiteralPath (Join-Path $taskOutput 'viewer-verification.json') -Raw -Encoding utf8 | ConvertFrom-Json
    if ($taskResult.status -ne 'passed' -or $taskResult.version -ne '0.3.12' -or $taskResult.coverage.extended_measurement.status -ne 'passed') { throw '查看工具独立包验证不匹配' }
    Write-Output "查看工具独立包验证通过：$taskExecutable，详见viewer-verification.json覆盖记录。"
    return
}
if ($ImportModel) {
    $taskResult = Get-Content -LiteralPath (Join-Path $taskOutput 'import-verification.json') -Raw -Encoding utf8 | ConvertFrom-Json
    if ($taskResult.status -ne 'passed' -or $taskResult.objects -lt 1 -or $taskResult.faces -lt 1 -or $taskResult.selections.Count -ne $taskResult.objects -or @($taskResult.selections | Where-Object { -not $_.native_mouse_pick }).Count) { throw '本机输入导入/拾取验证不匹配' }
    if ($taskResult.version -ne '0.3.12' -or $taskResult.viewer_checks.status -ne 'passed' -or -not $taskResult.viewer_checks.auxiliary_display.source_unchanged) { throw '本机输入查看工具验证未通过' }
    Write-Output "独立包本机输入验证通过：$taskExecutable，$($taskResult.objects) 个对象/$($taskResult.faces) 面；每对象实际鼠标拾取、保存恢复一致。"
    return
}
$taskResult = Get-Content -LiteralPath (Join-Path $taskOutput 'smoke.json') -Raw -Encoding utf8 | ConvertFrom-Json
if ($taskResult.status -ne 'passed' -or $taskResult.objects -ne 3 -or $taskResult.faces -ne 42) { throw '独立包验证结果不匹配' }
foreach ($taskName in @('model.png', 'report.html', 'result.json', 'synthetic.ima-project')) {
    if (-not (Test-Path -LiteralPath (Join-Path $taskOutput $taskName))) { throw "缺少交付验证产物 $taskName" }
}
Write-Output "独立包验证通过：$taskExecutable，$($taskResult.elapsed_s) s（合成样件）"
