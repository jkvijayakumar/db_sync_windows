"""Builds both standalone EXEs and assembles the ready-to-zip
CustomerDeployment folder. This is what run_manager.bat calls - it does the
same three things as clicking "Build Service Program", "Build Manager
Program" and "Prepare Customer Package" in the Manager's Build & Install
tab, just without opening the GUI.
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
    print("DB Sync - building customer deployment package")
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

    print("\n[3/4] Assembling CustomerDeployment package ...")
    ok, msg = service_ctl.prepare_customer_package(on_output=_stream("package"))
    print(msg)
    if not ok:
        return 1

    print("\nDone. Zip the CustomerDeployment folder and send it to the customer.")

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
