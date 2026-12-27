# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Run on the server by its owner:

    python -m stitcharr_server.admin users
    python -m stitcharr_server.admin telemetry       the last 30 days of counts, and people's own colours
    python -m stitcharr_server.admin feedback        what people have sent, newest last
    python -m stitcharr_server.admin adopt OLD NEW   let NEW's sign-in open OLD's account,
                                                     and drop NEW (which must be empty)
"""
import os
import sys

from stitcharr_server import db


def safe(text: str) -> str:
    """Strangers wrote this: nothing in it may drive the terminal."""
    return "".join(ch if ch.isprintable() or ch == "\n" else "?" for ch in str(text))


def adopt(pool, old: str, new: str) -> None:
    with pool.connection() as c:
        ids = {r["username"]: r["id"] for r in c.execute("SELECT id, username FROM users WHERE username = ANY(%s)",
                                                         ([old, new],)).fetchall()}
        if old == new or len(ids) != 2:
            raise SystemExit("Give two different usernames that exist.")
        row = c.execute("SELECT jsonb_array_length(state->'items') AS n FROM collections WHERE user_id = %s",
                        (ids[new],)).fetchone()
        if row and row["n"]:
            raise SystemExit(f"{new} already has threads, so it won't be dropped.")
        c.execute("UPDATE identities SET user_id = %s WHERE user_id = %s", (ids[old], ids[new]))
        c.execute("DELETE FROM users WHERE id = %s", (ids[new],))


def main(argv):
    if argv[:1] == ["users"]:
        with db.connect(os.environ["DATABASE_URL"]).connection() as c:
            for row in c.execute("SELECT username, created FROM users ORDER BY id").fetchall():
                print(f"{row['username']}  joined {row['created']:%Y-%m-%d}")
    elif argv[:1] == ["telemetry"]:
        with db.connect(os.environ["DATABASE_URL"]).connection() as c:
            for row in c.execute("SELECT event, sum(n) AS n FROM telemetry_counts WHERE day > current_date - 30 "
                                 "GROUP BY event ORDER BY n DESC").fetchall():
                print(f"{row['n']:8}  {row['event']}")
            print()
            for row in c.execute("SELECT * FROM telemetry_shades ORDER BY thread, n DESC").fetchall():
                print(f"{row['thread']:16} {row['colours']:32} x{row['n']}  {safe(row['name'])}")
    elif argv[:1] == ["feedback"]:
        with db.connect(os.environ["DATABASE_URL"]).connection() as c:
            for row in c.execute("SELECT * FROM feedback ORDER BY id").fetchall():
                print(f"\n#{row['id']}  {row['created']:%Y-%m-%d %H:%M}  {safe(row['contact'])}")
                print(safe(row["message"]))
                for k, v in row["details"].items():
                    print(f"    {k}: {safe(v)}")
    elif argv[:1] == ["adopt"] and len(argv) == 3:
        adopt(db.connect(os.environ["DATABASE_URL"]), argv[1], argv[2])
        print(f"Signing in as {argv[2]} now opens {argv[1]}.")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
