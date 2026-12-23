"""Background work: one worker thread, one job at a time, so API calls never overlap."""
import json
import queue
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

import config
import db
import pipeline

_queue = queue.Queue()
_state = {"running": None, "log": deque(maxlen=40)}
_started = False


def log(message):
    _state["log"].appendleft(f"{datetime.now().strftime('%H:%M:%S')}  {message}")


def status():
    return {"running": _state["running"], "queued": _queue.qsize(), "log": list(_state["log"])}


def enqueue(label, fn, *args):
    _queue.put((label, fn, args))


def _worker():
    while True:
        label, fn, args = _queue.get()
        _state["running"] = label
        log(f"Started: {label}")
        try:
            fn(*args)
            log(f"Finished: {label}")
        except Exception as e:  # keep the worker alive whatever happens
            log(f"Failed: {label} ({type(e).__name__})")
        finally:
            _state["running"] = None


def start():
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_worker, daemon=True).start()


def _cutoff(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


# ---------- scoring ----------

def score_leads(lead_ids=None):
    with db.connect() as c:
        sql = (
            "SELECT l.id, l.phone, l.handle, l.rating, l.reviews, p.followers, p.latest_post_at, p.engagement_pct, "
            "p.reels_in_recent, p.recent_posts, p.error, p.fetched_at "
            "FROM leads l LEFT JOIN profiles p ON p.lead_id = l.id"
        )
        rows = c.execute(sql).fetchall() if lead_ids is None else [
            r for i in lead_ids for r in c.execute(sql + " WHERE l.id=?", (i,)).fetchall()
        ]
        for r in rows:
            if not config.INSTAGRAM_ENABLED:
                score, notes = pipeline.score_google(r["phone"], r["handle"], r["rating"], r["reviews"])
            else:
                profile = None
                if r["fetched_at"]:
                    profile = dict(r)
                    profile["days_since_post"] = pipeline.days_since(r["latest_post_at"])
                score, notes = pipeline.score_lead(profile, r["phone"], r["handle"])
            c.execute(
                "INSERT OR REPLACE INTO scores(lead_id, score, reasons, scored_at) VALUES(?,?,?,?)",
                (r["id"], score, "; ".join(notes), db.now()),
            )
    return len(rows)


# ---------- handles ----------

def set_handle(c, lead_id, handle):
    """Set a handle unless another lead already has it. Returns the other lead's id on a clash."""
    other = c.execute("SELECT id FROM leads WHERE handle=? AND id<>?", (handle, lead_id)).fetchone()
    if other:
        return other["id"]
    c.execute("UPDATE leads SET handle=? WHERE id=?", (handle, lead_id))
    c.execute("DELETE FROM profiles WHERE lead_id=?", (lead_id,))
    return None


def discover_handles(lead_ids=None):
    with db.connect() as c:
        rows = c.execute(
            "SELECT id, website FROM leads WHERE handle IS NULL AND handle_checked=0 "
            "AND website IS NOT NULL AND website<>''"
        ).fetchall()
    if lead_ids is not None:
        rows = [r for r in rows if r["id"] in set(lead_ids)]
    found = 0
    for r in rows:
        if db.cap_left("website") < 2:
            log("Daily cap for website fetches reached; the rest will be checked on the next run")
            break
        handle, requests = pipeline.find_handle(r["website"])
        if requests:
            db.bump("website", requests)
        with db.connect() as c:
            c.execute("UPDATE leads SET handle_checked=1 WHERE id=?", (r["id"],))
            if handle:
                clash = set_handle(c, r["id"], handle)
                if clash:
                    c.execute(
                        "UPDATE leads SET status='skip', notes=trim(notes || ' duplicate of lead #' || ?) WHERE id=?",
                        (clash, r["id"]),
                    )
                else:
                    found += 1
    log(f"Handles: checked {len(rows)} websites, found {found}")


def discover_emails(lead_ids=None):
    """Look on each lead's own website for a contact email. Every website is checked once."""
    with db.connect() as c:
        rows = c.execute(
            "SELECT id, website FROM leads WHERE COALESCE(email, '') = '' AND COALESCE(email_checked, 0) = 0 "
            "AND website IS NOT NULL AND website<>''"
        ).fetchall()
    if lead_ids is not None:
        rows = [r for r in rows if r["id"] in set(lead_ids)]
    found = 0
    for r in rows:
        if db.cap_left("website") < 2:
            log("Daily cap for website fetches reached; the rest will be checked on the next run")
            break
        email, requests = pipeline.find_email(r["website"])
        if requests:
            db.bump("website", requests)
        with db.connect() as c:
            c.execute("UPDATE leads SET email_checked=1 WHERE id=?", (r["id"],))
            if email:
                c.execute("UPDATE leads SET email=? WHERE id=? AND COALESCE(email, '') = ''", (email, r["id"]))
                found += 1
    log(f"Emails: checked {len(rows)} websites, found {found}")


# ---------- profiles ----------

def fetch_profiles(lead_ids=None):
    if not config.INSTAGRAM_ENABLED:
        score_leads(lead_ids)
        return
    with db.connect() as c:
        rows = c.execute(
            "SELECT l.id, l.handle FROM leads l LEFT JOIN profiles p ON p.lead_id = l.id "
            "WHERE l.handle IS NOT NULL AND l.status<>'skip' AND (p.fetched_at IS NULL OR p.fetched_at < ?)",
            (_cutoff(config.PROFILE_CACHE_DAYS),),
        ).fetchall()
    if lead_ids is not None:
        rows = [r for r in rows if r["id"] in set(lead_ids)]
    done = 0
    for r in rows:
        if db.cap_left("instagram") < 1:
            log(f"Daily Instagram cap reached; {len(rows) - done} profiles left for a later run")
            break
        db.bump("instagram")
        try:
            bd = pipeline.ig_profile(r["handle"])
            summary, error, raw = pipeline.summarize_profile(bd), None, json.dumps(bd)
        except pipeline.IGRateLimited:
            log(f"Instagram rate limit hit; {len(rows) - done} profiles left, re-run later")
            break
        except pipeline.IGTokenInvalid:
            log("Instagram token is invalid or expired (error 190). Replace IG_ACCESS_TOKEN and restart")
            break
        except pipeline.IGNotFound as e:
            summary, error, raw = {}, str(e), None
        with db.connect() as c:
            c.execute(
                "INSERT OR REPLACE INTO profiles(lead_id, fetched_at, followers, media_count, latest_post_at, "
                "days_since_post, engagement_pct, reels_in_recent, recent_posts, error, raw_json) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (r["id"], db.now(), summary.get("followers"), summary.get("media_count"),
                 summary.get("latest_post_at"), summary.get("days_since_post"), summary.get("engagement_pct"),
                 summary.get("reels_in_recent"), summary.get("recent_posts"), error, raw),
            )
        done += 1
        time.sleep(0.3)
    log(f"Profiles: fetched {done} of {len(rows)} due")
    score_leads(lead_ids)


