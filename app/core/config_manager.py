"""Loads/saves config/jobs.json - the single source of truth shared by the
GUI (Manager) and the Windows Service. Passwords are stored encrypted on
disk (see crypto.py) and only decrypted in memory when a connection needs
to be opened.
"""
import json
import threading
import uuid

from app.constants import JOBS_FILE
from app.core import atomic_io, crypto

_lock = threading.Lock()

_DEFAULT = {"sources": [], "targets": [], "jobs": []}


def new_id():
    return uuid.uuid4().hex[:12]


def _read_raw():
    data = atomic_io.read_json(JOBS_FILE)
    if not isinstance(data, dict):
        data = json.loads(json.dumps(_DEFAULT))
    for key in _DEFAULT:
        data.setdefault(key, [])
    return data


def _write_raw(data):
    atomic_io.write_json(JOBS_FILE, data)


def load():
    with _lock:
        return _read_raw()


def save(data):
    with _lock:
        _write_raw(data)


# ---------------------------------------------------------------- sources --
def list_sources():
    return load()["sources"]


def get_source(source_id):
    for s in list_sources():
        if s["id"] == source_id:
            return s
    return None


def upsert_source(source):
    data = load()
    source = dict(source)
    if source.get("password") is not None and not source.get("_encrypted"):
        source["password"] = crypto.encrypt(source["password"])
    source["_encrypted"] = True
    if not source.get("id"):
        source["id"] = new_id()
    for i, s in enumerate(data["sources"]):
        if s["id"] == source["id"]:
            data["sources"][i] = source
            break
    else:
        data["sources"].append(source)
    save(data)
    return source


def delete_source(source_id):
    data = load()
    data["sources"] = [s for s in data["sources"] if s["id"] != source_id]
    save(data)


def source_with_password(source_id):
    """Returns a copy of the source profile with the password decrypted."""
    s = get_source(source_id)
    if not s:
        return None
    s = dict(s)
    s["password"] = crypto.decrypt(s.get("password", ""))
    return s


# ---------------------------------------------------------------- targets --
def list_targets():
    return load()["targets"]


def get_target(target_id):
    for t in list_targets():
        if t["id"] == target_id:
            return t
    return None


def upsert_target(target):
    data = load()
    target = dict(target)
    if target.get("password") is not None and not target.get("_encrypted"):
        target["password"] = crypto.encrypt(target["password"])
    target["_encrypted"] = True
    if not target.get("id"):
        target["id"] = new_id()
    for i, t in enumerate(data["targets"]):
        if t["id"] == target["id"]:
            data["targets"][i] = target
            break
    else:
        data["targets"].append(target)
    save(data)
    return target


def delete_target(target_id):
    data = load()
    data["targets"] = [t for t in data["targets"] if t["id"] != target_id]
    save(data)


def target_with_password(target_id):
    t = get_target(target_id)
    if not t:
        return None
    t = dict(t)
    t["password"] = crypto.decrypt(t.get("password", ""))
    return t


# ------------------------------------------------------------------ jobs --
def list_jobs():
    return load()["jobs"]


def get_job(job_id):
    for j in list_jobs():
        if j["id"] == job_id:
            return j
    return None


def upsert_job(job):
    data = load()
    job = dict(job)
    if not job.get("id"):
        job["id"] = new_id()
    for i, j in enumerate(data["jobs"]):
        if j["id"] == job["id"]:
            data["jobs"][i] = job
            break
    else:
        data["jobs"].append(job)
    save(data)
    return job


def update_job_state(job_id, state):
    """Saves ONLY the live-sync checkpoint (job["state"]) on a freshly read
    copy of the job, so a sync cycle never overwrites edits made in the GUI
    meanwhile. Resync progress deliberately lives in a separate file
    (see resync.py) and never passes through here."""
    with _lock:
        data = _read_raw()
        for j in data["jobs"]:
            if j["id"] == job_id:
                j["state"] = state
                break
        else:
            return
        _write_raw(data)


def delete_job(job_id):
    data = load()
    data["jobs"] = [j for j in data["jobs"] if j["id"] != job_id]
    save(data)


def set_job_enabled(job_id, enabled):
    data = load()
    for j in data["jobs"]:
        if j["id"] == job_id:
            j["enabled"] = enabled
    save(data)
