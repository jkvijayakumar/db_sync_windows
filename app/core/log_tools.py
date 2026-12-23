"""Helpers for the Failed Log tab: extracting error entries from the shared
log file and archiving/clearing it."""
import datetime
import os
import re
import shutil

from app.constants import LOG_DIR, LOG_FILE

_ENTRY_START = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \[")

# Read at most this much from the end of the log (the file rotates at 5 MB).
_MAX_BYTES = 6 * 1024 * 1024


def _entries(text):
    """Groups lines into log entries: a line starting with a timestamp opens
    an entry, following lines without one (tracebacks) belong to it."""
    entry = None
    for line in text.splitlines():
        if _ENTRY_START.match(line):
            if entry is not None:
                yield entry
            entry = [line]
        elif entry is not None:
            entry.append(line)
    if entry is not None:
        yield entry


def error_entries(path=LOG_FILE, limit=1000):
    """Returns ERROR/CRITICAL entries, newest first, each as one string."""
    if not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - _MAX_BYTES))
        text = f.read().decode("utf-8", errors="replace")
    found = [
        "\n".join(e) for e in _entries(text)
        if "[ERROR]" in e[0] or "[CRITICAL]" in e[0]
    ]
    found.reverse()
    return found[:limit]


def archive_and_clear(path=LOG_FILE):
    """Copies the live log to logs/db_sync_YYYYmmdd_HHMMSS.log, then
    truncates the live file IN PLACE (not delete+recreate) so the service's
    already-open append handle keeps writing to it without a restart.
    Returns the archive path, or None if there was nothing to archive."""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return None
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    base = os.path.splitext(os.path.basename(path))[0]
    archive = os.path.join(LOG_DIR, "%s_%s.log" % (base, stamp))
    shutil.copy2(path, archive)
    with open(path, "r+b") as f:
        f.truncate(0)
    return archive
