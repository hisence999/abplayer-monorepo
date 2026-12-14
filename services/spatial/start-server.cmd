@echo off
setlocal
cd /d "%~dp0"

if exist "C:\ffmpeg7.1.1\bin\ffmpeg.exe" (
    set "PATH=C:\ffmpeg7.1.1\bin;%PATH%"
)

if not defined ABPLAYER_DATA_DIR set "ABPLAYER_DATA_DIR=%LOCALAPPDATA%\ABPlayer"
set "SPATIAL_PYTHON=%ABPLAYER_DATA_DIR%\venvs\spatial\Scripts\python.exe"
if not exist "%SPATIAL_PYTHON%" set "SPATIAL_PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%SPATIAL_PYTHON%" (
    echo [ERROR] Create the Spatial virtual environment and install requirements.txt first.
    exit /b 1
)

if "%SPATIAL_HOST%"=="" set "SPATIAL_HOST=0.0.0.0"
if "%SPATIAL_PORT%"=="" set "SPATIAL_PORT=8790"
if "%SPATIAL_PREWARM_GPU%"=="" set "SPATIAL_PREWARM_GPU=1"

"%SPATIAL_PYTHON%" -m spatial_3d_server.net_diag
"%SPATIAL_PYTHON%" -m uvicorn spatial_3d_server.app:app --host "%SPATIAL_HOST%" --port "%SPATIAL_PORT%"
