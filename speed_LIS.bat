@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Measuring... please wait
where py >nul 2>nul && (py -3 speed_LIS.py) || (python speed_LIS.py)
pause
