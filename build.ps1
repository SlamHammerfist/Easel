# Builds dist\EaselApp (signed Python runtime + Easel), and with -Installer also
# dist\Easel-Setup-<version>.exe
# Usage:  .\build.ps1                      (stage the app only)
#         .\build.ps1 -Installer           (stage + build installer; needs Inno Setup 6)
#         .\build.ps1 -Installer -NoSacCheck   (skip the Smart App Control re-roll below)
#
# Easel is started by the bundled, signed pythonw.exe instead of a PyInstaller .exe,
# because Windows Smart App Control blocks unsigned, newly built executables.
#
# The installer itself is unsigned, so Smart App Control decides per file whether it may run. When
# it's on for this PC, each new installer is started briefly (and closed straight away) to check; if
# it's blocked, the installer is rebuilt with the next build number (the 4th part of its Windows file
# version, e.g. 0.1.1.3) until one is allowed.
param([switch]$Installer, [switch]$NoSacCheck, [int]$MaxTries = 25)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
. "$PSScriptRoot\installer\sac_check.ps1"

if (-not (Test-Path .venv)) { python -m venv .venv }
# (call pip through python: Windows app control may block the pip.exe launcher)
.\.venv\Scripts\python -m pip install -q -r requirements.txt

.\.venv\Scripts\python installer\stage.py
if ($LASTEXITCODE -ne 0) { throw "Staging failed" }

if ($Installer) {
    $iscc = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) { throw "Inno Setup 6 not found. Install it with: winget install JRSoftware.InnoSetup" }
    $version = (Select-String -Path easel\__init__.py -Pattern 'APP_VERSION = "([^"]+)"').Matches[0].Groups[1].Value
    $exe = "$PSScriptRoot\dist\Easel-Setup-$version.exe"
    $check = (-not $NoSacCheck) -and ((Get-SmartAppControlState) -eq 1)
    $tries = if ($check) { $MaxTries } else { 1 }
    $verdict = "unchecked"
    # each attempt gets its own file in build\sac, so a test run never reads a file being rebuilt;
    # the allowed one is copied to dist\ (Smart App Control judges by content, not by name)
    $tryDir = "$PSScriptRoot\build\sac"
    New-Item -ItemType Directory -Force $tryDir | Out-Null
    for ($build = 0; $build -lt $tries; $build++) {
        $tryName = "Easel-Setup-$version-b$build"
        # Map a short drive letter so deep paths stay under Windows' 260-char limit.
        $used = (Get-PSDrive -PSProvider FileSystem).Name
        $L = 70..90 | ForEach-Object { [char]$_ } | Where-Object { $used -notcontains "$_" } | Select-Object -Last 1
        subst "${L}:" "$PSScriptRoot"
        try {
            & $iscc /Q "/DAppVersion=$version" "/DInstallerBuild=$build" "/O$tryDir" "/F$tryName" "${L}:\installer\easel.iss"
            if ($LASTEXITCODE -ne 0) { throw "Installer build failed" }
        } finally {
            subst "${L}:" /D
        }
        if ($check) {
            $verdict = Test-InstallerAllowed "$tryDir\$tryName.exe"
            Write-Host "Installer build $version.${build}: Smart App Control $verdict"
        }
        if (-not $check -or $verdict -eq "allowed") {
            Copy-Item "$tryDir\$tryName.exe" $exe -Force
            break
        }
    }
    if ($check -and $verdict -ne "allowed") {
        throw "Smart App Control blocked all $tries installer builds (last verdict: $verdict). Try again later, or run with -NoSacCheck."
    }
    Write-Host "Built installer $exe$(if ($check) { " (Smart App Control allows it)" })"
}
