<# Start the stand-in model server on 127.0.0.1:8080 (no GPU or model needed). For UI/API development only. #>
$ErrorActionPreference = 'Stop'
Set-Location (Resolve-Path (Join-Path $PSScriptRoot '..\..'))
Write-Host "Stub model server on 127.0.0.1:8080. It is NOT a model: answers are rule-based." -ForegroundColor Yellow
& uv run python ops\scripts\stub_model_server.py
