@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==========================================
echo    年度足迹报告 ^& 一图流生成工具 (Windows)
echo ==========================================
echo.
if "%~1"=="" (
    set /p GPX_PATH=请把 .gpx 文件拖入此窗口后按回车: 
) else (
    set "GPX_PATH=%~1"
)
set "GPX_PATH=%GPX_PATH:"=%"
python generate.py "%GPX_PATH%"
echo.
pause
