# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def connect(url: str) -> ConnectionPool:
    pool = ConnectionPool(url, min_size=1, max_size=5, kwargs={"row_factory": dict_row}, open=False)
    pool.open(wait=True, timeout=60)  # the database container may still be starting
    with pool.connection() as db:
        db.execute((Path(__file__).parent / "schema.sql").read_text(encoding="utf-8"))
    return pool