# ---------- search ----------

def backfill_phones(limit=500):
    """Google's international number for saved leads that lack it (one Place Details call each, inside the Places cap).
    Run: .venv/bin/python -c "import jobs; jobs.backfill_phones()" """
    with db.connect() as c:
        rows = c.execute("SELECT id, place_id, name FROM leads WHERE coalesce(phone_intl,'')='' AND coalesce(place_id,'')<>'' "
                         "AND source='places' ORDER BY id LIMIT ?", (limit,)).fetchall()
    got = none = 0
    for r in rows:
        if db.cap_left("places") < 1:
            log(f"Daily Google Places cap reached; {len(rows) - got - none} leads left for a later run")
            break
        db.bump("places")
        try:
            national, intl = pipeline.place_phones(r["place_id"])
        except pipeline.ApiError as e:
            log(f"{r['name']}: {e}")
            continue
        with db.connect() as c:
            if intl:
                c.execute("UPDATE leads SET phone_intl=?, phone=CASE WHEN coalesce(phone,'')='' THEN ? ELSE phone END WHERE id=?",
                          (intl, national, r["id"]))
                got += 1
            else:
                none += 1
    log(f"International numbers: {got} found, {none} with none on Google, of {len(rows)} leads")
    return got, none


def cached_search(category, city, words=""):
    """A search with the same words in the same city in the last days (the words are what Google was asked)."""
    words = words or category
    with db.connect() as c:
        return c.execute(
            "SELECT * FROM searches WHERE lower(coalesce(nullif(words, ''), category))=lower(?) AND lower(city)=lower(?) "
            "AND ran_at > ? AND result_count > 1 ORDER BY ran_at DESC LIMIT 1",
            (words, city, _cutoff(config.PLACES_CACHE_DAYS)),
        ).fetchone()


