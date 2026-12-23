@echo off
cd /d "%~dp0"
python verify_release.py --write
pause
