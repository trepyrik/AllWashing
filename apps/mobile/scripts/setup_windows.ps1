$ErrorActionPreference = 'Stop'

$flutterCommand = Get-Command flutter -ErrorAction SilentlyContinue
if ($null -eq $flutterCommand) {
    throw 'Flutter SDK was not found. Install Flutter and add flutter\bin to PATH.'
}

$mobileRoot = Split-Path -Parent $PSScriptRoot
Push-Location $mobileRoot

try {
    Write-Host 'Generating the Android project for the existing Flutter app...' -ForegroundColor Cyan
    flutter create --platforms=android --project-name all_washing_mobile .
    if ($LASTEXITCODE -ne 0) {
        throw 'flutter create failed.'
    }

    $debugManifestPath = Join-Path $mobileRoot 'android\app\src\debug\AndroidManifest.xml'
    if (-not (Test-Path -LiteralPath $debugManifestPath)) {
        throw "Debug AndroidManifest.xml was not found: $debugManifestPath"
    }

    [xml]$debugManifest = Get-Content -LiteralPath $debugManifestPath -Raw
    $androidNamespace = 'http://schemas.android.com/apk/res/android'
    $applicationNode = $debugManifest.SelectSingleNode('/manifest/application')
    if ($null -eq $applicationNode) {
        $applicationNode = $debugManifest.CreateElement('application')
        [void]$debugManifest.DocumentElement.AppendChild($applicationNode)
    }

    [void]$applicationNode.SetAttribute(
        'usesCleartextTraffic',
        $androidNamespace,
        'true'
    )

    $permissionNodes = $debugManifest.SelectNodes('/manifest/uses-permission')
    $hasInternetPermission = $false
    foreach ($permissionNode in $permissionNodes) {
        if ($permissionNode.GetAttribute('name', $androidNamespace) -eq 'android.permission.INTERNET') {
            $hasInternetPermission = $true
            break
        }
    }

    if (-not $hasInternetPermission) {
        $internetPermission = $debugManifest.CreateElement('uses-permission')
        [void]$internetPermission.SetAttribute(
            'name',
            $androidNamespace,
            'android.permission.INTERNET'
        )
        [void]$debugManifest.DocumentElement.InsertBefore(
            $internetPermission,
            $applicationNode
        )
    }

    $debugManifest.Save($debugManifestPath)
    Write-Host 'Local HTTP access is enabled for debug builds only.' -ForegroundColor Green

    Write-Host 'Installing Flutter dependencies...' -ForegroundColor Cyan
    flutter pub get
    if ($LASTEXITCODE -ne 0) {
        throw 'flutter pub get failed.'
    }

    Write-Host ''
    Write-Host 'Android project is ready.' -ForegroundColor Green
    Write-Host 'Start the emulator and run:' -ForegroundColor Cyan
    Write-Host 'flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000'
}
finally {
    Pop-Location
}
