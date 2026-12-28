# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""The API and the web app. Everything a person owns is looked up by the signed-in
user's id, never by anything the browser says about who they are."""
import hashlib
import html
import io
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from floss_matcher.key_page import with_key_page
from floss_matcher import library
from floss_matcher.page import build_page
from floss_matcher.pdf_import import PdfImportError
from floss_matcher.store import EMPTY, merge, merge_progress, normalise

from stitcharr_server import auth, db

STATIC = Path(__file__).parent / "static"


def asset(name: str) -> str:
    """A file's address changes with its contents, so no cache in front of the server can serve an old one."""
    return f"/static/{name}?v={hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:12]}"
USERNAME = re.compile(r"[a-z0-9_]{3,20}")
THREAD = re.compile(r"(dmc|anchor|cosmo|madeira)\|[A-Za-z0-9 ]{1,12}")
MAX_STATE, MAX_PDF, MAX_PROGRESS, MAX_PATTERNS = 1_000_000, 30_000_000, 2_000_000, 50
COOKIE = "stitcharr"
MAX_PICTURE = 100_000
EVENTS = {"visit", "signin", "pdf"} | {"tab:" + t for t in (
    "match", "threads", "pattern", "palettes", "friends", "account")}
MAX_SHADES = 5000  # how many different own-colour entries are kept, so nobody can fill the disk
MAX_EXPORT = 25 * 1024 * 1024
MAX_BUNDLE = 40 * 1024 * 1024
MAX_FEEDBACK = 2000  # messages kept, so nobody can fill the disk
DETAILS = ("screen", "window", "browser", "theme", "signed_in", "threads", "palettes", "errors")
ACTIVE_DAYS = 30  # who is suggested as a friend
# Where signing in may go on to: approving an app's code, or an invitation.
THEN = re.compile(r"[A-Z0-9]{8}|[A-Za-z0-9_-]{43}")
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data:; font-src data:; connect-src 'self'; form-action 'self'; "
                               "base-uri 'none'; frame-ancestors 'none'",
}


def plain_page(body: str) -> str:
    """The small page for approving an app or an invitation."""
    page = (STATIC / "link.html").read_text(encoding="utf-8").replace("{{BODY}}", body)
    return page.replace("/static/web.css", asset("web.css")).replace("/static/link.js", asset("link.js"))


class Secret(BaseModel):
    secret: str = Field(max_length=100)


class Name(BaseModel):
    username: str = Field(max_length=40)


class Privacy(BaseModel):
    suggestable: bool
    share_stash: bool


class PickList(BaseModel):
    to: str
    threads: list[str]
    note: str = Field("", max_length=200)


class SkeinRequest(BaseModel):
    to: list[str] = Field(min_length=1, max_length=50)
    thread: str = Field(max_length=30)
    qty: int = Field(default=1, ge=1, le=99)
    note: str = Field(default="", max_length=200)


