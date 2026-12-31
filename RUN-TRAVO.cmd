@echo off
rem Starts everything TRAVO needs and opens the Control Centre at http://127.0.0.1:8000
rem Database: portable PostgreSQL in TRAVO-data\postgresql (ADR 010), or Docker Desktop if that is not there.
rem Model: TRAVO_MODEL_FILE from .env (default qwen3.5-4b-q4_k_m.gguf), otherwise the rule-based stand-in.
cd /d "%~dp0"
echo == Starting TRAVO ==

for /f "tokens=1,* delims==" %%a in ('findstr /b "TRAVO_DATA_DIR=" .env') do set "DATADIR=%%b"

if not exist "%DATADIR%\postgresql\bin\pg_ctl.exe" (
  docker info >nul 2>nul
  if errorlevel 1 (
    echo [!] No portable PostgreSQL in "%DATADIR%\postgresql" and Docker is not running.
    echo     See docs\setup-windows.md, step 2.
    goto :end
  )
)

echo [1/2] Database...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ops\scripts\start-db.ps1"
if errorlevel 1 ( echo [!] Database failed to start, see the messages above. & goto :end )

echo [2/2] Model + API (a watchdog keeps both running and restarts either one if it crashes, ADR 025)...
start "TRAVO" powershell -NoExit -NoProfile -ExecutionPolicy Bypass -File "%~dp0ops\scripts\watchdog.ps1"
timeout /t 15 >nul
start "" http://127.0.0.1:8000
echo.
echo TRAVO is running. Keep the "TRAVO" window open; close it to stop the model server and API.
echo The database keeps running in the background; ops\scripts\stop-db.ps1 stops it.
:end
echo.
pause
