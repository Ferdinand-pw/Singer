@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "HF_HUB_OFFLINE=1"
if not exist "runtime\python.exe" goto missing
if not exist "ktv_app\parts.json" goto missing
if not exist "tools\ffmpeg\ffmpeg.exe" goto missing
if not exist "ktv_app\models\whisper-small\model.bin" goto missing
if not exist "ktv_app\models\955717e8.safetensors" goto missing
"runtime\python.exe" -I -B "ktv_app\restore.py"
if errorlevel 1 goto failed
start "" "%~dp0runtime\pythonw.exe" "%~dp0ktv_app\app.py"
exit /b 0
:missing
echo Download both Singer-Windows ZIPs from Releases. Extract part 1 completely.
:failed
pause
exit /b 1
