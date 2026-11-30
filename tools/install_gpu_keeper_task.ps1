# Registers (or repairs) the GpuKeeper logon task.
#
# Why this exists: the keeper holds one idle CUDA context so the Optimus dGPU
# stays in P8 instead of latching P0 (~32 W + 3-5 degC at 0 % load). If the
# process dies and nothing restarts it, that cost comes back silently.
# Task Scheduler's restart-on-failure is the watchdog: 1-minute interval, and
# the attempt count is raised far above the default 3 so a transient driver
# outage (device toggled off, driver reinstalling, TDR storm) self-heals
# instead of leaving the task dead until the next logon.
#
# Idempotent: re-running replaces the existing definition.
# Needs elevation (RunLevel Highest + task registration).

param(
    [string]$InstallDir = "C:\Tools\Gigahelm",
    [string]$TaskName = "GpuKeeper",
    [switch]$NoStart
)

$ErrorActionPreference = "Stop"
$exe = Join-Path $InstallDir "Gigahelm.exe"
if (-not (Test-Path $exe)) { Write-Error "missing $exe - deploy the build first"; exit 3 }

$action = New-ScheduledTaskAction -Execute $exe -Argument "--gpu-keeper"
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Highest
# ExecutionTimeLimit 0 = run forever; IgnoreNew = never stack a second keeper;
# RestartCount 999 / 1 min = self-healing after a crash or driver outage.
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
    -MultipleInstances IgnoreNew `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Principal $principal -Settings $settings -Force | Out-Null

$task = Get-ScheduledTask -TaskName $TaskName
"registered: state=$($task.State) restart=$($task.Settings.RestartCount)/$($task.Settings.RestartInterval) " +
    "instances=$($task.Settings.MultipleInstances) limit=$($task.Settings.ExecutionTimeLimit) " +
    "onBattery=$(-not $task.Settings.DisallowStartIfOnBatteries) runlevel=$($task.Principal.RunLevel)"

if (-not $NoStart -and $task.State -ne "Running") {
    Start-ScheduledTask -TaskName $TaskName
    Start-Sleep -Seconds 3
    "started: state=$((Get-ScheduledTask -TaskName $TaskName).State)"
}
