param([switch]$Demo)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskExecutable = Join-Path $taskRoot 'dist\InjectionPartAnalyzer-0.3.24-preview\注塑零件分析工具.exe'
if (Test-Path -LiteralPath $taskExecutable) {
    $taskArguments = if ($Demo) { @('--demo') } else { @() }
    if ($taskArguments.Count) { Start-Process -FilePath $taskExecutable -ArgumentList $taskArguments -WorkingDirectory $taskRoot -WindowStyle Hidden }
    else { Start-Process -FilePath $taskExecutable -WorkingDirectory $taskRoot -WindowStyle Hidden }
} else {
    $taskPython = Join-Path $taskRoot '.venv\Scripts\pythonw.exe'
    if (-not (Test-Path -LiteralPath $taskPython)) { throw '请先运行 scripts/install.ps1' }
    $env:PYTHONPATH = Join-Path $taskRoot 'src'
    $taskArguments = @('-m', 'ima')
    if ($Demo) { $taskArguments += '--demo' }
    Start-Process -FilePath $taskPython -ArgumentList $taskArguments -WorkingDirectory $taskRoot -WindowStyle Hidden
}
