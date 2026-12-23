"""VENDOR-ONLY tool. Do not ship this file, or private_key.pem, to any
customer. Run it on your own machine to turn a customer's Machine ID into
a signed license.lic file.

Usage: python licensing/issue_license.py
"""
import base64
import json
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

HERE = os.path.dirname(os.path.abspath(__file__))
PRIVATE_KEY_PATH = os.path.join(HERE, "private_key.pem")


def load_private_key():
    if not os.path.exists(PRIVATE_KEY_PATH):
        raise FileNotFoundError(
            "private_key.pem not found next to this script.\n"
            "Run licensing/keygen.py once first (only if you have never generated a key before)."
        )
    with open(PRIVATE_KEY_PATH, "rb") as f:
        return serialization.load_pem_private_key(f.read(), password=None)


def build_license(customer, machine_id, issued_date, product="DB Sync Manager"):
    private_key = load_private_key()
    data = {
        "customer": customer,
        "machine_id": machine_id,
        "issued_date": issued_date,
        "product": product,
    }
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    signature = private_key.sign(canonical)
    data["signature"] = base64.b64encode(signature).decode("ascii")
    return data


class IssuerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("DB Sync - License Issuer (Vendor Tool)")
        self.geometry("560x420")

        frm = ttk.Frame(self, padding=15)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="License Issuer", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(
            frm,
            text="Paste the Machine ID the customer sent you (from their app's About tab), "
                 "fill in their name, and generate a license.lic to send back to them.",
            wraplength=520, justify="left",
        ).pack(anchor="w", pady=(0, 10))

        ttk.Label(frm, text="Customer / company name").pack(anchor="w")
        self.var_customer = tk.StringVar()
        ttk.Entry(frm, textvariable=self.var_customer, width=50).pack(anchor="w", pady=(0, 8))

        ttk.Label(frm, text="Machine ID (from customer)").pack(anchor="w")
        self.var_machine_id = tk.StringVar()
        ttk.Entry(frm, textvariable=self.var_machine_id, width=50).pack(anchor="w", pady=(0, 8))

        ttk.Button(frm, text="Generate License File...", command=self._generate).pack(anchor="w", pady=(4, 10))

        ttk.Label(frm, text="Status:").pack(anchor="w")
        self.output = scrolledtext.ScrolledText(frm, height=8, width=60)
        self.output.pack(fill="both", expand=True)

        if not os.path.exists(PRIVATE_KEY_PATH):
            messagebox.showwarning(
                "No private key found",
                "private_key.pem was not found in the licensing folder.\n\n"
                "Run licensing/keygen.py once to create your signing key before issuing licenses.",
            )

    def _log(self, text):
        self.output.insert("end", text + "\n")
        self.output.see("end")

    def _generate(self):
        customer = self.var_customer.get().strip()
        machine_id = self.var_machine_id.get().strip().upper()
        if not customer or not machine_id:
            messagebox.showerror("Missing info", "Enter both customer name and Machine ID.")
            return
        try:
            import datetime
            issued_date = datetime.date.today().isoformat()
        except Exception:
            issued_date = ""

        try:
            license_data = build_license(customer, machine_id, issued_date)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Failed to sign license", str(e))
            return

        default_name = "license_%s.lic" % (customer.replace(" ", "_") or "customer")
        path = filedialog.asksaveasfilename(
            defaultextension=".lic", initialfile=default_name,
            filetypes=[("License file", "*.lic")],
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            json.dump(license_data, f, indent=2)

        self._log("Issued license for '%s'" % customer)
        self._log("  Machine ID: %s" % machine_id)
        self._log("  Saved to  : %s" % path)
        self._log("  -> rename it to license.lic and send it to the customer to drop into their config folder.")


if __name__ == "__main__":
    IssuerApp().mainloop()
