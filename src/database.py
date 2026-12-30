"""
database.py — STEP 6: remembering students and their marked answers.
====================================================================

THEORY (for beginners)
----------------------
Everything in st.session_state disappears when the browser tab closes. A
dashboard that shows progress over weeks needs PERMANENT storage, so we use
a DATABASE: one file on this computer (SQLite, data/app.db), or a free one
online that several computers share (PostgreSQL). db_connection.py chooses.

A database stores TABLES (like spreadsheets). We have two:

    users                              attempts (one row per marked answer)
    ─────────────────────────          ─────────────────────────────────────
    id  (unique number)        ◄────── user_id   (whose answer it is)
    username, display_name             created_at, board, grade
    password_hash, salt                question, answer
    board, grade (their defaults)      marks_awarded, marks_available
    created_at                         report_json (the full MarkingReport)
                                       sources_json (the evidence used)

"user_id" points at a row in users. That link is called a FOREIGN KEY, and it
is how we find "all attempts by this student".

We talk to it with SQL commands such as SELECT and INSERT. Values are
always passed separately as "?" placeholders, never pasted into the SQL text.
That prevents "SQL injection" (a user typing SQL into a form to break things).

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    auth.py               create_user() / get_user_by_username() for sign-up and log-in
    views/mark.py         save_attempt() after marker.mark_answer() succeeds
    views/dashboard.py    list_attempts() to compute progress, skills and topics
    views/history.py      list_attempts() / get_attempt() / delete_attempt()
    views/profile.py      update_profile()
    views/vocabulary.py   vocab_progress() / record_vocab() / save_quiz() / list_quizzes()
    views/friends.py      send_friend_request() / respond_to_request() / list_friends() /
                          friend_stats() / study_streak()
"""

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from config import DATABASE_PATH
from db_connection import Database, connect, database_url, is_shared
from marker import MarkingReport


# ---------------------------------------------------------------------------
# 1. THE TABLES — opening the database itself is in db_connection.py
# ---------------------------------------------------------------------------
class UsernameTaken(Exception):
    """Somebody already has this username."""


# The same SQL works on SQLite and PostgreSQL, except in two places: {ID} (an
# automatic number) and {USERNAME} (no duplicates, ignoring capitals).
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            {ID},
    username      TEXT NOT NULL {USERNAME},
    display_name  TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    salt          TEXT NOT NULL,
    board         TEXT,
    grade         INTEGER,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
    id              {ID},
    user_id         BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at      TEXT NOT NULL,
    board           TEXT NOT NULL,
    grade           INTEGER NOT NULL,
    question        TEXT NOT NULL,
    answer          TEXT NOT NULL,
    marks_awarded   INTEGER NOT NULL,
    marks_available INTEGER NOT NULL,
    matched_source  TEXT NOT NULL,
    report_json     TEXT NOT NULL,
    sources_json    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS attempts_by_user ON attempts(user_id, created_at);
-- Business vocabulary (views/vocabulary.py): one row per student per term.
CREATE TABLE IF NOT EXISTS vocab_progress (
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    board      TEXT NOT NULL,
    term_key   TEXT NOT NULL,
    box        INTEGER NOT NULL DEFAULT 0,   -- Leitner box: 0 = new … 4 = mastered
    correct    INTEGER NOT NULL DEFAULT 0,
    wrong      INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, board, term_key)
);
-- Friends (views/friends.py). A row is an INVITE until the other
-- student accepts it; then status = 'accepted' and they are friends.
CREATE TABLE IF NOT EXISTS friendships (
    id           {ID},
    requester_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    addressee_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status       TEXT NOT NULL CHECK (status IN ('pending', 'accepted')),
    created_at   TEXT NOT NULL,
    responded_at TEXT,
    UNIQUE (requester_id, addressee_id)
);
-- One row per student per day they studied (for the streak).
CREATE TABLE IF NOT EXISTS study_days (
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day     TEXT NOT NULL,                   -- local date, e.g. '2026-12-28'
    PRIMARY KEY (user_id, day)
);
CREATE TABLE IF NOT EXISTS quiz_results (
    id         {ID},
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    board      TEXT NOT NULL,
    grade      INTEGER NOT NULL,
    score      INTEGER NOT NULL,
    total      INTEGER NOT NULL
);
"""
# In PostgreSQL this is what stops "Ana" and "ana" being two accounts.
POSTGRES_EXTRAS = "CREATE UNIQUE INDEX IF NOT EXISTS users_by_lower_name ON users(lower(username));"
TABLES = ("users", "attempts", "vocab_progress", "friendships", "study_days", "quiz_results")
_initialised = set()


def init_db() -> None:
    """Create any missing tables. app.py calls this on every run, so the work is
    only done once per database. "IF NOT EXISTS" keeps existing data."""
    target = database_url() or str(DATABASE_PATH)
    if target in _initialised:
        return
    with connect() as db:
        if is_shared():
            # Two copies of the app starting together must take turns.
            db.execute("SELECT pg_advisory_xact_lock(960900)")
            db.script(SCHEMA.replace("{ID}", "BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY")
                      .replace("{USERNAME}", "UNIQUE") + POSTGRES_EXTRAS)
            # Supabase also publishes tables through a web API. Row Level
            # Security with no rules closes that door. This app owns the
            # tables, so it isn't affected.
            for table in TABLES:
                db.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        else:
            db.script(SCHEMA.replace("{ID}", "INTEGER PRIMARY KEY AUTOINCREMENT")
                      .replace("{USERNAME}", "UNIQUE COLLATE NOCASE"))
    _initialised.add(target)


def _now() -> str:
    """The current time as text, e.g. '2026-12-10T18:54:53+00:00' (UTC, so it sorts correctly)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 2. USERS
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class User:
    id: int
    username: str
    display_name: str
    board: Optional[str]
    grade: Optional[int]


