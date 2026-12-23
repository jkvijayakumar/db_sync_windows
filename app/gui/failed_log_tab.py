"""Failed Log tab - only ERROR entries from the shared log, newest first
(unlike Live Monitor, which stays chronological). The point of this view is
"what is broken right now"."""
import os
import subprocess
import tkinter as tk
from tkinter import messagebox, ttk

from app.constants import LOG_DIR
from app.core import log_tools

REFRESH_MS = 10000


class FailedLogTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=10)

        top = ttk.Frame(self)
        top.pack(fill="x")
        self.count_label = ttk.Label(top, text="", font=("Segoe UI", 10, "bold"))
        self.count_label.pack(side="left")
        ttk.Button(top, text="Refresh", command=self.refresh).pack(side="left", padx=(12, 2))
        ttk.Button(top, text="Clear Old Logs...", command=self._clear_old_logs).pack(side="left", padx=2)
        ttk.Button(top, text="Open Logs Folder", command=self._open_logs_folder).pack(side="right", padx=2)

        ttk.Label(
            self, text="Errors only, newest first. Refreshes automatically every 10 seconds. "
                       "Select text and press Ctrl+C to copy.",
            foreground="#666",
        ).pack(anchor="w", pady=(6, 4))

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)
        # Left in state="normal" on purpose: "disabled" would also block
        # selecting/copying. Any stray edit is wiped by the next refresh.
        self.text = tk.Text(frame, wrap="none", bg="#140b0b", fg="#ffd6d6",
                            insertbackground="#ffd6d6", font=("Consolas", 9))
        vsb = ttk.Scrollbar(frame, orient="vertical", command=self.text.yview)
        hsb = ttk.Scrollbar(frame, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="we")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.text.tag_configure("head", foreground="#ff6b6b")
        self.text.tag_configure("detail", foreground="#c9a0a0")

        self._last = None
        self.refresh()
        self._schedule()

    def _schedule(self):
        self.after(REFRESH_MS, self._auto_refresh)

    def _auto_refresh(self):
        try:
            # Don't yank the view while the user is selecting text to copy.
            if not self.text.tag_ranges("sel"):
                self.refresh()
        finally:
            self._schedule()

    def refresh(self):
        try:
            entries = log_tools.error_entries()
        except OSError as e:
            entries = ["(could not read log file: %s)" % e]
        if entries == self._last:
            return
        self._last = entries
        top = self.text.yview()[0]
        self.text.delete("1.0", "end")
        for entry in entries:
            head, _, rest = entry.partition("\n")
            self.text.insert("end", head + "\n", "head")
            if rest:
                self.text.insert("end", rest + "\n", "detail")
        if not entries:
            self.text.insert("end", "No errors in the current log.\n")
        self.text.yview_moveto(top)
        self.count_label.configure(
            text="%d error(s) in current log" % len(entries) if entries else "No errors",
            foreground="#c33" if entries else "#1a5",
        )

    def _clear_old_logs(self):
        if not messagebox.askyesno(
            "Clear Old Logs",
            "The current log will be saved to a timestamped backup file in the logs "
            "folder (nothing is lost), then the live log is emptied.\n\nContinue?",
            parent=self,
        ):
            return
        try:
            archive = log_tools.archive_and_clear()
        except OSError as e:
            messagebox.showerror("Clear Old Logs", "Could not clear the log: %s" % e, parent=self)
            return
        self._last = None
        self.refresh()
        if archive:
            messagebox.showinfo("Clear Old Logs", "Old log saved as:\n%s" % archive, parent=self)
        else:
            messagebox.showinfo("Clear Old Logs", "The log is already empty.", parent=self)

    def _open_logs_folder(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        subprocess.Popen(["explorer", LOG_DIR])
