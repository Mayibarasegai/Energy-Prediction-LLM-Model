param(
    [ValidateRange(1024,65535)][int]$Port = 8765,
    [string]$Device = 'Vulkan0',
    [string]$Python,
    [switch]$NoOpen,
    [switch]$Detach
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$url = "http://127.0.0.1:$Port/"

function Get-DeskStatus {
    try {
        $status = Invoke-RestMethod -Uri ($url + 'api/status') -TimeoutSec 2 -ErrorAction Stop
        if ($status.state -in @('starting','ready','failed') -and $null -ne $status.busy) {
            return $status
        }
    } catch {}
    return $null
}

function Show-Desk {
    Write-Output $url
    if (!$NoOpen) { Start-Process $url }
}

if (Get-DeskStatus) {
    Show-Desk
    exit 0
}
if (!$Python) {
    $projectPython = 'D:\Anaconda3\python.exe'
    if (Test-Path -LiteralPath $projectPython -PathType Leaf) {
        $Python = $projectPython
    } else {
        $Python = (Get-Command python.exe -ErrorAction Stop).Source
    }
}

if ($Detach) {
    $folder = Join-Path $PSScriptRoot 'platform\var'
    New-Item -ItemType Directory -Path $folder -Force | Out-Null
    $errorLog = Join-Path $folder 'platform.stderr.log'
    $process = Start-Process -FilePath $Python -WorkingDirectory $PSScriptRoot `
        -ArgumentList @('-u','platform\serve.py','--port',$Port,'--device',$Device) `
        -WindowStyle Hidden -RedirectStandardOutput (Join-Path $folder 'platform.stdout.log') `
        -RedirectStandardError $errorLog -PassThru
    Set-Content -LiteralPath (Join-Path $folder 'platform.pid') -Value $process.Id -Encoding ascii
    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    while ([DateTime]::UtcNow -lt $deadline) {
        if (Get-DeskStatus) {
            Show-Desk
            exit 0
        }
        $process.Refresh()
        if ($process.HasExited) {
            Get-Content -LiteralPath $errorLog -Tail 15 -ErrorAction SilentlyContinue
            throw "Energy Desk exited with code $($process.ExitCode). See $errorLog"
        }
        Start-Sleep -Milliseconds 500
    }
    throw "Energy Desk did not respond at $url. See $errorLog"
}

$arguments = @((Join-Path $PSScriptRoot 'platform\serve.py'), '--port', $Port, '--device', $Device)
if (!$NoOpen) { $arguments += '--open' }
& $Python @arguments
exit $LASTEXITCODE
