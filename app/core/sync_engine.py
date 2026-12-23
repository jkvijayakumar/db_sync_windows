"""Generic, config-driven sync engine.

A "job" reads from one source table and writes into one or more target
tables, each with its own column mapping. This module knows nothing about
postgres/mysql/mssql specifically - it only talks to whatever db_adapter it
is handed, which is what makes the whole tool dynamic.
"""
import threading

from app.core import condition as condition_module
from app.core import config_manager
from app.core.db_adapter import get_adapter
from app.core.logger import get_logger

log = get_logger("sync")


class JobError(Exception):
    pass


def _adapter_and_info(profile_id, lookup_fn):
    profile = lookup_fn(profile_id)
    if not profile:
        raise JobError("Profile %s not found" % profile_id)
    return get_adapter(profile["type"]), profile


def prepare_job(job):
    """One-time (per start) setup: create target tables that are missing and
    flagged create_if_missing. Safe to call repeatedly (CREATE TABLE IF NOT
    EXISTS everywhere)."""
    for target in job["targets"]:
        if not target.get("create_if_missing"):
            continue
        adapter, info = _adapter_and_info(target["target_id"], config_manager.target_with_password)
        cols = [(m["target_column"], m["target_type"]) for m in target["mapping"]]
        try:
            if adapter.table_exists(info, target["table"]):
                log.info("Job '%s': target table '%s' already exists", job["name"], target["table"])
                continue
            adapter.create_table(info, target["table"], cols, pk_col=target.get("pk_column") or None)
            log.info("Job '%s': ensured target table '%s' exists", job["name"], target["table"])
        except Exception as e:  # noqa: BLE001
            log.error("Job '%s': failed to ensure target table '%s': %s", job["name"], target["table"], e)


def needed_source_columns(job, targets=None):
    """Every source column the given targets' mappings (plus the job's
    watermark) read from."""
    cols = set()
    for target in (targets if targets is not None else job["targets"]):
        for m in target["mapping"]:
            if m.get("source_column"):
                cols.add(m["source_column"])
            cond = m.get("condition")
            if cond:
                cols.add(cond["compare_column"])
                for branch_key in ("then", "else"):
                    branch = cond.get(branch_key) or {}
                    if branch.get("kind") == "source_column" and branch.get("value"):
                        cols.add(branch["value"])
    if job.get("watermark_column"):
        cols.add(job["watermark_column"])
    return list(cols)


def map_row(mapping, row):
    """Applies a target's field mapping (direct copies + rules) to one
    source row. Returns (mapped_dict, None) or (None, error_message)."""
    mapped = {}
    for m in mapping:
        if m.get("condition"):
            try:
                mapped[m["target_column"]] = condition_module.evaluate(m["condition"], row)
            except condition_module.ConditionError as e:
                return None, "condition for '%s' failed on a row: %s" % (m["target_column"], e)
        else:
            mapped[m["target_column"]] = row.get(m["source_column"])
    return mapped, None


def write_row(adapter, conn, target, row):
    """Maps one source row and writes it to the target using the SAME
    duplicate handling as live sync (pk upsert, or dedupe-by-natural-key).
    Returns "inserted" or "skipped"; raises on failure. Shared by the live
    sync loop and the resync worker so there is exactly one dedupe path."""
    mapped, err = map_row(target["mapping"], row)
    if err:
        raise JobError(err)
    inserted = adapter.upsert_row(
        conn, target["table"], mapped,
        pk_col=target.get("pk_column") or None,
        key_columns=target.get("dedupe_columns") or None,
    )
    return "inserted" if inserted else "skipped"


# Rows are written and committed in chunks of this size, and the checkpoint
# is saved after each chunk, so a long first pass (e.g. after a fresh
# install with no checkpoint) resumes where it stopped instead of starting
# over. A job can override it with "commit_every" in jobs.json.
COMMIT_EVERY = 2000


