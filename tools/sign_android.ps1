#Requires -Version 7.2
[CmdletBinding()]
param([switch]$Initialize)

$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'This signing profile requires Windows DPAPI.' }
$root = Split-Path $PSScriptRoot -Parent
$apkDir = Join-Path $root 'android\app\build\outputs\apk\release'
$metadata = Get-Content (Join-Path $apkDir 'output-metadata.json') -Raw | ConvertFrom-Json
$release = $metadata.elements[0]
if ($metadata.applicationId -ne 'com.toyro7356.kindleepubfixer' -or
    $release.outputFile -ne 'app-release-unsigned.apk' -or
    $release.versionName -notmatch '^\d+\.\d+\.\d+(-[a-z0-9.]+)?$') {
    throw 'Build the unsigned release first.'
}
$unsigned = Join-Path $apkDir $release.outputFile
$export = Join-Path $root 'dist\android'
$output = Join-Path $export "KindleEpubFixer-$($release.versionName)-Android.apk"
$tools = Join-Path $env:ANDROID_HOME 'build-tools\36.0.0'
$signer = Join-Path $tools 'lib\apksigner.jar'
$java = Join-Path $env:JAVA_HOME 'bin\java.exe'
$keytool = Join-Path $env:JAVA_HOME 'bin\keytool.exe'
foreach ($file in @($java, $keytool, $unsigned, $signer)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
}
$profileDir = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'KindleEpubFixerSigning'
$store = Join-Path $profileDir 'android-release.p12'
$protected = Join-Path $profileDir 'android-release.dpapi'
$aliasName = 'kindleepubfixer'
try {
    if ($Initialize) {
        if ((Test-Path -LiteralPath $store) -or (Test-Path -LiteralPath $protected)) {
            throw 'Signing profile exists. Run without -Initialize.'
        }
        [void][IO.Directory]::CreateDirectory($profileDir)
        $env:KEF_SIGN_PASS = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
        $secure = ConvertTo-SecureString -String $env:KEF_SIGN_PASS -AsPlainText -Force
        ConvertFrom-SecureString $secure | Out-File -LiteralPath $protected -Encoding ascii -NoNewline -NoClobber
        & $keytool -genkeypair -storetype PKCS12 -keystore $store -storepass:env KEF_SIGN_PASS -alias $aliasName -keyalg RSA -keysize 4096 -validity 15000 -dname 'CN=Kindle EPUB Fixer' -noprompt
        if ($LASTEXITCODE) { throw 'Could not create the release key.' }
    } else {
        $secure = ConvertTo-SecureString -String ([IO.File]::ReadAllText($protected))
        $env:KEF_SIGN_PASS = [Net.NetworkCredential]::new('', $secure).Password
    }
    [void][IO.Directory]::CreateDirectory($export)
    & $java -jar $signer sign --ks $store --ks-key-alias $aliasName --ks-pass env:KEF_SIGN_PASS --v4-signing-enabled false --out $output $unsigned
    if ($LASTEXITCODE) { throw 'APK signing failed.' }
} finally {
    $env:KEF_SIGN_PASS = $null
    if ($secure) { $secure.Dispose() }
}
& $java -jar $signer verify --verbose --print-certs $output
if ($LASTEXITCODE) { throw 'APK signature verification failed.' }
& "$tools\zipalign.exe" -c -P 16 4 $output
if ($LASTEXITCODE) { throw 'APK zip alignment check failed.' }
$hash = (Get-FileHash -LiteralPath $output -Algorithm SHA256).Hash.ToLowerInvariant()
[IO.File]::WriteAllText("$output.sha256", "$hash  $([IO.Path]::GetFileName($output))" + [Environment]::NewLine)
Write-Host "Signed $output ($hash)"
