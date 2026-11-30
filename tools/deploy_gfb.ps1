# Requires elevation. Hands fans back to BIOS, replaces the install dir
# (default C:\Tools\Gigahelm), migrates the old install's config/state and
# re-registers the startup task.
param([string]$InstallDir = "C:\Tools\Gigahelm")
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false
$taskName = "Gigahelm Startup Task"
$legacyTaskName = "FanBatteryControl Startup Task"
$install = $InstallDir
$legacyInstall = "C:\Tools\GFBC"
$sourceRoot = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $sourceRoot "dist\Gigahelm"
$exeName = "Gigahelm.exe"
$python = Join-Path $sourceRoot ".venv\Scripts\python.exe"
$log = Join-Path $env:TEMP "gigahelm-deploy.log"

function Write-Log([string]$Message) {
    $line = "$(Get-Date -Format o) $Message"
    Add-Content -Path $log -Value $line -Encoding utf8
    Write-Host $line
}

Set-Content -Path $log -Value "deploy-start" -Encoding utf8

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Log "not-elevated"
    exit 2
}

if (-not (Test-Path (Join-Path $dist $exeName))) {
    Write-Log "build-missing"
    exit 3
}
if (-not (Test-Path (Join-Path $dist "app_icon.ico"))) {
    Write-Log "build-icon-missing"
    exit 3
}
if (-not (Test-Path $python)) {
    Write-Log "venv-python-missing"
    exit 3
}

Write-Log "bios-handback"
& $python -c @"
import wmi
conn = wmi.WMI(namespace=r'root\WMI')
setter = conn.query('SELECT * FROM GB_WMIACPI_Set')[0]
setter.SetAutoFanStatus(Data=1.0)
setter.SetFixedFanStatus(Data=0.0)
print('handback-ok')
"@
if ($LASTEXITCODE -ne 0) { Write-Log "handback-failed"; exit 4 }

$userId = ""
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if (-not $existing) {
    $existing = Get-ScheduledTask -TaskName $legacyTaskName -ErrorAction SilentlyContinue
}
if ($existing) {
    $userId = [string]$existing.Principal.UserId
    Write-Log "task-user=$userId"
    Stop-ScheduledTask -TaskName $existing.TaskName -ErrorAction SilentlyContinue
} else {
    Write-Log "task-missing"
}

$ourPaths = @($install, $legacyInstall, $sourceRoot)
$procs = @(Get-CimInstance Win32_Process -Filter "Name = 'Gigahelm.exe' OR Name = 'main.exe'" -ErrorAction SilentlyContinue)
$killedPids = @()
foreach ($proc in $procs) {
    $path = [string]$proc.ExecutablePath
    $cmd = [string]$proc.CommandLine
    $ours = $false
    foreach ($ourPath in $ourPaths) {
        if (($path -like "*$ourPath*") -or ($cmd -like "*$ourPath*")) { $ours = $true }
    }
    if ($ours) {
        Write-Log "kill-pid=$($proc.ProcessId)"
        Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
        $killedPids += $proc.ProcessId
        continue
    }
    if (-not $path) {
        # Stale or protected entry: no readable path, so nothing to prove and nothing to kill.
        Write-Log "unproven-process pid=$($proc.ProcessId) (skipped)"
        continue
    }
    Write-Log "foreign-process pid=$($proc.ProcessId) path=$path"
    exit 5
}
# A killed instance keeps its single-instance mutex until its last thread is
# gone; a thread inside an EC/WMI call can hold it for seconds, and a new
# instance launched meanwhile sees the mutex and exits silently (ROADMAP #6;
# deploys 2026-11-29 11:03 and 11:21 lost their first launch 1.4 s after the
# kill). Wait for the killed processes to be really gone and log how long
# that took - the number is the evidence for or against the mutex theory.
# Stop-Process keeps a handle on its victim, so an exited process still
# shows up in Get-Process: exit, not listing, is the condition. A timeout is
# logged, not fatal.
foreach ($killedPid in $killedPids) {
    $left = Get-Process -Id $killedPid -ErrorAction SilentlyContinue
    if ($left) {
        $killSw = [Diagnostics.Stopwatch]::StartNew()
        try {
            if (-not $left.WaitForExit(20000)) { Write-Log "kill-wait-timeout pid=$killedPid" }
        } catch { Write-Log "kill-wait-error pid=$killedPid $($_.Exception.Message)" }
        Write-Log "kill-wait pid=$killedPid $($killSw.ElapsedMilliseconds)ms"
    }
}
Start-Sleep -Seconds 1

