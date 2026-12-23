import tkinter as tk
from tkinter import messagebox, ttk

from app.constants import DB_TYPE_LABELS
from app.core import config_manager
from app.gui.connection_form import ProfileDialog


class SourceTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=10)
        ttk.Label(
            self, text="Source database connections",
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            self,
            text="Add the database(s) you want to read data FROM. Postgres, MySQL and "
                 "SQL Server are all supported side by side.",
        ).pack(anchor="w", pady=(0, 8))

        cols = ("name", "type", "host", "database")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=10)
        for c, w in zip(cols, (160, 120, 160, 160)):
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, pady=(0, 8))
        self.tree.bind("<Double-1>", lambda e: self._edit())

        btns = ttk.Frame(self)
        btns.pack(fill="x")
        ttk.Button(btns, text="Add Source", command=self._add).pack(side="left", padx=2)
        ttk.Button(btns, text="Edit", command=self._edit).pack(side="left", padx=2)
        ttk.Button(btns, text="Delete", command=self._delete).pack(side="left", padx=2)
        ttk.Button(btns, text="Refresh", command=self.refresh).pack(side="left", padx=2)

        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for s in config_manager.list_sources():
            self.tree.insert("", "end", iid=s["id"], values=(
                s["name"], DB_TYPE_LABELS.get(s["type"], s["type"]), s["host"], s["database"],
            ))

    def _selected_id(self):
        sel = self.tree.selection()
        return sel[0] if sel else None

    def _add(self):
        dlg = ProfileDialog(self, role="source")
        if dlg.result:
            config_manager.upsert_source(dlg.result)
            self.refresh()

    def _edit(self):
        sid = self._selected_id()
        if not sid:
            return
        profile = config_manager.source_with_password(sid)
        dlg = ProfileDialog(self, role="source", profile=profile, password_plain=profile.get("password", ""))
        if dlg.result:
            config_manager.upsert_source(dlg.result)
            self.refresh()

    def _delete(self):
        sid = self._selected_id()
        if not sid:
            return
        if messagebox.askyesno("Delete source", "Delete this source connection?\n"
                                                 "Jobs using it will stop working until reassigned."):
            config_manager.delete_source(sid)
            self.refresh()
