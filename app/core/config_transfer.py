"""Export / import the whole configuration (sources, targets, jobs) to move
it to another machine.

Normal config storage encrypts passwords with machine-scoped DPAPI, which
can't be decrypted anywhere else - by design. An export therefore decrypts
the passwords and re-encrypts the WHOLE config with a key derived from a
user-chosen passphrase (PBKDF2-HMAC-SHA256, random salt, AES-256-GCM).
Import asks for that passphrase and re-encrypts each password with THIS
machine's DPAPI before saving.
"""
import base64
import copy
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from app.core import config_manager, crypto

FORMAT = "dbsync-config-export"
VERSION = 1
ITERATIONS = 600_000
MIN_PASSPHRASE = 6


class TransferError(Exception):
    pass


def _derive_key(passphrase, salt, iterations):
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
    return kdf.derive(passphrase.encode("utf-8"))


def export_config(path, passphrase):
    if len(passphrase or "") < MIN_PASSPHRASE:
        raise TransferError("Passphrase must be at least %d characters." % MIN_PASSPHRASE)
    data = copy.deepcopy(config_manager.load())
    for section in ("sources", "targets"):
        for profile in data.get(section, []):
            profile["password"] = crypto.decrypt(profile.get("password", ""))
            profile.pop("_encrypted", None)
    plaintext = json.dumps(data, default=str).encode("utf-8")

    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _derive_key(passphrase, salt, ITERATIONS)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, FORMAT.encode("ascii"))
    envelope = {
        "format": FORMAT,
        "version": VERSION,
        "kdf": "pbkdf2-sha256",
        "iterations": ITERATIONS,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "data": base64.b64encode(ciphertext).decode("ascii"),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(envelope, f, indent=2)
    return {k: len(data.get(k, [])) for k in ("sources", "targets", "jobs")}


def read_export(path, passphrase):
    """Decrypts an export file. Returns the plain config dict (passwords in
    plain text, in memory only)."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            envelope = json.load(f)
    except (OSError, ValueError) as e:
        raise TransferError("Could not read the file: %s" % e)
    if not isinstance(envelope, dict) or envelope.get("format") != FORMAT:
        raise TransferError("This is not a DB Sync configuration export file.")
    if envelope.get("version", 0) > VERSION:
        raise TransferError("This export was made by a newer version of DB Sync - update this app first.")
    try:
        salt = base64.b64decode(envelope["salt"])
        nonce = base64.b64decode(envelope["nonce"])
        ciphertext = base64.b64decode(envelope["data"])
        key = _derive_key(passphrase or "", salt, int(envelope["iterations"]))
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, FORMAT.encode("ascii"))
    except InvalidTag:
        raise TransferError("Wrong passphrase (or the file has been modified).")
    except (KeyError, ValueError) as e:
        raise TransferError("The export file is damaged: %s" % e)
    data = json.loads(plaintext.decode("utf-8"))
    for key_name in ("sources", "targets", "jobs"):
        data.setdefault(key_name, [])
    return data


def summarize(data):
    return {k: len(data.get(k, [])) for k in ("sources", "targets", "jobs")}


def apply_import(data):
    """Replaces the current configuration with `data` (from read_export),
    re-encrypting passwords with this machine's DPAPI."""
    data = copy.deepcopy(data)
    for section in ("sources", "targets"):
        for profile in data.get(section, []):
            profile["password"] = crypto.encrypt(profile.get("password") or "")
            profile["_encrypted"] = True
    config_manager.save(data)