New-Item -ItemType Directory -Force -Path $install | Out-Null

# Keep the user's profiles and crash-recovery state when moving from C:\Tools\GFBC.
$configPath = Join-Path $install "control_config.json"
$legacyConfigPath = Join-Path $legacyInstall "control_config.json"
if ((Test-Path $legacyConfigPath) -and -not (Test-Path $configPath)) {
    Copy-Item $legacyConfigPath $configPath -Force
    Write-Log "config-migrated"
}
$statePath = Join-Path $install "last_mode.state"
$legacyStatePath = Join-Path $legacyInstall "last_mode.state"
if ((Test-Path $legacyStatePath) -and -not (Test-Path $statePath)) {
    Copy-Item $legacyStatePath $statePath -Force
    Write-Log "state-migrated"
}

function Get-Sha256([string]$Path) {
    # .NET directly: Get-FileHash lives in the Microsoft.PowerShell.Utility
    # module, which is not autoloadable when powershell.exe 5.1 inherits a
    # pwsh 7 PSModulePath (happens when the bench wrapper spawns the deploy).
    $sha = New-Object System.Security.Cryptography.SHA256CryptoServiceProvider
    try {
        return ([System.BitConverter]::ToString(
            $sha.ComputeHash([System.IO.File]::ReadAllBytes($Path))
        )).Replace("-", "").ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }
}

$configBefore = ""
if (Test-Path $configPath) {
    $configBefore = Get-Sha256 $configPath
}
Write-Log "copy-dist"
# /R:2 /W:5: the AV-scan lock on the fresh exe stalls default retry
# semantics (~30 s per miss); two quick retries are enough (ROADMAP known thread).
& robocopy $dist $install /E /R:2 /W:5 /XF control_config.json last_mode.state /NFL /NDL /NJH /NJS /NP
if ($LASTEXITCODE -ge 8) {
    Write-Log "robocopy-failed=$LASTEXITCODE"
    exit 6
}
if ($configBefore -ne "") {
    $configAfter = Get-Sha256 $configPath
    if ($configBefore -ne $configAfter) {
        Write-Log "config-changed"
        exit 7
    }
    Write-Log "config-unchanged"
}

Write-Log "acl"
& icacls $install /inheritance:r
if ($LASTEXITCODE -ne 0) { Write-Log "icacls-inheritance-failed"; exit 9 }
& icacls $install /grant "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-32-545:(OI)(CI)RX"
if ($LASTEXITCODE -ne 0) { Write-Log "icacls-grant-failed"; exit 9 }

Write-Log "write-task-xml"
$filledPath = Join-Path $env:TEMP "gigahelm-startup-task.xml"
& $python -c "import sys; sys.path.insert(0, r'$sourceRoot'); from tools.task_scheduler import build_startup_task_xml; open(r'$filledPath','wb').write(build_startup_task_xml(command=r'$install\$exeName', arguments='--minimized', working_directory=r'$install', user_id=r'$userId'))"
if ($LASTEXITCODE -ne 0) { Write-Log "task-xml-failed"; exit 8 }

Write-Log "delete-legacy-task"
& schtasks /Delete /TN "$legacyTaskName" /F | Out-Null

Write-Log "register-task"
& schtasks /Create /TN "$taskName" /XML "$filledPath" /F
if ($LASTEXITCODE -ne 0) { Write-Log "schtasks-failed"; exit 10 }

Write-Log "start-task"
# Mode-gate reference, stamped BEFORE the launch: the new instance applies
# its profile mode seconds after start and writes last_mode.state right
# then. Stamped after the settle sleeps it trailed a fast instance by ~9 s
# (deploy 2026-11-29 10:55), so that write predated the stamp and the gate
# below could never pass - mode-wait=stale on a healthy deploy.
$startStamp = [DateTime]::Now
$heart = Join-Path $install "heartbeat.state"

