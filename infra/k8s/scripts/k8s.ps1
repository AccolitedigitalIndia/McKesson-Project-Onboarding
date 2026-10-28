<#
.SYNOPSIS
  Helper for the local multi-node Kubernetes (kind) environment.
  Every step is a thin wrapper over plain docker/kind/kubectl commands, which
  are all spelled out in docs/kubernetes/README.md.

.EXAMPLE
  ./infra/k8s/scripts/k8s.ps1 up        # first time: cluster + images + deploy
  ./infra/k8s/scripts/k8s.ps1 redeploy web-customer   # rebuild + roll one service
  ./infra/k8s/scripts/k8s.ps1 status
  ./infra/k8s/scripts/k8s.ps1 down
#>
param(
  [Parameter(Position = 0)]
  [ValidateSet('up', 'cluster', 'build', 'load', 'secrets', 'deploy', 'migrate', 'psql', 'db-forward', 'redeploy', 'status', 'down', 'help')]
  [string]$Command = 'help',
  [Parameter(Position = 1)]
  [string]$Service
)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$Cluster = 'mckesson'
$Namespace = 'mckesson'
$Tag = 'local'

# --- Add new services here -------------------------------------------------
# Kind 'web' = Vite SPA (shared infra/docker/web.Dockerfile, context = repo root)
# Kind 'api' = Python service with its own Dockerfile (context = $Dir)
$Services = @(
  @{ Name = 'web-customer';    Kind = 'web'; Dir = 'apps/web-customer';       ApiUrl = 'http://localhost:8000' }
  @{ Name = 'web-internal';    Kind = 'web'; Dir = 'apps/web-internal';       ApiUrl = 'http://localhost:8001' }
  @{ Name = 'bff-customer';    Kind = 'api'; Dir = 'apps/bff-customer';       Dockerfile = 'apps/bff-customer/Dockerfile'; Context = '.' }
  @{ Name = 'bff-internal';    Kind = 'api'; Dir = 'apps/bff-internal';       Dockerfile = 'apps/bff-internal/Dockerfile'; Context = 'apps/bff-internal' }
  @{ Name = 'example-service'; Kind = 'api'; Dir = 'services/example-service'; Dockerfile = 'services/example-service/Dockerfile'; Context = 'services/example-service' }
)
# ---------------------------------------------------------------------------

function Require($tool) {
  if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
    throw "'$tool' not found on PATH. See docs/kubernetes/README.md (Prerequisites)."
  }
}

function Run {
  # Run a native command and fail loudly on non-zero exit.
  param([string]$Exe, [string[]]$CmdArgs)
  Write-Host "> $Exe $($CmdArgs -join ' ')" -ForegroundColor DarkGray
  & $Exe @CmdArgs
  if ($LASTEXITCODE -ne 0) { throw "$Exe exited with code $LASTEXITCODE" }
}

function Read-EnvFile($path) {
  $map = @{}
  if (Test-Path $path) {
    foreach ($line in Get-Content $path) {
      if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$') { $map[$Matches[1]] = $Matches[2].Trim('"', "'") }
    }
  }
  return $map
}

function Pick-Services {
  if ($Service) {
    $s = $Services | Where-Object { $_.Name -eq $Service }
    if (-not $s) { throw "Unknown service '$Service'. Choose from: $(($Services | ForEach-Object Name) -join ', ')" }
    return @($s)
  }
  return $Services
}

function New-Cluster {
  Require docker; Require kind; Require kubectl
  Run docker @('info', '--format', '{{.ServerVersion}}')
  $prevEap = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try { $existing = @(& kind get clusters 2>$null) } finally { $ErrorActionPreference = $prevEap }
  if ($existing -contains $Cluster) {
    Write-Host "kind cluster '$Cluster' already exists - skipping create." -ForegroundColor Yellow
  } else {
    Run kind @('create', 'cluster', '--config', (Join-Path $Root 'infra/k8s/kind-config.yaml'))
  }
  Run kubectl @('config', 'use-context', "kind-$Cluster")
  Run kubectl @('get', 'nodes')
}