def chunk_rows(rows, watermark_col, size):
    """Splits rows (already ordered by watermark_col) into chunks of about
    `size`. A chunk never ends inside a run of equal watermark values:
    the checkpoint saved after a chunk is "everything <= this value is
    done", and the next fetch asks for "> value", so splitting such a run
    would skip the rest of it after a restart."""
    size = max(1, int(size or COMMIT_EVERY))
    i, n = 0, len(rows)
    while i < n:
        j = min(i + size, n)
        if watermark_col:
            last = rows[j - 1].get(watermark_col)
            while j < n and last is not None and rows[j].get(watermark_col) == last:
                j += 1
        yield rows[i:j]
        i = j


def run_job_once(job):
    """Runs exactly one sync cycle for a job. Returns a summary dict.

    Every target is written chunk by chunk (chunk_rows); after a chunk is
    committed to ALL targets the checkpoint advances to that chunk's highest
    watermark value. If a target can't be reached or a commit fails, the
    cycle stops and the checkpoint stays at the last fully committed chunk,
    so no target ever misses rows. (Single row failures are logged and
    skipped, as before - the Resync tab can re-send a date range.)"""
    src_adapter, src_info = _adapter_and_info(job["source_id"], config_manager.source_with_password)

    watermark_col = job.get("watermark_column") or None
    state = job.setdefault("state", {})
    since_value = state.get("last_value") if watermark_col else None
    source_columns = needed_source_columns(job)

    summary = {"fetched": 0, "targets": {}, "errors": []}

    try:
        rows = src_adapter.fetch_rows(
            src_info, job["source_table"], source_columns,
            watermark_col=watermark_col, since_value=since_value,
            limit=job.get("batch_limit") or None,
        )
    except Exception as e:  # noqa: BLE001
        msg = "source fetch failed: %s" % e
        summary["errors"].append(msg)
        log.error("Job '%s': %s", job["name"], msg)
        return summary

    summary["fetched"] = len(rows)
    if not rows:
        log.info("Job '%s': no new rows", job["name"])
        return summary

    # Connect every target up front: if one is unreachable, write nothing
    # and keep the checkpoint, rather than advancing past rows it never got.
    conns = []
    try:
        for target in job["targets"]:
            try:
                adapter, info = _adapter_and_info(target["target_id"], config_manager.target_with_password)
                conn = adapter.connect(info, database=info.get("database"))
            except Exception as e:  # noqa: BLE001
                msg = "target '%s' connect failed: %s" % (target["table"], e)
                summary["errors"].append(msg)
                log.error("Job '%s': %s - nothing written this cycle, will retry", job["name"], msg)
                return summary
            conns.append((target, adapter, conn))
            summary["targets"][target["table"]] = {"inserted": 0, "skipped": 0, "errors": 0}

        first_errors = {}
        done = 0
        chunk_size = job.get("commit_every") or COMMIT_EVERY
        for chunk in chunk_rows(rows, watermark_col, chunk_size):
            try:
                for target, adapter, conn in conns:
                    t_result = summary["targets"][target["table"]]
                    for row in chunk:
                        try:
                            t_result[write_row(adapter, conn, target, row)] += 1
                        except Exception as e:  # noqa: BLE001
                            t_result["errors"] += 1
                            msg = "row write into '%s' failed: %s" % (target["table"], e)
                            summary["errors"].append(msg)
                            first_errors.setdefault(target["table"], msg)
                    conn.commit()
            except Exception as e:  # noqa: BLE001
                msg = "commit failed after %d of %d row(s): %s" % (done, len(rows), e)
                summary["errors"].append(msg)
                log.error("Job '%s': %s - checkpoint kept at the last saved chunk, will retry",
                          job["name"], msg)
                break
            done += len(chunk)
            if watermark_col:
                values = [r[watermark_col] for r in chunk if r.get(watermark_col) is not None]
                if values:
                    state["last_value"] = max(values)
                    config_manager.update_job_state(job["id"], state)
            if len(rows) > chunk_size:
                log.info("Job '%s': %d / %d row(s) done%s", job["name"], done, len(rows),
                         " (checkpoint saved)" if watermark_col else "")
    finally:
        for _, _, conn in conns:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    for table, t_result in summary["targets"].items():
        log.info(
            "Job '%s' -> target '%s': inserted=%d skipped=%d errors=%d",
            job["name"], table, t_result["inserted"], t_result["skipped"], t_result["errors"],
        )
        if table in first_errors:
            # Log the actual reason (first one per cycle) so the Failed Log
            # tab shows WHY rows failed, not just a count.
            log.error("Job '%s': %d row(s) failed, first error: %s", job["name"], t_result["errors"],
                      first_errors[table])

    return summary


