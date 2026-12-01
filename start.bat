@echo off
setlocal
title Chaoxing Dashboard
cd /d "%~dp0"

set "PYTHON_EXE="
set "PYTHON_ARGS="
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "NO_COLOR=1"
if /I "%~1"=="--no-browser" (
    set "CHAOXING_OPEN_BROWSER=0"
) else if not defined CHAOXING_OPEN_BROWSER (
    set "CHAOXING_OPEN_BROWSER=1"
)
set "CHAOXING_PORT=18100"
set "CHAOXING_BROWSER_URL=http://127.0.0.1/apps/chaoxing/"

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

"%PYTHON_EXE%" %PYTHON_ARGS% -c "import flask, requests, bs4" >nul 2>&1
if errorlevel 1 (
    echo Required packages are missing. Installing from requirements.txt...
    "%PYTHON_EXE%" %PYTHON_ARGS% -m pip install -r requirements.txt
    if errorlevel 1 goto :install_failed
    echo.
)

echo Starting Chaoxing Dashboard...
echo App: http://127.0.0.1:18100
echo Site: http://127.0.0.1/apps/chaoxing/
echo The default browser will open automatically.
echo Press Ctrl+C to stop.
echo.

"%PYTHON_EXE%" %PYTHON_ARGS% app.py
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" echo Service exited with code %EXIT_CODE%.
goto :finish

:no_python
echo Python was not found. Install Python 3.10 or newer and try again.
set "EXIT_CODE=1"
goto :finish

:old_python
echo Python 3.10 or newer is required.
set "EXIT_CODE=1"
goto :finish

:install_failed
echo Failed to install required packages. Check your network and pip configuration.
set "EXIT_CODE=1"

:finish
echo.
if not "%PROJECT_NO_PAUSE%"=="1" pause
endlocal & exit /b %EXIT_CODE%
