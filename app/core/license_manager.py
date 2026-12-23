"""Machine-locked licensing.

How it works:
  - Every machine has a fingerprint (get_machine_id()) built from hardware/
    OS identifiers that don't change on reboot but DO change if the whole
    folder is copied to a different PC.
  - A license file (config/license.lic) contains that fingerprint plus a
    customer name, signed with an Ed25519 PRIVATE key that never leaves the
    vendor's machine (see licensing/issue_license.py, which is NOT shipped
    to customers).
  - This module only ever holds the matching PUBLIC key, which can verify
    a signature but cannot forge one. So even a fully decompiled copy of
    this app cannot mint a valid license.lic for a machine it wasn't
    issued to.
"""
import hashlib
import json
import os
import winreg

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives import serialization

from app.constants import CONFIG_DIR

LICENSE_PATH = os.path.join(CONFIG_DIR, "license.lic")

# Public half of the vendor's signing key. Safe to ship - it can only be
# used to VERIFY a license, never to create one. Generated once by
# licensing/keygen.py; the matching private key is kept offline by the
# vendor and used only by licensing/issue_license.py.
PUBLIC_KEY_PEM = b"""-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAiQ08hghnaO1D8C3fn+8hr2FlZ2JOU2O16KDTroLYmvQ=
-----END PUBLIC KEY-----
"""


def _read_machine_guid():
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                              winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
        value, _ = winreg.QueryValueEx(key, "MachineGuid")
        return str(value)
    except OSError:
        return ""


def _wmi_value(wql_class, prop):
    try:
        import win32com.client
        wmi = win32com.client.GetObject("winmgmts:")
        for obj in wmi.InstancesOf(wql_class):
            val = getattr(obj, prop, None)
            if val:
                return str(val).strip()
    except Exception:  # noqa: BLE001
        pass
    return ""


def get_machine_id():
    """A stable-per-machine, unique-enough fingerprint. Not a security
    secret by itself - it's meant to be read out and shared with the
    vendor, so it's fine that it's derived from readable system info."""
    parts = [
        _read_machine_guid(),
        _wmi_value("Win32_ComputerSystemProduct", "UUID"),
        _wmi_value("Win32_BaseBoard", "SerialNumber"),
    ]
    raw = "|".join(parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest().upper()
    short = digest[:20]
    return "-".join(short[i:i + 4] for i in range(0, len(short), 4))


def _canonical_payload(data):
    fields = {k: v for k, v in data.items() if k != "signature"}
    return json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _public_key():
    return serialization.load_pem_public_key(PUBLIC_KEY_PEM)


def verify_license(path=None):
    """Returns (ok: bool, info: dict). info contains either license details
    (customer, machine_id, issued_date) on success, or an 'error' message."""
    path = path or LICENSE_PATH
    if not os.path.exists(path):
        return False, {"error": "No license file found."}

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return False, {"error": "License file is unreadable: %s" % e}

    signature_b64 = data.get("signature")
    if not signature_b64:
        return False, {"error": "License file is missing its signature."}

    import base64
    try:
        signature = base64.b64decode(signature_b64)
    except Exception:  # noqa: BLE001
        return False, {"error": "License file signature is malformed."}

    try:
        _public_key().verify(signature, _canonical_payload(data))
    except InvalidSignature:
        return False, {"error": "License file signature is invalid (corrupted or not genuine)."}
    except Exception as e:  # noqa: BLE001
        return False, {"error": "Could not verify license: %s" % e}

    current_id = get_machine_id()
    licensed_id = data.get("machine_id")
    if licensed_id != current_id:
        return False, {
            "error": "This license was issued for a different machine.",
            "licensed_machine_id": licensed_id,
            "this_machine_id": current_id,
        }

    return True, {
        "customer": data.get("customer", ""),
        "machine_id": current_id,
        "issued_date": data.get("issued_date", ""),
        "product": data.get("product", ""),
    }


def install_license_file(source_path, dest_path=None):
    """Copies a received license.lic into place (config/license.lic)."""
    dest_path = dest_path or LICENSE_PATH
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    import shutil
    shutil.copy2(source_path, dest_path)
    return verify_license(dest_path)
