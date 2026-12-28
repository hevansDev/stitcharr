"""The hosted version against a real, throwaway Postgres. Skipped without one."""
import glob
import json
import re
from urllib.parse import parse_qs, urlparse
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

from fastapi import Request  # noqa: E402
from fastapi.responses import RedirectResponse  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from floss_matcher import library, sync  # noqa: E402
from floss_matcher.page import build_page  # noqa: E402
from stitcharr_server import admin, auth, db  # noqa: E402
from stitcharr_server.app import create_app  # noqa: E402

from test_i18n import pretend, untranslated  # noqa: E402
from test_library import GRID, KEY, chart_pdf  # noqa: E402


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


FAKE = {"github": {"name": "GitHub", "scope": "", "authorize": "https://fake.example/authorize", "token": "", "profile": "",
                   "subject": "id", "suggest": "login", "client_id": "id", "client_secret": "secret"}}


def who(provider, code, redirect, verifier):
    """Stands in for the provider: the code it "issued" is just the person's name."""
    return f"id-{code}", code


def make_app(url, data, **extra):
    return create_app(url, data, secure_cookie=False, providers=FAKE, identify=who, **extra)


def empty(url):
    pool = db.connect(url)
    with pool.connection() as c:
        c.execute("TRUNCATE users, identities, devices, sessions, collections, friendships, skein_requests, invitations, telemetry_counts, telemetry_shades, feedback RESTART IDENTITY CASCADE")
    return pool


