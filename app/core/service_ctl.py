"""Everything the "Build & Install" GUI tab needs to turn this source
checkout into an installed Windows Service, without the user ever typing a
command:
  - checking/requesting Administrator elevation
  - building standalone EXEs with PyInstaller
  - installing/starting/stopping/removing the Windows service
  - querying current service status
"""
import ctypes
import os
import subprocess
import sys

from app.constants import APP_NAME, APP_VERSION, BASE_DIR, SERVICE_NAME

# Every subprocess spawned here (DbSyncService.exe, sc.exe, python.exe) is a
# console-subsystem program. Launched from this --windowed GUI (which has no
# console of its own), Windows would otherwise flash a new console window
# open for each one - noticeable since actions like Reinstall Service now
# spawn several of these in a row. CREATE_NO_WINDOW suppresses that without
# affecting captured stdout/stderr.
_NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW}

DIST_DIR = os.path.join(BASE_DIR, "dist")
DEPLOY_DIR = os.path.join(BASE_DIR, "CustomerDeployment")
SERVICE_EXE_NAME = "DbSyncService.exe"
MANAGER_EXE_NAME = "DbSyncManager.exe"
SERVICE_FOLDER_NAME = "DbSyncService"  # onedir build - a folder, not a single file

# The Manager is built --onefile (fine for a GUI the user double-clicks; a
# couple of seconds of self-extraction before the window appears is a normal
# experience). The Service is built --onedir: Windows Service Control Manager
# has a strict timeout waiting for a freshly-started service process to
# report in, and a --onefile service has to self-extract to a NEW randomly
# named temp folder on every single launch - antivirus can't cache "already
# scanned" for a path that changes every time, so it re-scans everything from
# scratch on every service start, which is a well-documented cause of
# "The service did not respond to the start or control request in a timely
# fashion." --onedir avoids the re-extraction entirely.
SERVICE_EXE_PATH = os.path.join(DIST_DIR, SERVICE_FOLDER_NAME, SERVICE_EXE_NAME)
MANAGER_EXE_PATH = os.path.join(DIST_DIR, MANAGER_EXE_NAME)

DEPLOY_README = """DB Sync - Customer Deployment
==============================

This folder is self-contained - no Python installation is required.

1. Copy this ENTIRE folder to the target Windows machine (any location,
   e.g. C:\\DBSync).
2. Double-click DbSyncManager.exe.
3. It will show "Activation Required" with this machine's ID. Send that ID
   to your vendor (see contact numbers in the app's About tab) and wait for
   a license.lic file back, then click "Load License File..." and select it.
4. Go to the Source / Target tabs and enter the connection details
   (host, database, username, password) for THIS machine's setup, then
   Test Connection. Passwords are encrypted on save using Windows DPAPI,
   which ties them to this specific machine - that is why they must be
   entered here rather than copied from another computer.
5. Go to Jobs / Mapping and set up the sync job(s).
6. Go to Build & Install:
   - Click "Restart as Administrator" (Windows will prompt for this).
   - Click "Install Service", then "Start".
7. Go to Live Monitor to confirm it is running.

With "Auto Start on Windows" ticked (the default, Build & Install tab) the
service starts automatically every time Windows starts, even if
DbSyncManager.exe is closed. Untick it to start the service only by hand.
"""


def find_service_exe():
    """Looks for the built service exe (a DbSyncService/ folder - see the
    onedir note above), preferring a flat customer-deployment layout (same
    folder as whatever is currently running) over the dev-time PyInstaller
    "dist" output folder."""
    candidates = [
        os.path.join(BASE_DIR, SERVICE_FOLDER_NAME, SERVICE_EXE_NAME),
        SERVICE_EXE_PATH,
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


# ------------------------------------------------------------- elevation --
def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    """Relaunches the current process (python + this GUI, or the frozen
    exe) elevated, then exits the current (non-elevated) process."""
    if getattr(sys, "frozen", False):
        exe, params = sys.executable, ""
    else:
        exe = sys.executable
        params = '"%s"' % os.path.join(BASE_DIR, "app", "main.py")
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, BASE_DIR, 1)
    if rc <= 32:
        return False, "Windows denied the elevation request (UAC declined or blocked)."
    sys.exit(0)


