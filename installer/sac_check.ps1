# Smart App Control helpers for build.ps1.
#
# Smart App Control (SAC) judges every new unsigned program by Microsoft's cloud reputation, file by
# file; nothing in the installer script decides it. Each Inno Setup build with a different file version
# is a different file and gets its own verdict, so when SAC is on, build.ps1 tries a few build numbers
# and keeps the first installer SAC lets run.

function Get-SmartAppControlState {
    # 0 = off, 1 = on, 2 = evaluation mode
    $v = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' -ErrorAction SilentlyContinue).VerifiedAndReputablePolicyState
    if ($null -eq $v) { 0 } else { [int]$v }
}

function Test-InstallerAllowed([string]$exe, [int]$waitSeconds = 8) {
    <# Starts the installer, waits for either a Smart App Control block or its first window, then closes it
       without installing anything. Returns "allowed", "blocked" or "unknown". #>
    $name = [IO.Path]::GetFileNameWithoutExtension($exe)
    $t0 = Get-Date
    try {
        Start-Process $exe | Out-Null
    } catch {
        if ("$_" -match "Application Control") { return "blocked" }
        throw
    }
    $verdict = "unknown"
    $deadline = (Get-Date).AddSeconds($waitSeconds)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 500
        $blocked = Get-WinEvent -LogName 'Microsoft-Windows-CodeIntegrity/Operational' -MaxEvents 20 -ErrorAction SilentlyContinue |
            Where-Object { $_.TimeCreated -ge $t0 -and $_.Id -eq 3077 -and $_.Message -like "*$name*" }
        if ($blocked) { $verdict = "blocked"; break }
        # The wizard (or its install-mode question) means both parts got past Smart App Control. It belongs to
        # the extracted "<name>.tmp" process. Any window of the outer exe doesn't count: when the .tmp is
        # blocked, the outer exe shows its own "Unable to execute file" error box.
        $win = Get-Process -Name "$name.tmp" -ErrorAction SilentlyContinue |
            Where-Object { $_.MainWindowTitle -and $_.MainWindowTitle -notmatch 'error' }
        if ($win) { $verdict = "allowed"; break }
    }
    # close both the outer exe and its .tmp wizard, so no half-started setup is left on screen
    Get-Process -Name "$name*" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 800
    # the setup unpacks a temporary folder; remove what this test left behind
    Get-ChildItem $env:TEMP -Directory -Filter "is-*.tmp" -ErrorAction SilentlyContinue |
        Where-Object { $_.LastWriteTime -ge $t0.AddSeconds(-2) } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    return $verdict
}
