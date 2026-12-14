@echo off
setlocal
cd /d "%~dp0"
if not defined ABPLAYER_DATA_DIR set "ABPLAYER_DATA_DIR=%LOCALAPPDATA%\ABPlayer"
set "AVM_PYTHON=%ABPLAYER_DATA_DIR%\venvs\avm\Scripts\python.exe"
if not exist "%AVM_PYTHON%" set "AVM_PYTHON=%~dp0.venv\Scripts\python.exe"
if not defined AVM_HOST set "AVM_HOST=0.0.0.0"
if not defined AVM_PORT set "AVM_PORT=8770"
set "PYTHONUNBUFFERED=1"
"%AVM_PYTHON%" "%~dp0run.py" serve --no-browser
set "AVM_EXIT=%errorlevel%"
if not "%AVM_EXIT%"=="0" (
  echo Startup failed. Check the error above and port %AVM_PORT%.
  pause
)
endlocal & exit /b %AVM_EXIT%
