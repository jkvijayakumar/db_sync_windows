"""Resync (backfill) of a bounded date range for one job target.

Flow:
  GUI  -> request() writes config/resync_job.json with status "requested".
  Service -> ResyncWorker thread polls that file, flips it to "running",
             re-reads the source for the date range in batches and pushes
             every row through the SAME write path as live sync
             (sync_engine.write_row: pk upsert or dedupe-by-natural-key), so
             re-running over already-synced history is always safe.
  Progress (offset cursor + counters) is saved back into the same file
  after every row, so a service restart mid-job resumes where it left off.

This file is deliberately separate from config/jobs.json, which holds the
live sync checkpoint (job["state"]) - a backfill never reads or writes the
live pipeline's resume state.
"""
import datetime
import os
import threading
import uuid

from app.constants import CONFIG_DIR
from app.core import atomic_io, config_manager
from app.core.db_adapter import get_adapter
from app.core.logger import get_logger
from app.core.sync_engine import needed_source_columns, write_row

log = get_logger("resync")

RESYNC_FILE = os.path.join(CONFIG_DIR, "resync_job.json")
MAX_RANGE_DAYS = 31
BATCH_SIZE = 500
POLL_SECONDS = 5

ACTIVE_STATUSES = ("requested", "running")


class ResyncError(Exception):
    pass


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_date(text):
    try:
        return datetime.datetime.strptime(text.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError):
        raise ResyncError("Dates must be in YYYY-MM-DD format (got %r)." % text)


def validate_range(start_text, end_text):
    start, end = parse_date(start_text), parse_date(end_text)
    if end < start:
        raise ResyncError("'To' date is before 'From' date.")
    days = (end - start).days + 1
    if days > MAX_RANGE_DAYS:
        raise ResyncError("Range is %d days - the maximum is %d days." % (days, MAX_RANGE_DAYS))
    return start, end


def load():
    return atomic_io.read_json(RESYNC_FILE)


def _save(state):
    state["updated_at"] = _now()
    atomic_io.write_json(RESYNC_FILE, state)


def request(job_id, target_index, date_column, start_text, end_text):
    """Called by the GUI. Refuses while another resync is still active."""
    current = load()
    if current and current.get("status") in ACTIVE_STATUSES:
        raise ResyncError("A resync is already %s. Cancel it first or wait for it to finish."
                          % current["status"])
    start, end = validate_range(start_text, end_text)
    job = config_manager.get_job(job_id)
    if not job:
        raise ResyncError("Job not found.")
    try:
        target = job["targets"][target_index]
    except (IndexError, TypeError):
        raise ResyncError("Target not found in this job.")
    if not date_column:
        raise ResyncError("Choose the source date column to filter on.")
    state = {
        "id": uuid.uuid4().hex[:12],
        "status": "requested",
        "job_id": job_id,
        "job_name": job.get("name", ""),
        "target_id": target["target_id"],
        "target_table": target["table"],
        "date_column": date_column,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "offset": 0,
        "processed": 0,
        "inserted": 0,
        "skipped": 0,
        "errors": 0,
        "last_error": "",
        "message": "Waiting for the service to pick this up...",
        "created_at": _now(),
    }
    _save(state)
    log.info("Resync requested: job '%s' -> '%s', %s to %s on %s",
             state["job_name"], state["target_table"], state["start"], state["end"], date_column)
    return state


def cancel():
    state = load()
    if state and state.get("status") in ACTIVE_STATUSES:
        state["status"] = "cancelled"
        state["message"] = "Cancelled by user at %s" % _now()
        _save(state)
        log.info("Resync %s cancelled by user", state.get("id"))
    return state


def _find_target(job, state):
    for t in job.get("targets", []):
        if t["target_id"] == state["target_id"] and t["table"] == state["target_table"]:
            return t
    return None


def _still_active(state_id):
    """Re-reads the file so a Cancel from the GUI is noticed mid-run."""
    cur = load()
    return bool(cur and cur.get("id") == state_id and cur.get("status") == "running")


