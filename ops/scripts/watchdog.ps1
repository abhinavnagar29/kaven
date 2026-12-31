<#
.SYNOPSIS
  Keep the TRAVO model server and API running: restart either one if it dies or stops answering (ADR 025).
.DESCRIPTION
  Starts the model server (real llama-server, or the stub if no real model file is set up) and the API,
  then polls each one's /health every -IntervalSec. A process that exited, or one that fails health checks
  for -MissThreshold checks in a row, is killed (whole process tree) and restarted. Restarts are capped at
  -MaxRestarts within any -WindowMinutes window per process, so a process that is broken in a way a restart
  can't fix does not loop forever -- past the cap the watchdog stops trying that one and keeps logging, so
  you still get the other one and a clear reason in the log.
  Run this instead of start-model.ps1 + start-api.ps1 in separate windows. Start the database first
  (start-db.ps1 / RUN-TRAVO.cmd does this). Ctrl+C stops both children cleanly.
.PARAMETER GpuLayers / Context
  Passed through to the real model server, same meaning as in start-model.ps1.
#>
param(
    [int]$GpuLayers = 99,
    [int]$Context = 8192,
    [int]$IntervalSec = 15,
    [int]$MissThreshold = 3,
    [int]$MaxRestarts = 5,
    [int]$WindowMinutes = 10
)
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Set-Location $Root
$envFile = Join-Path $Root '.env'
function Get-EnvValue([string]$Key) {
    $m = Select-String -Path $envFile -Pattern "^$Key=(.+)$" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($m) { $m.Matches[0].Groups[1].Value.Trim() } else { $null }
}

$DataDir = Get-EnvValue 'TRAVO_DATA_DIR'
if (-not $DataDir) { $DataDir = '..\TRAVO-data' }
$LogDir = Join-Path $DataDir 'logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$WatchdogLogFile = Join-Path $LogDir 'watchdog.log'

function Write-WatchdogLog([string]$Message) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Write-Host $line
    Add-Content -Path $WatchdogLogFile -Value $line
}

# ---------- model server (real model, falling back to the stub, same choice RUN-TRAVO.cmd makes) ----------

$ModelFile = Get-EnvValue 'TRAVO_MODEL_FILE'
if (-not $ModelFile) { $ModelFile = 'qwen3.5-4b-q4_k_m.gguf' }
$ModelPath = Join-Path (Join-Path $DataDir 'models') $ModelFile
$ModelPort = 8080
$ModelLog = Join-Path $LogDir 'model-server.log'
$UseRealModel = Test-Path $ModelPath

if ($UseRealModel) {
    $Server = Get-EnvValue 'TRAVO_LLAMA_SERVER'
    if (-not $Server -or -not (Test-Path $Server)) { throw "llama-server.exe not found at '$Server'. See docs\setup-windows.md, step 4." }
    # Vulkan build on this laptop (AMD iGPU + GTX 1650): load only the NVIDIA driver. Harmless for CUDA builds.
    $env:VK_LOADER_DRIVERS_SELECT = '*nv*'
    $env:VK_LOADER_LAYERS_DISABLE = '~implicit~'
    $ModelGraceSec = 60  # GGUF load + VRAM upload takes a while; don't count misses before this
} else {
    Write-WatchdogLog "No model file at $ModelPath -- using the rule-based stub (see docs\setup-windows.md step 5)."
    $ModelGraceSec = 10
}

