@echo off
setlocal
cd /d "%~dp0"

rem Developer/vendor machine only. Builds an UpdatePackage folder for
rem patching an ALREADY-DEPLOYED customer install (bug fixes) without
rem touching their config/jobs/license. For a brand-new deployment, use
rem run_manager.bat instead.

where py >nul 2>nul
if %errorlevel%==0 (
    set PYLAUNCH=py -3
) else (
    set PYLAUNCH=python
)

if not exist venv (
    echo Creating a private Python environment...
    %PYLAUNCH% -m venv venv
    if errorlevel 1 (
        echo Failed to create the virtual environment. Make sure Python 3.10+ is installed.
        pause
        exit /b 1
    )
)

if not exist venv\.deps_installed (
    echo Installing required packages ^(one-time, needs internet^)...
    venv\Scripts\python.exe -m pip install --upgrade pip
    venv\Scripts\python.exe -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo Package installation failed - see errors above.
        pause
        exit /b 1
    )
    echo done > venv\.deps_installed
)

venv\Scripts\python.exe build_update_package.py %*
if errorlevel 1 (
    echo.
    echo Build failed - see errors above.
    pause
    exit /b 1
)

pause
