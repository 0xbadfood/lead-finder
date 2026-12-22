"""Users, passwords and sessions."""
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

import config
import db

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,29}$")
MIN_PASSWORD = 8
INITIAL_PASSWORD_FILE = config.DB_PATH.parent / "initial-admin-password.txt"
_DUMMY = None


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        _, salt, digest = stored.split("$")
        check = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(check.hex(), digest)
    except (ValueError, AttributeError):
        return False


def temp_password():
    return secrets.token_urlsafe(9)


def password_problem(password, username=""):
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if len(password) > 200:
        return "That password is too long."
    if username and password.lower() == username.lower():
        return "The password cannot be the username."
    return None


def create_user(username, password, role="member", must_change=True):
    with db.connect() as c:
        cur = c.execute(
            "INSERT INTO users(username, password_hash, role, active, must_change, temp_password, created_at) "
            "VALUES(?,?,?,1,?,?,?)",
            (username, hash_password(password), role, int(must_change), password if must_change else None, db.now()),
        )
        return cur.lastrowid


def set_password(user_id, password, must_change):
    with db.connect() as c:
        c.execute(
            "UPDATE users SET password_hash=?, must_change=?, temp_password=? WHERE id=?",
            (hash_password(password), int(must_change), password if must_change else None, user_id),
        )


def authenticate(username, password):
    global _DUMMY
    with db.connect() as c:
        user = c.execute("SELECT * FROM users WHERE username=? AND active=1", (username,)).fetchone()
    if not user:
        _DUMMY = _DUMMY or hash_password("not a real password")
        verify_password(password, _DUMMY)  # same work whether or not the user exists
        return None
    return dict(user) if verify_password(password, user["password_hash"]) else None


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(user_id):
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=config.SESSION_DAYS)
    with db.connect() as c:
        c.execute("DELETE FROM sessions WHERE expires_at < ?", (db.now(),))
        c.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES(?,?,?)",
            (_digest(token), user_id, expires.isoformat(timespec="seconds")),
        )
    return token


def session_user(token):
    if not token:
        return None
    with db.connect() as c:
        row = c.execute(
            "SELECT u.id, u.username, u.role, u.must_change, u.can_search, u.google_limit, u.full_name, u.email, u.phone FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash=? AND s.expires_at > ? AND u.active=1",
            (_digest(token), db.now()),
        ).fetchone()
    return dict(row) if row else None


def end_session(token):
    if token:
        with db.connect() as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (_digest(token),))


def end_user_sessions(user_id, keep_token=None):
    with db.connect() as c:
        c.execute(
            "DELETE FROM sessions WHERE user_id=? AND token_hash<>?",
            (user_id, _digest(keep_token) if keep_token else ""),
        )


def bootstrap():
    """First start: create the admin account with a one-time password kept in a private file."""
    with db.connect() as c:
        if c.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return
    password = temp_password()
    create_user("admin", password, role="admin", must_change=True)
    fd = os.open(INITIAL_PASSWORD_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"username: admin\npassword: {password}\n"
                "You are asked to choose a new password at first sign-in. Delete this file afterwards.\n")


def google_calls_left(user):
    """Google calls this user may still make today: None = no personal limit (admin), 0 = none."""
    if user["role"] == "admin":
        return None
    if not user["can_search"]:
        return 0
    return max(0, user["google_limit"] - db.user_calls_today(user["id"]))