def sign_in(client, name, then=""):
    start = client.get("/auth/github", params={"then": then}, follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    return client.get("/auth/github/callback", params={"code": name, "state": state}, follow_redirects=False)


@pytest.fixture
def world(server, tmp_path):
    url, _ = server
    pool = empty(url)
    app = make_app(url, tmp_path / "data")
    clients = []

    def person(name=None):
        client = TestClient(app, headers={"X-Stitcharr": "1"})
        client.__enter__()
        clients.append(client)
        if name:
            assert sign_in(client, name).status_code == 303
            assert client.get("/api/me").json()["username"] == name
        return client

    yield person, pool, app, tmp_path / "data"
    for client in clients:
        client.__exit__(None, None, None)
    pool.close()


def stash(*threads):
    return {"v": 2, "items": [{"k": k, "q": q, "l": {"b": 1, "s": n + 1}} for n, (k, q) in enumerate(threads)]}


def save(client, state, base=None):
    return client.post("/api/sync", json={"base": base, "state": state})


def befriend(a, a_name, b, b_name):
    a.post("/api/friends", json={"username": b_name})
    assert b.post(f"/api/friends/{a_name}/accept").status_code == 200


def test_signing_in_makes_an_account_once(world):
    person, pool, _, _ = world
    ann = person("ann")
    again = person("ann")
    with pool.connection() as c:
        assert [r["username"] for r in c.execute("SELECT username FROM users").fetchall()] == ["ann"]
        assert all(len(r["token_hash"]) == 64 for r in c.execute("SELECT token_hash FROM sessions").fetchall())
    old = ann.cookies["stitcharr"]
    assert ann.post("/api/logout").status_code == 200
    ann.cookies.set("stitcharr", old)
    assert ann.post("/api/sync", json={"state": {}}).status_code == 401, "a signed-out token is dead"
    assert again.get("/api/me").json()["username"] == "ann", "other devices stay signed in"


def test_the_answer_must_come_back_to_the_browser_that_asked(world):
    person = world[0]
    visitor = person()
    visitor.get("/auth/github", follow_redirects=False)
    forged = visitor.get("/auth/github/callback", params={"code": "eve", "state": "made-up"}, follow_redirects=False)
    assert forged.headers["location"] == "/?signin=failed"
    assert visitor.get("/api/me").json()["username"] is None
    assert visitor.get("/auth/google").status_code == 404, "not configured, not offered"


def test_usernames_are_cleaned_and_can_be_changed(world):
    person = world[0]
    first, second = person("ann"), person()
    sign_in(second, "A.n-n")
    assert second.get("/api/me").json()["username"].startswith("ann") and second.get("/api/me").json()["username"] != "ann"
    assert second.post("/api/me/name", json={"username": "ann"}).status_code == 409
    assert second.post("/api/me/name", json={"username": "no spaces"}).status_code == 422
    assert second.post("/api/me/name", json={"username": "Bea"}).json() == {"username": "bea"}
    assert first.get("/api/me").json()["username"] == "ann"


def test_only_what_the_provider_needs_is_asked_for():
    httpx = pytest.importorskip("httpx")
    provider = dict(auth.PROVIDERS["google"], client_id="cid", client_secret="shh")
    url = auth.authorize_url(provider, "https://s.example/auth/google/callback", "st", "verifier")
    query = parse_qs(urlparse(url).query)
    assert query["scope"] == ["openid profile"] and query["code_challenge_method"] == ["S256"] and "shh" not in url

    def answer(request):
        if request.method == "POST":
            assert b"code_verifier=verifier" in request.content
            return httpx.Response(200, json={"access_token": "tok"})
        assert request.headers["authorization"] == "Bearer tok"
        return httpx.Response(200, json={"sub": 42, "given_name": "Ann"})

    assert auth.identify(provider, "c", "r", "verifier", httpx.MockTransport(answer)) == ("42", "Ann")
    assert auth.configured({"GITHUB_CLIENT_ID": "x"}) == {}


def test_plain_http_is_sent_to_https(server, tmp_path):
    url, _ = server
    with TestClient(create_app(url, tmp_path, secure_cookie=True, providers={})) as c:
        r = c.get("/", headers={"x-forwarded-proto": "http", "host": "s.example"}, follow_redirects=False)
        assert (r.status_code, r.headers["location"]) == (308, "https://s.example/")
        assert "max-age" in c.get("/").headers["strict-transport-security"]


def test_no_account_is_needed_to_use_it(world):
    person, _, _, data = world
    guest = person()
    page = guest.get("/")
    assert page.status_code == 200 and 'data-tab="threads"' in page.text and '"username": null' in page.text
    for url in ("/api/friends", "/api/requests", "/api/patterns", "/api/lookup?threads=dmc|310"):
        assert guest.get(url).status_code == 401, url
    assert guest.post("/api/parse", content=b"hello").status_code == 422
    codes = [guest.post("/api/parse", content=b"%PDF-1.4 broken").status_code for _ in range(10)]
    assert codes[-1] == 429, "guests can't keep the server busy"
    assert not data.exists(), "nothing of a guest's is kept"


def test_changes_need_the_header(world):
    with TestClient(world[2]) as c:
        assert c.post("/api/device").status_code == 403


def test_two_devices_are_merged(world):
    ann = world[0]("ann")
    first = save(ann, stash(("dmc|310", 2))).json()
    assert first["rev"] == 1 and not first["changed"]
    phone = save(ann, stash(("dmc|666", 1))).json()
    assert phone["changed"] and [i["k"] for i in phone["state"]["items"]] == ["dmc|310", "dmc|666"]
    removed = save(ann, stash(), first["state"]).json()
    assert [i["k"] for i in removed["state"]["items"]] == ["dmc|666"]
    assert ann.post("/api/sync", content=b"nonsense").status_code == 422
    assert ann.post("/api/sync", content=b"x" * 2_100_000).status_code == 413


def test_an_app_signs_in_through_the_browser(world):
    person, pool, _, _ = world
    app_side, browser = person(), person()
    link = app_side.post("/api/device").json()
    assert app_side.post("/api/device/poll", json={"secret": link["secret"]}).json() == {"token": None}
    assert "Continue with GitHub" in browser.get(f"/link/{link['code']}").text
    assert browser.post(f"/api/device/{link['code']}/approve").status_code == 401
    assert sign_in(browser, "ann", then=link["code"]).headers["location"] == f"/link/{link['code']}"
    assert link["code"] in browser.get(f"/link/{link['code']}").text
    assert app_side.post("/api/device/poll", json={"secret": link["secret"]}).json()["token"] is None, "not until approved"
    assert browser.post(f"/api/device/{link['code']}/approve").status_code == 200
    got = app_side.post("/api/device/poll", json={"secret": link["secret"]}).json()
    assert got["username"] == "ann" and got["token"]
    assert app_side.post("/api/device/poll", json={"secret": link["secret"]}).status_code == 410, "once only"


def test_an_old_account_can_be_taken_over(world):
    person, pool, _, _ = world
    with pool.connection() as c:
        c.execute("INSERT INTO users (username) VALUES ('hugh')")
        c.execute("INSERT INTO collections SELECT id, 1, '{\"items\": [{\"k\": \"dmc|310\", \"q\": 1}]}' FROM users")
    visitor = person("newbie")
    admin.adopt(pool, "hugh", "newbie")
    sign_in(visitor, "newbie")
    assert visitor.get("/api/me").json()["username"] == "hugh"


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
    assert ann.post("/api/me/delete", json={"username": "bob"}).status_code == 403
    assert ann.post("/api/me/delete", json={"username": "ann"}).status_code == 200
    assert not (data / "1").exists()
    assert ann.get("/api/patterns").status_code == 401


def test_pictures_are_checked_and_shown_to_signed_in_people_only(world):
    person = world[0]
    ann, bob, visitor = person("ann"), person("bob"), person()
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 40
    assert ann.put("/api/me/picture", content=b"<svg onload=alert(1)>").status_code == 422
    assert ann.put("/api/me/picture", content=png + b"0" * 100_000).status_code == 413
    assert ann.put("/api/me/picture", content=png).status_code == 200
    seen = bob.get("/api/users/ann/picture")
    assert seen.content == png and seen.headers["content-type"] == "image/png"
    assert visitor.get("/api/users/ann/picture").status_code == 401
    assert ann.delete("/api/me/picture").status_code == 200
    assert bob.get("/api/users/ann/picture").status_code == 404


def test_recently_active_strangers_are_suggested(world):
    person, pool, _, _ = world
    ann, _, _ = person("ann"), person("bob"), person("cat")
    person("idle")
    with pool.connection() as c:
        c.execute("UPDATE users SET seen = now() - interval '40 days' WHERE username = 'idle'")
    assert sorted(ann.get("/api/suggested").json()) == ["bob", "cat"]
    ann.post("/api/friends", json={"username": "bob"})
    assert ann.get("/api/suggested").json() == ["cat"]


def test_an_invitation_makes_one_friend(world):
    person = world[0]
    ann, visitor, eve = person("ann"), person(), person("eve")
    token = ann.post("/api/invites").json()["url"].rsplit("/", 1)[1]
    assert "has invited you" in visitor.get(f"/invite/{token}").text
    assert "your own invitation" in ann.get(f"/invite/{token}").text
    assert ann.post(f"/api/invites/{token}/accept").status_code == 410
    assert sign_in(visitor, "bob", then=token).headers["location"] == f"/invite/{token}"
    assert visitor.post(f"/api/invites/{token}/accept").status_code == 200
    assert ann.get("/api/friends").json()["friends"] == ["bob"]
    assert eve.post(f"/api/invites/{token}/accept").status_code == 410, "used up"
    assert "has been used" in eve.get(f"/invite/{token}").text


def test_privacy_settings_hide_a_person_and_their_stash(world):
    person = world[0]
    ann, bob = person("ann"), person("bob")
    bob.post("/api/sync", json={"base": None, "state": stash(("dmc|310", 1))})
    assert bob.get("/api/me/privacy").json() == {"suggestable": True, "share_stash": True}
    assert bob.put("/api/me/privacy", json={"suggestable": False, "share_stash": False}).status_code == 200
    assert ann.get("/api/suggested").json() == []
    ann.post("/api/friends", json={"username": "bob"})
    bob.post("/api/friends/ann/accept")
    assert ann.get("/api/friends/bob/stash").json() == {}
    assert ann.get("/api/lookup", params={"threads": "dmc|310"}).json() == {"dmc|310": []}


def test_telemetry_keeps_counts_and_colours_but_nobody(world):
    person, pool, _, _ = world
    visitor = person()
    report = {"events": ["visit", "tab:threads", "rm -rf"], "shades": [
        {"k": "anchor|1219", "name": "Sea <b>", "colours": ["#112233", "nonsense"]}, {"k": "bad", "colours": ["#000000"]}]}
    assert visitor.post("/api/telemetry", json=report).status_code == 200
    visitor.post("/api/telemetry", json=report)
    assert visitor.post("/api/telemetry", content=b"[").status_code == 422
    with pool.connection() as c:
        assert {r["event"]: r["n"] for r in c.execute("SELECT * FROM telemetry_counts").fetchall()} == {"visit": 2, "tab:threads": 2}
        assert c.execute("SELECT * FROM telemetry_shades").fetchall() == [
            {"thread": "anchor|1219", "name": "Sea b", "colours": "#112233", "n": 2}]


def test_feedback_keeps_the_message_and_only_the_listed_details(world, capsys):
    person, pool, _, _ = world
    visitor = person()
    sent = {"message": " It \x1b[31mbroke ", "contact": "", "details": {"screen": "threads", "stash": "secret", "threads": 3}}
    assert visitor.post("/api/feedback", json=sent).status_code == 200
    assert visitor.post("/api/feedback", json={"message": "  "}).status_code == 422
    assert visitor.post("/api/feedback", json={"message": "x" * 2001}).status_code == 422
    with pool.connection() as c:
        [row] = c.execute("SELECT * FROM feedback").fetchall()
    assert row["message"] == "It \x1b[31mbroke" and row["details"] == {"screen": "threads", "threads": "3"}
    assert admin.safe(row["message"]) == "It ?[31mbroke"
    codes = [visitor.post("/api/feedback", json={"message": "again"}).status_code for _ in range(10)]
    assert codes[-1] == 429


def test_the_sites_files_change_address_when_they_change(world):
    visitor = world[0]()
    page = visitor.get("/").text
    for name in ("web.js", "web.css"):
        [address] = re.findall(rf'/static/{name}\?v=[0-9a-f]{{12}}', page)
        assert visitor.get(address).status_code == 200


def test_a_friend_can_be_asked_to_pick_several_threads(world):
    person = world[0]
    ann, bob = person("ann"), person("bob")
    pick = {"to": "bob", "threads": ["dmc|310", "dmc|666", "dmc|310"], "note": "For Fox"}
    assert ann.post("/api/requests/pick", json=pick).status_code == 404, "not friends yet"
    ann.post("/api/friends", json={"username": "bob"})
    bob.post("/api/friends/ann/accept")
    assert ann.post("/api/requests/pick", json=pick).status_code == 200
    ann.post("/api/requests/pick", json=pick)
    assert sorted(r["thread"] for r in bob.get("/api/requests").json()["incoming"]) == ["dmc|310", "dmc|666"]
    assert ann.post("/api/requests/pick", json={"to": "bob", "threads": ["<x>"]}).status_code == 422


@pytest.fixture
def live(server, tmp_path):
    uvicorn = pytest.importorskip("uvicorn")
    url, _ = server
    pool = empty(url)
    port = free_port()
    address = f"http://127.0.0.1:{port}"
    providers = {"github": {**FAKE["github"], "authorize": f"{address}/fake-provider"}}
    app = create_app(url, tmp_path / "data", secure_cookie=False, providers=providers, identify=who, public_url=address)

    def fake_provider(request: Request, redirect_uri: str, state: str):
        return RedirectResponse(f"{redirect_uri}?code={request.cookies['person']}&state={state}", 303)

    app.router.routes.insert(0, APIRoute("/fake-provider", fake_provider))
    web = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
    thread = threading.Thread(target=web.run, daemon=True)
    thread.start()
    while not web.started:
        time.sleep(0.05)
    try:
        yield address, pool
    finally:
        web.should_exit = True
        thread.join(10)
        pool.close()


def test_the_apps_client_signs_in_and_syncs(live, tmp_path):
    address, _ = live
    account = sync.Account(tmp_path / "laptop", address)
    link = account.start_link()
    assert not account.finish_link(link["secret"])
    with httpx_client(address) as browser:
        sign_in(browser, "ann", then=link["code"])
        browser.post(f"/api/device/{link['code']}/approve")
    assert account.finish_link(link["secret"]) and account.username == "ann"
    assert (tmp_path / "laptop" / "account.json").stat().st_mode & 0o077 == 0
    first = account.sync(stash(("dmc|310", 1)))
    account.remember(first["state"])
    again = sync.Account(tmp_path / "laptop", address)
    assert again.username == "ann", "still signed in after a restart"
    emptied = again.sync(stash())
    assert emptied["state"]["items"] == [], "a removal is sent, not undone"
    again.sign_out()
    assert not (tmp_path / "laptop" / "account.json").exists()
    with pytest.raises(sync.SyncError):
        sync.Account(tmp_path / "laptop", address).sync(stash())
    with pytest.raises(ValueError):
        sync.Account(tmp_path, "http://example.com")


def httpx_client(address):
    import httpx

    return httpx.Client(base_url=address, headers={"X-Stitcharr": "1"})


def as_person(page, address, name):
    """Who the stand-in provider will say is signing in, in this browser."""
    page.context.add_cookies([{"name": "person", "value": name, "url": address}])


def visit(browser, address, errors):
    context = browser.new_context()
    page = context.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: errors.append("a browser pop-up, which the apps can't show: " + d.message))
    page.goto(address)
    return page


