<#
  Builds the Underlords Eras launcher and the package folder for friends.
  Needs only Windows (its own C# compiler, .NET Framework 4.8) and the repo's
  tools\DepotDownloader\DepotDownloader.exe (not in git; see docs\recovering-builds.md).

    powershell -ExecutionPolicy Bypass -File launcher\build.ps1          # build dist\Underlords Eras\
    powershell -ExecutionPolicy Bypass -File launcher\build.ps1 -Zip     # also make dist\Underlords-Eras.zip
#>
param([switch]$Zip)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent $here
$fw   = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$csc  = Join-Path $fw 'csc.exe'
$wpf  = Join-Path $fw 'WPF'
$dist = Join-Path $repo 'dist\Underlords Eras'

New-Item -ItemType Directory -Force (Join-Path $dist 'tools') | Out-Null
$refs = @("$wpf\PresentationCore.dll", "$wpf\PresentationFramework.dll", "$wpf\WindowsBase.dll",
          "$fw\System.Xaml.dll", "$fw\System.Windows.Forms.dll", "$fw\System.Core.dll",
          "$fw\System.Web.Extensions.dll", "$fw\System.IO.Compression.dll", "$fw\System.IO.Compression.FileSystem.dll")
$refArgs = $refs | ForEach-Object { "/reference:$_" }
$out = Join-Path $dist 'Underlords Eras.exe'
& $csc /nologo /target:winexe /optimize+ /platform:anycpu "/out:$out" $refArgs (Join-Path $here 'src\Launcher.cs')
if ($LASTEXITCODE -ne 0) { throw 'Compile failed.' }

$dd = Join-Path $repo 'tools\DepotDownloader'
Copy-Item (Join-Path $dd 'DepotDownloader.exe') (Join-Path $dist 'tools') -Force
if (Test-Path (Join-Path $dd 'LICENSE')) { Copy-Item (Join-Path $dd 'LICENSE') (Join-Path $dist 'tools\DepotDownloader-LICENSE.txt') -Force }
Set-Content -Path (Join-Path $dist 'tools\DepotDownloader-SOURCE.txt') -Encoding ascii -Value @'
DepotDownloader 3.4.0 by SteamRE, GPL-2.0. Unmodified. Source code: https://github.com/SteamRE/DepotDownloader
'@
Copy-Item (Join-Path $here 'Read me first.html') $dist -Force
# for the Steam-only way on PCs where Smart App Control blocks the launcher (see the guide)
$sac = Join-Path $dist 'Smart App Control'
New-Item -ItemType Directory -Force $sac | Out-Null
[IO.File]::WriteAllText((Join-Path $sac 'steam_appid.txt'), '1046930')
Write-Host "Built: $dist"

if ($Zip) {
    $zipPath = Join-Path $repo 'dist\Underlords-Eras.zip'   # the GitHub release asset name the updater looks for
    if (Test-Path $zipPath) { Remove-Item $zipPath }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($dist, $zipPath, [IO.Compression.CompressionLevel]::Optimal, $true)
    Write-Host ('Zip: {0} ({1:N0} MB)' -f $zipPath, ((Get-Item $zipPath).Length / 1MB))
}
