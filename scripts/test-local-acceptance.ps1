$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$envFile = Join-Path $repositoryRoot ".env.example"
Set-Location $repositoryRoot

$tests = @(
    "tests/integration/test_customer_accounts.py",
    "tests/integration/test_subscriptions_and_map.py",
    "tests/integration/test_payment_flow.py::test_fake_equipment_to_settlement_end_to_end",
    "tests/integration/test_payment_flow.py::test_full_api_fake_flow_has_no_duplicate_side_effects",
    "tests/integration/test_wash_session_topups.py",
    "tests/integration/test_dev_auth_diagnostics.py",
    "tests/test_cors.py",
    "tests/unit/test_test_database_isolation.py"
)

Write-Host "[CHECK] Isolated customer-flow acceptance suite"
& docker compose --env-file $envFile run --rm backend pytest -q @tests
if ($LASTEXITCODE -ne 0) {
    throw "Local acceptance suite failed"
}
Write-Host "[PASS] Auth, product, fake-payment, and security acceptance"
