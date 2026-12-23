"""Jobs tab: each job = one source table -> one or more mapped targets.
This is where source and target connections come together."""
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from app.constants import DB_TYPE_LABELS
from app.core import config_manager
from app.core.db_adapter import get_adapter
from app.core.sync_engine import run_job_once
from app.gui.mapping_dialog import TargetAssignmentDialog


class JobsTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=10)
        ttk.Label(self, text="Sync jobs", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(
            self,
            text="A job reads one table from a source and writes it into one or more "
                 "mapped targets, on a repeating interval.",
        ).pack(anchor="w", pady=(0, 8))

        cols = ("name", "source", "table", "targets", "interval", "enabled")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=10)
        widths = (140, 140, 120, 220, 70, 70)
        for c, w in zip(cols, widths):
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, pady=(0, 8))
        self.tree.bind("<Double-1>", lambda e: self._edit())

        btns = ttk.Frame(self)
        btns.pack(fill="x")
        ttk.Button(btns, text="Add Job", command=self._add).pack(side="left", padx=2)
        ttk.Button(btns, text="Edit", command=self._edit).pack(side="left", padx=2)
        ttk.Button(btns, text="Enable/Disable", command=self._toggle_enabled).pack(side="left", padx=2)
        ttk.Button(btns, text="Run Once Now", command=self._run_once).pack(side="left", padx=2)
        ttk.Button(btns, text="Delete", command=self._delete).pack(side="left", padx=2)
        ttk.Button(btns, text="Refresh", command=self.refresh).pack(side="left", padx=2)

        self.status = ttk.Label(self, text="", wraplength=650, justify="left")
        self.status.pack(anchor="w", pady=(6, 0))

        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        sources = {s["id"]: s for s in config_manager.list_sources()}
        targets = {t["id"]: t for t in config_manager.list_targets()}
        for j in config_manager.list_jobs():
            src = sources.get(j.get("source_id"))
            target_names = ", ".join(
                (targets.get(t["target_id"], {}).get("name", "?") + ":" + t["table"])
                for t in j.get("targets", [])
            )
            self.tree.insert("", "end", iid=j["id"], values=(
                j["name"], src["name"] if src else "?", j.get("source_table", ""),
                target_names, j.get("interval_seconds", 5),
                "Yes" if j.get("enabled", True) else "No",
            ))

    def _selected_id(self):
        sel = self.tree.selection()
        return sel[0] if sel else None

    def _add(self):
        dlg = JobEditorDialog(self)
        if dlg.result:
            config_manager.upsert_job(dlg.result)
            self.refresh()

    def _edit(self):
        jid = self._selected_id()
        if not jid:
            return
        job = config_manager.get_job(jid)
        dlg = JobEditorDialog(self, job=job)
        if dlg.result:
            config_manager.upsert_job(dlg.result)
            self.refresh()

    def _toggle_enabled(self):
        jid = self._selected_id()
        if not jid:
            return
        job = config_manager.get_job(jid)
        config_manager.set_job_enabled(jid, not job.get("enabled", True))
        self.refresh()

    def _delete(self):
        jid = self._selected_id()
        if not jid:
            return
        if messagebox.askyesno("Delete job", "Delete this sync job?"):
            config_manager.delete_job(jid)
            self.refresh()

    def _run_once(self):
        jid = self._selected_id()
        if not jid:
            return
        job = config_manager.get_job(jid)
        self.status.configure(text="Running '%s' once..." % job["name"], foreground="#c80")

        def work():
            try:
                summary = run_job_once(job)
                lines = ["Fetched %d row(s)." % summary["fetched"]]
                for table, r in summary["targets"].items():
                    lines.append("  -> %s: inserted=%d skipped=%d errors=%d" % (
                        table, r["inserted"], r["skipped"], r["errors"]))
                if summary["errors"]:
                    lines.append("Errors: " + "; ".join(summary["errors"]))
                text = "\n".join(lines)
                color = "#c33" if summary["errors"] else "#1a5"
            except Exception as e:  # noqa: BLE001
                text = "Run failed: %s" % e
                color = "#c33"
            self.after(0, lambda: self.status.configure(text=text, foreground=color))
            self.after(0, self.refresh)

        threading.Thread(target=work, daemon=True).start()