# Launch verification is the mode gate (probe race fix 2026-11-16): a fresh
# heartbeat AND a last_mode write newer than the launch. Only the new
# instance applying its mode satisfies it, and probing before that write
# reads the killed instance's leftover and misclassifies the run. The
# former mutex poll could not tell a dying instance (still holding the
# single-instance mutex) from a live one, so a launch that exited silently
# passed untested (deploy 2026-11-29 11:03: no app for 4 min, the probe
# still printed PASS-BIOS). The first launch was lost again at 11:21 while
# the relaunch took control, so: log whether the scheduler produced a
# process at all (start-pid / start-no-process), then gate on the mode and
# relaunch once if it does not pass. A redundant relaunch is harmless - the
# single-instance check turns it into a reload for the live instance.
function Wait-LaunchVisible([int]$Seconds) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    while ($sw.Elapsed.TotalSeconds -lt $Seconds) {
        $new = @(Get-CimInstance Win32_Process -Filter "Name = '$exeName'" -ErrorAction SilentlyContinue | Where-Object { $_.CreationDate -ge $startStamp.AddSeconds(-1) })
        if ($new.Count -gt 0) { Write-Log "start-pid=$($new[0].ProcessId) after $($sw.ElapsedMilliseconds)ms"; return $true }
        Start-Sleep -Milliseconds 300
    }
    Write-Log "start-no-process after $($sw.ElapsedMilliseconds)ms"
    return $false
}
function Wait-ModeApplied([int]$Seconds) {
    $waited = 0
    while ($waited -lt $Seconds) {
        Start-Sleep -Seconds 3
        $waited += 3
        $hbFresh = (Test-Path $heart) -and ((([DateTime]::Now) - ([IO.File]::GetLastWriteTime($heart))).TotalSeconds -lt 10)
        $modeFresh = (Test-Path $statePath) -and ([IO.File]::GetLastWriteTime($statePath) -ge $startStamp)
        if ($hbFresh -and $modeFresh) { return $waited }
    }
    return -1
}
Start-ScheduledTask -TaskName $taskName
$launchSw = [Diagnostics.Stopwatch]::StartNew()
$modeNow = ""
if (Test-Path $statePath) { $modeNow = ([string](Get-Content $statePath -Raw)).Trim() }
if ($modeNow -eq "emergency") {
    # A relaunch after a crash keeps the 80% emergency latch and applies no
    # profile mode until the user picks one - nothing for the gate to see,
    # and a relaunch would force-apply the profile. The probe checks the
    # latched state.
    Write-Log "mode-wait=skipped (emergency latch)"
} else {
    $applied = $false
    if (Wait-LaunchVisible 5) { $applied = (Wait-ModeApplied 15) -ge 0 }
    if (-not $applied) {
        Write-Log "start-retry"
        Start-ScheduledTask -TaskName $taskName
        if (Wait-LaunchVisible 5) { $applied = (Wait-ModeApplied 45) -ge 0 }
    }
    if ($applied) {
        Write-Log "mode-wait=$([int][Math]::Floor($launchSw.Elapsed.TotalSeconds))"
    } else {
        Write-Log "mode-wait=stale: no instance took control after start + start-retry"
        Write-Log "start-verify-failed"
        exit 11
    }
}

Write-Log "probe"
& $python -c @"
import os
import sys
import time
sys.path.insert(0, r'$sourceRoot')
import wmi
from core.fan_duty import percent_to_raw

def call(obj, name, **kwargs):
    result = getattr(obj, name)(**kwargs)
    if isinstance(result, tuple) and result:
        return result[0]
    return result

def as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return value

conn = wmi.WMI(namespace=r'root\WMI')
getter = conn.query('SELECT * FROM GB_WMIACPI_Get')[0]
setter = conn.query('SELECT * FROM GB_WMIACPI_Set')[0]
names = [
    'getCpuTemp', 'getGpuTemp1', 'getGpuTemp2', 'getRpm1', 'getRpm2',
    'GetFixedFanStatus', 'GetAutoFanStatus', 'GetStepFanStatus',
    'GetFixedFanSpeed', 'GetChargePolicy', 'GetChargeStop',
]

