@echo off
setlocal
set "SCRIPT_ARGS="
:parse
if "%~1"=="" goto run
if /I "%~1"=="--quick" (
  set "SCRIPT_ARGS=%SCRIPT_ARGS% -Quick"
  shift
  goto parse
)
if /I "%~1"=="--open-browser" (
  set "SCRIPT_ARGS=%SCRIPT_ARGS% -OpenBrowser"
  shift
  goto parse
)
echo Unknown option: %~1
exit /b 2
:run
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run-local.ps1" %SCRIPT_ARGS%
exit /b %ERRORLEVEL%
