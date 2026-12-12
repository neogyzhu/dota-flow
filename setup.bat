@echo off
rem Installs everything inside this folder: Python, the AI model, the runtime and Dota data.
cd /d "%~dp0"
set "UV_PYTHON_INSTALL_DIR=%CD%\.tools\python"
set "UV_CACHE_DIR=%CD%\.tools\cache"
if not exist ".tools\uv.exe" (
  echo Downloading the installer...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$env:UV_INSTALL_DIR='%CD%\.tools'; $env:UV_NO_MODIFY_PATH='1'; irm https://astral.sh/uv/install.ps1 | iex"
)
if not exist ".tools\uv.exe" (
  echo Could not download the installer. Check your internet connection and run setup.bat again.
  pause
  exit /b 1
)
".tools\uv.exe" run dotaflow setup %*
pause
