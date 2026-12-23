"""Shared logging setup used by both the GUI (Manager) and the Windows
Service. Everything goes to logs/db_sync.log (rotating) so the GUI's Monitor
tab can tail a single file regardless of which process wrote it.
"""
import logging
import logging.handlers

from app.constants import LOG_FILE

_configured = False


def setup_logging(component="app", debug=False):
    global _configured
    root = logging.getLogger("db_sync")
    if _configured:
        return root
    root.setLevel(logging.DEBUG if debug else logging.INFO)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] [{}] %(message)s".format(component),
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    if debug:
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        root.addHandler(console)

    _configured = True
    return root


def get_logger(name=None):
    return logging.getLogger("db_sync" + ("." + name if name else ""))
