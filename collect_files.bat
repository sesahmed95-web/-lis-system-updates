@echo off
chcp 65001 >nul
python "%~dp0collect_files.py"
pause