function Build-Images {
  Require docker
  foreach ($s in Pick-Services) {
    $image = "mckesson/$($s.Name):$Tag"
    Write-Host "`n=== Building $image ===" -ForegroundColor Cyan
    if ($s.Kind -eq 'web') {
      # Vite bakes VITE_* in at build time. Values come from the app's local .env
      # (non-secret: Okta issuer + client ID), falling back to .env.example.
      $envFile = Join-Path $Root "$($s.Dir)/.env"
      if (-not (Test-Path $envFile)) { $envFile = Join-Path $Root "$($s.Dir)/.env.example" }
      $v = Read-EnvFile $envFile
      $provider = if ($v['VITE_AUTH_PROVIDER']) { $v['VITE_AUTH_PROVIDER'] } else { 'okta' }
      $dockerArgs = @(
        'build', '-f', 'infra/docker/web.Dockerfile',
        '--build-arg', "APP=$($s.Name)",
        '--build-arg', "VITE_API_BASE_URL=$($s.ApiUrl)",
        '--build-arg', "VITE_AUTH_PROVIDER=$provider",
        '--build-arg', "VITE_OKTA_ISSUER=$($v['VITE_OKTA_ISSUER'])",
        '--build-arg', "VITE_OKTA_CLIENT_ID=$($v['VITE_OKTA_CLIENT_ID'])",
        '-t', $image, '.'
      )
      Push-Location $Root; try { Run docker $dockerArgs } finally { Pop-Location }
    } else {
      Push-Location $Root
      try { Run docker @('build', '-f', $s.Dockerfile, '-t', $image, $s.Context) } finally { Pop-Location }
    }
  }
}

function Load-Images {
  Require kind
  foreach ($s in Pick-Services) {
    Run kind @('load', 'docker-image', "mckesson/$($s.Name):$Tag", '--name', $Cluster)
  }
}

function Get-SecretValue($name, $key) {
  # Returns the decoded value, or $null if the secret/key doesn't exist.
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try { $b64 = & kubectl -n $Namespace get secret $name -o "jsonpath={.data.$key}" 2>$null } finally { $ErrorActionPreference = $prev }
  if ($LASTEXITCODE -ne 0 -or -not $b64) { return $null }
  return [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64))
}

function Apply-Secret($name, [string[]]$literals) {
  # Idempotent create/update. Calls kubectl directly (not Run) so values aren't echoed.
  $yaml = & kubectl -n $Namespace create secret generic $name @literals --dry-run=client -o yaml
  if ($LASTEXITCODE -ne 0) { throw "failed to render secret $name" }
  $yaml | & kubectl apply -f -
  if ($LASTEXITCODE -ne 0) { throw "failed to apply secret $name" }
}

function Sync-Secrets {
  Require kubectl
  $envFile = Join-Path $Root 'apps/bff-customer/.env'
  if (-not (Test-Path $envFile)) {
    throw "apps/bff-customer/.env not found. Copy apps/bff-customer/.env.example to .env and fill it in first."
  }
  # Ensure namespace exists, then create/update the Secrets idempotently.
  Run kubectl @('apply', '-f', (Join-Path $Root 'infra/k8s/base/namespace.yaml'))
  $yaml = & kubectl -n $Namespace create secret generic bff-customer-env --from-env-file=$envFile --dry-run=client -o yaml
  if ($LASTEXITCODE -ne 0) { throw 'failed to render secret' }
  $yaml | & kubectl apply -f -
  if ($LASTEXITCODE -ne 0) { throw 'failed to apply secret' }

  # --- PostgreSQL credentials -------------------------------------------------
  # Keep the existing password if the secret is already there: the database
  # volume was initialised with it, so a new random one would lock you out.
  $dbUser = 'mckesson'; $dbName = 'mckesson'
  $dbPass = Get-SecretValue 'postgres-credentials' 'POSTGRES_PASSWORD'
  if (-not $dbPass) {
    $bytes = New-Object byte[] 18
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    # URL-safe (alphanumeric only) so it can sit in DATABASE_URL unescaped.
    $dbPass = ([Convert]::ToBase64String($bytes)) -replace '[^A-Za-z0-9]', 'x'
    Write-Host 'Generated a new random Postgres password (stored only in the cluster Secret).' -ForegroundColor Yellow
  }
  Apply-Secret 'postgres-credentials' @("--from-literal=POSTGRES_USER=$dbUser", "--from-literal=POSTGRES_PASSWORD=$dbPass", "--from-literal=POSTGRES_DB=$dbName")
  # Overrides any localhost DATABASE_URL from your .env (bff-customer-db is listed after it).
  Apply-Secret 'bff-customer-db' @("--from-literal=DATABASE_URL=postgresql://${dbUser}:${dbPass}@postgres.${Namespace}.svc.cluster.local:5432/${dbName}")
}

