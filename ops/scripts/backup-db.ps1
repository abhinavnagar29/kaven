<#
.SYNOPSIS
  Dump the TRAVO database to TRAVO_DATA_DIR\backups with a timestamp (PostgreSQL custom format).
.NOTES
  Keep the backups folder on an encrypted drive (see docs\setup-windows.md).
  Restore with: pg_restore -U travo -d travo --clean <file>  (inside the db container)
#>
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$envFile = Join-Path $Root '.env'
$compose = Join-Path $Root 'ops\compose.yaml'
function Get-EnvValue([string]$Key) {
    $m = Select-String -Path $envFile -Pattern "^$Key=(.+)$" | Select-Object -First 1
    if ($m) { $m.Matches[0].Groups[1].Value.Trim() } else { $null }
}
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$Out = Join-Path (Join-Path (Get-EnvValue 'TRAVO_DATA_DIR') 'backups') "travo-$stamp.dump"
$user = Get-EnvValue 'TRAVO_DB_USER'; $db = Get-EnvValue 'TRAVO_DB_NAME'

& docker compose -f $compose --env-file $envFile exec -T db pg_dump -U $user -d $db -Fc -f "/tmp/travo-$stamp.dump"
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed" }
& docker compose -f $compose --env-file $envFile cp "db:/tmp/travo-$stamp.dump" $Out
if ($LASTEXITCODE -ne 0) { throw "copying the dump out of the container failed" }
& docker compose -f $compose --env-file $envFile exec -T db rm -f "/tmp/travo-$stamp.dump" | Out-Null
Write-Host "Backup written: $Out" -ForegroundColor Green
