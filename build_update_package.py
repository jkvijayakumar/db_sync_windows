"""Builds both EXEs and assembles an UpdatePackage folder for patching an
ALREADY-DEPLOYED customer install (bug fixes/changes) without touching
their config/jobs/license. Run via build_update_package.bat.
"""
import sys

import publish_release
from app.core import service_ctl


def _stream(prefix):
    def on_output(line):
        if line:
            print("  " + line)
    return on_output


def main():
    print("=" * 70)
    print("DB Sync - building update package")
    print("=" * 70)

    print("\n[1/4] Building DbSyncService.exe ...")
    ok, msg = service_ctl.build_service_exe(on_output=_stream("service"))
    print(msg)
    if not ok:
        return 1

    print("\n[2/4] Building DbSyncManager.exe ...")
    ok, msg = service_ctl.build_manager_exe(on_output=_stream("manager"))
    print(msg)
    if not ok:
        return 1

    print("\n[3/4] Assembling UpdatePackage ...")
    ok, msg = service_ctl.prepare_update_package(on_output=_stream("package"))
    print(msg)
    if not ok:
        return 1

    print("\nDone. Zip the UpdatePackage folder and send it to the customer.")

    # Last step, every build: publish to the public release repo (nested
    # git checkout in release/). A failed push doesn't undo the package
    # built above - it's reported so it can be pushed manually.
    print("\n[4/4] Publishing to the online release (GitHub, develop branch) ...")
    ok, msg = publish_release.publish(on_output=_stream("publish"))
    print(msg)
    if not ok:
        print("WARNING: the build above is fine, but it was NOT published online.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
