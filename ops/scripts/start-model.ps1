<#
.SYNOPSIS
  Start llama-server on 127.0.0.1 with a local GGUF model.
.PARAMETER GpuLayers
  Layers to put on the GTX 1650. Start at 99 (all) for the 2B model; for the 4B, lower it
  (e.g. 24) if you see out-of-memory errors. Tune in Milestone 1, step 2.
.EXAMPLE
  ops\scripts\start-model.ps1 -Model qwen3.5-4b-q4_k_m.gguf -GpuLayers 24 -Context 8192
#>
param(
    [string]$Model = '',
    [int]$GpuLayers = 99,
    [int]$Context = 8192,
    [int]$Port = 8080
)
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$envFile = Join-Path $Root '.env'
function Get-EnvValue([string]$Key) {
    $m = Select-String -Path $envFile -Pattern "^$Key=(.+)$" | Select-Object -First 1
    if ($m) { $m.Matches[0].Groups[1].Value.Trim() } else { $null }
}
$DataDir = Get-EnvValue 'TRAVO_DATA_DIR'
if (-not $Model) { $Model = Get-EnvValue 'TRAVO_MODEL_FILE' }   # a fine-tuned GGUF is just another file here
if (-not $Model) { $Model = 'qwen3.5-4b-q4_k_m.gguf' }
$Server = Get-EnvValue 'TRAVO_LLAMA_SERVER'
if (-not $Server -or -not (Test-Path $Server)) { throw "llama-server.exe not found at '$Server'. See docs\setup-windows.md, step 4." }
$ModelPath = Join-Path (Join-Path $DataDir 'models') $Model
if (-not (Test-Path $ModelPath)) { throw "Model not found: $ModelPath. Use ops\scripts\get-model.ps1." }

# Vulkan build on this laptop (AMD iGPU + GTX 1650): the AMD driver and the graphics-switching layers make Vulkan
# start-up hang. Load only the NVIDIA driver and no implicit layers. Harmless for CUDA builds.
$env:VK_LOADER_DRIVERS_SELECT = '*nv*'
$env:VK_LOADER_LAYERS_DISABLE = '~implicit~'

Write-Host "Starting llama-server on 127.0.0.1:$Port  (model: $Model, gpu layers: $GpuLayers, context: $Context)"
& $Server -m $ModelPath --host 127.0.0.1 --port $Port -c $Context -ngl $GpuLayers --jinja
