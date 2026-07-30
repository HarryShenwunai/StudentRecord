"""Password hashing with PBKDF2 (stdlib only)."""

from __future__ import annotations

import hashlib
import hmac
import os


_ITERATIONS = 200_000
_SALT_BYTES = 16
_DKLEN = 32


def hash_password(password: str) -> str:
    """Return ``pbkdf2$iterations$salt_hex$hash_hex``."""
    salt = os.urandom(_SALT_BYTES)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        _ITERATIONS,
        dklen=_DKLEN,
    )
    return "pbkdf2${0}${1}${2}".format(
        _ITERATIONS,
        salt.hex(),
        dk.hex(),
    )


def verify_password(password: str, stored: str) -> bool:
    """Constant-time verify against a stored hash string."""
    try:
        algo, iter_s, salt_hex, hash_hex = stored.split("$", 3)
    except ValueError:
        return False
    if algo != "pbkdf2":
        return False
    try:
        iterations = int(iter_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
        dklen=len(expected),
    )
    return hmac.compare_digest(dk, expected)
