# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Passwords, session tokens and a limit on guessing."""
import base64
import hashlib
import hmac
import secrets
import time

SESSION_DAYS = 30
_N, _R, _P = 2**14, 8, 1  # about 16 MB per check, which a Raspberry Pi can afford


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(key).decode()


def check_password(password: str, stored: str) -> bool:
    salt, key = (base64.b64decode(part) for part in stored.split("$"))
    return hmac.compare_digest(key, hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P))


def new_token() -> str:
    return secrets.token_urlsafe(32)


def digest(token: str) -> str:
    """What the database keeps, so a copy of it can't be used to sign in."""
    return hashlib.sha256(token.encode()).hexdigest()


class Throttle:
    """At most `limit` failures per key in `window` seconds."""

    def __init__(self, limit=10, window=900):
        self.limit, self.window, self.fails = limit, window, {}

    def blocked(self, key) -> bool:
        recent = [t for t in self.fails.get(key, []) if t > time.monotonic() - self.window]
        self.fails[key] = recent
        return len(recent) >= self.limit

    def fail(self, key) -> None:
        if len(self.fails) > 10000:  # never let guesses grow without bound
            self.fails.clear()
        self.fails.setdefault(key, []).append(time.monotonic())
