@echo off
setlocal
cd /d "%~dp0"
if not exist web\dist\index.html goto setup
if exist .runtime\active.txt goto launch
if exist .venv\Scripts\python.exe goto launch
:setup
call install.cmd
if errorlevel 1 exit /b 1
:launch
py -3 -B -X utf8 install_runtime.py --start
if errorlevel 1 pause
