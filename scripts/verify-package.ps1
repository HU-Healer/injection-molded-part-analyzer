param([string]$Package = 'dist\InjectionPartAnalyzer-0.3.1-preview', [string]$Output = 'artifacts\package-verification-0.3.1')
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $taskRoot
$taskExecutable = (Resolve-Path -LiteralPath (Join-Path $Package '注塑零件分析工具.exe')).Path
$taskOutput = [IO.Path]::GetFullPath((Join-Path $taskRoot $Output))
$taskWorking = Join-Path $taskOutput 'isolated-working-directory'
New-Item -ItemType Directory -Force -Path $taskWorking | Out-Null
$env:PYTHONPATH = ''
$env:PYTHONHOME = ''
$env:QT_PLUGIN_PATH = ''
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
$taskRun = Start-Process -FilePath $taskExecutable -ArgumentList ('--smoke-dir "' + $taskOutput + '"') -WorkingDirectory $taskWorking -WindowStyle Hidden -PassThru
if (-not $taskRun.WaitForExit(45000)) { Stop-Process -Id $taskRun.Id -Force; throw '独立包验证超时' }
if ($taskRun.ExitCode -ne 0) { throw "独立包退出码 $($taskRun.ExitCode)" }
$taskResult = Get-Content -LiteralPath (Join-Path $taskOutput 'smoke.json') -Raw -Encoding utf8 | ConvertFrom-Json
if ($taskResult.status -ne 'passed' -or $taskResult.objects -ne 3 -or $taskResult.faces -ne 42) { throw '独立包验证结果不匹配' }
foreach ($taskName in @('model.png', 'report.html', 'result.json', 'synthetic.ima-project')) {
    if (-not (Test-Path -LiteralPath (Join-Path $taskOutput $taskName))) { throw "缺少交付验证产物 $taskName" }
}
Write-Output "独立包验证通过：$taskExecutable，$($taskResult.elapsed_s) s（合成样件）"
