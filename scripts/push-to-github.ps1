param(
    [string]$RemoteUrl = "https://github.com/trepyrik/AllWashing.git"
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "Git is not installed or is not available in PATH."
}

if ((git status --porcelain).Length -gt 0) {
    throw "Working tree is not clean. Commit or discard local changes first."
}

$originExists = git remote 2>$null | Select-String -SimpleMatch "origin"
if ($originExists) {
    git remote set-url origin $RemoteUrl
} else {
    git remote add origin $RemoteUrl
}

git branch -M main

Write-Host "Checking access to the private repository..."
git ls-remote origin | Out-Null

$remoteMain = git ls-remote --heads origin main
if ($remoteMain) {
    Write-Warning "Remote main already contains commits. The script will not force-push."
    Write-Host "Run: git fetch origin"
    Write-Host "Then inspect: git log --oneline --graph --decorate --all"
    exit 2
}

git push -u origin main
Write-Host "AllWashing was pushed successfully."
