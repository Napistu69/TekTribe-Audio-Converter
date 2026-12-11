@echo off
rem TekShift Windows build. Same as build_windows.ps1 (see the notes at its top).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_windows.ps1" %*
exit /b %ERRORLEVEL%
