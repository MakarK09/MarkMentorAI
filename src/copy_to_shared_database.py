"""
copy_to_shared_database.py — move this computer's accounts online (run once).
=============================================================================

When you first set DATABASE_URL (see db_connection.py), the shared database is
empty. This script copies the accounts, marked answers, vocabulary progress,
quiz scores, study days and friends from data/app.db into it. The local file
is only read, never changed.

It is safe to run twice: rows that are already online are skipped. If a
DIFFERENT person has already taken a username online, that local account is
left out and named at the end.

Run it from the project folder with:
    .venv/bin/python src/copy_to_shared_database.py
"""

import os
import sys

from config import DATABASE_PATH, PROJECT_ROOT


def _load_url() -> None:
    """Outside Streamlit we read .streamlit/secrets.toml ourselves."""
    path = PROJECT_ROOT / ".streamlit" / "secrets.toml"
    if not os.environ.get("DATABASE_URL") and path.exists():
        import toml  # installed with Streamlit
        os.environ["DATABASE_URL"] = str(toml.load(path).get("DATABASE_URL", ""))


def _copy(online, table: str, row: dict, same: tuple) -> bool:
    """Insert one row unless a row with equal `same` columns exists."""
    where = " AND ".join(f"{c} = ?" for c in same)
    if online.execute(f"SELECT 1 AS found FROM {table} WHERE {where}", tuple(row[c] for c in same)).fetchone():
        return False
    online.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                   tuple(row.values()))
    return True


def copy_all() -> dict:
    """Copy everything in one go: if anything fails, nothing is saved online."""
    import database
    from db_connection import connect, open_sqlite

    database.init_db()
    copied, skipped, ids = {}, [], {}
    with open_sqlite(DATABASE_PATH) as local, connect() as online:
        existing = {r["name"] for r in local.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

        def rows(table: str) -> list:
            return [dict(r) for r in local.execute(f"SELECT * FROM {table}")] if table in existing else []

        def count(table: str, added: bool) -> None:
            copied[table] = copied.get(table, 0) + int(added)

        # Ids are different online, so remember: local id ─► online id.
        for user in rows("users"):
            local_id = user.pop("id")
            find = "SELECT id, created_at FROM users WHERE lower(username) = lower(?)"
            match = online.execute(find, (user["username"],)).fetchone()
            if match is None:
                count("users", _copy(online, "users", user, ("username",)))
                match = online.execute(find, (user["username"],)).fetchone()
            elif match["created_at"] != user["created_at"]:  # somebody else's account
                skipped.append(user["username"])
                continue
            ids[local_id] = match["id"]

        for table, same in (("attempts", ("user_id", "created_at", "question", "answer")),
                            ("quiz_results", ("user_id", "created_at", "board", "score", "total")),
                            ("vocab_progress", ("user_id", "board", "term_key")),
                            ("study_days", ("user_id", "day"))):
            for row in rows(table):
                row.pop("id", None)
                if row["user_id"] in ids:
                    row["user_id"] = ids[row["user_id"]]
                    count(table, _copy(online, table, row, same))

        for row in rows("friendships"):
            row.pop("id")
            a, b = ids.get(row["requester_id"]), ids.get(row["addressee_id"])
            if a is None or b is None or online.execute(
                    "SELECT 1 AS found FROM friendships WHERE requester_id = ? AND addressee_id = ?", (b, a)).fetchone():
                continue
            row["requester_id"], row["addressee_id"] = a, b
            count("friendships", _copy(online, "friendships", row, ("requester_id", "addressee_id")))
    return {"copied": copied, "skipped": skipped}


def main() -> int:
    from db_connection import DatabaseUnavailable, is_shared
    _load_url()
    if not is_shared():
        print("DATABASE_URL isn't set, so there is nowhere to copy to. See 'Shared accounts' in README.md.")
        return 1
    if not DATABASE_PATH.exists():
        print("There is no local data to copy.")
        return 0
    try:
        result = copy_all()
    except DatabaseUnavailable as error:
        print(error)
        return 1
    for table, number in result["copied"].items():
        print(f"{table}: {number} copied")
    for name in result["skipped"]:
        print(f"Not copied: '{name}'. Somebody else already uses that username online.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
