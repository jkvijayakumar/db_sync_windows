"""Windows Service wrapper (pywin32) around the generic sync engine.

Can also be run directly from a console for debugging:
    python -m app.service.db_sync_service debug

Standard pywin32 service verbs (install/start/stop/restart/remove) are
handled by win32serviceutil.HandleCommandLine, which is exactly what the
GUI's "Build & Install" tab shells out to - the end user never needs to
type any of this themselves.
"""
import sys
import time

import servicemanager
import win32event
import win32service
import win32serviceutil

from app.constants import APP_VERSION, SERVICE_DESCRIPTION, SERVICE_DISPLAY_NAME, SERVICE_NAME
from app.core import license_manager
from app.core.logger import setup_logging, get_logger
from app.core.resync import ResyncWorker
from app.core.sync_engine import SyncManager

# How often (in 5-second wait-loop ticks) to re-verify the license while
# running, so relocating this folder to another machine stops syncing
# without needing a service restart.
LICENSE_RECHECK_TICKS = 12  # ~60 seconds


class DbSyncWindowsService(win32serviceutil.ServiceFramework):
    _svc_name_ = SERVICE_NAME
    _svc_display_name_ = SERVICE_DISPLAY_NAME
    _svc_description_ = SERVICE_DESCRIPTION

    def __init__(self, args):
        win32serviceutil.ServiceFramework.__init__(self, args)
        self.stop_event = win32event.CreateEvent(None, 0, 0, None)
        self.manager = SyncManager()
        self.resync_worker = ResyncWorker()

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        log = get_logger("service")
        log.info("Stop requested - shutting down sync jobs...")
        self.manager.stop_all()
        self.resync_worker.stop()
        win32event.SetEvent(self.stop_event)

    def SvcDoRun(self):
        setup_logging(component="service")
        log = get_logger("service")
        servicemanager.LogMsg(
            servicemanager.EVENTLOG_INFORMATION_TYPE,
            servicemanager.PYS_SERVICE_STARTED,
            (self._svc_name_, ""),
        )
        log.info("=" * 60)
        log.info("%s v%s starting", SERVICE_DISPLAY_NAME, APP_VERSION)

        ok, info = license_manager.verify_license()
        if not ok:
            msg = "Not licensed for this machine - refusing to start: %s" % info.get("error")
            log.error(msg)
            servicemanager.LogErrorMsg(msg)
            self.ReportServiceStatus(win32service.SERVICE_STOPPED)
            return
        log.info("License OK (customer=%s)", info.get("customer", ""))

        try:
            self.manager.start_all()
        except Exception as e:  # noqa: BLE001
            log.error("Failed to start jobs: %s", e)
        self.resync_worker.start()

        ticks_since_license_check = 0
        while True:
            rc = win32event.WaitForSingleObject(self.stop_event, 5000)
            if rc == win32event.WAIT_OBJECT_0:
                break
            # Pick up jobs added / enabled / disabled / deleted in the Manager
            # without needing a service restart.
            try:
                self.manager.reconcile()
            except Exception as e:  # noqa: BLE001
                log.error("Could not refresh the job list: %s", e)
            ticks_since_license_check += 1
            if ticks_since_license_check >= LICENSE_RECHECK_TICKS:
                ticks_since_license_check = 0
                ok, info = license_manager.verify_license()
                if not ok:
                    log.error("License is no longer valid (%s) - stopping sync jobs.", info.get("error"))
                    self.manager.stop_all()
                    self.resync_worker.stop()
                    break
        log.info("%s stopped", SERVICE_DISPLAY_NAME)


def _run_debug():
    setup_logging(component="service", debug=True)
    log = get_logger("service")
    log.info("Running in debug/console mode (Ctrl+C to stop)")
    ok, info = license_manager.verify_license()
    if not ok:
        log.error("Not licensed for this machine - refusing to start: %s", info.get("error"))
        return
    log.info("License OK (customer=%s)", info.get("customer", ""))
    manager = SyncManager()
    manager.start_all()
    worker = ResyncWorker()
    worker.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        log.info("Stopping...")
        manager.stop_all()
        worker.stop()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        # This is how Windows' Service Control Manager actually launches an
        # installed service's binary: with NO arguments at all.
        # win32serviceutil.HandleCommandLine() is only a command-line verb
        # dispatcher (install/start/stop/remove/debug) - it does NOT host
        # the service itself, so it must never be reached in this case, or
        # SCM never receives a status update and times out (Error 1053).
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(DbSyncWindowsService)
        servicemanager.StartServiceCtrlDispatcher()
    elif sys.argv[1] == "debug":
        _run_debug()
    else:
        # HandleCommandLine returns a non-zero error code on failure (e.g.
        # "start" failing) but does not itself exit with it - propagate it
        # as the process's real exit code, or callers checking the
        # subprocess's return code (see service_ctl._service_command) would
        # see success even when the underlying operation actually failed.
        sys.exit(win32serviceutil.HandleCommandLine(DbSyncWindowsService))
