<#
.SYNOPSIS
  Stops the workflow-runner dev server (every process of it).

.DESCRIPTION
  The worker is started by dev-start.ps1 on port 8004. uvicorn runs as several python processes
  (a launcher and its workers), so closing one is not enough. This stops every process whose command
  line runs this app (app.main:create_app) and then checks that the port is free. Other Python
  programs, and other uvicorn apps, are left alone.

  Run it before dev-start.ps1 whenever the code has changed: an old instance keeps its old code, and
  its consumer would keep claiming events from the same database.
#>
[CmdletBinding()]
param(
    [int]$Port = 8004
)

$ErrorActionPreference = 'Stop'

$found = @(Get-CimInstance Win32_Process |
    Where-Object { $_.CommandLine -and $_.CommandLine -match 'app\.main:create_app' })

if ($found.Count -eq 0) {
    Write-Host "No workflow-runner process is running."
} else {
    foreach ($p in $found) {
        Write-Host ("Stopping process {0}" -f $p.ProcessId)
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 2
}

$stillListening = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
if ($stillListening) {
    $pids = ($stillListening | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
    Write-Warning "Port $Port is still in use by process $pids. It is not the workflow-runner, or it did not stop."
    exit 1
}
Write-Host "Port $Port is free."
