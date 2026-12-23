# DB Sync - installer / upgrader
#
# One-line install (PowerShell, any execution policy):
#   irm https://raw.githubusercontent.com/jkvijayakumar/db_sync_build_windows/develop/install.ps1 | iex
#
# Or, after downloading this file (a downloaded .ps1 FILE is blocked by the
# default execution policy, so it must be run like this):
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
#
# - New machine: installs to C:\Program Files\DbSync, registers the
#   DbSyncService Windows Service with Automatic start ("Auto Start on
#   Windows" ON), launches the Manager.
# - Existing install (any folder): finds it via the registered service,
#   stops the service, replaces ONLY the program files, keeps config\
#   (jobs, connections, license, settings) and logs\ untouched, applies the
#   "Auto Start on Windows" setting (config\settings.json, default ON:
#   Automatic, OFF: Manual), starts the service again.
#
# Every release has a MAJOR.MINOR.PATCH version (VERSION file in the
# release repo, DbSyncService\VERSION in an install).

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with the progress bar on PS 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$RawBase     = 'https://raw.githubusercontent.com/jkvijayakumar/db_sync_build_windows/develop'
$ServiceName = 'DbSyncService'
$DefaultDir  = Join-Path $env:ProgramFiles 'DbSync'

# ------------------------------------------------------------ elevation --
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "Requesting Administrator rights..."
    if ($PSCommandPath) {
        # Run as a file
        $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    } else {
        # Run via "irm | iex" - there is no file to re-run, so re-download it
        $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', "irm '$RawBase/install.ps1' | iex")
    }
    Start-Process powershell.exe -Verb RunAs -ArgumentList $argList
    return
}

function Pause-Exit([int]$code) {
    Write-Host ""
    Read-Host "Press Enter to close"
    exit $code
}