def _to_user(row: Any) -> User:
    return User(row["id"], row["username"], row["display_name"], row["board"], row["grade"])


def create_user(username: str, display_name: str, password_hash: str, salt: str,
                board: Optional[str], grade: Optional[int]) -> User:
    """Insert a new student. auth.py hashes the password BEFORE calling this:
    the real password is never stored. Raises UsernameTaken if the
    username is taken (the UNIQUE rule in the table)."""
    with connect() as db:
        cursor = db.execute(
            "INSERT INTO users (username, display_name, password_hash, salt, board, grade, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            (username, display_name, password_hash, salt, board, grade, _now()),
        )
        if cursor.rowcount == 0:
            raise UsernameTaken(username)
        return _to_user(db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone())


def get_user_credentials(username: str) -> Optional[Any]:
    """The stored hash + salt for a username (only auth.py should need this)."""
    with connect() as db:
        return db.execute("SELECT * FROM users WHERE lower(username) = lower(?)", (username,)).fetchone()


def get_user(user_id: int) -> Optional[User]:
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _to_user(row) if row else None


def update_profile(user_id: int, display_name: str, board: Optional[str], grade: Optional[int]) -> None:
    with connect() as db:
        db.execute("UPDATE users SET display_name = ?, board = ?, grade = ? WHERE id = ?",
                   (display_name, board, grade, user_id))


def update_password(user_id: int, password_hash: str, salt: str) -> None:
    with connect() as db:
        db.execute("UPDATE users SET password_hash = ?, salt = ? WHERE id = ?", (password_hash, salt, user_id))


# ---------------------------------------------------------------------------
# 3. ATTEMPTS — one per marked answer
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Attempt:
    id: int
    created_at: datetime
    board: str
    grade: int
    question: str
    answer: str
    marks_awarded: int
    marks_available: int
    matched_source: str
    report: MarkingReport
    sources: dict   # {"syllabus", "session", "year", "paper", "question"} — see views/results.py

    @property
    def percent(self) -> float:
        return self.marks_awarded / self.marks_available if self.marks_available else 0.0


def _to_attempt(row: Any) -> Attempt:
    return Attempt(
        id=row["id"],
        created_at=datetime.fromisoformat(row["created_at"]),
        board=row["board"],
        grade=row["grade"],
        question=row["question"],
        answer=row["answer"],
        marks_awarded=row["marks_awarded"],
        marks_available=row["marks_available"],
        matched_source=row["matched_source"],
        # The report was saved as JSON text; model_validate_json rebuilds the
        # exact MarkingReport object, so history screens can reuse the same
        # drawing code as fresh results.
        report=MarkingReport.model_validate_json(row["report_json"]),
        sources=json.loads(row["sources_json"]),
    )


