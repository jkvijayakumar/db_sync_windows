"""Simple polling 'tail -f' for the live Monitor tab. Runs in a background
thread and pushes new lines into a queue.Queue that the GUI drains on its
Tk event loop via .after(). Polling (not watchdog/inotify) keeps this
dependency-free and robust to log rotation.
"""
import os
import queue
import threading
import time


class LogTailer:
    def __init__(self, path, poll_interval=0.5):
        self.path = path
        self.poll_interval = poll_interval
        self.queue = queue.Queue()
        self._stop = threading.Event()
        self._thread = None
        self._inode_size = None

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        pos = 0
        last_size = -1
        if os.path.exists(self.path):
            pos = max(0, os.path.getsize(self.path) - 20000)  # start near the tail
        while not self._stop.is_set():
            try:
                if not os.path.exists(self.path):
                    time.sleep(self.poll_interval)
                    continue
                size = os.path.getsize(self.path)
                if size < last_size:
                    # File was rotated/truncated.
                    pos = 0
                last_size = size
                if size > pos:
                    with open(self.path, "r", encoding="utf-8", errors="replace") as f:
                        f.seek(pos)
                        chunk = f.read()
                        pos = f.tell()
                    for line in chunk.splitlines():
                        self.queue.put(line)
            except Exception as e:  # noqa: BLE001
                self.queue.put("[monitor] error reading log: %s" % e)
            time.sleep(self.poll_interval)

    def drain(self, max_lines=500):
        lines = []
        try:
            for _ in range(max_lines):
                lines.append(self.queue.get_nowait())
        except queue.Empty:
            pass
        return lines
