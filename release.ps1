# Publishes a GitHub release for the version in easel\__init__.py.
# Usage:  .\release.ps1            (notes from release-notes\<version>.md)
#         .\release.ps1 -Draft     (create the release as a draft to review first)
#         .\release.ps1 -NoSacCheck (skip the Smart App Control test of the installer; in-app updates
#                                    don't use the installer, but new installs on SAC PCs may be blocked)
param([switch]$Draft, [switch]$NoSacCheck)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$version = (Select-String -Path easel\__init__.py -Pattern 'APP_VERSION = "([^"]+)"').Matches[0].Groups[1].Value
$tag = "v$version"
$notes = "release-notes\$version.md"
if (git status --porcelain) { throw "Commit (or stash) your changes before releasing." }
if (git tag -l $tag) { throw "$tag already exists. Bump APP_VERSION in easel\__init__.py first." }
if (-not (Test-Path $notes)) { throw "Write the release notes in $notes first." }

$buildArgs = @("-Installer"); if ($NoSacCheck) { $buildArgs += "-NoSacCheck" }
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1 @buildArgs
if ($LASTEXITCODE -ne 0) { throw "Build failed" }

$exe = "dist\Easel-Setup-$version.exe"
$zip = "dist\Easel-Update-$version.zip"
foreach ($f in $exe, $zip, "dist\update.json") { if (-not (Test-Path $f)) { throw "Missing $f" } }
$hash = (Get-FileHash $exe -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$PWD\$exe.sha256", "$hash  Easel-Setup-$version.exe`n")

git tag -a $tag -m "Easel $version"
git push origin HEAD
git push origin $tag
$draftArg = @(); if ($Draft) { $draftArg = @("--draft") }
gh release create $tag $exe "$exe.sha256" $zip "dist\update.json" --title "Easel $version" --notes-file $notes @draftArg
Write-Host "Released $tag"
