"""ONE-TIME setup tool for the vendor. Generates the Ed25519 signing
keypair used to issue licenses.

Run this ONCE, ever (per product line). It writes:
  - licensing/private_key.pem   KEEP THIS SECRET. Never send it to anyone,
                                 never put it on a customer machine, never
                                 commit it anywhere public. Back it up
                                 somewhere safe and private - if you lose
                                 it, you cannot issue new licenses (old
                                 licenses already handed out keep working,
                                 since verification only needs the public
                                 key baked into the app).
  - licensing/public_key.pem     Safe to be public. This is what needs to
                                 be pasted into app/core/license_manager.py
                                 (PUBLIC_KEY_PEM constant) before building
                                 the customer-facing EXEs.

If licensing/private_key.pem already exists, this script refuses to
overwrite it (regenerating would invalidate every license you've already
issued).
"""
import os

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

HERE = os.path.dirname(os.path.abspath(__file__))
PRIVATE_KEY_PATH = os.path.join(HERE, "private_key.pem")
PUBLIC_KEY_PATH = os.path.join(HERE, "public_key.pem")


def main():
    if os.path.exists(PRIVATE_KEY_PATH):
        print("A private key already exists at %s" % PRIVATE_KEY_PATH)
        print("Refusing to overwrite it - doing so would invalidate every license already issued.")
        return

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()

    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    with open(PRIVATE_KEY_PATH, "wb") as f:
        f.write(private_pem)
    with open(PUBLIC_KEY_PATH, "wb") as f:
        f.write(public_pem)

    print("Generated new signing keypair:")
    print("  Private key: %s  (KEEP SECRET, back it up safely)" % PRIVATE_KEY_PATH)
    print("  Public key : %s  (paste into app/core/license_manager.py)" % PUBLIC_KEY_PATH)
    print()
    print("Public key PEM (copy this into PUBLIC_KEY_PEM in app/core/license_manager.py):")
    print()
    print(public_pem.decode("ascii"))


if __name__ == "__main__":
    main()
