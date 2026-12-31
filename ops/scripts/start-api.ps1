<#
.SYNOPSIS
  Start the TRAVO API, on 127.0.0.1:8000 unless TRAVO_API_HOST/TRAVO_API_PORT say otherwise (ADR 021).
.PARAMETER Dev
  Auto-reload on code changes. On Windows the reloader sometimes keeps serving the old code while the
  Control Centre is open, so it is off by default: restart this window after changing code.
#>
param([switch]$Dev)
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Set-Location $Root
$envFile = Join-Path $Root '.env'
function Get-EnvValue([string]$Key) {
    $m = Select-String -Path $envFile -Pattern "^$Key=(.+)$" | Select-Object -First 1
    if ($m) { $m.Matches[0].Groups[1].Value.Trim() } else { $null }
}
$HostAddr = Get-EnvValue 'TRAVO_API_HOST'
if (-not $HostAddr) { $HostAddr = '127.0.0.1' }
$Port = Get-EnvValue 'TRAVO_API_PORT'
if (-not $Port) { $Port = 8000 }
if ($HostAddr -ne '127.0.0.1' -and -not (Get-EnvValue 'TRAVO_AUTH_PASSWORD')) {
    throw "TRAVO_API_HOST is '$HostAddr' (not localhost-only) but TRAVO_AUTH_PASSWORD is empty in .env. " +
          "Set a password first: anyone on your network could otherwise use TRAVO, agent included, with no check at all."
}

$extra = @()
if ($Dev) { $extra += '--reload' }

# HTTPS for phone/LAN access (ADR 026): generate with ops\scripts\make_cert.py, then set these in .env.
$CertFile = Get-EnvValue 'TRAVO_TLS_CERT_FILE'
$KeyFile  = Get-EnvValue 'TRAVO_TLS_KEY_FILE'
$Scheme = 'http'
if ($CertFile -and $KeyFile -and (Test-Path $CertFile) -and (Test-Path $KeyFile)) {
    $extra += @('--ssl-certfile', $CertFile, '--ssl-keyfile', $KeyFile)
    $Scheme = 'https'
}

Write-Host "Starting TRAVO API on ${Scheme}://${HostAddr}:${Port}"
& uv run uvicorn api.main:app --host $HostAddr --port $Port @extra
