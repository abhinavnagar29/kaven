<#
.SYNOPSIS
  One-time TRAVO setup on Windows 11. Safe to re-run.
.DESCRIPTION
  Checks prerequisites, creates the data folder outside the repo, creates .env with a
  random database password, and installs Python dependencies with uv.
  Run from the repo root:  powershell -ExecutionPolicy Bypass -File ops\scripts\setup.ps1
#>
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Set-Location $Root

function Test-Cmd([string]$Name) { [bool](Get-Command $Name -ErrorAction SilentlyContinue) }

Write-Host "`n== TRAVO setup ==" -ForegroundColor Cyan
$missing = @()
foreach ($c in @(
    @{ Name = 'git';        Hint = 'winget install --id Git.Git -e' },
    @{ Name = 'uv';         Hint = 'winget install --id astral-sh.uv -e' },
    @{ Name = 'docker';     Hint = 'Install Docker Desktop (WSL2 backend): winget install --id Docker.DockerDesktop -e' },
    @{ Name = 'nvidia-smi'; Hint = 'Install the latest NVIDIA Game Ready or Studio driver for the GTX 1650' }
)) {
    if (Test-Cmd $c.Name) { Write-Host ("  [ok]      {0}" -f $c.Name) -ForegroundColor Green }
    else { Write-Host ("  [missing] {0}  ->  {1}" -f $c.Name, $c.Hint) -ForegroundColor Yellow; $missing += $c.Name }
}

if (Test-Cmd 'nvidia-smi') {
    $gpu = & nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
    Write-Host "  GPU: $gpu"
}

# .env with a generated password (never committed)
if (-not (Test-Path '.env')) {
    $bytes = New-Object byte[] 24
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $pw = [Convert]::ToBase64String($bytes) -replace '[+/=]', 'x'
    $text = (Get-Content '.env.example' -Raw) -replace 'TRAVO_DB_PASSWORD=change-me', "TRAVO_DB_PASSWORD=$pw"
    # Write UTF-8 without a byte-order mark: Docker Compose and python-dotenv both expect plain UTF-8.
    [System.IO.File]::WriteAllText((Join-Path $Root '.env'), $text, (New-Object System.Text.UTF8Encoding $false))
    Write-Host "  Created .env with a random database password." -ForegroundColor Green
} else {
    Write-Host "  .env already exists, leaving it unchanged."
}

# Data folder outside the repo
$envLine = Select-String -Path '.env' -Pattern '^TRAVO_DATA_DIR=(.+)$' | Select-Object -First 1
$DataDir = if ($envLine) { $envLine.Matches[0].Groups[1].Value.Trim() } else { Join-Path (Split-Path $Root -Parent) 'TRAVO-data' }
foreach ($sub in @('', 'models', 'llama.cpp', 'backups', 'logs')) {
    $p = Join-Path $DataDir $sub
    if (-not (Test-Path $p)) { New-Item -ItemType Directory -Path $p | Out-Null }
}
Write-Host "  Data folder: $DataDir"

if (Test-Cmd 'uv') {
    Write-Host "`nInstalling Python dependencies (uv sync)..."
    & uv sync
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }
}

Write-Host "`n== Next steps ==" -ForegroundColor Cyan
if ($missing.Count) { Write-Host "  1. Install what is marked [missing] above, then re-run this script." -ForegroundColor Yellow }
Write-Host "  - Download llama.cpp (see docs\setup-windows.md, step 4) into: $(Join-Path $DataDir 'llama.cpp')"
Write-Host "  - Download a model with ops\scripts\get-model.ps1"
Write-Host "  - Start the database:  ops\scripts\start-db.ps1"
Write-Host "  - Start the model:     ops\scripts\start-model.ps1"
Write-Host "  - Start the API:       ops\scripts\start-api.ps1"
