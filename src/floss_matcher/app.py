# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
import asyncio
import base64
from datetime import datetime
import json
import shutil
import webbrowser
from pathlib import Path

import toga
from toga.style import Pack

from floss_matcher import android_picker, i18n, library, sync
from floss_matcher.links import opens_in_browser
from floss_matcher.page import _js_json, build_page
from floss_matcher.pdf_import import PdfImportError
from floss_matcher.store import EMPTY, adopt_old_data, normalise
from floss_matcher.sync import SyncError


# What each kind of file is called by the desktop, by Android and by iOS.
FILES = {
    "pdf": (["pdf"], ["application/pdf"], ["com.adobe.pdf"]),
    "csv": (["csv", "txt"], ["text/csv", "text/comma-separated-values", "text/plain"],
            ["public.comma-separated-values-text", "public.plain-text"]),
    "photo": (["jpg", "jpeg", "png", "heic", "webp"], ["image/*"], ["public.image"]),
}


class Stitcharr(toga.App):
    @property
    def collection_file(self) -> Path:
        return Path(self.paths.data) / "collection.json"

    @property
    def pattern_root(self) -> Path:
        return Path(self.paths.data) / "patterns"

    def load_collection(self) -> dict:
        path = self.collection_file
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return dict(EMPTY, items=[])
        except (OSError, ValueError):
            # Unreadable file: keep a copy rather than overwrite it.
            shutil.copy2(path, path.with_suffix(".unreadable.json"))
            return dict(EMPTY, items=[])
        state = normalise(raw)
        shutil.copy2(path, path.with_name("collection.previous-launch.json"))  # safety net, refreshed each launch
        if raw != state:  # older format: keep a backup of it, then upgrade
            name = "collection.original-format.json" if isinstance(raw, list) else "collection.before-skein-counts.json"
            backup = path.with_name(name)
            if not backup.exists():
                shutil.copy2(path, backup)
            self.save_collection(state)
        return state

    def save_collection(self, state: dict) -> None:
        path = self.collection_file
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        tmp.replace(path)  # atomic, so a crash can't leave a half-written file

    def on_nav(self, widget, url, **kwargs):
        # Links to other sites (a source, the donation page) open in the default browser, not inside the app.
        if opens_in_browser(url):
            webbrowser.open(url)
            return False
        return True

    def startup(self):
        adopt_old_data(Path(self.paths.data))
        i18n.current = i18n.system_language()
        self.saved = self.load_collection()
        self.view = toga.WebView(style=Pack(flex=1), on_navigation_starting=self.on_nav)
        self.show_page()
        self.main_window = toga.MainWindow(title=self.formal_name, size=(1180, 800))
        self.main_window.content = self.view
        self.main_window.show()
        self.account = sync.Account(Path(self.paths.data))
        self.sync_due = 0.0  # in loop time: 0 means straight away
        self.syncing = self.signing_in = False
        self.sync_note = ""
        self.page_user = self.account.username  # who the page on screen was built for
        self.loop.create_task(self.persist_loop())

    def show_page(self):
        state = dict(self.saved, library=library.list_patterns(self.pattern_root))
        self.view.set_content("https://floss-matcher.invalid/",
                              build_page(state, i18n.current))

    async def persist_loop(self):
        """The page keeps window.__collJSON up to date; write it out when it changes."""
        progress = {}  # pattern id -> what is on disk
        shown = False  # whether the page has been told who is signed in
        reopened = False
        while True:
            await asyncio.sleep(0.25)
            try:
                raw = await self.view.evaluate_javascript("window.__collJSON")
                state = normalise(json.loads(raw)) if raw else None
                if state is not None and state != self.saved:
                    self.save_collection(state)
                    self.saved = state
                    self.sync_due = min(self.sync_due, self.loop.time() + 3)
                if raw and not shown:
                    await self.show_account()
                    await self.call_page("__appSocial", self.account.username)
                    if reopened:  # back where they signed in or out
                        await self.view.evaluate_javascript("document.querySelector('[data-tab=account]').click()")
                        reopened = False
                    shown = True
                elif shown and self.account.username != self.page_user:
                    # signed in, out or renamed: the Friends tab and profile depend on who, so start the page afresh
                    self.page_user = self.account.username
                    self.show_page()
                    shown, reopened = False, True
                    await asyncio.sleep(1)
                    continue
                if not shown:
                    continue
                await self.serve_page()
                command = await self.view.evaluate_javascript("window.__accountCmd||''")
                if command:
                    await self.view.evaluate_javascript("window.__accountCmd=''")
                    await self.account_command(json.loads(command))
                if self.account.username and not self.syncing and self.loop.time() >= self.sync_due:
                    self.syncing = True
                    self.loop.create_task(self.sync_now())
                if await self.view.evaluate_javascript("window.__csvReq||0"):
                    await self.view.evaluate_javascript("window.__csvReq=0")
                    await self.export_csv()
                if await self.view.evaluate_javascript("window.__importReq||0"):
                    await self.view.evaluate_javascript("window.__importReq=0")
                    await self.import_csv()
                marked = await self.view.evaluate_javascript("window.__progJSON||''")
                for pattern_id, value in (json.loads(marked) if marked else {}).items():
                    if progress.get(pattern_id) != value:
                        library.save_progress(self.pattern_root, pattern_id, value)
                        progress[pattern_id] = value
                        self.sync_due = min(self.sync_due, self.loop.time() + 3)
                if await self.view.evaluate_javascript("window.__photoReq||0"):
                    await self.view.evaluate_javascript("window.__photoReq=0")
                    await self.choose_photo()
                command = await self.view.evaluate_javascript("window.__chartCmd||''")
                if command:
                    await self.view.evaluate_javascript("window.__chartCmd=''")
                    await self.chart_command(json.loads(command))
            except Exception as exc:  # keep the loop alive through page reloads
                print(f"collection save skipped: {exc}")


    async def serve_page(self):
        """What the shared friends and feedback code asks of the app."""
        asked = await self.view.evaluate_javascript("window.__apiTake ? window.__apiTake() : ''")
        for request in json.loads(asked) if asked else []:
            self.loop.create_task(self.answer(request))
        renamed = await self.view.evaluate_javascript("window.__renamed||''")
        if renamed:
            await self.view.evaluate_javascript("window.__renamed=''")
            self.account.rename(renamed)
        if await self.view.evaluate_javascript("window.__pictureReq||0"):
            await self.view.evaluate_javascript("window.__pictureReq=0")
            await self.choose_photo("__picturePicked")

    async def answer(self, request):
        status, data = await asyncio.to_thread(self.account.request, request.get("method"), request.get("url"),
                                               request.get("body"), request.get("raw"))
        await self.view.evaluate_javascript(f"window.__apiDone({int(request['id'])},{status},{_js_json(data)})")

    async def show_account(self, **extra):
        info = {"username": self.account.username, "status": self.sync_note, **extra}
        await self.call_page("__account", info)

    async def account_command(self, command):
        op = command.get("op")
        if op == "sync":
            self.sync_due = 0
        elif op == "delete":
            await self.delete_account()
        elif op == "signout":
            await asyncio.to_thread(self.account.sign_out)  # the stash stays on this device
            self.sync_note = i18n.t("account.signed_out")
            await self.show_account()
        elif op == "cancel":
            self.signing_in = False
            await self.show_account()
        elif op == "signin" and not self.signing_in:
            self.signing_in = True
            self.loop.create_task(self.sign_in())

    async def delete_account(self):
        sure = await self.main_window.dialog(toga.ConfirmDialog(
            i18n.t("account.delete_title"), i18n.t("account.delete_app")))
        if not sure:
            return
        status, data = await asyncio.to_thread(self.account.request, "POST", "/api/me/delete", {"username": self.account.username})
        if status == 200:
            self.account.sign_out_locally()
            self.sync_note = i18n.t("account.deleted")
        else:
            self.sync_note = data.get("detail") or i18n.t("account.delete_failed")
        await self.show_account()

    async def sign_in(self):
        try:
            link = await asyncio.to_thread(self.account.start_link)
            await self.show_account(code=link["code"])
            webbrowser.open(link["url"])
            for _ in range(200):  # ten minutes
                await asyncio.sleep(3)
                if not self.signing_in:
                    return
                if await asyncio.to_thread(self.account.finish_link, link["secret"]):
                    self.sync_note, self.sync_due = i18n.t("account.syncing"), 0
                    break
            else:
                self.sync_note = i18n.t("account.timed_out")
        except SyncError as exc:
            self.sync_note = str(exc)
        self.signing_in = False
        await self.show_account()

    async def sync_now(self):
        try:
            sent = await self.view.evaluate_javascript("window.__collJSON")
            mine = normalise(json.loads(sent))
            answer = await asyncio.to_thread(self.account.sync, mine)
            base, delay = answer["state"], 60
            if answer["changed"]:
                applied = await self.view.evaluate_javascript(
                    f"window.__applyState({_js_json(answer['state'])},{_js_json(sent)})")
                if str(applied).lower() not in ("true", "1"):
                    base, delay = mine, 2  # something changed while we were away: merge again
            self.account.remember(base)
            await self.sync_patterns()
            self.sync_note = i18n.t("account.synced_at", time=f"{datetime.now():%H:%M}")
        except SyncError as exc:
            self.sync_note, delay = str(exc), 60
        except Exception as exc:
            self.sync_note, delay = i18n.t("error.sync", reason=exc), 60
        self.sync_due = self.loop.time() + delay
        self.syncing = False
        await self.show_account()

    async def sync_patterns(self):
        answer = await asyncio.to_thread(self.account.sync_patterns, self.pattern_root)
        agreed = {}
        for pattern_id, sent, merged in answer["progress"]:
            agreed[pattern_id] = sent
            # only if nothing was marked while we were away; otherwise the next round merges it
            if library.progress_of(self.pattern_root, pattern_id) == sent:
                if merged != sent:
                    taken = await self.view.evaluate_javascript(
                        f"window.__chartProgress({_js_json(pattern_id)},{_js_json(merged)},{_js_json(sent)})")
                    if str(taken).lower() not in ("true", "1"):
                        continue
                    library.save_progress(self.pattern_root, pattern_id, merged)
                agreed[pattern_id] = merged
        self.account.remember_patterns(agreed)
        if answer["changed"] or any(sent != merged for _, sent, merged in answer["progress"]):
            await self.call_page("__library", library.list_patterns(self.pattern_root))

    async def open_file(self, title, kind):
        """A file the person chooses, as a path the app can read, or None if they back out."""
        extensions, mimes, types = FILES[kind]
        platform = toga.platform.current_platform
        if platform == "android":
            return await android_picker.pick_file(self, self.paths.cache / "import", mimes, f"chosen.{extensions[0]}")
        if platform == "iOS":
            from floss_matcher import ios_picker  # needs Apple's frameworks, so only loaded here

            path = await ios_picker.pick_file(self, types)
        else:
            path = await self.main_window.dialog(toga.OpenFileDialog(title, file_types=extensions))
        return Path(path) if path else None

    async def save_file(self, title, name, kind, data):
        """Keeps a new file where the person chooses. Returns its name, or None if they back out."""
        extensions, mimes, _ = FILES[kind]
        platform = toga.platform.current_platform
        if platform == "android":
            return name if await android_picker.save_file(self, name, mimes[0], data) else None
        if platform == "iOS":
            from floss_matcher import ios_picker

            return name if await ios_picker.save_file(self, self.paths.cache / "export", name, data) else None
        path = await self.main_window.dialog(toga.SaveFileDialog(title, name, extensions[:1]))
        if not path:
            return None
        Path(path).write_bytes(data)
        return Path(path).name

    async def export_csv(self):
        text = await self.view.evaluate_javascript("window.__csv||''")
        if not text:
            return
        name = await self.view.evaluate_javascript("window.__csvName||''")
        name = Path(str(name)).name or f"floss-collection-{datetime.now():%Y-%m-%d}.csv"
        try:
            # BOM so Excel reads the accents and the ≈ in names correctly
            saved = await self.save_file(i18n.t("stash.save_csv"), name, "csv", text.encode("utf-8-sig"))
            if not saved:
                await self.call_page("__exportDone", i18n.t("stash.export_cancelled"))
                return
            await self.call_page("__exportDone", i18n.t("stash.saved_rows", name=saved, count=max(0, text.count(chr(10)) - 1)))
        except Exception as exc:
            await self.call_page("__exportDone", i18n.t("error.save_file", reason=exc), True)

    async def import_csv(self):
        try:
            path = await self.open_file(i18n.t("stash.import_title"), "csv")
            if not path:
                await self.call_page("__exportDone", i18n.t("stash.import_cancelled"))
                return
            if path.stat().st_size > 5_000_000:
                raise ValueError(i18n.t("error.csv_large"))
            await self.call_page("__importCSV", path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            await self.call_page("__exportDone", i18n.t("error.read_file", reason=exc), True)

    async def choose_photo(self, then="__photo"):
        try:
            if toga.platform.current_platform == "android":  # the camera as well as the gallery
                path = await android_picker.pick_photo(self, self.paths.cache / "import")
            else:
                path = await self.open_file(i18n.t("photo.open_title"), "photo")
            if not path or path.stat().st_size > 20_000_000:
                return
            suffix = path.suffix[1:].lower()
            kind = {"jpg": "jpeg", "": "jpeg"}.get(suffix, suffix)
            await self.call_page(then, f"data:image/{kind};base64," + base64.b64encode(path.read_bytes()).decode())
        except Exception as e:  # a bad file mustn't stop the loop that saves the stash
            print("Photo:", e)

    async def call_page(self, function, *args):
        await self.view.evaluate_javascript(f"window.{function}({','.join(json.dumps(x) for x in args)})")

    async def chart_command(self, command):
        """One request from the Patterns tab: add, open, page, delete or list."""
        op, root = command.get("op"), self.pattern_root
        try:
            if op == "export":
                name, data = await asyncio.to_thread(library.export_with_key, self.pattern_root, command["id"], command["rows"])
                if toga.platform.current_platform in ("android", "iOS"):
                    saved = await self.save_file(i18n.t("patterns.save_pdf_title"), name, "pdf", data)
                    await self.call_page("__pdfDone", i18n.t("patterns.saved", name=saved) if saved else i18n.t("common.cancelled"), False)
                    return
                folder = Path.home() / "Desktop"
                out, n = folder / name, 2
                while out.exists():  # never over an earlier copy
                    out, n = folder / f"{name[:-4]} {n}.pdf", n + 1
                out.write_bytes(data)
                await self.call_page("__pdfDone", i18n.t("patterns.saved_desktop", name=out.name), False)
            elif op == "add":
                await self.add_pattern(str(command.get("brand", "dmc")))
            elif op == "open":
                await self.call_page("__chart", *library.load_pattern(root, command["id"]))
            elif op == "page":
                uri = library.page_uri(root, command["id"], command["n"])
                await self.call_page("__chartPage", command["id"], command["n"], uri)
            elif op in ("delete", "list"):
                if op == "delete":
                    library.delete_pattern(root, command["id"])
                    self.sync_due = 0
                await self.call_page("__library", library.list_patterns(root))
        except PdfImportError as exc:
            await self.call_page("__pdfDone", i18n.t("error.add_pattern", reason=exc), True)
        except Exception as exc:
            await self.call_page("__pdfDone", i18n.t("error.wrong", reason=exc), True)

    async def add_pattern(self, brand):
        path = await self.open_file(i18n.t("patterns.open_title"), "pdf")
        if not path:
            await self.call_page("__pdfDone", i18n.t("common.cancelled"))
            return
        await self.call_page("__pdfDone", i18n.t("patterns.reading"))
        # A big chart takes a while to read, so keep it off the window's thread.
        meta = await asyncio.to_thread(library.add_pattern, path, self.pattern_root, brand)
        await self.call_page("__newPalette", meta["name"], meta["threads"])
        await self.call_page("__library", library.list_patterns(self.pattern_root))
        await self.call_page("__chart", meta, {})
        self.sync_due = 0


def main():
    return Stitcharr()
