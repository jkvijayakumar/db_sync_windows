"""Application-wide constants and paths."""
import os
import sys


def _base_dir():
    # When frozen by PyInstaller, data files live next to the exe - EXCEPT
    # the Service, which is built --onedir (see service_ctl.py) and so its
    # exe sits one folder deeper (DbSyncService/DbSyncService.exe). Its
    # config/logs must still resolve to the shared install root next to
    # DbSyncManager.exe, not to its own subfolder, or the two programs would
    # each read/write a different config and never see each other's jobs.
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        if os.path.basename(exe_dir).lower() == "dbsyncservice":
            return os.path.dirname(exe_dir)
        return exe_dir
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


BASE_DIR = _base_dir()
CONFIG_DIR = os.path.join(BASE_DIR, "config")
LOG_DIR = os.path.join(BASE_DIR, "logs")
JOBS_FILE = os.path.join(CONFIG_DIR, "jobs.json")
LOG_FILE = os.path.join(LOG_DIR, "db_sync.log")
BUILD_LOG_FILE = os.path.join(LOG_DIR, "build.log")

APP_NAME = "DB Sync Manager"
from app.version import __version__ as APP_VERSION  # noqa: E402  (MAJOR.MINOR.PATCH)
SERVICE_NAME = "DbSyncService"
SERVICE_DISPLAY_NAME = "DB Sync Service"
SERVICE_DESCRIPTION = (
    "Synchronizes data between databases (PostgreSQL, MySQL, MSSQL) "
    "based on jobs configured in DB Sync Manager."
)

COMPANY_NAME = ""
CONTACT_NUMBERS = ["9788175571", "8344989016"]

SUPPORTED_DB_TYPES = ["postgresql", "mysql", "mssql"]

DB_TYPE_LABELS = {
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "mssql": "Microsoft SQL Server",
}

DEFAULT_PORTS = {
    "postgresql": 5432,
    "mysql": 3306,
    "mssql": 1433,
}

os.makedirs(CONFIG_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

# Public distribution repo (see publish_release.py / distribution/install.ps1).
# The `develop` branch's current commit is always the latest release; its
# VERSION file holds that release's MAJOR.MINOR.PATCH number and every
# release is also tagged vMAJOR.MINOR.PATCH.
RELEASE_REPO = "jkvijayakumar/db_sync_build_windows"
RELEASE_BRANCH = "develop"
RELEASE_RAW_BASE = "https://raw.githubusercontent.com/%s/%s/" % (RELEASE_REPO, RELEASE_BRANCH)