def save_attempt(user_id: int, board: str, grade: int, question: str, answer: str,
                 report: MarkingReport, sources: dict) -> int:
    """Store one marked answer and return its id. Called by views/mark.py."""
    with connect() as db:
        attempt_id = db.insert(
            "INSERT INTO attempts (user_id, created_at, board, grade, question, answer, marks_awarded, "
            "marks_available, matched_source, report_json, sources_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, _now(), board, grade, question or report.question_text, answer,
             report.marks_awarded, report.marks_available, report.matched_source,
             report.model_dump_json(), json.dumps(sources)),
        )
        log_study_day(user_id, db)
        return attempt_id


def list_attempts(user_id: int) -> List[Attempt]:
    """All of one student's attempts, newest first."""
    with connect() as db:
        rows = db.execute("SELECT * FROM attempts WHERE user_id = ? ORDER BY created_at DESC, id DESC",
                          (user_id,)).fetchall()
        return [_to_attempt(r) for r in rows]


def get_attempt(user_id: int, attempt_id: int) -> Optional[Attempt]:
    """One attempt. user_id is checked too, so students can only open their own."""
    with connect() as db:
        row = db.execute("SELECT * FROM attempts WHERE id = ? AND user_id = ?", (attempt_id, user_id)).fetchone()
        return _to_attempt(row) if row else None


def delete_attempt(user_id: int, attempt_id: int) -> None:
    with connect() as db:
        db.execute("DELETE FROM attempts WHERE id = ? AND user_id = ?", (attempt_id, user_id))


# ---------------------------------------------------------------------------
# 4. BUSINESS VOCABULARY — flashcard progress and quiz scores
# ---------------------------------------------------------------------------
# THEORY: the flashcards use the LEITNER SYSTEM, a proven way to memorise.
# Every term sits in a "box" from 0 to 4:
#     0 = new / still learning … 4 = mastered.
# "I knew it" (or a right quiz answer) moves a term UP one box; "Still
# learning" (or a wrong answer) sends it back to box 1. Terms in LOW boxes are
# shown more often, so practice time goes where it is needed most.
MASTERED_BOX = 4


def vocab_progress(user_id: int, board: str) -> Dict[str, dict]:
    """{term_key: {"box": 2, "correct": 3, "wrong": 1}} for one student and board."""
    with connect() as db:
        rows = db.execute("SELECT term_key, box, correct, wrong FROM vocab_progress WHERE user_id = ? AND board = ?",
                          (user_id, board)).fetchall()
        return {r["term_key"]: {"box": r["box"], "correct": r["correct"], "wrong": r["wrong"]} for r in rows}


def record_vocab(user_id: int, board: str, term_key: str, knew_it: bool) -> int:
    """Move a term up a box (knew it) or back to box 1 (didn't). Returns the new box.
    "INSERT … ON CONFLICT DO UPDATE" (an "upsert") creates the row the first
    time and updates it after that, in one command."""
    with connect() as db:
        row = db.execute("SELECT box FROM vocab_progress WHERE user_id = ? AND board = ? AND term_key = ?",
                         (user_id, board, term_key)).fetchone()
        box = min((row["box"] if row else 0) + 1, MASTERED_BOX) if knew_it else 1
        db.execute(
            "INSERT INTO vocab_progress (user_id, board, term_key, box, correct, wrong, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(user_id, board, term_key) DO UPDATE SET "
            "box = excluded.box, correct = vocab_progress.correct + excluded.correct, "
            "wrong = vocab_progress.wrong + excluded.wrong, "
            "updated_at = excluded.updated_at",
            (user_id, board, term_key, box, int(knew_it), int(not knew_it), _now()))
        log_study_day(user_id, db)
        return box


def reset_vocab(user_id: int, board: str) -> None:
    with connect() as db:
        db.execute("DELETE FROM vocab_progress WHERE user_id = ? AND board = ?", (user_id, board))


def save_quiz(user_id: int, board: str, grade: int, score: int, total: int) -> None:
    with connect() as db:
        db.execute("INSERT INTO quiz_results (user_id, created_at, board, grade, score, total) VALUES (?, ?, ?, ?, ?, ?)",
                   (user_id, _now(), board, grade, score, total))
        log_study_day(user_id, db)


def list_quizzes(user_id: int, board: str) -> List[dict]:
    """Past quiz scores, newest first: [{"created_at": …, "score": 7, "total": 10}, …]."""
    with connect() as db:
        rows = db.execute("SELECT created_at, grade, score, total FROM quiz_results WHERE user_id = ? AND board = ? "
                          "ORDER BY created_at DESC, id DESC", (user_id, board)).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 5. STUDY STREAK — how many days in a row a student has studied
