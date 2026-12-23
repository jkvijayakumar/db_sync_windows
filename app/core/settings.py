"""Small machine-wide preferences in config/settings.json (shared by the
Manager, the in-app updater and install.ps1 / apply_update.ps1).

Keys:
  auto_start (bool, default True) - register DbSyncService with Automatic
      start (comes up with Windows) instead of Manual.
"""
import os

from app.constants import CONFIG_DIR
from app.core import atomic_io

SETTINGS_FILE = os.path.join(CONFIG_DIR, "settings.json")

DEFAULTS = {"auto_start": True}


def load():
    data = atomic_io.read_json(SETTINGS_FILE)
    if not isinstance(data, dict):
        data = {}
    merged = dict(DEFAULTS)
    merged.update(data)
    return merged


def get(key):
    return load().get(key, DEFAULTS.get(key))


def set(key, value):  # noqa: A001 - module-level API, mirrors get()
    data = load()
    data[key] = value
    atomic_io.write_json(SETTINGS_FILE, data)


def auto_start_enabled():
    return bool(get("auto_start"))