def process(state, stop_event=None):
    """Runs (or resumes) one resync request to completion, cancellation or
    service stop. Safe to call again after a restart: it continues from the
    saved offset."""
    job = config_manager.get_job(state["job_id"])
    if not job:
        raise ResyncError("Job no longer exists.")
    target = _find_target(job, state)
    if not target:
        raise ResyncError("Target '%s' is no longer part of job '%s'." % (state["target_table"], job["name"]))

    src_profile = config_manager.source_with_password(job["source_id"])
    tgt_profile = config_manager.target_with_password(target["target_id"])
    if not src_profile or not tgt_profile:
        raise ResyncError("Source or target connection profile no longer exists.")
    src = get_adapter(src_profile["type"])
    tgt = get_adapter(tgt_profile["type"])

    start = datetime.datetime.fromisoformat(state["start"])
    end_exclusive = datetime.datetime.fromisoformat(state["end"]) + datetime.timedelta(days=1)
    columns = needed_source_columns(job, [target])

    if state["status"] != "running":
        state["status"] = "running"
        state["started_at"] = state.get("started_at") or _now()
    state["message"] = "Running..."
    _save(state)
    log.info("Resync %s: running job '%s' -> '%s' from offset %d",
             state["id"], job["name"], target["table"], state["offset"])

    while True:
        if stop_event is not None and stop_event.is_set():
            state["message"] = "Paused (service stopping) - will resume at offset %d" % state["offset"]
            _save(state)
            return
        rows = src.fetch_rows_range(
            src_profile, job["source_table"], columns, state["date_column"],
            start, end_exclusive, offset=state["offset"], limit=BATCH_SIZE,
        )
        if not rows:
            break
        if not _still_active(state["id"]):
            log.info("Resync %s: no longer active (cancelled) - stopping", state["id"])
            return
        conn = tgt.connect(tgt_profile, database=tgt_profile.get("database"))
        try:
            for row in rows:
                if stop_event is not None and stop_event.is_set():
                    break
                try:
                    state[write_row(tgt, conn, target, row)] += 1
                    conn.commit()
                except Exception as e:  # noqa: BLE001
                    try:
                        conn.rollback()
                    except Exception:  # noqa: BLE001
                        pass
                    state["errors"] += 1
                    state["last_error"] = str(e)
                    log.error("Resync %s: row write into '%s' failed: %s", state["id"], target["table"], e)
                # Cursor advances only after the row is committed (or
                # definitively failed), and is persisted immediately.
                state["offset"] += 1
                state["processed"] += 1
                state["message"] = "Running... %d rows processed" % state["processed"]
                if not _still_active(state["id"]):
                    # Cancelled from the GUI - don't overwrite that status.
                    log.info("Resync %s: cancelled at offset %d", state["id"], state["offset"])
                    return
                _save(state)
        finally:
            conn.close()
        if len(rows) < BATCH_SIZE:
            break

    if stop_event is not None and stop_event.is_set():
        state["message"] = "Paused (service stopping) - will resume at offset %d" % state["offset"]
        _save(state)
        return
    state["status"] = "completed"
    state["finished_at"] = _now()
    state["message"] = "Completed: %d processed, %d inserted, %d already present, %d errors" % (
        state["processed"], state["inserted"], state["skipped"], state["errors"])
    _save(state)
    log.info("Resync %s: %s", state["id"], state["message"])


class ResyncWorker:
    """Background thread hosted by the Windows Service."""

    def __init__(self, poll_seconds=POLL_SECONDS):
        self.poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="resync-worker")
        self._thread.start()

    def stop(self, timeout=10):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)

    @staticmethod
    def _mark(state, status, message, err):
        cur = load() or state
        if cur.get("id") == state.get("id") and cur.get("status") in ACTIVE_STATUSES:
            if status:
                cur["status"] = status
            cur["last_error"] = str(err)
            cur["message"] = message
            _save(cur)

    def _loop(self):
        log.info("Resync worker started")
        while not self._stop.is_set():
            state = load()
            if state and state.get("status") in ACTIVE_STATUSES:
                try:
                    process(state, stop_event=self._stop)
                except ResyncError as e:
                    # Configuration problem (job/target removed etc.) -
                    # retrying won't help.
                    log.error("Resync %s failed: %s", state.get("id"), e)
                    self._mark(state, "failed", "Failed: %s" % e, e)
                except Exception as e:  # noqa: BLE001
                    # Likely transient (DB down, network) - keep the job
                    # active and retry from the saved offset next poll.
                    log.error("Resync %s error, will retry: %s", state.get("id"), e)
                    self._mark(state, None, "Error, retrying shortly: %s" % e, e)
                    self._stop.wait(30)
            self._stop.wait(self.poll_seconds)
        log.info("Resync worker stopped")