# ------------------------------------------------------------------ build --
def _pyinstaller_available():
    try:
        import PyInstaller  # noqa: F401
        return True
    except ImportError:
        return False


def ensure_pyinstaller(on_output=None):
    if _pyinstaller_available():
        return True, "PyInstaller already available."
    if on_output:
        on_output("Installing PyInstaller (pip install pyinstaller)...")
    proc = subprocess.run(
        [sys.executable, "-m", "pip", "install", "pyinstaller"],
        capture_output=True, text=True, **_NO_WINDOW,
    )
    if on_output:
        on_output(proc.stdout)
        if proc.returncode != 0:
            on_output(proc.stderr)
    return proc.returncode == 0, proc.stdout if proc.returncode == 0 else proc.stderr


HIDDEN_IMPORTS = [
    "win32timezone", "win32ctypes.pywin32.win32api",
    "psycopg2", "mysql.connector", "pyodbc",
]

# mysql-connector-python dynamically loads pieces of itself at runtime that
# PyInstaller's static import analysis can't see: its authentication handler
# (mysql.connector.plugins.<name> - picked by name based on what the server
# asks for) and its error-message locale data (mysql.connector.locales.<lang>).
# Without collecting the whole package, this surfaces as things like
# "Authentication plugin 'mysql_native_password' cannot be loaded: module
# could not be found" - reproduced and confirmed fixed during development by
# --collect-all, combined with forcing use_pure=True in db_adapter.py (avoids
# the connector's C-extension path entirely, which has its own separate
# problems under a frozen build).
COLLECT_ALL = ["mysql.connector"]


VERSION_FILE_NAME = "VERSION"  # plain "MAJOR.MINOR.PATCH", next to DbSyncService.exe

