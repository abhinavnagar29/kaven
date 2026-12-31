<#
.SYNOPSIS
  The "TRAVO" desktop shortcut's target: starts everything TRAVO needs (database, model, API), then opens the Control Centre in a browser.
.DESCRIPTION
  Asks for TRAVO's password first. The
  "Stop TRAVO" shortcut finds these processes later by which port they're listening on (8000, 8080),
  not by a saved process id -- a saved id would be for the PowerShell wrapper this script launches
  each server through, not the actual uvicorn/llama-server process underneath it, and killing only
  the wrapper would leave the real server running orphaned.
#>
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Set-Location $Root

try {
    Add-Type -Name Console -Namespace Win32QuickEdit -MemberDefinition '
        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern System.IntPtr GetStdHandle(int nStdHandle);
        [DllImport("kernel32.dll")]
        public static extern bool GetConsoleMode(System.IntPtr hConsoleHandle, out uint lpMode);
        [DllImport("kernel32.dll")]
        public static extern bool SetConsoleMode(System.IntPtr hConsoleHandle, uint dwMode);
    ' -ErrorAction Stop
    $handle = [Win32QuickEdit.Console]::GetStdHandle(-10)
    [uint32]$mode = 0
    [Win32QuickEdit.Console]::GetConsoleMode($handle, [ref]$mode) | Out-Null
    $mode = ($mode -band (-bnot 0x0040)) -bor 0x0080
    [Win32QuickEdit.Console]::SetConsoleMode($handle, $mode) | Out-Null
} catch {}

$securePassword = Read-Host "TRAVO password" -AsSecureString
$bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
try {
    $plainPassword = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
} finally {
    [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
$checkOutput = $plainPassword | uv run python ops\scripts\check_password.py
$ok = $LASTEXITCODE -eq 0
Remove-Variable plainPassword -ErrorAction SilentlyContinue
if (-not $ok) {
    Write-Host "Wrong password." -ForegroundColor Red
    Read-Host "Press Enter to close" | Out-Null
    exit 1
}

$envFile = Join-Path $Root '.env'
function Get-EnvValue([string]$Key, [string]$Default = $null) {
    $m = Select-String -Path $envFile -Pattern "^$Key=(.+)$" | Select-Object -First 1
    if ($m) { $m.Matches[0].Groups[1].Value.Trim() } else { $Default }
}
$DataDir = Get-EnvValue 'TRAVO_DATA_DIR'

Write-Host "Starting database..." -ForegroundColor Cyan
& .\ops\scripts\start-db.ps1

Write-Host "Starting model server..." -ForegroundColor Cyan
Start-Process -FilePath "powershell.exe" `
    -ArgumentList '-NoProfile', '-Command', "& '$Root\ops\scripts\start-model.ps1'" `
    -WindowStyle Hidden | Out-Null

Write-Host "Starting API server..." -ForegroundColor Cyan
Start-Process -FilePath "powershell.exe" `
    -ArgumentList '-NoProfile', '-Command', "& '$Root\ops\scripts\start-api.ps1'" `
    -WindowStyle Hidden | Out-Null

Write-Host "Waiting for the API to come up..." -ForegroundColor DarkGray
# TRAVO_API_HOST can be 0.0.0.0 (ADR 026, for future phone/LAN access) -- that's a valid bind address
# for the server but not something a client can connect *to*; a client always reaches a server bound
# to 0.0.0.0 via 127.0.0.1 instead, which is what both the health check and the browser below must
# use regardless of what the server itself bound to.
$Port = Get-EnvValue 'TRAVO_API_PORT' '8000'
# Same check start-api.ps1 itself uses: HTTPS only when both cert and key files actually exist (ADR
# 026) -- checking plain http against an HTTPS-only server gets an empty-reply error, not a 200, which
# would make this script wrongly report "didn't come up" even when the server is working fine.
$CertFile = Get-EnvValue 'TRAVO_TLS_CERT_FILE'
$KeyFile  = Get-EnvValue 'TRAVO_TLS_KEY_FILE'
$Scheme = 'http'
if ($CertFile -and $KeyFile -and (Test-Path $CertFile) -and (Test-Path $KeyFile)) { $Scheme = 'https' }
$healthUrl = "${Scheme}://127.0.0.1:${Port}/health"
if ($Scheme -eq 'https') {
    # -SkipCertificateCheck is PowerShell 7+ only; this is the equivalent that also works on Windows
    # PowerShell 5.1, needed because the cert here is self-signed (ADR 026, local use only).
    if (-not ("TrustAllCertsPolicy" -as [type])) {
        Add-Type @"
using System.Net;
using System.Security.Cryptography.X509Certificates;
public class TrustAllCertsPolicy : ICertificatePolicy {
    public bool CheckValidationResult(ServicePoint sp, X509Certificate cert, WebRequest req, int problem) { return true; }
}
"@
    }
    [System.Net.ServicePointManager]::CertificatePolicy = New-Object TrustAllCertsPolicy
}
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    try {
        $r = Invoke-WebRequest -Uri $healthUrl -TimeoutSec 2 -UseBasicParsing
        if ($r.StatusCode -eq 200) { $ready = $true; break }
    } catch {}
}
$url = "${Scheme}://127.0.0.1:${Port}/"
if ($ready) {
    Write-Host "TRAVO is up: $url" -ForegroundColor Green
    $opened = $false
    try {
        Start-Process $url -ErrorAction Stop
        $opened = $true
    } catch {
        # No default browser association registered for Start-Process's own URL-launch mechanism --
        # explorer.exe handles URLs through a different path (the shell's own "open" verb) that often
        # still works even when Start-Process's doesn't.
        try {
            Start-Process "explorer.exe" -ArgumentList $url -ErrorAction Stop
            $opened = $true
        } catch {}
    }
    if (-not $opened) {
        # Not fatal either way -- the servers are already up regardless; just open the link yourself.
        Write-Host "(couldn't open a browser automatically -- open $url yourself)" -ForegroundColor Yellow
    }
} else {
    Write-Host "API didn't come up in time -- check TRAVO-data\logs for errors." -ForegroundColor Red
}

Write-Host "`nThis window can be closed; the servers keep running in the background."
Write-Host "Use the 'Stop TRAVO' shortcut to shut them down." -ForegroundColor DarkGray
Read-Host "Press Enter to close this window" | Out-Null
