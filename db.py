import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS searches(
  id INTEGER PRIMARY KEY, category TEXT, city TEXT, ran_at TEXT,
  result_count INTEGER, api_calls INTEGER);
CREATE TABLE IF NOT EXISTS leads(
  id INTEGER PRIMARY KEY, place_id TEXT UNIQUE, name TEXT, phone TEXT, website TEXT,
  address TEXT, rating REAL, reviews INTEGER, handle TEXT UNIQUE,
  source TEXT, status TEXT DEFAULT 'new', notes TEXT DEFAULT '', tag TEXT DEFAULT '',
  category TEXT DEFAULT '', city TEXT DEFAULT '', handle_checked INTEGER DEFAULT 0,
  created_at TEXT);
CREATE TABLE IF NOT EXISTS profiles(
  lead_id INTEGER PRIMARY KEY REFERENCES leads(id) ON DELETE CASCADE,
  fetched_at TEXT, followers INTEGER, media_count INTEGER, latest_post_at TEXT,
  days_since_post INTEGER, engagement_pct REAL, reels_in_recent INTEGER,
  recent_posts INTEGER, error TEXT, raw_json TEXT);
CREATE TABLE IF NOT EXISTS scores(
  lead_id INTEGER PRIMARY KEY REFERENCES leads(id) ON DELETE CASCADE,
  score INTEGER, reasons TEXT, scored_at TEXT);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'member', active INTEGER NOT NULL DEFAULT 1,
  must_change INTEGER NOT NULL DEFAULT 1, created_at TEXT);
