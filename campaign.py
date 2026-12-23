"""Campaign sends: our reels with a coupon, on WhatsApp (2026-12-23).

How it's sent (user, 2026-12-23): one lead at a time from WhatsApp Web, logged in on the team's own number. "Open in
WhatsApp" asks adtwist whether the ad can still be sent, gets the lead's own code, and opens the chat with the message typed
in (the lead's name, the reel's share link with its preview, the code); the person presses Send there and can attach the
video (the reel's WhatsApp copy) by hand. A second number for the API needs another business, so send() below, the template
send from such a number, stays switched off (WA_TOKEN empty) until there is one.


The portal (adtwist.ai) decides what may be sent. An admin uploads a reel to WhatsApp there and allows it under a category;
this box only fetches that list (at midnight and on the Refresh button) and sends. The team never handles the media.
- Before every send the box asks the portal again whether the reel can still be sent, so a revoked ad never goes out.
- Each lead gets its own one-time code from the portal (PORTAL_CAMPAIGN_KEY, within the portal's caps), noted with the
  lead it went to.
- The message is the approved marketing template (WA_TEMPLATE): the reel's video at the top, the body's values in
  WA_BODY_PARAMS order, the buttons in WA_BUTTONS order (copy_code: the code; url: the reel's slug at the end of the link).
- One lead or a list of up to MAX_LIST at a time; never the same reel to the same lead twice; CAMPAIGN_DAILY_SENDS a day.
- Members send to the leads assigned to them; admins to any lead.
"""
import json
import os
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta, timezone

import httpx

import config
import db
import pipeline

IST = timezone(timedelta(hours=5, minutes=30))
MAX_LIST = 10
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,80}$")
BODY_VALUES = ("business", "code", "percent", "until", "me")
BUTTON_KINDS = ("copy_code", "url")

SCHEMA = """
CREATE TABLE IF NOT EXISTS campaign_reels(
  slug TEXT PRIMARY KEY, category TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', business TEXT NOT NULL DEFAULT '',
  line TEXT NOT NULL DEFAULT '', lang TEXT NOT NULL DEFAULT '', seconds REAL, watch TEXT, poster TEXT, player TEXT,
  video TEXT, media_id TEXT, fetched_at TEXT);
CREATE TABLE IF NOT EXISTS campaign_sends(
  id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE, slug TEXT NOT NULL,
  code TEXT, user_id INTEGER REFERENCES users(id), at TEXT, status TEXT NOT NULL, wa_id TEXT, error TEXT,
  UNIQUE(lead_id, slug));
CREATE TABLE IF NOT EXISTS campaign_state(key TEXT PRIMARY KEY, value TEXT);
"""


def init():
    with db.connect() as c:
        c.executescript(SCHEMA)
        if "percent" not in {r["name"] for r in c.execute("PRAGMA table_info(campaign_sends)")}:
            c.execute("ALTER TABLE campaign_sends ADD COLUMN percent INTEGER")


def portal_on():
    return bool(config.PORTAL_URL and config.PORTAL_CAMPAIGN_KEY)


def sending_on():
    return bool(portal_on() and config.WA_TOKEN and config.WA_PHONE_ID and config.WA_TEMPLATE)


def _state(c, key, value=None):
    if value is None:
        row = c.execute("SELECT value FROM campaign_state WHERE key=?", (key,)).fetchone()
        return row["value"] if row else ""
    c.execute("INSERT INTO campaign_state(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
              (key, value))


def state():
    with db.connect() as c:
        return {k: _state(c, k) for k in ("fetched_at", "fetch_error", "fetch_day")}


def _portal(method, path, body=None):
    r = httpx.request(method, config.PORTAL_URL.rstrip("/") + path, json=body, timeout=30,
                      headers={"X-Campaign-Key": config.PORTAL_CAMPAIGN_KEY, "User-Agent": "leadfinder-campaign"})
    try:
        j = r.json()
    except ValueError:
        j = {}
    if r.status_code >= 400:
        raise RuntimeError(j.get("error") or f"adtwist said {r.status_code}")
    return j


# ---------- the list ----------

