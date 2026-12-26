#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$KeyStore,
    [Security.SecureString]$StorePassword,
    [ValidatePattern('^[0-9a-fA-F]{64}$')]
    [string]$CertificateSha256 = '4d6037f4835c4d323304ba3bce449102d8e4766dc61638aa67d1474a5c777bbc',
    [string]$ProfileDirectory = (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'KindleEpubFixerSigning'),
    [switch]$VerifyOnly
)

$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'Use PowerShell 7.2 or newer on Windows.' }
$source = (Resolve-Path -LiteralPath $KeyStore).Path
$store = Join-Path $ProfileDirectory 'android-release.p12'
$protected = Join-Path $ProfileDirectory 'android-release.dpapi'
if (-not $VerifyOnly -and ((Test-Path -LiteralPath $store) -or (Test-Path -LiteralPath $protected))) {
    throw 'Existing signing profile. Nothing was replaced. Use -VerifyOnly to check the backup.'
}

function Write-NewSigningFile([string]$Path, [byte[]]$Data) {
    $stream = [IO.File]::Open($Path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try { $stream.Write($Data, 0, $Data.Length) } finally { $stream.Dispose() }
}

$prompted = $null -eq $StorePassword
if ($prompted) { $StorePassword = Read-Host 'PKCS#12 password' -AsSecureString }
try {
    $bytes = [IO.File]::ReadAllBytes($source)
    $cert = [Security.Cryptography.X509Certificates.X509Certificate2]::new(
        $bytes, $StorePassword, [Security.Cryptography.X509Certificates.X509KeyStorageFlags]::EphemeralKeySet)
    $algorithm = [Security.Cryptography.HashAlgorithmName]::SHA256
    $fingerprint = $cert.GetCertHashString($algorithm).ToLowerInvariant()
    if ($fingerprint -ne $CertificateSha256 -or -not $cert.HasPrivateKey) {
        throw 'Wrong certificate or missing signing key. No profile was written.'
    }
    $privateKey = [Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($cert)
    $publicKey = [Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPublicKey($cert)
    $challenge = [Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
    $padding = [Security.Cryptography.RSASignaturePadding]::Pkcs1
    $signature = $privateKey.SignData($challenge, $algorithm, $padding)
    if (-not $publicKey.VerifyData($challenge, $signature, $algorithm, $padding)) {
        throw 'Signing test failed. No profile was written.'
    }
    Write-Output "Verified private key and signing certificate SHA-256 $fingerprint"
    if ($VerifyOnly) { return }

    $encrypted = ConvertFrom-SecureString -SecureString $StorePassword
    [void][IO.Directory]::CreateDirectory($ProfileDirectory)
    Write-NewSigningFile $store $bytes
    Write-NewSigningFile $protected ([Text.Encoding]::ASCII.GetBytes($encrypted))
    Write-Output 'Signing profile restored for the current Windows account.'
} finally {
    if ($privateKey) { $privateKey.Dispose() }
    if ($publicKey) { $publicKey.Dispose() }
    if ($cert) { $cert.Dispose() }
    if ($prompted) { $StorePassword.Dispose() }
}