_VERSION_INFO_TEMPLATE = """# UTF-8 - generated by service_ctl._write_version_info, do not edit
VSVersionInfo(
  ffi=FixedFileInfo(filevers=(%(t)s), prodvers=(%(t)s), mask=0x3f, flags=0x0,
                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', %(company)r),
      StringStruct('FileDescription', %(desc)r),
      StringStruct('FileVersion', %(v)r),
      StringStruct('InternalName', %(internal)r),
      StringStruct('OriginalFilename', %(name)r),
      StringStruct('ProductName', %(product)r),
      StringStruct('ProductVersion', %(v)r)])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def _write_version_info(exe_name, description):
    """Windows version resource, so Explorer -> Properties -> Details shows
    the release version of each EXE."""
    from app.constants import COMPANY_NAME
    from app.version import parse
    major, minor, patch = parse(APP_VERSION)
    path = os.path.join(BASE_DIR, "build", "%s_version_info.txt" % exe_name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(_VERSION_INFO_TEMPLATE % {
            "t": "%d, %d, %d, 0" % (major, minor, patch), "v": APP_VERSION,
            "company": COMPANY_NAME or APP_NAME, "desc": description,
            "internal": exe_name, "name": exe_name + ".exe", "product": APP_NAME,
        })
    return path


def _run_pyinstaller(entry_script, exe_name, windowed, on_output, onefile=True, description=""):
    ok, msg = ensure_pyinstaller(on_output)
    if not ok:
        return False, msg
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile" if onefile else "--onedir",
        "--noconfirm", "--name", exe_name,
        "--distpath", DIST_DIR,
        "--workpath", os.path.join(BASE_DIR, "build"),
        "--specpath", os.path.join(BASE_DIR, "build"),
        "--paths", BASE_DIR,
        "--version-file", _write_version_info(exe_name, description or exe_name),
    ]
    for hi in HIDDEN_IMPORTS:
        cmd += ["--hidden-import", hi]
    for pkg in COLLECT_ALL:
        cmd += ["--collect-all", pkg]
    if windowed:
        cmd.append("--windowed")
    cmd.append(entry_script)

    try:
        proc = subprocess.Popen(
            cmd, cwd=BASE_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, **_NO_WINDOW,
        )
        for line in proc.stdout:
            if on_output:
                on_output(line.rstrip())
        proc.wait()
        if proc.returncode == 0:
            return True, "%s v%s built successfully." % (exe_name, APP_VERSION)
        return False, "PyInstaller exited with code %d" % proc.returncode
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def build_service_exe(on_output=None):
    entry = os.path.join(BASE_DIR, "app", "service", "db_sync_service.py")
    ok, msg = _run_pyinstaller(entry, "DbSyncService", windowed=False, on_output=on_output, onefile=False,
                               description="DB Sync Service")
    if ok:
        # Lets the updater / installers read the installed release's version
        # without starting the service.
        with open(os.path.join(os.path.dirname(SERVICE_EXE_PATH), VERSION_FILE_NAME), "w",
                  encoding="ascii", newline="\n") as f:
            f.write(APP_VERSION + "\n")
    return ok, msg


def build_manager_exe(on_output=None):
    entry = os.path.join(BASE_DIR, "app", "main.py")
    return _run_pyinstaller(entry, "DbSyncManager", windowed=True, on_output=on_output, onefile=True,
                            description=APP_NAME)


def service_target():
    """Returns the command used to talk to the service framework: prefer the
    built EXE (flat customer layout, then dev-time dist/ folder), fall back
    to running the .py through the current Python interpreter (useful while
    developing, before building)."""
    exe = find_service_exe()
    if exe:
        return [exe]
    script = os.path.join(BASE_DIR, "app", "service", "db_sync_service.py")
    return [sys.executable, script]


def prepare_customer_package(on_output=None):
    """Copies the built EXEs into a flat, self-contained folder ready to zip
    and hand to a customer - no source (.py) files, no venv, no dev tooling.
    Credentials are intentionally NOT copied: config/ starts empty so the
    person setting it up on-site enters them fresh (see DPAPI note above)."""
    import shutil

    if not os.path.exists(SERVICE_EXE_PATH) or not os.path.exists(MANAGER_EXE_PATH):
        return False, "Build both the Service and Manager programs first (Step 1 above)."

    def log(msg):
        if on_output:
            on_output(msg)

    if os.path.exists(DEPLOY_DIR):
        shutil.rmtree(DEPLOY_DIR)
    os.makedirs(DEPLOY_DIR)
    os.makedirs(os.path.join(DEPLOY_DIR, "config"))
    os.makedirs(os.path.join(DEPLOY_DIR, "logs"))

    shutil.copytree(os.path.dirname(SERVICE_EXE_PATH), os.path.join(DEPLOY_DIR, SERVICE_FOLDER_NAME))
    log("Copied %s\\ (service program + its files)" % SERVICE_FOLDER_NAME)
    shutil.copy2(MANAGER_EXE_PATH, os.path.join(DEPLOY_DIR, MANAGER_EXE_NAME))
    log("Copied %s" % MANAGER_EXE_NAME)

    with open(os.path.join(DEPLOY_DIR, "README - READ ME FIRST.txt"), "w", encoding="utf-8") as f:
        f.write(DEPLOY_README)
    log("Wrote deployment instructions")

    return True, "Customer package ready at:\n%s\n\nZip this folder and copy it to the customer's machine." % DEPLOY_DIR


# --------------------------------------------------------- update package --
UPDATE_DIR = os.path.join(BASE_DIR, "UpdatePackage")

UPDATE_README = """DB Sync - Update Package
=========================

This updates an ALREADY INSTALLED and running copy of DB Sync on this
machine. It does NOT touch your jobs, connections, or license - those live
in the "config" folder next to your installation, which this never opens.

