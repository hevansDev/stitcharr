# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""The API and the web app. Everything a person owns is looked up by the signed-in
user's id, never by anything the browser says about who they are."""
import json
import os
import re
import shutil
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from floss_matcher import library
from floss_matcher.page import build_page
from floss_matcher.pdf_import import PdfImportError
from floss_matcher.store import EMPTY, normalise

from stitcharr_server import auth, db

STATIC = Path(__file__).parent / "static"
USERNAME = re.compile(r"[a-z0-9_]{3,20}")
THREAD = re.compile(r"(dmc|anchor|cosmo|madeira)\|[A-Za-z0-9 ]{1,12}")
MAX_STATE, MAX_PDF, MAX_PROGRESS, MAX_PATTERNS = 1_000_000, 30_000_000, 2_000_000, 50
COOKIE = "stitcharr"
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data:; font-src data:; connect-src 'self'; form-action 'self'; "
                               "base-uri 'none'; frame-ancestors 'none'",
}


class Register(BaseModel):
    username: str = Field(max_length=40)
    password: str = Field(max_length=200)
    invite: str = Field(max_length=100)


class Login(BaseModel):
    username: str = Field(max_length=40)
    password: str = Field(max_length=200)


class Password(BaseModel):
    password: str = Field(max_length=200)


class Name(BaseModel):
    username: str = Field(max_length=40)


class SkeinRequest(BaseModel):
    to: list[str] = Field(min_length=1, max_length=50)
    thread: str = Field(max_length=30)
    qty: int = Field(default=1, ge=1, le=99)
    note: str = Field(default="", max_length=200)


def fail(status, message):
    raise HTTPException(status, message)


