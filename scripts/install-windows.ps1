# One-shot JARVIS setup for Windows 10/11 (x86-64). Safe to re-run.
# Easiest: double-click install-windows.bat (it runs this script).
param([switch]$Autostart)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$Models = Join-Path $HOME ".jarvis\models"

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Have($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Find-Python {
    if (Have "py") { try { $p = & py -3.12 -c "import sys; print(sys.executable)" 2>$null; if ($LASTEXITCODE -eq 0 -and $p) { return $p.Trim() } } catch {} }
    $guess = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
    if (Test-Path $guess) { return $guess }
    return $null
}

Step "Python 3.12"
$py = Find-Python
if (-not $py) {
    if (-not (Have "winget")) { throw "Please install Python 3.12 from https://www.python.org/downloads/ (tick 'Add to PATH'), then run this again." }
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
    Refresh-Path
    $py = Find-Python
    if (-not $py) { throw "Python 3.12 was installed but not found. Close this window and run the installer again." }
}
Write-Host "Using $py"

Step "ffmpeg (for the smooth online voice)"
if (-not (Have "ffmpeg")) {
    if (Have "winget") {
        winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
        Refresh-Path
    }
    if (-not (Have "ffmpeg")) { Write-Warning "ffmpeg not found: JARVIS will use its offline voice until you install ffmpeg." }
}

Step "Python packages"
if (-not (Test-Path ".venv\Scripts\python.exe")) { & $py -m venv .venv }
$vpy = (Resolve-Path ".venv\Scripts\python.exe").Path
& $vpy -m pip install --upgrade pip
& $vpy -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Installing Python packages failed (see the messages above)." }

Step "Offline voice model (Kokoro, ~90 MB)"
New-Item -ItemType Directory -Force -Path $Models | Out-Null
$base = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
foreach ($f in "kokoro-v1.0.int8.onnx", "voices-v1.0.bin") {
    $dest = Join-Path $Models $f
    if (-not (Test-Path $dest)) { Invoke-WebRequest -Uri "$base/$f" -OutFile $dest -UseBasicParsing }
}

Step "Wake word and speech models (so JARVIS works offline afterwards)"
& $vpy -c @"
import openwakeword.utils
openwakeword.utils.download_models(['hey_jarvis'])
from faster_whisper import WhisperModel
for name in ('small', 'base.en'):
    WhisperModel(name, device='cpu', compute_type='int8')
print('models ready')
"@
if ($LASTEXITCODE -ne 0) { throw "Downloading the speech models failed." }

Step "AI brain (Docker)"
if (Have "docker") {
    $gpu = $false
    if (Have "nvidia-smi") { & nvidia-smi -L 2>$null | Out-Null; $gpu = ($LASTEXITCODE -eq 0) }
    $files = @("-f", "docker-compose.yml")
    if ($gpu) { $files += @("-f", "docker-compose.gpu.yml"); Write-Host "NVIDIA GPU found: the brain will use it." }
    Set-Content -Path ".jarvis-compose" -Value ($files -join " ")
    docker compose @files up -d --build
    if ($LASTEXITCODE -ne 0) { Write-Warning "Docker couldn't start the brain. Open Docker Desktop, wait until it says 'running', then run: docker compose up -d --build" }
} else {
    Write-Warning "Docker Desktop is not installed. Install it from https://www.docker.com/products/docker-desktop/ (it will set up WSL 2), restart, open Docker Desktop once, then run:  docker compose up -d --build"
}

if ($Autostart) {
    Step "Start JARVIS when you log in"
    $lnk = Join-Path ([Environment]::GetFolderPath("Startup")) "JARVIS.lnk"
    $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
    $s.TargetPath = (Resolve-Path "jarvis.bat").Path
    $s.WorkingDirectory = (Get-Location).Path
    $s.WindowStyle = 7  # minimized
    $s.Save()
    Write-Host "Added $lnk"
}

Write-Host "`nDone! Start JARVIS by double-clicking jarvis.bat" -ForegroundColor Green
Write-Host "If it can't hear you: Settings > Privacy & security > Microphone > allow desktop apps."
