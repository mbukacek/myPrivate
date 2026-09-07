@echo off
set /p SLOT="Draft slot (1-10): "
set /p NAME="Practice name (e.g. practice_01): "
if "%NAME%"=="" set NAME=practice_01
python fantasy_2026_draft_tracker_v031.py --data fantasy_2026_inputs_v031.json --slot %SLOT% --state %NAME%_v031.json
pause
