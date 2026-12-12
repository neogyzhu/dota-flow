@echo off
rem start.bat                      coach a live match
rem start.bat demo C:\match.mp4    coach a recorded video
rem start.bat calibrate shot.png   check what the coach sees on a screenshot
cd /d "%~dp0"
set "UV_PYTHON_INSTALL_DIR=%CD%\.tools\python"
set "UV_CACHE_DIR=%CD%\.tools\cache"
if not exist ".tools\uv.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
if "%~1"=="" (".tools\uv.exe" run -q dotaflow run) else (".tools\uv.exe" run -q dotaflow %*)
pause
