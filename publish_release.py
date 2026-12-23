"""Publishes the current build to the public distribution repo.

release/ is a NESTED git checkout of the public repo's `develop` branch (its
own .git and remote - nothing here enters any source repo's history). Each
run copies in the freshly built files plus a VERSION file (app/version.py's
MAJOR.MINOR.PATCH), commits "Release vX.Y.Z", tags it vX.Y.Z, and pushes the
branch and the tag. `develop`'s current commit is always the latest release.
If the GitHub CLI (gh) is available, a GitHub Release with the binaries
attached is created for the tag as well (best effort).

A version can be published only once: if tag vX.Y.Z already exists, bump
the version (build scripts: --bump patch|minor|major) and build again.

Called as the last step of build_customer_package.py and
build_update_package.py; can also be run on its own:
    venv\\Scripts\\python publish_release.py
"""
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile

from app.constants import APP_VERSION, BASE_DIR, RELEASE_BRANCH, RELEASE_REPO
from app.core import service_ctl

RELEASE_DIR = os.path.join(BASE_DIR, "release")
DIST_SRC = os.path.join(BASE_DIR, "distribution")
REMOTE_URL = "https://github.com/%s.git" % RELEASE_REPO


def _git(*args, check=True):
    proc = subprocess.run(["git", "-C", RELEASE_DIR] + list(args), capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError("git %s failed:\n%s%s" % (" ".join(args), proc.stdout, proc.stderr))
    return proc


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _ensure_checkout(log):
    if os.path.isdir(os.path.join(RELEASE_DIR, ".git")):
        _git("fetch", "origin", "--tags", check=False)
        if _git("rev-parse", "--verify", "origin/" + RELEASE_BRANCH, check=False).returncode == 0:
            _git("checkout", "-B", RELEASE_BRANCH, "origin/" + RELEASE_BRANCH)
        return
    log("Creating nested release checkout in %s" % RELEASE_DIR)
    os.makedirs(RELEASE_DIR, exist_ok=True)
    _git("init")
    _git("remote", "add", "origin", REMOTE_URL)
    _git("fetch", "origin", "--tags", check=False)
    if _git("rev-parse", "--verify", "origin/" + RELEASE_BRANCH, check=False).returncode == 0:
        _git("checkout", "-B", RELEASE_BRANCH, "origin/" + RELEASE_BRANCH)
    else:
        _git("checkout", "-b", RELEASE_BRANCH)


def _zip_service(dest):
    src = os.path.dirname(service_ctl.SERVICE_EXE_PATH)  # dist/DbSyncService
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for root, _, files in os.walk(src):
            for name in files:
                full = os.path.join(root, name)
                arc = os.path.join("DbSyncService", os.path.relpath(full, src))
                z.write(full, arc)


def _tag_exists(tag):
    return _git("rev-parse", "--verify", "--quiet", "refs/tags/" + tag, check=False).returncode == 0


def _tag_on_remote(tag):
    proc = _git("ls-remote", "--tags", "origin", "refs/tags/" + tag, check=False)
    return proc.returncode == 0 and bool(proc.stdout.strip())


def _push_cmds(tag):
    return ("git -C release push -u origin %s\n  git -C release push origin %s" % (RELEASE_BRANCH, tag))


def _github_release(tag, log):
    """Best effort: a GitHub Release page for the tag, binaries attached."""
    if not shutil.which("gh"):
        log("GitHub CLI (gh) not found - skipping the GitHub Release page (the tag is pushed).")
        return
    assets = [os.path.join(RELEASE_DIR, n) for n in
              ("DbSyncService.zip", "DbSyncManager.exe", "DbSyncService.sha256", "DbSyncManager.sha256", "install.ps1")]
    notes = ("DB Sync %s\n\nInstall or upgrade (PowerShell):\n\n"
             "    irm https://raw.githubusercontent.com/%s/%s/install.ps1 | iex\n"
             % (tag, RELEASE_REPO, RELEASE_BRANCH))
    proc = subprocess.run(
        ["gh", "release", "create", tag, "--repo", RELEASE_REPO, "--verify-tag",
         "--title", "DB Sync %s" % tag, "--notes", notes] + assets,
        capture_output=True, text=True)
    if proc.returncode == 0:
        log("GitHub Release %s created." % tag)
    else:
        log("Could not create the GitHub Release page (the tag is pushed): %s" % (proc.stderr or proc.stdout).strip())


def publish(on_output=None, push=True):
    def log(msg):
        if on_output:
            on_output(msg)

    if not os.path.exists(service_ctl.SERVICE_EXE_PATH) or not os.path.exists(service_ctl.MANAGER_EXE_PATH):
        return False, "Build both programs first."
    tag = "v" + APP_VERSION
    try:
        _ensure_checkout(log)

        if _tag_exists(tag):
            if push and not _tag_on_remote(tag):
                return False, ("%s is already committed in release/ but was never pushed. Push it with:\n  %s"
                               % (tag, _push_cmds(tag)))
            return False, ("%s is already published. Bump the version (--bump patch|minor|major) "
                           "and build again - a version number is never reused." % tag)

        svc_zip = os.path.join(RELEASE_DIR, "DbSyncService.zip")
        log("Zipping service build...")
        _zip_service(svc_zip)
        mgr = os.path.join(RELEASE_DIR, "DbSyncManager.exe")
        shutil.copy2(service_ctl.MANAGER_EXE_PATH, mgr)
        for path, name in ((svc_zip, "DbSyncService"), (mgr, "DbSyncManager")):
            with open(os.path.join(RELEASE_DIR, name + ".sha256"), "w", encoding="ascii", newline="\n") as f:
                f.write("%s  %s\n" % (_sha256(path), os.path.basename(path)))
        for name in ("install.ps1", "README.md"):
            shutil.copy2(os.path.join(DIST_SRC, name), os.path.join(RELEASE_DIR, name))
        with open(os.path.join(RELEASE_DIR, "VERSION"), "w", encoding="ascii", newline="\n") as f:
            f.write(APP_VERSION + "\n")
        with open(os.path.join(RELEASE_DIR, ".gitattributes"), "w", encoding="ascii", newline="\n") as f:
            f.write("*.zip binary\n*.exe binary\n*.ps1 text eol=crlf\n")

        _git("add", "-A")
        if _git("diff", "--cached", "--quiet", check=False).returncode == 0:
            return True, "Release unchanged - nothing to publish."
        _git("commit", "-m", "Release %s" % tag)
        _git("tag", "-a", tag, "-m", "DB Sync %s" % tag)
        log("Committed and tagged %s." % tag)
        if not push:
            return True, "Committed and tagged %s locally (push skipped)." % tag
        proc = _git("push", "-u", "origin", RELEASE_BRANCH, check=False)
        if proc.returncode == 0:
            proc = _git("push", "origin", tag, check=False)
        if proc.returncode != 0:
            return False, ("Committed and tagged %s locally but PUSH FAILED. Once you have write access to %s, run:\n"
                           "  %s\n%s" % (tag, RELEASE_REPO, _push_cmds(tag), proc.stderr))
        _github_release(tag, log)
        return True, "Published %s to %s (%s branch)." % (tag, RELEASE_REPO, RELEASE_BRANCH)
    except Exception as e:  # noqa: BLE001
        return False, "Publish failed: %s" % e


if __name__ == "__main__":
    ok, msg = publish(on_output=lambda m: print("  " + m))
    print(msg)
    sys.exit(0 if ok else 1)