# ---------------------------------------------------------------------------
# THEORY: a "streak" rewards little-and-often study, which beats cramming.
# A day counts if the student did ANY study in the app that day: marked an
# answer, practised a flashcard or finished a quiz (each of those calls
# log_study_day). The streak is the number of consecutive days up to today.
# It stays alive until the end of TOMORROW: studying yesterday but not yet
# today keeps it (so it doesn't reset the moment a new day starts).
def _local_day(moment: Optional[datetime] = None) -> date:
    """Today's date (or a stored time's date) in this computer's time zone."""
    return (moment or datetime.now(timezone.utc)).astimezone().date()


def log_study_day(user_id: int, db: Optional[Database] = None) -> None:
    """Record that this student studied today ("DO NOTHING" if today is already there)."""
    sql = "INSERT INTO study_days (user_id, day) VALUES (?, ?) ON CONFLICT DO NOTHING"
    args = (user_id, _local_day().isoformat())
    if db is not None:
        db.execute(sql, args)
    else:
        with connect() as conn:
            conn.execute(sql, args)


def study_dates(user_id: int) -> set:
    """Every day this student studied. Also counts answers and quizzes saved
    before study_days existed, so older activity isn't lost."""
    with connect() as db:
        days = {date.fromisoformat(r["day"]) for r in
                db.execute("SELECT day FROM study_days WHERE user_id = ?", (user_id,))}
        for table in ("attempts", "quiz_results"):
            for r in db.execute(f"SELECT created_at FROM {table} WHERE user_id = ?", (user_id,)):
                days.add(_local_day(datetime.fromisoformat(r["created_at"])))
    return days


@dataclass(frozen=True)
class Streak:
    current: int        # days in a row, up to today (or yesterday)
    best: int           # the longest run ever
    today: bool         # has the student already studied today?


def study_streak(user_id: int) -> Streak:
    days = study_dates(user_id)
    today = _local_day()
    # Current streak: count back from today (or from yesterday if not studied yet today).
    start = today if today in days else today - timedelta(days=1)
    current = 0
    while start - timedelta(days=current) in days:
        current += 1
    # Best streak: the longest run of consecutive dates.
    best = run = 0
    previous = None
    for day in sorted(days):
        run = run + 1 if previous is not None and day - previous == timedelta(days=1) else 1
        best, previous = max(best, run), day
    return Streak(current, max(best, current), today in days)


# ---------------------------------------------------------------------------
# 6. FRIENDS — invites by username, and the three numbers friends can see
# ---------------------------------------------------------------------------
# THEORY: friendship is a two-step HANDSHAKE, so nobody can see your progress
# without your say-so:
#     A invites B  ──►  row (requester=A, addressee=B, status='pending')
#     B accepts    ──►  status='accepted'   (B declines → the row is deleted)
# Friends see ONLY three numbers (friend_stats): answers marked, the average
# of the last 5 answers, and the study streak — never answers or feedback.
class FriendError(Exception):
    """A friendly message for the Friends page (e.g. 'No student called …')."""


@dataclass(frozen=True)
class FriendStats:
    answers_marked: int
    recent_average: Optional[float]   # average score of the last 5 answers (0–1), None if no answers
    recent_count: int                 # how many answers that average is based on (up to 5)
    streak: Streak


def friend_stats(user_id: int) -> FriendStats:
    with connect() as db:
        count = db.execute("SELECT COUNT(*) FROM attempts WHERE user_id = ?", (user_id,)).fetchone()[0]
        rows = db.execute("SELECT marks_awarded, marks_available FROM attempts WHERE user_id = ? "
                          "ORDER BY created_at DESC, id DESC LIMIT 5", (user_id,)).fetchall()
    scores = [r["marks_awarded"] / r["marks_available"] for r in rows if r["marks_available"]]
    return FriendStats(count, sum(scores) / len(scores) if scores else None, len(scores), study_streak(user_id))


def _find_user(username: str) -> Optional[Any]:
    with connect() as db:
        return db.execute("SELECT id, username, display_name FROM users WHERE lower(username) = lower(?)",
                          (username.strip().lstrip("@"),)).fetchone()


def _link(db: Database, a: int, b: int) -> Optional[Any]:
    """The friendship row between two students, whichever of them sent it."""
    return db.execute("SELECT * FROM friendships WHERE (requester_id = ? AND addressee_id = ?) "
                      "OR (requester_id = ? AND addressee_id = ?)", (a, b, b, a)).fetchone()


