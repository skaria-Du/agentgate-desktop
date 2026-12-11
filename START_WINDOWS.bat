@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -m agentgate %*
    goto finish
)
where python >nul 2>&1
if not errorlevel 1 (
    python -m agentgate %*
    goto finish
)
echo Python 3.10+ not found. Install Python with Tcl/Tk support.
pause
exit /b 1
:finish
set "rc=%errorlevel%"
if not "%rc%"=="0" pause
exit /b %rc%
