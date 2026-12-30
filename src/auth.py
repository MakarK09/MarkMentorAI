"""
auth.py — STEP 7: sign-up and log-in.
======================================

THEORY (for beginners)
----------------------
NEVER store passwords as plain text. If the database file leaked, every
password would leak with it. Instead we store a HASH: the output of a one-way
function. You can turn a password into a hash, but not a hash back into a
password. To check a log-in, we hash what was typed and compare the two hashes.

Two extra protections:
  • SALT: a random value stored next to each user's hash and mixed into it.
    Two students with the same password get different hashes, so one cracked
    hash doesn't reveal the others.
  • SLOW HASHING: PBKDF2 repeats the hash 200,000 times. A log-in barely
    notices, but an attacker guessing millions of passwords is slowed down
    200,000-fold.

hmac.compare_digest compares the hashes in constant time, so an attacker
can't learn anything from how long the comparison takes.

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    views/account.py  ─► sign_up() / log_in()  ─► database.create_user / get_user_credentials
    views/profile.py  ─► change_password()
    app.py            reads st.session_state["user_id"] (set here) to choose
                      between the public pages and the student pages
"""

import hashlib
import hmac
import re
import secrets
from typing import Optional, Tuple

import database

ITERATIONS = 200_000
USERNAME_RULE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
MIN_PASSWORD_LENGTH = 8


class AuthError(Exception):
    """A friendly message for the sign-up / log-in form."""


def hash_password(password: str, salt: Optional[str] = None) -> Tuple[str, str]:
    """Return (hash, salt) as hex text. A new random salt is made for new passwords."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), ITERATIONS)
    return digest.hex(), salt


def _check_password_rules(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"Your password needs at least {MIN_PASSWORD_LENGTH} characters.")


def sign_up(username: str, display_name: str, password: str, confirm: str,
            board: Optional[str], grade: Optional[int]) -> database.User:
    username, display_name = username.strip(), display_name.strip()
    if not USERNAME_RULE.match(username):
        raise AuthError("Usernames are 3–30 characters: letters, numbers, dots, dashes or underscores.")
    if not display_name:
        raise AuthError("Please enter your name.")
    _check_password_rules(password)
    if password != confirm:
        raise AuthError("The two passwords don't match.")
    password_hash, salt = hash_password(password)
    try:
        return database.create_user(username, display_name, password_hash, salt, board, grade)
    except database.UsernameTaken:
        raise AuthError("That username is already taken. Try another, or log in.")


def log_in(username: str, password: str) -> database.User:
    row = database.get_user_credentials(username.strip())
    # The same message for "no such user" and "wrong password", so the form
    # doesn't reveal which usernames exist.
    error = AuthError("Wrong username or password.")
    if row is None:
        raise error
    attempt_hash, _ = hash_password(password, row["salt"])
    if not hmac.compare_digest(attempt_hash, row["password_hash"]):
        raise error
    return database.get_user(row["id"])


def change_password(user: database.User, current: str, new: str, confirm: str) -> None:
    log_in(user.username, current)  # proves they know the current password
    _check_password_rules(new)
    if new != confirm:
        raise AuthError("The two new passwords don't match.")
    database.update_password(user.id, *hash_password(new))
