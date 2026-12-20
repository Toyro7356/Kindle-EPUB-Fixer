param(
    [string]$Configuration = "Release",
    [ValidateSet("onefile", "onedir")][string]$BackendLayout = "onedir",
    [switch]$Isolated
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$dist = if ($Isolated) { Join-Path $root "build\isolated-installer" } else { Join-Path $root "dist" }
$backendOutput = Join-Path $root ("build\packaged-backend-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $dist -Force | Out-Null
$localDotnet = Join-Path $root ".dotnet\dotnet.exe"
$dotnet = if (Test-Path $localDotnet) { $localDotnet } else { "dotnet" }
$dotnetCliHome = Join-Path $root "build\dotnet-cli-home"
$nugetPackages = Join-Path $root "build\nuget-packages"
$appData = Join-Path $root "build\appdata"
New-Item -ItemType Directory -Path $dotnetCliHome -Force | Out-Null
New-Item -ItemType Directory -Path $nugetPackages -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $appData "NuGet") -Force | Out-Null
$env:DOTNET_CLI_HOME = $dotnetCliHome
$env:DOTNET_SKIP_FIRST_TIME_EXPERIENCE = "1"
$env:DOTNET_NOLOGO = "1"
$env:DOTNET_CLI_TELEMETRY_OPTOUT = "1"
$env:NUGET_PACKAGES = $nugetPackages
$env:APPDATA = $appData
$nugetConfig = Join-Path $appData "NuGet\NuGet.Config"
if (-not (Test-Path $nugetConfig)) {
    @"
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <packageSources>
    <clear />
    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
  </packageSources>
</configuration>
"@ | Set-Content -LiteralPath $nugetConfig -Encoding UTF8
}
if (Test-Path $localDotnet) {
    $env:DOTNET_ROOT = Split-Path -Parent $localDotnet
    $env:PATH = "$env:DOTNET_ROOT;$env:PATH"
}
$version = (& "$root\.venv\Scripts\python.exe" -c "from src import __version__; print(__version__)").Trim()

$sdkList = & $dotnet --list-sdks 2>$null
if (-not $sdkList) {
    throw "No .NET SDK found. Run: powershell -ExecutionPolicy Bypass -File tools\install_dotnet_sdk.ps1"
}

& "$root\.venv\Scripts\python.exe" "$root\build_backend.py" --layout $BackendLayout --output $backendOutput
if ($LASTEXITCODE -ne 0) {
    throw "Backend build failed with exit code $LASTEXITCODE"
}

$project = Join-Path $root "native\KindleEpubFixer.WinUI\KindleEpubFixer.WinUI.csproj"
& $dotnet publish $project -c $Configuration -r win-x64 --self-contained true
if ($LASTEXITCODE -ne 0) {
    throw "WinUI publish failed with exit code $LASTEXITCODE"
}

$buildRoot = & $dotnet msbuild $project -nologo "-p:Configuration=$Configuration" -p:RuntimeIdentifier=win-x64 -p:SelfContained=true -getProperty:TargetDir
if ($LASTEXITCODE -ne 0 -or -not $buildRoot) {
    throw "Cannot determine the WinUI build output directory"
}
$publishRoot = Join-Path $buildRoot.Trim() "publish"
if (-not (Test-Path -LiteralPath $publishRoot -PathType Container)) {
    throw "WinUI publish output was not found at $publishRoot"
}

$setupProject = Join-Path $root "native\KindleEpubFixer.SetupUI\KindleEpubFixer.SetupUI.csproj"
& $dotnet publish $setupProject -c $Configuration -r win-x64 --self-contained true "-p:Version=$version"
if ($LASTEXITCODE -ne 0) { throw "WinUI installer publish failed" }
$setupTarget = & $dotnet msbuild $setupProject -nologo "-p:Configuration=$Configuration" -p:RuntimeIdentifier=win-x64 -p:SelfContained=true -getProperty:TargetDir
if ($LASTEXITCODE -ne 0 -or -not $setupTarget) { throw "Cannot locate the WinUI installer output" }
$setupPublish = Join-Path $setupTarget.Trim() "publish"
foreach ($resource in @("App.xbf", "SetupWindow.xbf", "KindleEpubFixer.SetupUI.pri")) {
    Copy-Item -LiteralPath (Join-Path $setupTarget.Trim() $resource) -Destination $setupPublish -Force
}

$payloadRoot = Join-Path $dist "InstallerPayload"
if (Test-Path -LiteralPath $payloadRoot) {
    if ((Resolve-Path -LiteralPath $payloadRoot).Path -ne [IO.Path]::GetFullPath((Join-Path $dist "InstallerPayload"))) {
        throw "Unsafe payload directory"
    }
    Remove-Item -LiteralPath $payloadRoot -Recurse -Force
}
$legacySingleExe = Join-Path $dist "Kindle EPUB Fixer.exe"
Remove-Item -LiteralPath $legacySingleExe -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $payloadRoot -Force | Out-Null

Copy-Item (Join-Path $publishRoot "*") $payloadRoot -Recurse -Force
foreach ($resourceName in @("App.xbf", "MainWindow.xbf", "KindleEpubFixer.WinUI.pri")) {
    $resourcePath = Join-Path $buildRoot $resourceName
    if (Test-Path $resourcePath) {
        Copy-Item -LiteralPath $resourcePath -Destination $payloadRoot -Force
    }
}
$compiledViews = Join-Path $buildRoot "Views"
if (Test-Path $compiledViews) {
    Copy-Item -LiteralPath $compiledViews -Destination (Join-Path $payloadRoot "Views") -Recurse -Force
}
if ($BackendLayout -eq "onedir") {
    $backendRoot = Join-Path $backendOutput "KindleEpubFixer.Backend"
    if (-not (Test-Path -LiteralPath (Join-Path $backendRoot "_internal\base_library.zip"))) {
        throw "Missing backend runtime"
    }
    Copy-Item -LiteralPath $backendRoot -Destination (Join-Path $payloadRoot "Backend") -Recurse -Force
} else {
    Copy-Item -LiteralPath (Join-Path $backendOutput "KindleEpubFixer.Backend.exe") -Destination $payloadRoot -Force
}
Copy-Item (Join-Path $root "fonts") (Join-Path $payloadRoot "fonts") -Recurse -Force
foreach ($asset in @("app.ico", "app-dark.ico", "app.png", "app-dark.png")) {
    $sourceIcon = Join-Path $root "native\KindleEpubFixer.WinUI\Assets\$asset"
    $publishedIcon = Join-Path $payloadRoot "Assets\$asset"
    if ((Get-FileHash -LiteralPath $sourceIcon).Hash -ne (Get-FileHash -LiteralPath $publishedIcon).Hash) {
        throw "Published application icon is stale: $asset"
    }
}
foreach ($logName in @("home-crash.log", "winui-crash.log", "launcher-error.log")) {
    Remove-Item -LiteralPath (Join-Path $payloadRoot $logName) -ErrorAction SilentlyContinue
}

$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) {
    throw "Cannot find .NET Framework C# compiler for installer: $csc"
}

