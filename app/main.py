"""GUI entry point (DB Sync Manager). Run with:
    python -m app.main
or via the built DbSyncManager.exe after using the Build & Install tab.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.logger import setup_logging, get_logger  # noqa: E402
from app.core import license_manager  # noqa: E402


def _start_main_window():
    from app.gui.main_window import main
    main()


def run():
    setup_logging(component="manager")
    log = get_logger("manager")
    from app.core import updater
    updater.cleanup_old_manager()  # leftover DbSyncManager.exe.old from a self-update
    ok, info = license_manager.verify_license()
    if ok:
        log.info("License valid (customer=%s)", info.get("customer", ""))
        _start_main_window()
    else:
        log.warning("Not licensed: %s", info.get("error"))
        from app.gui.activation_window import ActivationWindow
        ActivationWindow(on_activated=_start_main_window).mainloop()


if __name__ == "__main__":
    run()
