@echo off
setlocal
title Chaoxing Dashboard
cd /d "%~dp0"

set "PYTHON_EXE="
set "PYTHON_ARGS="
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "NO_COLOR=1"
set "ACTION="
if "%~1"=="" goto :menu
if /I "%~1"=="--no-browser" (
    set "CHAOXING_OPEN_BROWSER=0"
    set "ACTION=console"
)
if /I "%~1"=="--show-console" set "ACTION=console"
if /I "%~1"=="--background" set "ACTION=background"
if /I "%~1"=="--autostart-run" (
    set "CHAOXING_OPEN_BROWSER=0"
    set "PROJECT_NO_PAUSE=1"
    set "ACTION=background"
)
if /I "%~1"=="--stop" set "ACTION=stop"
if /I "%~1"=="--status" set "ACTION=status"
if not defined ACTION goto :usage
if not "%~2"=="" goto :usage
goto :run

:menu
echo [1] Start with console
echo [2] Start in background
echo [3] Stop this dashboard
echo [4] Check status
echo [5] Manage Windows autostart
echo [Q] Quit
choice.exe /c 12345Q /n /m "Select an option: "
set "SELECTED=%errorlevel%"
if "%SELECTED%"=="6" exit /b 0
if "%SELECTED%"=="5" goto :autostart
if "%SELECTED%"=="1" set "ACTION=console"
if "%SELECTED%"=="2" set "ACTION=background"
if "%SELECTED%"=="3" set "ACTION=stop"
if "%SELECTED%"=="4" set "ACTION=status"
if not defined ACTION exit /b 1

goto :run

:autostart
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\manage-autostart.ps1"
set "EXIT_CODE=%errorlevel%"
goto :finish

:run
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    where py >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_EXE=py"
        set "PYTHON_ARGS=-3"
    ) else (
        where python >nul 2>&1
        if not errorlevel 1 set "PYTHON_EXE=python"
    )
)

if not defined PYTHON_EXE goto :no_python

"%PYTHON_EXE%" %PYTHON_ARGS% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if errorlevel 1 goto :old_python

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\manage-dashboard.ps1" -Action "%ACTION%"
set "EXIT_CODE=%errorlevel%"
goto :finish

:usage
echo Usage: start.bat [--show-console ^| --background ^| --stop ^| --status ^| --no-browser]
set "EXIT_CODE=1"
goto :finish

:no_python
echo Python was not found. Install Python 3.10 or newer and try again.
set "EXIT_CODE=1"
goto :finish

:old_python
echo Python 3.10 or newer is required.
set "EXIT_CODE=1"
goto :finish

:finish
echo.
if not "%PROJECT_NO_PAUSE%"=="1" pause
endlocal & exit /b %EXIT_CODE%
