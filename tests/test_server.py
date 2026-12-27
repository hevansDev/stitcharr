"""The hosted version against a real, throwaway Postgres. Skipped without one."""
import glob
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg_pool")
pytest.importorskip("httpx")
sys.path.insert(0, str(Path(__file__).parents[1] / "server"))

from fastapi.testclient import TestClient  # noqa: E402

from stitcharr_server import admin, auth, db  # noqa: E402
from stitcharr_server.app import create_app  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pg_tool(name):
    found = shutil.which(name) or next(iter(sorted(glob.glob(f"/usr/lib/postgresql/*/bin/{name}"), reverse=True)), None)
    return found or pytest.skip("no Postgres on this computer")


@pytest.fixture(scope="module")
def server():
    initdb, pg_ctl = pg_tool("initdb"), pg_tool("pg_ctl")
    folder, port = Path(tempfile.mkdtemp(prefix="stitcharr-pg-")), free_port()
    subprocess.run([initdb, "-D", folder / "db", "-U", "test", "-A", "trust", "-E", "UTF8"], check=True, capture_output=True)
    subprocess.run([pg_ctl, "-D", folder / "db", "-w", "-l", folder / "log",
                    "-o", f"-p {port} -c listen_addresses=127.0.0.1 -c unix_socket_directories=''", "start"],
                   check=True, capture_output=True)
    try:
        yield f"postgresql://test@127.0.0.1:{port}/postgres", folder
    finally:
        subprocess.run([pg_ctl, "-D", folder / "db", "-m", "immediate", "stop"], capture_output=True)
        shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def world(server, tmp_path):
    url, _ = server
    pool = db.connect(url)
    with pool.connection() as c:
        c.execute("TRUNCATE users, invites, sessions, collections, friendships, skein_requests RESTART IDENTITY CASCADE")
    app = create_app(url, tmp_path / "data", secure_cookie=False)
    clients = []

    def person(name, password="a long password"):
        client = TestClient(app, headers={"X-Stitcharr": "1"})
        client.__enter__()
        clients.append(client)
        r = client.post("/api/register", json={"username": name, "password": password, "invite": admin.invite(pool)})
        assert r.status_code == 200, r.text
        return client

    yield person, pool, app, tmp_path / "data"
    for client in clients:
        client.__exit__(None, None, None)
    pool.close()


def stash(*threads):
    return {"v": 2, "items": [{"k": k, "q": q, "l": {"b": 1, "s": n + 1}} for n, (k, q) in enumerate(threads)]}


def save(client, state, rev=0):
    return client.put("/api/collection", json={"rev": rev, "state": state})


def befriend(a, a_name, b, b_name):
    a.post("/api/friends", json={"username": b_name})
    assert b.post(f"/api/friends/{a_name}/accept").status_code == 200


def test_signing_up_needs_an_unused_invite(world):
    person, pool, app, _ = world
    person("ann")
    with TestClient(app, headers={"X-Stitcharr": "1"}) as c:
        code = admin.invite(pool)
        form = {"username": "ann", "password": "a long password", "invite": code}
        assert c.post("/api/register", json=form).status_code == 409
        assert c.post("/api/register", json=dict(form, username="bo!")).status_code == 422
        assert c.post("/api/register", json=dict(form, username="bob", password="short")).status_code == 422
        assert c.post("/api/register", json=dict(form, username="bob")).status_code == 200, "a refused name keeps the code"
        assert c.post("/api/register", json=dict(form, username="cat")).status_code == 403, "used up"
    with pool.connection() as c:
        row = c.execute("SELECT password_hash FROM users WHERE username = 'ann'").fetchone()
        tokens = [r["token_hash"] for r in c.execute("SELECT token_hash FROM sessions").fetchall()]
    assert "password" not in row["password_hash"] and auth.check_password("a long password", row["password_hash"])
    assert all(len(t) == 64 for t in tokens)


def test_signing_in_and_out(world):
    person, pool, app, _ = world
    ann = person("ann")
    old = ann.cookies["stitcharr"]
    assert ann.post("/api/logout").status_code == 200
    with TestClient(app, headers={"X-Stitcharr": "1"}, cookies={"stitcharr": old}) as c:
        assert c.get("/api/collection").status_code == 401, "a signed-out token is dead"
        assert c.post("/api/login", json={"username": "ann", "password": "wrong password"}).status_code == 403
        assert c.post("/api/login", json={"username": "Ann", "password": "a long password"}).status_code == 200
        password = admin.reset(pool, "ann")
        assert c.get("/api/collection").status_code == 401, "a reset signs everyone out"
        assert c.post("/api/login", json={"username": "ann", "password": password}).status_code == 200


