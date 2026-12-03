$ErrorActionPreference = 'Stop'
$pkgRoot = Split-Path $PSScriptRoot -Parent

# Stop the app server (only when port 8501 really belongs to this app)
$listeners = @(Get-NetTCPConnection -LocalPort 8501 -State Listen -ErrorAction SilentlyContinue)
if ($listeners.Count -gt 0) {
    $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8501/api/health' -TimeoutSec 3
    if ($health.application -eq 'quality-workbench') {
        foreach ($listener in $listeners) {
            $serviceProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
            if ($serviceProcess.CommandLine -match '(server\.app|\-m\s+server)') {
                Stop-Process -Id $listener.OwningProcess
            }
        }
        Write-Output 'Quality Workbench stopped.'
    }
} else {
    Write-Output 'Quality Workbench is not running on port 8501.'
}

# Stop the bundled local LLM, but only the instance started from this package
$ollamaPath = Join-Path $pkgRoot 'runtime\ollama\ollama.exe'
$own = @(Get-CimInstance Win32_Process -Filter "Name='ollama.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.ExecutablePath -eq $ollamaPath })
foreach ($p in $own) { Stop-Process -Id $p.ProcessId -Force }
if ($own.Count -gt 0) { Write-Output 'Bundled local LLM stopped.' }
