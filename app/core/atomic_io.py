"""Crash-safe, thread-safe JSON file writes shared by everything that
persists state (config/jobs.json, config/resync_job.json).

A plain write-to-".tmp"-then-os.replace() is NOT enough on Windows when two
threads (or the GUI and the service) can write the same file at once:
  - a fixed temp name means two writers clobber each other's temp file, and
  - even with unique temp names, concurrent os.replace() onto the SAME
    destination can itself fail with WinError 5 (access denied) while the
    other replace is in flight.
So every write uses a unique temp file, all writes within this process are
serialized by one lock, and a short retry loop covers the remaining
cross-process window (the GUI and the service are separate processes).
"""
import json
import os
import threading
import time
import uuid

_write_lock = threading.RLock()

_RETRIES = 20
_RETRY_DELAY = 0.05  # seconds; ~1s worst case in total


def write_json(path, data):
    tmp = "%s.%s.tmp" % (path, uuid.uuid4().hex[:8])
    with _write_lock:
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, default=str)
                f.flush()
                os.fsync(f.fileno())
            last_err = None
            for _ in range(_RETRIES):
                try:
                    os.replace(tmp, path)
                    return
                except PermissionError as e:
                    last_err = e
                    time.sleep(_RETRY_DELAY)
            raise last_err
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass


def read_json(path, default=None):
    """Reads a JSON file, retrying briefly if another process is mid-replace
    (Windows can report PermissionError for that instant). Returns `default`
    if the file is missing or unparsable."""
    for _ in range(_RETRIES):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return default
        except ValueError:
            return default
        except PermissionError:
            time.sleep(_RETRY_DELAY)
    return default