def add_thread(page, text):
    page.click("[data-tab=threads]")
    page.fill("#tin", text)
    page.press("#tin", "Enter")


def join(page, name):
    as_person(page, page.url, name)
    page.click("[data-tab=account]")
    page.click("[data-acct=signin]")
    page.wait_for_selector(f"text=Signed in as {name}", state="attached")
    page.wait_for_selector("text=Synced at", state="attached")


def test_in_a_browser(live, browser, tmp_path):
    address, pool = live
    errors = []
    ann, bob = visit(browser, address, errors), visit(browser, address, errors)

    bob.click("[data-tab=friends]")
    bob.click("#frjoin")
    assert bob.is_visible("[data-acct=signin] >> nth=0"), "the Friends tab's Sign in leads to the sign-in buttons"
    add_thread(bob, "dmc 310 x2")
    bob.wait_for_timeout(600)
    bob.reload()
    bob.click("[data-tab=threads]")
    assert "310" in bob.inner_text("#tres"), "kept in the browser without an account"
    chart_pdf(tmp_path / "fox.pdf", [KEY, GRID])
    bob.click("[data-tab=pattern]")
    with bob.expect_file_chooser() as chooser:
        bob.click("#ppdf")
    chooser.value.set_files(str(tmp_path / "fox.pdf"))
    bob.wait_for_selector("#pview:not([hidden])")
    bob.reload()
    bob.click("[data-tab=pattern]")
    bob.wait_for_selector("#plist >> text=fox")
    with pool.connection() as c:
        assert c.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == 0

    join(bob, "bob")
    bob.click("[data-tab=threads]")
    assert "310" in bob.inner_text("#tres"), "what was added first joined the account"
    bob.click("[data-tab=pattern]")
    bob.wait_for_selector("#plist >> text=fox")
    bob.click("#plist [data-open]")
    bob.wait_for_selector("#pview:not([hidden])")
    with bob.expect_download() as download:
        bob.click("#cexport")
    assert download.value.suggested_filename == "fox (substitutes).pdf"
    bob.click("#cback")

    elsewhere = visit(browser, address, errors)
    join(elsewhere, "bob")
    elsewhere.click("[data-tab=threads]")
    assert "310" in elsewhere.inner_text("#tres")
    add_thread(elsewhere, "dmc 666")
    elsewhere.wait_for_timeout(2500)
    bob.click("[data-tab=account]")
    bob.click("[data-acct=sync]")
    bob.wait_for_selector("#tres >> text=666", state="attached")  # the site's policy forbids eval

    join(ann, "ann")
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
    ann.fill("dialog.ask input", "please")
    ann.click("dialog.ask button[value=yes]")
    ann.wait_for_selector("#frfound >> text=Asked")
    ann.click("#frlist [data-act=stash]")
    ann.wait_for_selector(".fr-shade >> text=DMC 310")
    assert "bob’s stash · 2 threads, 3 skeins" in ann.text_content("#frstash")
    ann.screenshot(path=str(tmp_path / "theirs.png"))

    bob.click("[data-tab=account]")
    bob.screenshot(path=str(tmp_path / "me.png"))  # any real picture will do
    with bob.expect_file_chooser() as chooser:
        bob.click("#frpic")
    chooser.value.set_files(str(tmp_path / "me.png"))
    bob.wait_for_selector("#frpic >> xpath=../span/img")
    ann.click("#frinvite")
    ann.wait_for_selector("#frlink", state="visible")
    cat = visit(browser, address, errors)
    as_person(cat, address, "cat")
    cat.goto(ann.input_value("#frlink"))
    cat.click("text=Continue with GitHub")
    cat.click("#ok")
    cat.wait_for_selector("text=You are now friends.")
    cat.context.close()
    bob.screenshot(path=str(tmp_path / "friends.png"), full_page=True)

    bob.click("[data-tab=threads]")
    bob.click("#fbopen")
    bob.fill("#fbtext", "The box map is lovely")
    bob.click("#fb summary")
    assert "screen: threads" in bob.inner_text("#fbdetails")
    bob.set_viewport_size({"width": 360, "height": 740})
    bob.screenshot(path=str(tmp_path / "feedback.png"))
    bob.click("#fbsend")
    bob.wait_for_selector("#fbmsg >> text=Thank you")
    bob.click("#fbclose")
    with pool.connection() as c:
        assert c.execute("SELECT details->>'screen' AS s FROM feedback").fetchone()["s"] == "threads"
    bob.click("[data-tab=pattern]")
    bob.click("#plist [data-open]")
    bob.click("#cask")
    bob.wait_for_selector("#pickhas >> text=ann has 0 of")
    bob.click("#picksend")
    bob.wait_for_selector("#ppdfmsg >> text=Asked", state="attached")
    ann.click("[data-tab=friends]")
    ann.wait_for_selector("#frreq >> text=Not in your stash")
    bob.click("#cback")
    bob.click("[data-tab=account]")
    bob.uncheck("#setsuggest")
    bob.set_viewport_size({"width": 360, "height": 740})
    bob.screenshot(path=str(tmp_path / "settings.png"), full_page=True)
    assert bob.evaluate_handle("document.documentElement").evaluate("e => e.scrollWidth") <= 360
    bob.fill("#setuser", "bobby")
    bob.press("#setuser", "Enter")
    bob.wait_for_selector("#setuser[value=bobby]", state="attached")
    bob.click("[data-tab=account]")
    bob.click("[data-acct=signout]")
    bob.wait_for_selector("text=No account needed", state="attached")
    bob.click("[data-tab=threads]")
    assert "310" not in bob.inner_text("#tres"), "signing out takes the account's data with it"
    assert errors == []
    for page in (ann, bob, elsewhere):
        page.context.close()


