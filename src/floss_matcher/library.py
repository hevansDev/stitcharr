# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""The patterns kept on this computer: one folder each, beside the stash file.

<root>/<id>/meta.json       name, threads and pages (never changes after import)
<root>/<id>/progress.json   stitches marked off and any grid set by hand
<root>/<id>/page-N.png      page pictures
<root>/<id>/chart.pdf       a copy of the original
"""
import base64
import io
import json
import re
import shutil
import time
import zipfile
from pathlib import Path

from floss_matcher import i18n
from floss_matcher.chart import read_chart
from floss_matcher.key_page import with_key_page
from floss_matcher.pdf_import import find_threads, page_texts


def _write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value), encoding="utf-8")
    tmp.replace(path)


def _read(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _folder(root, pattern_id):
    if not str(pattern_id).isdigit():
        raise ValueError(i18n.t("error.not_pattern"))
    return Path(root) / str(pattern_id)


def add_pattern(pdf, root, default_brand="dmc"):
    """Reads a chart PDF into the library and returns its meta."""
    pdf, root = Path(pdf), Path(root)
    threads = find_threads(page_texts(pdf), default_brand)  # also checks size, pages and password
    pattern_id = str(int(time.time() * 1000))
    building = root / f".{pattern_id}"
    building.mkdir(parents=True)
    try:
        pages = []
        for n, (picture, info) in enumerate(read_chart(pdf, threads)):
            (building / f"page-{n}.png").write_bytes(picture)
            pages.append(info)
        shutil.copy2(pdf, building / "chart.pdf")
        meta = {"id": pattern_id, "name": pdf.stem, "threads": threads, "pages": pages}
        _write(building / "meta.json", meta)
        building.rename(root / pattern_id)
    finally:
        shutil.rmtree(building, ignore_errors=True)
    return meta


def summary(meta, progress):
    done = progress.get("done", {})
    total = marked = 0
    for n, page in enumerate(meta["pages"]):
        cells = {f"{c},{r}" for c, r, _ in page["cells"]}
        total += len(cells)
        marked += len(cells & set(done.get(str(n), [])))
    return {"id": meta["id"], "name": meta["name"], "pages": len(meta["pages"]),
            "threads": len(meta["threads"]), "total": total, "done": marked}


def list_patterns(root):
    """Newest first. A folder that can't be read is left alone and left out."""
    out = []
    for folder in sorted(Path(root).glob("[0-9]*"), reverse=True):
        meta = _read(folder / "meta.json")
        if meta:
            out.append(summary(meta, _read(folder / "progress.json", {})))
    return out


def load_pattern(root, pattern_id):
    folder = _folder(root, pattern_id)
    meta = _read(folder / "meta.json")
    if not meta:
        raise ValueError(i18n.t("error.pattern_damaged"))
    return meta, _read(folder / "progress.json", {})


def page_uri(root, pattern_id, n):
    data = (_folder(root, pattern_id) / f"page-{int(n)}.png").read_bytes()
    return "data:image/png;base64," + base64.b64encode(data).decode()


def save_progress(root, pattern_id, progress):
    folder = _folder(root, pattern_id)
    if folder.is_dir() and isinstance(progress, dict):
        _write(folder / "progress.json", progress)


def delete_pattern(root, pattern_id):
    shutil.rmtree(_folder(root, pattern_id), ignore_errors=True)


def export_with_key(root, pattern_id, rows) -> tuple[str, bytes]:
    """The chart with its substitutes listed in front, and a file name for it."""
    meta = load_pattern(root, pattern_id)[0]
    name = re.sub(r"[^\w .()-]", "_", meta["name"])[:80] or "pattern"
    return name + " (substitutes).pdf", with_key_page(_folder(root, pattern_id) / "chart.pdf", meta["name"], rows)


# ---------- carrying a pattern from one device to another ----------
MAX_UNPACKED = 80 * 1024 * 1024
THREAD = re.compile(r"(dmc|anchor|cosmo|madeira) .{1,20}")


def pack(root, pattern_id) -> bytes:
    """Everything about a pattern but the stitching, which is merged separately."""
    folder = _folder(root, pattern_id)
    meta = load_pattern(root, pattern_id)[0]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name in ["meta.json", "chart.pdf", *(f"page-{n}.png" for n in range(len(meta["pages"])))]:
            z.write(folder / name, name)
    return out.getvalue()


def _check(meta, pattern_id):
    ok = (isinstance(meta, dict) and meta.get("id") == pattern_id and isinstance(meta.get("name"), str)
          and len(meta["name"]) <= 200 and isinstance(meta.get("threads"), list)
          and all(isinstance(t, str) and THREAD.fullmatch(t) for t in meta["threads"])
          and isinstance(meta.get("pages"), list) and 0 < len(meta["pages"]) <= 200
          and all(isinstance(p, dict) and isinstance(p.get("cells"), list)
                  and all(isinstance(c, list) and len(c) == 3 and all(isinstance(v, int) for v in c) for c in p["cells"])
                  for p in meta["pages"]))
    if not ok:
        raise ValueError(i18n.t("error.not_pattern"))


def unpack(root, pattern_id, data) -> None:
    """Puts a packed pattern in the library. Nothing but the files a pattern has is written."""
    target = _folder(root, pattern_id)
    building = Path(root) / f".{int(pattern_id)}"
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                raise ValueError(i18n.t("error.pattern_large"))
            meta = json.loads(z.read("meta.json"))
            _check(meta, str(pattern_id))
            building.mkdir(parents=True)
            _write(building / "meta.json", meta)
            for name in ["chart.pdf", *(f"page-{n}.png" for n in range(len(meta["pages"])))]:
                content = z.read(name)
                if not content.startswith(b"%PDF" if name == "chart.pdf" else b"\x89PNG"):
                    raise ValueError(i18n.t("error.not_pattern"))
                (building / name).write_bytes(content)
        building.rename(target)
    except (KeyError, zipfile.BadZipFile) as exc:
        raise ValueError(i18n.t("error.not_pattern")) from exc
    finally:
        shutil.rmtree(building, ignore_errors=True)


def pattern_ids(root) -> set[str]:
    """Every pattern folder, readable or not: a damaged one must not look like a deleted one."""
    return {f.name for f in Path(root).glob("[0-9]*") if f.is_dir() and f.name.isdigit()}


def progress_of(root, pattern_id) -> dict:
    return _read(_folder(root, pattern_id) / "progress.json", {})
