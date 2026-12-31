<#
.SYNOPSIS
  Download a GGUF model file and verify its SHA-256 before keeping it.
.EXAMPLE
  ops\scripts\get-model.ps1 -Url "<file URL from the publisher's Hugging Face page>" `
      -Sha256 "<SHA-256 shown on that file's page>" -FileName qwen3.5-4b-q4_k_m.gguf
.NOTES
  Only download from the model publisher's official repository. Record the hash in brain\models.yaml.
#>
param(
    [Parameter(Mandatory)] [string]$Url,
    [Parameter(Mandatory)] [string]$Sha256,
    [Parameter(Mandatory)] [string]$FileName
)
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$envLine = Select-String -Path (Join-Path $Root '.env') -Pattern '^TRAVO_DATA_DIR=(.+)$' | Select-Object -First 1
if (-not $envLine) { throw "TRAVO_DATA_DIR not found in .env. Run setup.ps1 first." }
$ModelsDir = Join-Path $envLine.Matches[0].Groups[1].Value.Trim() 'models'
$Out = Join-Path $ModelsDir $FileName
$Tmp = "$Out.part"

if (-not $Url.StartsWith('https://')) { throw "Refusing non-HTTPS URL." }

Write-Host "Downloading to $Tmp ..."
$ProgressPreference = 'SilentlyContinue'   # makes Invoke-WebRequest much faster on Windows PowerShell
Invoke-WebRequest -Uri $Url -OutFile $Tmp

$actual = (Get-FileHash -Algorithm SHA256 -Path $Tmp).Hash.ToLowerInvariant()
if ($actual -ne $Sha256.ToLowerInvariant()) {
    Remove-Item $Tmp -Force
    throw "SHA-256 mismatch. Expected $Sha256, got $actual. File deleted."
}
Move-Item -Force $Tmp $Out
Write-Host "Verified and saved: $Out" -ForegroundColor Green
Write-Host "Now record sha256: $actual in brain\models.yaml"
