param(
    [string]$Python = 'D:\Anaconda3\envs\ai_scientist\python.exe',
    [switch]$Smoke,
    [switch]$WaitForBase
)
$ErrorActionPreference = 'Stop'
$env:PYTHONPATH = Join-Path $PSScriptRoot 'runtime\py311'
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
$env:HF_HUB_OFFLINE = '1'
$env:HF_HOME = Join-Path $PSScriptRoot 'cache'
$env:CUBLAS_WORKSPACE_CONFIG = ':4096:2'
$program = Join-Path $PSScriptRoot 'train.py'
$weights = Join-Path $PSScriptRoot 'base\model.safetensors'
$origin = Join-Path $PSScriptRoot 'base\provenance.json'
if ($WaitForBase) {
    $expires = [DateTime]::UtcNow.AddHours(2)
    while (!(Test-Path -LiteralPath $weights) -or !(Test-Path -LiteralPath $origin)) {
        if ([DateTime]::UtcNow -gt $expires) { throw 'Training base download did not finish.' }
        Start-Sleep -Seconds 3
    }
}
if ($Smoke) {
    & $Python $program --smoke
} else {
    $retryWithoutProgress = 0
    $priorStep = -1
    while ($true) {
        & $Python $program
        if ($LASTEXITCODE -ne 75) { exit $LASTEXITCODE }
        $state = Join-Path $PSScriptRoot 'runtime\recovery.json'
        $step = 0
        if (Test-Path -LiteralPath $state) {
            $step = (Get-Content -LiteralPath $state -Raw | ConvertFrom-Json).step
        }
        if ($step -eq $priorStep) { $retryWithoutProgress += 1 } else { $retryWithoutProgress = 0 }
        $priorStep = $step
        if ($retryWithoutProgress -ge 3) { exit 75 }
        Start-Sleep -Seconds 5
    }
}
exit $LASTEXITCODE