def picture_type(data: bytes):
    """What the bytes really are, whatever the browser called them."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


def fail(status, message):
    raise HTTPException(status, message)


def create_app(database_url=None, data_dir=None, secure_cookie=None, providers=None, identify=auth.identify,
               public_url=None) -> FastAPI:
    database_url = database_url or os.environ["DATABASE_URL"]
    data_dir = Path(data_dir or os.environ.get("DATA_DIR", "/data"))
    if secure_cookie is None:
        secure_cookie = os.environ.get("STITCHARR_INSECURE_COOKIE") != "1"
    providers = auth.configured() if providers is None else providers
    public_url = (public_url or os.environ.get("PUBLIC_URL", "http://127.0.0.1:8000")).rstrip("/")
    guest_charts = auth.Throttle(limit=10, window=3600)
    links = auth.Throttle(limit=20, window=900)
    reading = threading.Lock()  # one chart at a time: memory is tight and pdfium isn't thread safe
    queue = threading.Semaphore(3)  # and only a few waiting their turn
    pool = None

    @asynccontextmanager
    async def lifespan(app):
        nonlocal pool
        pool = db.connect(database_url)
        yield
        pool.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Another site can't add this header without a preflight, which is never granted.
        if secure_cookie and request.headers.get("x-forwarded-proto") == "http":
            response = RedirectResponse(f"https://{request.headers.get('host', '')}{request.url.path}", 308)
        elif request.method not in ("GET", "HEAD") and request.headers.get("x-stitcharr") != "1":
            response = JSONResponse({"detail": "missing header"}, 403)
        else:
            response = await call_next(request)
        response.headers.update(HEADERS)
        if secure_cookie:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def signed_in(request: Request):
        token = request.cookies.get(COOKIE)
        if not token:
            return None
        with pool.connection() as c:
            # Each use pushes the expiry back, so an app that syncs now and then stays signed in.
            found = c.execute("UPDATE sessions s SET expires = now() + make_interval(days => %s) FROM users u "
                              "WHERE u.id = s.user_id AND s.token_hash = %s AND s.expires > now() "
                              "RETURNING u.id, u.username", (auth.SESSION_DAYS, auth.digest(token))).fetchone()
            if found:
                c.execute("UPDATE users SET seen = now() WHERE id = %s", (found["id"],))
            return found

    def user(found=Depends(signed_in)):
        return found or fail(401, "Please sign in.")

    def new_session(c, user_id) -> str:
        token = auth.new_token()
        c.execute("DELETE FROM sessions WHERE expires < now()")
        c.execute("INSERT INTO sessions VALUES (%s, %s, now() + make_interval(days => %s))",
                  (auth.digest(token), user_id, auth.SESSION_DAYS))
        return token

    def set_cookie(response, name, value, age):
        response.set_cookie(name, value, max_age=age, httponly=True, secure=secure_cookie, samesite="lax")

    def free_name(c, suggestion) -> str:
        stem = re.sub(r"[^a-z0-9_]", "", suggestion.lower())[:16]
        if len(stem) < 3:
            stem = "stitcher"
        name = stem
        while c.execute("SELECT 1 FROM users WHERE username = %s", (name,)).fetchone():
            name = f"{stem}{secrets.randbelow(10000)}"
        return name

    def caller(request: Request) -> str:
        return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "")

    async def body_up_to(request: Request, limit: int) -> bytes:
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > limit:
                fail(413, "That is too large.")
        return bytes(data)

    def patterns(me) -> Path:
        return data_dir / str(me["id"]) / "patterns"

    def saved(c, user_id):
        row = c.execute("SELECT rev, state FROM collections WHERE user_id = %s", (user_id,)).fetchone()
        return (row["rev"], row["state"]) if row else (0, dict(EMPTY, items=[], patterns=[]))

    def owned(c, user_id) -> dict:
        """The only part of a stash a friend ever sees: which threads, and how many."""
        if not c.execute("SELECT share_stash FROM users WHERE id = %s", (user_id,)).fetchone()["share_stash"]:
            return {}
        items = saved(c, user_id)[1].get("items", [])
        return {i["k"]: i["q"] for i in items if i.get("q", 1) > 0 and THREAD.fullmatch(i["k"])}

    def friend_id(c, me, username):
        row = c.execute(
            "SELECT u.id FROM users u JOIN friendships f ON f.accepted AND "
            "((f.requester = u.id AND f.addressee = %(me)s) OR (f.addressee = u.id AND f.requester = %(me)s)) "
            "WHERE u.username = %(name)s", {"me": me["id"], "name": username.lower()}).fetchone()
        return row["id"] if row else fail(404, "You aren't friends with anyone by that name.")

    def friend_names(c, me):
        return c.execute(
            "SELECT u.id, u.username FROM users u JOIN friendships f ON f.accepted AND "
            "((f.requester = u.id AND f.addressee = %(me)s) OR (f.addressee = u.id AND f.requester = %(me)s)) "
            "ORDER BY u.username", {"me": me["id"]}).fetchall()

    # ---------- pages ----------

    @app.get("/", response_class=HTMLResponse)
    def index(found=Depends(signed_in)):
        """The same page for everyone. Without an account, the browser keeps the data."""
        state, rev = None, 0
        if found:
            with pool.connection() as c:
                rev, state = saved(c, found["id"])
        page = build_page(dict(state, library=library.list_patterns(patterns(found))) if found else None)
        web = json.dumps({"rev": rev, "username": found["username"] if found else None, "state": state,
                          "providers": {k: p["name"] for k, p in providers.items()}}).replace("<", "\\u003c")
        extra = (f'<link rel="stylesheet" href="{asset("web.css")}">'
                 f'<script>window.__WEB__={web};</script><script src="{asset("web.js")}"></script>')
        head, _, tail = page.rpartition("</body>")
        return head + extra + "</body>" + tail

    @app.get("/favicon.ico")
    def favicon():
        return Response(status_code=204)

    @app.get("/healthz")
    def healthz():
        with pool.connection() as c:
            c.execute("SELECT 1")
        return {"ok": True}

    # ---------- signing in ----------

    @app.get("/auth/{provider}")
    def begin(provider: str, then: str = ""):
        chosen = providers.get(provider) or fail(404, "That sign-in isn't set up.")
        state, verifier = auth.new_token(), auth.new_token()
        redirect = f"{public_url}/auth/{provider}/callback"
        response = RedirectResponse(auth.authorize_url(chosen, redirect, state, verifier), 303)
        # Ties the answer to the browser that asked. Only a device code may follow it back.
        code = then if THEN.fullmatch(then) else ""
        set_cookie(response, "signin", f"{state}.{verifier}.{code}", 600)
        return response

    @app.get("/auth/{provider}/callback")
    def finish(provider: str, request: Request, code: str = "", state: str = ""):
        chosen = providers.get(provider) or fail(404, "That sign-in isn't set up.")
        kept = request.cookies.get("signin", "").split(".")
        if len(kept) != 3 or not code or not secrets.compare_digest(kept[0].encode(), state.encode()):
            return RedirectResponse("/?signin=failed", 303)
        _, verifier, then = kept
        try:
            subject, suggestion = identify(chosen, code, f"{public_url}/auth/{provider}/callback", verifier)
        except Exception:
            return RedirectResponse("/?signin=failed", 303)
        with pool.connection() as c:
            row = c.execute("SELECT user_id FROM identities WHERE provider = %s AND subject = %s",
                            (provider, subject)).fetchone()
            user_id = row["user_id"] if row else None
            if user_id is None:
                user_id = c.execute("INSERT INTO users (username) VALUES (%s) RETURNING id",
                                    (free_name(c, suggestion),)).fetchone()["id"]
                c.execute("INSERT INTO identities VALUES (%s, %s, %s)", (provider, subject, user_id))
            token = new_session(c, user_id)
        after = f"/link/{then}" if len(then) == 8 else f"/invite/{then}" if then else "/"
        response = RedirectResponse(after, 303)
        set_cookie(response, COOKIE, token, auth.SESSION_DAYS * 86400)
        response.delete_cookie("signin")
        return response

    # An app can't sign in by itself. It shows a code, its owner approves that code
    # in a browser where they are signed in, and the app collects a session.

    @app.post("/api/device")
    def start_device(request: Request):
        if not links.allow(caller(request)):
            fail(429, "Too many tries. Wait a while and try again.")
        secret = auth.new_token()
        code = "".join(secrets.choice("BCDFGHJKLMNPQRSTVWXZ23456789") for _ in range(8))
        with pool.connection() as c:
            c.execute("DELETE FROM devices WHERE expires < now()")
            c.execute("INSERT INTO devices VALUES (%s, %s, NULL, now() + interval '10 minutes')",
                      (auth.digest(secret), code))
        return {"secret": secret, "code": code, "url": f"{public_url}/link/{code}"}

    @app.post("/api/device/poll")
    def poll_device(form: Secret):
        with pool.connection() as c:
            row = c.execute("SELECT d.user_id, u.username FROM devices d LEFT JOIN users u ON u.id = d.user_id "
                            "WHERE d.secret_hash = %s AND d.expires > now()", (auth.digest(form.secret),)).fetchone()
            if not row:
                fail(410, "That sign-in has expired. Start again.")
            if row["user_id"] is None:
                return {"token": None}
            c.execute("DELETE FROM devices WHERE secret_hash = %s", (auth.digest(form.secret),))
            return {"token": new_session(c, row["user_id"]), "username": row["username"]}

    @app.get("/link/{code}", response_class=HTMLResponse)
    def link_page(code: str, found=Depends(signed_in)):
        if not re.fullmatch(r"[A-Z0-9]{8}", code):
            fail(404, "No such code.")
        if found:
            body = (f"<p>Signed in as <b>{html.escape(found['username'])}</b>.</p>"
                    f"<p>Check that the app shows this code:</p><p class=code>{code}</p>"
                    "<p>Only connect an app that <b>you</b> just asked to sign in. It will be able to read and change your stash.</p>"
                    f'<button id="ok" data-code="{code}">Connect this app</button><p id="out" role="status"></p>')
        else:
            body = "<p>Sign in to connect your app. A new account is made if you don’t have one.</p>" + "".join(
                f'<a class="button" href="/auth/{k}?then={code}">Continue with {p["name"]}</a>' for k, p in providers.items())
        return plain_page(body)

    @app.post("/api/device/{code}/approve")
    def approve_device(code: str, me=Depends(user)):
        with pool.connection() as c:
            row = c.execute("UPDATE devices SET user_id = %s WHERE code = %s AND user_id IS NULL AND expires > now() "
                            "RETURNING 1", (me["id"], code)).fetchone()
        return {} if row else fail(410, "That code has expired. Start again in the app.")

    # ---------- your account ----------

    @app.get("/api/me")
    def who_am_i(found=Depends(signed_in)):
        return {"username": found["username"] if found else None,
                "providers": {k: p["name"] for k, p in providers.items()}}

    @app.get("/api/me/privacy")
    def privacy(me=Depends(user)):
        with pool.connection() as c:
            return c.execute("SELECT suggestable, share_stash FROM users WHERE id = %s", (me["id"],)).fetchone()

    @app.put("/api/me/privacy")
    def set_privacy(form: Privacy, me=Depends(user)):
        with pool.connection() as c:
            c.execute("UPDATE users SET suggestable = %s, share_stash = %s WHERE id = %s",
                      (form.suggestable, form.share_stash, me["id"]))
        return {}

    @app.post("/api/me/name")
    def rename(form: Name, me=Depends(user)):
        name = form.username.strip().lower()
        if not USERNAME.fullmatch(name):
            fail(422, "Usernames are 3 to 20 letters, numbers or underscores.")
        try:
            with pool.connection() as c:
                c.execute("UPDATE users SET username = %s WHERE id = %s", (name, me["id"]))
        except UniqueViolation:
            fail(409, "That username is taken.")
        return {"username": name}

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        with pool.connection() as c:
            c.execute("DELETE FROM sessions WHERE token_hash = %s", (auth.digest(request.cookies.get(COOKIE, "")),))
        response.delete_cookie(COOKIE)
        return {}

    @app.post("/api/me/delete")
    def delete_account(form: Name, response: Response, me=Depends(user)):
        if form.username.strip().lower() != me["username"]:
            fail(403, "Type your username exactly to delete the account.")
        with pool.connection() as c:
            c.execute("DELETE FROM users WHERE id = %s", (me["id"],))
        shutil.rmtree(data_dir / str(me["id"]), ignore_errors=True)
        response.delete_cookie(COOKIE)
        return {}

    # ---------- the stash ----------

    @app.get("/api/collection")
    def get_collection(me=Depends(user)):
        with pool.connection() as c:
            rev, state = saved(c, me["id"])
        return {"rev": rev, "state": state}

    @app.post("/api/sync")
    async def sync(request: Request, me=Depends(user)):
        """Takes a device's stash and what it last synced, and returns the two merged."""
        raw = await body_up_to(request, 2 * MAX_STATE)
        try:
            body = json.loads(raw)
            base = body.get("base")
            base = normalise(base) if base is not None else None
            if not isinstance(body["state"], dict):
                raise TypeError
            mine = normalise(body["state"])
        except (ValueError, TypeError, KeyError, AttributeError):
            fail(422, "That isn't a stash.")

        def write():
            with pool.connection() as c:
                # Held until the save, so two devices syncing at once can't lose each other's changes.
                c.execute("SELECT 1 FROM users WHERE id = %s FOR UPDATE", (me["id"],))
                rev, theirs = saved(c, me["id"])
                merged = merge(base, mine, theirs) if rev else mine
                if len(json.dumps(merged)) > MAX_STATE:
                    fail(413, "That stash is too large.")
                if not rev or merged != theirs:
                    rev += 1
                    c.execute("INSERT INTO collections VALUES (%s, %s, %s) ON CONFLICT (user_id) DO UPDATE "
                              "SET rev = excluded.rev, state = excluded.state", (me["id"], rev, Jsonb(merged)))
            return {"rev": rev, "state": merged, "changed": merged != mine, "username": me["username"]}

        return await run_in_threadpool(write)

    # ---------- patterns ----------

    @app.get("/api/patterns")
    def list_patterns(me=Depends(user)):
        return library.list_patterns(patterns(me))

    async def read_upload(request) -> bytes:
        data = await body_up_to(request, MAX_PDF)
        if not data.startswith(b"%PDF"):
            fail(422, "That isn't a PDF.")
        return data

    def read_chart_into(data, name, brand, root):
        stem = re.sub(r"[^\w .()-]", "", Path(name).stem).strip(" .")[:80] or "pattern"
        with reading, tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / f"{stem}.pdf"
            pdf.write_bytes(data)
            try:
                return library.add_pattern(pdf, root, brand)
            except PdfImportError as exc:
                fail(422, f"Couldn't add it: {exc}.")
            except Exception:
                fail(422, "Couldn't read that PDF.")

    async def in_turn(work):
        if not queue.acquire(blocking=False):
            fail(503, "The server is busy reading other charts. Try again in a minute.")
        try:
            return await run_in_threadpool(work)
        finally:
            queue.release()

    @app.post("/api/patterns")
    async def add_pattern(request: Request, name: str = "pattern", brand: str = "dmc", me=Depends(user)):
        data = await read_upload(request)
        if len(library.list_patterns(patterns(me))) >= MAX_PATTERNS:
            fail(409, f"You can keep {MAX_PATTERNS} patterns. Delete one first.")
        return await in_turn(lambda: read_chart_into(data, name, brand, patterns(me)))

    @app.post("/api/parse")
    async def parse_pattern(request: Request, name: str = "pattern", brand: str = "dmc"):
        """For use without an account: reads a chart, sends it back and keeps nothing."""
        if not guest_charts.allow(caller(request)):
            fail(429, "That's a lot of charts. Wait a while, or sign in.")
        data = await read_upload(request)

        def work():
            with tempfile.TemporaryDirectory() as root:
                meta = read_chart_into(data, name, brand, Path(root))
                return {"meta": meta, "pages": [library.page_uri(root, meta["id"], n) for n in range(len(meta["pages"]))]}

        return await in_turn(work)

    def one_pattern(me, pattern_id):
        try:
            return library.load_pattern(patterns(me), pattern_id)
        except ValueError:
            fail(404, "No such pattern.")

    @app.get("/api/patterns/{pattern_id}")
    def get_pattern(pattern_id: str, me=Depends(user)):
        meta, progress = one_pattern(me, pattern_id)
        return {"meta": meta, "progress": progress}

    @app.get("/api/patterns/{pattern_id}/pages/{n}")
    def get_page(pattern_id: str, n: int, me=Depends(user)):
        try:
            return {"uri": library.page_uri(patterns(me), pattern_id, n)}
        except (ValueError, OSError):
            fail(404, "No such page.")

    @app.get("/api/patterns/{pattern_id}/bundle")
    def get_bundle(pattern_id: str, me=Depends(user)):
        one_pattern(me, pattern_id)
        try:
            return Response(library.pack(patterns(me), pattern_id), media_type="application/zip")
        except (ValueError, OSError):
            fail(404, "That pattern's files are missing.")

    @app.put("/api/patterns/{pattern_id}/bundle")
    async def put_bundle(pattern_id: str, request: Request, me=Depends(user)):
        """A pattern added on one of this person's devices, kept exactly as it was read there."""
        data = await body_up_to(request, MAX_BUNDLE)
        root = patterns(me)
        have = library.pattern_ids(root)
        if pattern_id in have:
            return {}
        if len(have) >= MAX_PATTERNS:
            fail(409, f"You can keep {MAX_PATTERNS} patterns. Delete one first.")

        def work():
            try:
                library.unpack(root, pattern_id, data)
            except (ValueError, OSError):
                fail(422, "That isn't a pattern.")
            return {}

        return await in_turn(work)

    @app.post("/api/patterns/{pattern_id}/sync")
    async def sync_progress(pattern_id: str, request: Request, me=Depends(user)):
        """Merges one device's stitching into what the account has."""
        raw = await body_up_to(request, 2 * MAX_PROGRESS)
        try:
            body = json.loads(raw)
            mine, base = body["progress"], body.get("base")
            if not isinstance(mine, dict):
                raise TypeError
        except (ValueError, TypeError, KeyError, AttributeError):
            fail(422, "That isn't progress.")
        one_pattern(me, pattern_id)

        def work():
            with pool.connection() as c:
                # one merge at a time for each person
                c.execute("SELECT 1 FROM users WHERE id = %s FOR UPDATE", (me["id"],))
                theirs = library.progress_of(patterns(me), pattern_id)
                try:
                    merged = merge_progress(base, mine, theirs)
                except TypeError:
                    fail(422, "That isn't progress.")
                if len(json.dumps(merged)) > MAX_PROGRESS:
                    fail(413, "That is too large.")
                library.save_progress(patterns(me), pattern_id, merged)
            return {"progress": merged}

        return await run_in_threadpool(work)

    @app.put("/api/patterns/{pattern_id}/progress")
    async def put_progress(pattern_id: str, request: Request, me=Depends(user)):
        raw = await body_up_to(request, MAX_PROGRESS)
        try:
            progress = json.loads(raw)
        except ValueError:
            progress = None
        if not isinstance(progress, dict):
            fail(422, "That isn't progress.")
        one_pattern(me, pattern_id)
        library.save_progress(patterns(me), pattern_id, progress)
        return {}

    @app.delete("/api/patterns/{pattern_id}")
    def delete_pattern(pattern_id: str, me=Depends(user)):
        one_pattern(me, pattern_id)
        library.delete_pattern(patterns(me), pattern_id)
        return {}

    # ---------- pictures, suggestions and invitations ----------

    @app.put("/api/me/picture")
    async def set_picture(request: Request, me=Depends(user)):
        data = await body_up_to(request, MAX_PICTURE)
        if not picture_type(data):
            fail(422, "Use a JPEG or PNG picture.")
        with pool.connection() as c:
            c.execute("UPDATE users SET picture = %s WHERE id = %s", (data, me["id"]))
        return {}

    @app.delete("/api/me/picture")
    def remove_picture(me=Depends(user)):
        with pool.connection() as c:
            c.execute("UPDATE users SET picture = NULL WHERE id = %s", (me["id"],))
        return {}

    @app.get("/api/users/{username}/picture")
    def picture(username: str, me=Depends(user)):
        with pool.connection() as c:
            row = c.execute("SELECT picture FROM users WHERE username = %s", (username.lower(),)).fetchone()
        if not row or not row["picture"]:
            fail(404, "No picture.")
        return Response(bytes(row["picture"]), media_type=picture_type(bytes(row["picture"])))

    @app.get("/api/suggested")
    def suggested(me=Depends(user)):
        """People who have used Stitcharr lately and aren't already linked to you."""
        with pool.connection() as c:
            rows = c.execute(
                "SELECT u.username FROM users u WHERE u.id <> %(me)s AND u.suggestable AND u.seen > now() - make_interval(days => %(days)s) "
                "AND NOT EXISTS (SELECT 1 FROM friendships f WHERE (f.requester = u.id AND f.addressee = %(me)s) "
                "OR (f.addressee = u.id AND f.requester = %(me)s)) ORDER BY u.seen DESC LIMIT 100",
                {"me": me["id"], "days": ACTIVE_DAYS}).fetchall()
        return [r["username"] for r in rows]

    @app.post("/api/invites")
    def invite(me=Depends(user)):
        token = auth.new_token()
        with pool.connection() as c:
            c.execute("DELETE FROM invitations WHERE expires < now()")
            if c.execute("SELECT count(*) AS n FROM invitations WHERE from_id = %s", (me["id"],)).fetchone()["n"] >= 50:
                fail(409, "You have too many unused invitations. They expire after two weeks.")
            c.execute("INSERT INTO invitations VALUES (%s, %s, now() + interval '14 days')", (auth.digest(token), me["id"]))
        return {"url": f"{public_url}/invite/{token}"}

    def invitation(c, token):
        return c.execute("SELECT i.from_id, u.username FROM invitations i JOIN users u ON u.id = i.from_id "
                         "WHERE i.token_hash = %s AND i.expires > now() FOR UPDATE OF i", (auth.digest(token),)).fetchone()

    @app.get("/invite/{token}", response_class=HTMLResponse)
    def invite_page(token: str, found=Depends(signed_in)):
        with pool.connection() as c:
            row = invitation(c, token) if THEN.fullmatch(token) else None
        if not row:
            body = "<p>That invitation has been used or has expired. Ask for a new one.</p><a class=button href='/'>Open Stitcharr</a>"
        elif found and found["id"] == row["from_id"]:
            body = "<p>This is your own invitation. Send the link to a friend.</p><a class=button href='/'>Open Stitcharr</a>"
        elif found:
            body = (f"<p><b>{html.escape(row['username'])}</b> would like to be friends. Friends see which threads each "
                    "other has, and how many skeins.</p>"
                    f'<button id="ok" data-url="/api/invites/{token}/accept" data-done="You are now friends.">Accept</button>'
                    '<p id="out" role="status"></p><a href="/">Open Stitcharr</a>')
        else:
            body = f"<p><b>{html.escape(row['username'])}</b> has invited you to Stitcharr. Sign in to be friends.</p>" + "".join(
                f'<a class="button" href="/auth/{k}?then={token}">Continue with {p["name"]}</a>' for k, p in providers.items())
        return plain_page(body)

    @app.post("/api/invites/{token}/accept")
    def accept_invite(token: str, me=Depends(user)):
        with pool.connection() as c:
            row = invitation(c, token)
            if not row or row["from_id"] == me["id"]:
                fail(410, "That invitation can't be used.")
            pair = {"a": row["from_id"], "b": me["id"]}
            done = c.execute("UPDATE friendships SET accepted = true WHERE (requester = %(a)s AND addressee = %(b)s) "
                             "OR (requester = %(b)s AND addressee = %(a)s) RETURNING 1", pair).fetchone()
            if not done:
                c.execute("INSERT INTO friendships VALUES (%(a)s, %(b)s, true)", pair)
            c.execute("DELETE FROM invitations WHERE token_hash = %s", (auth.digest(token),))
        return {}

    # ---------- telemetry ----------
    reports = auth.Throttle(300, 3600)

    @app.post("/api/telemetry")
    async def telemetry(request: Request):
        """Counts and own colours, from anyone. No account, cookie or address is stored with them."""
        raw = await body_up_to(request, 20_000)
        if not reports.allow(caller(request)):
            fail(429, "Too many reports.")
        try:
            body = json.loads(raw)
            events = [e for e in body.get("events", [])[:50] if e in EVENTS]
            shades = normalise({"custom": body.get("shades", [])[:50]}).get("custom", [])
        except (ValueError, TypeError, AttributeError, KeyError):
            fail(422, "That report can't be read.")
        with pool.connection() as c:
            for event in events:
                c.execute("INSERT INTO telemetry_counts VALUES (current_date, %s, 1) "
                          "ON CONFLICT (day, event) DO UPDATE SET n = telemetry_counts.n + 1", (event,))
            for shade in shades:
                row = (shade["k"], shade["name"], " ".join(shade["colours"]))
                if not c.execute("UPDATE telemetry_shades SET n = n + 1 WHERE thread = %s AND name = %s "
                                 "AND colours = %s RETURNING 1", row).fetchone():
                    if c.execute("SELECT count(*) AS n FROM telemetry_shades").fetchone()["n"] < MAX_SHADES:
                        c.execute("INSERT INTO telemetry_shades VALUES (%s, %s, %s, 1) ON CONFLICT DO NOTHING", row)
        return {}

    @app.post("/api/export")
    async def export_pattern(request: Request, found=Depends(signed_in)):
        """A line of JSON, then, for someone without an account, the chart itself."""
        if not found and not guest_charts.allow(caller(request)):
            fail(429, "That's a lot of charts. Wait a while, or sign in.")
        head, _, pdf = (await body_up_to(request, MAX_EXPORT)).partition(b"\n")
        try:
            what = json.loads(head)
            rows, name, pattern_id = what["rows"], str(what.get("name", "pattern"))[:80], str(what.get("id", ""))

            def work():
                if found and not pdf:
                    return library.export_with_key(patterns(found), pattern_id, rows)[1]
                return with_key_page(io.BytesIO(pdf), name, rows)

            with reading:
                data = await run_in_threadpool(work)
        except Exception:
            fail(422, "That PDF can't be made.")
        return Response(data, media_type="application/pdf")

    @app.post("/api/requests/pick")
    def ask_for_picks(form: PickList, me=Depends(user)):
        """Several threads asked of one friend at once."""
        threads = list(dict.fromkeys(form.threads))
        if not 1 <= len(threads) <= 100 or not all(THREAD.fullmatch(t) for t in threads):
            fail(422, "Those aren't threads.")
        with pool.connection() as c:
            to = friend_id(c, me, form.to)
            waiting = c.execute("SELECT count(*) AS n FROM skein_requests WHERE from_id = %s AND status = 'open'",
                                (me["id"],)).fetchone()["n"]
            if waiting + len(threads) > 200:
                fail(409, "You have too many requests waiting. Cancel some first.")
            for thread in threads:
                if not c.execute("SELECT 1 FROM skein_requests WHERE from_id = %s AND to_id = %s AND thread = %s "
                                 "AND status = 'open'", (me["id"], to, thread)).fetchone():
                    c.execute("INSERT INTO skein_requests (from_id, to_id, thread, qty, note) VALUES (%s,%s,%s,1,%s)",
                              (me["id"], to, thread, form.note.strip()))
        return {}

    feedback_limit = auth.Throttle(10, 3600)

    @app.post("/api/feedback")
    async def feedback(request: Request):
        raw = await body_up_to(request, 20_000)
        if not feedback_limit.allow(caller(request)):
            fail(429, "That's a lot of messages. Try again later.")
        try:
            body = json.loads(raw)
            message, contact = body["message"].strip(), body.get("contact", "").strip()
            sent = body.get("details") or {}
            details = {k: str(sent[k])[:300] for k in DETAILS if k in sent}
        except (ValueError, TypeError, AttributeError, KeyError):
            fail(422, "That message can't be read.")
        if not message or len(message) > 2000 or len(contact) > 100 or "\x00" in message + contact + "".join(details.values()):
            fail(422, "Write a message of up to 2000 characters.")
        with pool.connection() as c:
            if c.execute("SELECT count(*) AS n FROM feedback").fetchone()["n"] >= MAX_FEEDBACK:
                fail(503, "The feedback box is full. Please use GitHub instead.")
            c.execute("INSERT INTO feedback (message, contact, details) VALUES (%s, %s, %s)",
                      (message, contact, Jsonb(details)))
        return {}

    # ---------- friends ----------

    @app.get("/api/friends")
    def friends(me=Depends(user)):
        with pool.connection() as c:
            incoming = c.execute("SELECT u.username FROM friendships f JOIN users u ON u.id = f.requester "
                                 "WHERE f.addressee = %s AND NOT f.accepted ORDER BY 1", (me["id"],)).fetchall()
            sent = c.execute("SELECT u.username FROM friendships f JOIN users u ON u.id = f.addressee "
                             "WHERE f.requester = %s AND NOT f.accepted ORDER BY 1", (me["id"],)).fetchall()
            return {"friends": [f["username"] for f in friend_names(c, me)],
                    "incoming": [r["username"] for r in incoming], "sent": [r["username"] for r in sent]}

    @app.post("/api/friends")
    def ask_friend(form: Name, me=Depends(user)):
        with pool.connection() as c:
            other = c.execute("SELECT id FROM users WHERE username = %s", (form.username.strip().lower(),)).fetchone()
            if other and other["id"] != me["id"]:
                # Asking someone who already asked you accepts them.
                done = c.execute("UPDATE friendships SET accepted = true WHERE requester = %s AND addressee = %s "
                                 "RETURNING 1", (other["id"], me["id"])).fetchone()
                if not done:
                    c.execute("INSERT INTO friendships (requester, addressee) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                              (me["id"], other["id"]))
        return {}  # the same answer either way, so names can't be fished for

    @app.post("/api/friends/{username}/accept")
    def accept_friend(username: str, me=Depends(user)):
        with pool.connection() as c:
            row = c.execute("UPDATE friendships f SET accepted = true FROM users u WHERE u.id = f.requester AND "
                            "u.username = %s AND f.addressee = %s RETURNING 1", (username.lower(), me["id"])).fetchone()
        return {} if row else fail(404, "No request from them.")

    @app.delete("/api/friends/{username}")
    def remove_friend(username: str, me=Depends(user)):
        with pool.connection() as c:
            other = c.execute("SELECT id FROM users WHERE username = %s", (username.lower(),)).fetchone()
            if other:
                pair = {"a": me["id"], "b": other["id"]}
                c.execute("DELETE FROM friendships WHERE (requester = %(a)s AND addressee = %(b)s) "
                          "OR (requester = %(b)s AND addressee = %(a)s)", pair)
                c.execute("UPDATE skein_requests SET status = 'cancelled' WHERE status = 'open' AND "
                          "((from_id = %(a)s AND to_id = %(b)s) OR (from_id = %(b)s AND to_id = %(a)s))", pair)
        return {}

    @app.get("/api/friends/{username}/stash")
    def friend_stash(username: str, me=Depends(user)):
        with pool.connection() as c:
            return owned(c, friend_id(c, me, username))

    @app.get("/api/lookup")
    def lookup(threads: str, me=Depends(user)):
        """Which friends have each of these threads ("dmc|310,anchor|403")."""
        wanted = [t for t in threads.split(",")[:500] if THREAD.fullmatch(t)]
        out = {t: [] for t in wanted}
        with pool.connection() as c:
            for friend in friend_names(c, me):
                theirs = owned(c, friend["id"])
                for t in wanted:
                    if t in theirs:
                        out[t].append({"username": friend["username"], "qty": theirs[t]})
        return out

    # ---------- asking for skeins ----------

    @app.get("/api/requests")
    def requests(me=Depends(user)):
        query = ("SELECT r.id, r.thread, r.qty, r.note, r.status, u.username FROM skein_requests r "
                 "JOIN users u ON u.id = r.{other} WHERE r.{mine} = %s ORDER BY r.id DESC LIMIT 100")
        with pool.connection() as c:
            return {"incoming": c.execute(query.format(other="from_id", mine="to_id"), (me["id"],)).fetchall(),
                    "outgoing": c.execute(query.format(other="to_id", mine="from_id"), (me["id"],)).fetchall()}

    @app.post("/api/requests")
    def ask_for_skein(form: SkeinRequest, me=Depends(user)):
        if not THREAD.fullmatch(form.thread):
            fail(422, "That isn't a thread.")
        with pool.connection() as c:
            ids = [friend_id(c, me, name) for name in dict.fromkeys(form.to)]  # all friends, or nothing is sent
            waiting = c.execute("SELECT count(*) AS n FROM skein_requests WHERE from_id = %s AND status = 'open'",
                                (me["id"],)).fetchone()["n"]
            if waiting + len(ids) > 200:
                fail(409, "You have too many requests waiting. Cancel some first.")
            for to in ids:
                already = c.execute("SELECT 1 FROM skein_requests WHERE from_id = %s AND to_id = %s AND thread = %s "
                                    "AND status = 'open'", (me["id"], to, form.thread)).fetchone()
                if not already:
                    c.execute("INSERT INTO skein_requests (from_id, to_id, thread, qty, note) VALUES (%s,%s,%s,%s,%s)",
                              (me["id"], to, form.thread, form.qty, form.note.strip()))
        return {}

    @app.post("/api/requests/{request_id}/{action}")
    def answer(request_id: int, action: str, me=Depends(user)):
        changes = {"accept": ("accepted", "to_id"), "decline": ("declined", "to_id"), "cancel": ("cancelled", "from_id")}
        if action not in changes:
            fail(404, "No such action.")
        status, mine = changes[action]
        with pool.connection() as c:
            row = c.execute(f"UPDATE skein_requests SET status = %s WHERE id = %s AND {mine} = %s AND status = 'open' "
                            "RETURNING 1", (status, request_id, me["id"])).fetchone()
        return {} if row else fail(404, "That request isn't waiting for you.")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
