"""Secrets for accounts: password hashes, agent tokens and link tokens.

ADR-012 (docs/decisions/adr-012-accounts.md): passwords use stdlib scrypt
(n=2**14, r=8, p=1, 16 byte salt) and the parameters are stored with the hash.
Agent tokens and invite links are high entropy, so the database keeps only
their SHA-256.

scrypt costs about 50 ms of CPU. Callers on the event loop run
`hash_password` and `verify_password` in a thread.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

__all__ = [
    "AGENT_TOKEN_PREFIX",
    "hash_password",
    "new_agent_token",
    "new_link_token",
    "token_hash",
    "verify_password",
]

AGENT_TOKEN_PREFIX = "aineg_"

_SCHEME = "scrypt"
_N = 2**14
_R = 8
_P = 1
_SALT_BYTES = 16
_KEY_BYTES = 32
# Upper bound on n read back from a stored hash, so a bad row cannot ask for
# gigabytes of memory.
_MAX_N = 2**20


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        maxmem=128 * r * (n + p + 2) + 1024 * 1024,
        dklen=_KEY_BYTES,
    )


def hash_password(password: str) -> str:
    """`scrypt$<n>$<r>$<p>$<salt hex>$<key hex>`, with a fresh salt."""
    salt = secrets.token_bytes(_SALT_BYTES)
    key = _scrypt(password, salt, _N, _R, _P)
    return f"{_SCHEME}${_N}${_R}${_P}${salt.hex()}${key.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """True if `password` matches `stored`. A malformed `stored` never matches."""
    try:
        scheme, n_text, r_text, p_text, salt_hex, key_hex = stored.split("$")
        n, r, p = int(n_text), int(r_text), int(p_text)
        salt, key = bytes.fromhex(salt_hex), bytes.fromhex(key_hex)
    except ValueError:
        return False
    if scheme != _SCHEME or not (1 < n <= _MAX_N) or r < 1 or p < 1 or not salt or not key:
        return False
    try:
        candidate = _scrypt(password, salt, n, r, p)
    except ValueError:
        return False
    return hmac.compare_digest(candidate, key)


def new_agent_token() -> str:
    """`aineg_` + 32 random bytes, URL-safe. Shown to the user once."""
    return AGENT_TOKEN_PREFIX + secrets.token_urlsafe(32)


def new_link_token() -> str:
    """Token for an invite or reset link. Shown to the admin once."""
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    """SHA-256 hex of a token: the only form the database stores."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
