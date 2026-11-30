param(
    [int]$Port = 8066,
    [string]$Device = 'Vulkan0',
    [int]$ContextSize = 4096
)
$ErrorActionPreference = 'Stop'
$runner = Join-Path $PSScriptRoot 'runtime\llama\llama-server.exe'
$model = Join-Path $PSScriptRoot 'models\Qwen3.5-9B-Q4_K_M.gguf'
if (!(Test-Path -LiteralPath $runner) -or !(Test-Path -LiteralPath $model)) {
    throw 'Install the pinned model and runtime using scripts/fetch_model.py.'
}
$settings = @('--model', $model, '--alias', 'energy-local', '--host', '127.0.0.1', '--port', $Port,
    '--device', $Device, '--ctx-size', $ContextSize, '--parallel', '1', '--fit', 'on',
    '--fit-target', '768', '--batch-size', '256', '--ubatch-size', '128', '--reasoning', 'off')
& $runner @settings
exit $LASTEXITCODE
