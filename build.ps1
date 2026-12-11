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
# private repo: launcher\ next to tools\; public repo (D1LLeX/Underlords-Eras): tools\ inside this folder
$repo = if (Test-Path (Join-Path $here 'tools\kv3.py')) { $here } else { Split-Path -Parent $here }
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
& $csc /nologo /target:winexe /optimize+ /platform:anycpu "/out:$out" ("/win32icon:" + (Join-Path $here 'icon.ico')) $refArgs (Join-Path $here 'src\Launcher.cs') (Join-Path $here 'src\Lan.cs')
if ($LASTEXITCODE -ne 0) { throw 'Compile failed.' }

$dd = Join-Path $repo 'tools\DepotDownloader'
Copy-Item (Join-Path $dd 'DepotDownloader.exe') (Join-Path $dist 'tools') -Force
if (Test-Path (Join-Path $dd 'LICENSE')) { Copy-Item (Join-Path $dd 'LICENSE') (Join-Path $dist 'tools\DepotDownloader-LICENSE.txt') -Force }
Set-Content -Path (Join-Path $dist 'tools\DepotDownloader-SOURCE.txt') -Encoding ascii -Value @'
DepotDownloader 3.4.0 by SteamRE, GPL-2.0. Unmodified. Source code: https://github.com/SteamRE/DepotDownloader
'@
# Hero Builder (advanced features): Python's official portable package + our tools and editor.
# No Valve files: the tools read the player's own game and era downloads at run time.
$pyVer = '3.15.0'
$pyZip = Join-Path $here "vendor\python-$pyVer-embed-amd64.zip"
$pySha = 'A6999BCBCBE56F937159EF79C2630260ECA99F65F7860BC5CD20430324079A44'
if (-not (Test-Path $pyZip)) {
    New-Item -ItemType Directory -Force (Split-Path $pyZip) | Out-Null
    Invoke-WebRequest -UseBasicParsing -Uri "https://www.python.org/ftp/python/$pyVer/python-$pyVer-embed-amd64.zip" -OutFile $pyZip
}
if ((Get-FileHash $pyZip -Algorithm SHA256).Hash -ne $pySha) { throw "Unexpected checksum: $pyZip" }
$hb = Join-Path $dist 'HeroBuilder'
if (Test-Path $hb) { Remove-Item $hb -Recurse -Force }
Expand-Archive $pyZip (Join-Path $hb 'python')
$hbTools = Join-Path $hb 'tools'
New-Item -ItemType Directory -Force (Join-Path $hbTools 'herobuilder\examples') | Out-Null
foreach ($f in 'kv3.py', 'era_switch.py', 'vpk.py', 'vtex.py', 'ue_paths.py', 'lan_patch.py') { Copy-Item (Join-Path $repo "tools\$f") $hbTools }
foreach ($f in 'catalog.py', 'apply.py', 'builder.html', 'hero_files.json') { Copy-Item (Join-Path $repo "tools\herobuilder\$f") (Join-Path $hbTools 'herobuilder') }
Copy-Item (Join-Path $repo 'tools\herobuilder\examples\*.uebuild.json') (Join-Path $hbTools 'herobuilder\examples')
Set-Content -Path (Join-Path $hb 'README.txt') -Encoding ascii -Value @"
Hero Builder for Underlords Eras (turn on ADVANCED in the launcher).
python\  Python $pyVer, the official embeddable package from python.org (PSF license: python\LICENSE.txt).
tools\   The Underlords Mod tools: catalog.py (makes the editor's data from your own game files),
         apply.py (installs a build / restores the normal game), builder.html (the editor),
         lan_patch.py (LAN Play: prepares the host's game for a match and puts it back afterwards).
"@
Copy-Item (Join-Path $here 'Read me first.html') $dist -Force
Copy-Item (Join-Path $here 'LICENSE') (Join-Path $dist 'LICENSE.txt') -Force   # MIT, the launcher and its tools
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