def _targets_signature(job):
    return [(t.get("target_id"), t.get("table"), bool(t.get("create_if_missing")))
            for t in job.get("targets", [])]


class JobRunner:
    """Runs one job on its own interval in a background thread."""

    def __init__(self, job, on_cycle=None):
        self.job_id = job["id"]
        self.on_cycle = on_cycle
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="job-%s" % self.job_id)
        self._thread.start()

    def stop(self, timeout=5):
        self._stop.set()
        if self._thread and timeout:
            self._thread.join(timeout=timeout)

    def is_alive(self):
        return bool(self._thread and self._thread.is_alive())

    def _loop(self):
        job = config_manager.get_job(self.job_id)
        if not job:
            log.error("Job %s disappeared before start", self.job_id)
            return
        log.info("Job '%s' starting (interval=%ss)", job["name"], job.get("interval_seconds", 5))
        try:
            prepare_job(job)
        except Exception as e:  # noqa: BLE001
            log.error("Job '%s' prepare failed: %s", job["name"], e)

        prepared_targets = _targets_signature(job)
        while not self._stop.is_set():
            fresh = config_manager.get_job(self.job_id)
            if fresh is None:
                log.info("Job '%s' was deleted", job["name"])
                break
            job = fresh
            if not job.get("enabled", True):
                log.info("Job '%s' was disabled", job["name"])
                break
            if _targets_signature(job) != prepared_targets:
                # A target was added/changed in the Manager: create any new
                # target table now, as on start.
                prepared_targets = _targets_signature(job)
                try:
                    prepare_job(job)
                except Exception as e:  # noqa: BLE001
                    log.error("Job '%s' prepare failed: %s", job["name"], e)
            try:
                run_job_once(job)
            except Exception as e:  # noqa: BLE001
                log.error("Job '%s' cycle failed: %s", job["name"], e)
            if self.on_cycle:
                try:
                    self.on_cycle(job)
                except Exception:  # noqa: BLE001
                    pass
            self._stop.wait(job.get("interval_seconds", 5))
        log.info("Job '%s' stopped", job["name"])


class SyncManager:
    """Owns a JobRunner per enabled job. Used by the Windows Service (all
    enabled jobs) and can be used ad-hoc by the GUI to preview a single job."""

    def __init__(self):
        self._runners = {}

    def start_all(self):
        jobs = [j for j in config_manager.list_jobs() if j.get("enabled", True)]
        log.info("Starting %d enabled job(s)", len(jobs))
        for job in jobs:
            self.start_job(job["id"])

    def start_job(self, job_id):
        if job_id in self._runners:
            return
        job = config_manager.get_job(job_id)
        if not job:
            return
        runner = JobRunner(job)
        self._runners[job_id] = runner
        runner.start()

    def stop_job(self, job_id, timeout=5):
        runner = self._runners.pop(job_id, None)
        if runner:
            runner.stop(timeout=timeout)

    def reconcile(self):
        """Brings the running jobs in line with config/jobs.json: starts jobs
        that were added or enabled in the Manager, and forgets jobs that were
        deleted or disabled (their runner stops by itself after the current
        cycle). Called by the service every few seconds, so changes take
        effect without restarting the service."""
        jobs = config_manager.list_jobs()
        wanted = {j["id"]: j for j in jobs if j.get("enabled", True)}
        for job_id in list(self._runners):
            runner = self._runners[job_id]
            if job_id not in wanted:
                self.stop_job(job_id, timeout=0)  # don't block the service loop
            elif not runner.is_alive():
                self._runners.pop(job_id, None)  # ended (e.g. disabled, then re-enabled) -> restart below
        for job_id, job in wanted.items():
            if job_id not in self._runners:
                log.info("Job '%s' added or enabled - starting it", job.get("name", job_id))
                self.start_job(job_id)

    def stop_all(self):
        for job_id in list(self._runners.keys()):
            self.stop_job(job_id)
