"""
db_connection.py — opening the database: a local file or a shared one online.
==============================================================================

THEORY (for beginners)
----------------------
database.py decides WHAT to store. This file decides WHERE:

    DATABASE_URL not set ─► SQLite: ONE file on this computer (data/app.db).
                            Built into Python, no server, works offline.
    DATABASE_URL set     ─► PostgreSQL: a database server on the internet
                            (free plans: Neon, Supabase). Every copy of the
                            app that uses the same address shares the same
                            accounts. See "Shared accounts" in README.md.

DATABASE_URL contains the database password. Keep it in
.streamlit/secrets.toml (which is in .gitignore), never in the code.

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    config.py ─► DATABASE_PATH ─► connect() ─► every function in database.py
"""

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator

from config import DATABASE_PATH


class DatabaseUnavailable(Exception):
    """The shared database can't be used. The message is safe to show: it never
    contains the address, because the address includes the password."""


def database_url() -> str:
    """The shared database's address, or "" for the local file. app.py copies it
    here from .streamlit/secrets.toml."""
    url = os.environ.get("DATABASE_URL", "").strip()
    return "" if "PASTE-YOUR" in url else url


def is_shared() -> bool:
    return bool(database_url())


class Row(dict):
    """A PostgreSQL row that can be read like a SQLite one: row["id"] or row[0]."""

    def __getitem__(self, key: Any) -> Any:
        return list(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


def _row_factory(cursor: Any) -> Any:
    names = [column.name for column in cursor.description or []]
    return lambda values: Row(zip(names, values))


class Database:
    """One open connection. SQLite marks values with "?" and PostgreSQL with
    "%s"; this small wrapper lets the rest of the file always write "?"."""

    def __init__(self, connection: Any, postgres: bool):
        self._connection, self._postgres = connection, postgres

    def execute(self, sql: str, values: tuple = ()) -> Any:
        return self._connection.execute(sql.replace("?", "%s") if self._postgres else sql, values)

    def script(self, sql: str) -> None:
        """Run several commands separated by ";" (used to create the tables)."""
        if self._postgres:
            self._connection.execute(sql)
        else:
            self._connection.executescript(sql)

    def insert(self, sql: str, values: tuple) -> int:
        """Run an INSERT and return the new row's id."""
        if self._postgres:
            return self.execute(sql + " RETURNING id", values).fetchone()["id"]
        return self.execute(sql, values).lastrowid


@contextmanager
def open_sqlite(path: Path) -> Iterator[Database]:
    """Open the local file. Streamlit runs each browser session in its own
    thread, so opening a fresh connection each time is the simple, safe choice."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row          # rows behave like dicts: row["username"]
    connection.execute("PRAGMA foreign_keys = ON")  # enforce the users ◄─ attempts link
    try:
        yield Database(connection, postgres=False)
        connection.commit()
    finally:
        connection.close()


# Connecting to a server on the internet takes a noticeable moment, so a POOL
# keeps a few connections open and lends them out.
_pools: Dict[str, Any] = {}
_lock = threading.Lock()
WAIT_SECONDS = float(os.environ.get("DATABASE_WAIT_SECONDS", "20"))  # then say it's unavailable


def _pool(url: str) -> Any:
    with _lock:
        if url not in _pools:
            try:
                from psycopg.conninfo import conninfo_to_dict
                from psycopg_pool import ConnectionPool
            except ImportError:
                raise DatabaseUnavailable("The PostgreSQL driver is missing. Run: "
                                          ".venv/bin/pip install -r requirements.txt") from None
            try:
                details = conninfo_to_dict(url)
            except Exception:
                raise DatabaseUnavailable("DATABASE_URL isn't a valid address. It should start with "
                                          "postgresql:// (copy it again from your provider).") from None
            # prepare_threshold=None: free plans often sit behind a "pooler"
            # that doesn't support prepared statements.
            options = {"row_factory": _row_factory, "prepare_threshold": None, "connect_timeout": 15}
            if details.get("host") not in (None, "localhost", "127.0.0.1") \
                    and not str(details["host"]).startswith("/") and "sslmode" not in details:
                options["sslmode"] = "require"  # never send student data unencrypted
            # check: free databases go to sleep and drop idle connections, so
            # test each one before using it.
            _pools[url] = ConnectionPool(url, min_size=0, max_size=5, max_idle=240, timeout=WAIT_SECONDS, open=True,
                                         kwargs=options, check=ConnectionPool.check_connection)
        return _pools[url]


@contextmanager
def _open_postgres(url: str) -> Iterator[Database]:
    pool = _pool(url)
    import psycopg
    from psycopg_pool import PoolTimeout
    try:
        with pool.connection() as connection:  # commits at the end, or undoes everything on an error
            yield Database(connection, postgres=True)
    except (PoolTimeout, psycopg.OperationalError):
        raise DatabaseUnavailable("The shared database didn't answer. Check the internet connection and "
                                  "DATABASE_URL, then try again.") from None


@contextmanager
def connect() -> Iterator[Database]:
    """Open the database in use, hand it to the caller, then save and close it.

    Used as:  with connect() as db: db.execute(...)
    "with" guarantees the connection is closed (or returned to the pool) even if
    an error happens. If the shared database is down we raise an error and do
    NOT fall back to the local file: answers would be saved in the wrong place.
    """
    url = database_url()
    with (_open_postgres(url) if url else open_sqlite(DATABASE_PATH)) as db:
        yield db
