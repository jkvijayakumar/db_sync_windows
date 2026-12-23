"""Best-effort installer for database *engines* themselves (not just the
Python drivers) using Windows Package Manager (winget), which ships with
Windows 10/11. This is what satisfies "even install that app" from a source
or local target that doesn't have the DB server installed yet.

Requires: winget available on PATH, an internet connection, and an elevated
prompt (winget installers for these packages need admin rights).
"""
import shutil
import subprocess

# winget.exe is a console-subsystem program; launched from this --windowed
# GUI (which has no console) it would otherwise flash a new console window
# open. Suppressed without affecting captured stdout/stderr.
_NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW}

WINGET_IDS = {
    "postgresql": "PostgreSQL.PostgreSQL.16",
    "mysql": "Oracle.MySQL",
    "mssql": "Microsoft.SQLServer.2022.Express",
}

DEFAULT_PORT_AFTER_INSTALL = {
    "postgresql": 5432,
    "mysql": 3306,
    "mssql": 1433,
}


def winget_available():
    return shutil.which("winget") is not None


def is_engine_installed(db_type):
    """Heuristic: try to see if winget already lists the package as
    installed. Not perfect (a manually-installed engine may not be tracked
    by winget) but good enough as a hint before offering to install."""
    if not winget_available():
        return None
    pkg_id = WINGET_IDS.get(db_type)
    if not pkg_id:
        return None
    try:
        out = subprocess.run(
            ["winget", "list", "--id", pkg_id],
            capture_output=True, text=True, timeout=30, **_NO_WINDOW,
        )
        return pkg_id in out.stdout
    except Exception:
        return None


def install_engine(db_type, on_output=None):
    """Runs `winget install` for the given engine, streaming output lines to
    on_output(line) if provided. Returns (success: bool, message: str).
    Must be called from an elevated process."""
    pkg_id = WINGET_IDS.get(db_type)
    if not pkg_id:
        return False, "No known winget package for %s" % db_type
    if not winget_available():
        return False, (
            "winget (Windows Package Manager) was not found on this machine. "
            "Install 'App Installer' from the Microsoft Store, then try again."
        )
    cmd = [
        "winget", "install", "--id", pkg_id, "-e",
        "--accept-package-agreements", "--accept-source-agreements", "--silent",
    ]
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, **_NO_WINDOW,
        )
        for line in proc.stdout:
            if on_output:
                on_output(line.rstrip())
        proc.wait()
        if proc.returncode == 0:
            return True, "%s installed successfully." % pkg_id
        return False, "winget exited with code %d - see output above." % proc.returncode
    except Exception as e:  # noqa: BLE001
        return False, str(e)
