@echo off
rem Double-click wrapper for build_windows.ps1. Extra arguments are passed through, e.g.
rem   build_windows.bat -FfmpegExe "C:\Tools\ffmpeg\bin\ffmpeg.exe" -FfmpegMode beside
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_windows.ps1" %*
echo.
pause
