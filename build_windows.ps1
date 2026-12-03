<#
  Build TekTribeAudioConverter.exe natively on Windows with PyInstaller.

  Usage (from the folder holding this script):
    powershell -ExecutionPolicy Bypass -File .\build_windows.ps1
    powershell -ExecutionPolicy Bypass -File .\build_windows.ps1 -FfmpegExe "C:\Tools\ffmpeg\bin\ffmpeg.exe" -FfmpegMode beside
    powershell -ExecutionPolicy Bypass -File .\build_windows.ps1 -FfmpegExe "C:\Tools\ffmpeg\bin\ffmpeg.exe" -FfmpegMode inside

  Safety:
    * Copies the source into -BuildRoot\src and builds there. Nothing is written back to the source folder.
    * Refuses to run if the source or build root is inside C:\TekTribe or a Proton Drive folder.
    * Needs internet only for "pip install" (mutagen, Pillow, PyInstaller). The finished .exe makes no network calls.
#>
param(
  [string]$BuildRoot = (Join-Path $env:USERPROFILE "TekTribeTools\build"),
  [string]$FfmpegExe = "",
  [ValidateSet("none", "beside", "inside")][string]$FfmpegMode = "none",
  [string]$Python = "py",
  [switch]$RunTests
)
$ErrorActionPreference = "Stop"
$Src = $PSScriptRoot

function Assert-NotProtected([string]$Path, [string]$What) {
  $full = [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
  if ($full -like "C:\TekTribe" -or $full -like "C:\TekTribe\*" -or $full -match "(?i)proton ?drive") {
    throw "$What is inside C:\TekTribe or Proton Drive ($full). Move it to e.g. $env:USERPROFILE\TekTribeTools and rerun."
  }
}
Assert-NotProtected $Src "Source folder"
Assert-NotProtected $BuildRoot "Build root"
if ($FfmpegMode -ne "none" -and -not (Test-Path -LiteralPath $FfmpegExe -PathType Leaf)) {
  throw "-FfmpegMode $FfmpegMode needs -FfmpegExe pointing at ffmpeg.exe"
}

Write-Host "== TekTribe Audio Converter build ==" -ForegroundColor Yellow
Write-Host "Source:     $Src"
Write-Host "Build root: $BuildRoot"
Write-Host "ffmpeg:     $FfmpegMode $FfmpegExe"

$Work = Join-Path $BuildRoot "src"
$Venv = Join-Path $BuildRoot "venv"
$Dist = Join-Path $BuildRoot "dist"
New-Item -ItemType Directory -Force -Path $BuildRoot | Out-Null
if (Test-Path $Work) { Remove-Item -Recurse -Force $Work }   # only our own copy under BuildRoot
New-Item -ItemType Directory -Force -Path $Work | Out-Null
foreach ($item in @("app.py", "tektribe_converter", "assets", "tests", "tektribe_audio_converter.spec",
                    "version_info.txt", "requirements.txt", "requirements-build.txt")) {
  Copy-Item -Recurse -Force (Join-Path $Src $item) $Work
}

if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) {
  if ($Python -eq "py") { & py -3 -m venv $Venv } else { & $Python -m venv $Venv }
  if ($LASTEXITCODE -ne 0) { throw "Could not create a venv. Install Python 3.12+ from python.org (tick 'tcl/tk')." }
}
$Py = Join-Path $Venv "Scripts\python.exe"
& $Py -c "import tkinter" ; if ($LASTEXITCODE -ne 0) { throw "This Python has no tkinter. Reinstall from python.org with tcl/tk enabled." }
& $Py -m pip install --upgrade pip | Out-Null
& $Py -m pip install -r (Join-Path $Work "requirements-build.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

if ($RunTests) {
  Push-Location $Work
  & $Py tests\test_converter.py
  $code = $LASTEXITCODE
  Pop-Location
  if ($code -ne 0) { throw "Tests failed (they need ffmpeg and ffprobe on PATH)" }
}

$env:TT_FFMPEG_INSIDE = ""
if ($FfmpegMode -eq "inside") { $env:TT_FFMPEG_INSIDE = (Resolve-Path -LiteralPath $FfmpegExe).Path }
Push-Location $Work
& $Py -m PyInstaller --noconfirm --clean --distpath $Dist --workpath (Join-Path $BuildRoot "work") tektribe_audio_converter.spec
$code = $LASTEXITCODE
Pop-Location
$env:TT_FFMPEG_INSIDE = ""
if ($code -ne 0) { throw "PyInstaller failed" }

if ($FfmpegMode -eq "beside") { Copy-Item -Force -LiteralPath $FfmpegExe (Join-Path $Dist "ffmpeg.exe") }

$Exe = Join-Path $Dist "TekTribeAudioConverter.exe"
$Diag = Join-Path $Dist "diagnose.json"
Start-Process -FilePath $Exe -ArgumentList @("--diagnose", "`"$Diag`"") -Wait   # windowed exe: wait for it
$hash = (Get-FileHash -Algorithm SHA256 $Exe).Hash
$size = "{0:N1} MB" -f ((Get-Item $Exe).Length / 1MB)
Write-Host ""
Write-Host "Built: $Exe ($size)" -ForegroundColor Cyan
Write-Host "SHA-256: $hash"
if (Test-Path $Diag) { Get-Content $Diag }
