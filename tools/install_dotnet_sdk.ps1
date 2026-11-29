param(
    [string]$Channel,
    [string]$InstallDir = ".dotnet"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$target = Join-Path $root $InstallDir
$installScript = Join-Path $env:TEMP "kindle-epub-fixer-dotnet-install.ps1"
$sdkVersion = (Get-Content -LiteralPath (Join-Path $root "global.json") -Raw | ConvertFrom-Json).sdk.version
$sdkArgs = if ($Channel) { @("-Channel", $Channel) } else { @("-Version", $sdkVersion) }

Invoke-WebRequest -Uri "https://dot.net/v1/dotnet-install.ps1" -OutFile $installScript
& powershell -NoProfile -ExecutionPolicy Bypass -File $installScript @sdkArgs -InstallDir $target
if ($LASTEXITCODE -ne 0) {
    throw ".NET SDK installation failed with exit code $LASTEXITCODE"
}

Write-Host "Installed .NET SDK to $target"
Write-Host "Use: $target\dotnet.exe --info"
