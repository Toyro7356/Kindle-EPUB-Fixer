[CmdletBinding()]
param(
    [string]$Sdk = $env:ANDROID_HOME,
    [string]$Java = $env:JAVA_HOME,
    [string]$BuildPython = $env:BUILD_PYTHON,
    [switch]$InstallMissing
)
$ErrorActionPreference = 'Stop'
$repository = Split-Path $PSScriptRoot -Parent
$tools = Join-Path $repository 'build\android-tools'

if (-not $Sdk) {
    $Sdk = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
}
if (-not $Java) {
    $candidate = Get-ChildItem "$tools\jdk-17*" -Directory -ErrorAction SilentlyContinue | Select-Object -First 1
    $Java = if ($candidate) { $candidate.FullName } else { Join-Path $env:ProgramFiles 'Android\Android Studio\jbr' }
}
if (-not (Test-Path (Join-Path $Java 'bin\javac.exe'))) {
    throw 'JDK 17 or newer required. Set JAVA_HOME to a JDK installation.'
}
$env:JAVA_HOME = (Resolve-Path $Java).Path
$env:ANDROID_HOME = $Sdk
$env:Path = "$env:JAVA_HOME\bin;$Sdk\platform-tools;$env:Path"
if (-not $BuildPython) {
    $bundled = Get-ChildItem "$repository\build\python\cpython-3.13.*\python.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($bundled) {
        $BuildPython = $bundled.FullName
    } elseif (Get-Command py.exe -ErrorAction SilentlyContinue) {
        $BuildPython = & py.exe -3.13 -c 'import sys; print(sys.executable)'
    }
}
if (-not $BuildPython -or -not (Test-Path -LiteralPath $BuildPython)) {
    throw 'Python 3.13 is required. Set BUILD_PYTHON to the full path of its python.exe.'
}
$env:BUILD_PYTHON = (Resolve-Path -LiteralPath $BuildPython).Path
& $env:BUILD_PYTHON -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))'
if ($LASTEXITCODE) { throw 'BUILD_PYTHON must point at Python 3.13.' }

$packages = [ordered]@{
    'platform-tools' = "$Sdk\platform-tools\adb.exe"
    'platforms;android-37.2' = "$Sdk\platforms\android-37.2\android.jar"
    'build-tools;36.0.0' = "$Sdk\build-tools\36.0.0\apksigner.bat"
}
if (-not $env:ANDROID_NDK_HOME) { $env:ANDROID_NDK_HOME = "$Sdk\ndk\29.0.14206865" }
if (-not $env:ANDROID_CMAKE_HOME) { $env:ANDROID_CMAKE_HOME = "$Sdk\cmake\3.31.6" }
$packages['ndk;29.0.14206865'] = "$env:ANDROID_NDK_HOME\build\cmake\android.toolchain.cmake"
$packages['cmake;3.31.6'] = "$env:ANDROID_CMAKE_HOME\bin\cmake.exe"
$missing = @($packages.Keys | Where-Object { -not (Test-Path -LiteralPath $packages[$_]) })
if ($InstallMissing -and $missing.Count) {
    $manager = Join-Path $Sdk 'cmdline-tools\latest\bin\sdkmanager.bat'
    if (-not (Test-Path $manager)) {
        throw 'Install Android SDK Command-line Tools (latest) using Android Studio SDK Manager first.'
    }
    & $manager "--sdk_root=$Sdk" @missing
    if ($LASTEXITCODE) { throw 'SDK installation failed. Review the sdkmanager output.' }
    $missing = @($packages.Keys | Where-Object { -not (Test-Path -LiteralPath $packages[$_]) })
}
if ($missing.Count) { throw "Missing SDK components: $($missing -join ', '). Use -InstallMissing or Android Studio." }
Write-Host 'Android 17 (37.2) toolchain ready.'
