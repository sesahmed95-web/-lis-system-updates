@echo off
chcp 65001 >nul
cd /d "%~dp0"
python move_old_copies.py || py move_old_copies.py
pause