def signed_in_app(address, folder, name):
    account = sync.Account(folder, address)
    link = account.start_link()
    with httpx_client(address) as browser:
        sign_in(browser, name, then=link["code"])
        browser.post(f"/api/device/{link['code']}/approve")
    assert account.finish_link(link["secret"])
    return account


def app_sync(account, root):
    answer = account.sync_patterns(root)
    for i, _, merged in answer["progress"]:
        library.save_progress(root, i, merged)
    account.remember_patterns({i: merged for i, _, merged in answer["progress"]})
    return answer


def test_patterns_and_stitching_follow_the_account(live, tmp_path):
    address, _ = live
    laptop, phone = [signed_in_app(address, tmp_path / n, "ann") for n in ("laptop", "phone")]
    here, there = tmp_path / "laptop" / "patterns", tmp_path / "phone" / "patterns"
    here.mkdir(parents=True), there.mkdir(parents=True)
    chart_pdf(tmp_path / "fox.pdf", [KEY, GRID])
    meta = library.add_pattern(tmp_path / "fox.pdf", here)
    i = meta["id"]
    page = str(next(n for n, p in enumerate(meta["pages"]) if p["cells"]))
    cells = [f"{c},{r}" for c, r, _ in meta["pages"][int(page)]["cells"]]
    app_sync(laptop, here)
    assert app_sync(phone, there)["changed"]
    assert library.load_pattern(there, i)[0] == library.load_pattern(here, i)[0], "the same pattern, not a second reading of it"
    assert library.page_uri(there, i, 0) == library.page_uri(here, i, 0)

    library.save_progress(here, i, {"done": {page: [cells[0]]}, "subs": {"dmc|310": "dmc|666"}})
    library.save_progress(there, i, {"done": {page: [cells[1]]}})
    app_sync(laptop, here), app_sync(phone, there), app_sync(laptop, here)
    for root in (here, there):
        kept = library.progress_of(root, i)
        assert kept["done"][page] == sorted(cells[:2]) and kept["subs"] == {"dmc|310": "dmc|666"}

    library.delete_pattern(here, i)
    app_sync(laptop, here)
    assert app_sync(phone, there)["changed"] and not library.pattern_ids(there)
    assert list((tmp_path / "phone" / "patterns-removed").iterdir()), "kept aside, in case it was a mistake"


