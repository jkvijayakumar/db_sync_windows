"""Password encryption using Windows DPAPI (machine scope).

Machine scope (not user scope) is used deliberately: the Windows Service can
run under LocalSystem or a different account than the GUI user who entered
the password, so we need any local account on this machine to be able to
decrypt it. This means secrets are NOT portable between machines - each
machine encrypts its own config/jobs.json independently.
"""
import base64

try:
    import win32crypt

    _HAS_DPAPI = True
except ImportError:  # pragma: no cover - non-Windows fallback for editing/testing
    _HAS_DPAPI = False

_ENTROPY = b"db_sync_manager_v1"
_PREFIX = "dpapi:"


def encrypt(plaintext):
    if plaintext is None:
        return ""
    if not _HAS_DPAPI:
        # Fallback so the app is at least importable off Windows; not secure.
        return _PREFIX + base64.b64encode(plaintext.encode("utf-8")).decode("ascii")
    blob = win32crypt.CryptProtectData(
        plaintext.encode("utf-8"), "db_sync", _ENTROPY, None, None, 0x4  # CRYPTPROTECT_LOCAL_MACHINE
    )
    return _PREFIX + base64.b64encode(blob).decode("ascii")


def decrypt(ciphertext):
    if not ciphertext:
        return ""
    if not ciphertext.startswith(_PREFIX):
        # Legacy / plaintext value - return as-is.
        return ciphertext
    raw = base64.b64decode(ciphertext[len(_PREFIX):])
    if not _HAS_DPAPI:
        return raw.decode("utf-8")
    _, data = win32crypt.CryptUnprotectData(raw, _ENTROPY, None, None, 0x4)
    return data.decode("utf-8")