def test_guessing_is_slowed(world):
    person, _, app, _ = world
    person("ann")
    with TestClient(app, headers={"X-Stitcharr": "1"}) as c:
        codes = [c.post("/api/login", json={"username": "ann", "password": "nope"}).status_code for _ in range(12)]
    assert codes[:10] == [403] * 10 and codes[-1] == 429


def test_changes_need_the_header_and_reading_needs_a_session(world):
    _, _, app, _ = world
    with TestClient(app) as c:
        assert c.post("/api/login", json={"username": "a", "password": "b"}).status_code == 403
        for url in ("/api/collection", "/api/friends", "/api/requests", "/api/patterns", "/api/lookup?threads=dmc|310"):
            assert c.get(url).status_code == 401, url
        page = c.get("/")
        assert "Sign in" in page.text and page.headers["x-frame-options"] == "DENY"


def test_a_stale_save_is_refused(world):
    ann = world[0]("ann")
    assert save(ann, stash(("dmc|310", 2))).json() == {"rev": 1}
    assert save(ann, stash(("dmc|321", 1)), 1).json() == {"rev": 2}
    assert save(ann, stash(("dmc|666", 1)), 1).status_code == 409
    assert save(ann, stash(("dmc|666", 1))).status_code == 409
    assert ann.get("/api/collection").json()["state"]["items"][0]["k"] == "dmc|321"
    assert ann.put("/api/collection", content=b"nonsense").status_code == 422
    assert ann.put("/api/collection", content=b"x" * 1_100_000).status_code == 413


def test_friends_see_threads_and_counts_only(world):
    person = world[0]
    ann, bob, eve = person("ann"), person("bob"), person("eve")
    save(bob, stash(("dmc|310", 3), ("dmc|321", 0)))
    assert ann.get("/api/friends/bob/stash").status_code == 404
    ann.post("/api/friends", json={"username": "bob"})
    assert ann.get("/api/friends/bob/stash").status_code == 404, "asking is not enough"
    assert ann.post("/api/friends/bob/accept").status_code == 404, "you can't accept your own request"
    assert bob.post("/api/friends/ann/accept").status_code == 200
    assert ann.get("/api/friends/bob/stash").json() == {"dmc|310": 3}
    found = ann.get("/api/lookup", params={"threads": "dmc|310,dmc|321"}).json()
    assert found == {"dmc|310": [{"username": "bob", "qty": 3}], "dmc|321": []}
    assert eve.get("/api/lookup", params={"threads": "dmc|310"}).json() == {"dmc|310": []}
    assert eve.get("/api/friends/bob/stash").status_code == 404
    assert ann.post("/api/friends", json={"username": "nobody"}).json() == {}
    assert ann.delete("/api/friends/bob").status_code == 200
    assert ann.get("/api/friends/bob/stash").status_code == 404


def test_asking_friends_for_a_skein(world):
    person = world[0]
    ann, bob, cat, eve = person("ann"), person("bob"), person("cat"), person("eve")
    befriend(ann, "ann", bob, "bob")
    befriend(ann, "ann", cat, "cat")
    ask = {"to": ["bob", "eve"], "thread": "dmc|310", "note": "for the fox"}
    assert ann.post("/api/requests", json=ask).status_code == 404
    assert ann.get("/api/requests").json()["outgoing"] == [], "nothing is sent unless all are friends"
    assert ann.post("/api/requests", json=dict(ask, to=["bob", "cat"])).status_code == 200
    ann.post("/api/requests", json=dict(ask, to=["bob"]))
    assert len(ann.get("/api/requests").json()["outgoing"]) == 2, "no duplicates"
    theirs = bob.get("/api/requests").json()["incoming"][0]
    assert (theirs["username"], theirs["thread"], theirs["note"]) == ("ann", "dmc|310", "for the fox")
    for who, action in ((eve, "accept"), (cat, "accept"), (ann, "accept"), (bob, "cancel")):
        assert who.post(f"/api/requests/{theirs['id']}/{action}").status_code == 404
    assert bob.post(f"/api/requests/{theirs['id']}/accept").status_code == 200
    assert bob.post(f"/api/requests/{theirs['id']}/decline").status_code == 404
    cat.delete("/api/friends/ann")
    assert {r["username"]: r["status"] for r in ann.get("/api/requests").json()["outgoing"]} == {"bob": "accepted", "cat": "cancelled"}