def test_a_pattern_from_a_device_is_checked_before_it_is_kept(world):
    ann = world[0]("ann")
    for body in (b"junk", b"PK\x05\x06" + bytes(18)):
        assert ann.put("/api/patterns/123/bundle", content=body).status_code == 422
    assert ann.get("/api/patterns").json() == []


def test_the_apps_page_has_friends_through_the_app(live, browser, tmp_path):
    address, _ = live
    ann = signed_in_app(address, tmp_path / "ann", "ann")
    bob = signed_in_app(address, tmp_path / "bob", "bob")
    assert ann.request("POST", "/api/friends", {"username": "bob"})[0] == 200
    assert bob.request("POST", "/api/friends/ann/accept")[0] == 200
    bob.sync(stash(("dmc|666", 2)))
    assert ann.request("GET", "https://elsewhere.example/api/friends")[0] == 400
    assert ann.request("GET", "/api/../admin")[0] == 400

    (tmp_path / "app.html").write_text(build_page(stash()), encoding="utf-8")
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto((tmp_path / "app.html").as_uri())
    page.evaluate("window.__appSocial('ann')")

    def pump():
        for _ in range(10):
            page.wait_for_timeout(100)
            asked = page.evaluate("window.__apiTake()")
            for r in json.loads(asked) if asked else []:
                status, data = ann.request(r["method"], r["url"], r["body"], r["raw"])
                page.evaluate("([i, s, d]) => window.__apiDone(i, s, d)", [r["id"], status, data])

    page.click("[data-tab=friends]")
    pump()
    page.click("#frlist [data-act=stash]")
    pump()
    assert "666" in page.inner_text("#frstash")
    page.click("#frstash [data-act=ask]")
    page.fill("dialog.ask input", "please")
    page.click("dialog.ask button[value=yes]")
    pump()
    assert bob.request("GET", "/api/requests")[1]["incoming"][0]["note"] == "please"
    page.click("#fbopen")
    page.fill("#fbtext", "from the app")
    page.click("#fbsend")
    pump()
    assert "Thank you" in page.inner_text("#fbmsg")
    assert not errors


