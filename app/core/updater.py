"""In-app "Check for / Install Update" for the background service.

The latest release is whatever is on the public repo's `develop` branch (see
constants.RELEASE_RAW_BASE). Its VERSION file (MAJOR.MINOR.PATCH) is compared
with DbSyncService\\VERSION next to the installed service; an update is
offered when the published version is HIGHER. (Releases published before
version numbers existed have no VERSION file - for those the published
DbSyncService.sha256 is compared with DbSyncService\\.release_sha256.)

The new DbSyncService.zip is downloaded, verified against the published
SHA256, and swapped in: stop service -> rename old folder aside (with
retries; a just-stopped service can hold file handles for a moment) -> move
new folder in -> apply the "Auto Start on Windows" setting -> start service.

Only the service is updated here. DbSyncManager.exe can't safely overwrite
itself while running - for a new Manager build, re-run the installer.
"""
import hashlib
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

from app import version as semver
from app.constants import APP_VERSION, RELEASE_RAW_BASE, SERVICE_NAME
from app.core.logger import get_logger

log = get_logger("updater")

SERVICE_ZIP = "DbSyncService.zip"
SERVICE_SHA = "DbSyncService.sha256"
SERVICE_FOLDER = "DbSyncService"
HASH_MARKER = ".release_sha256"
VERSION_FILE = "VERSION"

_SWAP_RETRIES = 20
_SWAP_DELAY = 1.0


class UpdateError(Exception):
    pass


def _url(name):
    # Query string defeats the raw.githubusercontent.com CDN cache so a
    # just-pushed build is seen immediately.
    return "%s%s?t=%d" % (RELEASE_RAW_BASE, name, int(time.time()))


