# Safora AI installer (Windows)
# One command in PowerShell:
#   irm https://raw.githubusercontent.com/radl81400-create/safora-ai/main/install.ps1 | iex
# Everything it installs is free.

$ErrorActionPreference = "Stop"
$Repo    = "https://github.com/radl81400-create/safora-ai.git"
$Home_   = Join-Path $env:USERPROFILE "SaforaAI"
$Bin     = Join-Path $Home_ "bin"

function Say($msg) { Write-Host "  safora > $msg" -ForegroundColor DarkYellow }
function Have($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}

Write-Host @'

   ____         __                     _    ___
  / ___|  __ _ / _| ___  _ __ __ _    / \  |_ _|
  \___ \ / _` | |_ / _ \| '__/ _` |  / _ \  | |
   ___) | (_| |  _| (_) | | | (_| | / ___ \ | |
  |____/ \__,_|_|  \___/|_|  \__,_|/_/   \_\___|
                      installing...

'@ -ForegroundColor DarkYellow

# 1. Free tools: Git, Python, Ollama
if (-not (Have git))    { Say "Installing Git...";    winget install -e --id Git.Git --silent --accept-package-agreements --accept-source-agreements }
if (-not (Have python)) { Say "Installing Python..."; winget install -e --id Python.Python.3.11 --silent --accept-package-agreements --accept-source-agreements }
if (-not (Have ollama)) { Say "Installing Ollama...";  winget install -e --id Ollama.Ollama --silent --accept-package-agreements --accept-source-agreements }
Refresh-Path

# 2. Download Safora AI
if (Test-Path (Join-Path $Home_ ".git")) {
    Say "Updating Safora AI..."
    git -C $Home_ pull --quiet
} else {
    Say "Downloading Safora AI..."
    git clone --quiet $Repo $Home_
}

# 3. Python packages
Say "Installing Python packages..."
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r (Join-Path $Home_ "server\requirements.txt")
python -m pip install --quiet -r (Join-Path $Home_ "sprite\requirements.txt")

# 4. Free image-to-3D model (TripoSR)
$Tripo = Join-Path $Home_ "TripoSR"
if (-not (Test-Path $Tripo)) {
    Say "Downloading TripoSR (picture -> 3D)..."
    git clone --quiet https://github.com/VAST-AI-Research/TripoSR $Tripo
    python -m pip install --quiet -r (Join-Path $Tripo "requirements.txt")
}

# 5. Build the Safora model
Say "Downloading the brain (about 9 GB, one time)..."
Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden -ErrorAction SilentlyContinue
Start-Sleep 3
ollama pull qwen2.5-coder:14b
Push-Location (Join-Path $Home_ "server")
ollama create safora -f Modelfile
Pop-Location

# 6. Point config at this PC (finds Blender + Unity if installed)
$cfgPath = Join-Path $Home_ "server\config.json"
$cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json
$cfg.output_dir     = (Join-Path $Home_ "output") -replace '\\', '/'
$cfg.image_to_3d_dir = $Tripo -replace '\\', '/'
$blender = Get-ChildItem "C:\Program Files\Blender Foundation" -Recurse -Filter blender.exe -ErrorAction SilentlyContinue | Select-Object -First 1
if ($blender) { $cfg.blender_exe = $blender.FullName -replace '\\', '/' ; Say "Found Blender: $($blender.FullName)" }
$unity = Get-ChildItem "C:\Program Files\Unity\Hub\Editor" -Recurse -Filter Unity.exe -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
if ($unity) { $cfg.unity_exe = $unity.FullName -replace '\\', '/' ; Say "Found Unity: $($unity.FullName)" }
$cfg | ConvertTo-Json -Depth 5 | Set-Content $cfgPath -Encoding UTF8

# 7. Blender add-on
$addonDirs = Get-ChildItem (Join-Path $env:APPDATA "Blender Foundation\Blender") -Directory -ErrorAction SilentlyContinue
foreach ($d in $addonDirs) {
    $dest = Join-Path $d.FullName "scripts\addons"
    New-Item -ItemType Directory -Force $dest | Out-Null
    Copy-Item (Join-Path $Home_ "blender_addon\safora_bridge.py") $dest -Force
    Say "Added the Safora add-on to Blender $($d.Name) (enable it in Preferences > Add-ons)"
}

# 8. The `safora` command
New-Item -ItemType Directory -Force $Bin | Out-Null
@"
@echo off
if "%1"=="update" (
  powershell -NoProfile -Command "irm https://raw.githubusercontent.com/radl81400-create/safora-ai/main/install.ps1 | iex"
  exit /b
)
if "%1"=="unity" (
  if "%2"=="" ( echo Usage: safora unity C:\path\to\YourUnityProject & exit /b )
  if not exist "%2\Assets\Editor" mkdir "%2\Assets\Editor"
  copy /Y "$Home_\unity\Editor\SaforaBridge.cs" "%2\Assets\Editor\" >nul
  python -c "import json,sys;p=r'$Home_\server\config.json';c=json.load(open(p));c['unity_project']=sys.argv[1].replace('\\','/');json.dump(c,open(p,'w'),indent=2)" "%2"
  echo Safora is connected to %2. Add the glTFast package in Unity's Package Manager.
  exit /b
)
set OLLAMA_NUM_PARALLEL=4
if "%1"=="worker" (
  start "" /b ollama serve >nul 2>&1
  cd /d "$Home_\server"
  python worker.py %2
  exit /b
)
start "" /b ollama serve >nul 2>&1
title Safora AI terminal
cd /d "$Home_\server"
python app.py %*
"@ | Set-Content (Join-Path $Bin "safora.cmd") -Encoding ASCII

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($userPath -notlike "*$Bin*") {
    [Environment]::SetEnvironmentVariable("Path", "$userPath;$Bin", "User")
}
Refresh-Path

Write-Host ""
Say "Done! Safora AI is installed."
Say "Connect your Unity project:  safora unity C:\path\to\YourGame"
Say "Wake Safora up:              safora"
Say "Add another PC as a helper:  safora worker http://<main-PC-IP>:8700"
Say "(it will ask you to create your access code the first time)"
Write-Host ""