$launcherIcon = Join-Path $root "native\KindleEpubFixer.WinUI\Assets\app.ico"
$payloadZip = Join-Path $dist "KindleEpubFixer.Payload.zip"
Remove-Item -LiteralPath $payloadZip -ErrorAction SilentlyContinue
Compress-Archive -Path (Join-Path $payloadRoot "*") -DestinationPath $payloadZip -CompressionLevel Optimal

$installerSource = Join-Path $root "tools\Installer.cs"
$setupLauncher = Join-Path $root "tools\SetupLauncher.cs"
$installerManifest = Join-Path $root "tools\Installer.manifest"
$installerExe = Join-Path $dist "KindleEpubFixer.Setup.exe"
$versionedInstallerExe = Join-Path $dist "KindleEpubFixer-$version-Setup.exe"
$setupZip = Join-Path $root "build\SetupUI.zip"
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$sharedFiles = [System.Collections.Generic.List[string]]::new()
$setupStream = [System.IO.File]::Create($setupZip)
try {
    $archive = [System.IO.Compression.ZipArchive]::new($setupStream, [System.IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($file in Get-ChildItem -LiteralPath $setupPublish -File -Recurse) {
            $relative = $file.FullName.Substring($setupPublish.Length + 1).Replace('\','/')
            $other = Join-Path $payloadRoot $relative
            if ((Test-Path -LiteralPath $other -PathType Leaf) -and
                (Get-FileHash -LiteralPath $other).Hash -eq (Get-FileHash -LiteralPath $file.FullName).Hash) {
                $sharedFiles.Add($relative)
            } else {
                [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $file.FullName, $relative) | Out-Null
            }
        }
        $writer = [System.IO.StreamWriter]::new($archive.CreateEntry("shared.txt").Open())
        try { foreach ($relative in $sharedFiles) { $writer.WriteLine($relative) } }
        finally { $writer.Dispose() }
    } finally { $archive.Dispose() }
} finally { $setupStream.Dispose() }

$builtSetup = Join-Path $dist "KindleEpubFixer.Setup.exe"
& $csc /nologo /target:winexe /codepage:65001 /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll `
    "/win32icon:$launcherIcon" "/win32manifest:$installerManifest" "/resource:$payloadZip,KindleEpubFixer.Payload.zip" `
    "/resource:$setupZip,SetupUI.zip" "/out:$builtSetup" $installerSource $setupLauncher
if ($LASTEXITCODE -ne 0) {
    throw "Installer build failed with exit code $LASTEXITCODE"
}
Copy-Item -LiteralPath $builtSetup -Destination $versionedInstallerExe -Force
$checksum = (Get-FileHash -LiteralPath $versionedInstallerExe -Algorithm SHA256).Hash.ToLowerInvariant()
[System.IO.File]::WriteAllText("$versionedInstallerExe.sha256", "$checksum  $([System.IO.Path]::GetFileName($versionedInstallerExe))" + [Environment]::NewLine)
Remove-Item -LiteralPath $payloadZip -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $payloadRoot -Recurse -Force -ErrorAction SilentlyContinue
if ((Resolve-Path -LiteralPath $backendOutput).Path.StartsWith((Join-Path $root "build\packaged-backend-"), [StringComparison]::OrdinalIgnoreCase)) {
    Remove-Item -LiteralPath $backendOutput -Recurse -Force
}

Write-Host "Native WinUI build finished:"
Write-Host $publishRoot
Write-Host "Installer package:"
Write-Host $installerExe
Write-Host $versionedInstallerExe
