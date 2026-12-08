@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d %~dp0..
set CARD=05_translation\cards\demo_manroto.json
set TR=05_translation\cards\demo_input\假译文.json
if not exist %TR% .venv\Scripts\python.exe scripts\tr_check.py --dummy %CARD% %TR%
.venv\Scripts\python.exe scripts\tr_check.py %CARD% %TR%
echo.
type 05_translation\checks\假译文.check.md
echo.
pause
