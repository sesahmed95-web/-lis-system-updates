@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul && (py -3 check_LIS.py) || (python check_LIS.py)
if exist check_result.txt start notepad check_result.txt
pause
