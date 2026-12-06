# Build KAREN.exe (Windows, one-folder) with PyInstaller.
# Run from the project root:   powershell -ExecutionPolicy Bypass -File tools\build_exe.ps1 [-IncludeWhisperModel]
#
# Output: dist\KAREN\KAREN.exe  (+ supporting files). Ollama and its model stay external.
# User data (.env, data\karen.db, logs\) is stored in %LOCALAPPDATA%\KAREN when the exe runs.
param([switch]$IncludeWhisperModel)
$ErrorActionPreference = "Stop"
$py = ".\.venv\Scripts\python.exe"

& $py -m PyInstaller --noconfirm --clean --windowed `
    --name KAREN `
    --paths src `
    --collect-data faster_whisper `
    --collect-binaries ctranslate2 `
    --hidden-import karen.ui.main_window `
    --add-data ".env.example;." `
    --exclude-module tkinter --exclude-module pytest --exclude-module _pytest --exclude-module pygments `
    --exclude-module IPython --exclude-module matplotlib `
    --distpath dist --workpath build `
    src\karen\gui.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

if ($IncludeWhisperModel) {
    New-Item -ItemType Directory -Force "dist\KAREN\models\whisper" | Out-Null
    foreach ($m in @("small.en", "base.en")) {
        if (Test-Path "models\whisper\$m\model.bin") {
            Copy-Item -Recurse -Force "models\whisper\$m" "dist\KAREN\models\whisper\"
            Write-Host "Bundled Whisper $m model next to KAREN.exe"
        }
    }
}
$size = (Get-ChildItem -Recurse dist\KAREN | Measure-Object -Property Length -Sum).Sum / 1MB
Write-Host ("Built dist\KAREN\KAREN.exe  (folder size {0:N0} MB)" -f $size)
