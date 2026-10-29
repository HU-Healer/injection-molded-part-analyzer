param([string]$Python)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $taskRoot
New-Item -ItemType Directory -Force -Path (Join-Path $taskRoot 'artifacts\tmp') | Out-Null
$env:TEMP = Join-Path $taskRoot 'artifacts\tmp'
$env:TMP = $env:TEMP
if (-not $Python) {
    $taskBundled = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
    if (Test-Path -LiteralPath $taskBundled) { $Python = $taskBundled }
    else {
        $Python = (& py -3.12 -c 'import sys; print(sys.executable)')
        if ($LASTEXITCODE -ne 0) { throw '找不到 Python 3.12 x64，请用 -Python 指定其完整路径' }
    }
}
& $Python -c 'import sys; assert sys.version_info[:2] == (3,12), "需要 Python 3.12"'
if ($LASTEXITCODE -ne 0) { throw 'Python 版本不兼容' }
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw '隔离环境创建失败' }
}
& '.\.venv\Scripts\python.exe' -m pip install -r requirements-lock.txt
if ($LASTEXITCODE -ne 0) { throw '依赖安装失败' }
& '.\.venv\Scripts\python.exe' -m pip install -e . --no-deps --no-build-isolation
if ($LASTEXITCODE -ne 0) { throw '项目安装失败' }
Write-Output '安装完成，运行 scripts/run.ps1 启动工作台'
