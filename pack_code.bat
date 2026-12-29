@echo off
chcp 65001 >nul
cd /d "%~dp0"
python pack_code.py || py pack_code.py
pause
