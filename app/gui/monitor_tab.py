import os
import subprocess
import tkinter as tk
from tkinter import ttk

from app.constants import LOG_DIR, LOG_FILE
from app.core import service_ctl
from app.core.log_tail import LogTailer

STATUS_LABELS = {
    "running": ("Running", "#1a5"),
    "stopped": ("Stopped", "#c80"),
    "not_installed": ("Not installed", "#888"),
    "unknown": ("Unknown", "#888"),
}


class MonitorTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=10)

        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Service status:").pack(side="left")
        self.status_label = ttk.Label(top, text="Checking...", font=("Segoe UI", 10, "bold"))
        self.status_label.pack(side="left", padx=(4, 16))
        ttk.Button(top, text="Start", command=lambda: self._svc_action(service_ctl.start_service)).pack(side="left", padx=2)
        ttk.Button(top, text="Stop", command=lambda: self._svc_action(service_ctl.stop_service)).pack(side="left", padx=2)
        ttk.Button(top, text="Restart", command=lambda: self._svc_action(service_ctl.restart_service)).pack(side="left", padx=2)
        ttk.Button(top, text="Refresh", command=self._refresh_status).pack(side="left", padx=2)
        ttk.Button(top, text="Open Logs Folder", command=self._open_logs_folder).pack(side="right", padx=2)

        filter_row = ttk.Frame(self)
        filter_row.pack(fill="x", pady=(8, 4))
        ttk.Label(filter_row, text="Filter:").pack(side="left")
        self.var_filter = tk.StringVar(value="ALL")
        ttk.Combobox(
            filter_row, textvariable=self.var_filter, state="readonly", width=12,
            values=["ALL", "INFO", "WARNING", "ERROR"],
        ).pack(side="left", padx=4)
        self.var_autoscroll = tk.BooleanVar(value=True)
        ttk.Checkbutton(filter_row, text="Auto-scroll", variable=self.var_autoscroll).pack(side="left", padx=10)
        ttk.Button(filter_row, text="Clear View", command=self._clear_view).pack(side="left", padx=4)

        text_frame = ttk.Frame(self)
        text_frame.pack(fill="both", expand=True)
        # Not state="disabled": that also blocks selecting/copying (Ctrl+C).
        self.text = tk.Text(text_frame, wrap="none", bg="#0b0f14", fg="#d6e0ea",
                             insertbackground="#d6e0ea", font=("Consolas", 9))
        vsb = ttk.Scrollbar(text_frame, orient="vertical", command=self.text.yview)
        hsb = ttk.Scrollbar(text_frame, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="we")
        text_frame.rowconfigure(0, weight=1)
        text_frame.columnconfigure(0, weight=1)

        self.text.tag_configure("ERROR", foreground="#ff6b6b")
        self.text.tag_configure("WARNING", foreground="#ffd166")
        self.text.tag_configure("INFO", foreground="#8ecae6")

        self.tailer = LogTailer(LOG_FILE)
        self.tailer.start()
        self._pump()
        self._refresh_status()

    def _tag_for_line(self, line):
        if "[ERROR]" in line:
            return "ERROR"
        if "[WARNING]" in line:
            return "WARNING"
        return "INFO"

    def _pump(self):
        lines = self.tailer.drain()
        if lines:
            wanted = self.var_filter.get()
            for line in lines:
                tag = self._tag_for_line(line)
                if wanted != "ALL" and tag != wanted:
                    continue
                self.text.insert("end", line + "\n", tag)
            if self.var_autoscroll.get():
                self.text.see("end")
        self.after(400, self._pump)

    def _clear_view(self):
        self.text.delete("1.0", "end")

    def _open_logs_folder(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        subprocess.Popen(["explorer", LOG_DIR])

    def _refresh_status(self):
        status = service_ctl.query_status()
        text, color = STATUS_LABELS.get(status, ("Unknown", "#888"))
        self.status_label.configure(text=text, foreground=color)

    def _svc_action(self, fn):
        if not service_ctl.is_admin():
            from tkinter import messagebox
            messagebox.showwarning(
                "Administrator required",
                "Managing the Windows service requires Administrator rights.\n"
                "Go to the 'Build & Install' tab and click 'Restart as Administrator'.",
            )
            return
        ok, msg = fn()
        self.text.insert("end", "[manager] " + msg + "\n", "INFO")
        self._refresh_status()