def decode_rpm_word(word):
    # Same rule as the app and tools decoder: raw word 0..8000 wins, else
    # the byte-swapped word; <=50 means stopped; implausible -> -1.
    # (No double quotes in this file: they are mangled by PowerShell's
    # native-argument quoting when the probe is passed to python -c.)
    try:
        raw = int(word) & 0xFFFF
    except (TypeError, ValueError):
        return -1
    swapped = ((raw & 0xFF) << 8) | ((raw >> 8) & 0xFF)
    for cand in (raw, swapped):
        if 0 <= cand <= 8000:
            return 0 if cand <= 50 else cand
    return -1

def read_values():
    values = {}
    for name in names:
        try:
            values[name] = call(getter, name)
        except Exception as exc:
            values[name] = 'ERR:%s' % exc
    for rpm_name in ('getRpm1', 'getRpm2'):
        if rpm_name in values:
            values[rpm_name] = decode_rpm_word(values[rpm_name])
    return values

def num(name):
    try:
        return float(values[name])
    except (TypeError, ValueError):
        return None

mode_path = os.path.join(r'$install', 'last_mode.state')
try:
    with open(mode_path, encoding='utf-8') as handle:
        mode = handle.read().strip()
except OSError:
    mode = ''

# The app writes last_mode.state when it REQUESTS a mode; the EC switch
# lands on its first control tick, a second or so later (deploy
# 2026-11-29 11:22: FAIL-SOFTWARE 0.3 s after the write). Sample until the
# EC follows the requested mode, then judge it.
SETTLE_S = 15.0
deadline = time.time() + SETTLE_S
retries = 0
while True:
    values = read_values()
    fixed = num('GetFixedFanStatus')
    auto = num('GetAutoFanStatus')
    step = num('GetStepFanStatus')
    latched = fixed == 1 and auto == 0 and step == 0
    if mode == 'bios':
        follows = auto == 1 and fixed == 0
    elif mode == 'emergency':
        follows = True
    else:
        follows = latched
    if follows or time.time() >= deadline:
        break
    retries += 1
    print('probe: EC not in mode %s yet (fixed=%s auto=%s step=%s), retrying' % (mode, fixed, auto, step), file=sys.stderr)
    time.sleep(2.0)
speed = num('GetFixedFanSpeed')

for name in names:
    print('%s=%s' % (name, values[name]))
if retries:
    print('probe-retries=%d' % retries)

temps = [num('getCpuTemp'), num('getGpuTemp1'), num('getGpuTemp2')]
rpms = [num('getRpm1'), num('getRpm2')]
hot = any(t is not None and t >= 90 for t in temps)
stalled = all(r == 0 for r in rpms)
if hot and stalled:
    raw = float(percent_to_raw(80))
    setter.SetFixedFanStatus(Data=1.0)
    setter.SetSuperQuiet(Data=0.0)
    setter.SetAutoFanStatus(Data=0.0)
    setter.SetStepFanStatus(Data=0.0)
    setter.SetFixedFanSpeed(Data=raw)
    setter.SetGPUFanDuty(Data=raw)
    print('EMERGENCY')
    sys.exit(0)

if mode == 'bios':
    if auto == 1 and fixed == 0:
        print('PASS-BIOS')
        sys.exit(0)
    print('FAIL-BIOS fixed=%s auto=%s step=%s' % (fixed, auto, step))
    sys.exit(1)

if mode == 'emergency':
    raw = float(percent_to_raw(80))
    if fixed == 1 and auto == 0 and speed == raw:
        print('PASS-EMERGENCY')
        sys.exit(0)
    print('FAIL-EMERGENCY fixed=%s auto=%s speed=%s' % (fixed, auto, speed))
    sys.exit(1)

raw_ok = speed == 0 or (speed is not None and 57 <= speed <= 227)
if speed == 229 or (speed is not None and 1 <= speed <= 56) or not latched or not raw_ok:
    print('FAIL-SOFTWARE mode=%s fixed=%s auto=%s step=%s speed=%s' % (mode, fixed, auto, step, speed))
    sys.exit(1)
print('PASS-SOFTWARE mode=%s speed=%s' % (mode, speed))
"@
$probe = $LASTEXITCODE
Write-Log "probe-exit=$probe"
exit $probe
