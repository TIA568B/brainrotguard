"""PIN hashing with stdlib scrypt. Stored form: scrypt$N$r$p$salt_hex$hash_hex."""

import hashlib
import hmac
import secrets

_PREFIX = "scrypt$"
_N, _R, _P = 2 ** 14, 8, 1


def is_hashed(stored: str) -> bool:
    return bool(stored) and stored.startswith(_PREFIX)


def hash_pin(pin: str) -> str:
    """Return a salted scrypt hash of pin. Empty pin stays empty (means 'no PIN')."""
    if not pin:
        return ""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(pin.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"{_PREFIX}{_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def verify_pin(pin: str, stored: str) -> bool:
    """Check pin against a stored hash. Legacy plaintext values compare in constant time."""
    if not pin or not stored:
        return False
    if not is_hashed(stored):
        return hmac.compare_digest(pin.encode(), stored.encode())
    try:
        n, r, p, salt_hex, hash_hex = stored[len(_PREFIX):].split("$")
        digest = hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt_hex),
                                n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(digest, bytes.fromhex(hash_hex))
    except (ValueError, TypeError):
        return False
