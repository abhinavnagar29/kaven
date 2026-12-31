<#
.SYNOPSIS
  Windows Firewall rule: block all outbound traffic from llama-server.exe. Run as Administrator.
.NOTES
  llama-server only needs to listen on 127.0.0.1, so it never needs to reach the internet.
  Remove with:  Remove-NetFirewallRule -DisplayName 'TRAVO - block llama-server outbound'
#>
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$m = Select-String -Path (Join-Path $Root '.env') -Pattern '^TRAVO_LLAMA_SERVER=(.+)$' | Select-Object -First 1
$Server = $m.Matches[0].Groups[1].Value.Trim()
if (-not (Test-Path $Server)) { throw "llama-server.exe not found at $Server" }
$name = 'TRAVO - block llama-server outbound'
Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $name -Direction Outbound -Program $Server -Action Block -Profile Any | Out-Null
Write-Host "Outbound traffic from $Server is now blocked." -ForegroundColor Green