def test_the_apps_page_works_where_browser_storage_is_refused(browser, tmp_path):
    (tmp_path / "app.html").write_text(build_page(stash()), encoding="utf-8")
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("Object.defineProperty(window, 'localStorage', {get() { throw new Error('refused'); }})")
    page.goto((tmp_path / "app.html").as_uri())
    page.evaluate("window.__appSocial(null)")
    assert page.is_visible("#fbopen") and not errors


def test_an_open_website_picks_up_another_devices_patterns_by_itself(live, browser, tmp_path):
    address, _ = live
    errors = []
    ann = visit(browser, address, errors)
    join(ann, "ann")
    laptop = signed_in_app(address, tmp_path / "laptop", "ann")
    here = tmp_path / "laptop" / "patterns"
    here.mkdir(parents=True)
    chart_pdf(tmp_path / "fox.pdf", [KEY, GRID])
    meta = library.add_pattern(tmp_path / "fox.pdf", here)
    app_sync(laptop, here)
    ann.click("[data-tab=pattern]")
    ann.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    ann.wait_for_selector("#plist >> text=fox")
    ann.click("#plist [data-open]")
    ann.wait_for_selector("#pview", state="visible")
    ann.wait_for_timeout(800)
    n, page_ = next((n, p) for n, p in enumerate(meta["pages"]) if p["cells"])
    cell = f"{page_['cells'][0][0]},{page_['cells'][0][1]}"
    library.save_progress(here, meta["id"], {"done": {str(n): [cell]}})
    app_sync(laptop, here)
    ann.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    ann.wait_for_function("([i, c, n]) => (window.__progJSON && JSON.parse(window.__progJSON)[i].done[n] || []).includes(c)",
                          arg=[meta["id"], cell, str(n)])
    assert not errors


