<# Stop TRAVO's portable PostgreSQL (or the Docker container if that is what runs). #>
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$m = Select-String -Path (Join-Path $Root '.env') -Pattern '^TRAVO_DATA_DIR=(.+)$' | Select-Object -First 1
$DataDir = $m.Matches[0].Groups[1].Value.Trim()
$PgCtl = Join-Path $DataDir 'postgresql\bin\pg_ctl.exe'
if (Test-Path $PgCtl) {
    & $PgCtl stop -D (Join-Path $DataDir 'pgdata') -m fast
} else {
    Set-Location $Root
    & docker compose -f ops\compose.yaml --env-file .env stop
}
