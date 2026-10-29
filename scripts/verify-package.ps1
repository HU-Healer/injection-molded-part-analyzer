param([string]$Package = 'dist\InjectionPartAnalyzer-0.3.2-preview', [string]$Output = 'artifacts\package-verification-0.3.2', [string]$ImportModel = '')
$ErrorActionPreference = 'Stop'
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
$env:PYTHONPATH = ''
$env:PYTHONHOME = ''
$env:QT_PLUGIN_PATH = ''
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
$taskRun = Start-Process -FilePath $taskExecutable -ArgumentList $taskArguments -WorkingDirectory $taskWorking -WindowStyle Hidden -PassThru
$taskDeadline = [DateTime]::UtcNow.AddSeconds($(if ($ImportModel) { 260 } else { 45 }))
while (-not $taskRun.WaitForExit(1000)) {
    if ([DateTime]::UtcNow -ge $taskDeadline) { Stop-Process -Id $taskRun.Id -Force; throw '独立包验证超时' }
}
if ($taskRun.ExitCode -ne 0) { throw "独立包退出码 $($taskRun.ExitCode)" }
if ($ImportModel) {
    $taskResult = Get-Content -LiteralPath (Join-Path $taskOutput 'import-verification.json') -Raw -Encoding utf8 | ConvertFrom-Json
    if ($taskResult.status -ne 'passed' -or $taskResult.objects -lt 1 -or $taskResult.faces -lt 1 -or $taskResult.selections.Count -ne $taskResult.objects -or @($taskResult.selections | Where-Object { -not $_.native_mouse_pick }).Count) { throw '本机输入导入/拾取验证不匹配' }
    Write-Output "独立包本机输入验证通过：$taskExecutable，$($taskResult.objects) 个对象/$($taskResult.faces) 面；每对象实际鼠标拾取、保存恢复一致。"
    return
}
$taskResult = Get-Content -LiteralPath (Join-Path $taskOutput 'smoke.json') -Raw -Encoding utf8 | ConvertFrom-Json
if ($taskResult.status -ne 'passed' -or $taskResult.objects -ne 3 -or $taskResult.faces -ne 42) { throw '独立包验证结果不匹配' }
foreach ($taskName in @('model.png', 'report.html', 'result.json', 'synthetic.ima-project')) {
    if (-not (Test-Path -LiteralPath (Join-Path $taskOutput $taskName))) { throw "缺少交付验证产物 $taskName" }
}
Write-Output "独立包验证通过：$taskExecutable，$($taskResult.elapsed_s) s（合成样件）"
