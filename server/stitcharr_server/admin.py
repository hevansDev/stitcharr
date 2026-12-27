# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Run on the server by its owner:

    python -m stitcharr_server.admin invite            a code that creates one account
    python -m stitcharr_server.admin reset USERNAME    a new temporary password
"""
import os
import sys

from stitcharr_server import auth, db


def invite(pool) -> str:
    code = auth.new_token()[:16]
    with pool.connection() as c:
        c.execute("INSERT INTO invites (code_hash) VALUES (%s)", (auth.digest(code),))
    return code


def reset(pool, username: str) -> str:
    password = auth.new_token()[:16]
    with pool.connection() as c:
        row = c.execute("UPDATE users SET password_hash = %s WHERE username = %s RETURNING id",
                        (auth.hash_password(password), username.lower())).fetchone()
        if not row:
            raise SystemExit("No such user.")
        c.execute("DELETE FROM sessions WHERE user_id = %s", (row["id"],))
    return password


def main(argv):
    if argv[:1] == ["invite"]:
        print(invite(db.connect(os.environ["DATABASE_URL"])))
    elif argv[:1] == ["reset"] and len(argv) == 2:
        print(reset(db.connect(os.environ["DATABASE_URL"]), argv[1]))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
