import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from app.constants import APP_NAME, APP_VERSION, COMPANY_NAME, CONTACT_NUMBERS
from app.core import license_manager


class AboutTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=20)

        ttk.Label(self, text=APP_NAME, font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(self, text="Version %s" % APP_VERSION).pack(anchor="w", pady=(0, 10))

        ttk.Label(
            self,
            text="A dynamic, database-agnostic data synchronization tool. Sync data "
                 "between PostgreSQL, MySQL and Microsoft SQL Server (any direction, any "
                 "number of targets), running as a Windows Service with live monitoring.",
            wraplength=650, justify="left",
        ).pack(anchor="w", pady=(0, 16))

        ttk.Separator(self, orient="horizontal").pack(fill="x", pady=10)

        ttk.Label(self, text="License", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        self.license_status_label = ttk.Label(self, text="", wraplength=650, justify="left")
        self.license_status_label.pack(anchor="w", pady=(4, 4))

        id_row = ttk.Frame(self)
        id_row.pack(anchor="w", pady=(0, 4))
        ttk.Label(id_row, text="This machine's ID:").pack(side="left")
        self.machine_id_entry = ttk.Entry(id_row, width=28, font=("Consolas", 10))
        self.machine_id_entry.insert(0, license_manager.get_machine_id())
        self.machine_id_entry.configure(state="readonly")
        self.machine_id_entry.pack(side="left", padx=6)
        ttk.Button(id_row, text="Copy", command=self._copy_id).pack(side="left")

        ttk.Button(self, text="Load / Change License File...", command=self._load_license).pack(anchor="w", pady=(2, 0))

        ttk.Separator(self, orient="horizontal").pack(fill="x", pady=10)

        ttk.Label(self, text="Software & Support Contact", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        if COMPANY_NAME:
            ttk.Label(self, text=COMPANY_NAME, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(4, 8))

        for number in CONTACT_NUMBERS:
            row = ttk.Frame(self)
            row.pack(anchor="w", pady=2)
            ttk.Label(row, text="☎", font=("Segoe UI", 11)).pack(side="left", padx=(0, 6))
            ttk.Label(row, text=number, font=("Segoe UI", 11)).pack(side="left")

        ttk.Label(
            self, text="For installation help, licensing, or custom database connectors, "
                       "please contact us using the numbers above.",
            wraplength=650, justify="left", foreground="#555",
        ).pack(anchor="w", pady=(16, 0))

        self.refresh()

    def refresh(self):
        ok, info = license_manager.verify_license()
        if ok:
            self.license_status_label.configure(
                text="Licensed to '%s' (issued %s)" % (info.get("customer", ""), info.get("issued_date", "")),
                foreground="#1a5",
            )
        else:
            self.license_status_label.configure(
                text="Not licensed: %s" % info.get("error", "unknown"), foreground="#c33",
            )

    def _copy_id(self):
        self.clipboard_clear()
        self.clipboard_append(license_manager.get_machine_id())
        messagebox.showinfo("Copied", "Machine ID copied to clipboard.")

    def _load_license(self):
        path = filedialog.askopenfilename(
            title="Select the license.lic file you received",
            filetypes=[("License file", "*.lic"), ("All files", "*.*")],
        )
        if not path:
            return
        ok, info = license_manager.install_license_file(path)
        self.refresh()
        if ok:
            messagebox.showinfo("Activated", "License accepted for '%s'." % info.get("customer", ""))
        else:
            messagebox.showerror("Invalid license", info.get("error", "This license file could not be validated."))