def run_search(category, city, user_id=None, user_limit=None, words=""):
    """category: adtwist's lead category the results go under; words: what Google is asked (default the category).
    user_limit: the user's Google calls a day, or None for no personal limit."""
    words = words or category
    if cached_search(category, city, words):
        log(f"'{words} in {city}' already ran in the last {config.PLACES_CACHE_DAYS} days; served from the database")
        return
    places, token, calls = [], None, 0
    for page in range(3):
        if db.cap_left("places") < 1:
            log("Daily Google Places cap reached; stopped")
            break
        if user_limit is not None and db.user_calls_today(user_id) >= user_limit:
            log("The user's daily Google call limit is reached; stopped")
            break
        if page:
            time.sleep(2)  # a nextPageToken needs a moment before it works
        db.bump("places", user_id=user_id)
        calls += 1
        try:
            batch, token = pipeline.places_search(f"{words} in {city}", token)
        except pipeline.ApiError as e:
            log(str(e))
            break
        # Google can read an unusual trade word as the place itself ("Tour and travels in Bengaluru" -> the city
        # Bengaluru, 2026-12-23): a result named like the city is not a business
        places += [p for p in batch if (p.get("name") or "").strip().lower() != city.strip().lower()]
        if not token:
            break
    if not calls:
        return
    ids, new = [], 0
    with db.connect() as c:
        for p in places:
            if not p["place_id"]:
                continue
            row = c.execute("SELECT id FROM leads WHERE place_id=?", (p["place_id"],)).fetchone()
            if row:
                c.execute(
                    "UPDATE leads SET name=?, phone=?, phone_intl=?, website=?, address=?, rating=?, reviews=? WHERE id=?",
                    (p["name"], p["phone"], p.get("phone_intl", ""), p["website"], p["address"], p["rating"], p["reviews"], row["id"]),
                )
                ids.append(row["id"])
                continue
            cur = c.execute(
                "INSERT INTO leads(place_id, name, phone, phone_intl, website, address, rating, reviews, source, tag, "
                "category, city, created_at) VALUES(?,?,?,?,?,?,?,?,'places',?,?,?,?)",
                (p["place_id"], p["name"], p["phone"], p.get("phone_intl", ""), p["website"], p["address"], p["rating"], p["reviews"],
                 "trade" if pipeline.is_trade(p["name"]) else "", category, city, db.now()),
            )
            ids.append(cur.lastrowid)
            new += 1
        c.execute(
            "INSERT INTO searches(category, city, ran_at, result_count, api_calls, user_id, words) VALUES(?,?,?,?,?,?,?)",
            (category, city, db.now(), len(places), calls, user_id, words),
        )
    log(f"Places: {len(places)} results, {new} new leads, {calls} API calls")
    if len(places) <= 1:
        log(f"Google found almost nothing for '{words} in {city}'. Try other search words: the plain trade word people "
            f"search for, e.g. 'travel agency' rather than 'tour and travels'.")
    discover_handles(ids)
    discover_emails(ids)
    fetch_profiles(ids)
