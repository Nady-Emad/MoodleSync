$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Check-Exit { if ($LASTEXITCODE -ne 0) { throw "Build command failed: $LASTEXITCODE" } }
if (!(Get-Command py -ErrorAction SilentlyContinue)) { winget install --id Python.Python.3.12 -e --accept-package-agreements --accept-source-agreements; Check-Exit; $env:Path += ";$env:LOCALAPPDATA\Programs\Python\Launcher;${env:ProgramFiles}\Python Launcher" }
if (!(Test-Path '.venv\Scripts\python.exe')) { py -3 -m venv .venv; Check-Exit }
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install --upgrade pip; Check-Exit
& $python -m pip install -r requirements.txt; Check-Exit
& $python -m PyInstaller --noconfirm --clean MoodleSync.spec; Check-Exit
$paths = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe")
$iscc = $paths | Where-Object { Test-Path $_ } | Select-Object -First 1
if (!$iscc) { winget install --id JRSoftware.InnoSetup -e --accept-package-agreements --accept-source-agreements; Check-Exit; $iscc = $paths | Where-Object { Test-Path $_ } | Select-Object -First 1 }
if (!$iscc) { throw 'ISCC.exe not found' }
& $iscc MoodleSync.iss; Check-Exit
Get-Item '.\release\MoodleSync_Setup.exe'
