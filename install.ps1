param([switch]$Mcp)
$ErrorActionPreference = "Stop"
$Base = if ($env:BANGXUE_HOME) { $env:BANGXUE_HOME } else { Join-Path $env:USERPROFILE ".bangxue" }
$Venv = Join-Path $Base "venv"
$Bin = Join-Path $Base "bin"
New-Item -ItemType Directory -Force -Path $Base, $Bin | Out-Null
function Invoke-Checked($Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "安装步骤失败（$LASTEXITCODE），请检查上方提示后重试。" }
}
$Python = Join-Path $Venv "Scripts\python.exe"
if (!(Test-Path $Python)) {
    if (Get-Command py -ErrorAction SilentlyContinue) { Invoke-Checked "py" @("-3", "-m", "venv", $Venv) }
    else { Invoke-Checked "python" @("-m", "venv", $Venv) }
}
$Extra = if ($Mcp) { 'playwright,mcp' } else { 'playwright' }
$Minor = if ($Mcp) { 10 } else { 9 }
Invoke-Checked $Python @("-c", "import sys; sys.exit(0 if sys.version_info >= (3,$Minor) else 'Python 3.$Minor+ required')")
Invoke-Checked $Python @("-m","pip","install","$PSScriptRoot[$Extra]")
$CheckDir = Join-Path ([System.IO.Path]::GetTempPath()) ("bangxue-check-" + [guid]::NewGuid().ToString("N"))
$PreviousCheckDir = $env:BANGXUE_CHECK_DIR
try {
    $env:BANGXUE_CHECK_DIR = $CheckDir
    Invoke-Checked $Python @("-c", "import os; from bangxue.panel import BrowserBackend; b = BrowserBackend(os.environ['BANGXUE_CHECK_DIR']); b.repair(); assert b.setup()['chromium']; b.close()")
} finally {
    if ($null -eq $PreviousCheckDir) { Remove-Item Env:BANGXUE_CHECK_DIR -ErrorAction SilentlyContinue } else { $env:BANGXUE_CHECK_DIR = $PreviousCheckDir }
    if (Test-Path $CheckDir) { Remove-Item -Recurse -Force $CheckDir -ErrorAction SilentlyContinue }
}
$Commands = @("bangxue")
if ($Mcp) { $Commands += "bangxue-mcp" }
foreach ($cmd in $Commands) {
    $shim = "@echo off`r`n`"%~dp0..\venv\Scripts\$cmd.exe`" %*"
    Set-Content -Encoding ASCII -Path (Join-Path $Bin "$cmd.cmd") -Value $shim
}
Write-Host "安装完成。打开控制面板："
Write-Host "& `"$(Join-Path $Bin 'bangxue.cmd')`" panel"
$NormalizedBin = $Bin.TrimEnd('\')
$InPath = $false
foreach ($entry in ($env:Path -split [System.IO.Path]::PathSeparator)) {
    if ($entry -and $entry.TrimEnd('\') -ieq $NormalizedBin) { $InPath = $true; break }
}
if (-not $InPath) {
    Write-Host ""
    Write-Host "提示：$Bin 当前不在 PATH 环境变量中。"
    Write-Host "当前 PowerShell 窗口立即生效的一行命令："
    Write-Host "`$env:Path = `"$Bin;`" + `$env:Path"
    Write-Host "永久加入当前用户 PATH 的一行命令："
    Write-Host "[Environment]::SetEnvironmentVariable('Path', [Environment]::GetEnvironmentVariable('Path', 'User') + ';$Bin', 'User')"
    Write-Host "执行永久命令后请重启终端（关闭并重新打开 PowerShell / 终端窗口），之后可直接运行 bangxue。"
}
