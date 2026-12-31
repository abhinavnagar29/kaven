<#
.SYNOPSIS
  The "Stop TRAVO" desktop shortcut's target: shuts down the model server, the API server, and the
  database that "start_travo.ps1" started.
.DESCRIPTION
  Finds each server by the port it actually listens on (8080 model, 8000 API by default) rather than a
  saved process id -- a saved id would name the PowerShell wrapper start_travo.ps1 launched each
  server through, not the real uvicorn/llama-server process underneath it. Stopping only the wrapper
  would leave the real server running, orphaned.
#>
$ErrorActionPreference = 'Continue'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Set-Location $Root
$envFile = Join-Path $Root '.env'
function Get-EnvValue([string]$Key, [string]$Default = $null) {
    $m = Select-String -Path $envFile -Pattern "^$Key=(.+)$" | Select-Object -First 1
    if ($m) { $m.Matches[0].Groups[1].Value.Trim() } else { $Default }
}

function Stop-ByPort([int]$Port, [string]$Label) {
    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if (-not $conns) {
        Write-Host "$Label (port $Port) is not running." -ForegroundColor DarkGray
        return
    }
    foreach ($c in $conns) {
        try {
            Stop-Process -Id $c.OwningProcess -Force -ErrorAction Stop
            Write-Host "Stopped $Label (port $Port, pid $($c.OwningProcess))." -ForegroundColor Green
        } catch {
            Write-Host "Could not stop $Label (pid $($c.OwningProcess)): $_" -ForegroundColor Red
        }
    }
}

$ApiPort = [int](Get-EnvValue 'TRAVO_API_PORT' '8000')
$ModelPort = 8080  # start-model.ps1's own default; not read from .env since it isn't stored there

Stop-ByPort -Port $ApiPort -Label "API server"
Stop-ByPort -Port $ModelPort -Label "Model server"

Write-Host "Stopping database..." -ForegroundColor Cyan
& .\ops\scripts\stop-db.ps1

Write-Host "`nTRAVO is stopped." -ForegroundColor DarkGray
Read-Host "Press Enter to close this window" | Out-Null
