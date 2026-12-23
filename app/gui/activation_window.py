"""Shown instead of the main app when no valid license is present. Lets the
user copy their Machine ID (to send to the vendor) and load back the
license.lic file they receive in return."""
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from app.constants import CONTACT_NUMBERS
from app.core import license_manager
from app.gui.error_handling import install_error_reporting


class ActivationWindow(tk.Tk):
    def __init__(self, on_activated):
        super().__init__()
        install_error_reporting(self)
        self.title("DB Sync Manager - Activation Required")
        self.geometry("560x420")
        self.resizable(False, False)
        self.on_activated = on_activated

        frm = ttk.Frame(self, padding=20)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="Activation Required", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(
            frm,
            text="This copy of DB Sync Manager isn't licensed for this computer yet. "
                 "Send the Machine ID below to your vendor to receive a license file.",
            wraplength=500, justify="left",
        ).pack(anchor="w", pady=(6, 14))

        ttk.Label(frm, text="This machine's ID:").pack(anchor="w")
        id_row = ttk.Frame(frm)
        id_row.pack(fill="x", pady=(2, 12))
        self.machine_id = license_manager.get_machine_id()
        entry = ttk.Entry(id_row, font=("Consolas", 12))
        entry.insert(0, self.machine_id)
        entry.configure(state="readonly")
        entry.pack(side="left", fill="x", expand=True)
        ttk.Button(id_row, text="Copy", command=self._copy_id).pack(side="left", padx=(6, 0))

        contact_text = "Call/WhatsApp: " + "  or  ".join(CONTACT_NUMBERS)
        ttk.Label(frm, text=contact_text, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 14))

        ttk.Separator(frm).pack(fill="x", pady=8)

        ttk.Label(frm, text="Once you receive a license.lic file:").pack(anchor="w")
        ttk.Button(frm, text="Load License File...", command=self._load_license).pack(anchor="w", pady=(6, 12))

        self.status_label = ttk.Label(frm, text="", wraplength=500, justify="left")
        self.status_label.pack(anchor="w")

        self._refresh_status(show_ok=False)

    def _copy_id(self):
        self.clipboard_clear()
        self.clipboard_append(self.machine_id)
        self.status_label.configure(text="Machine ID copied to clipboard.", foreground="#1a5")

    def _refresh_status(self, show_ok=True):
        ok, info = license_manager.verify_license()
        if ok:
            if show_ok:
                self.status_label.configure(
                    text="Licensed to '%s'. Starting..." % info.get("customer", ""), foreground="#1a5")
                self.after(600, self._continue)
        else:
            self.status_label.configure(text=info.get("error", "Not licensed."), foreground="#c80")

    def _load_license(self):
        path = filedialog.askopenfilename(
            title="Select the license.lic file you received",
            filetypes=[("License file", "*.lic"), ("All files", "*.*")],
        )
        if not path:
            return
        ok, info = license_manager.install_license_file(path)
        if ok:
            messagebox.showinfo("Activated", "License accepted for '%s'. Starting DB Sync Manager..." % info.get("customer", ""))
            self._continue()
        else:
            messagebox.showerror("Invalid license", info.get("error", "This license file could not be validated."))
            self._refresh_status(show_ok=False)

    def _continue(self):
        self.destroy()
        self.on_activated()
