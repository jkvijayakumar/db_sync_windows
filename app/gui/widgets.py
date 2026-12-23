"""Small shared Tk/ttk helpers used across tabs."""
import tkinter as tk
from tkinter import ttk


class ScrollableFrame(ttk.Frame):
    """A vertically scrollable frame - use .body as the parent for content."""

    # One app-wide wheel handler, installed once, that scrolls whichever
    # ScrollableFrame is under the mouse. Previously every instance did
    # bind_all(add="+") and never unbound it, so after a dialog holding one
    # was closed, the next wheel event called yview on a destroyed canvas
    # ("TclError: invalid command name ...!canvas").

    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        canvas = tk.Canvas(self, borderwidth=0, highlightthickness=0)
        vbar = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        self.body = ttk.Frame(canvas)
        self.canvas = canvas

        self.body.bind(
            "<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        win = canvas.create_window((0, 0), window=self.body, anchor="nw")
        # Body follows the canvas width so fill="x" children stretch normally.
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        canvas.configure(yscrollcommand=vbar.set)

        canvas.pack(side="left", fill="both", expand=True)
        vbar.pack(side="right", fill="y")

        # Registered via the root (not self): Tk deletes a callback when the
        # widget that registered it is destroyed, so binding from a dialog's
        # frame would break the wheel app-wide once that dialog closes.
        root = self._root()
        if not getattr(root, "_dbsync_wheel_installed", False):
            root.bind_all("<MouseWheel>", ScrollableFrame._on_mousewheel)
            root._dbsync_wheel_installed = True

    @staticmethod
    def _on_mousewheel(event):
        try:
            w = event.widget.winfo_containing(event.x_root, event.y_root)
        except (tk.TclError, AttributeError, KeyError):
            return
        # Walk up from the widget under the pointer to the nearest
        # ScrollableFrame (innermost wins for nested ones).
        while w is not None:
            if isinstance(w, ScrollableFrame):
                try:
                    if w.canvas.winfo_exists():
                        w.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
                except tk.TclError:
                    pass
                return
            w = getattr(w, "master", None)


def labeled_entry(parent, row, label, var, col=0, width=30, show=None):
    ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=4, pady=3)
    entry = ttk.Entry(parent, textvariable=var, width=width, show=show or "")
    entry.grid(row=row, column=col + 1, sticky="we", padx=4, pady=3)
    return entry


def center_window(win, width, height):
    win.update_idletasks()
    x = (win.winfo_screenwidth() // 2) - (width // 2)
    y = (win.winfo_screenheight() // 2) - (height // 2)
    win.geometry("%dx%d+%d+%d" % (width, height, x, y))


class Toast:
    """Non-blocking status line helper - set_status(widget, text, kind)."""

    COLORS = {"info": "#1a5", "error": "#c33", "warn": "#c80"}

    @staticmethod
    def set(label, text, kind="info"):
        label.configure(text=text, foreground=Toast.COLORS.get(kind, "#333"))
