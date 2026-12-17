[CmdletBinding()]
param(
    [ValidateSet('Debug','Local','Release')]
    [string]$Mode = 'Local',
    [switch]$InstallMissing
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
& "$PSScriptRoot\setup_android.ps1" -InstallMissing:$InstallMissing
$android = Join-Path $root 'android'
$buildTools = Join-Path $env:ANDROID_HOME 'build-tools\36.0.0'
$variant = if ($Mode -eq 'Debug') { 'debug' } else { 'release' }
$tasks = @(':app:testDebugUnitTest', ':app:lintDebug', ':app:assembleDebugAndroidTest')
if ($Mode -eq 'Debug') {
    $tasks += ':app:assembleDebug'
} else {
    $tasks += @(':app:lintRelease', ':app:assembleRelease')
}
if ($Mode -eq 'Local') { $tasks += '-PlocalTestSigning=true' }
& "$android\gradlew.bat" -p $android --warning-mode=all --console=plain @tasks
if ($LASTEXITCODE) { throw 'Android build failed.' }
$name = if ($Mode -eq 'Release') { 'app-release-unsigned.apk' } else { "app-$variant.apk" }
$apk = Join-Path $android "app\build\outputs\apk\$variant\$name"
& $env:BUILD_PYTHON "$android\native\check_apk.py" $apk
if ($LASTEXITCODE) { throw 'Native library alignment check failed.' }
& "$buildTools\zipalign.exe" -c -P 16 4 $apk
if ($LASTEXITCODE) { throw 'APK zip alignment check failed.' }
if ($Mode -ne 'Release') {
    & "$buildTools\apksigner.bat" verify --verbose $apk
    if ($LASTEXITCODE) { throw 'APK signature verification failed.' }
}
$destination = Join-Path $root 'dist\android'
[void][IO.Directory]::CreateDirectory($destination)
$output = Join-Path $destination "Kindle-EPUB-Fixer-$Mode.apk"
Copy-Item -LiteralPath $apk -Destination $output -Force
$hash = (Get-FileHash $output -Algorithm SHA256).Hash.ToLowerInvariant()
[IO.File]::WriteAllText("$output.sha256", "$hash  $([IO.Path]::GetFileName($output))" + [Environment]::NewLine)
Write-Host $output
Write-Host "SHA-256 $hash"
