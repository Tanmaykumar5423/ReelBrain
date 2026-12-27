# Register always-on Windows Task Scheduler tasks for ReelBrain.
#
# Creates separate tasks for the Telegram bot and worker so each restarts
# independently after a crash. Optionally registers the local LightRAG server.
# Run from an elevated or normal PowerShell prompt as the account that owns
# .env and data/:
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_windows_tasks.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\install_windows_tasks.ps1 -WithLightRAG -StartNow
param(
    [string]$TaskPrefix = 'ReelBrain',
    [string]$ProjectRoot = '',
    [string]$PythonPath = '',
    [switch]$WithLightRAG,
    [switch]$StartNow
)

$ErrorActionPreference = 'Stop'

if (-not $ProjectRoot) {
    $ProjectRoot = Split-Path -Parent $PSScriptRoot
}
$project = (Resolve-Path $ProjectRoot).Path

if (-not $PythonPath) {
    $venvPython = Join-Path $project '.venv\Scripts\python.exe'
    if (Test-Path $venvPython) {
        $PythonPath = $venvPython
    }
    else {
        $PythonPath = (Get-Command python -ErrorAction Stop).Source
    }
}
$python = (Resolve-Path $PythonPath).Path
if (-not (Test-Path $python)) {
    throw "Python executable not found: $python"
}

$userId = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$trigger = New-ScheduledTaskTrigger -AtLogOn
$principal = New-ScheduledTaskPrincipal -UserId $userId -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew

function Register-ReelBrainTask {
    param(
        [string]$Name,
        [string]$Arguments,
        [string]$Description
    )

    $action = New-ScheduledTaskAction -Execute $python -Argument $Arguments -WorkingDirectory $project
    Register-ScheduledTask `
        -TaskName "$TaskPrefix-$Name" `
        -Action $action `
        -Trigger $trigger `
        -Settings $settings `
        -Principal $principal `
        -Description $Description `
        -Force | Out-Null
    Write-Output "Registered task: $TaskPrefix-$Name"
}

Register-ReelBrainTask -Name 'Bot' -Arguments '-m reelbrain bot' -Description 'ReelBrain Telegram bot (always-on)'
Register-ReelBrainTask -Name 'Worker' -Arguments '-m reelbrain worker' -Description 'ReelBrain processing worker with heartbeat'

if ($WithLightRAG) {
    Register-ReelBrainTask -Name 'LightRAG' -Arguments 'scripts\lightrag_server.py' -Description 'ReelBrain local LightRAG server'
}

if ($StartNow) {
    foreach ($name in @('Bot', 'Worker')) {
        Start-ScheduledTask -TaskName "$TaskPrefix-$name"
    }
    if ($WithLightRAG) {
        Start-ScheduledTask -TaskName "$TaskPrefix-LightRAG"
    }
    Write-Output "Started tasks with prefix: $TaskPrefix"
}

Write-Output "Project: $project"
Write-Output "Python: $python"
Write-Output "Check status with: Get-ScheduledTask -TaskName '$TaskPrefix*' | Format-Table TaskName, State"
