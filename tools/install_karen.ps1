# One-time setup for everyday use of KAREN on this Windows account.
#
#   powershell -ExecutionPolicy Bypass -File tools\install_karen.ps1              # shortcuts + start at sign-in
#   powershell -ExecutionPolicy Bypass -File tools\install_karen.ps1 -NoAutoStart # shortcuts only
#   powershell -ExecutionPolicy Bypass -File tools\install_karen.ps1 -Uninstall   # remove shortcuts + auto-start
#
# Creates on the Desktop and in the Start Menu:
#   "KAREN"            - turn KAREN on (or bring her window to the front)
#   "Turn off KAREN"   - quit KAREN completely (e.g. before a proctored exam)
# Auto-start uses the per-user Run key (no administrator rights). Nothing else is changed.
param([switch]$NoAutoStart, [switch]$Uninstall)
$ErrorActionPreference = "Stop"

$root    = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$icon    = Join-Path $root "assets\karen.ico"
$desktop = [Environment]::GetFolderPath("Desktop")
$menu    = Join-Path ([Environment]::GetFolderPath("Programs")) "KAREN"
$runKey  = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$links   = @((Join-Path $desktop "KAREN.lnk"), (Join-Path $desktop "Turn off KAREN.lnk"),
             (Join-Path $menu "KAREN.lnk"), (Join-Path $menu "Turn off KAREN.lnk"))

if ($Uninstall) {
    foreach ($l in $links) { if (Test-Path $l) { Remove-Item $l; Write-Host "Removed $l" } }
    if (Test-Path $menu) { Remove-Item $menu -Recurse -Force }
    Remove-ItemProperty -Path $runKey -Name "KAREN" -ErrorAction SilentlyContinue
    Write-Host "KAREN shortcuts and automatic start removed. Your data in $root was not touched."
    exit 0
}

if (-not (Test-Path $pythonw)) { throw "Project virtual environment not found: $pythonw" }

# App icon (drawn by KAREN's own UI code)
New-Item -ItemType Directory -Force (Split-Path $icon) | Out-Null
$env:QT_QPA_PLATFORM = "offscreen"
& (Join-Path $root ".venv\Scripts\python.exe") -c "import sys; from PySide6.QtWidgets import QApplication; app = QApplication([]); from karen.ui.main_window import app_icon; app_icon().pixmap(64, 64).save(sys.argv[1], 'ICO')" $icon
Remove-Item Env:QT_QPA_PLATFORM

$shell = New-Object -ComObject WScript.Shell
function New-KarenLink($path, $arguments, $description) {
    $lnk = $shell.CreateShortcut($path)
    $lnk.TargetPath = $pythonw
    $lnk.Arguments = $arguments
    $lnk.WorkingDirectory = $root
    $lnk.Description = $description
    if (Test-Path $icon) { $lnk.IconLocation = "$icon,0" }
    $lnk.Save()
    Write-Host "Created $path"
}
New-Item -ItemType Directory -Force $menu | Out-Null
foreach ($folder in @($desktop, $menu)) {
    New-KarenLink (Join-Path $folder "KAREN.lnk") "-m karen.ui --home `"$root`"" "Start KAREN (or show her window)"
    New-KarenLink (Join-Path $folder "Turn off KAREN.lnk") "-m karen.ui --quit" "Quit KAREN completely"
}

if (-not $NoAutoStart) {
    $cmd = "`"$pythonw`" -m karen.ui --minimized --home `"$root`""
    Set-ItemProperty -Path $runKey -Name "KAREN" -Value $cmd
    Write-Host "KAREN will start in the system tray when you sign in to Windows."
}
Write-Host "Done. Use the 'KAREN' and 'Turn off KAREN' shortcuts on your Desktop."
