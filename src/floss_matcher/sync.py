# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""The apps' side of an optional account. Kept free of GUI imports so it can be tested.

Nothing here runs until someone signs in. No password ever reaches the app:
it shows a code, its owner approves that code in their browser, and the app
receives a session token, kept in account.json beside the stash.
"""
import json
import os
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

SERVER = "https://stitcharr.com"


class SyncError(Exception):
    """Something to show the person, in words."""


def _context():
    try:
        import certifi  # packaged apps don't always find the system's certificates
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


class Account:
    def __init__(self, folder, server=None):
        self.folder = Path(folder)
        self.server = (server or os.environ.get("STITCHARR_SERVER") or SERVER).rstrip("/")
        where = urlparse(self.server)
        if where.scheme != "https" and where.hostname not in ("localhost", "127.0.0.1"):
            raise ValueError("the server address must start with https://")
        saved = self._read("account.json")
        saved = saved if saved.get("server") == self.server else {}
        self.token, self.username = saved.get("token"), saved.get("username")

    def _read(self, name) -> dict:
        try:
            value = json.loads((self.folder / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def _write(self, name, value) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / (name + ".tmp")
        tmp.touch(mode=0o600)  # the token is as good as a password
        tmp.write_text(json.dumps(value), encoding="utf-8")
        tmp.replace(self.folder / name)

    def _call(self, path, body=None) -> dict:
        headers = {"X-Stitcharr": "1", "Content-Type": "application/json", "User-Agent": "Stitcharr"}
        if self.token:
            headers["Cookie"] = f"stitcharr={self.token}"
        request = urllib.request.Request(self.server + path, data=None if body is None else json.dumps(body).encode(),
                                         headers=headers, method="POST")
        try:
            context = _context() if self.server.startswith("https:") else None
            with urllib.request.urlopen(request, timeout=30, context=context) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                self.sign_out_locally()
                raise SyncError("Signed out. Sign in again to carry on syncing.") from exc
            try:
                detail = json.loads(exc.read())["detail"]
            except Exception:
                detail = f"the server answered {exc.code}"
            raise SyncError(f"Couldn't sync: {detail}") from exc
        except (OSError, ValueError) as exc:
            raise SyncError("Couldn't reach stitcharr.com. Your changes are safe here and will sync later.") from exc

    def start_link(self) -> dict:
        """{"secret", "code", "url"}: open the url, show the code, then poll with the secret."""
        link = self._call("/api/device", {})
        if not str(link.get("url", "")).startswith(self.server + "/link/"):
            raise SyncError("The server sent an unexpected sign-in address.")
        return link

    def finish_link(self, secret) -> bool:
        """False while nobody has approved the code yet."""
        answer = self._call("/api/device/poll", {"secret": secret})
        if not answer.get("token"):
            return False
        self.token, self.username = answer["token"], answer["username"]
        self._write("account.json", {"server": self.server, "token": self.token, "username": self.username})
        return True

    def sync(self, state) -> dict:
        """Sends this device's stash. Returns {"state": merged, "changed": bool}. Call
        remember() with what both sides now agree on once it has been put in place."""
        kept = self._read("sync-base.json")
        same = kept.get("server") == self.server and kept.get("username") == self.username
        return self._call("/api/sync", {"base": kept.get("state") if same else None, "state": state})

    def remember(self, state) -> None:
        self._write("sync-base.json", {"server": self.server, "username": self.username, "state": state})

    def sign_out_locally(self) -> None:
        self.token = self.username = None
        (self.folder / "account.json").unlink(missing_ok=True)

    def sign_out(self) -> None:
        try:
            self._call("/api/logout", {})
        except SyncError:
            pass  # offline: forgetting the token here is what matters
        self.sign_out_locally()
