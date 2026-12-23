<#
.SYNOPSIS
  Starts the workflow-runner for development, on port 8004, in the background.

.DESCRIPTION
  Always the same port (8004), so dev-stop.ps1 can stop it every time. It refuses to start if the
  port is already in use: run dev-stop.ps1 first.

  Needs DATABASE_URL in the environment (it holds a password, so it is never kept in the repo):

      $env:DATABASE_URL = 'postgresql://<user>:<password>@localhost:5432/<database>'

  Settings it applies, unless you set them yourself first:
    WORKFLOW_RUNNER_TOKEN        dev-token-0123456789-abcdefgh (the staff BFF's key; a local development token only)
    WORKFLOW_RUNNER_TOKENS       built from it: {"bff-internal": <it>, "event-source": a dev key}
    WORKER_CONSOLE_API           true   the console APIs (/cases, /inbox, ...) for web-internal
    ENVIRONMENT                  local  the Runner is refused in any other environment
    WORKER_ENGINE                temporal   the workflows (evaluation, sends, timers). Needs a Temporal server at
                                            TEMPORAL_ADDRESS (localhost:7233): run `temporal server start-dev`
    WORKER_ADAPTERS              manual      each lookup and check raises a task for you to answer (simulated: answers itself; off: none)
    WORKER_RULES                 mock        a few rules answer from a mock, see README (off: none)
    NPI_MODE                     live        the NPI registry lookup calls the public registry in every environment (like dev and QA); needs outbound HTTPS

  Use -NoTemporal to serve only the HTTP side (no workflows run, nothing is evaluated or sent). The output goes to
  logs/worker-dev.log (git-ignored); the script waits until the worker answers /ready.
#>
[CmdletBinding()]
param(
    [int]$Port = 8004,
    [switch]$NoTemporal,
    [int]$WaitSeconds = 40
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot          # services/mckesson-onboard-workflow-runner
$repo = Split-Path -Parent (Split-Path -Parent $root)

if (-not $env:DATABASE_URL) {
    throw "DATABASE_URL is not set. Set it first, e.g. `$env:DATABASE_URL = 'postgresql://user:password@localhost:5432/database'"
}
# a worker that was just stopped can still hold the port for a moment: wait a few seconds for it
for ($i = 0; $i -lt 10 -and (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue); $i++) {
    Start-Sleep -Seconds 1
}
if (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue) {
    throw "Port $Port is already in use. Run scripts/dev-stop.ps1 first."
}

if (-not $env:WORKFLOW_RUNNER_TOKEN) { $env:WORKFLOW_RUNNER_TOKEN = 'dev-token-0123456789-abcdefgh' }
if (-not $env:WORKFLOW_RUNNER_TOKENS) {
    $env:WORKFLOW_RUNNER_TOKENS = '{"bff-internal": "' + $env:WORKFLOW_RUNNER_TOKEN + '", "event-source": "dev-event-source-0123456789-abcd"}'
}
if (-not $env:WORKER_CONSOLE_API) { $env:WORKER_CONSOLE_API = 'true' }
if (-not $env:ENVIRONMENT) { $env:ENVIRONMENT = 'local' }  # the Runner is refused anywhere else
# The runner reads no onboard.* or config.* table: it needs the user-service (8003) and the
# configurator-service (8010) running, with these keys in their token lists (local dev keys only).
if (-not $env:USER_SERVICE_URL) { $env:USER_SERVICE_URL = 'http://localhost:8003' }
if (-not $env:USER_SERVICE_TOKEN) { $env:USER_SERVICE_TOKEN = 'dev-runner-user-service-0123456789' }
if (-not $env:CASE_SERVICE_URL) { $env:CASE_SERVICE_URL = 'http://localhost:8006' }
if (-not $env:CASE_SERVICE_TOKEN) { $env:CASE_SERVICE_TOKEN = 'dev-runner-case-service-0123456789' }
if (-not $env:CONFIGURATOR_SERVICE_URL) { $env:CONFIGURATOR_SERVICE_URL = 'http://localhost:8010' }
if (-not $env:CONFIGURATOR_SERVICE_TOKEN) { $env:CONFIGURATOR_SERVICE_TOKEN = 'dev-runner-configurator-0123456789' }
if ($NoTemporal) {
    Remove-Item Env:WORKER_ENGINE -ErrorAction SilentlyContinue
    Remove-Item Env:WORKER_TEMPORAL_ENABLED -ErrorAction SilentlyContinue
} elseif (-not $env:WORKER_ENGINE) {
    $env:WORKER_ENGINE = 'temporal'
}

if (-not $env:WORKER_ADAPTERS) { $env:WORKER_ADAPTERS = 'manual' }
if (-not $env:WORKER_RULES) { $env:WORKER_RULES = 'mock' }
# The NPI registry is public and needs no credentials: it is live everywhere, local included (dev and QA set it in their values files).
if (-not $env:NPI_MODE) { $env:NPI_MODE = 'live' }
# The system answers the invitation itself (no task to approve); the lookups stay manual.
if (-not $env:INVITATION_AUTO_APPROVE) { $env:INVITATION_AUTO_APPROVE = 'true' }

$logs = Join-Path $repo 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$out = Join-Path $logs 'worker-dev.log'
$err = Join-Path $logs 'worker-dev.err.log'

$poetry = (Get-Command poetry -ErrorAction Stop).Source
$arguments = @('run', 'uvicorn', 'app.main:create_app', '--factory', '--app-dir', 'src', '--port', "$Port")
Start-Process -FilePath $poetry -ArgumentList $arguments -WorkingDirectory $root `
    -WindowStyle Hidden -RedirectStandardOutput $out -RedirectStandardError $err | Out-Null

$ready = $false
for ($i = 0; $i -lt $WaitSeconds; $i++) {
    Start-Sleep -Seconds 1
    try {
        $r = Invoke-WebRequest -Uri "http://localhost:$Port/ready" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -eq 200) { $ready = $true; break }
    } catch { }
}

if (-not $ready) {
    Write-Warning "The worker did not answer /ready within $WaitSeconds seconds. Last lines of the log:"
    if (Test-Path $err) { Get-Content $err -Tail 15 }
    exit 1
}

Write-Host "workflow-runner is running on port $Port (database: $((($env:DATABASE_URL -split '/')[-1]) -replace '\?.*',''))"
Write-Host "  engine   : $(if ($env:WORKER_ENGINE) { $env:WORKER_ENGINE } else { 'none (HTTP only)' }) (adapters: $env:WORKER_ADAPTERS, rules: $env:WORKER_RULES)"
Write-Host "  console  : web-internal /internal/admin/console (needs bff-internal with WF_RUNNER_UI=true; the runner serves no page)"
Write-Host "  api      : http://localhost:$Port (X-Service-Token: $env:WORKFLOW_RUNNER_TOKEN)"
Write-Host "  log      : $out"
Write-Host "Stop it with scripts/dev-stop.ps1"
