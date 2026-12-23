"""Reusable connection profile editor, shared by the Source and Target tabs.

Covers: "ask source/target database (postgresql/mysql/mssql) with database
name, table name (implicitly, via later table pickers), username, password,
host. Option to create if not there, even install that app."
"""
import threading
import tkinter as tk
from tkinter import ttk

from app.constants import DB_TYPE_LABELS, DEFAULT_PORTS, SUPPORTED_DB_TYPES
from app.core import db_engine_installer
from app.core.db_adapter import get_adapter
from app.gui.widgets import labeled_entry


class ConnectionForm(ttk.Frame):
    def __init__(self, parent, role="source", **kwargs):
        super().__init__(parent, **kwargs)
        self.role = role  # "source" or "target"

        self.var_name = tk.StringVar()
        self.var_type = tk.StringVar(value=SUPPORTED_DB_TYPES[0])
        self.var_host = tk.StringVar(value="localhost")
        self.var_port = tk.StringVar(value=str(DEFAULT_PORTS[SUPPORTED_DB_TYPES[0]]))
        self.var_database = tk.StringVar()
        self.var_user = tk.StringVar()
        self.var_password = tk.StringVar()
        self.var_mode = tk.StringVar(value="remote")  # target only

        self._build()

    # ---------------------------------------------------------------- ui --
    def _build(self):
        row = 0
        labeled_entry(self, row, "Profile name", self.var_name); row += 1

        ttk.Label(self, text="Database type").grid(row=row, column=0, sticky="w", padx=4, pady=3)
        type_combo = ttk.Combobox(
            self, textvariable=self.var_type, state="readonly", width=27,
            values=[DB_TYPE_LABELS[t] for t in SUPPORTED_DB_TYPES],
        )
        type_combo.current(0)
        type_combo.grid(row=row, column=1, sticky="we", padx=4, pady=3)
        type_combo.bind("<<ComboboxSelected>>", self._on_type_change)
        self._type_combo = type_combo
        row += 1

        if self.role == "target":
            ttk.Label(self, text="Target mode").grid(row=row, column=0, sticky="w", padx=4, pady=3)
            mode_frame = ttk.Frame(self)
            ttk.Radiobutton(mode_frame, text="Remote (just connect)", variable=self.var_mode,
                             value="remote", command=self._on_mode_change).pack(side="left")
            ttk.Radiobutton(mode_frame, text="Local (map / create / install)", variable=self.var_mode,
                             value="local", command=self._on_mode_change).pack(side="left", padx=(10, 0))
            mode_frame.grid(row=row, column=1, sticky="w", padx=4, pady=3)
            row += 1

        labeled_entry(self, row, "Host", self.var_host); row += 1
        labeled_entry(self, row, "Port", self.var_port); row += 1
        labeled_entry(self, row, "Database name", self.var_database); row += 1
        labeled_entry(self, row, "Username", self.var_user); row += 1
        labeled_entry(self, row, "Password", self.var_password, show="*"); row += 1

        btn_frame = ttk.Frame(self)
        btn_frame.grid(row=row, column=0, columnspan=2, sticky="we", pady=(8, 4))
        ttk.Button(btn_frame, text="Test Connection", command=self._test_connection).pack(side="left", padx=2)
        self.btn_create_db = ttk.Button(btn_frame, text="Create Database if Missing", command=self._create_database)
        self.btn_create_db.pack(side="left", padx=2)
        self.btn_install = ttk.Button(btn_frame, text="Install DB Engine...", command=self._install_engine)
        self.btn_install.pack(side="left", padx=2)
        row += 1

        self.status_label = ttk.Label(self, text="", wraplength=420, justify="left")
        self.status_label.grid(row=row, column=0, columnspan=2, sticky="we", padx=4, pady=(0, 4))
        row += 1

        ttk.Label(self, text="Setup output:").grid(row=row, column=0, sticky="w", padx=4)
        row += 1
        out_frame = ttk.Frame(self)
        out_frame.grid(row=row, column=0, columnspan=2, sticky="nsew", padx=4, pady=(0, 4))
        self.output = tk.Text(out_frame, height=7, width=60, state="disabled", wrap="word")
        sb = ttk.Scrollbar(out_frame, command=self.output.yview)
        self.output.configure(yscrollcommand=sb.set)
        self.output.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        self.columnconfigure(1, weight=1)
        self._on_mode_change()

    def _on_type_change(self, event=None):
        t = self._current_type()
        self.var_port.set(str(DEFAULT_PORTS[t]))

    def _on_mode_change(self):
        if self.role != "target":
            return
        remote = self.var_mode.get() == "remote"
        state = "disabled" if remote else "normal"
        self.btn_create_db.configure(state=state)
        self.btn_install.configure(state=state)

    def _current_type(self):
        idx = self._type_combo.current()
        return SUPPORTED_DB_TYPES[idx if idx >= 0 else 0]

    # ---------------------------------------------------------- data i/o --
    def get_values(self):
        return {
            "name": self.var_name.get().strip(),
            "type": self._current_type(),
            "mode": self.var_mode.get() if self.role == "target" else "source",
            "host": self.var_host.get().strip(),
            "port": self.var_port.get().strip(),
            "database": self.var_database.get().strip(),
            "user": self.var_user.get().strip(),
            "password": self.var_password.get(),
        }

    def set_values(self, profile, password_plain=""):
        self.var_name.set(profile.get("name", ""))
        t = profile.get("type", SUPPORTED_DB_TYPES[0])
        if t in SUPPORTED_DB_TYPES:
            # current() alone sets the displayed label ("MySQL"). Do NOT also
            # set var_type to the raw key ("mysql") - that text isn't in the
            # combobox values, so current() would return -1 and the profile
            # silently falls back to PostgreSQL (psycopg2 hitting port 3306).
            self._type_combo.current(SUPPORTED_DB_TYPES.index(t))
        self.var_mode.set(profile.get("mode", "remote"))
        self.var_host.set(profile.get("host", ""))
        self.var_port.set(str(profile.get("port", DEFAULT_PORTS.get(t, ""))))
        self.var_database.set(profile.get("database", ""))
        self.var_user.set(profile.get("user", ""))
        self.var_password.set(password_plain)
        self._on_mode_change()

    def _conn_info(self):
        v = self.get_values()
        return {
            "host": v["host"], "port": v["port"], "database": v["database"],
            "user": v["user"], "password": v["password"],
        }

    # --------------------------------------------------------------- log --
    def _log(self, text):
        self.output.configure(state="normal")
        self.output.insert("end", text + "\n")
        self.output.see("end")
        self.output.configure(state="disabled")

    def _set_status(self, text, kind="info"):
        colors = {"info": "#1a5", "error": "#c33", "warn": "#c80"}
        self.status_label.configure(text=text, foreground=colors.get(kind, "#333"))

    # ----------------------------------------------------------- actions --
    def _test_connection(self):
        info = self._conn_info()
        db_type = self._current_type()
        self._set_status("Testing connection...", "warn")

        def work():
            try:
                adapter = get_adapter(db_type)
                ok, msg = adapter.test_connection(info)
                self.after(0, lambda: self._set_status(msg, "info" if ok else "error"))
                self.after(0, lambda: self._log(("OK: " if ok else "FAILED: ") + msg))
            except Exception as e:  # noqa: BLE001
                self.after(0, lambda e=e: self._set_status(str(e), "error"))
                self.after(0, lambda e=e: self._log("ERROR: " + str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _create_database(self):
        info = self._conn_info()
        db_type = self._current_type()
        db_name = info["database"]
        if not db_name:
            self._set_status("Enter a database name first.", "error")
            return
        self._set_status("Checking/creating database '%s'..." % db_name, "warn")

        def work():
            try:
                adapter = get_adapter(db_type)
                if adapter.database_exists(info, db_name):
                    self.after(0, lambda: self._set_status("Database '%s' already exists." % db_name, "info"))
                    self.after(0, lambda: self._log("Database already exists."))
                    return
                adapter.create_database(info, db_name)
                self.after(0, lambda: self._set_status("Database '%s' created." % db_name, "info"))
                self.after(0, lambda: self._log("Database '%s' created." % db_name))
            except Exception as e:  # noqa: BLE001
                self.after(0, lambda e=e: self._set_status(str(e), "error"))
                self.after(0, lambda e=e: self._log("ERROR: " + str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _install_engine(self):
        db_type = self._current_type()
        from tkinter import messagebox
        if not messagebox.askyesno(
            "Install database engine",
            "This will use Windows Package Manager (winget) to download and silently "
            "install %s on THIS machine. It requires Administrator rights and internet "
            "access, and may take several minutes. Continue?" % DB_TYPE_LABELS[db_type],
        ):
            return
        self._set_status("Installing %s via winget..." % DB_TYPE_LABELS[db_type], "warn")

        def on_output(line):
            self.after(0, lambda: self._log(line))

        def work():
            ok, msg = db_engine_installer.install_engine(db_type, on_output=on_output)
            self.after(0, lambda: self._set_status(msg, "info" if ok else "error"))

        threading.Thread(target=work, daemon=True).start()


class ProfileDialog(tk.Toplevel):
    """Modal Add/Edit dialog wrapping a ConnectionForm."""

    def __init__(self, parent, role, profile=None, password_plain=""):
        super().__init__(parent)
        self.title(("Edit " if profile else "Add ") + ("Source" if role == "source" else "Target") + " Connection")
        self.resizable(False, False)
        self.transient(parent)
        self.result = None

        self.form = ConnectionForm(self, role=role, padding=10)
        self.form.pack(fill="both", expand=True)
        if profile:
            self.form.set_values(profile, password_plain=password_plain)

        btns = ttk.Frame(self, padding=(10, 0, 10, 10))
        btns.pack(fill="x")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right", padx=4)
        ttk.Button(btns, text="Save", command=self._save).pack(side="right", padx=4)

        self._profile_id = profile.get("id") if profile else None
        self.grab_set()
        self.wait_window()

    def _save(self):
        values = self.form.get_values()
        if not values["name"]:
            from tkinter import messagebox
            messagebox.showerror("Missing name", "Please enter a profile name.", parent=self)
            return
        if not values["host"] or not values["database"]:
            from tkinter import messagebox
            messagebox.showerror("Missing fields", "Host and Database name are required.", parent=self)
            return
        if self._profile_id:
            values["id"] = self._profile_id
        self.result = values
        self.destroy()