def test_the_website_and_its_link_pages_are_all_catalogue_words(live, browser, tmp_path, monkeypatch):
    pretend(monkeypatch, tmp_path)
    address, _ = live
    errors, missed = [], []
    ann = visit(browser, address, errors)

    def look(page, stage, *typed):
        page.wait_for_timeout(300)
        missed.extend(f"{stage} | {x}" for x in untranslated(page, "ann", "A", *typed))  # and the initial

    look(ann, "guest")
    ann.click("[data-tab=account]")
    look(ann, "account")
    ann.click("[data-tab=pattern]")
    look(ann, "patterns")
    as_person(ann, address, "ann")
    ann.click("[data-tab=account]")
    ann.click("[data-acct=signin]")
    ann.wait_for_function("() => document.querySelector('#acct small')")
    ann.click("[data-tab=account]")
    look(ann, "signed in")
    ann.click("[data-acct=delete]")
    look(ann, "delete?")
    ann.click("dialog.ask [value=no]")
    code = sync.Account(tmp_path / "laptop", address).start_link()["code"]
    ann.goto(f"{address}/link/{code}")
    look(ann, "link", code)
    ann.click("#ok")
    look(ann, "linked", code)
    ann.goto(f"{address}/invite/{'x' * 43}")
    look(ann, "used invitation")
    assert not missed, "\n".join(dict.fromkeys(missed))
    assert not errors
