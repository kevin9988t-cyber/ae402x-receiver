$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
$sourceDir = Join-Path $projectDir '01_程式'
$outputDir = Join-Path $projectDir '03_應用程式'
$buildSettingsDir = Join-Path $projectDir '05_打包設定'
$buildDir = Join-Path $buildSettingsDir 'build'
$envDir = Join-Path $buildSettingsDir 'env'
$python = Join-Path $envDir 'Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    & python -m venv $envDir
    if ($LASTEXITCODE -ne 0) { throw '建立打包環境失敗。請先安裝 Python 3.10 或更新版本。' }
}
$hasPyInstaller = & $python -c 'import PyInstaller' 2>$null
if ($LASTEXITCODE -ne 0) {
    & $python -m pip install pyinstaller pyserial
    if ($LASTEXITCODE -ne 0) { throw '安裝打包工具失敗。請確認電腦可連上 Python 套件來源。' }
}
New-Item -ItemType Directory -Force -Path $outputDir, $buildDir, $buildSettingsDir | Out-Null
$pyinstaller = Join-Path $envDir 'Scripts\pyinstaller.exe'
& $pyinstaller --noconfirm --clean --onefile --windowed `
    --name 'AE402x接收程式' --paths $sourceDir `
    --hidden-import serial --hidden-import serial.tools.list_ports `
    --distpath $outputDir --workpath $buildDir --specpath $buildSettingsDir `
    (Join-Path $sourceDir 'ae402x_receiver_gui.pyw')
if ($LASTEXITCODE -ne 0) { throw '應用程式打包失敗。' }
Write-Host "完成：$(Join-Path $outputDir 'AE402x接收程式.exe')"

