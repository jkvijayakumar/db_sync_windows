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

The Manager (DbSyncManager.exe next to the service folder) is updated too
when the release is newer than the installed Manager's file version. A
running EXE can't be overwritten on Windows, but it CAN be renamed: the old
file becomes DbSyncManager.exe.old, the verified new file is put in its
place, and the user is offered a restart. The .old file is deleted the next
time the Manager starts (cleanup_old_manager()).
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
from app.constants import RELEASE_RAW_BASE, SERVICE_NAME
from app.core.logger import get_logger

log = get_logger("updater")

SERVICE_ZIP = "DbSyncService.zip"
SERVICE_SHA = "DbSyncService.sha256"
SERVICE_FOLDER = "DbSyncService"
HASH_MARKER = ".release_sha256"
VERSION_FILE = "VERSION"
MANAGER_EXE = "DbSyncManager.exe"
MANAGER_SHA = "DbSyncManager.sha256"
OLD_SUFFIX = ".old"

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


def manager_path(install_dir):
    return os.path.join(install_dir, MANAGER_EXE)


def exe_version(path):
    """MAJOR.MINOR.PATCH from an EXE's Windows version resource, or None
    (missing file, or a build from before version numbers)."""
    try:
        import win32api
        info = win32api.GetFileVersionInfo(path, "\\")
        ms, ls = info["FileVersionMS"], info["FileVersionLS"]
        return "%d.%d.%d" % (ms >> 16, ms & 0xFFFF, ls >> 16)
    except Exception:  # noqa: BLE001
        return None


def cleanup_old_manager():
    """Called at Manager start-up: removes the DbSyncManager.exe.old left by
    a self-update (it was still running then, so it couldn't be deleted)."""
    import sys
    if not getattr(sys, "frozen", False):
        return
    old = sys.executable + OLD_SUFFIX
    if os.path.exists(old):
        try:
            os.remove(old)
        except OSError:
            pass  # an old instance is still open - try again next start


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
    manager_path, manager_version, service_update_available,
    manager_update_available, update_available)."""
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
        service_avail = semver.is_newer(rver, lver)
    else:
        service_avail = local != remote
    mgr = manager_path(os.path.dirname(service_dir))
    mver = exe_version(mgr) if os.path.exists(mgr) else None
    # Only versioned releases update the Manager (an unversioned one can't
    # be compared). A missing Manager file is restored too.
    manager_avail = bool(rver) and (not os.path.exists(mgr) or semver.is_newer(rver, mver))
    return {
        "service_dir": service_dir,
        "local": local,
        "remote": remote,
        "local_version": lver,
        "remote_version": rver,
        "manager_path": mgr,
        "manager_version": mver,
        "service_update_available": service_avail,
        "manager_update_available": manager_avail,
        "update_available": service_avail or manager_avail,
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
    """Downloads and installs the latest release: the service (if newer)
    and the Manager EXE (if newer). Requires Administrator. Returns
    (message, manager_replaced)."""
    def say(msg):
        log.info("Update: %s", msg)
        if on_progress:
            on_progress(msg)

    info = check()
    if not info["update_available"]:
        return "Already up to date.", False

    tmp = tempfile.mkdtemp(prefix="dbsync_update_")
    try:
        # Download + verify everything first, so a bad download changes nothing.
        new_mgr = None
        if info["manager_update_available"]:
            new_mgr = os.path.join(tmp, MANAGER_EXE)
            say("Downloading latest Manager...")
            _download(MANAGER_EXE, new_mgr, on_progress=on_progress)
            expected = _fetch_text(MANAGER_SHA).strip().split()[0].lower()
            if sha256_file(new_mgr) != expected:
                raise UpdateError("Downloaded Manager is incomplete or changed during download "
                                  "(hash mismatch) - try again in a minute.")

        done = []
        if info["service_update_available"]:
            _update_service(info, tmp, say, on_progress)
            done.append("Service updated%s and restarted." % (
                " to v%s" % info["remote_version"] if info["remote_version"] else ""))
        if new_mgr:
            say("Replacing Manager program...")
            _replace_manager(new_mgr, info["manager_path"])
            done.append("Manager updated to v%s - restart it to use the new version."
                        % info["remote_version"])
        return "\n".join(done), bool(new_mgr)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _replace_manager(new_exe, target):
    """Swap in a new DbSyncManager.exe even while it is running (rename the
    running file aside, then copy the new one in its place)."""
    old = target + OLD_SUFFIX
    if os.path.exists(old):
        try:
            os.remove(old)
        except OSError:
            # Still running from an earlier self-update: park it elsewhere.
            old = "%s.%d%s" % (target, int(time.time()), OLD_SUFFIX)
    moved = False
    if os.path.exists(target):
        _retry(lambda: os.rename(target, old), "move the old Manager aside")
        moved = True
    try:
        _retry(lambda: shutil.copy2(new_exe, target), "copy the new Manager in")
    except UpdateError:
        if moved:
            if os.path.exists(target):
                os.remove(target)
            os.rename(old, target)  # roll back
        raise
    if moved:
        try:
            os.remove(old)  # works if the Manager wasn't running from here
        except OSError:
            pass  # deleted by cleanup_old_manager() on the next start


def _update_service(info, tmp, say, on_progress):
    from app.core import service_ctl

    service_dir = info["service_dir"]
    install_dir = os.path.dirname(service_dir)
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
