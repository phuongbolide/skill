@echo off
setlocal ENABLEDELAYEDEXPANSION
title Install Tool Dependencies (FFmpeg)

echo ================================
echo Installing FFmpeg for Tool...
echo ================================

REM Create tools folder
set TOOL_DIR=%~dp0
set FFMPEG_DIR=%TOOL_DIR%ffmpeg

if not exist "%FFMPEG_DIR%" (
    mkdir "%FFMPEG_DIR%"
)

cd /d "%FFMPEG_DIR%"

REM Download FFmpeg (static build)
echo Downloading FFmpeg...
powershell -Command ^
  "Invoke-WebRequest -Uri https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip -OutFile ffmpeg.zip"

if not exist ffmpeg.zip (
    echo [ERROR] Failed to download FFmpeg.
    pause
    exit /b 1
)

REM Extract
echo Extracting FFmpeg...
powershell -Command ^
  "Expand-Archive -Force ffmpeg.zip ."

REM Find extracted folder
for /d %%D in (ffmpeg-*) do (
    set EXTRACTED=%%D
)

if not exist "%EXTRACTED%\bin\ffmpeg.exe" (
    echo [ERROR] FFmpeg not found after extract.
    pause
    exit /b 1
)

REM Add to PATH (machine)
echo Adding FFmpeg to PATH...
setx PATH "%PATH%;%FFMPEG_DIR%\%EXTRACTED%\bin" /M

REM Test
echo Testing ffmpeg...
"%FFMPEG_DIR%\%EXTRACTED%\bin\ffmpeg.exe" -version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] FFmpeg test failed.
    pause
    exit /b 1
)

echo.
echo ================================
echo FFmpeg installed successfully!
echo You can now run the tool.
echo Please CLOSE and REOPEN CMD / Windows Explorer if needed.
echo ================================

pause
