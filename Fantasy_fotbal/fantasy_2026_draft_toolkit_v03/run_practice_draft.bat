@echo off
setlocal
cd /d "%~dp0"
echo Fantasy Football 2026 - Practice Draft Tracker v0.3
echo.
set /p SLOT=Enter draft slot (1-10): 
set /p STATE=State name [practice_01]: 
if "%STATE%"=="" set STATE=practice_01
python fantasy_2026_draft_tracker.py --data fantasy_2026_inputs.json --slot %SLOT% --state %STATE%.json
pause
