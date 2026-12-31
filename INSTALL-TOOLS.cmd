@echo off
rem Installs the tools TRAVO needs, using winget (built into Windows 11). Skips anything already installed.
rem Windows may ask you to accept winget's terms and to approve admin prompts (Docker Desktop needs one).
echo.
echo == Installing TRAVO tools ==
call :ensure git   Git.Git
call :ensure uv    astral-sh.uv
call :ensure docker Docker.DockerDesktop
echo.
where nvidia-smi >nul 2>nul && (echo [ok] NVIDIA driver & nvidia-smi --query-gpu=name,driver_version --format=csv,noheader) || echo [!] NVIDIA driver not found: install the latest GTX 1650 driver from nvidia.com
echo.
echo Done. If Docker Desktop was just installed, restart the PC, open Docker Desktop once, then run START-HERE.cmd.
echo Otherwise close this window and double-click START-HERE.cmd.
pause
exit /b

:ensure
where %1 >nul 2>nul && (echo [ok] %1 already installed & exit /b)
echo [..] installing %1 ...
winget install --id %2 -e --source winget
exit /b
