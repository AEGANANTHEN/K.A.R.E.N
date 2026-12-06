# Read-only inspection of Ollama + hardware. Downloads nothing.
Write-Host "== Hardware ==" -ForegroundColor Cyan
$cs = Get-CimInstance Win32_ComputerSystem
"RAM (GB): {0:N1}" -f ($cs.TotalPhysicalMemory / 1GB)
Get-CimInstance Win32_Processor | ForEach-Object { "CPU: $($_.Name) ($($_.NumberOfLogicalProcessors) threads)" }
Get-CimInstance Win32_VideoController | ForEach-Object { "GPU: $($_.Name) | VRAM (GB, may under-report >4): {0:N1}" -f ($_.AdapterRAM / 1GB) }
Get-PSDrive C | ForEach-Object { "Free disk C: (GB): {0:N1}" -f ($_.Free / 1GB) }
Write-Host "`n== Ollama ==" -ForegroundColor Cyan
$cmd = Get-Command ollama -ErrorAction SilentlyContinue
if ($cmd) { "Installed: $($cmd.Source)"; ollama --version } else { "Ollama NOT found on PATH" }
try {
  $r = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 5
  "API reachable. Installed models:"
  if ($r.models.Count -eq 0) { "  (none)" } else { $r.models | ForEach-Object { "  {0}  {1:N2} GB" -f $_.name, ($_.size / 1GB) } }
} catch { "API NOT reachable at http://localhost:11434 ($($_.Exception.Message))" }
