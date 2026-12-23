"""Build & Install tab - lets a non-technical user turn this source
checkout into an installed, auto-starting Windows Service with button
clicks only (build EXEs, package for a customer, install service,
start/stop/uninstall)."""
import sys
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from app.core import config_transfer, service_ctl, settings, updater

STATUS_LABELS = {
    "running": ("Running", "#1a5"),
    "stopped": ("Stopped (installed)", "#c80"),
    "not_installed": ("Not installed", "#888"),
    "unknown": ("Unknown", "#888"),
}


class BuildTab(ttk.Frame):
    def __init__(self, parent, on_config_imported=None):
        super().__init__(parent, padding=10)
        self.on_config_imported = on_config_imported
        is_frozen = getattr(sys, "frozen", False)

        admin_row = ttk.Frame(self)
        admin_row.pack(fill="x")
        self.admin_label = ttk.Label(admin_row, text="", font=("Segoe UI", 10, "bold"))
        self.admin_label.pack(side="left")
        self.admin_btn = ttk.Button(admin_row, text="Restart as Administrator", command=self._elevate)
        self.admin_btn.pack(side="left", padx=8)

        if not is_frozen:
            step1 = ttk.LabelFrame(self, text="Step 1 - Build standalone programs (one-time, or after updates)", padding=8)
            step1.pack(fill="x", pady=(10, 6))
            ttk.Label(step1, text="Packages this app into DbSyncService.exe and DbSyncManager.exe under the "
                                   "'dist' folder. Requires internet access the first time (installs PyInstaller). "
                                   "No Python is required on the machine that later runs these EXEs.",
                      wraplength=700, justify="left").pack(anchor="w")
            b1 = ttk.Frame(step1)
            b1.pack(fill="x", pady=(6, 0))
            ttk.Button(b1, text="Build Service Program", command=self._build_service).pack(side="left", padx=2)
            ttk.Button(b1, text="Build Manager Program (this app)", command=self._build_manager).pack(side="left", padx=2)

            step1b = ttk.LabelFrame(
                self, text="Step 1b - Package for a customer site (no source code included)", padding=8)
            step1b.pack(fill="x", pady=6)
            ttk.Label(
                step1b,
                text="Creates a 'CustomerDeployment' folder containing ONLY the two built EXEs, an empty "
                     "config folder, and setup instructions - nothing else from this project. Zip that "
                     "folder and copy it to the customer's machine instead of this whole checkout. "
                     "Credentials are entered fresh on the customer's machine (see Security note below).",
                wraplength=700, justify="left",
            ).pack(anchor="w")
            ttk.Button(step1b, text="Prepare Customer Package", command=self._prepare_package).pack(
                anchor="w", pady=(6, 0))

            step1c = ttk.LabelFrame(
                self, text="Step 1c - Package a bug-fix update for an already-deployed customer", padding=8)
            step1c.pack(fill="x", pady=6)
            ttk.Label(
                step1c,
                text="Creates an 'UpdatePackage' folder with just the new EXEs and a one-click "
                     "apply_update.bat. The customer runs it on their machine and it finds their "
                     "existing install itself, stops the service, replaces the program files, and "
                     "restarts it - their jobs, connections and license are untouched.",
                wraplength=700, justify="left",
            ).pack(anchor="w")
            ttk.Button(step1c, text="Prepare Update Package", command=self._prepare_update_package).pack(
                anchor="w", pady=(6, 0))

        step2_title = "Step 2 - Install as a Windows Service" if not is_frozen else "Install as a Windows Service"
        step2 = ttk.LabelFrame(self, text=step2_title, padding=8)
        step2.pack(fill="x", pady=6)
        ttk.Label(step2, text="Registers the service so it keeps running in the background, and (with "
                               "Auto Start on Windows ticked) starts automatically with Windows.",
                  wraplength=700, justify="left").pack(anchor="w")

        auto_row = ttk.Frame(step2)
        auto_row.pack(fill="x", pady=(6, 0))
        self.auto_start_var = tk.BooleanVar(value=settings.auto_start_enabled())
        ttk.Checkbutton(
            auto_row, text="Auto Start on Windows", variable=self.auto_start_var,
            command=self._toggle_auto_start,
        ).pack(side="left")
        ttk.Label(auto_row, text="(unticked: the service only runs when you click Start)",
                  foreground="#555").pack(side="left", padx=(6, 0))

        status_row = ttk.Frame(step2)
        status_row.pack(fill="x", pady=(6, 4))
        ttk.Label(status_row, text="Current status:").pack(side="left")
        self.status_label = ttk.Label(status_row, text="Checking...", font=("Segoe UI", 10, "bold"))
        self.status_label.pack(side="left", padx=(4, 10))
        ttk.Button(status_row, text="Refresh Status", command=self._refresh_service_status).pack(side="left")

        b2 = ttk.Frame(step2)
        b2.pack(fill="x", pady=(6, 0))
        self.install_btn = ttk.Button(b2, text="Install Service", command=self._install)
        self.install_btn.pack(side="left", padx=2)
        self.start_btn = ttk.Button(b2, text="Start", command=self._start)
        self.start_btn.pack(side="left", padx=2)
        self.stop_btn = ttk.Button(b2, text="Stop", command=self._stop)
        self.stop_btn.pack(side="left", padx=2)
        self.restart_btn = ttk.Button(b2, text="Restart", command=self._restart)
        self.restart_btn.pack(side="left", padx=2)
        self.uninstall_btn = ttk.Button(b2, text="Uninstall Service", command=self._uninstall)
        self.uninstall_btn.pack(side="left", padx=2)

        upd = ttk.LabelFrame(self, text="Update", padding=8)
        upd.pack(fill="x", pady=6)
        ttk.Label(
            upd,
            text="Checks the online release for a newer version. Install Update replaces the "
                 "background service (stopped and started again) and this Manager program, then offers "
                 "to restart the Manager. Your jobs, connections, settings and license are not touched.",
            wraplength=700, justify="left",
        ).pack(anchor="w")
        ub = ttk.Frame(upd)
        ub.pack(fill="x", pady=(6, 0))
        ttk.Button(ub, text="Check for Update", command=self._check_update).pack(side="left", padx=2)
        ttk.Button(ub, text="Install Update", command=self._install_update).pack(side="left", padx=2)

        backup = ttk.LabelFrame(self, text="Configuration backup / move to another machine", padding=8)
        backup.pack(fill="x", pady=6)
        ttk.Label(
            backup,
            text="Export saves all sources, targets and jobs (including passwords) to one file, "
                 "encrypted with a passphrase you choose. Import it on another machine with the same "
                 "passphrase. Keep the passphrase safe - it cannot be recovered.",
            wraplength=700, justify="left",
        ).pack(anchor="w")
        bb = ttk.Frame(backup)
        bb.pack(fill="x", pady=(6, 0))
        ttk.Button(bb, text="Export Configuration...", command=self._export_config).pack(side="left", padx=2)
        ttk.Button(bb, text="Import Configuration...", command=self._import_config).pack(side="left", padx=2)

        security = ttk.LabelFrame(self, text="Security note - credentials", padding=8)
        security.pack(fill="x", pady=6)
        ttk.Label(
            security,
            text="Passwords are encrypted on disk using Windows DPAPI, tied to THIS machine's "
                 "identity - an encrypted config file copied to another computer will not decrypt "
                 "there. To move a configuration, use Export / Import above instead of copying "
                 "config/jobs.json.",
            wraplength=700, justify="left", foreground="#a00",
        ).pack(anchor="w")

        out_frame = ttk.LabelFrame(self, text="Output", padding=6)
        out_frame.pack(fill="both", expand=True, pady=(6, 0))
        # Not state="disabled": that also blocks selecting/copying (Ctrl+C).
        self.output = tk.Text(out_frame, height=12, wrap="word", bg="#0b0f14", fg="#d6e0ea",
                               font=("Consolas", 9))
        sb = ttk.Scrollbar(out_frame, command=self.output.yview)
        self.output.configure(yscrollcommand=sb.set)
        self.output.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        self._refresh_admin_label()
        self._refresh_service_status()

    def _refresh_service_status(self):
        status = service_ctl.query_status()
        text, color = STATUS_LABELS.get(status, ("Unknown", "#888"))
        self.status_label.configure(text=text, foreground=color)

        # Reflect the real start type of an installed service (it may have
        # been changed in services.msc) and keep the saved setting in step,
        # so installers/updates re-apply what the user actually has.
        start_type = service_ctl.get_start_type() if status != "not_installed" else None
        if start_type in ("auto", "manual"):
            actual = start_type == "auto"
            self.auto_start_var.set(actual)
            if settings.auto_start_enabled() != actual:
                settings.set("auto_start", actual)

        # Install doubles as "Reinstall" whenever a registration already
        # exists (self-healing against a stale path after a rebuild - see
        # service_ctl.install_service) - it's only blocked while running,
        # since replacing a live service's registration out from under it
        # isn't safe (Stop it first).
        self.install_btn.configure(text="Install Service" if status == "not_installed" else "Reinstall Service")

        # Block actions that don't make sense for the current state, instead
        # of letting the user click them and get a cryptic sc.exe error back.
        if status == "not_installed":
            states = dict(install="normal", start="disabled", stop="disabled", restart="disabled", uninstall="disabled")
        elif status == "running":
            states = dict(install="disabled", start="disabled", stop="normal", restart="normal", uninstall="normal")
        elif status == "stopped":
            states = dict(install="normal", start="normal", stop="disabled", restart="disabled", uninstall="normal")
        else:  # unknown - don't block, let the underlying command report the real error
            states = dict(install="normal", start="normal", stop="normal", restart="normal", uninstall="normal")

        self.install_btn.configure(state=states["install"])
        self.start_btn.configure(state=states["start"])
        self.stop_btn.configure(state=states["stop"])
        self.restart_btn.configure(state=states["restart"])
        self.uninstall_btn.configure(state=states["uninstall"])

    def _toggle_auto_start(self):
        enabled = bool(self.auto_start_var.get())
        status = service_ctl.query_status()
        if status == "not_installed":
            settings.set("auto_start", enabled)
            self._log("Auto Start on Windows %s - applied when the service is installed."
                      % ("ON" if enabled else "OFF"))
            return
        if not self._require_admin():
            self.auto_start_var.set(not enabled)  # nothing changed
            return
        ok, msg = service_ctl.set_auto_start(enabled)
        if ok:
            settings.set("auto_start", enabled)
            self._log("OK: Auto Start on Windows %s. %s" % ("ON" if enabled else "OFF", msg))
        else:
            self.auto_start_var.set(not enabled)
            self._log("FAILED: could not change the start type: %s" % msg)

    def _refresh_admin_label(self):
        if service_ctl.is_admin():
            self.admin_label.configure(text="Running as Administrator", foreground="#1a5")
            self.admin_btn.configure(state="disabled")
        else:
            self.admin_label.configure(text="Not running as Administrator", foreground="#c80")
            self.admin_btn.configure(state="normal")

    def _elevate(self):
        ok, msg = service_ctl.relaunch_as_admin()
        if ok is False:
            messagebox.showerror("Elevation failed", msg)

    def _log(self, text):
        self.output.insert("end", text + "\n")
        self.output.see("end")

    def _require_admin(self):
        if not service_ctl.is_admin():
            messagebox.showwarning(
                "Administrator required",
                "This action requires Administrator rights. Click 'Restart as Administrator' above first.",
            )
            return False
        return True

    def _build_service(self):
        self._log("Building service program...")

        def on_output(line):
            self.after(0, lambda: self._log(line))

        def work():
            ok, msg = service_ctl.build_service_exe(on_output=on_output)
            self.after(0, lambda: self._log(("DONE: " if ok else "FAILED: ") + msg))

        threading.Thread(target=work, daemon=True).start()

    def _build_manager(self):
        self._log("Building manager program (this app)...")

        def on_output(line):
            self.after(0, lambda: self._log(line))

        def work():
            ok, msg = service_ctl.build_manager_exe(on_output=on_output)
            self.after(0, lambda: self._log(("DONE: " if ok else "FAILED: ") + msg))

        threading.Thread(target=work, daemon=True).start()

    def _prepare_package(self):
        self._log("Preparing customer deployment package...")

        def on_output(line):
            self.after(0, lambda: self._log(line))

        def work():
            ok, msg = service_ctl.prepare_customer_package(on_output=on_output)
            self.after(0, lambda: self._log(("DONE: " if ok else "FAILED: ") + msg))
            if ok:
                self.after(0, lambda: subprocess.Popen(["explorer", service_ctl.DEPLOY_DIR]))

        threading.Thread(target=work, daemon=True).start()

    def _prepare_update_package(self):
        self._log("Preparing update package...")

        def on_output(line):
            self.after(0, lambda: self._log(line))

        def work():
            ok, msg = service_ctl.prepare_update_package(on_output=on_output)
            self.after(0, lambda: self._log(("DONE: " if ok else "FAILED: ") + msg))
            if ok:
                self.after(0, lambda: subprocess.Popen(["explorer", service_ctl.UPDATE_DIR]))

        threading.Thread(target=work, daemon=True).start()

    def _run_service_action(self, label, fn):
        if not self._require_admin():
            return
        self._log("%s..." % label)

        def work():
            ok, msg = fn()
            self.after(0, lambda: self._log(("OK: " if ok else "FAILED: ") + msg))
            self.after(0, self._refresh_service_status)

        threading.Thread(target=work, daemon=True).start()

    def _install(self):
        self._run_service_action("Installing service", service_ctl.install_service)

    def _uninstall(self):
        def uninstall_safely():
            if service_ctl.query_status() == "running":
                service_ctl.stop_service()
            return service_ctl.uninstall_service()

        self._run_service_action("Uninstalling service", uninstall_safely)

    def _start(self):
        self._run_service_action("Starting service", service_ctl.start_service)

    def _stop(self):
        self._run_service_action("Stopping service", service_ctl.stop_service)

    def _restart(self):
        self._run_service_action("Restarting service", service_ctl.restart_service)

    # ---------------------------------------------------------- update --
    def _check_update(self):
        self._log("Checking for update...")

        def work():
            try:
                info = updater.check()
                installed = "v" + info["local_version"] if info["local_version"] else "unknown (older build)"
                latest = "v" + info["remote_version"] if info["remote_version"] else "unversioned build"
                manager = "v" + info["manager_version"] if info["manager_version"] else "unknown (older build)"
                msg = "Latest release: %s   Installed service: %s   Installed Manager: %s\n" % (
                    latest, installed, manager)
                parts = [name for name, flag in (("service", info["service_update_available"]),
                                                 ("Manager", info["manager_update_available"])) if flag]
                if parts:
                    msg += "Update available for the %s. Click 'Install Update' to apply it." % " and ".join(parts)
                else:
                    msg += "Everything is up to date."
            except Exception as e:  # noqa: BLE001
                msg = "Could not check for update: %s" % e
            self.after(0, lambda: self._log(msg))

        threading.Thread(target=work, daemon=True).start()

    def _install_update(self):
        if not self._require_admin():
            return
        if not messagebox.askyesno(
            "Install Update",
            "If there is a newer version, the service will be stopped for a short while, updated "
            "and started again, and this Manager program will be replaced. Continue?",
        ):
            return
        self._log("Installing update...")

        def on_progress(line):
            self.after(0, lambda: self._log(line))

        def work():
            replaced = False
            try:
                text, replaced = updater.apply_update(on_progress=on_progress)
                msg = "DONE: " + text
            except Exception as e:  # noqa: BLE001
                msg = "FAILED: %s" % e
            self.after(0, lambda: self._log(msg))
            self.after(0, self._refresh_service_status)
            if replaced:
                self.after(0, self._offer_manager_restart)

        threading.Thread(target=work, daemon=True).start()

    def _offer_manager_restart(self):
        import os
        target = os.path.normcase(os.path.abspath(updater.manager_path(
            os.path.dirname(updater.installed_service_dir() or ""))))
        running_it = getattr(sys, "frozen", False) and os.path.normcase(sys.executable) == target
        if not running_it:
            messagebox.showinfo("Install Update", "The installed Manager was updated. Open it again to use "
                                                  "the new version.", parent=self)
            return
        if messagebox.askyesno("Install Update", "The Manager was updated. Restart it now?", parent=self):
            # Fresh start, not sharing this process's unpacked files.
            env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
            subprocess.Popen([sys.executable], cwd=os.path.dirname(sys.executable), env=env)
            self.winfo_toplevel().destroy()

    # ---------------------------------------------------- export/import --
    def _ask_passphrase(self, title, confirm):
        p1 = simpledialog.askstring(title, "Passphrase:", show="*", parent=self)
        if p1 is None:
            return None
        if confirm:
            p2 = simpledialog.askstring(title, "Repeat passphrase:", show="*", parent=self)
            if p2 is None:
                return None
            if p1 != p2:
                messagebox.showerror(title, "The passphrases do not match.", parent=self)
                return None
        return p1

    def _export_config(self):
        path = filedialog.asksaveasfilename(
            parent=self, title="Export configuration", defaultextension=".dbsync",
            initialfile="dbsync_config.dbsync",
            filetypes=[("DB Sync configuration", "*.dbsync"), ("All files", "*.*")],
        )
        if not path:
            return
        passphrase = self._ask_passphrase("Export Configuration", confirm=True)
        if passphrase is None:
            return
        try:
            counts = config_transfer.export_config(path, passphrase)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Export Configuration", str(e), parent=self)
            return
        self._log("Exported configuration to %s" % path)
        messagebox.showinfo(
            "Export Configuration",
            "Exported %(sources)d source(s), %(targets)d target(s), %(jobs)d job(s)." % counts,
            parent=self,
        )

    def _import_config(self):
        path = filedialog.askopenfilename(
            parent=self, title="Import configuration",
            filetypes=[("DB Sync configuration", "*.dbsync"), ("All files", "*.*")],
        )
        if not path:
            return
        passphrase = self._ask_passphrase("Import Configuration", confirm=False)
        if passphrase is None:
            return
        try:
            data = config_transfer.read_export(path, passphrase)
        except config_transfer.TransferError as e:
            messagebox.showerror("Import Configuration", str(e), parent=self)
            return
        counts = config_transfer.summarize(data)
        if not messagebox.askyesno(
            "Import Configuration",
            "This file contains %(sources)d source(s), %(targets)d target(s) and %(jobs)d job(s).\n\n"
            "Importing REPLACES all sources, targets and jobs currently on this machine. "
            "Continue?" % counts,
            icon="warning", parent=self,
        ):
            return
        config_transfer.apply_import(data)
        self._log("Imported configuration from %s" % path)
        if self.on_config_imported:
            self.on_config_imported()
        msg = "Configuration imported."
        if service_ctl.query_status() == "running":
            msg += "\n\nRestart the service (Restart button) so it picks up the imported jobs."
        messagebox.showinfo("Import Configuration", msg, parent=self)
