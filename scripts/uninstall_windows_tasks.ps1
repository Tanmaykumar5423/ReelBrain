# Stop and remove ReelBrain Windows Task Scheduler tasks.
#
#   powershell -ExecutionPolicy Bypass -File scripts\uninstall_windows_tasks.ps1
param(
    [string]$TaskPrefix = 'ReelBrain'
)

$ErrorActionPreference = 'Stop'

foreach ($name in @('Bot', 'Worker', 'LightRAG')) {
    $taskName = "$TaskPrefix-$name"
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        Write-Output "Not installed: $taskName"
        continue
    }
    if ($task.State -eq 'Running') {
        Stop-ScheduledTask -TaskName $taskName
    }
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Output "Removed task: $taskName"
}
