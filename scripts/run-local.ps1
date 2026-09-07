param(
    [switch]$Quick,
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$envFile = Join-Path $repositoryRoot ".env.example"
$localPubCache = Join-Path $env:LOCALAPPDATA "Pub\Cache"
if (-not (Test-Path -LiteralPath $localPubCache)) {
    throw "Local Dart package cache not found at $localPubCache"
}
$env:LOCAL_PUB_CACHE = $localPubCache.Replace("\", "/")
$env:MOBILE_SOURCE_FINGERPRINT = [guid]::NewGuid().ToString("N")
$composePrefix = @("compose", "--env-file", $envFile, "--profile", "local", "--profile", "gateway")
Set-Location $repositoryRoot

function Write-Check([string]$Message) {
    Write-Host "[CHECK] $Message" -ForegroundColor Cyan
}

function Write-Pass([string]$Message) {
    Write-Host "[PASS]  $Message" -ForegroundColor Green
}

function Invoke-Compose([string[]]$ComposeArgs) {
    & docker @composePrefix @ComposeArgs
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose failed: $($ComposeArgs -join ' ')"
    }
}

function Wait-Url([string]$Name, [string]$Url, [int]$Attempts = 60) {
    Write-Check "Waiting for $Name at $Url"
    for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 5
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 400) {
                Write-Pass "$Name reachable"
                return $response
            }
        } catch {
            if ($attempt -eq $Attempts) { throw }
        }
        Start-Sleep -Seconds 2
    }
    throw "$Name did not become reachable"
}

function Invoke-JsonPost([string]$Url, [hashtable]$Body) {
    return Invoke-RestMethod -Method Post -Uri $Url -ContentType "application/json" `
        -Body ($Body | ConvertTo-Json -Compress) -TimeoutSec 10
}

function Assert-ChallengeUnavailable([string]$ChallengeId) {
    try {
        Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/dev/auth/challenges/$ChallengeId" `
            -TimeoutSec 10 | Out-Null
    } catch {
        if ([int]$_.Exception.Response.StatusCode -eq 404) { return }
        throw
    }
    throw "Consumed development challenge remained available"
}

Write-Check "Docker engine"
& docker info *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker Desktop is not running" }
Write-Pass "Docker engine is running"

