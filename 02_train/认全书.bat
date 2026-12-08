@echo off
chcp 65001 >nul
title 满文重认 B、C 级页（有空才用显卡）
cd /d "%~dp0.."
set PYTHONUTF8=1
uv run python scripts/book_idle.py r4-2 03_ocr_outputs/book_r4 --pages 03_ocr_outputs/book_r4/pages.txt
pause
