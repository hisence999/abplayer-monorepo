@echo off
setlocal
if not defined SPATIAL_PORT set "SPATIAL_PORT=8792"
if not defined SPATIAL_PREWARM_GPU set "SPATIAL_PREWARM_GPU=1"
call "%~dp0start-server.cmd"
exit /b %errorlevel%