def send_friend_request(user_id: int, username: str) -> str:
    """Invite a student by username. Returns a message for the page; raises
    FriendError when the invite can't be sent. If THEY already invited YOU,
    this simply accepts their invite."""
    if not username.strip().lstrip("@"):
        raise FriendError("Type a username first.")
    other = _find_user(username)
    if other is None:
        raise FriendError(f"There's no student with the username “{username.strip()}”. Check the spelling "
                          "(usernames are shown on each student's My profile page).")
    if other["id"] == user_id:
        raise FriendError("That's your own username. Invite a classmate instead.")
    with connect() as db:
        link = _link(db, user_id, other["id"])
        if link is not None and link["status"] == "accepted":
            raise FriendError(f"You and {other['display_name']} are already friends.")
        if link is not None and link["requester_id"] == user_id:
            raise FriendError(f"You've already invited {other['display_name']}. They need to accept it.")
        if link is not None:   # they invited you: accept
            db.execute("UPDATE friendships SET status = 'accepted', responded_at = ? WHERE id = ?",
                       (_now(), link["id"]))
            return f"{other['display_name']} had already invited you, so you're now friends!"
        db.execute("INSERT INTO friendships (requester_id, addressee_id, status, created_at) "
                   "VALUES (?, ?, 'pending', ?)", (user_id, other["id"], _now()))
    return f"Invite sent to {other['display_name']} (@{other['username']}). You'll be friends once they accept."


@dataclass(frozen=True)
class FriendLink:
    request_id: int
    user: "User"
    since: datetime


def _links(sql: str, user_id: int, other_column: str) -> List[FriendLink]:
    with connect() as db:
        rows = db.execute(sql, (user_id,)).fetchall()
        result = []
        for r in rows:
            other = db.execute("SELECT * FROM users WHERE id = ?", (r[other_column],)).fetchone()
            if other is not None:
                result.append(FriendLink(r["id"], _to_user(other),
                                         datetime.fromisoformat(r["responded_at"] or r["created_at"])))
        return result


def incoming_requests(user_id: int) -> List[FriendLink]:
    """Invites other students sent to this student, waiting for an answer."""
    return _links("SELECT * FROM friendships WHERE addressee_id = ? AND status = 'pending' ORDER BY created_at DESC",
                  user_id, "requester_id")


def outgoing_requests(user_id: int) -> List[FriendLink]:
    """Invites this student sent that haven't been accepted yet."""
    return _links("SELECT * FROM friendships WHERE requester_id = ? AND status = 'pending' ORDER BY created_at DESC",
                  user_id, "addressee_id")


def list_friends(user_id: int) -> List[FriendLink]:
    """Accepted friends (whoever sent the invite)."""
    sent = _links("SELECT * FROM friendships WHERE requester_id = ? AND status = 'accepted'", user_id, "addressee_id")
    got = _links("SELECT * FROM friendships WHERE addressee_id = ? AND status = 'accepted'", user_id, "requester_id")
    return sorted(sent + got, key=lambda f: f.user.display_name.lower())


def respond_to_request(user_id: int, request_id: int, accept: bool) -> None:
    """Accept or decline an invite. Only the student who RECEIVED it can answer it."""
    with connect() as db:
        if accept:
            db.execute("UPDATE friendships SET status = 'accepted', responded_at = ? "
                       "WHERE id = ? AND addressee_id = ? AND status = 'pending'", (_now(), request_id, user_id))
        else:
            db.execute("DELETE FROM friendships WHERE id = ? AND addressee_id = ? AND status = 'pending'",
                       (request_id, user_id))


def cancel_request(user_id: int, request_id: int) -> None:
    """Withdraw an invite you sent (only the sender can)."""
    with connect() as db:
        db.execute("DELETE FROM friendships WHERE id = ? AND requester_id = ? AND status = 'pending'",
                   (request_id, user_id))


def remove_friend(user_id: int, friend_id: int) -> None:
    with connect() as db:
        db.execute("DELETE FROM friendships WHERE status = 'accepted' AND ((requester_id = ? AND addressee_id = ?) "
                   "OR (requester_id = ? AND addressee_id = ?))", (user_id, friend_id, friend_id, user_id))


def are_friends(user_id: int, other_id: int) -> bool:
    with connect() as db:
        link = _link(db, user_id, other_id)
        return link is not None and link["status"] == "accepted"