def create_app(database_url=None, data_dir=None, secure_cookie=None) -> FastAPI:
    database_url = database_url or os.environ["DATABASE_URL"]
    data_dir = Path(data_dir or os.environ.get("DATA_DIR", "/data"))
    if secure_cookie is None:
        secure_cookie = os.environ.get("STITCHARR_INSECURE_COOKIE") != "1"
    throttle = auth.Throttle()
    reading = threading.Lock()  # one chart at a time: memory is tight and pdfium isn't thread safe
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
        if request.method not in ("GET", "HEAD") and request.headers.get("x-stitcharr") != "1":
            response = JSONResponse({"detail": "missing header"}, 403)
        else:
            response = await call_next(request)
        response.headers.update(HEADERS)
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def signed_in(request: Request):
        token = request.cookies.get(COOKIE)
        if not token:
            return None
        with pool.connection() as c:
            return c.execute("SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id "
                             "WHERE s.token_hash = %s AND s.expires > now()", (auth.digest(token),)).fetchone()

    def user(found=Depends(signed_in)):
        return found or fail(401, "Please sign in.")

    def start_session(c, user_id, response: Response):
        token = auth.new_token()
        c.execute("DELETE FROM sessions WHERE expires < now()")
        c.execute("INSERT INTO sessions VALUES (%s, %s, now() + make_interval(days => %s))",
                  (auth.digest(token), user_id, auth.SESSION_DAYS))
        response.set_cookie(COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True,
                            secure=secure_cookie, samesite="lax")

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
        if not found:
            return (STATIC / "login.html").read_text(encoding="utf-8")
        with pool.connection() as c:
            rev, state = saved(c, found["id"])
        page = build_page(dict(state, library=library.list_patterns(patterns(found))))
        web = json.dumps({"rev": rev, "username": found["username"]}).replace("<", "\\u003c")
        extra = ('<link rel="stylesheet" href="/static/web.css">'
                 f'<script>window.__WEB__={web};</script><script src="/static/web.js"></script>')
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

    # ---------- accounts ----------

    @app.post("/api/register")
    def register(form: Register, request: Request, response: Response):
        name = form.username.strip().lower()
        if throttle.blocked(("invite", caller(request))):
            fail(429, "Too many tries. Wait a while and try again.")
        if not USERNAME.fullmatch(name):
            fail(422, "Usernames are 3 to 20 letters, numbers or underscores.")
        if len(form.password) < 10:
            fail(422, "Use a password of at least 10 characters.")
        try:
            with pool.connection() as c:
                used = c.execute("UPDATE invites SET used_at = now() WHERE code_hash = %s AND used_at IS NULL "
                                 "RETURNING 1", (auth.digest(form.invite.strip()),)).fetchone()
                if not used:
                    throttle.fail(("invite", caller(request)))
                    fail(403, "That invite code isn't valid.")
                row = c.execute("INSERT INTO users (username, password_hash) VALUES (%s, %s) RETURNING id",
                                (name, auth.hash_password(form.password))).fetchone()
                start_session(c, row["id"], response)
        except UniqueViolation:
            fail(409, "That username is taken.")  # the invite is rolled back, so it still works
        return {"username": name}

    @app.post("/api/login")
    def login(form: Login, request: Request, response: Response):
        name = form.username.strip().lower()
        keys = [("login", caller(request), name), ("ip", caller(request))]
        if any(throttle.blocked(k) for k in keys):
            fail(429, "Too many tries. Wait a while and try again.")
        with pool.connection() as c:
            row = c.execute("SELECT id, password_hash FROM users WHERE username = %s", (name,)).fetchone()
            if not row or not auth.check_password(form.password, row["password_hash"]):
                for k in keys:
                    throttle.fail(k)
                fail(403, "Wrong username or password.")
            start_session(c, row["id"], response)
        return {"username": name}

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        with pool.connection() as c:
            c.execute("DELETE FROM sessions WHERE token_hash = %s", (auth.digest(request.cookies.get(COOKIE, "")),))
        response.delete_cookie(COOKIE)
        return {}

    @app.post("/api/me/delete")
    def delete_account(form: Password, response: Response, me=Depends(user)):
        with pool.connection() as c:
            row = c.execute("SELECT password_hash FROM users WHERE id = %s", (me["id"],)).fetchone()
            if not auth.check_password(form.password, row["password_hash"]):
                fail(403, "Wrong password.")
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

    @app.put("/api/collection")
    async def put_collection(request: Request, me=Depends(user)):
        raw = await body_up_to(request, MAX_STATE)
        try:
            body = json.loads(raw)
            base, state = int(body["rev"]), normalise(body["state"])
        except (ValueError, TypeError, KeyError, AttributeError):
            fail(422, "That isn't a stash.")

        def write():
            with pool.connection() as c:
                if base == 0:
                    row = c.execute("INSERT INTO collections VALUES (%s, 1, %s) ON CONFLICT DO NOTHING RETURNING rev",
                                    (me["id"], Jsonb(state))).fetchone()
                else:
                    row = c.execute("UPDATE collections SET rev = rev + 1, state = %s WHERE user_id = %s AND rev = %s "
                                    "RETURNING rev", (Jsonb(state), me["id"], base)).fetchone()
            # Saved somewhere else since this page loaded: refuse rather than overwrite it.
            return row or fail(409, "Your stash was changed somewhere else.")

        return await run_in_threadpool(write)

    # ---------- patterns ----------

    @app.get("/api/patterns")
    def list_patterns(me=Depends(user)):
        return library.list_patterns(patterns(me))

    @app.post("/api/patterns")
    async def add_pattern(request: Request, name: str = "pattern", brand: str = "dmc", me=Depends(user)):
        data = await body_up_to(request, MAX_PDF)
        if not data.startswith(b"%PDF"):
            fail(422, "That isn't a PDF.")
        stem = re.sub(r"[^\w .()-]", "", Path(name).stem).strip(" .")[:80] or "pattern"

        def read():
            with reading, tempfile.TemporaryDirectory() as folder:
                if len(library.list_patterns(patterns(me))) >= MAX_PATTERNS:
                    fail(409, f"You can keep {MAX_PATTERNS} patterns. Delete one first.")
                pdf = Path(folder) / f"{stem}.pdf"
                pdf.write_bytes(data)
                try:
                    return library.add_pattern(pdf, patterns(me), brand)
                except PdfImportError as exc:
                    fail(422, f"Couldn't add it: {exc}.")
                except Exception:
                    fail(422, "Couldn't read that PDF.")

        return await run_in_threadpool(read)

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
