$ErrorActionPreference = "Stop"
# Windows PowerShell 5.1 trap: while EAP is Stop, any *native* command that
# writes to stderr (this suite prints WMI warnings, a Qt font note, "no battery
# design capacity"; PyInstaller prints most of its log to stderr) is raised as
# a terminating error, so the gate below used to abort with $LASTEXITCODE = -1
# on a fully green run. Every python call therefore goes through Invoke-Py,
# which relaxes EAP for the duration and leaves the exit code in $PyExit.
function Invoke-Py {
    param([Parameter(ValueFromRemainingArguments = $true)] [string[]] $NativeArgs)
    $ErrorActionPreference = "Continue"
    & $py @NativeArgs
    $script:PyExit = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
}

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { python -m venv .venv }
Invoke-Py -m pip install --upgrade pip
Invoke-Py -m pip install pyinstaller PySide6 wmi pywin32 nvidia-ml-py
$env:QT_QPA_PLATFORM = "offscreen"
Invoke-Py -m unittest discover -s tests
if ($PyExit -ne 0) { Write-Error "unit tests failed ($PyExit)"; exit 1 }
Invoke-Py tools/make_icon.py
if ($PyExit -ne 0) { Write-Error "icon generation failed ($PyExit)"; exit 1 }
Invoke-Py -m PyInstaller --noconfirm --clean --onedir --windowed --uac-admin --name Gigahelm --icon app_icon.ico --hidden-import wmi --hidden-import pythoncom --hidden-import win32api main.py
if ($PyExit -ne 0) { Write-Error "PyInstaller failed ($PyExit)"; exit 1 }
Copy-Item (Join-Path $root "app_icon.ico") (Join-Path $root "dist\Gigahelm\app_icon.ico") -Force
if (-not (Test-Path (Join-Path $root "dist\Gigahelm\app_icon.ico"))) { Write-Error "app_icon.ico missing from dist"; exit 1 }
Write-Output "BUILD_OK"
