import tkinter as tk
from tkinter import messagebox, ttk

from app.constants import DB_TYPE_LABELS
from app.core import config_manager
from app.gui.connection_form import ProfileDialog


class TargetTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=10)
        ttk.Label(
            self, text="Target database connections",
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            self,
            text="Add one or more databases to write data TO. Choose 'Remote' if it's "
                 "an existing database you only need to connect to, or 'Local' if you want "
                 "this tool to create the database/table and optionally install the engine.",
            wraplength=650, justify="left",
        ).pack(anchor="w", pady=(0, 8))

        cols = ("name", "type", "mode", "host", "database")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=10)
        for c, w in zip(cols, (140, 110, 80, 140, 140)):
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, pady=(0, 8))
        self.tree.bind("<Double-1>", lambda e: self._edit())

        btns = ttk.Frame(self)
        btns.pack(fill="x")
        ttk.Button(btns, text="Add Target", command=self._add).pack(side="left", padx=2)
        ttk.Button(btns, text="Edit", command=self._edit).pack(side="left", padx=2)
        ttk.Button(btns, text="Delete", command=self._delete).pack(side="left", padx=2)
        ttk.Button(btns, text="Refresh", command=self.refresh).pack(side="left", padx=2)

        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for t in config_manager.list_targets():
            self.tree.insert("", "end", iid=t["id"], values=(
                t["name"], DB_TYPE_LABELS.get(t["type"], t["type"]),
                t.get("mode", "remote"), t["host"], t["database"],
            ))

    def _selected_id(self):
        sel = self.tree.selection()
        return sel[0] if sel else None

    def _add(self):
        dlg = ProfileDialog(self, role="target")
        if dlg.result:
            config_manager.upsert_target(dlg.result)
            self.refresh()

    def _edit(self):
        tid = self._selected_id()
        if not tid:
            return
        profile = config_manager.target_with_password(tid)
        dlg = ProfileDialog(self, role="target", profile=profile, password_plain=profile.get("password", ""))
        if dlg.result:
            config_manager.upsert_target(dlg.result)
            self.refresh()

    def _delete(self):
        tid = self._selected_id()
        if not tid:
            return
        if messagebox.askyesno("Delete target", "Delete this target connection?\n"
                                                  "Jobs writing to it will stop working until reassigned."):
            config_manager.delete_target(tid)
            self.refresh()