function Get-Remote([string]$name, [string]$dest) {
    $url = "$RawBase/$name" + "?t=" + [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing
}

function Invoke-Retry([scriptblock]$action, [string]$what) {
    # A just-stopped service can keep file handles open for a moment.
    for ($i = 1; $i -le 20; $i++) {
        try { & $action; return } catch {
            if ($i -eq 20) { throw "Could not $what : $($_.Exception.Message)" }
            Start-Sleep -Seconds 1
        }
    }
}

$existing = $null
$wasRunning = $false
$relayout = $false
try {
    Write-Host "================================================"
    Write-Host " DB Sync - Install / Update"
    Write-Host "================================================"

    # ------------------------------------------------ locate install dir --
    # NOTE: never use bare `sc` in PowerShell - it is an alias for
    # Set-Content. Use the *-Service cmdlets (or sc.exe explicitly).
    $existing = Get-CimInstance Win32_Service -Filter "Name='$ServiceName'" -ErrorAction SilentlyContinue
    if ($existing) {
        $exePath = $existing.PathName.Trim()
        if ($exePath.StartsWith('"')) { $exePath = $exePath.Substring(1, $exePath.IndexOf('"', 1) - 1) }
        $exeDir = Split-Path $exePath -Parent
        if ((Split-Path $exeDir -Leaf) -ieq 'DbSyncService') {
            $installDir = Split-Path $exeDir -Parent
            $relayout = $false
        } else {
            # Older flat layout (exe directly in the install folder): config
            # lives next to it, so keep that folder and re-point the service.
            $installDir = $exeDir
            $relayout = $true
        }
        Write-Host "Existing installation found at: $installDir (upgrading - config is kept)"
    } else {
        $installDir = $DefaultDir
        Write-Host "New installation to: $installDir"
    }
    $serviceDir = Join-Path $installDir 'DbSyncService'
    $oldVersion = $null
    if ($existing) {
        $vf = Join-Path $serviceDir 'VERSION'
        if (Test-Path $vf) { $oldVersion = (Get-Content $vf -TotalCount 1).Trim() }
    }

    # ------------------------------------------------------- download --
    $tmp = Join-Path $env:TEMP ("dbsync_install_" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    $newVersion = $null
    try {
        Get-Remote 'VERSION' (Join-Path $tmp 'VERSION')
        $newVersion = (Get-Content (Join-Path $tmp 'VERSION') -TotalCount 1).Trim()
    } catch { }   # releases from before version numbers have no VERSION file
    if ($newVersion) { Write-Host "Latest release: v$newVersion" }
    if ($existing) {
        if ($oldVersion) { Write-Host "Installed:      v$oldVersion" } else { Write-Host "Installed:      unknown (older build)" }
    }
    Write-Host "Downloading latest build..."
    Get-Remote 'DbSyncService.sha256' (Join-Path $tmp 'svc.sha256')
    Get-Remote 'DbSyncService.zip'    (Join-Path $tmp 'DbSyncService.zip')
    Get-Remote 'DbSyncManager.sha256' (Join-Path $tmp 'mgr.sha256')
    Get-Remote 'DbSyncManager.exe'    (Join-Path $tmp 'DbSyncManager.exe')

    $svcHash = ((Get-Content (Join-Path $tmp 'svc.sha256') -Raw).Trim() -split '\s+')[0].ToLower()
    $mgrHash = ((Get-Content (Join-Path $tmp 'mgr.sha256') -Raw).Trim() -split '\s+')[0].ToLower()
    if ((Get-FileHash (Join-Path $tmp 'DbSyncService.zip') -Algorithm SHA256).Hash.ToLower() -ne $svcHash) {
        throw "Downloaded service package failed its integrity check - please try again in a minute."
    }
    if ((Get-FileHash (Join-Path $tmp 'DbSyncManager.exe') -Algorithm SHA256).Hash.ToLower() -ne $mgrHash) {
        throw "Downloaded Manager program failed its integrity check - please try again in a minute."
    }
    Expand-Archive -Path (Join-Path $tmp 'DbSyncService.zip') -DestinationPath (Join-Path $tmp 'x') -Force
    if (-not (Test-Path (Join-Path $tmp 'x\DbSyncService\DbSyncService.exe'))) {
        throw "Downloaded package is missing DbSyncService.exe."
    }

    # ------------------------------------------- stop running programs --
    $mgr = Get-Process DbSyncManager -ErrorAction SilentlyContinue
    if ($mgr) {
        Write-Host "Closing DB Sync Manager so it can be updated..."
        $mgr | Stop-Process -Force
        Start-Sleep -Seconds 2
    }
    if ($existing) {
        $svc = Get-Service $ServiceName
        if ($svc.Status -ne 'Stopped') {
            $wasRunning = $true
            Write-Host "Stopping DB Sync Service..."
            Stop-Service -Name $ServiceName -Force
            $svc.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(60))
        }
    }

    # ----------------------------------------------------- copy files --
    New-Item -ItemType Directory -Force -Path $installDir | Out-Null
    foreach ($d in 'config', 'logs') {
        $p = Join-Path $installDir $d
        New-Item -ItemType Directory -Force -Path $p | Out-Null
        # The Manager saves config/logs without admin rights - grant local
        # Users (by SID, so it works on non-English Windows) modify access.
        & icacls.exe $p /grant '*S-1-5-32-545:(OI)(CI)M' /T /C /Q | Out-Null
    }

    Write-Host "Installing program files..."
    $backup = "$serviceDir.old"
    if (Test-Path $backup) { Remove-Item $backup -Recurse -Force -ErrorAction SilentlyContinue }
    if (Test-Path $serviceDir) {
        Invoke-Retry { Rename-Item -Path $serviceDir -NewName (Split-Path $backup -Leaf) } "move the old service folder aside"
    }
    try {
        Invoke-Retry { Copy-Item -Path (Join-Path $tmp 'x\DbSyncService') -Destination $installDir -Recurse -Force } "copy the new service files"
    } catch {
        if (Test-Path $backup) {
            if (Test-Path $serviceDir) { Remove-Item $serviceDir -Recurse -Force -ErrorAction SilentlyContinue }
            Rename-Item -Path $backup -NewName 'DbSyncService'
        }
        throw
    }
    Set-Content -Path (Join-Path $serviceDir '.release_sha256') -Value $svcHash -Encoding ASCII -NoNewline
    Invoke-Retry { Copy-Item (Join-Path $tmp 'DbSyncManager.exe') (Join-Path $installDir 'DbSyncManager.exe') -Force } "replace DbSyncManager.exe"
    if (Test-Path $backup) { Remove-Item $backup -Recurse -Force -ErrorAction SilentlyContinue }

    # ------------------------------------------------ register service --
    $svcExe = Join-Path $serviceDir 'DbSyncService.exe'
    # --startup MUST come before the verb: pywin32 parses with plain
    # getopt, which stops reading options at the first non-option argument.
    $verb = $null
    if (-not $existing) { $verb = 'install' } elseif ($relayout) { $verb = 'update' }
    if ($verb) {
        Write-Host "Registering DB Sync Service (automatic start)..."
        $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        $out = & $svcExe --startup=auto $verb 2>&1 | Out-String
        $ErrorActionPreference = $eap
        Write-Host $out.Trim()
        if (-not (Get-Service $ServiceName -ErrorAction SilentlyContinue)) {
            throw "Service registration failed."
        }
    }
    # "Auto Start on Windows" (Manager -> Build & Install; default ON).
    # Also repairs older installs left Disabled.
    $autoStart = $true
    $settingsFile = Join-Path $installDir 'config\settings.json'
    if (Test-Path $settingsFile) {
        try {
            $s = Get-Content $settingsFile -Raw | ConvertFrom-Json
            if ($s.PSObject.Properties.Name -contains 'auto_start') { $autoStart = [bool]$s.auto_start }
        } catch { }
    }
    if ($autoStart) {
        Set-Service -Name $ServiceName -StartupType Automatic
        Write-Host "Auto Start on Windows: ON"
    } else {
        Set-Service -Name $ServiceName -StartupType Manual
        Write-Host "Auto Start on Windows: OFF (start the service from DB Sync Manager)"
    }
    & sc.exe failure $ServiceName reset= 86400 actions= restart/60000/restart/60000/restart/60000 | Out-Null

    # ------------------------------------------------- start service --
    $licensed = Test-Path (Join-Path $installDir 'config\license.lic')
    if ($existing -or $licensed) {
        Write-Host "Starting DB Sync Service..."
        try {
            Start-Service -Name $ServiceName
        } catch {
            Write-Host "Service did not start: $($_.Exception.Message)" -ForegroundColor Yellow
            Write-Host "Open DB Sync Manager -> Failed Log tab for the reason." -ForegroundColor Yellow
        }
    } else {
        Write-Host "Service installed. It will start once this machine is activated in DB Sync Manager." -ForegroundColor Yellow
    }

    # ---------------------------------------------------- shortcut --
    $lnk = Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\DB Sync Manager.lnk'
    $ws = New-Object -ComObject WScript.Shell
    $sc = $ws.CreateShortcut($lnk)
    $sc.TargetPath = Join-Path $installDir 'DbSyncManager.exe'
    $sc.WorkingDirectory = $installDir
    $sc.Save()

    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue

    Write-Host ""
    if ($newVersion) {
        Write-Host "Done. DB Sync v$newVersion installed at $installDir" -ForegroundColor Green
    } else {
        Write-Host "Done. Installed at $installDir" -ForegroundColor Green
    }
    # Launch the Manager un-elevated (via explorer) as the normal user.
    Start-Process explorer.exe -ArgumentList "`"$(Join-Path $installDir 'DbSyncManager.exe')`""
    Pause-Exit 0
} catch {
    Write-Host ""
    Write-Host "INSTALL FAILED: $($_.Exception.Message)" -ForegroundColor Red
    if ($existing -and $wasRunning) {
        Start-Service -Name $ServiceName -ErrorAction SilentlyContinue
    }
    Pause-Exit 1
}
