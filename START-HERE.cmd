@echo off
rem Double-click to set up TRAVO: checks tools, creates .env and the data folder,
rem installs Python packages, and runs the tests. Safe to run again.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ops\scripts\setup.ps1"
where uv >nul 2>nul || (echo. & echo uv is not installed: double-click INSTALL-TOOLS.cmd first.)
where uv >nul 2>nul && (
  echo.
  echo Running tests...
  uv run pytest -q
)
echo.
echo Leave this window open so Claude can read it, or press a key to close.
pause
