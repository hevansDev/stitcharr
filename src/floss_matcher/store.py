# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Save-file format. Kept free of any GUI imports so it can be tested on its own."""

import re
import shutil
from pathlib import Path

EMPTY = {"v": 2, "sort": "date-new", "items": [], "patterns": [], "cols": 6, "rows": 3, "per": 6, "spare": 0, "nbox": 1, "showde": False, "theme": "system", "addbrand": "", "layout": None,
         "boxes": [{"cols": 6, "rows": 3, "per": 6}]}


CUSTOM_KEY = re.compile(r"(dmc|anchor|cosmo|madeira)\|[a-z0-9]{1,12}")
HEX = re.compile(r"#[0-9a-fA-F]{6}")

def _is_slot(x) -> bool:
    return isinstance(x, dict) and all(isinstance(x.get(n), int) and not isinstance(x.get(n), bool) and x[n] >= 1 for n in ("b", "s"))


def normalise(data) -> dict:
    """Accept the original format (a plain list of "brand|number" strings) or
    the v2 format, and return v2. Nothing is ever discarded: entries from the
    original format keep their order and simply have no date (t = None)."""
    if isinstance(data, list):
        data = {"items": data}
    if not isinstance(data, dict):
        return dict(EMPTY, items=[], patterns=[], boxes=[dict(EMPTY["boxes"][0])])
    items = []
    for x in data.get("items", []):
        if isinstance(x, str):
            items.append({"k": x, "t": None, "q": 1, "l": None})
        elif isinstance(x, dict) and isinstance(x.get("k"), str):
            t = x.get("t")
            q = x.get("q")
            q = min(int(q), 999) if isinstance(q, int) and not isinstance(q, bool) and q >= 0 else 1
            loc = x.get("l")
            if not _is_slot(loc):
                loc = None
            else:
                more = [{"b": x["b"], "s": x["s"]} for x in loc.get("more") or [] if _is_slot(x)][:max(0, q - 1)]
                loc = {"b": loc["b"], "s": loc["s"], **({"more": more} if more else {})}
            items.append({"k": x["k"], "t": t if isinstance(t, (int, float)) else None, "q": q, "l": loc})
    patterns = [
        {"id": q.get("id"), "name": q["name"], "text": q["text"], "brand": q.get("brand", "dmc")}
        for q in data.get("patterns", [])
        if isinstance(q, dict) and isinstance(q.get("name"), str) and isinstance(q.get("text"), str)
    ]
    custom = {}  # the person's own colours for a thread, whether or not the library has its number
    for c in data.get("custom") or []:
        if not (isinstance(c, dict) and isinstance(c.get("k"), str) and CUSTOM_KEY.fullmatch(c["k"])):
            continue
        colours = c.get("colours") if isinstance(c.get("colours"), list) else []
        colours = [x.lower() for x in colours if isinstance(x, str) and HEX.fullmatch(x)][:4]
        name = c.get("name") if isinstance(c.get("name"), str) else ""
        if colours:
            custom[c["k"]] = {"k": c["k"], "name": re.sub(r"[<>&\"'`\\]", "", name).strip()[:60], "colours": colours}

    def num(name, lo, hi, default):
        v = data.get(name)
        return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else default

    legacy = {"cols": num("cols", 1, 30, 6), "rows": num("rows", 1, 26, 3), "per": num("per", 1, 50, 6)}
    # Boxes are a flat list, one entry per box, so box numbers in saved locations never shift.
    # An entry that can't be read takes the shape of the box before it (or the old single-shape settings).
    def box(g):
        if not isinstance(g, dict):
            return None
        out = {}
        for name, hi in (("cols", 30), ("rows", 26), ("per", 50)):
            v = g.get(name)
            if not (isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= hi):
                return None
            out[name] = v
        merges = []  # [row, column, down, across] rectangles of compartments joined into one
        for m in g.get("merges") or []:
            if not (isinstance(m, list) and len(m) == 4 and all(isinstance(n, int) and not isinstance(n, bool) for n in m)):
                continue
            r, c, h, w = m
            inside = r >= 0 and c >= 0 and h >= 1 and w >= 1 and h * w > 1 and r + h <= out["rows"] and c + w <= out["cols"]
            clear = all(r + h <= a or a + d <= r or c + w <= b or b + e <= c for a, b, d, e in merges)
            if inside and clear:
                merges.append(m)
        if merges:
            out["merges"] = merges
        return out

    raw = data.get("boxes")
    boxes = []
    if isinstance(raw, list) and raw:
        for g in raw[:99]:
            boxes.append(box(g) or (dict(boxes[-1]) if boxes else dict(legacy)))
    else:
        boxes = [dict(legacy) for _ in range(num("nbox", 1, 99, 1))]
    lay = data.get("layout")
    layout = None
    if isinstance(lay, dict):
        layout = {"mode": lay.get("mode") if lay.get("mode") in ("fam-num", "rainbow", "brand-num") else "fam-num",
                  "split": bool(lay.get("split")), "auto": lay.get("auto") is not False}
    first = boxes[0]
    spare = num("spare", 0, min(g["per"] for g in boxes) - 1, 0)
    # The old single-shape fields stay in the file, describing box 1, so older readers still work.
    geometry = {"cols": first["cols"], "rows": first["rows"], "per": first["per"], "spare": spare,
                "nbox": len(boxes), "boxes": boxes, "showde": bool(data.get("showde", False)),
                "theme": data.get("theme") if data.get("theme") in ("system", "light", "dark") else "system",
                "addbrand": data.get("addbrand") if data.get("addbrand") in ("dmc", "anchor", "cosmo", "madeira") else "",
                "layout": layout}
    return {"v": 2, "sort": data.get("sort") or "date-new", "items": items, "patterns": patterns,
            **({"custom": list(custom.values())[:500]} if custom else {}), **geometry}