function Invoke-Migrate {
  # Alembic migrations + fixture seed against the in-cluster Postgres.
  Run kubectl @('-n', $Namespace, 'rollout', 'status', 'statefulset/postgres', '--timeout=240s')
  Run kubectl @('-n', $Namespace, 'delete', 'job', 'bff-customer-migrate', '--ignore-not-found')
  Run kubectl @('apply', '-f', (Join-Path $Root 'infra/k8s/jobs/bff-customer-migrate.yaml'))
  try {
    Run kubectl @('-n', $Namespace, 'wait', '--for=condition=complete', 'job/bff-customer-migrate', '--timeout=300s')
  } catch {
    & kubectl -n $Namespace logs job/bff-customer-migrate --all-containers --tail=50
    throw "Migration failed - see logs above. ($_)"
  }
  & kubectl -n $Namespace logs job/bff-customer-migrate --tail=20
}

function Deploy {
  Require kubectl
  Run kubectl @('apply', '-k', (Join-Path $Root 'infra/k8s/base'))
  Invoke-Migrate
  foreach ($s in $Services) {
    Run kubectl @('-n', $Namespace, 'rollout', 'status', "deployment/$($s.Name)", '--timeout=180s')
  }
  Show-Status
}

function Show-Status {
  Run kubectl @('-n', $Namespace, 'get', 'pods', '-o', 'wide')
  Run kubectl @('-n', $Namespace, 'get', 'svc')
  Write-Host @"

Open:
  web-customer     http://localhost:5173
  web-internal     http://localhost:5174
  bff-customer     http://127.0.0.1:8000/docs
  bff-internal     http://127.0.0.1:8001/docs
  example-service  http://127.0.0.1:8002/docs
"@ -ForegroundColor Green
}

switch ($Command) {
  'cluster' { New-Cluster }
  'build'   { Build-Images }
  'load'    { Load-Images }
  'secrets' { Sync-Secrets }
  'deploy'  { Deploy }
  'migrate' { Invoke-Migrate }
  'psql'    { Run kubectl @('-n', $Namespace, 'exec', '-it', 'statefulset/postgres', '--', 'sh', '-c', 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"') }
  'db-forward' {
    Write-Host 'Postgres on localhost:5433 (5432 left free for any local Postgres). Ctrl+C to stop.' -ForegroundColor Green
    Write-Host 'User/db: mckesson. Password: kubectl -n mckesson get secret postgres-credentials -o jsonpath="{.data.POSTGRES_PASSWORD}" | base64 -d' -ForegroundColor DarkGray
    Run kubectl @('-n', $Namespace, 'port-forward', 'svc/postgres', '5433:5432')
  }
  'up' {
    New-Cluster; Build-Images; Load-Images; Sync-Secrets; Deploy
  }
  'redeploy' {
    # Rebuild -> load into kind -> restart pods (tag is reused, so restart is required).
    Build-Images; Load-Images
    foreach ($s in Pick-Services) {
      Run kubectl @('-n', $Namespace, 'rollout', 'restart', "deployment/$($s.Name)")
      Run kubectl @('-n', $Namespace, 'rollout', 'status', "deployment/$($s.Name)", '--timeout=180s')
    }
  }
  'status'  { Show-Status }
  'down'    { Run kind @('delete', 'cluster', '--name', $Cluster) }
  default   { Get-Help $PSCommandPath -Detailed }
}
