# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Signing in with Google or GitHub, session tokens and rate limits."""
import base64
import hashlib
import os
import secrets
import time
from urllib.parse import urlencode

import httpx

SESSION_DAYS = 90

# Only enough to tell one person from another and suggest a username: no email.
PROVIDERS = {
    "google": {"name": "Google", "scope": "openid profile",
               "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
               "token": "https://oauth2.googleapis.com/token",
               "profile": "https://openidconnect.googleapis.com/v1/userinfo",
               "subject": "sub", "suggest": "given_name"},
    "github": {"name": "GitHub", "scope": "",
               "authorize": "https://github.com/login/oauth/authorize",
               "token": "https://github.com/login/oauth/access_token",
               "profile": "https://api.github.com/user",
               "subject": "id", "suggest": "login"},
}


def configured(env=os.environ) -> dict:
    """The providers whose client ID and secret have both been set."""
    out = {}
    for key, provider in PROVIDERS.items():
        client, secret = env.get(f"{key.upper()}_CLIENT_ID"), env.get(f"{key.upper()}_CLIENT_SECRET")
        if client and secret:
            out[key] = dict(provider, client_id=client, client_secret=secret)
    return out


def authorize_url(provider: dict, redirect: str, state: str, verifier: str) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = {"client_id": provider["client_id"], "redirect_uri": redirect, "response_type": "code",
             "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}
    if provider["scope"]:
        query["scope"] = provider["scope"]
    return provider["authorize"] + "?" + urlencode(query)


def identify(provider: dict, code: str, redirect: str, verifier: str, transport=None) -> tuple[str, str]:
    """Trades the code for the person's id at the provider and a name to suggest."""
    with httpx.Client(timeout=15, transport=transport, headers={"Accept": "application/json"}) as http:
        token = http.post(provider["token"], data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect, "code_verifier": verifier,
            "client_id": provider["client_id"], "client_secret": provider["client_secret"]}).raise_for_status().json()
        profile = http.get(provider["profile"], headers={"Authorization": "Bearer " + token["access_token"]}
                           ).raise_for_status().json()
    return str(profile[provider["subject"]]), str(profile.get(provider["suggest"]) or "")


def new_token() -> str:
    return secrets.token_urlsafe(32)


def digest(token: str) -> str:
    """What the database keeps, so a copy of it can't be used to sign in."""
    return hashlib.sha256(token.encode()).hexdigest()


class Throttle:
    """At most `limit` uses per key in `window` seconds."""

    def __init__(self, limit=10, window=900):
        self.limit, self.window, self.uses = limit, window, {}

    def allow(self, key) -> bool:
        recent = [t for t in self.uses.get(key, []) if t > time.monotonic() - self.window]
        if len(self.uses) > 10000:  # never let the list grow without bound
            self.uses.clear()
        self.uses[key] = recent
        if len(recent) >= self.limit:
            return False
        recent.append(time.monotonic())
        return True
