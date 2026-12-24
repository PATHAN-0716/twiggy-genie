import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from dotenv import load_dotenv

from .models import Profile

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
actor = ContextVar[int]("authenticated_user")
hasher = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=2)
SESSION_TTL = 7 * 86400


class Problem(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def now() -> int:
    return int(time.time())


@contextmanager
def transaction(write=False):
    path = Path(os.getenv("TWIGGY_DB", str(ROOT / ".local" / "twiggy.sqlite3")))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=8, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def setup():
    with transaction(True) as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY, email TEXT UNIQUE, password_hash TEXT,
            profile TEXT NOT NULL, created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions(
            digest TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
            expires INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS session_user ON sessions(uid);
        CREATE TABLE IF NOT EXISTS cart(
            uid INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, dish_id TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 50), PRIMARY KEY(uid,dish_id)
        );
        CREATE TABLE IF NOT EXISTS previews(
            uid INTEGER PRIMARY KEY REFERENCES users ON DELETE CASCADE,
            digest TEXT NOT NULL, cart_hash TEXT NOT NULL, expires INTEGER NOT NULL, second TEXT
        );
        CREATE TABLE IF NOT EXISTS orders(
            id TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
            snapshot TEXT NOT NULL, created_at INTEGER NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS order_history ON orders(uid,created_at DESC);
        CREATE TABLE IF NOT EXISTS conversation(
            uid INTEGER PRIMARY KEY REFERENCES users ON DELETE CASCADE,
            state TEXT NOT NULL
        );
        """)
        db.execute("DELETE FROM sessions WHERE expires<=?", (now(),))
        db.execute(
            "DELETE FROM users WHERE email IS NULL AND created_at<? AND NOT EXISTS (SELECT 1 FROM sessions WHERE uid=users.id)",
            (now() - SESSION_TTL,),
        )


def session(db, uid: int) -> str:
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), uid, now() + SESSION_TTL))
    return token


def create_user(
    profile: Profile,
    email: str | None = None,
    password: str | None = None,
    guest: int | None = None,
):
    encoded = hasher.hash(password) if password else None
    try:
        with transaction(True) as db:
            if guest is not None and email:
                updated = db.execute(
                    "UPDATE users SET email=?,password_hash=? WHERE id=? AND email IS NULL",
                    (email, encoded, guest),
                )
                if updated.rowcount:
                    db.execute("DELETE FROM sessions WHERE uid=?", (guest,))
                    return session(db, guest)
            cursor = db.execute(
                "INSERT INTO users(email,password_hash,profile,created_at) VALUES(?,?,?,?)",
                (email, encoded, profile.model_dump_json(), now()),
            )
            return session(db, cursor.lastrowid)
    except sqlite3.IntegrityError as e:
        raise Problem("That email is already registered.", 409) from e


def login(email, password):
    with transaction() as db:
        row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if row:
        try:
            hasher.verify(row["password_hash"], password)
        except VerificationError:
            row = None
    else:
        hasher.hash(password)
    if not row:
        raise Problem("Incorrect email or password.", 401)
    with transaction(True) as db:
        return session(db, row["id"])


def identify(token: str) -> int:
    if token and len(token) <= 128:
        with transaction() as db:
            row = db.execute(
                "SELECT uid FROM sessions WHERE digest=? AND expires>?", (digest(token), now())
            ).fetchone()
            if row:
                return row[0]
    raise Problem("Sign in or get a fresh bearer token.", 401)


def profile(db) -> Profile:
    return Profile.model_validate_json(
        db.execute("SELECT profile FROM users WHERE id=?", (actor.get(),)).fetchone()[0]
    )


def invalidate(db):
    db.execute("DELETE FROM previews WHERE uid=?", (actor.get(),))


def set_profile(p: Profile):
    with transaction(True) as db:
        if profile(db) != p:
            db.execute("UPDATE users SET profile=? WHERE id=?", (p.model_dump_json(), actor.get()))
            invalidate(db)
            db.execute("DELETE FROM cart WHERE uid=?", (actor.get(),))
            db.execute("DELETE FROM conversation WHERE uid=?", (actor.get(),))
    return p


def state():
    with transaction() as db:
        row = db.execute("SELECT state FROM conversation WHERE uid=?", (actor.get(),)).fetchone()
        return json.loads(row[0]) if row else {}


def save_state(value):
    with transaction(True) as db:
        db.execute(
            "INSERT OR REPLACE INTO conversation VALUES(?,?)", (actor.get(), json.dumps(value))
        )