class JobEditorDialog(tk.Toplevel):
    def __init__(self, parent, job=None):
        super().__init__(parent)
        self.title("Edit Job" if job else "Add Job")
        self.geometry("760x600")
        self.transient(parent)
        self.result = None
        self._job = dict(job) if job else {"targets": [], "enabled": True, "state": {}}
        self._source_columns_cache = None

        sources = config_manager.list_sources()
        self._sources_by_label = {}
        labels = []
        for s in sources:
            label = "%s (%s)" % (s["name"], DB_TYPE_LABELS.get(s["type"], s["type"]))
            labels.append(label)
            self._sources_by_label[label] = s

        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")

        ttk.Label(top, text="Job name").grid(row=0, column=0, sticky="w")
        self.var_name = tk.StringVar(value=self._job.get("name", ""))
        ttk.Entry(top, textvariable=self.var_name, width=35).grid(row=0, column=1, sticky="w", padx=6)

        ttk.Label(top, text="Source connection").grid(row=1, column=0, sticky="w")
        self.var_source_label = tk.StringVar()
        self.source_combo = ttk.Combobox(top, textvariable=self.var_source_label, values=labels, state="readonly", width=32)
        self.source_combo.grid(row=1, column=1, sticky="w", padx=6)
        self.source_combo.bind("<<ComboboxSelected>>", lambda e: self._reset_table_choice())

        ttk.Label(top, text="Source table").grid(row=2, column=0, sticky="w")
        self.var_table = tk.StringVar(value=self._job.get("source_table", ""))
        self.table_combo = ttk.Combobox(top, textvariable=self.var_table, width=32)
        self.table_combo.grid(row=2, column=1, sticky="w", padx=6)
        ttk.Button(top, text="Load Tables", command=self._load_tables).grid(row=2, column=2, padx=4)

        ttk.Label(top, text="Watermark column (optional)").grid(row=3, column=0, sticky="w")
        self.var_watermark = tk.StringVar(value=self._job.get("watermark_column") or "")
        self.watermark_combo = ttk.Combobox(top, textvariable=self.var_watermark, width=32)
        self.watermark_combo.grid(row=3, column=1, sticky="w", padx=6)
        ttk.Button(top, text="Load Columns", command=self._load_source_columns).grid(row=3, column=2, padx=4)
        ttk.Label(top, text="e.g. an updated_at/id column used to fetch only new rows each cycle. "
                            "Leave blank to re-scan the whole table and rely on target-side dedupe.",
                  wraplength=560, foreground="#666").grid(row=4, column=1, columnspan=2, sticky="w")

        ttk.Label(top, text="Interval (seconds)").grid(row=5, column=0, sticky="w")
        self.var_interval = tk.IntVar(value=self._job.get("interval_seconds", 5))
        ttk.Spinbox(top, from_=1, to=86400, textvariable=self.var_interval, width=10).grid(row=5, column=1, sticky="w", padx=6)

        self.var_enabled = tk.BooleanVar(value=self._job.get("enabled", True))
        ttk.Checkbutton(top, text="Enabled", variable=self.var_enabled).grid(row=6, column=1, sticky="w")

        if job:
            src = next((s for s in sources if s["id"] == job.get("source_id")), None)
            if src:
                self.var_source_label.set("%s (%s)" % (src["name"], DB_TYPE_LABELS.get(src["type"], src["type"])))

        mid = ttk.Frame(self, padding=10)
        mid.pack(fill="both", expand=True)
        ttk.Label(mid, text="Targets", font=("Segoe UI", 10, "bold")).pack(anchor="w")

        self.targets_tree = ttk.Treeview(mid, columns=("target", "table", "pk"), show="headings", height=8)
        for c, w in zip(("target", "table", "pk"), (200, 200, 150)):
            self.targets_tree.heading(c, text=c.capitalize())
            self.targets_tree.column(c, width=w)
        self.targets_tree.pack(fill="both", expand=True, pady=4)

        tbtns = ttk.Frame(mid)
        tbtns.pack(fill="x")
        ttk.Button(tbtns, text="Add Target", command=self._add_target).pack(side="left", padx=2)
        ttk.Button(tbtns, text="Edit Target", command=self._edit_target).pack(side="left", padx=2)
        ttk.Button(tbtns, text="Remove Target", command=self._remove_target).pack(side="left", padx=2)

        bottom = ttk.Frame(self, padding=10)
        bottom.pack(fill="x")
        ttk.Button(bottom, text="Test Source Connection", command=self._test_source).pack(side="left", padx=2)
        ttk.Button(bottom, text="Preview Data", command=self._preview).pack(side="left", padx=2)
        ttk.Button(bottom, text="Cancel", command=self.destroy).pack(side="right", padx=4)
        ttk.Button(bottom, text="Save Job", command=self._save).pack(side="right", padx=4)

        self._refresh_targets_tree()
        self.grab_set()
        self.wait_window()

    # ------------------------------------------------------------ helpers --
    def _selected_source(self):
        return self._sources_by_label.get(self.var_source_label.get())

    def _reset_table_choice(self):
        self.table_combo.configure(values=[])
        self.watermark_combo.configure(values=[])

    def _load_tables(self):
        src = self._selected_source()
        if not src:
            messagebox.showerror("No source selected", "Choose a source connection first.", parent=self)
            return

        def work():
            try:
                info = config_manager.source_with_password(src["id"])
                adapter = get_adapter(src["type"])
                tables = adapter.list_tables(info)
                self.after(0, lambda: self.table_combo.configure(values=tables))
            except Exception as e:  # noqa: BLE001
                self.after(0, lambda e=e: messagebox.showerror("Error listing tables", str(e), parent=self))

        threading.Thread(target=work, daemon=True).start()

    def _get_source_columns(self, callback):
        src = self._selected_source()
        table = self.var_table.get().strip()
        if not src or not table:
            messagebox.showerror("Missing info", "Choose a source connection and table first.", parent=self)
            return

        def work():
            try:
                info = config_manager.source_with_password(src["id"])
                adapter = get_adapter(src["type"])
                cols = adapter.get_columns(info, table)
                self._source_columns_cache = cols
                self.after(0, lambda: callback(cols))
            except Exception as e:  # noqa: BLE001
                self.after(0, lambda e=e: messagebox.showerror("Error reading columns", str(e), parent=self))

        threading.Thread(target=work, daemon=True).start()

    def _load_source_columns(self):
        self._get_source_columns(lambda cols: self.watermark_combo.configure(values=[c[0] for c in cols]))

    def _test_source(self):
        src = self._selected_source()
        if not src:
            messagebox.showerror("No source selected", "Choose a source connection first.", parent=self)
            return
        info = config_manager.source_with_password(src["id"])
        adapter = get_adapter(src["type"])
        ok, msg = adapter.test_connection(info)
        (messagebox.showinfo if ok else messagebox.showerror)("Test Connection", msg, parent=self)

    def _preview(self):
        src = self._selected_source()
        table = self.var_table.get().strip()
        if not src or not table:
            messagebox.showerror("Missing info", "Choose a source connection and table first.", parent=self)
            return

        def work():
            try:
                info = config_manager.source_with_password(src["id"])
                adapter = get_adapter(src["type"])
                cols = adapter.get_columns(info, table)
                col_names = [c[0] for c in cols]
                rows = adapter.fetch_rows(info, table, col_names, limit=5)
                text = "\n".join(str(r) for r in rows) or "(no rows)"
                self.after(0, lambda: messagebox.showinfo("Preview (first 5 rows)", text, parent=self))
            except Exception as e:  # noqa: BLE001
                self.after(0, lambda e=e: messagebox.showerror("Preview failed", str(e), parent=self))

        threading.Thread(target=work, daemon=True).start()

    def _refresh_targets_tree(self):
        self.targets_tree.delete(*self.targets_tree.get_children())
        targets = {t["id"]: t for t in config_manager.list_targets()}
        for i, t in enumerate(self._job.get("targets", [])):
            tprofile = targets.get(t["target_id"], {})
            self.targets_tree.insert("", "end", iid=str(i), values=(
                tprofile.get("name", "?"), t["table"], t.get("pk_column") or "(natural key)",
            ))

    def _ensure_source_columns_then(self, fn):
        if self._source_columns_cache:
            fn(self._source_columns_cache)
        else:
            self._get_source_columns(fn)

    def _add_target(self):
        def open_dialog(cols):
            dlg = TargetAssignmentDialog(self, source_columns=cols)
            if dlg.result:
                self._job.setdefault("targets", []).append(dlg.result)
                self._refresh_targets_tree()

        self._ensure_source_columns_then(open_dialog)

    def _edit_target(self):
        sel = self.targets_tree.selection()
        if not sel:
            return
        idx = int(sel[0])

        def open_dialog(cols):
            existing = self._job["targets"][idx]
            dlg = TargetAssignmentDialog(self, source_columns=cols, existing=existing)
            if dlg.result:
                self._job["targets"][idx] = dlg.result
                self._refresh_targets_tree()

        self._ensure_source_columns_then(open_dialog)

    def _remove_target(self):
        sel = self.targets_tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        del self._job["targets"][idx]
        self._refresh_targets_tree()

    def _save(self):
        name = self.var_name.get().strip()
        src = self._selected_source()
        table = self.var_table.get().strip()
        if not name or not src or not table:
            messagebox.showerror("Missing info", "Job name, source connection and source table are required.", parent=self)
            return
        if not self._job.get("targets"):
            messagebox.showerror("No targets", "Add at least one target.", parent=self)
            return
        self._job["name"] = name
        self._job["source_id"] = src["id"]
        self._job["source_table"] = table
        self._job["watermark_column"] = self.var_watermark.get().strip() or None
        self._job["interval_seconds"] = int(self.var_interval.get())
        self._job["enabled"] = self.var_enabled.get()
        self._job.setdefault("state", {})
        self.result = self._job
        self.destroy()
