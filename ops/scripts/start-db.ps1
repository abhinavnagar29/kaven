<#
.SYNOPSIS
  Start TRAVO's PostgreSQL, then apply migrations.
.DESCRIPTION
  Uses the portable PostgreSQL in TRAVO-data\postgresql when it is there (ADR 010): no admin rights, no service,
  no Docker, data in TRAVO-data\pgdata, listening on 127.0.0.1 only. Otherwise falls back to Docker Compose.
  The first run creates the database cluster with the password from .env. Safe to re-run.
#>
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Set-Location $Root
$envFile = Join-Path $Root '.env'
function Get-EnvValue([string]$Key, [string]$Default = $null) {
    $m = Select-String -Path $envFile -Pattern "^$Key=(.+)$" | Select-Object -First 1
    if ($m) { $m.Matches[0].Groups[1].Value.Trim() } else { $Default }
}
$DataDir = Get-EnvValue 'TRAVO_DATA_DIR'
$PgBin   = Join-Path $DataDir 'postgresql\bin'

if (Test-Path (Join-Path $PgBin 'pg_ctl.exe')) {
    $User = Get-EnvValue 'TRAVO_DB_USER' 'travo'
    $Pw   = Get-EnvValue 'TRAVO_DB_PASSWORD'
    $Name = Get-EnvValue 'TRAVO_DB_NAME' 'travo'
    $Port = Get-EnvValue 'TRAVO_DB_PORT' '5432'
    if (-not $Pw) { throw "Set TRAVO_DB_PASSWORD in .env" }
    $PgData = Join-Path $DataDir 'pgdata'
    $Log    = Join-Path $DataDir 'logs\postgres.log'
    $env:PGPASSWORD = $Pw

    if (-not (Test-Path (Join-Path $PgData 'PG_VERSION'))) {
        Write-Host "Creating the database cluster in $PgData ..."
        $pwFile = [System.IO.Path]::GetTempFileName()
        try {
            [System.IO.File]::WriteAllText($pwFile, $Pw, (New-Object System.Text.UTF8Encoding $false))
            & (Join-Path $PgBin 'initdb.exe') -D $PgData -U $User --pwfile=$pwFile --auth=scram-sha-256 `
                --encoding=UTF8 --locale-provider=builtin --builtin-locale=C.UTF-8 --locale=C
            if ($LASTEXITCODE -ne 0) { throw "initdb failed" }
        } finally { Remove-Item $pwFile -Force -ErrorAction SilentlyContinue }
    }

    & (Join-Path $PgBin 'pg_ctl.exe') status -D $PgData *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Starting PostgreSQL on 127.0.0.1:$Port ..."
        # Started via Start-Process, not "&", so postgres.exe gets its own console instead of
        # inheriting this script's -- found live: postgres kept dying with "client backend was
        # terminated by exception 0xC000013A" (Windows' Ctrl+C/console-close signal) a while after
        # the launching window (the "TRAVO" shortcut) was closed, even though that window said it was
        # safe to close. "&" runs pg_ctl, and the postgres.exe it spawns, as children sharing this
        # console, so a close/Ctrl+C event sent to this console reaches them too.
        # Each path argument is wrapped in its own explicit quotes -- Start-Process's -ArgumentList
        # does NOT reliably quote array elements containing spaces on its own (found live: with
        # TRAVO-data's path containing "My Files", pg_ctl saw "My" and "Files\...\pgdata" as two separate
        # arguments and refused to start, failing silently with nothing in postgres.log).
        # Not -Wait: pg_ctl's own -w flag already blocks internally until ready, and combining that
        # with Start-Process's -Wait on a hidden window was unreliable (hung well past pg_ctl's own
        # completion in testing) -- polling pg_ctl status ourselves avoids depending on that.
        Start-Process -FilePath (Join-Path $PgBin 'pg_ctl.exe') `
            -ArgumentList @('start', '-D', "`"$PgData`"", '-l', "`"$Log`"", '-w', '-o', "`"-h 127.0.0.1 -p $Port`"") `
            -WindowStyle Hidden | Out-Null
        $ready = $false
        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Seconds 1
            & (Join-Path $PgBin 'pg_ctl.exe') status -D $PgData *> $null
            if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        }
        if (-not $ready) { throw "PostgreSQL did not start. See $Log" }
    } else { Write-Host "PostgreSQL is already running." }

    $exists = & (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p $Port -U $User -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$Name'"
    if ($exists -ne '1') {
        & (Join-Path $PgBin 'createdb.exe') -h 127.0.0.1 -p $Port -U $User $Name
        if ($LASTEXITCODE -ne 0) { throw "createdb failed" }
        Write-Host "Created database $Name."
    }
    Remove-Item Env:PGPASSWORD
} else {
    & docker compose -f ops\compose.yaml --env-file .env up -d --wait
    if ($LASTEXITCODE -ne 0) { throw "docker compose failed. Is Docker Desktop running?" }
}

Write-Host "Database is up on 127.0.0.1. Applying migrations..."
& uv run alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw "Migrations failed." }
Write-Host "Database ready." -ForegroundColor Green
