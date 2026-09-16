param(
    [string]$OutputDirectory = "backups",
    [string]$DatabaseUrl = $env:BACKEND_DATABASE_URL
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Get-ConnectionParts([string]$Url) {
    if ([string]::IsNullOrWhiteSpace($Url)) {
        throw "BACKEND_DATABASE_URL or -DatabaseUrl is required"
    }
    $normalized = $Url -replace "^[^:]+://", "postgresql://"
    $uri = [Uri]$normalized
    if ($uri.Host -eq "" -or $uri.AbsolutePath.Trim("/") -eq "") {
        throw "Database URL must include host and database name"
    }
    $userInfo = $uri.UserInfo.Split(":", 2)
    if ($userInfo.Count -ne 2 -or [string]::IsNullOrWhiteSpace($userInfo[1])) {
        throw "Database URL must include a password; use a secret manager"
    }
    [pscustomobject]@{
        Host = $uri.Host
        Port = if ($uri.Port -gt 0) { $uri.Port } else { 5432 }
        User = [Uri]::UnescapeDataString($userInfo[0])
        Password = [Uri]::UnescapeDataString($userInfo[1])
        Database = $uri.AbsolutePath.Trim("/").Split("/")[0]
    }
}

$pgDump = Get-Command pg_dump -ErrorAction SilentlyContinue
if ($null -eq $pgDump) { throw "pg_dump is required on PATH" }
$connection = Get-ConnectionParts $DatabaseUrl
$directory = [IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Path $directory -Force | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$backupPath = Join-Path $directory "$($connection.Database)-$timestamp.dump"

$env:PGPASSWORD = $connection.Password
try {
    & $pgDump.Source --format=custom --file=$backupPath --host=$($connection.Host) `
        --port=$($connection.Port) --username=$($connection.User) --dbname=$($connection.Database) `
        --no-owner --no-privileges
    if ($LASTEXITCODE -ne 0) { throw "pg_dump failed" }
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}

if (-not (Test-Path -LiteralPath $backupPath) -or (Get-Item -LiteralPath $backupPath).Length -eq 0) {
    throw "pg_dump did not create a non-empty backup"
}
Write-Output "Backup created: $backupPath"