def _fetch_text(name, timeout=30):
    with urllib.request.urlopen(_url(name), timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def _download(name, dest, on_progress=None, timeout=60):
    with urllib.request.urlopen(_url(name), timeout=timeout) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1024 * 256)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if on_progress and total:
                on_progress("Downloading... %d%%" % (done * 100 // total))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def installed_service_dir():
    """Folder the INSTALLED service runs from (asked from Windows itself, so
    it works wherever the customer originally unzipped the program)."""
    import win32service
    scm = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_CONNECT)
    try:
        try:
            svc = win32service.OpenService(scm, SERVICE_NAME, win32service.SERVICE_QUERY_CONFIG)
        except Exception:  # noqa: BLE001
            return None
        try:
            binpath = win32service.QueryServiceConfig(svc)[3]
        finally:
            win32service.CloseServiceHandle(svc)
    finally:
        win32service.CloseServiceHandle(scm)
    exe = binpath.strip()
    if exe.startswith('"'):
        exe = exe[1:exe.index('"', 1)]
    return os.path.dirname(exe)


def remote_hash():
    text = _fetch_text(SERVICE_SHA).strip()
    h = text.split()[0].lower() if text else ""
    if len(h) != 64:
        raise UpdateError("Unexpected content in %s on the update server." % SERVICE_SHA)
    return h


def local_hash(service_dir):
    try:
        with open(os.path.join(service_dir, HASH_MARKER), "r", encoding="ascii") as f:
            return f.read().strip().lower()
    except OSError:
        return None  # installed before hash tracking existed -> treat as outdated


def remote_version():
    """Published release version, or None for a release that predates
    version numbers (no VERSION file)."""
    try:
        text = _fetch_text(VERSION_FILE).strip()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    semver.parse(text)  # raises ValueError on garbage
    return text


def local_version(service_dir):
    try:
        with open(os.path.join(service_dir, VERSION_FILE), "r", encoding="ascii") as f:
            text = f.read().strip()
        semver.parse(text)
        return text
    except (OSError, ValueError):
        return None  # built before version numbers existed -> treat as outdated


def check():
    """Returns dict(service_dir, local, remote, local_version, remote_version,
    manager_version, update_available, manager_update_available)."""
    service_dir = installed_service_dir()
    if not service_dir:
        raise UpdateError("The DB Sync Service is not installed on this machine - "
                          "install it first (Build & Install tab, or the installer).")
    remote = remote_hash()
    local = local_hash(service_dir)
    try:
        rver = remote_version()
    except ValueError:
        raise UpdateError("Unexpected content in %s on the update server." % VERSION_FILE)
    lver = local_version(service_dir)
    if rver:
        available = semver.is_newer(rver, lver)
    else:
        available = local != remote
    return {
        "service_dir": service_dir,
        "local": local,
        "remote": remote,
        "local_version": lver,
        "remote_version": rver,
        "manager_version": APP_VERSION,
        "update_available": available,
        "manager_update_available": bool(rver) and semver.is_newer(rver, APP_VERSION),
    }


def _retry(fn, what):
    last = None
    for _ in range(_SWAP_RETRIES):
        try:
            return fn()
        except OSError as e:
            last = e
            time.sleep(_SWAP_DELAY)
    raise UpdateError("Could not %s after %d attempts: %s" % (what, _SWAP_RETRIES, last))


def _stop_service(timeout=60):
    import win32service
    import win32serviceutil
    status = win32serviceutil.QueryServiceStatus(SERVICE_NAME)[1]
    if status == win32service.SERVICE_STOPPED:
        return False
    win32serviceutil.StopService(SERVICE_NAME)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if win32serviceutil.QueryServiceStatus(SERVICE_NAME)[1] == win32service.SERVICE_STOPPED:
            return True
        time.sleep(0.5)
    raise UpdateError("The service did not stop within %d seconds." % timeout)


def _start_service():
    import win32serviceutil
    win32serviceutil.StartService(SERVICE_NAME)


def apply_update(on_progress=None):
    """Downloads and installs the latest service build. Requires
    Administrator. Returns a human-readable result message."""
    from app.core import service_ctl

    def say(msg):
        log.info("Update: %s", msg)
        if on_progress:
            on_progress(msg)

    info = check()
    if not info["update_available"]:
        return "Already up to date."
    service_dir = info["service_dir"]
    install_dir = os.path.dirname(service_dir)

    tmp = tempfile.mkdtemp(prefix="dbsync_update_")
    try:
        zip_path = os.path.join(tmp, SERVICE_ZIP)
        say("Downloading latest service build...")
        _download(SERVICE_ZIP, zip_path, on_progress=on_progress)
        actual = sha256_file(zip_path)
        if actual != info["remote"]:
            raise UpdateError("Downloaded file is incomplete or changed during download "
                              "(hash mismatch) - try again in a minute.")

        say("Extracting...")
        staging = os.path.join(install_dir, SERVICE_FOLDER + ".new")
        if os.path.exists(staging):
            shutil.rmtree(staging, ignore_errors=True)
        extract_root = os.path.join(tmp, "x")
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(extract_root)
        new_dir = os.path.join(extract_root, SERVICE_FOLDER)
        if not os.path.exists(os.path.join(new_dir, "DbSyncService.exe")):
            raise UpdateError("Update package is missing DbSyncService.exe.")
        shutil.copytree(new_dir, staging)
        with open(os.path.join(staging, HASH_MARKER), "w", encoding="ascii") as f:
            f.write(info["remote"])

        say("Stopping service...")
        was_running = _stop_service()

        backup = service_dir + ".old"
        if os.path.exists(backup):
            shutil.rmtree(backup, ignore_errors=True)
        say("Replacing program files...")
        _retry(lambda: os.rename(service_dir, backup), "move the old service folder aside")
        try:
            _retry(lambda: os.rename(staging, service_dir), "move the new service folder in")
        except UpdateError:
            os.rename(backup, service_dir)  # roll back
            raise

        # "Auto Start on Windows" setting (default ON = Automatic). Also
        # repairs installs left Disabled.
        ok, msg = service_ctl.apply_saved_start_type()
        if not ok:
            log.warning("Update: could not set the service start type: %s", msg)

        say("Starting service...")
        try:
            _start_service()
        except Exception as e:  # noqa: BLE001
            if was_running:
                raise UpdateError("Files were updated but the service failed to start: %s" % e)
        shutil.rmtree(backup, ignore_errors=True)
        done = "Service updated to v%s and restarted." % info["remote_version"] if info["remote_version"] \
            else "Service updated and restarted."
        return (done + "\n\nNote: this updates the background service only. "
                "For a newer Manager (this window), re-run the installer.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
