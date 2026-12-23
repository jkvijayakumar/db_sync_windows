"""Field-mapping UI: for a given target assignment inside a job, lets the
user map each needed source column to a target column/type, choose a
primary key (or natural-key dedupe columns), and decide whether the target
table should be auto-created if it doesn't exist.
"""
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from app.constants import DB_TYPE_LABELS
from app.core import condition as condition_module
from app.core import config_manager
from app.core.db_adapter import default_native_type, get_adapter, infer_generic_kind
from app.gui.widgets import ScrollableFrame


class MappingEditor(ttk.Frame):
    """One row per source column: include? | source col (type) -> target col | target type.

    Each row also has an optional conditional Rule (see ConditionRuleDialog)
    that computes the target value instead of a plain copy - e.g. the
    CUTOFF_TIME pattern from the original attendance_sync.py script,
    generalized to any column/operator/threshold. A source column can also
    feed a second, purely rule-derived target column via "Add Computed
    Field" (e.g. eventTime -> punchTime direct copy, AND eventTime -> a
    separate isCheckin column derived from a time-of-day rule).
    """

    def __init__(self, parent, db_type, source_columns, existing_mapping=None, **kwargs):
        super().__init__(parent, **kwargs)
        self.db_type = db_type
        self.all_source_columns = list(source_columns)
        self.rows = []  # list of dicts with tk vars + source info

        header = ttk.Frame(self)
        header.pack(fill="x")
        for text, w in (("Use", 4), ("Source column", 20), ("Source type", 12), ("-> Target column", 20), ("Target type", 16), ("Rule", 10)):
            ttk.Label(header, text=text, font=("Segoe UI", 9, "bold"), width=w).pack(side="left", padx=2)

        scroller = ScrollableFrame(self)
        scroller.pack(fill="both", expand=True)
        self.body = scroller.body

        ttk.Button(self, text="+ Add Computed Field (rule-only, no direct source column)",
                   command=self._add_computed_field).pack(anchor="w", pady=(4, 0))

        existing_by_src = {}
        computed_entries = []
        if existing_mapping:
            for m in existing_mapping:
                if m.get("source_column"):
                    existing_by_src[m["source_column"]] = m
                else:
                    computed_entries.append(m)

        for name, src_type in source_columns:
            self._add_row(name, src_type, existing_by_src.get(name))
        for entry in computed_entries:
            self._add_row(None, None, entry)

    def _add_row(self, source_column, source_type, existing=None):
        row_frame = ttk.Frame(self.body)
        row_frame.pack(fill="x", pady=1)

        include_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(row_frame, variable=include_var, width=4).pack(side="left", padx=2)

        ttk.Label(row_frame, text=source_column or "(computed)", width=20).pack(side="left", padx=2)
        ttk.Label(row_frame, text=source_type or "", width=12).pack(side="left", padx=2)

        default_target_name = existing["target_column"] if existing else (source_column or "")
        target_col_var = tk.StringVar(value=default_target_name)
        target_col_cb = ttk.Combobox(row_frame, textvariable=target_col_var, width=18,
                                      values=[source_column] if source_column else [])
        target_col_cb.pack(side="left", padx=2)

        kind = infer_generic_kind(source_type) if source_type else "STRING"
        default_type = default_native_type(self.db_type, kind)
        target_type_var = tk.StringVar(value=(existing["target_type"] if existing else default_type))
        ttk.Entry(row_frame, textvariable=target_type_var, width=16).pack(side="left", padx=2)

        row = {
            "source_column": source_column,
            "source_type": source_type,
            "include": include_var,
            "target_column": target_col_var,
            "target_type": target_type_var,
            "combobox": target_col_cb,
            "condition": (existing or {}).get("condition"),
        }
        rule_btn = ttk.Button(row_frame, width=10, command=lambda: self._edit_rule(row))
        rule_btn.pack(side="left", padx=2)
        row["rule_button"] = rule_btn
        self._refresh_rule_button(row)

        self.rows.append(row)
        return row

    def _add_computed_field(self):
        row = self._add_row(None, None)
        self._edit_rule(row)

    def _refresh_rule_button(self, row):
        if row["condition"]:
            row["rule_button"].configure(text="Rule ✓")
        else:
            row["rule_button"].configure(text="Add Rule...")

    def _edit_rule(self, row):
        dlg = ConditionRuleDialog(self, self.all_source_columns, existing=row["condition"])
        if dlg.cleared:
            row["condition"] = None
        elif dlg.result:
            row["condition"] = dlg.result
        self._refresh_rule_button(row)

    def set_existing_target_columns(self, columns):
        """columns: list of (name, type) already present on the target table.
        Populates the target-column dropdowns and, for exact/near name
        matches, pre-fills the mapping to point at them."""
        names = [c[0] for c in columns]
        types_by_name = {c[0]: c[1] for c in columns}
        for row in self.rows:
            row["combobox"].configure(values=names)
            src = row["source_column"]
            if not src:
                continue
            match = None
            if src in names:
                match = src
            else:
                low = src.lower().replace("_", "")
                for n in names:
                    if n.lower().replace("_", "") == low:
                        match = n
                        break
            if match:
                row["target_column"].set(match)
                row["target_type"].set(types_by_name[match])

    def get_mapping(self):
        result = []
        for row in self.rows:
            if not row["include"].get():
                continue
            tcol = row["target_column"].get().strip()
            ttype = row["target_type"].get().strip()
            if not tcol or not ttype:
                continue
            if not row["source_column"] and not row["condition"]:
                continue  # computed row with no rule yet produces nothing
            entry = {"target_column": tcol, "target_type": ttype}
            if row["source_column"]:
                entry["source_column"] = row["source_column"]
            if row["condition"]:
                entry["condition"] = row["condition"]
            result.append(entry)
        return result