function Start-ModelServer {
    if ($UseRealModel) {
        Write-WatchdogLog "Starting model server on port $ModelPort (model: $ModelFile)..."
        # Start-Process does not quote array elements itself, so a path containing a space (e.g. "My Files")
        # must carry its own embedded quotes or it gets split into two arguments.
        Start-Process -FilePath $Server `
            -ArgumentList @('-m', "`"$ModelPath`"", '--host', '127.0.0.1', '--port', $ModelPort, '-c', $Context, '-ngl', $GpuLayers, '--jinja') `
            -RedirectStandardOutput $ModelLog -RedirectStandardError "$ModelLog.err" -WindowStyle Hidden -PassThru
    } else {
        Write-WatchdogLog "Starting stub model server on port $ModelPort..."
        Start-Process -FilePath 'uv' -ArgumentList @('run', 'python', 'ops\scripts\stub_model_server.py') `
            -RedirectStandardOutput $ModelLog -RedirectStandardError "$ModelLog.err" -WindowStyle Hidden -PassThru
    }
}

# ---------- API ----------

$ApiHostAddr = Get-EnvValue 'TRAVO_API_HOST'
if (-not $ApiHostAddr) { $ApiHostAddr = '127.0.0.1' }
$ApiPort = Get-EnvValue 'TRAVO_API_PORT'
if (-not $ApiPort) { $ApiPort = 8000 }
if ($ApiHostAddr -ne '127.0.0.1' -and -not (Get-EnvValue 'TRAVO_AUTH_PASSWORD')) {
    throw "TRAVO_API_HOST is '$ApiHostAddr' (not localhost-only) but TRAVO_AUTH_PASSWORD is empty in .env. " +
          "Set a password first: anyone on your network could otherwise use TRAVO, agent included, with no check at all."
}
$CertFile = Get-EnvValue 'TRAVO_TLS_CERT_FILE'
$KeyFile  = Get-EnvValue 'TRAVO_TLS_KEY_FILE'
$UseHttps = [bool]($CertFile -and $KeyFile -and (Test-Path $CertFile) -and (Test-Path $KeyFile))
$ApiLog = Join-Path $LogDir 'api.log'
$ApiGraceSec = 20

function Start-Api {
    $scheme = if ($UseHttps) { 'https' } else { 'http' }
    Write-WatchdogLog "Starting API on ${scheme}://${ApiHostAddr}:${ApiPort}..."
    $uvArgs = @('run', 'uvicorn', 'api.main:app', '--host', $ApiHostAddr, '--port', $ApiPort)
    if ($UseHttps) { $uvArgs += @('--ssl-certfile', "`"$CertFile`"", '--ssl-keyfile', "`"$KeyFile`"") }
    Start-Process -FilePath 'uv' -ArgumentList $uvArgs `
        -RedirectStandardOutput $ApiLog -RedirectStandardError "$ApiLog.err" -WindowStyle Hidden -PassThru
}

# ---------- health checks ----------

if ($UseHttps -and $PSVersionTable.PSVersion.Major -lt 6) {
    # Windows PowerShell 5.1 has no -SkipCertificateCheck; trust our own self-signed cert for this check only.
    Add-Type @"
        using System.Net;
        using System.Security.Cryptography.X509Certificates;
        public class TravoTrustAllCerts : ICertificatePolicy {
            public bool CheckValidationResult(ServicePoint sp, X509Certificate cert, WebRequest req, int problem) { return true; }
        }
"@
    [System.Net.ServicePointManager]::CertificatePolicy = New-Object TravoTrustAllCerts
}

function Test-ServiceHealth([string]$Url) {
    try {
        if ($PSVersionTable.PSVersion.Major -ge 6) {
            $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5 -SkipCertificateCheck -ErrorAction Stop
        } else {
            $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
        }
        return $r.StatusCode -eq 200
    } catch {
        return $false
    }
}

$ModelHealthUrl = "http://127.0.0.1:$ModelPort/health"
$ApiHealthHost = if ($ApiHostAddr -eq '0.0.0.0') { '127.0.0.1' } else { $ApiHostAddr }
$ApiHealthUrl = "$(if ($UseHttps) {'https'} else {'http'})://${ApiHealthHost}:${ApiPort}/health"

function Test-RestartBudget($RestartTimes) {
    $cutoff = (Get-Date).AddMinutes(-$WindowMinutes)
    while ($RestartTimes.Count -gt 0 -and $RestartTimes[0] -lt $cutoff) { $RestartTimes.RemoveAt(0) }
    return $RestartTimes.Count -lt $MaxRestarts
}

function Stop-Tree($Proc) {
    if ($Proc -and -not $Proc.HasExited) { taskkill /PID $Proc.Id /T /F *> $null }
}

# ---------- main loop ----------

$modelProc = Start-ModelServer
$modelStarted = Get-Date
$apiProc = Start-Api
$apiStarted = Get-Date
$modelRestarts = New-Object System.Collections.Generic.List[datetime]
$apiRestarts = New-Object System.Collections.Generic.List[datetime]
$modelMisses = 0
$apiMisses = 0
$modelGivenUp = $false
$apiGivenUp = $false

Write-WatchdogLog "Watchdog running. Model PID $($modelProc.Id), API PID $($apiProc.Id). Ctrl+C to stop both."

try {
    while ($true) {
        Start-Sleep -Seconds $IntervalSec

        # --- model server ---
        if ($modelProc.HasExited) {
            Write-WatchdogLog "Model server process exited (code $($modelProc.ExitCode))."
            $modelMisses = $MissThreshold
        } elseif (((Get-Date) - $modelStarted).TotalSeconds -lt $ModelGraceSec) {
            # still starting up; don't count misses yet
        } elseif (Test-ServiceHealth $ModelHealthUrl) {
            $modelMisses = 0
        } else {
            $modelMisses++
            Write-WatchdogLog "Model health check failed ($modelMisses/$MissThreshold)."
        }
        if ($modelMisses -ge $MissThreshold) {
            Stop-Tree $modelProc
            if (Test-RestartBudget $modelRestarts) {
                $modelRestarts.Add((Get-Date))
                $modelProc = Start-ModelServer
                $modelStarted = Get-Date
                $modelMisses = 0
            } elseif (-not $modelGivenUp) {
                $modelGivenUp = $true
                Write-WatchdogLog "Model server restarted $MaxRestarts times in $WindowMinutes minutes. Giving up -- check $ModelLog.err."
            }
        }

        # --- API ---
        if ($apiProc.HasExited) {
            Write-WatchdogLog "API process exited (code $($apiProc.ExitCode))."
            $apiMisses = $MissThreshold
        } elseif (((Get-Date) - $apiStarted).TotalSeconds -lt $ApiGraceSec) {
            # still starting up
        } elseif (Test-ServiceHealth $ApiHealthUrl) {
            $apiMisses = 0
        } else {
            $apiMisses++
            Write-WatchdogLog "API health check failed ($apiMisses/$MissThreshold)."
        }
        if ($apiMisses -ge $MissThreshold) {
            Stop-Tree $apiProc
            if (Test-RestartBudget $apiRestarts) {
                $apiRestarts.Add((Get-Date))
                $apiProc = Start-Api
                $apiStarted = Get-Date
                $apiMisses = 0
            } elseif (-not $apiGivenUp) {
                $apiGivenUp = $true
                Write-WatchdogLog "API restarted $MaxRestarts times in $WindowMinutes minutes. Giving up -- check $ApiLog.err."
            }
        }
    }
} finally {
    Write-WatchdogLog "Watchdog stopping: shutting down model server and API."
    Stop-Tree $modelProc
    Stop-Tree $apiProc
}
