@echo off
setlocal
cd /d "%~dp0"
for %%i in (py ffmpeg ffprobe node npm.cmd git) do where %%i >nul || goto failed
py -3 -B -X utf8 install_runtime.py %* || goto failed
call npm.cmd ci --prefix web || goto failed
call web\node_modules\.bin\tsc.cmd -p web || goto failed
call web\node_modules\.bin\vite.cmd build web || goto failed
exit /b 0
:failed
echo Installation failed. Check dependencies and network.
pause
exit /b 1
