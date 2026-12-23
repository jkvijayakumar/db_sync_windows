"""Makes GUI errors visible instead of vanishing.

By default, an exception raised inside any Tkinter callback (button click,
combobox selection, etc.) is handled by Tk.report_callback_exception, whose
default implementation just prints a traceback to stderr. In a --windowed
PyInstaller build there is no console, so that traceback goes nowhere - the
dialog/window just silently closes or misbehaves with no visible cause.

install_error_reporting() overrides that on the root window so every such
error, from anywhere in the app (including child Toplevel dialogs, which
share the root's exception handler), is logged to the file AND shown to the
user with the full text instead of disappearing.
"""
import traceback
from tkinter import messagebox

from app.core.logger import get_logger

log = get_logger("gui")


def install_error_reporting(root):
    def report_callback_exception(exc, val, tb):
        text = "".join(traceback.format_exception(exc, val, tb))
        log.error("Unhandled GUI error:\n%s", text)
        try:
            messagebox.showerror(
                "Unexpected Error",
                "%s: %s\n\nFull details were written to the log file "
                "(Live Monitor tab, or the logs folder)." % (exc.__name__, val),
            )
        except Exception:  # noqa: BLE001 - never let the error handler itself crash the app
            pass

    root.report_callback_exception = report_callback_exception
