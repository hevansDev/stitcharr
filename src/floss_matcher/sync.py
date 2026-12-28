# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""The apps' side of an optional account. Kept free of GUI imports so it can be tested.

Nothing here runs until someone signs in. No password ever reaches the app:
it shows a code, its owner approves that code in their browser, and the app
receives a session token, kept in account.json beside the stash.
"""
import base64
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from floss_matcher import i18n, library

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
        headers = {"X-Stitcharr": "1", "Content-Type": "application/json", "User-Agent": "Stitcharr", "Accept-Language": i18n.current}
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
                raise SyncError(i18n.t("error.signed_out_sync")) from exc
            try:
                detail = json.loads(exc.read())["detail"]
            except Exception:
                detail = i18n.t("error.server_answered", code=exc.code)
            raise SyncError(i18n.t("error.sync", reason=detail)) from exc
        except (OSError, ValueError) as exc:
            raise SyncError(i18n.t("error.offline_changes")) from exc

    def request(self, method, path, body=None, raw=False):
        """A request the page asked for, sent with this device's sign-in. Returns (status, data);
        status 0 means the server wasn't reached."""
        if method not in ("GET", "POST", "PUT", "DELETE") or not re.fullmatch(r"/api/[A-Za-z0-9_/%?=&.,|:+-]*", str(path)) or ".." in path:
            return 400, {"detail": i18n.t("error.request_refused")}
        headers = {"X-Stitcharr": "1", "User-Agent": "Stitcharr", "Accept-Language": i18n.current}
        if self.token:
            headers["Cookie"] = f"stitcharr={self.token}"
        data = None
        if raw:
            data = base64.b64decode(body or "")
        elif body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        request = urllib.request.Request(self.server + path, data=data, headers=headers, method=method)
        try:
            context = _context() if self.server.startswith("https:") else None
            with urllib.request.urlopen(request, timeout=60, context=context) as response:
                content, kind = response.read(), response.headers.get_content_type()
                status = response.status
        except urllib.error.HTTPError as exc:
            content, kind, status = exc.read(), exc.headers.get_content_type(), exc.code
            if status == 401 and self.token:
                self.sign_out_locally()
        except (OSError, ValueError):
            return 0, {}
        if kind.startswith("image/"):
            return status, {"uri": f"data:{kind};base64," + base64.b64encode(content).decode()}
        try:
            return status, json.loads(content or b"{}")
        except ValueError:
            return status, {}

    def _bytes(self, method, path, data=None) -> bytes:
        headers = {"X-Stitcharr": "1", "User-Agent": "Stitcharr", "Accept-Language": i18n.current, "Cookie": f"stitcharr={self.token}"}
        request = urllib.request.Request(self.server + path, data=data, headers=headers, method=method)
        try:
            context = _context() if self.server.startswith("https:") else None
            with urllib.request.urlopen(request, timeout=300, context=context) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read())["detail"]
            except Exception:
                detail = i18n.t("error.server_answered", code=exc.code)
            raise SyncError(i18n.t("error.sync_pattern", reason=detail)) from exc
        except OSError as exc:
            raise SyncError(i18n.t("error.offline_patterns")) from exc

    def sync_patterns(self, root) -> dict:
        """Brings this device's patterns and the account's into line. Returns
        {"changed": whether the list changed, "progress": [(id, sent, merged), …]}. The caller writes
        the progress, then calls remember_patterns with what each pattern now has on this device."""
        root = Path(root)
        kept = self._read("pattern-sync.json")
        same = kept.get("server") == self.server and kept.get("username") == self.username
        base = kept.get("patterns", {}) if same else {}
        theirs = {p["id"] for p in json.loads(self._bytes("GET", "/api/patterns"))}
        mine = library.pattern_ids(root)
        changed, progress = False, []
        for i in sorted(theirs | mine):
            if not i.isdigit():
                continue
            if i in base and i not in mine and i in theirs and root.is_dir():  # deleted here
                self._bytes("DELETE", f"/api/patterns/{i}")
                continue
            if i in base and i not in theirs and i in mine:  # deleted elsewhere: kept aside, not destroyed
                trash = root.parent / "patterns-removed"
                trash.mkdir(exist_ok=True)
                (root / i).rename(trash / f"{i}-{int(time.time())}")
                changed = True
                continue
            if i not in theirs:
                self._bytes("PUT", f"/api/patterns/{i}/bundle", library.pack(root, i))
            elif i not in mine:
                library.unpack(root, i, self._bytes("GET", f"/api/patterns/{i}/bundle"))
                changed = True
            sent = library.progress_of(root, i)
            answer = self._bytes("POST", f"/api/patterns/{i}/sync",
                                 json.dumps({"base": base.get(i), "progress": sent}).encode())
            progress.append((i, sent, json.loads(answer)["progress"]))
        return {"changed": changed, "progress": progress}

    def remember_patterns(self, patterns) -> None:
        self._write("pattern-sync.json", {"server": self.server, "username": self.username, "patterns": patterns})

    def rename(self, username) -> None:
        """The account was renamed from this device: keep what it last synced under the new name."""
        if not self.token or not re.fullmatch(r"[a-z0-9_]{1,30}", str(username)):
            return
        kept = self._read("sync-base.json")
        if kept.get("username") == self.username:
            self._write("sync-base.json", dict(kept, username=username))
        seen = self._read("pattern-sync.json")
        if seen.get("username") == self.username:
            self._write("pattern-sync.json", dict(seen, username=username))
        self.username = username
        self._write("account.json", {"server": self.server, "token": self.token, "username": username})

    def start_link(self) -> dict:
        """{"secret", "code", "url"}: open the url, show the code, then poll with the secret."""
        link = self._call("/api/device", {})
        if not str(link.get("url", "")).startswith(self.server + "/link/"):
            raise SyncError(i18n.t("error.bad_sign_in_address"))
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
