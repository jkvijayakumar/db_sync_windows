"""Resync tab - request a bounded date-range backfill for one job target.

The GUI only writes a request (config/resync_job.json); the Windows Service
does the work in the background (see app/core/resync.py), so it keeps going
with this window closed and resumes after a service restart.
"""
import datetime
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from app.core import config_manager, resync, service_ctl
from app.core.db_adapter import get_adapter

POLL_MS = 2000


class ResyncTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=10)
        self._jobs = []

        ttk.Label(
            self,
            text="Re-copies source rows from a date range (max %d days) to one target. Rows that "
                 "already exist at the target are skipped using the job's normal duplicate check, "
                 "so it is always safe to re-run over already-synced dates. Runs inside the "
                 "Windows Service - it continues if this window is closed and resumes after a "
                 "service restart." % resync.MAX_RANGE_DAYS,
            wraplength=760, justify="left",
        ).pack(anchor="w", pady=(0, 8))

        form = ttk.LabelFrame(self, text="New resync", padding=8)
        form.pack(fill="x")

        self.var_job = tk.StringVar()
        self.var_target = tk.StringVar()
        self.var_date_col = tk.StringVar()
        today = datetime.date.today()
        self.var_from = tk.StringVar(value=(today - datetime.timedelta(days=1)).isoformat())
        self.var_to = tk.StringVar(value=today.isoformat())

        ttk.Label(form, text="Job").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.job_combo = ttk.Combobox(form, textvariable=self.var_job, state="readonly", width=40)
        self.job_combo.grid(row=0, column=1, sticky="w", padx=4, pady=3)
        self.job_combo.bind("<<ComboboxSelected>>", lambda e: self._on_job_change())

        ttk.Label(form, text="Target").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        self.target_combo = ttk.Combobox(form, textvariable=self.var_target, state="readonly", width=40)
        self.target_combo.grid(row=1, column=1, sticky="w", padx=4, pady=3)

        ttk.Label(form, text="Source date column").grid(row=2, column=0, sticky="w", padx=4, pady=3)
        date_row = ttk.Frame(form)
        date_row.grid(row=2, column=1, sticky="w", padx=4, pady=3)
        self.date_combo = ttk.Combobox(date_row, textvariable=self.var_date_col, width=28)
        self.date_combo.pack(side="left")
        self.date_hint = ttk.Label(date_row, text="", foreground="#666")
        self.date_hint.pack(side="left", padx=6)

        ttk.Label(form, text="From (YYYY-MM-DD)").grid(row=3, column=0, sticky="w", padx=4, pady=3)
        ttk.Entry(form, textvariable=self.var_from, width=14).grid(row=3, column=1, sticky="w", padx=4, pady=3)
        ttk.Label(form, text="To (YYYY-MM-DD, inclusive)").grid(row=4, column=0, sticky="w", padx=4, pady=3)
        ttk.Entry(form, textvariable=self.var_to, width=14).grid(row=4, column=1, sticky="w", padx=4, pady=3)

        btns = ttk.Frame(form)
        btns.grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Button(btns, text="Start Resync", command=self._start).pack(side="left", padx=2)
        ttk.Button(btns, text="Cancel Running Resync", command=self._cancel).pack(side="left", padx=2)

        status = ttk.LabelFrame(self, text="Current / last resync", padding=8)
        status.pack(fill="both", expand=True, pady=(10, 0))
        self.status_text = tk.Text(status, height=12, wrap="word", font=("Consolas", 9))
        self.status_text.pack(fill="both", expand=True)

        self.refresh()
        self._poll()

    # ------------------------------------------------------------ jobs --
    def refresh(self):
        self._jobs = config_manager.list_jobs()
        labels = [j.get("name") or j["id"] for j in self._jobs]
        self.job_combo.configure(values=labels)
        if labels and self.job_combo.current() < 0:
            self.job_combo.current(0)
        self._on_job_change()

    def _selected_job(self):
        idx = self.job_combo.current()
        return self._jobs[idx] if 0 <= idx < len(self._jobs) else None

    def _on_job_change(self):
        job = self._selected_job()
        targets = job.get("targets", []) if job else []
        names = {t["id"]: t.get("name") or t.get("host", "") for t in config_manager.list_targets()}
        self.target_combo.configure(values=[
            "%s  (%s)" % (t["table"], names.get(t["target_id"], "?")) for t in targets
        ])
        if targets:
            self.target_combo.current(0)
        else:
            self.var_target.set("")
        if job:
            self.var_date_col.set(job.get("watermark_column") or "")
            self._load_source_columns(job)

    def _load_source_columns(self, job):
        self.date_hint.configure(text="loading columns...")

        def work():
            try:
                src = config_manager.source_with_password(job["source_id"])
                cols = get_adapter(src["type"]).get_columns(src, job["source_table"])
                names = [c[0] for c in cols]
                dateish = [c[0] for c in cols if any(k in str(c[1]).lower() for k in ("date", "time"))]
                result = (dateish + [n for n in names if n not in dateish], "")
            except Exception as e:  # noqa: BLE001
                result = ([], "could not load columns: %s" % e)
            self.after(0, lambda: self._apply_columns(job, *result))

        threading.Thread(target=work, daemon=True).start()

    def _apply_columns(self, job, names, err):
        if self._selected_job() is not job:
            return
        self.date_combo.configure(values=names)
        if not self.var_date_col.get() and names:
            self.var_date_col.set(names[0])
        self.date_hint.configure(text=err or "date/time columns listed first")

    # --------------------------------------------------------- actions --
    def _start(self):
        job = self._selected_job()
        if not job:
            messagebox.showwarning("Resync", "Create a job first (Jobs / Mapping tab).", parent=self)
            return
        try:
            state = resync.request(
                job["id"], self.target_combo.current(), self.var_date_col.get().strip(),
                self.var_from.get(), self.var_to.get(),
            )
        except resync.ResyncError as e:
            messagebox.showerror("Resync", str(e), parent=self)
            return
        msg = "Resync requested for %s to %s." % (state["start"], state["end"])
        if service_ctl.query_status() != "running":
            msg += ("\n\nThe DB Sync Service is not running - the resync will start as soon "
                    "as the service is started.")
        messagebox.showinfo("Resync", msg, parent=self)
        self._show_status()

    def _cancel(self):
        state = resync.load()
        if not state or state.get("status") not in resync.ACTIVE_STATUSES:
            messagebox.showinfo("Resync", "No resync is currently running.", parent=self)
            return
        if messagebox.askyesno("Resync", "Cancel the running resync? Rows already copied stay copied.",
                               parent=self):
            resync.cancel()
            self._show_status()

    # ---------------------------------------------------------- status --
    def _poll(self):
        try:
            self._show_status()
        finally:
            self.after(POLL_MS, self._poll)

    def _show_status(self):
        state = resync.load()
        if not state:
            text = "No resync has been requested yet."
        else:
            text = (
                "Status:     {status}\n"
                "Job:        {job_name}\n"
                "Target:     {target_table}\n"
                "Range:      {start} to {end}  (on {date_column})\n"
                "Processed:  {processed}   inserted: {inserted}   already present: {skipped}   "
                "errors: {errors}\n"
                "Message:    {message}\n"
                "Last error: {last_error}\n"
                "Requested:  {created_at}    Updated: {updated_at}"
            ).format(**{k: state.get(k, "") for k in (
                "status", "job_name", "target_table", "start", "end", "date_column", "processed",
                "inserted", "skipped", "errors", "message", "last_error", "created_at", "updated_at")})
        if self.status_text.get("1.0", "end-1c") != text and not self.status_text.tag_ranges("sel"):
            self.status_text.delete("1.0", "end")
            self.status_text.insert("1.0", text)