CREATE TABLE IF NOT EXISTS sessions(
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lead_events(
  id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
  user_id INTEGER REFERENCES users(id), at TEXT, action TEXT, detail TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS lead_events_at ON lead_events(at);
CREATE TABLE IF NOT EXISTS lead_notes(
  id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
  user_id INTEGER REFERENCES users(id), kind TEXT NOT NULL, body TEXT NOT NULL, at TEXT);
CREATE INDEX IF NOT EXISTS lead_notes_lead ON lead_notes(lead_id, id);
CREATE TABLE IF NOT EXISTS ig_views(
  lead_id INTEGER PRIMARY KEY REFERENCES leads(id) ON DELETE CASCADE,
  handle TEXT, fetched_at TEXT, error TEXT, json TEXT);
CREATE TABLE IF NOT EXISTS drafts(
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, user_id INTEGER REFERENCES users(id),
  is_default INTEGER NOT NULL DEFAULT 0, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS reels(
  id INTEGER PRIMARY KEY, category TEXT NOT NULL, url TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  lead_id INTEGER REFERENCES leads(id), user_id INTEGER REFERENCES users(id), created_at TEXT);
CREATE TABLE IF NOT EXISTS user_usage(
  day TEXT, user_id INTEGER, service TEXT, calls INTEGER, PRIMARY KEY(day, user_id, service));
CREATE TABLE IF NOT EXISTS api_usage(
  day TEXT, service TEXT, calls INTEGER, PRIMARY KEY(day, service));
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init():
    with connect() as c:
        c.execute("PRAGMA journal_mode=WAL")
        had_notes = c.execute("SELECT 1 FROM sqlite_master WHERE name='lead_notes'").fetchone()
        had_leads = c.execute("SELECT 1 FROM sqlite_master WHERE name='leads'").fetchone()
        c.executescript(SCHEMA)
        if had_leads and not had_notes:
            # Carry the old one-line note of each lead into its new conversation.
            c.execute(
                "INSERT INTO lead_notes(lead_id, user_id, kind, body, at) "
                "SELECT id, NULL, 'action', notes, COALESCE(created_at, datetime('now')) FROM leads "
                "WHERE COALESCE(notes, '') <> ''")
        columns = {r["name"] for r in c.execute("PRAGMA table_info(leads)")}
        if "assigned_to" not in columns:
            c.execute("ALTER TABLE leads ADD COLUMN assigned_to INTEGER REFERENCES users(id)")
            c.execute("ALTER TABLE leads ADD COLUMN assigned_at TEXT")
        if "business" in {r["name"] for r in c.execute("PRAGMA table_info(reels)")}:
            # Reels are kept per category (one advertisement reel serves every business in it), not per business.
            c.execute("ALTER TABLE reels RENAME COLUMN business TO category")
        if "phone_intl" not in columns:
            # Google's number with the country code, needed for WhatsApp links.
            c.execute("ALTER TABLE leads ADD COLUMN phone_intl TEXT DEFAULT ''")
        if "media_name" not in {r["name"] for r in c.execute("PRAGMA table_info(drafts)")}:
            c.execute("ALTER TABLE drafts ADD COLUMN media_name TEXT")
            c.execute("ALTER TABLE drafts ADD COLUMN media_kind TEXT")
            c.execute("ALTER TABLE drafts ADD COLUMN media_size INTEGER")
        if "email" not in columns:
            c.execute("ALTER TABLE leads ADD COLUMN email TEXT DEFAULT ''")
            c.execute("ALTER TABLE leads ADD COLUMN email_checked INTEGER DEFAULT 0")
        if "words" not in {r["name"] for r in c.execute("PRAGMA table_info(searches)")}:
            # what Google was asked, apart from the lead category (user 2026-12-23: categories come from adtwist)
            c.execute("ALTER TABLE searches ADD COLUMN words TEXT DEFAULT ''")
        if "subject" not in {r["name"] for r in c.execute("PRAGMA table_info(drafts)")}:
            c.execute("ALTER TABLE drafts ADD COLUMN subject TEXT NOT NULL DEFAULT ''")
        if "can_search" not in {r["name"] for r in c.execute("PRAGMA table_info(users)")}:
            c.execute("ALTER TABLE users ADD COLUMN can_search INTEGER NOT NULL DEFAULT 0")
            c.execute(f"ALTER TABLE users ADD COLUMN google_limit INTEGER NOT NULL DEFAULT {int(config.DEFAULT_USER_GOOGLE_LIMIT)}")
        if "temp_password" not in {r["name"] for r in c.execute("PRAGMA table_info(users)")}:
            # Kept readable for admins only while the user has not yet chosen their own password.
            c.execute("ALTER TABLE users ADD COLUMN temp_password TEXT")
        if "full_name" not in {r["name"] for r in c.execute("PRAGMA table_info(users)")}:
            # Profile details the person fills in themselves; the name signs their messages.
            for column in ("full_name", "email", "phone"):
                c.execute(f"ALTER TABLE users ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        if "user_id" not in {r["name"] for r in c.execute("PRAGMA table_info(searches)")}:
            c.execute("ALTER TABLE searches ADD COLUMN user_id INTEGER REFERENCES users(id)")
        if "slug" not in {r["name"] for r in c.execute("PRAGMA table_info(reels)")}:
            # Reel packs (2026-12-23): our own campaign reels imported with their WhatsApp-size video and poster;
            # url holds the reel's share page (adtwist.ai/watch/<slug>). Pasted links keep slug NULL.
            for column in ("slug TEXT", "title TEXT NOT NULL DEFAULT ''", "made_for TEXT NOT NULL DEFAULT ''",
                           "lang TEXT NOT NULL DEFAULT ''", "video TEXT", "poster TEXT", "seconds REAL"):
                c.execute(f"ALTER TABLE reels ADD COLUMN {column}")
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS reels_slug ON reels(slug) WHERE slug IS NOT NULL")


def user_calls_today(user_id, service="places"):
    with connect() as c:
        row = c.execute(
            "SELECT calls FROM user_usage WHERE day=? AND user_id=? AND service=?",
            (date.today().isoformat(), user_id, service),
        ).fetchone()
    return row["calls"] if row else 0


def bump(service, n=1, user_id=None):
    with connect() as c:
        if user_id is not None:
            c.execute(
                "INSERT INTO user_usage(day, user_id, service, calls) VALUES(?,?,?,?) "
                "ON CONFLICT(day, user_id, service) DO UPDATE SET calls = calls + excluded.calls",
                (date.today().isoformat(), user_id, service, n),
            )
        c.execute(
            "INSERT INTO api_usage(day, service, calls) VALUES(?,?,?) "
            "ON CONFLICT(day, service) DO UPDATE SET calls = calls + excluded.calls",
            (date.today().isoformat(), service, n),
        )


def calls_today(service):
    with connect() as c:
        row = c.execute(
            "SELECT calls FROM api_usage WHERE day=? AND service=?",
            (date.today().isoformat(), service),
        ).fetchone()
    return row["calls"] if row else 0


def cap_left(service):
    return config.DAILY_CAPS[service] - calls_today(service)
