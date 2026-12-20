param(
    [Parameter(Mandatory=$true)][string]$Previous,
    [string]$Current = "build\isolated-installer\KindleEpubFixer.Setup.exe",
    [string]$Sample
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$testDir = Join-Path $root "build\roadmap\installer-smoke"
New-Item -ItemType Directory -Path $testDir -Force | Out-Null
$compiler = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$executable = Join-Path $testDir "Smoke.exe"
& $compiler /nologo /platform:x64 /codepage:65001 /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll "/out:$executable" (Join-Path $PSScriptRoot "Installer.cs") (Join-Path $PSScriptRoot "InstallerSmoke.cs")
if ($LASTEXITCODE -ne 0) { throw "Installer test build failed" }
$parameters = @((Resolve-Path -LiteralPath $Previous).Path, (Resolve-Path -LiteralPath $Current).Path)
if ($Sample) { $parameters += (Resolve-Path -LiteralPath $Sample).Path }
& $executable @parameters
if ($LASTEXITCODE -ne 0) { throw "Isolated installer test failed" }
