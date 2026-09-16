param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [Parameter(Mandatory = $true)]
    [ValidatePattern("^[A-Za-z_][A-Za-z0-9_]{0,62}$")]
    [string]$TargetDatabase,
    [string]$DatabaseUrl = $env:BACKEND_DATABASE_URL,
    [switch]$AllowExistingTarget
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Get-ConnectionParts([string]$Url) {
    if ([string]::IsNullOrWhiteSpace($Url)) { throw "BACKEND_DATABASE_URL or -DatabaseUrl is required" }
    $normalized = $Url -replace "^[^:]+://", "postgresql://"
    $uri = [Uri]$normalized
    $userInfo = $uri.UserInfo.Split(":", 2)
    if ($uri.Host -eq "" -or $userInfo.Count -ne 2 -or [string]::IsNullOrWhiteSpace($userInfo[1])) {
        throw "Database URL must include host, user, and password"
    }
    [pscustomobject]@{
        Host = $uri.Host
        Port = if ($uri.Port -gt 0) { $uri.Port } else { 5432 }
        User = [Uri]::UnescapeDataString($userInfo[0])
        Password = [Uri]::UnescapeDataString($userInfo[1])
        SourceDatabase = $uri.AbsolutePath.Trim("/").Split("/")[0]
    }
}

if (-not (Test-Path -LiteralPath $BackupFile -PathType Leaf)) { throw "Backup file not found" }
$pgRestore = Get-Command pg_restore -ErrorAction SilentlyContinue
$psql = Get-Command psql -ErrorAction SilentlyContinue
if ($null -eq $pgRestore -or $null -eq $psql) { throw "pg_restore and psql are required on PATH" }
$connection = Get-ConnectionParts $DatabaseUrl
if ($TargetDatabase -eq $connection.SourceDatabase) {
    throw "Target database must differ from the source database"
}

$env:PGPASSWORD = $connection.Password
try {
    $existing = & $psql --tuples-only --no-align --host=$($connection.Host) --port=$($connection.Port) `
        --username=$($connection.User) --dbname=postgres --command="SELECT 1 FROM pg_database WHERE datname = '$TargetDatabase'"
    if ($LASTEXITCODE -ne 0) { throw "Unable to inspect target database" }
    $existingText = if ($null -eq $existing) { "" } else { [string]$existing }
    if ($existingText.Trim() -eq "1") {
        if (-not $AllowExistingTarget) {
            throw "Target database already exists; use a new validation name or explicitly pass -AllowExistingTarget"
        }
    } else {
        & $psql --set=ON_ERROR_STOP=1 --host=$($connection.Host) --port=$($connection.Port) `
            --username=$($connection.User) --dbname=postgres --command="CREATE DATABASE `"$TargetDatabase`""
        if ($LASTEXITCODE -ne 0) { throw "Unable to create target database" }
    }

    $restoreArgs = @("--exit-on-error", "--no-owner", "--no-privileges", "--dbname=$TargetDatabase", $BackupFile)
    if ($AllowExistingTarget) { $restoreArgs = @("--clean", "--if-exists") + $restoreArgs }
    & $pgRestore @restoreArgs
    if ($LASTEXITCODE -ne 0) { throw "pg_restore failed" }
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
Write-Output "Backup restored into explicit target database: $TargetDatabase"