def sync():
    """Fetch the allowed reels from the portal; the list here becomes exactly that (revoked ones drop out)."""
    if not portal_on():
        return "The portal isn't connected (PORTAL_URL, PORTAL_CAMPAIGN_KEY)."
    try:
        reels = _portal("GET", "/api/campaign/reels").get("reels") or []
    except (httpx.HTTPError, RuntimeError) as e:
        with db.connect() as c:
            _state(c, "fetch_error", f"{db.now()}: {e}"[:300])
        return f"Couldn't fetch the list: {e}"
    try:                                   # the categories adtwist defines (user 2026-12-23); the lead box only uses them
        cats = [str(x)[:80] for x in (_portal("GET", "/api/campaign/categories").get("categories") or []) if str(x).strip()]
    except (httpx.HTTPError, RuntimeError):
        cats = None                        # keep the last list
    now = db.now()
    with db.connect() as c:
        c.execute("DELETE FROM campaign_reels")
        for r in reels:
            if not SLUG_RE.match(str(r.get("slug") or "")) or not _https(r.get("watch")):
                continue
            c.execute("""INSERT INTO campaign_reels(slug, category, title, business, line, lang, seconds, watch, poster, player,
                         video, media_id, fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (r["slug"], str(r.get("category") or "")[:80], str(r.get("title") or "")[:200],
                       str(r.get("business") or "")[:120], str(r.get("line") or "")[:400], str(r.get("lang") or "")[:8],
                       float(r.get("seconds") or 0), _https(r.get("watch")), _https(r.get("poster")), _https(r.get("player")),
                       _https(r.get("video")), str(r.get("media_id") or "")[:80] or None, now))
        _state(c, "fetched_at", now)
        _state(c, "fetch_error", "")
        if cats is not None:
            _state(c, "categories", json.dumps(cats, ensure_ascii=False))
        _state(c, "fetch_day", datetime.now(IST).date().isoformat())
    return ""


def _https(url):
    url = str(url or "")
    return url if url.startswith("https://") else ""


def _nightly():
    """Fetch once a day after midnight (India time), and on start."""
    while True:
        try:
            if portal_on() and state()["fetch_day"] != datetime.now(IST).date().isoformat():
                sync()
        except Exception:  # noqa: BLE001  (never kill the timer)
            pass
        time.sleep(600)


def start():
    if os.environ.get("LEADFINDER_NO_TIMERS"):
        return
    threading.Thread(target=_nightly, daemon=True).start()


def reels():
    with db.connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM campaign_reels ORDER BY category COLLATE NOCASE, title")]


# ---------- who can get a reel ----------

def candidates(slug, me):
    """Leads in the reel's category with a WhatsApp number who haven't had this reel, that this person may send to."""
    with db.connect() as c:
        reel = c.execute("SELECT category FROM campaign_reels WHERE slug=?", (slug,)).fetchone()
        if not reel:
            return []
        rows = c.execute(
            """SELECT l.id, l.name, l.city, l.phone, l.phone_intl, l.address, l.source, l.status, l.assigned_to,
                      u.username AS owner,
                      (SELECT COUNT(*) FROM campaign_sends s WHERE s.lead_id = l.id AND s.status IN ('sent', 'opened')
                         AND s.slug <> ?) AS got_any,
                      (SELECT ou.username || ' · ' || substr(s.at, 1, 10) FROM campaign_sends s LEFT JOIN users ou ON ou.id = s.user_id
                         WHERE s.lead_id = l.id AND s.slug = ? AND s.status = 'opened') AS opened
               FROM leads l LEFT JOIN users u ON u.id = l.assigned_to
               WHERE l.category = ? COLLATE NOCASE AND l.status NOT IN ('not interested', 'skip')
                 AND NOT EXISTS (SELECT 1 FROM campaign_sends s WHERE s.lead_id = l.id AND s.slug = ? AND s.status IN ('sent', 'sending'))
                 AND (? = 'admin' OR l.assigned_to = ?)
               ORDER BY opened IS NOT NULL, l.name COLLATE NOCASE""", (slug, slug, reel["category"], slug, me["role"], me["id"])).fetchall()
    out = []
    for r in rows:
        number = pipeline.whatsapp_number(r["phone_intl"], r["phone"], r["address"], r["source"] == "manual")
        if number:
            out.append(dict(r, number=number))
    return out


def sent_today(user_id=None):
    """Sends today (India time): all, or one person's. An opened chat counts; opening it again doesn't."""
    day = datetime.now(IST).date()
    start_utc = datetime(day.year, day.month, day.day, tzinfo=IST).astimezone(timezone.utc).isoformat(timespec="seconds")
    with db.connect() as c:
        return c.execute("""SELECT COUNT(*) FROM campaign_sends WHERE status IN ('sent', 'opened') AND at >= ?
                            AND (? IS NULL OR user_id = ?)""", (start_utc, user_id, user_id)).fetchone()[0]


def history(limit=50, me=None):
    with db.connect() as c:
        return [dict(r) for r in c.execute(
            """SELECT s.*, l.name AS lead, u.username AS who, r.title FROM campaign_sends s
               JOIN leads l ON l.id = s.lead_id LEFT JOIN users u ON u.id = s.user_id
               LEFT JOIN campaign_reels r ON r.slug = s.slug
               WHERE (? = 'admin' OR s.user_id = ?) ORDER BY s.id DESC LIMIT ?""",
            (me["role"] if me else "admin", me["id"] if me else 0, limit))]


# ---------- the message ----------

def _until(days):
    return (datetime.now(IST).date() + timedelta(days=days)).isoformat()


def _say_until(iso):
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%B')}"


def values(lead, code, me, until, percent=None):
    return {"business": lead["name"] or "there", "code": code, "percent": str(percent or config.CAMPAIGN_PERCENT),
            "until": _say_until(until), "me": (me.get("full_name") or me["username"]), "city": lead.get("city") or ""}


def components(media_id, slug, vals):
    comps = [{"type": "header", "parameters": [{"type": "video", "video": {"id": media_id}}]}]
    body = [p for p in config.WA_BODY_PARAMS if p in BODY_VALUES]
    if body:
        comps.append({"type": "body", "parameters": [{"type": "text", "text": vals[p]} for p in body]})
    for i, kind in enumerate(b for b in config.WA_BUTTONS if b in BUTTON_KINDS):
        if kind == "copy_code":
            comps.append({"type": "button", "sub_type": "copy_code", "index": str(i),
                          "parameters": [{"type": "coupon_code", "coupon_code": vals["code"]}]})
        else:
            comps.append({"type": "button", "sub_type": "url", "index": str(i), "parameters": [{"type": "text", "text": slug}]})
    return comps


def preview(reel, lead, me):
    """What the lead will read: the default campaign template with this lead's values (a placeholder code)."""
    return message(reel, lead, "ADT-XXXX-XXXX", me, _until(config.CAMPAIGN_DAYS))


def _wa_send(number, comps):
    r = httpx.post(f"https://graph.facebook.com/{config.GRAPH_API_VERSION}/{config.WA_PHONE_ID}/messages", timeout=30,
                   headers={"Authorization": f"Bearer {config.WA_TOKEN}"},
                   json={"messaging_product": "whatsapp", "to": number, "type": "template",
                         "template": {"name": config.WA_TEMPLATE, "language": {"code": config.WA_TEMPLATE_LANG},
                                      "components": comps}})
    try:
        j = r.json()
    except ValueError:
        j = {}
    if r.status_code >= 400:
        raise RuntimeError(((j.get("error") or {}).get("message") or r.text)[:200])
    return ((j.get("messages") or [{}])[0]).get("id", "")


def _claim(c, lead_id, slug, user_id):
    """Mark the lead as being sent this reel; False when it already has it (or another click is sending it)."""
    try:
        c.execute("INSERT INTO campaign_sends(lead_id, slug, user_id, at, status) VALUES(?,?,?,?, 'sending')",
                  (lead_id, slug, user_id, db.now()))
        return True
    except sqlite3.IntegrityError:
        return c.execute("""UPDATE campaign_sends SET status='sending', user_id=?, at=?, error=NULL
                            WHERE lead_id=? AND slug=? AND (status='failed' OR (status='opened' AND code IS NULL))""",
                         (user_id, db.now(), lead_id, slug)).rowcount == 1


def send(slug, lead_ids, me, note_event):
    """Send the reel to these leads. [{"lead_id", "name", "ok", "error"}], or raises ValueError with what's wrong."""
    if not sending_on():
        raise ValueError("Sending isn't switched on yet: the campaign WhatsApp number and its template are still being set up.")
    ids = list(dict.fromkeys(int(x) for x in lead_ids))
    if not 1 <= len(ids) <= MAX_LIST:
        raise ValueError(f"Pick 1 to {MAX_LIST} leads.")
    if sent_today() + len(ids) > config.CAMPAIGN_DAILY_SENDS:
        raise ValueError(f"Today's campaign sends are used up ({sent_today()} of {config.CAMPAIGN_DAILY_SENDS}).")
    if not SLUG_RE.match(slug or ""):
        raise ValueError("No such reel.")
    check = _portal("GET", f"/api/campaign/reels/{slug}/check")          # the quick "can I still send it?"
    if not check.get("ok"):
        with db.connect() as c:
            c.execute("DELETE FROM campaign_reels WHERE slug=?", (slug,))
        raise ValueError(check.get("why") or "This ad can't be sent any more.")
    allowed = {x["id"]: x for x in candidates(slug, me)}
    leads = [allowed[i] for i in ids if i in allowed]
    out = [{"lead_id": i, "ok": False, "error": "Not on this reel's list (no WhatsApp number, already sent, or not yours)."}
           for i in ids if i not in allowed]
    claimed = []
    with db.connect() as c:
        for x in leads:
            if _claim(c, x["id"], slug, me["id"]):
                claimed.append(x)
            else:
                out.append({"lead_id": x["id"], "name": x["name"], "ok": False, "error": "Already sent (or being sent right now)."})
    leads = claimed
    if not leads:
        return out
    until = _until(config.CAMPAIGN_DAYS)
    try:
        codes = _portal("POST", "/api/campaign/codes", {
            "notes": [f"lead {x['id']}: {x['name']}"[:120] for x in leads], "percent": config.CAMPAIGN_PERCENT,
            "expires": until}).get("codes") or []
    except (httpx.HTTPError, RuntimeError) as e:
        with db.connect() as c:
            for x in leads:
                c.execute("UPDATE campaign_sends SET status='failed', error=? WHERE lead_id=? AND slug=?",
                          (f"No code: {e}"[:200], x["id"], slug))
        raise ValueError(f"adtwist didn't give the codes: {e}")
    for x, code in zip(leads, [k.get("code", "") for k in codes] + [""] * len(leads)):
        if not code:
            error, wa_id = "No code came back for this lead.", ""
        else:
            try:
                wa_id, error = _wa_send(x["number"], components(check["media_id"], slug, values(x, code, me, until))), ""
            except (httpx.HTTPError, RuntimeError) as e:
                wa_id, error = "", f"WhatsApp refused: {e}"
        with db.connect() as c:
            c.execute("UPDATE campaign_sends SET status=?, code=?, wa_id=?, error=?, at=? WHERE lead_id=? AND slug=?",
                      ("failed" if error else "sent", code or None, wa_id or None, error or None, db.now(), x["id"], slug))
            if not error:
                note_event(c, x, slug, code, until)
        out.append({"lead_id": x["id"], "name": x["name"], "ok": not error, "error": error})
    return out


def code_status():
    """Ask the portal which of our sent codes were used (the Sent list's column)."""
    with db.connect() as c:
        codes = [r[0] for r in c.execute("SELECT code FROM campaign_sends WHERE code IS NOT NULL ORDER BY id DESC LIMIT 100")]
    if not codes or not portal_on():
        return {}
    try:
        return {x["code"]: x.get("status", "") for x in _portal("POST", "/api/campaign/codes/status", {"codes": codes}).get("codes") or []}
    except (httpx.HTTPError, RuntimeError):
        return {}


# ---------- one by one, from WhatsApp Web ----------

MIN_PERCENT, MAX_PERCENT = 10, 50


def message(reel, lead, code, me, until, percent=None, body=None):
    """A campaign template (body; else the default campaign template) filled for this lead."""
    vals = values(lead, code, me, until, percent)
    text = body if body is not None else default_body()
    for k, v in dict(vals, link=reel["watch"], title=reel["title"]).items():
        text = text.replace("{" + k + "}", v)
    return text


def default_body():
    import msgtemplates
    t = msgtemplates.first("campaign")
    return t["body"] if t else config.CAMPAIGN_MESSAGE


def lead_for(lead_id, me):
    """The lead, if this person may contact it on WhatsApp: {...lead, number}; else ValueError."""
    with db.connect() as c:
        r = c.execute("SELECT id, name, city, category, phone, phone_intl, address, source, status, assigned_to FROM leads WHERE id=?",
                      (int(lead_id),)).fetchone()
    if not r:
        raise ValueError("That business isn't in Lead Finder.")
    if me["role"] != "admin" and r["assigned_to"] != me["id"]:
        raise ValueError("This business isn't assigned to you.")
    if r["status"] in ("not interested", "skip"):
        raise ValueError(f"This business is marked {r['status']}.")
    number = pipeline.whatsapp_number(r["phone_intl"], r["phone"], r["address"], r["source"] == "manual")
    if not number:
        raise ValueError("This business has no number that works on WhatsApp.")
    return dict(r, number=number)


def videos_for(lead_id):
    """The allowed ads for a lead's own category only (user, 2026-12-23: a cake business sees only cake reels); each says
    whether this lead already had it."""
    with db.connect() as c:
        lead = c.execute("SELECT category FROM leads WHERE id=?", (int(lead_id),)).fetchone()
        had = {r[0]: r[1] for r in c.execute(
            "SELECT slug, status FROM campaign_sends WHERE lead_id=? AND status IN ('sent', 'opened')", (int(lead_id),))}
    own = ((lead["category"] if lead else "") or "").strip().lower()
    out = []
    for r in reels():
        if own and r["category"].strip().lower() == own:
            out.append(dict(r, own=True, had=r["slug"] in had))
    return sorted(out, key=lambda r: (r["had"], r["title"]))


def prepare(slug, lead_id, me, percent=None, body=None):
    """Ready one lead's campaign message: {"number", "text", "code", "percent", "video", "again", "lead", "until"}.
    Checks with adtwist that the ad is still allowed, gets the lead's own code at this percent, and records it as opened;
    the person sends it from WhatsApp. Opening the same ad for the same lead again keeps its code and percent.
    Raises ValueError with what's wrong."""
    if not portal_on():
        raise ValueError("The campaign isn't connected to adtwist yet.")
    if not SLUG_RE.match(slug or ""):
        raise ValueError("No such ad.")
    import msgtemplates
    with_offer = msgtemplates.offer(body if body is not None else default_body())
    if with_offer:
        percent = int(percent or config.CAMPAIGN_PERCENT)
        if not MIN_PERCENT <= percent <= MAX_PERCENT:
            raise ValueError(f"The discount is {MIN_PERCENT}% to {MAX_PERCENT}%.")
    else:                                               # a message without a discount: no code, nothing to agree with
        percent = 0
    lead = lead_for(lead_id, me)
    with db.connect() as c:
        reel = c.execute("SELECT * FROM campaign_reels WHERE slug=?", (slug,)).fetchone()
        old = c.execute("SELECT code, at, percent, status FROM campaign_sends WHERE lead_id=? AND slug=?", (lead["id"], slug)).fetchone()
    if not reel:
        raise ValueError("This ad isn't on the campaign list any more. Refresh the list.")
    reel = dict(reel)
    if old and old["status"] == "sent":
        raise ValueError("This business already got this ad.")
    check = _portal("GET", f"/api/campaign/reels/{slug}/check")           # the quick "can I still send it?"
    if not check.get("ok"):
        with db.connect() as c:
            c.execute("DELETE FROM campaign_reels WHERE slug=?", (slug,))
        raise ValueError(check.get("why") or "This ad can't be sent any more.")
    if old and old["status"] == "opened" and not with_offer:                 # opened before: send it now, still no code
        return {"number": lead["number"], "text": message(reel, lead, "", me, _until(config.CAMPAIGN_DAYS), 0, body), "code": "",
                "percent": 0, "video": reel.get("video") or "", "again": True, "lead": lead, "until": ""}
    if old and old["status"] == "opened" and old["code"]:
        pct = old["percent"] or config.CAMPAIGN_PERCENT                    # the code was made at this percent
        until = (datetime.fromisoformat(old["at"]).astimezone(IST).date() + timedelta(days=config.CAMPAIGN_DAYS)).isoformat()
        return {"number": lead["number"], "text": message(reel, lead, old["code"], me, until, pct, body), "code": old["code"],
                "percent": pct, "video": reel.get("video") or "", "again": True, "lead": lead, "until": until}
    if sent_today(me["id"]) >= config.CAMPAIGN_DAILY_PER_USER:
        raise ValueError(f"That's {config.CAMPAIGN_DAILY_PER_USER} today: the rest tomorrow (it keeps the number healthy).")
    if sent_today() >= config.CAMPAIGN_DAILY_SENDS:
        raise ValueError(f"The team's {config.CAMPAIGN_DAILY_SENDS} for today are done: the rest tomorrow.")
    with db.connect() as c:
        if not _claim(c, lead["id"], slug, me["id"]):
            raise ValueError("Someone is sending this ad to this business right now.")
    until = _until(config.CAMPAIGN_DAYS)
    if not with_offer:
        with db.connect() as c:
            c.execute("UPDATE campaign_sends SET status='opened', code=NULL, percent=0, at=?, error=NULL WHERE lead_id=? AND slug=?",
                      (db.now(), lead["id"], slug))
        return {"number": lead["number"], "text": message(reel, lead, "", me, until, 0, body), "code": "",
                "percent": 0, "video": reel.get("video") or "", "again": False, "lead": lead, "until": ""}
    try:
        got = _portal("POST", "/api/campaign/codes", {"notes": [f"lead {lead['id']}: {lead['name']}"[:120]],
                                                      "percent": percent, "expires": until}).get("codes") or []
        code = got[0]["code"]
    except (httpx.HTTPError, RuntimeError, IndexError, KeyError) as e:
        with db.connect() as c:
            c.execute("UPDATE campaign_sends SET status='failed', error=? WHERE lead_id=? AND slug=?",
                      (f"No code: {e}"[:200], lead["id"], slug))
        raise ValueError(f"adtwist didn't give a code: {e}")
    with db.connect() as c:
        c.execute("UPDATE campaign_sends SET status='opened', code=?, percent=?, at=?, error=NULL WHERE lead_id=? AND slug=?",
                  (code, percent, db.now(), lead["id"], slug))
    return {"number": lead["number"], "text": message(reel, lead, code, me, until, percent, body), "code": code,
            "percent": percent, "video": reel.get("video") or "", "again": False, "lead": lead, "until": until}


def open_chat(slug, lead_id, me):
    """The website's Open in WhatsApp: the default campaign template at the default percent."""
    return prepare(slug, lead_id, me)


def _key(name):
    """One trade, two spellings: case, spaces and "&" / "and" don't count (same rule as adtwist's)."""
    return re.sub(r"[^a-z0-9\u0900-\u097f]+", "", (name or "").lower().replace("&", "and"))


def categories():
    """The lead categories: the list adtwist defines (fetched with the reels); before the first fetch, the ones in use."""
    with db.connect() as c:
        raw = _state(c, "categories")
        if raw:
            try:
                return json.loads(raw)
            except ValueError:
                pass
        return [r[0] for r in c.execute("SELECT DISTINCT category FROM leads WHERE category <> '' ORDER BY 1")]


def canon(name):
    """The defined category for a picked or typed one, or "" if it isn't on the list."""
    k = _key(name)
    return next((x for x in categories() if _key(x) == k), "") if k else ""
