import tkinter as tk
from tkinter import ttk

from app.constants import APP_NAME, APP_VERSION
from app.gui.about_tab import AboutTab
from app.gui.build_tab import BuildTab
from app.gui.error_handling import install_error_reporting
from app.gui.failed_log_tab import FailedLogTab
from app.gui.jobs_tab import JobsTab
from app.gui.monitor_tab import MonitorTab
from app.gui.resync_tab import ResyncTab
from app.gui.source_tab import SourceTab
from app.gui.target_tab import TargetTab
from app.gui.widgets import ScrollableFrame

DEFAULT_SIZE = (900, 680)
MIN_SIZE = (760, 520)


class MainWindow(tk.Tk):
    def __init__(self):
        super().__init__()
        install_error_reporting(self)
        self.title("%s v%s" % (APP_NAME, APP_VERSION))
        self._fit_to_screen()

        try:
            style = ttk.Style(self)
            if "vista" in style.theme_names():
                style.theme_use("vista")
            elif "clam" in style.theme_names():
                style.theme_use("clam")
        except Exception:
            pass

        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True)

        source_tab = SourceTab(notebook)
        target_tab = TargetTab(notebook)
        jobs_tab = JobsTab(notebook)
        monitor_tab = MonitorTab(notebook)
        failed_tab = FailedLogTab(notebook)

        # Tabs whose content is taller than a small screen get their own
        # scrollable canvas. A ttk.Notebook otherwise sizes itself to its
        # tallest tab and clips content off-window.
        resync_scroll = ScrollableFrame(notebook)
        resync_tab = ResyncTab(resync_scroll.body)
        resync_tab.pack(fill="both", expand=True)

        def reload_all():
            for tab in (source_tab, target_tab, jobs_tab, resync_tab, about_tab):
                if hasattr(tab, "refresh"):
                    tab.refresh()

        build_scroll = ScrollableFrame(notebook)
        build_tab = BuildTab(build_scroll.body, on_config_imported=reload_all)
        build_tab.pack(fill="both", expand=True)
        about_tab = AboutTab(notebook)

        notebook.add(source_tab, text="Source")
        notebook.add(target_tab, text="Target")
        notebook.add(jobs_tab, text="Jobs / Mapping")
        notebook.add(resync_scroll, text="Resync")
        notebook.add(monitor_tab, text="Live Monitor")
        notebook.add(failed_tab, text="Failed Log")
        notebook.add(build_scroll, text="Build & Install")
        notebook.add(about_tab, text="About / Contact")

        refreshers = {
            str(source_tab): source_tab, str(target_tab): target_tab, str(jobs_tab): jobs_tab,
            str(resync_scroll): resync_tab, str(failed_tab): failed_tab, str(about_tab): about_tab,
        }

        def on_tab_changed(event):
            tab = refreshers.get(notebook.select())
            if tab is not None and hasattr(tab, "refresh"):
                tab.refresh()

        notebook.bind("<<NotebookTabChanged>>", on_tab_changed)

    def _fit_to_screen(self):
        """Never open larger than the actual screen (minus taskbar room)."""
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(DEFAULT_SIZE[0], sw - 40)
        h = min(DEFAULT_SIZE[1], sh - 80)
        self.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 3)))
        self.minsize(min(MIN_SIZE[0], w), min(MIN_SIZE[1], h))
        self.maxsize(sw, sh)


def main():
    app = MainWindow()
    app.mainloop()


if __name__ == "__main__":
    main()