To apply the update:
1. Copy this whole "UpdatePackage" folder to the target machine, anywhere
   (Desktop is fine - it does not need to be near the existing install).
2. Double-click apply_update.bat.
3. Windows will prompt for Administrator rights - accept it (required to
   stop/start the Windows Service).
4. If DB Sync Manager is open on that machine, it will ask you to close it
   first (its own program file needs to be replaced), then re-run
   apply_update.bat.
5. It automatically finds the existing installation (by asking Windows
   which folder the running DB Sync Service was installed from), stops the
   service, replaces the service and manager program files with the new
   versions, and starts the service again.

That's it - no reinstalling, no reconfiguring, no new license needed.
"""

# Self-elevates, refuses to run while the Manager GUI is open (it would lock
# DbSyncManager.exe), finds the real install folder via the Windows Service
# Control Manager (so it works regardless of where this package was
# extracted to), then stops -> replaces -> restarts.
APPLY_UPDATE_PS1 = """# DB Sync - apply_update.ps1 (generated by service_ctl.prepare_update_package)
$ErrorActionPreference = 'Stop'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltinRole]::Administrator)
if (-not $isAdmin) {
    Start-Process powershell -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File', "`"$PSCommandPath`"")
    exit
}

Write-Host "================================================"
Write-Host " DB Sync - Applying Update"
Write-Host "================================================"
Write-Host ""

if (Get-Process DbSyncManager -ErrorAction SilentlyContinue) {
    Write-Host "DB Sync Manager is currently open on this machine." -ForegroundColor Yellow
    Write-Host "Please close it, then double-click apply_update.bat again." -ForegroundColor Yellow
    Read-Host "Press Enter to exit"
    exit 1
}

$svc = Get-CimInstance Win32_Service -Filter "Name='DbSyncService'" -ErrorAction SilentlyContinue
if (-not $svc) {
    Write-Host "DB Sync Service isn't installed on this machine - nothing to update." -ForegroundColor Yellow
    Write-Host "(This package updates an existing install; use the full CustomerDeployment package for a new one.)"
    Read-Host "Press Enter to exit"
    exit 1
}

$here = Split-Path -Parent $PSCommandPath
$newVersion = (Get-Content (Join-Path $here 'files\\DbSyncService\\VERSION') -ErrorAction SilentlyContinue | Select-Object -First 1)
if ($newVersion) { Write-Host "Update version: v$($newVersion.Trim())" }

$exePath = $svc.PathName.Trim('"')
$serviceFolder = Split-Path $exePath -Parent
$installDir = Split-Path $serviceFolder -Parent
Write-Host "Found existing installation at: $installDir"
$oldVersion = (Get-Content (Join-Path $serviceFolder 'VERSION') -ErrorAction SilentlyContinue | Select-Object -First 1)
if ($oldVersion) { Write-Host "Installed version: v$($oldVersion.Trim())" } else { Write-Host "Installed version: unknown (older build)" }