class ConditionRuleDialog(tk.Toplevel):
    """Configures a single conditional value rule: IF <compare column> <op>
    <threshold> THEN <value> ELSE <value>. Generalizes the CUTOFF_TIME
    pattern to any column/type/operator, and either branch's value can be a
    fixed literal or copied from any other source column in this job."""

    VALUE_TYPE_HINTS = {
        "time": "HH:MM or HH:MM:SS, e.g. 13:30:00",
        "date": "YYYY-MM-DD",
        "datetime": "YYYY-MM-DD HH:MM:SS",
        "number": "e.g. 50",
        "text": "exact text to match",
    }

    def __init__(self, parent, source_columns, existing=None):
        super().__init__(parent)
        self.title("Conditional Value Rule")
        self.resizable(False, False)
        self.transient(parent)
        self.result = None
        self.cleared = False
        names = [c[0] for c in source_columns]
        existing = existing or {}

        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="IF this source column's value...", font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))

        ttk.Label(frm, text="Compare column").grid(row=1, column=0, sticky="w")
        self.var_compare_col = tk.StringVar(value=existing.get("compare_column", names[0] if names else ""))
        ttk.Combobox(frm, textvariable=self.var_compare_col, values=names, state="readonly", width=22).grid(
            row=1, column=1, columnspan=2, sticky="w", padx=6, pady=2)

        ttk.Label(frm, text="Value type").grid(row=2, column=0, sticky="w")
        self.var_value_type = tk.StringVar(value=existing.get("value_type", "time"))
        ttk.Combobox(frm, textvariable=self.var_value_type, values=condition_module.VALUE_TYPES,
                     state="readonly", width=10).grid(row=2, column=1, sticky="w", padx=6, pady=2)
        self.hint_label = ttk.Label(frm, text="", foreground="#666")
        self.hint_label.grid(row=2, column=2, sticky="w")
        self.var_value_type.trace_add("write", lambda *a: self._update_hint())

        ttk.Label(frm, text="Operator").grid(row=3, column=0, sticky="w")
        self.var_operator = tk.StringVar(value=existing.get("operator", "<"))
        ttk.Combobox(frm, textvariable=self.var_operator, values=condition_module.OPERATORS,
                     state="readonly", width=6).grid(row=3, column=1, sticky="w", padx=6, pady=2)

        ttk.Label(frm, text="Threshold value").grid(row=4, column=0, sticky="w")
        self.var_threshold = tk.StringVar(value=str(existing.get("threshold", "")))
        ttk.Entry(frm, textvariable=self.var_threshold, width=24).grid(
            row=4, column=1, columnspan=2, sticky="w", padx=6, pady=2)

        ttk.Separator(frm).grid(row=5, column=0, columnspan=3, sticky="we", pady=8)

        ttk.Label(frm, text="THEN write to the target field:", font=("Segoe UI", 9, "bold")).grid(
            row=6, column=0, columnspan=3, sticky="w")
        self.then_kind, self.then_value = self._build_branch(frm, 7, names, existing.get("then"))

        ttk.Label(frm, text="OTHERWISE write:", font=("Segoe UI", 9, "bold")).grid(
            row=9, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.else_kind, self.else_value = self._build_branch(frm, 10, names, existing.get("else"))

        btns = ttk.Frame(self, padding=(12, 0, 12, 12))
        btns.pack(fill="x")
        ttk.Button(btns, text="Clear Rule", command=self._clear).pack(side="left")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right", padx=4)
        ttk.Button(btns, text="Save Rule", command=self._save).pack(side="right", padx=4)

        self._update_hint()
        self.grab_set()
        self.wait_window()

    def _build_branch(self, parent, row, names, existing_branch):
        existing_branch = existing_branch or {"kind": "literal", "value": ""}
        kind_var = tk.StringVar(value=existing_branch.get("kind", "literal"))
        value_var = tk.StringVar(value=str(existing_branch.get("value", "")))

        radio_row = ttk.Frame(parent)
        radio_row.grid(row=row, column=0, columnspan=3, sticky="w", pady=(2, 0))
        ttk.Radiobutton(radio_row, text="Fixed value", variable=kind_var, value="literal").pack(side="left")
        ttk.Radiobutton(radio_row, text="Copy source column", variable=kind_var, value="source_column").pack(
            side="left", padx=(12, 0))

        value_row = ttk.Frame(parent)
        value_row.grid(row=row + 1, column=0, columnspan=3, sticky="w", pady=(0, 2))
        ttk.Combobox(value_row, textvariable=value_var, values=names, width=26).pack(side="left")

        return kind_var, value_var

    def _update_hint(self):
        self.hint_label.configure(text=self.VALUE_TYPE_HINTS.get(self.var_value_type.get(), ""))

    def _clear(self):
        self.cleared = True
        self.destroy()

    def _save(self):
        compare_col = self.var_compare_col.get().strip()
        threshold = self.var_threshold.get().strip()
        then_value = self.then_value.get().strip()
        else_value = self.else_value.get().strip()
        if not compare_col or not threshold or not then_value or not else_value:
            messagebox.showerror(
                "Missing fields",
                "Compare column, threshold, and both THEN/OTHERWISE values are required.",
                parent=self,
            )
            return
        self.result = {
            "compare_column": compare_col,
            "value_type": self.var_value_type.get(),
            "operator": self.var_operator.get(),
            "threshold": threshold,
            "then": {"kind": self.then_kind.get(), "value": then_value},
            "else": {"kind": self.else_kind.get(), "value": else_value},
        }
        self.destroy()


def check_key_columns(mapping, pk_column, dedupe_columns):
    """Validates the primary key / natural-key column names typed in the
    Target Assignment dialog. They must be TARGET column names that are
    mapped: the duplicate check reads their values from the mapped row and
    queries the target table by them (sync_engine.write_row ->
    adapter.upsert_row). Returns (errors, dedupe_columns_without_repeats)."""
    targets = [m["target_column"] for m in mapping]
    by_lower = {t.lower(): t for t in targets}
    source_to_target = {}
    for m in mapping:
        if m.get("source_column"):
            source_to_target.setdefault(m["source_column"].lower(), []).append(m["target_column"])

    def problem(name, what):
        if name in targets:
            return None
        if name.lower() in by_lower:
            return "%s '%s': the target column is spelled '%s' (names are case-sensitive)." % (
                what, name, by_lower[name.lower()])
        mapped_to = source_to_target.get(name.lower())
        if mapped_to:
            return "%s '%s' is a SOURCE column. Use the target column it is mapped to: '%s'." % (
                what, name, "' or '".join(mapped_to))
        return "%s '%s' is not one of the mapped target columns." % (what, name)

    errors = []
    if pk_column:
        err = problem(pk_column, "Primary key column")
        if err:
            errors.append(err)
    unique = []
    for name in dedupe_columns:
        if name not in unique:
            unique.append(name)
    for name in unique:
        err = problem(name, "Natural-key column")
        if err:
            errors.append(err)
    if errors:
        errors.append("Mapped target columns: %s" % ", ".join(targets))
    return errors, unique


class TargetAssignmentDialog(tk.Toplevel):
    """Add/edit one target assignment within a job: which target profile,
    which table, the field mapping, and the pk/dedupe strategy."""

    def __init__(self, parent, source_columns, existing=None):
        super().__init__(parent)
        self.title("Target Assignment")
        self.geometry("720x560")
        self.transient(parent)
        self.result = None
        self.source_columns = source_columns

        targets = config_manager.list_targets()
        self._targets_by_label = {}
        labels = []
        for t in targets:
            label = "%s (%s)" % (t["name"], DB_TYPE_LABELS.get(t["type"], t["type"]))
            labels.append(label)
            self._targets_by_label[label] = t

        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")

        ttk.Label(top, text="Target connection").grid(row=0, column=0, sticky="w")
        self.var_target_label = tk.StringVar()
        self.target_combo = ttk.Combobox(top, textvariable=self.var_target_label, values=labels, state="readonly", width=35)
        self.target_combo.grid(row=0, column=1, sticky="we", padx=6)
        self.target_combo.bind("<<ComboboxSelected>>", lambda e: self._on_target_change())

        ttk.Label(top, text="Target table").grid(row=1, column=0, sticky="w")
        self.var_table = tk.StringVar()
        self.table_combo = ttk.Combobox(top, textvariable=self.var_table, width=35)
        self.table_combo.grid(row=1, column=1, sticky="we", padx=6)
        # Fetches the target table's real columns automatically as soon as a table
        # is picked/typed, so "Target column" dropdowns show actual target fields
        # without the user having to remember a separate manual step.
        self.table_combo.bind("<<ComboboxSelected>>", lambda e: self._load_existing_columns(silent=True))
        self.table_combo.bind("<FocusOut>", lambda e: self._load_existing_columns(silent=True))
        ttk.Button(top, text="Load Tables", command=self._load_tables).grid(row=1, column=2, padx=4)
        ttk.Button(top, text="Use Existing Columns",
                   command=lambda: self._load_existing_columns(silent=False)).grid(row=1, column=3, padx=4)

        self.var_create_if_missing = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="Create table automatically if it doesn't exist",
                        variable=self.var_create_if_missing).grid(row=2, column=1, sticky="w", pady=(4, 0))

        top.columnconfigure(1, weight=1)

        mid = ttk.Frame(self, padding=(10, 4))
        mid.pack(fill="both", expand=True)
        ttk.Label(mid, text="Field mapping", font=("Segoe UI", 10, "bold")).pack(anchor="w")

        self._db_type = targets[0]["type"] if targets else "postgresql"
        self.mapping_editor = MappingEditor(mid, self._db_type, source_columns,
                                             existing_mapping=(existing or {}).get("mapping"))
        self.mapping_editor.pack(fill="both", expand=True, pady=4)

        bottom = ttk.Frame(self, padding=10)
        bottom.pack(fill="x")
        ttk.Label(bottom, text="Primary key column (blank = dedupe by natural key)").grid(row=0, column=0, sticky="w")
        self.var_pk = tk.StringVar()
        self.pk_combo = ttk.Combobox(bottom, textvariable=self.var_pk, width=25)
        self.pk_combo.grid(row=0, column=1, sticky="w", padx=6)

        ttk.Label(bottom, text="Natural-key columns for dedupe (comma-separated, used when no PK)").grid(row=1, column=0, sticky="w")
        self.var_dedupe = tk.StringVar()
        ttk.Entry(bottom, textvariable=self.var_dedupe, width=40).grid(row=1, column=1, sticky="w", padx=6)

        btns = ttk.Frame(self, padding=10)
        btns.pack(fill="x")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right", padx=4)
        ttk.Button(btns, text="Save Target", command=self._save).pack(side="right", padx=4)

        if existing:
            self._preload(existing, targets)

        self.grab_set()
        self.wait_window()

    def _preload(self, existing, targets):
        t = next((t for t in targets if t["id"] == existing["target_id"]), None)
        if t:
            label = "%s (%s)" % (t["name"], DB_TYPE_LABELS.get(t["type"], t["type"]))
            self.var_target_label.set(label)
        self.var_table.set(existing.get("table", ""))
        self.var_create_if_missing.set(existing.get("create_if_missing", True))
        self.var_pk.set(existing.get("pk_column") or "")
        self.var_dedupe.set(", ".join(existing.get("dedupe_columns") or []))
        if t and existing.get("table"):
            self._load_existing_columns(silent=True)

    def _selected_target(self):
        return self._targets_by_label.get(self.var_target_label.get())

    def _on_target_change(self):
        t = self._selected_target()
        if t:
            self._db_type = t["type"]

    def _load_tables(self):
        t = self._selected_target()
        if not t:
            messagebox.showerror("No target selected", "Choose a target connection first.", parent=self)
            return

        def work():
            try:
                info = config_manager.target_with_password(t["id"])
                adapter = get_adapter(t["type"])
                tables = adapter.list_tables(info)
                self.after(0, lambda: self.table_combo.configure(values=tables))
            except Exception as e:  # noqa: BLE001
                self.after(0, lambda e=e: messagebox.showerror("Error listing tables", str(e), parent=self))

        threading.Thread(target=work, daemon=True).start()

    def _load_existing_columns(self, silent=False):
        t = self._selected_target()
        table = self.var_table.get().strip()
        if not t or not table:
            if not silent:
                messagebox.showerror("Missing info", "Choose a target connection and table first.", parent=self)
            return

        def work():
            try:
                info = config_manager.target_with_password(t["id"])
                adapter = get_adapter(t["type"])
                if not adapter.table_exists(info, table):
                    if not silent:
                        self.after(0, lambda: messagebox.showinfo(
                            "Table not found",
                            "Table '%s' doesn't exist yet on this target. It will be created "
                            "automatically from the mapping below if 'Create table automatically' "
                            "is checked." % table, parent=self))
                    return
                cols = adapter.get_columns(info, table)
                self.after(0, lambda: self._apply_existing_columns(cols))
            except Exception as e:  # noqa: BLE001
                if not silent:
                    self.after(0, lambda e=e: messagebox.showerror("Error reading columns", str(e), parent=self))

        threading.Thread(target=work, daemon=True).start()

        threading.Thread(target=work, daemon=True).start()

    def _apply_existing_columns(self, cols):
        self.mapping_editor.set_existing_target_columns(cols)
        names = [c[0] for c in cols]
        self.pk_combo.configure(values=names)

    def _save(self):
        t = self._selected_target()
        table = self.var_table.get().strip()
        if not t or not table:
            messagebox.showerror("Missing info", "Choose a target connection and table.", parent=self)
            return
        mapping = self.mapping_editor.get_mapping()
        if not mapping:
            messagebox.showerror("No fields mapped", "Map at least one field.", parent=self)
            return
        dedupe = [c.strip() for c in self.var_dedupe.get().split(",") if c.strip()]
        pk = self.var_pk.get().strip()
        errors, dedupe = check_key_columns(mapping, pk, dedupe)
        if errors:
            messagebox.showerror(
                "Check the key columns",
                "Primary key and natural-key columns must be TARGET column names that are mapped "
                "above.\n\n" + "\n\n".join(errors), parent=self)
            return
        if not pk and not dedupe and not messagebox.askyesno(
            "No duplicate key set",
            "Neither a primary key column nor natural-key columns are set, so a row counts as a "
            "duplicate only if EVERY mapped column matches. A row whose values changed, or that "
            "has an empty value, would be inserted again.\n\nSave anyway?",
            icon="warning", parent=self,
        ):
            return
        self.result = {
            "target_id": t["id"],
            "table": table,
            "create_if_missing": self.var_create_if_missing.get(),
            "pk_column": self.var_pk.get().strip() or None,
            "dedupe_columns": dedupe or None,
            "mapping": mapping,
        }
        self.destroy()
