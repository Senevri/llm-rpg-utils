
@echo off
setlocal
cd /d "%~dp0"

echo Synchronizing submodule URLs...
git submodule sync --recursive
if errorlevel 1 exit /b %errorlevel%

echo Initializing submodules...
git submodule update --init --recursive
if errorlevel 1 exit /b %errorlevel%

echo Setup complete.