def adopt_old_data(data: Path) -> None:
    """Windows names the data folder after the app, so copy across what was
    saved under the old name. The old folder is left as it was."""
    old = data.parent.parent / "Floss Matcher" / data.name
    if old != data and (old / "collection.json").exists() and not (data / "collection.json").exists():
        shutil.copytree(old, data, dirs_exist_ok=True)


def merge(base, mine, theirs) -> dict:
    """Three-way merge of two copies of a stash that were last alike at `base`
    (None if they have never been synced). Whatever only one side changed is
    taken from that side, removals included. Where both changed the same thing,
    `mine` wins."""
    fresh = base is None
    base, mine, theirs = normalise(base or {}), normalise(mine), normalise(theirs)

    def pick(b, m, t):
        return t if m == b else m

    def by(rows, field):
        return {row[field]: row for row in rows}

    def three(b, m, t):
        """Merge keyed entries, keeping the order of `theirs` with new ones of `mine` after."""
        out = {}
        for k in [*t, *(k for k in m if k not in t)]:
            value = pick(b.get(k), m.get(k), t.get(k))
            if value is not None:
                out[k] = value
        return out

    items = list(three(by(base["items"], "k"), by(mine["items"], "k"), by(theirs["items"], "k")).values())
    taken = set()
    for n, item in enumerate(items):  # two devices may have filed different threads in one slot
        if item["l"]:
            free = []
            for x in [item["l"], *item["l"].get("more", [])]:
                slot = (x["b"], x["s"])
                if slot not in taken:
                    free.append({"b": x["b"], "s": x["s"]})
                    taken.add(slot)
            loc = None
            if free:
                loc = {**free[0], **({"more": free[1:]} if free[1:] else {})}
            items[n] = dict(item, l=loc)
    patterns = list(three(by(base["patterns"], "name"), by(mine["patterns"], "name"), by(theirs["patterns"], "name")).values())
    own = three(*(by(x.get("custom", []), "k") for x in (base, mine, theirs)))
    out = dict(theirs, items=items, patterns=patterns, custom=list(own.values()))
    for name in ("sort", "showde", "theme", "addbrand", "layout"):
        out[name] = pick(base[name], mine[name], theirs[name])
    # The boxes go together: a shape from one copy and a spare count from another may not fit.
    shape = ("cols", "rows", "per", "spare", "nbox", "boxes")
    changed = any(mine[n] != base[n] for n in shape)
    if fresh and not mine["items"]:
        changed = False
    for name in shape:
        out[name] = (mine if changed else theirs)[name]
    return normalise(out)


def _three(base, mine, theirs) -> dict:
    """Key by key: whichever side changed it since `base` wins, and this side if both did."""
    out = {}
    for key in sorted({*mine, *theirs}):
        here, there, was = mine.get(key), theirs.get(key), base.get(key)
        value = here if here != was else there
        if value is not None:
            out[key] = value
    return out


def merge_progress(base, mine, theirs) -> dict:
    """Two devices' stitching on one pattern. Stitches are merged one at a time, so marking on
    both never loses either; `base` is what this side last sent or received, if anything."""
    base, mine, theirs = [p if isinstance(p, dict) else {} for p in (base, mine, theirs)]
    part = lambda p, name: p.get(name) if isinstance(p.get(name), dict) else {}
    done = {}
    for page in sorted({*part(mine, "done"), *part(theirs, "done")}):
        was, here, there = [set(k for k in part(p, "done").get(page, []) if isinstance(k, str)) for p in (base, mine, theirs)]
        done[page] = sorted((there | (here - was)) - (was - here))
    out = {**theirs, **mine, "done": done}
    for name in ("subs", "grids"):
        out[name] = _three(part(base, name), part(mine, name), part(theirs, name))
    return out