def test_patterns_belong_to_one_person(world):
    person, _, _, data = world
    ann, bob = person("ann"), person("bob")
    assert ann.post("/api/patterns", content=b"hello").status_code == 422
    assert ann.post("/api/patterns?name=x", content=b"%PDF-1.4 broken").status_code == 422
    folder = data / "1" / "patterns" / "123"
    folder.mkdir(parents=True)
    (folder / "meta.json").write_text(json.dumps({"id": "123", "name": "Fox", "threads": ["dmc 310"], "pages": []}))
    assert ann.get("/api/patterns/123").json()["meta"]["name"] == "Fox"
    for request in (bob.get("/api/patterns/123"), bob.delete("/api/patterns/123"), bob.get("/api/patterns/123/pages/0")):
        assert request.status_code == 404
    assert ann.get("/api/patterns/..").status_code in (401, 404)
    assert ann.put("/api/patterns/123/progress", json={"done": {}}).status_code == 200
    assert ann.post("/api/me/delete", json={"password": "wrong"}).status_code == 403
    assert ann.post("/api/me/delete", json={"password": "a long password"}).status_code == 200
    assert not (data / "1").exists()
    assert ann.get("/api/collection").status_code == 401


def test_in_a_browser(server, browser, tmp_path):
    uvicorn = pytest.importorskip("uvicorn")
    url, _ = server
    pool = db.connect(url)
    with pool.connection() as c:
        c.execute("TRUNCATE users, invites, sessions, collections, friendships, skein_requests RESTART IDENTITY CASCADE")
    port = free_port()
    web = uvicorn.Server(uvicorn.Config(create_app(url, tmp_path, secure_cookie=False), port=port, log_level="error"))
    thread = threading.Thread(target=web.run, daemon=True)
    thread.start()
    while not web.started:
        time.sleep(0.05)
    try:
        errors, pages = [], {}
        for name in ("ann", "bob"):
            page = browser.new_context().new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("dialog", lambda d: d.accept("please" if d.type == "prompt" else None))
            page.goto(f"http://127.0.0.1:{port}/")
            page.click("#swap")
            page.fill("[name=username]", name)
            page.fill("[name=password]", "a long password")
            page.fill("[name=invite]", admin.invite(pool))
            page.click("#go")
            page.wait_for_selector("[data-tab=friends]")
            pages[name] = page
        ann, bob = pages["ann"], pages["bob"]
        bob.click("[data-tab=threads]")
        bob.fill("#tin", "dmc 310 x2")
        bob.press("#tin", "Enter")
        bob.wait_for_timeout(800)
        bob.reload()
        bob.click("[data-tab=threads]")
        assert "310" in bob.inner_text("#tres"), "the stash is still there after a reload"
        ann.click("[data-tab=friends]")
        ann.fill("#frname", "bob")
        ann.press("#frname", "Enter")
        ann.wait_for_selector("text=Waiting for: bob")
        bob.click("[data-tab=friends]")
        bob.click("[data-act=befriend]")
        bob.wait_for_selector("[data-act=stash]")
        ann.fill("#frq", "dmc 310")
        ann.press("#frq", "Enter")
        ann.click("#frfound [data-act=ask]")
        ann.wait_for_selector("#frfound >> text=Asked")
        bob.click("[data-tab=match]")
        bob.click("[data-tab=friends]")
        bob.click("[data-act=accept]")
        ann.click("[data-tab=match]")
        ann.click("[data-tab=friends]")
        ann.wait_for_selector("text=accepted")
        with ann.expect_download() as download:
            ann.click("[data-tab=threads]")
            ann.fill("#tin", "dmc 321")
            ann.press("#tin", "Enter")
            ann.click("#texp")
        assert download.value.suggested_filename.endswith(".csv")
        ann.screenshot(path=str(tmp_path / "stash.png"))
        bob.screenshot(path=str(tmp_path / "friends.png"), full_page=True)
        assert errors == []
        for page in pages.values():
            page.context.close()
    finally:
        web.should_exit = True
        thread.join(10)
        pool.close()
