"""Message templates (user, 2026-12-23): written by admins, used by everyone (the website and the interns' app).

- message: an ordinary WhatsApp chat, e.g. a first hello or a follow-up. Fields: {business} {me} {city}.
- campaign: goes with a campaign ad's video; must carry {link} (the ad's share page). An OFFER template also carries
  {code} (the business's own coupon) and {percent} (the discount the code was made at, so the message and the checkout
  always agree), and may use {until} (the code's last day). A template without them sends no discount (user, 2026-12-24:
  "offering discounts is not the right method ... be aspirational"): no code is made. Also {business}, {me}, {city}, {title}.
The first campaign template is seeded from config.CAMPAIGN_MESSAGE (the New Year text).
"""
import re

import config
import db

KINDS = {"message": "Message", "campaign": "Campaign"}
FIELDS = {"message": ("business", "me", "city"),
          "campaign": ("business", "me", "city", "link", "code", "percent", "until", "title")}
NEEDS = {"message": (), "campaign": ("link",)}
OFFER = ("code", "percent", "until")


def offer(body):
    """Whether a campaign template carries a discount (its own coupon at a percent)."""
    return any("{" + f + "}" in (body or "") for f in OFFER)

SCHEMA = """
CREATE TABLE IF NOT EXISTS msg_templates(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1, sort INTEGER NOT NULL DEFAULT 0,
  user_id INTEGER REFERENCES users(id), created_at TEXT, updated_at TEXT);
"""


def init():
    with db.connect() as c:
        c.executescript(SCHEMA)
        if not c.execute("SELECT 1 FROM msg_templates WHERE kind='campaign'").fetchone():
            c.execute("INSERT INTO msg_templates(kind, title, body, created_at, updated_at) VALUES('campaign', ?, ?, ?, ?)",
                      ("New Year offer", config.CAMPAIGN_MESSAGE, db.now(), db.now()))


def problem(kind, title, body):
    """What's wrong with a template, or None."""
    if kind not in KINDS:
        return "Pick Message or Campaign."
    if not title.strip():
        return "Give it a short name."
    if not body.strip():
        return "Write the message."
    used = set(re.findall(r"\{(\w+)\}", body))
    unknown = used - set(FIELDS[kind])
    if unknown:
        return "Unknown field" + ("s" if len(unknown) > 1 else "") + ": " + ", ".join("{" + u + "}" for u in sorted(unknown)) + \
            ". A " + KINDS[kind].lower() + " template can use " + ", ".join("{" + f + "}" for f in FIELDS[kind]) + "."
    missing = [f for f in NEEDS[kind] if f not in used]
    if missing:
        return "A campaign template must include {link} (the ad's page)."
    if kind == "campaign" and used & set(OFFER) and not {"code", "percent"} <= used:
        return ("An offer needs both {code} and {percent}, so the message and the checkout agree; "
                "or leave all of {code}, {percent} and {until} out for a message without a discount.")
    return None


def listing(kind=None, active_only=True):
    with db.connect() as c:
        return [dict(r) for r in c.execute(
            "SELECT t.*, u.username AS author FROM msg_templates t LEFT JOIN users u ON u.id = t.user_id "
            "WHERE (? IS NULL OR t.kind = ?) AND (? = 0 OR t.active = 1) ORDER BY t.kind, t.sort, t.id",
            (kind, kind, int(active_only)))]


def first(kind):
    rows = listing(kind)
    return rows[0] if rows else None


def get(tid, kind=None):
    with db.connect() as c:
        r = c.execute("SELECT * FROM msg_templates WHERE id=? AND active=1", (int(tid),)).fetchone()
    return dict(r) if r and (kind is None or r["kind"] == kind) else None


def save(tid, kind, title, body, user_id):
    title, body = " ".join(title.split())[:80], body.strip()[:1500]
    why = problem(kind, title, body)
    if why:
        raise ValueError(why)
    with db.connect() as c:
        if tid:
            c.execute("UPDATE msg_templates SET kind=?, title=?, body=?, user_id=?, updated_at=? WHERE id=?",
                      (kind, title, body, user_id, db.now(), int(tid)))
        else:
            c.execute("INSERT INTO msg_templates(kind, title, body, user_id, created_at, updated_at) VALUES(?,?,?,?,?,?)",
                      (kind, title, body, user_id, db.now(), db.now()))


def retire(tid):
    with db.connect() as c:
        c.execute("UPDATE msg_templates SET active=0, updated_at=? WHERE id=?", (db.now(), int(tid)))


def fill(body, lead, me):
    """A message template filled for one business."""
    vals = {"business": lead.get("name") or "there", "me": me.get("full_name") or me["username"], "city": lead.get("city") or ""}
    for k, v in vals.items():
        body = body.replace("{" + k + "}", v)
    return body