Write-Host "Stopping DB Sync Service..."
Stop-Service -Name DbSyncService -Force -ErrorAction SilentlyContinue
$timeout = 30
while ((Get-Service DbSyncService).Status -ne 'Stopped' -and $timeout -gt 0) {
    Start-Sleep -Seconds 1
    $timeout--
}
if ((Get-Service DbSyncService).Status -ne 'Stopped') {
    Write-Host "Could not stop the service - aborting update." -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

Write-Host "Copying updated program files..."
if (Test-Path $serviceFolder) {
    Remove-Item -Path $serviceFolder -Recurse -Force
}
Copy-Item -Path (Join-Path $here 'files\\DbSyncService') -Destination $installDir -Recurse -Force
Copy-Item (Join-Path $here 'files\\DbSyncManager.exe') (Join-Path $installDir 'DbSyncManager.exe') -Force

# "Auto Start on Windows" (Manager -> Build & Install, saved in
# config\\settings.json, default ON): Automatic, else Manual. Also repairs
# older installs left Disabled.
$autoStart = $true
$settingsFile = Join-Path $installDir 'config\\settings.json'
if (Test-Path $settingsFile) {
    try {
        $s = Get-Content $settingsFile -Raw | ConvertFrom-Json
        if ($s.PSObject.Properties.Name -contains 'auto_start') { $autoStart = [bool]$s.auto_start }
    } catch { }
}
if ($autoStart) { Set-Service -Name DbSyncService -StartupType Automatic } else { Set-Service -Name DbSyncService -StartupType Manual }
# Files no longer match any published release hash; let the in-app updater
# treat this install as outdated.
Remove-Item (Join-Path $serviceFolder '.release_sha256') -ErrorAction SilentlyContinue

Write-Host "Starting DB Sync Service..."
Start-Service -Name DbSyncService

Write-Host ""
Write-Host "Update complete." -ForegroundColor Green
Read-Host "Press Enter to close"
"""

APPLY_UPDATE_BAT = """@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0apply_update.ps1"
"""


def prepare_update_package(on_output=None):
    """Packages just the two built EXEs plus a self-elevating, self-locating
    apply script, for patching an already-deployed customer install without
    touching their config/jobs/license."""
    import shutil

    if not os.path.exists(SERVICE_EXE_PATH) or not os.path.exists(MANAGER_EXE_PATH):
        return False, "Build both the Service and Manager programs first (Step 1 above)."

    def log(msg):
        if on_output:
            on_output(msg)

    if os.path.exists(UPDATE_DIR):
        shutil.rmtree(UPDATE_DIR)
    os.makedirs(UPDATE_DIR)
    files_dir = os.path.join(UPDATE_DIR, "files")
    os.makedirs(files_dir)

    shutil.copytree(os.path.dirname(SERVICE_EXE_PATH), os.path.join(files_dir, SERVICE_FOLDER_NAME))
    log("Staged %s\\ (service program + its files)" % SERVICE_FOLDER_NAME)
    shutil.copy2(MANAGER_EXE_PATH, os.path.join(files_dir, MANAGER_EXE_NAME))
    log("Staged %s" % MANAGER_EXE_NAME)

    with open(os.path.join(UPDATE_DIR, "apply_update.ps1"), "w", encoding="utf-8") as f:
        f.write(APPLY_UPDATE_PS1)
    with open(os.path.join(UPDATE_DIR, "apply_update.bat"), "w", encoding="utf-8") as f:
        f.write(APPLY_UPDATE_BAT)
    with open(os.path.join(UPDATE_DIR, "README - READ ME FIRST.txt"), "w", encoding="utf-8") as f:
        f.write(UPDATE_README)
    log("Wrote apply_update.bat + instructions")

    return True, (
        "Update package ready at:\n%s\n\n"
        "Zip this folder and send it to the customer - they double-click "
        "apply_update.bat and it does the rest." % UPDATE_DIR
    )


def _service_command(verb, extra=None):
    cmd = service_target() + [verb]
    if extra:
        cmd += extra
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=BASE_DIR, **_NO_WINDOW)
    ok = proc.returncode == 0
    out = (proc.stdout or "") + (proc.stderr or "")
    return ok, out.strip() or ("OK" if ok else "Failed (exit %d)" % proc.returncode)


def _wait_for_not_installed(timeout=15):
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        if query_status() == "not_installed":
            return True
        time.sleep(0.5)
    return False


def get_start_type():
    """Returns "auto", "manual", "disabled", or None if not installed /
    unreadable. Needs no Administrator rights."""
    import win32service
    try:
        scm = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_CONNECT)
        try:
            svc = win32service.OpenService(scm, SERVICE_NAME, win32service.SERVICE_QUERY_CONFIG)
            try:
                start = win32service.QueryServiceConfig(svc)[1]
            finally:
                win32service.CloseServiceHandle(svc)
        finally:
            win32service.CloseServiceHandle(scm)
    except Exception:  # noqa: BLE001
        return None
    return {
        win32service.SERVICE_AUTO_START: "auto",
        win32service.SERVICE_DEMAND_START: "manual",
        win32service.SERVICE_DISABLED: "disabled",
    }.get(start)


def set_auto_start(enabled):
    """Sets the installed service to Automatic (enabled) or Manual start.
    Requires Administrator. Returns (ok, message)."""
    return _set_start_type(enabled)


def apply_saved_start_type():
    """Applies the "Auto Start on Windows" preference (config/settings.json,
    default ON) to the installed service."""
    from app.core import settings
    return _set_start_type(settings.auto_start_enabled())


def _set_start_type(auto):
    """Directly sets the service's start type (Automatic, or Manual when
    auto is False) via the Win32 API, bypassing pywin32's command-line
    install/update path entirely.

    That CLI path is unreliable here: win32serviceutil.HandleCommandLine
    uses classic (POSIX) getopt, which stops parsing options at the first
    non-option argument, and - more importantly - if the service registration
    still technically exists (e.g. mid-removal), "install" silently falls
    back to "update" internally. Between that fallback and (a now-fixed)
    missing exit-code propagation making failures look like successes, a
    reinstall could silently leave the service registered as DISABLED
    instead of Automatic. This makes the start type unconditionally correct
    regardless of whatever that dance actually did."""
    import win32service
    start = win32service.SERVICE_AUTO_START if auto else win32service.SERVICE_DEMAND_START
    try:
        scm = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_ALL_ACCESS)
        try:
            svc = win32service.OpenService(scm, SERVICE_NAME, win32service.SERVICE_ALL_ACCESS)
            try:
                win32service.ChangeServiceConfig(
                    svc,
                    win32service.SERVICE_NO_CHANGE,
                    start,
                    win32service.SERVICE_NO_CHANGE,
                    None, None, False, None, None, None, None,
                )
            finally:
                win32service.CloseServiceHandle(svc)
        finally:
            win32service.CloseServiceHandle(scm)
        return True, "Start type set to %s." % ("Automatic" if auto else "Manual")
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def install_service():
    """Registers the service pointing at whatever exe is running this code
    right now. Self-healing: if a (possibly stale, e.g. pointing at a build
    that no longer exists after a rebuild) registration already exists, it is
    removed first so the new registration always reflects the current build -
    this is what makes clicking "Install" safe to use as a "Reinstall" too."""
    status = query_status()
    if status == "running":
        stop_service()
        status = query_status()
    if status != "not_installed":
        uninstall_service()
        if not _wait_for_not_installed():
            return False, (
                "Could not fully remove the previous service registration (Windows still "
                "shows it as 'marked for deletion'). Close any open Services window or "
                "command prompt referencing DbSyncService, then try Install again."
            )
    from app.core import settings
    auto = settings.auto_start_enabled()
    ok, msg = _service_command("--startup", ["auto" if auto else "manual", "install"])
    ok2, msg2 = _set_start_type(auto)
    if not ok2:
        return ok, msg + " (warning: could not set the start type: %s)" % msg2
    return ok, msg + "\n" + msg2


def uninstall_service():
    return _service_command("remove")


def start_service():
    return _service_command("start")


def stop_service():
    return _service_command("stop")


def restart_service():
    return _service_command("restart")


def query_status():
    """Returns one of: running, stopped, not_installed, unknown."""
    try:
        proc = subprocess.run(
            ["sc", "query", SERVICE_NAME], capture_output=True, text=True, **_NO_WINDOW,
        )
        out = proc.stdout
        if "does not exist" in (proc.stderr or "") or "1060" in out:
            return "not_installed"
        if "RUNNING" in out:
            return "running"
        if "STOPPED" in out:
            return "stopped"
        return "unknown"
    except Exception:
        return "unknown"
