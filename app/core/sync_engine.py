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


def run_job_once(job):
    """Runs exactly one sync cycle for a job. Returns a summary dict."""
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

    for target in job["targets"]:
        t_result = {"inserted": 0, "skipped": 0, "errors": 0}
        try:
            adapter, info = _adapter_and_info(target["target_id"], config_manager.target_with_password)
        except JobError as e:
            summary["errors"].append(str(e))
            continue

        try:
            conn = adapter.connect(info, database=info.get("database"))
        except Exception as e:  # noqa: BLE001
            msg = "target '%s' connect failed: %s" % (target["table"], e)
            summary["errors"].append(msg)
            log.error("Job '%s': %s", job["name"], msg)
            continue

        first_error = None
        try:
            for row in rows:
                try:
                    t_result[write_row(adapter, conn, target, row)] += 1
                except Exception as e:  # noqa: BLE001
                    t_result["errors"] += 1
                    msg = "row write into '%s' failed: %s" % (target["table"], e)
                    summary["errors"].append(msg)
                    first_error = first_error or msg
            conn.commit()
        finally:
            conn.close()

        summary["targets"][target["table"]] = t_result
        log.info(
            "Job '%s' -> target '%s': inserted=%d skipped=%d errors=%d",
            job["name"], target["table"], t_result["inserted"], t_result["skipped"], t_result["errors"],
        )
        if first_error:
            # Log the actual reason (first one per cycle) so the Failed Log
            # tab shows WHY rows failed, not just a count.
            log.error("Job '%s': %d row(s) failed, first error: %s", job["name"], t_result["errors"], first_error)

    if watermark_col:
        values = [r[watermark_col] for r in rows if r.get(watermark_col) is not None]
        if values:
            state["last_value"] = max(values)
            config_manager.update_job_state(job["id"], state)

    return summary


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
        if self._thread:
            self._thread.join(timeout=timeout)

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

        while not self._stop.is_set():
            job = config_manager.get_job(self.job_id) or job
            if not job.get("enabled", True):
                break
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

    def stop_job(self, job_id):
        runner = self._runners.pop(job_id, None)
        if runner:
            runner.stop()

    def stop_all(self):
        for job_id in list(self._runners.keys()):
            self.stop_job(job_id)