Write-Check "Repository identity"
$gitRoot = (& git rev-parse --show-toplevel).Trim().Replace("/", "\")
if ($LASTEXITCODE -ne 0 -or $gitRoot -ne $repositoryRoot) {
    throw "Run this command from the AllWashing repository"
}
$branch = (& git branch --show-current).Trim()
$head = (& git rev-parse HEAD).Trim()
Write-Pass "Repository $repositoryRoot"
Write-Host "Git branch: $branch"
Write-Host "Git HEAD:   $head"

Write-Check "Fail-closed local provider configuration"
$configText = & docker @composePrefix config --format json
if ($LASTEXITCODE -ne 0) { throw "Unable to resolve Docker Compose configuration" }
$config = ($configText -join "`n") | ConvertFrom-Json
$backendEnvironment = $config.services.backend.environment
$required = @{
    APP_ENV = "development"
    BACKEND_SMS_PROVIDER = "fake"
    BACKEND_EMAIL_PROVIDER = "fake"
    BACKEND_PAYMENT_PROVIDER = "fake"
    BACKEND_PAYMENT_PROVIDER_MODE = "sandbox"
    BACKEND_ALLOW_FAKE_PAYMENT_PROVIDER = "true"
    BACKEND_EQUIPMENT_PROVIDER = "fake"
    BACKEND_DEV_AUTH_DIAGNOSTICS = "true"
}
foreach ($entry in $required.GetEnumerator()) {
    $actual = [string]$backendEnvironment.($entry.Key)
    if ($actual.ToLowerInvariant() -ne $entry.Value) {
        throw "Unsafe local setting $($entry.Key)=$actual; expected $($entry.Value)"
    }
}
Write-Pass "Development and fake-provider boundaries are explicit"

Write-Check "Building backend, Vue, pinned Flutter toolchain, gateway, and worker images"
Invoke-Compose @("build", "backend", "web", "flutter-toolchain", "wash-gateway", "dev-worker")
Write-Pass "Service and verification images built"

Write-Check "Starting PostgreSQL and Redis without removing volumes"
Invoke-Compose @("up", "--detach", "--wait", "--wait-timeout", "120", "postgres", "redis")
Write-Pass "PostgreSQL and Redis healthy"

if (-not $Quick) {
    Write-Check "Backend full suite run 1 of 2 (isolated allwashing_test database)"
    Invoke-Compose @("run", "--rm", "backend", "pytest", "-q")
    Write-Pass "Backend full suite run 1"

    Write-Check "Backend full suite run 2 of 2 (isolated allwashing_test database)"
    Invoke-Compose @("run", "--rm", "backend", "pytest", "-q")
    Write-Pass "Backend full suite run 2"

    Write-Check "Backend Ruff, formatting, and MyPy"
    Invoke-Compose @("run", "--rm", "--no-deps", "backend", "ruff", "check", ".")
    Invoke-Compose @("run", "--rm", "--no-deps", "backend", "ruff", "format", "--check", ".")
    Invoke-Compose @("run", "--rm", "--no-deps", "backend", "mypy", "app")
    Write-Pass "Backend static checks"

    Write-Check "Gateway tests and lint"
    Invoke-Compose @("run", "--rm", "--no-deps", "wash-gateway", "pytest", "-q")
    Invoke-Compose @("run", "--rm", "--no-deps", "wash-gateway", "ruff", "check", ".")
    Write-Pass "Gateway checks"

    & (Join-Path $PSScriptRoot "test-local-acceptance.ps1")
    if ($LASTEXITCODE -ne 0) { throw "Acceptance script failed" }
} else {
    Write-Host "[SKIP]  Full regression suite (--quick requested)" -ForegroundColor Yellow
}

Write-Check "Flutter dependencies from the host cache, inside pinned Docker Flutter 3.47.1"
Invoke-Compose @("run", "--rm", "--no-deps", "flutter-toolchain", "pub", "get", "--offline", "--enforce-lockfile")
if (-not $Quick) {
    Invoke-Compose @("run", "--rm", "--no-deps", "flutter-toolchain", "analyze")
    Invoke-Compose @("run", "--rm", "--no-deps", "flutter-toolchain", "test")
}
Invoke-Compose @(
    "run", "--rm", "--no-deps", "flutter-toolchain", "build", "web", "--release",
    "--no-web-resources-cdn",
    "--dart-define=API_BASE_URL=http://127.0.0.1:8000",
    "--dart-define=DEV_AUTH_DIAGNOSTICS=true"
)
$fingerprintFile = Join-Path $repositoryRoot "apps\mobile\build\web\.allwashing-source-fingerprint"
[System.IO.File]::WriteAllText($fingerprintFile, $env:MOBILE_SOURCE_FINGERPRINT)
Invoke-Compose @("build", "mobile-web")
Write-Pass "Current Flutter source verified and packaged for Web"

Write-Check "Starting migrated application stack"
Invoke-Compose @(
    "up", "--detach", "--wait", "--wait-timeout", "240",
    "backend", "dev-worker", "wash-gateway", "web", "mobile-web"
)
Write-Pass "Application containers running"

Write-Check "Additive idempotent development seed"
Invoke-Compose @("exec", "-T", "backend", "python", "-m", "scripts.seed_demo")
Write-Pass "Development data seeded; existing records preserved"

$null = Wait-Url "backend health" "http://127.0.0.1:8000/health"
$null = Wait-Url "backend readiness" "http://127.0.0.1:8000/ready"
$null = Wait-Url "admin Web" "http://127.0.0.1:8080"
$customerIndex = Wait-Url "customer Web" "http://127.0.0.1:9191"

Write-Check "Canonical six-wash development catalog"
$acceptanceStatus = Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/api/v1/dev/local-acceptance/status" -TimeoutSec 10
if ($acceptanceStatus.demo.washes -ne 6) {
    throw "Expected 6 canonical demo washes, found $($acceptanceStatus.demo.washes)"
}
foreach ($plan in @("FREE", "PLUS", "MAX")) {
    if ($acceptanceStatus.demo.by_plan.$plan -ne 2) {
        throw "Expected 2 $plan-access demo washes, found $($acceptanceStatus.demo.by_plan.$plan)"
    }
}
Write-Pass "Demo catalog has 2 FREE, 2 PLUS, and 2 MAX washes"

Write-Check "CORS preflight from both supported customer origins"
foreach ($origin in @("http://localhost:9191", "http://127.0.0.1:9191")) {
    $cors = Invoke-WebRequest -UseBasicParsing -Method Options `
        -Uri "http://127.0.0.1:8000/api/v1/auth/request-code" `
        -Headers @{
            Origin = $origin
            "Access-Control-Request-Method" = "POST"
            "Access-Control-Request-Headers" = "content-type"
        } -TimeoutSec 10
    if ($cors.Headers["Access-Control-Allow-Origin"] -ne $origin) {
        throw "CORS did not allow $origin"
    }
}
Write-Pass "Development CORS is origin-specific"

Write-Check "Human-usable fake phone/email challenge lifecycle"
$phone = "+37529$((Get-Random -Minimum 2000000 -Maximum 9999999))"
$phoneRequest = Invoke-JsonPost `
    "http://127.0.0.1:8000/api/v1/auth/registration/phone/request-code" `
    @{ phone = $phone }
$phoneDiagnostic = Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/api/v1/dev/auth/challenges/$($phoneRequest.challenge_id)" `
    -TimeoutSec 10
$phoneProof = Invoke-JsonPost `
    "http://127.0.0.1:8000/api/v1/auth/registration/phone/verify" `
    @{ phone = $phone; code = $phoneDiagnostic.code }
Assert-ChallengeUnavailable $phoneRequest.challenge_id

$email = "local-$([guid]::NewGuid().ToString('N'))@example.com"
$emailRequest = Invoke-JsonPost `
    "http://127.0.0.1:8000/api/v1/auth/registration/email/request-verification" `
    @{ registration_token = $phoneProof.registration_token; email = $email }
$emailDiagnostic = Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/api/v1/dev/auth/challenges/$($emailRequest.challenge_id)" `
    -TimeoutSec 10
$null = Invoke-JsonPost `
    "http://127.0.0.1:8000/api/v1/auth/registration/email/verify" `
    @{
        registration_token = $phoneProof.registration_token
        challenge_id = $emailRequest.challenge_id
        code = $emailDiagnostic.code
    }
Assert-ChallengeUnavailable $emailRequest.challenge_id
$phoneDiagnostic = $null
$emailDiagnostic = $null
Write-Pass "Fake codes can be retrieved per challenge and cannot be replayed"

Write-Check "Current Flutter Web static assets and compiled API base"
if ($customerIndex.Content -notmatch "flutter_bootstrap.js") {
    throw "Customer index is not the current Flutter bootstrap"
}
$bootstrap = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:9191/flutter_bootstrap.js" -TimeoutSec 10
$mainJs = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:9191/main.dart.js" -TimeoutSec 30
if ($bootstrap.StatusCode -ne 200 -or $mainJs.StatusCode -ne 200) {
    throw "Flutter JavaScript assets did not load"
}
if ($mainJs.Content -notmatch "127\.0\.0\.1:8000" -or $mainJs.Content -match "10\.0\.2\.2:8000") {
    throw "Flutter Web was compiled with the wrong backend API base"
}
Write-Pass "Current Flutter assets use http://127.0.0.1:8000"

Write-Check "Headless browser initialization smoke"
$browserCandidates = @(
    "C:\Program Files\Google\Chrome\Application\chrome.exe",
    "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
)
$browser = $browserCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if ($null -ne $browser) {
    $browserProfile = Join-Path ([System.IO.Path]::GetTempPath()) "allwashing-browser-$([guid]::NewGuid().ToString('N'))"
    New-Item -ItemType Directory -Path $browserProfile | Out-Null
    try {
        $dom = & $browser --headless=new --disable-gpu --no-first-run `
            "--user-data-dir=$browserProfile" --virtual-time-budget=10000 `
            --dump-dom "http://127.0.0.1:9191" 2>$null | Out-String
        if ($LASTEXITCODE -ne 0 -or $dom -notmatch "(flutter-view|flt-glass-pane|AllWashing)") {
            throw "Headless browser did not initialize the Flutter page"
        }
        Write-Pass "Headless browser loaded the Flutter application"
    } finally {
        $resolvedTemp = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath())
        $resolvedProfile = [System.IO.Path]::GetFullPath($browserProfile)
        if ($resolvedProfile.StartsWith($resolvedTemp, [System.StringComparison]::OrdinalIgnoreCase)) {
            Remove-Item -LiteralPath $resolvedProfile -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
} else {
    throw "Chrome or Edge is required for real-browser acceptance"
}

Write-Check "Complete real-browser customer journey"
$node = Get-Command node -ErrorAction SilentlyContinue
$npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
if ($null -eq $node -or $null -eq $npm) {
    throw "Node.js and npm are required for real-browser acceptance"
}
$playwrightModule = Join-Path $repositoryRoot "apps\web\node_modules\playwright-core"
if (-not (Test-Path -LiteralPath $playwrightModule)) {
    throw "Vue dependencies are missing. Run npm ci in apps/web before local acceptance."
}
$env:CHROME_PATH = $browser
& npm.cmd --prefix (Join-Path $repositoryRoot "apps\web") run test:e2e:customer
if ($LASTEXITCODE -ne 0) { throw "Real-browser customer acceptance failed" }
Write-Pass "Registration, auth, subscriptions, reservation, and payment browser journey"

Write-Check "Final service status"
$runningServices = & docker @composePrefix ps --status running --services
if ($LASTEXITCODE -ne 0) { throw "Unable to read final service state" }
foreach ($service in @("backend", "dev-worker", "mobile-web", "postgres", "redis", "wash-gateway", "web")) {
    if ($runningServices -notcontains $service) {
        throw "Required service is not running: $service"
    }
}
Invoke-Compose @("ps")

Write-Host ""
Write-Host "==================================================" -ForegroundColor Green
Write-Host "ALLWASHING LOCAL ACCEPTANCE READY" -ForegroundColor Green
Write-Host "==================================================" -ForegroundColor Green
Write-Host "Backend:  http://127.0.0.1:8000"
Write-Host "Swagger:  http://127.0.0.1:8000/docs"
Write-Host "Customer: http://127.0.0.1:9191"
Write-Host "Admin:    http://127.0.0.1:8080"
Write-Host "Dashboard:http://127.0.0.1:8080/local-acceptance"
Write-Host ""
Write-Host "Providers:"
Write-Host "SMS     fake"
Write-Host "Email   fake"
Write-Host "Payment fake"
Write-Host "Equipment fake"
Write-Host ""
Write-Host "Demo:"
Write-Host "Washes  6 (FREE 2 / PLUS 2 / MAX 2)"
Write-Host ""
Write-Host "Automated acceptance:"
Write-Host "Backend      PASS"
Write-Host "Flutter      PASS"
Write-Host "Vue          PASS"
Write-Host "Browser E2E  PASS"
Write-Host ""
Write-Host "Manual registration:"
Write-Host "1. Open Customer and click Register."
Write-Host "2. Enter a new Belarus phone and account details."
Write-Host "3. Request phone verification and use the displayed DEV code."
Write-Host "4. Use the displayed DEV email code."
Write-Host "5. Finish registration and confirm the FREE plan."
Write-Host "6. Open Map, reserve a station, and use the fake card checkout."
Write-Host ""
Write-Host "READY FOR MANUAL ACCEPTANCE" -ForegroundColor Green
Write-Host "==================================================" -ForegroundColor Green

if ($OpenBrowser) {
    Start-Process "http://127.0.0.1:9191"
}
