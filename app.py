"""Lead Finder team page. Run: uvicorn app:app --host 0.0.0.0 --port 13001"""
import csv
import re
import secrets
import io
import json
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlencode, urlparse

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import auth
import campaign
import config
import db
import jobs
import mailer
import msgtemplates
import pipeline

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=config.BASE / "static"), name="static")
templates = Jinja2Templates(directory=config.BASE / "templates")
# Changes when a style or script file changes, so browsers never keep showing an old copy.
templates.env.globals["v"] = int(max(f.stat().st_mtime for f in (config.BASE / "static").iterdir()))
db.init()
campaign.init()
msgtemplates.init()
auth.bootstrap()
jobs.start()
campaign.start()

COOKIE = "lf_session"
_fails = {}  # "ip:<addr>" or "user:<name>" -> (failed attempts, time of first one)


# ---------- sign-in ----------

def _deny(request, message, status=403):
    if request.url.path.startswith("/api/") or request.method != "GET":
        return JSONResponse({"error": message}, status_code=status)
    return RedirectResponse("/login" if status == 401 else "/", status_code=303)


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    public = path == "/login" or path.startswith("/static/")
    public = public or path in ("/api/app/login", "/api/app/version")
    bearer = request.headers.get("authorization", "")
    token = bearer[7:].strip() if bearer.lower().startswith("bearer ") else request.cookies.get(COOKIE)  # the interns' app
    user = None if public else auth.session_user(token)
    request.state.user = user
    if not public:
        if not user:
            return _deny(request, "Sign in again", 401)
        if user["must_change"] and path not in ("/account", "/logout"):
            if request.method == "GET":
                return RedirectResponse("/account", status_code=303)
            return JSONResponse({"error": "Choose a new password first"}, status_code=403)
        if (path.startswith("/users") or path.startswith("/templates")) and user["role"] != "admin":
            return _deny(request, "Admins only")
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if not path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def _locked(key):
    count, first = _fails.get(key, (0, 0))
    if time.time() - first > config.LOGIN_LOCK_SECONDS:
        _fails.pop(key, None)
        return False
    return count >= config.LOGIN_MAX_FAILS


@app.get("/login")
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html", {"error": None, "username": ""})


@app.post("/login")
def login(request: Request, username: str = Form(""), password: str = Form("")):
    username = username.strip().lower()[:40]
    keys = [f"ip:{request.client.host if request.client else '?'}", f"user:{username}"]

    def fail(message, status):
        return templates.TemplateResponse(
            request, "login.html", {"error": message, "username": username}, status_code=status)

    if any(_locked(k) for k in keys):
        return fail("Too many wrong attempts. Wait five minutes and try again.", 429)
    user = auth.authenticate(username, password)
    if not user:
        for k in keys:
            count, first = _fails.get(k, (0, time.time()))
            _fails[k] = (count + 1, first)
        return fail("Wrong username or password.", 401)
    for k in keys:
        _fails.pop(k, None)
    response = RedirectResponse("/account" if user["must_change"] else "/", status_code=303)
    response.set_cookie(
        COOKIE, auth.new_session(user["id"]), max_age=config.SESSION_DAYS * 86400,
        httponly=True, samesite="strict", secure=request.url.scheme == "https",
    )
    return response


@app.post("/logout")
def logout(request: Request):
    auth.end_session(request.cookies.get(COOKIE))
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE)
    return response


def _job(request):
    """Job status for the page. Members do not see what other people are searching for."""
    status = jobs.status()
    if request.state.user and request.state.user["role"] != "admin":
        status["log"] = []
        if status["running"]:
            status["running"] = "A job is running"
    return status


def _profile(me):
    with db.connect() as c:
        row = c.execute("SELECT created_at FROM users WHERE id=?", (me["id"],)).fetchone()
        leads = c.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(status='new'), 0) AS new, "
            "COALESCE(SUM(status='contacted'), 0) AS contacted, COALESCE(SUM(status='replied'), 0) AS replied, "
            "COALESCE(SUM(status='not interested'), 0) AS not_interested FROM leads WHERE assigned_to=?",
            (me["id"],)).fetchone()
        searches = c.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(api_calls), 0) AS calls, MAX(ran_at) AS last "
            "FROM searches WHERE user_id=?", (me["id"],)).fetchone()
    admin = me["role"] == "admin"
    used = db.user_calls_today(me["id"])
    limit = None if admin else (me["google_limit"] if me["can_search"] else 0)
    return {
        "since": (row["created_at"] or "")[:10], "leads": leads, "searches": searches, "admin": admin,
        "can_search": admin or bool(me["can_search"]), "used": used, "limit": limit,
        "left": None if admin else max(0, limit - used),
        "pct": 0 if not limit else min(100, round(used * 100 / limit)),
        "team_cap": config.DAILY_CAPS["places"], "team_used": db.calls_today("places"),
    }


def _account(request, error=None, done=False, status=200, profile_error=None, saved=False, form=None):
    me = request.state.user
    return templates.TemplateResponse(request, "account.html", {
        "error": error, "done": done, "job": _job(request), "p": _profile(me),
        "profile_error": profile_error, "saved": saved or request.query_params.get("saved"),
        "form": form or {"full_name": me["full_name"], "email": me["email"], "phone": me["phone"]},
        "sender": pipeline.sender_name(me)}, status_code=status)


@app.post("/account/profile")
def save_profile(request: Request, full_name: str = Form(""), email: str = Form(""), phone: str = Form("")):
    me = request.state.user
    form = {"full_name": " ".join(full_name.split())[:60], "email": email.strip()[:120], "phone": " ".join(phone.split())[:30]}
    problem = None
    if re.search(r"[<>{}@/\\]", form["full_name"]):
        problem = "Use only letters, spaces and simple punctuation in your name."
    elif form["email"] and not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+", form["email"]):
        problem = "That does not look like an email address."
    elif form["phone"] and not (re.fullmatch(r"\+?[\d ()\-]+", form["phone"]) and 6 <= len(re.sub(r"\D", "", form["phone"])) <= 15):
        problem = "That does not look like a phone number."
    if problem:
        return _account(request, profile_error=problem, status=400, form=form)
    with db.connect() as c:
        c.execute("UPDATE users SET full_name=?, email=?, phone=? WHERE id=?",
                  (form["full_name"], form["email"], form["phone"], me["id"]))
    return RedirectResponse("/account?saved=1#details", status_code=303)


@app.get("/account")
def account_page(request: Request):
    return _account(request)


@app.post("/account")
def change_password(request: Request, current: str = Form(""), new: str = Form(""), again: str = Form("")):
    me = request.state.user
    error = None
    if not auth.authenticate(me["username"], current):
        error = "The current password is not right."
    elif new != again:
        error = "The two new passwords do not match."
    elif new == current:
        error = "Choose a password different from the current one."
    else:
        error = auth.password_problem(new, me["username"])
    if error:
        return _account(request, error=error, status=400)
    auth.set_password(me["id"], new, must_change=False)
    auth.end_user_sessions(me["id"], keep_token=request.cookies.get(COOKIE))
    if me["must_change"]:
        if me["role"] == "admin":
            auth.INITIAL_PASSWORD_FILE.unlink(missing_ok=True)
        return RedirectResponse("/?msg=" + quote("Password changed. You are all set."), status_code=303)
    return _account(request, done=True)


# ---------- users (admin) ----------

def _users_page(request, error=None, secret=None, status=200):
    with db.connect() as c:
        users = c.execute(
            "SELECT u.*, COUNT(l.id) AS leads, "
            "COALESCE(SUM(l.status IN ('new', 'contacted')), 0) AS open_leads, "
            "COALESCE(SUM(l.status = 'replied'), 0) AS replied, "
            "(SELECT COALESCE(SUM(calls), 0) FROM user_usage x WHERE x.user_id = u.id AND x.service = 'places' "
            " AND x.day = date('now', 'localtime')) AS calls_today "
            "FROM users u LEFT JOIN leads l ON l.assigned_to = u.id GROUP BY u.id ORDER BY u.active DESC, u.username"
        ).fetchall()
    return templates.TemplateResponse(
        request, "users.html", {
            "users": users, "error": error, "secret": secret, "job": _job(request),
            "cap": config.DAILY_CAPS["places"], "cap_used": db.calls_today("places"),
            "default_limit": config.DEFAULT_USER_GOOGLE_LIMIT},
        status_code=status)


def _target(user_id):
    with db.connect() as c:
        row = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return dict(row) if row else None


def _other_admins(user_id):
    with db.connect() as c:
        return c.execute(
            "SELECT COUNT(*) FROM users WHERE role='admin' AND active=1 AND id<>?", (user_id,)).fetchone()[0]


@app.get("/users")
def users_page(request: Request):
    return _users_page(request)


@app.post("/users/add")
def add_user(request: Request, username: str = Form(""), role: str = Form("member")):
    username = username.strip().lower()
    if not auth.USERNAME_RE.match(username):
        return _users_page(request, "Usernames are 3 to 30 characters: letters, digits, dot, dash or underscore.", status=400)
    if role not in ("member", "admin"):
        return _users_page(request, "Unknown role.", status=400)
    with db.connect() as c:
        exists = c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone()
    if exists:
        return _users_page(request, f"There is already a user called {username}.", status=409)
    password = auth.temp_password()
    auth.create_user(username, password, role, must_change=True)
    return _users_page(request, secret={"username": username, "password": password, "what": "Account created"})


@app.post("/users/{user_id}/reset")
def reset_password(request: Request, user_id: int):
    target = _target(user_id)
    if not target:
        return _users_page(request, "User not found.", status=404)
    if target["id"] == request.state.user["id"]:
        return _users_page(request, "Change your own password on the Account page.", status=400)
    password = auth.temp_password()
    auth.set_password(user_id, password, must_change=True)
    auth.end_user_sessions(user_id)
    _fails.pop(f"user:{target['username']}", None)
    return _users_page(request, secret={"username": target["username"], "password": password, "what": "Password reset"})


@app.post("/users/{user_id}/role")
def change_role(request: Request, user_id: int, role: str = Form("")):
    target = _target(user_id)
    if not target or role not in ("member", "admin"):
        return _users_page(request, "User or role not found.", status=404)
    if role == "member" and target["role"] == "admin" and target["active"] and not _other_admins(user_id):
        return _users_page(request, "There has to be at least one active admin.", status=400)
    with db.connect() as c:
        c.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
    return RedirectResponse("/users", status_code=303)


@app.post("/users/{user_id}/search")
def set_search_access(request: Request, user_id: int, can_search: str = Form(""), google_limit: int = Form(...)):
    if not _target(user_id):
        return _users_page(request, "User not found.", status=404)
    if not 1 <= google_limit <= 1000:
        return _users_page(request, "The daily limit has to be between 1 and 1000 Google calls.", status=400)
    with db.connect() as c:
        c.execute("UPDATE users SET can_search=?, google_limit=? WHERE id=?",
                  (1 if can_search else 0, google_limit, user_id))
    return RedirectResponse("/users", status_code=303)


@app.post("/users/{user_id}/active")
def set_active(request: Request, user_id: int, active: int = Form(...)):
    target = _target(user_id)
    if not target:
        return _users_page(request, "User not found.", status=404)
    if not active:
        if target["id"] == request.state.user["id"]:
            return _users_page(request, "You cannot deactivate your own account.", status=400)
        if target["role"] == "admin" and not _other_admins(user_id):
            return _users_page(request, "There has to be at least one active admin.", status=400)
        auth.end_user_sessions(user_id)
    with db.connect() as c:
        c.execute("UPDATE users SET active=? WHERE id=?", (1 if active else 0, user_id))
    return RedirectResponse("/users", status_code=303)


@app.post("/users/{user_id}/release")
def release_leads(request: Request, user_id: int):
    """Hand a user's unfinished leads back to the pool."""
    with db.connect() as c:
        rows = c.execute(
            "SELECT id FROM leads WHERE assigned_to=? AND status IN ('new', 'contacted')", (user_id,)).fetchall()
        for r in rows:
            c.execute("UPDATE leads SET assigned_to=NULL, assigned_at=NULL WHERE id=?", (r["id"],))
            _event(c, r["id"], request.state.user["id"], "released", "by admin")
    return RedirectResponse("/users", status_code=303)


def _event(c, lead_id, user_id, action, detail=""):
    c.execute(
        "INSERT INTO lead_events(lead_id, user_id, at, action, detail) VALUES(?,?,?,?,?)",
        (lead_id, user_id, db.now(), action, detail[:200]),
    )


# ---------- leads ----------

SORTS = {
    "score": "COALESCE(s.score, -1) DESC, COALESCE(p.followers, 0) DESC, l.id",
    "followers": "COALESCE(p.followers, -1) DESC, l.id",
    "recent": "p.latest_post_at IS NULL, p.latest_post_at DESC, l.id",
    "newest": "l.created_at DESC, l.id DESC",
    "name": "l.name COLLATE NOCASE, l.id",
    "reviews": "COALESCE(l.reviews, -1) DESC, l.id",
    "rating": "COALESCE(l.rating, -1) DESC, COALESCE(l.reviews, 0) DESC, l.id",
}


PAGE_SIZES = [25, 50, 100, 200]
_HAS_SITE = "COALESCE(l.website, '') <> ''"
_SOCIAL = "(" + " OR ".join(
    f"l.website LIKE '%//{h}/%' OR l.website LIKE '%.{h}/%' OR l.website LIKE '%//{h}' OR l.website LIKE '%.{h}'"
    for h in config.SOCIAL_HOSTS) + ")"
WEBSITE_FILTERS = {
    "own": f"{_HAS_SITE} AND NOT {_SOCIAL}",
    "social": f"{_HAS_SITE} AND {_SOCIAL}",
    "none": f"NOT {_HAS_SITE}",
}


def site_info(url):
    """(kind, host) where kind is 'own', 'social' or 'none'."""
    if not url or not url.startswith("http"):
        return "none", ""
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    if not host:
        return "none", ""
    social = any(host == h or host.endswith("." + h) for h in config.SOCIAL_HOSTS)
    return ("social" if social else "own"), host


def query_leads(params, limit=None, me=None):
    where, args = [], []
    for field in ("city", "category", "status"):
        if params.get(field):
            where.append(f"l.{field} = ?")
            args.append(params[field])
    if not params.get("status") and params.get("show_skipped") != "1":
        where.append("l.status <> 'skip'")
    if params.get("handle") == "yes":
        where.append("l.handle IS NOT NULL")
    elif params.get("handle") == "no":
        where.append("l.handle IS NULL")
    assigned = params.get("assigned")
    if assigned == "me" and me:
        where.append("l.assigned_to = ?")
        args.append(me["id"])
    elif assigned == "none":
        where.append("l.assigned_to IS NULL")
    elif assigned and assigned.isdigit():
        where.append("l.assigned_to = ?")
        args.append(int(assigned))
    if params.get("website") in WEBSITE_FILTERS:
        where.append("(" + WEBSITE_FILTERS[params["website"]] + ")")
    if params.get("hide_trade") == "1":
        where.append("l.tag <> 'trade'")
    try:
        if params.get("min_score"):
            where.append("COALESCE(s.score, 0) >= ?")
            args.append(int(params["min_score"]))
    except ValueError:
        pass
    if params.get("q"):
        where.append("(l.name LIKE ? OR l.handle LIKE ? OR l.phone LIKE ? OR l.notes LIKE ? OR l.email LIKE ?)")
        args += [f"%{params['q']}%"] * 5
    sql = (
        "SELECT l.*, p.followers, p.latest_post_at, p.engagement_pct, p.reels_in_recent, p.recent_posts, "
        "p.error AS profile_error, p.fetched_at, s.score, s.reasons, u.username AS owner, "
        "(SELECT COUNT(*) FROM lead_notes n WHERE n.lead_id = l.id) AS note_count "
        "FROM leads l LEFT JOIN profiles p ON p.lead_id = l.id LEFT JOIN scores s ON s.lead_id = l.id "
        "LEFT JOIN users u ON u.id = l.assigned_to "
        + ("WHERE " + " AND ".join(where) if where else "")
        + " ORDER BY " + SORTS.get(params.get("sort"), SORTS["score"])
    )
    with db.connect() as c:
        rows = [dict(r) for r in c.execute(sql, args).fetchall()]
    for rank, r in enumerate(rows, 1):
        r["rank"] = rank
        r["can_edit"] = bool(me) and (me["role"] == "admin" or r["assigned_to"] == me["id"])
        r["site_kind"], r["site_host"] = site_info(r["website"])
        r["days_since_post"] = pipeline.days_since(r["latest_post_at"])
    return rows[:limit] if limit else rows, len(rows)


def _warnings():
    out = []
    if not config.GOOGLE_PLACES_API_KEY:
        out.append("GOOGLE_PLACES_API_KEY is not set, so searches cannot run yet.")
    if config.INSTAGRAM_ENABLED and config.IG_TOKEN_EXPIRES:
        try:
            left = (date.fromisoformat(config.IG_TOKEN_EXPIRES) - date.today()).days
            if left <= 10:
                out.append(f"The Instagram token {'expired' if left < 0 else f'expires in {left} days'}. Generate a new one.")
        except ValueError:
            pass
    return out


def _back(message):
    return RedirectResponse(f"/?msg={quote(message)}", status_code=303)


@app.get("/")
def leads_page(request: Request):
    params = dict(request.query_params)
    me = request.state.user
    rows, total = query_leads(params, me=me)
    try:
        per_page = int(params.get("per_page", 50))
    except ValueError:
        per_page = 50
    if per_page not in PAGE_SIZES:
        per_page = 50
    pages = max(1, -(-total // per_page))
    try:
        page = min(max(1, int(params.get("page", 1))), pages)
    except ValueError:
        page = 1
    rows = rows[(page - 1) * per_page: page * per_page]
    keep = {k: v for k, v in params.items() if k not in ("page", "msg") and v}
    page_qs = urlencode(keep)
    with db.connect() as c:
        cities = [r[0] for r in c.execute("SELECT DISTINCT city FROM leads WHERE city<>'' ORDER BY 1")]
        categories = [r[0] for r in c.execute("SELECT DISTINCT category FROM leads WHERE category<>'' ORDER BY 1")]
        counts = c.execute(
            "SELECT COUNT(*) AS total, SUM(handle IS NULL AND status<>'skip') AS no_handle, "
            f"SUM({WEBSITE_FILTERS['own']}) AS own_site, "
            "SUM(status='new') AS new, SUM(status='contacted') AS contacted, SUM(status='replied') AS replied, "
            "SUM(assigned_to = ?) AS mine, SUM(assigned_to IS NULL AND status <> 'skip') AS unassigned FROM leads l",
            (me["id"],),
        ).fetchone()
        team = c.execute("SELECT id, username, active FROM users ORDER BY username").fetchall()
    return templates.TemplateResponse(request, "leads.html", {
        "rows": rows, "total": total, "f": params, "page": page, "pages": pages, "per_page": per_page,
        "page_sizes": PAGE_SIZES, "page_base": "/?" + (page_qs + "&" if page_qs else "") + "page=",
        "first": (page - 1) * per_page + 1 if total else 0, "cities": cities, "categories": categories,
        "counts": counts, "team": team, "me": me, "calls_left": auth.google_calls_left(me),
        "cap_left": max(0, db.cap_left("places")), "statuses": config.STATUSES, "warnings": _warnings(),
        "default_country": config.DEFAULT_COUNTRY, "trades": campaign.categories(),
        "msg": params.get("msg"), "ig": config.INSTAGRAM_ENABLED, "export_qs": urlencode({k: v for k, v in params.items() if k not in ("page", "per_page", "msg")}), "job": _job(request),
    })


NOTE_KINDS = {"customer": "Customer", "action": "Our action"}


@app.get("/leads/{lead_id}")
def lead_page(request: Request, lead_id: int):
    me = request.state.user
    with db.connect() as c:
        lead = c.execute(
            "SELECT l.*, p.followers, p.latest_post_at, p.engagement_pct, p.reels_in_recent, p.recent_posts, "
            "s.score, s.reasons, u.username AS owner FROM leads l LEFT JOIN profiles p ON p.lead_id = l.id "
            "LEFT JOIN scores s ON s.lead_id = l.id LEFT JOIN users u ON u.id = l.assigned_to WHERE l.id=?",
            (lead_id,)).fetchone()
        if not lead:
            return RedirectResponse("/?msg=" + quote("That lead does not exist."), status_code=303)
        notes = c.execute(
            "SELECT n.kind, n.body, n.at, u.username FROM lead_notes n LEFT JOIN users u ON u.id = n.user_id "
            "WHERE n.lead_id=? ORDER BY n.id", (lead_id,)).fetchall()
        events = c.execute(
            "SELECT e.action, e.detail, e.at, u.username FROM lead_events e LEFT JOIN users u ON u.id = e.user_id "
            "WHERE e.lead_id=? AND e.action<>'note' ORDER BY e.id", (lead_id,)).fetchall()
        team = c.execute("SELECT id, username, active FROM users ORDER BY username").fetchall()
    lead = dict(lead)
    lead["site_kind"], lead["site_host"] = site_info(lead["website"])
    lead["days_since_post"] = pipeline.days_since(lead["latest_post_at"])
    lead["can_edit"] = me["role"] == "admin" or lead["assigned_to"] == me["id"]
    lead["wa_number"] = pipeline.whatsapp_number(lead.get("phone_intl"), lead["phone"], lead["address"], lead["source"] == "manual")
    lead["wa_draft"] = pipeline.whatsapp_draft(lead["name"], me)
    with db.connect() as c:
        saved = c.execute("SELECT id, title, body, subject, is_default, media_name, media_kind FROM drafts ORDER BY is_default DESC, title COLLATE NOCASE").fetchall()
        reel_rows = c.execute("SELECT category, url, note FROM reels ORDER BY (category = ? COLLATE NOCASE) DESC, id DESC LIMIT 60",
                              ((lead["category"] or "").strip(),)).fetchall()
    own = (lead["category"] or "").strip().lower()
    reels = [{"url": r["url"], "own": bool(own) and r["category"].lower() == own,
              "label": " · ".join(x for x in (r["category"], r["note"], _reel_site(r["url"])) if x)} for r in reel_rows]
    standard_subject = pipeline.fill_draft(config.EMAIL_SUBJECT, lead["name"], me, lead["city"], lead["category"])
    drafts = [{"title": d["title"], "default": bool(d["is_default"]), "media": d["media_name"], "kind": d["media_kind"],
               "subject": pipeline.fill_draft(d["subject"], lead["name"], me, lead["city"], lead["category"]) or standard_subject,
               "text": pipeline.fill_draft(d["body"], lead["name"], me, lead["city"], lead["category"])}
              for d in saved]
    if drafts and drafts[0]["default"]:
        lead["wa_draft"] = drafts[0]["text"]
        drafts.append({"title": "Standard message", "default": False, "subject": standard_subject,
                       "text": pipeline.whatsapp_draft(lead["name"], me)})
    elif drafts:
        drafts.insert(0, {"title": "Standard message", "default": True, "subject": standard_subject, "text": lead["wa_draft"]})
    lead["subject"] = drafts[0]["subject"] if drafts else standard_subject
    mail = {"on": config.ZOHO_ENABLED, "from": mailer.from_address(),
            "left": max(0, min(config.EMAIL_DAILY_PER_USER - db.user_calls_today(me["id"], "email"), db.cap_left("email")))}
    thread = [{"type": "note", "kind": n["kind"], "body": n["body"], "who": n["username"], "at": n["at"]} for n in notes]
    wording = {"took": "took this lead", "released": "released this lead", "assigned": "assigned this lead",
               "status": "changed the status:", "created": "added this lead by hand"}
    for e in events:
        text = " ".join(x for x in (e["username"] or "Someone", wording.get(e["action"], e["action"]), e["detail"]) if x)
        thread.append({"type": "event", "text": text, "at": e["at"]})
    thread.sort(key=lambda t: t["at"] or "")
    camp = [dict(x, opened=c_lead["opened"]) for x in campaign.reels()
            for c_lead in campaign.candidates(x["slug"], me) if c_lead["id"] == lead_id] if lead["can_edit"] else []
    return templates.TemplateResponse(request, "lead.html", {
        "camp": camp, "camp_percent": config.CAMPAIGN_PERCENT, "camp_offer": msgtemplates.offer(campaign.default_body()),
        "r": lead, "thread": thread, "team": team, "me": me, "statuses": config.STATUSES,
        "ig": config.INSTAGRAM_ENABLED, "ig_view": config.INSTAGRAM_VIEW,
        "job": _job(request), "error": request.query_params.get("error"), "msg": request.query_params.get("msg"),
        "drafts": drafts, "mail": mail, "reels": reels,
    })


_ig_refreshed = {}  # lead id -> time of the last forced refresh


@app.get("/leads/{lead_id}/instagram")
def lead_instagram(request: Request, lead_id: int, refresh: int = 0):
    """The lead's Instagram profile as a piece of page, loaded by the lead page after it opens."""
    def show(**ctx):
        return templates.TemplateResponse(request, "_instagram.html", {"lead_id": lead_id, **ctx})

    got = _ig_data(request, lead_id, refresh)
    if got is None:
        return Response(status_code=204)
    handle, profile, unavailable, note, fetched_at, found = got
    response = show(handle=handle, p=profile, unavailable=unavailable, note=note, fetched_at=fetched_at)
    if found:
        response.headers["X-Lead-Email"] = found
    return response


def _ig_data(request, lead_id, refresh=0):
    """(handle, profile, unavailable, note, fetched_at, found email) for a lead's Instagram; None without a handle.
    Cached IG_VIEW_CACHE_HOURS; each fresh lookup counts against the daily Instagram cap."""
    with db.connect() as c:
        lead = c.execute("SELECT handle, email FROM leads WHERE id=?", (lead_id,)).fetchone()
        saved = c.execute("SELECT * FROM ig_views WHERE lead_id=?", (lead_id,)).fetchone()
    if not lead or not lead["handle"] or not config.INSTAGRAM_VIEW:
        return None
    handle = lead["handle"]
    if saved and saved["handle"] != handle:
        saved = None
    age = None
    if saved:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(saved["fetched_at"])).total_seconds() / 3600
    if refresh and time.time() - _ig_refreshed.get(lead_id, 0) < 60:
        refresh = 0     # at most one forced refresh a minute for each lead
    note = None
    if saved is None or refresh or age >= config.IG_VIEW_CACHE_HOURS:
        if db.cap_left("instagram") < 1:
            note = "Today's Instagram lookup limit is used up."
        else:
            db.bump("instagram", user_id=request.state.user["id"])
            _ig_refreshed[lead_id] = time.time()
            error = data = None
            try:
                data = json.dumps(pipeline.ig_view(handle))
            except pipeline.IGRateLimited:
                note = "Instagram is limiting lookups right now. Try again later."
            except pipeline.IGTokenInvalid:
                note = "The Instagram token was rejected. An admin needs to replace it."
            except pipeline.IGNotFound as e:
                if str(e).startswith("request failed"):
                    note = "Could not reach Instagram."
                else:
                    error = "unavailable"
            if data or error:
                with db.connect() as c:
                    c.execute("INSERT OR REPLACE INTO ig_views(lead_id, handle, fetched_at, error, json) VALUES(?,?,?,?,?)",
                              (lead_id, handle, db.now(), error, data))
                    saved = c.execute("SELECT * FROM ig_views WHERE lead_id=?", (lead_id,)).fetchone()
    if saved is None:
        return handle, None, False, note, None, None
    profile = pipeline.view_model(json.loads(saved["json"])) if saved["json"] else None
    found = pipeline.extract_email(profile["bio"] or "") if profile and not lead["email"] else None
    if found:
        # Many small businesses put their contact address in the Instagram bio: keep it on the lead
        with db.connect() as c:
            c.execute("UPDATE leads SET email=?, email_checked=1 WHERE id=? AND COALESCE(email, '') = ''", (found, lead_id))
    return handle, profile, bool(saved["error"]), note, saved["fetched_at"], found


@app.get("/leads/{lead_id}/instagram/more")
def lead_instagram_more(request: Request, lead_id: int, after: str = ""):
    """The next page of a lead's posts. Not saved: each press is one Instagram lookup."""
    with db.connect() as c:
        lead = c.execute("SELECT handle FROM leads WHERE id=?", (lead_id,)).fetchone()
    if not lead or not lead["handle"] or not config.INSTAGRAM_VIEW or not pipeline.CURSOR_RE.fullmatch(after):
        return JSONResponse({"error": "Could not load more posts"}, status_code=400)
    if db.cap_left("instagram") < 1:
        return JSONResponse({"error": "Today's Instagram lookup limit is used up"}, status_code=429)
    db.bump("instagram", user_id=request.state.user["id"])
    try:
        page = pipeline.view_model(pipeline.ig_view(lead["handle"], after))
    except pipeline.IGRateLimited:
        return JSONResponse({"error": "Instagram is limiting lookups right now. Try again later"}, status_code=429)
    except (pipeline.IGTokenInvalid, pipeline.IGNotFound):
        return JSONResponse({"error": "Could not load more posts"}, status_code=502)
    html = templates.get_template("_ig_posts.html").render(posts=page["posts"])
    return {"html": html, "count": len(page["posts"]), "after": page["after"]}


@app.post("/leads/{lead_id}/notes")
def add_note(request: Request, lead_id: int, kind: str = Form(""), body: str = Form("")):
    me = request.state.user
    body = body.strip()[:2000]
    back = f"/leads/{lead_id}"

    def refuse(message):
        return RedirectResponse(f"{back}?error={quote(message)}#composer", status_code=303)

    with db.connect() as c:
        lead = c.execute("SELECT assigned_to FROM leads WHERE id=?", (lead_id,)).fetchone()
        if not lead:
            return RedirectResponse("/", status_code=303)
        if me["role"] != "admin" and lead["assigned_to"] != me["id"]:
            return refuse("Take this lead before adding notes." if lead["assigned_to"] is None
                          else "This lead belongs to someone else.")
        if kind not in NOTE_KINDS:
            return refuse("Choose whether this is from the customer or our action.")
        if not body:
            return refuse("Write something first.")
        c.execute("INSERT INTO lead_notes(lead_id, user_id, kind, body, at) VALUES(?,?,?,?,?)",
                  (lead_id, me["id"], kind, body, db.now()))
        c.execute("UPDATE leads SET notes=? WHERE id=?", (body[:1000], lead_id))  # latest note, for the list
        _event(c, lead_id, me["id"], "note", f"({NOTE_KINDS[kind].lower()}) {body}")
    return RedirectResponse(back + "#latest", status_code=303)


@app.post("/leads/{lead_id}/whatsapp")
def whatsapp_opened(request: Request, lead_id: int, body: str = Form("")):
    """Record a message that was just opened in WhatsApp. Sending itself happens in WhatsApp, by hand."""
    me = request.state.user
    body = body.strip()[:1500]
    with db.connect() as c:
        lead = c.execute("SELECT assigned_to, status, phone, phone_intl, address, source FROM leads WHERE id=?",
                         (lead_id,)).fetchone()
        if not lead:
            return JSONResponse({"error": "Lead not found"}, status_code=404)
        if me["role"] != "admin" and lead["assigned_to"] != me["id"]:
            message = "Take this lead before messaging it" if lead["assigned_to"] is None else "This lead belongs to someone else"
            return JSONResponse({"error": message}, status_code=403)
        if not pipeline.whatsapp_number(lead["phone_intl"], lead["phone"], lead["address"], lead["source"] == "manual"):
            return JSONResponse({"error": "This lead has no number that works on WhatsApp"}, status_code=400)
        if not body:
            return JSONResponse({"error": "Write the message first"}, status_code=400)
        note = "WhatsApp: " + body
        c.execute("INSERT INTO lead_notes(lead_id, user_id, kind, body, at) VALUES(?,?,?,?,?)",
                  (lead_id, me["id"], "action", note, db.now()))
        c.execute("UPDATE leads SET notes=? WHERE id=?", (note[:1000], lead_id))
        _event(c, lead_id, me["id"], "note", f"(our action) {note}")
        if lead["status"] == "new":
            c.execute("UPDATE leads SET status='contacted' WHERE id=?", (lead_id,))
            _event(c, lead_id, me["id"], "status", "new → contacted")
    return {"ok": True}


_email_sent = {}  # lead id -> time of the last send, to stop a double click sending twice


@app.post("/leads/{lead_id}/email")
def send_email(request: Request, lead_id: int, subject: str = Form(""), body: str = Form(""), media: str = Form(""),
               to: str = Form("")):
    """Send the message to the lead's email address through Zoho, then log it on the lead."""
    me = request.state.user
    subject, body = " ".join(subject.split())[:150], body.strip()[:5000]

    def refuse(message, status=400):
        return JSONResponse({"error": message}, status_code=status)

    with db.connect() as c:
        lead = c.execute("SELECT assigned_to, status, email, name FROM leads WHERE id=?", (lead_id,)).fetchone()
        attachment = c.execute("SELECT media_name, media_kind FROM drafts WHERE media_name=?", (media,)).fetchone() if media else None
    if not lead:
        return refuse("Lead not found", 404)
    if me["role"] != "admin" and lead["assigned_to"] != me["id"]:
        return refuse("Take this lead before emailing it" if lead["assigned_to"] is None else "This lead belongs to someone else", 403)
    typed = to.strip()
    to = pipeline.clean_email(typed or lead["email"])
    if not to:
        return refuse("That does not look like an email address" if typed else "Enter the email address to send to")
    if not config.ZOHO_ENABLED:
        return refuse("Email sending is not set up yet. An admin needs to add the Zoho keys.")
    if not subject or not body:
        return refuse("Write a subject and a message first")
    if media and (not attachment or not (config.MEDIA_DIR / media).is_file()):
        return refuse("That attachment no longer exists. Reload the page.")
    if db.user_calls_today(me["id"], "email") >= config.EMAIL_DAILY_PER_USER:
        return refuse(f"You have sent your {config.EMAIL_DAILY_PER_USER} emails for today.", 429)
    if db.cap_left("email") < 1:
        return refuse("The team's email limit for today is used up.", 429)
    if time.time() - _email_sent.get(lead_id, 0) < 20:
        return refuse("An email to this lead was sent a moment ago.", 429)
    _email_sent[lead_id] = time.time()
    try:
        sender = mailer.send(to, subject, body, (f"adtwist-{attachment['media_kind']}.{media.rsplit('.', 1)[1]}",
                                                 config.MEDIA_DIR / media) if attachment else None)
    except mailer.MailError as e:
        _email_sent.pop(lead_id, None)
        return refuse(str(e), 502)
    db.bump("email", user_id=me["id"])
    note = f"Email to {to} from {sender}\nSubject: {subject}\n\n{body}"
    if attachment:
        note += f"\n\n[{attachment['media_kind']} attached]"
    with db.connect() as c:
        c.execute("INSERT INTO lead_notes(lead_id, user_id, kind, body, at) VALUES(?,?,?,?,?)",
                  (lead_id, me["id"], "action", note[:6000], db.now()))
        c.execute("UPDATE leads SET notes=?, email=?, email_checked=1 WHERE id=?", (f"Email: {subject}"[:1000], to, lead_id))
        _event(c, lead_id, me["id"], "note", f"(our action) Email to {to}: {subject}")
        if lead["status"] == "new":
            c.execute("UPDATE leads SET status='contacted' WHERE id=?", (lead_id,))
            _event(c, lead_id, me["id"], "status", "new → contacted")
    return {"ok": True, "to": to}


@app.post("/leads/{lead_id}")
def update_lead(request: Request, lead_id: int, status: str = Form(None), handle: str = Form(None),
                email: str = Form(None), clear_email: str = Form("")):
    me = request.state.user
    with db.connect() as c:
        lead = c.execute("SELECT assigned_to, status, notes FROM leads WHERE id=?", (lead_id,)).fetchone()
        if not lead:
            return JSONResponse({"error": "Lead not found"}, status_code=404)
        if me["role"] != "admin" and lead["assigned_to"] != me["id"]:
            message = "Take this lead before editing it" if lead["assigned_to"] is None else "This lead belongs to someone else"
            return JSONResponse({"error": message}, status_code=403)
        if status is not None:
            if status not in config.STATUSES:
                return JSONResponse({"error": "Unknown status"}, status_code=400)
            if status != lead["status"]:
                c.execute("UPDATE leads SET status=? WHERE id=?", (status, lead_id))
                _event(c, lead_id, me["id"], "status", f"{lead['status']} → {status}")
        if clear_email:
            email = ""          # an empty form field arrives as "not sent", so clearing has its own flag
        if email is not None:
            clean_mail = pipeline.clean_email(email) if email.strip() else ""
            if clean_mail is None:
                return JSONResponse({"error": "That does not look like an email address"}, status_code=400)
            c.execute("UPDATE leads SET email=?, email_checked=1 WHERE id=?", (clean_mail, lead_id))
        if handle is not None:
            if not handle.strip():
                c.execute("UPDATE leads SET handle=NULL, handle_checked=1 WHERE id=?", (lead_id,))
                c.execute("DELETE FROM profiles WHERE lead_id=?", (lead_id,))
            else:
                clean = pipeline.normalize_handle(handle)
                if not clean:
                    return JSONResponse({"error": "That does not look like an Instagram handle"}, status_code=400)
                clash = jobs.set_handle(c, lead_id, clean)
                if clash:
                    return JSONResponse({"error": f"@{clean} already belongs to lead #{clash}"}, status_code=409)
    if email is not None:
        return {"ok": True, "reload": True}
    if handle is not None:
        jobs.score_leads([lead_id])
        if handle.strip():
            jobs.enqueue("Fetch Instagram profile", jobs.fetch_profiles, [lead_id])
        return {"ok": True, "reload": True}
    return {"ok": True}


@app.post("/leads/{lead_id}/assign")
def assign_lead(request: Request, lead_id: int, to: str = Form("")):
    """to: 'me' to take, '' to release, or a user id (admins only)."""
    me = request.state.user
    admin = me["role"] == "admin"
    with db.connect() as c:
        lead = c.execute(
            "SELECT l.assigned_to, u.username AS owner FROM leads l LEFT JOIN users u ON u.id = l.assigned_to "
            "WHERE l.id=?", (lead_id,)).fetchone()
        if not lead:
            return JSONResponse({"error": "Lead not found"}, status_code=404)
        if to == "me":
            target, name = me["id"], me["username"]
        elif to == "":
            target, name = None, None
        else:
            if not admin:
                return JSONResponse({"error": "Only an admin can assign a lead to someone else"}, status_code=403)
            row = c.execute("SELECT id, username FROM users WHERE id=? AND active=1", (to if to.isdigit() else -1,)).fetchone()
            if not row:
                return JSONResponse({"error": "User not found or inactive"}, status_code=404)
            target, name = row["id"], row["username"]
        if target == lead["assigned_to"]:
            return {"ok": True}
        if target is None:
            if not admin and lead["assigned_to"] != me["id"]:
                return JSONResponse({"error": "This lead belongs to someone else"}, status_code=403)
            c.execute("UPDATE leads SET assigned_to=NULL, assigned_at=NULL WHERE id=?", (lead_id,))
            _event(c, lead_id, me["id"], "released", "" if lead["assigned_to"] == me["id"] else f"from {lead['owner']}")
        else:
            # The WHERE clause makes taking a lead safe when two people click at once.
            guard = "" if admin else " AND assigned_to IS NULL"
            cur = c.execute(
                f"UPDATE leads SET assigned_to=?, assigned_at=? WHERE id=?{guard}", (target, db.now(), lead_id))
            if cur.rowcount == 0:
                return JSONResponse({"error": f"{lead['owner'] or 'Someone'} already took this lead"}, status_code=409)
            _event(c, lead_id, me["id"], "took" if target == me["id"] else "assigned", "" if target == me["id"] else f"to {name}")
    return {"ok": True}


@app.post("/search")
def start_search(request: Request, category: str = Form(""), city: str = Form(""), words: str = Form("")):
    """category: one of adtwist's categories (user 2026-12-23: "the main portal defines categories, the lead just
    searches them"); words: what Google is asked, if not the category itself (e.g. "travel agency" for Travel)."""
    me = request.state.user
    left = auth.google_calls_left(me)
    if me["role"] != "admin" and not me["can_search"]:
        return _back("You do not have search access. Ask an admin to turn it on.")
    category, city, words = campaign.canon(category), " ".join(city.split())[:80], " ".join(words.split())[:80]
    if not category:
        return _back("Pick a category from the list. New ones are added on adtwist (admin → Campaign → Categories).")
    if not city:
        return _back("Enter a city.")
    words = words or category
    if not config.GOOGLE_PLACES_API_KEY:
        return _back("GOOGLE_PLACES_API_KEY is not set. Add it to .env and restart.")
    cached = jobs.cached_search(category, city, words)
    if cached:
        return RedirectResponse(
            f"/?city={quote(cached['city'])}&category={quote(cached['category'])}"
            f"&msg={quote(f'That search ran on {cached['ran_at'][:10]}; showing its saved results.')}",
            status_code=303,
        )
    if db.cap_left("places") < 1:
        return _back("Today's Google Places cap is used up. Try again tomorrow.")
    if left == 0:
        return _back(f"You have used your {me['google_limit']} Google calls for today. Try again tomorrow or ask an admin for more.")
    jobs.enqueue(f"Search: {words} in {city} ({category})", jobs.run_search, category, city, me["id"],
                 None if me["role"] == "admin" else me["google_limit"], words)
    return _back(f"Search started: {words} in {city}, under {category}. Results appear when it finishes.")


# ---------- reel links ----------

def _reel_site(url):
    host = (urlparse(url).hostname or "").lower().removeprefix("www.").removeprefix("m.")
    return {"instagram.com": "Instagram", "youtube.com": "YouTube", "youtu.be": "YouTube", "facebook.com": "Facebook",
            "fb.watch": "Facebook", "drive.google.com": "Google Drive"}.get(host, host)


def _reel_url(url):
    """A pasted link, tidied. Returns (url, problem)."""
    url = "".join((url or "").split())
    if url and "://" not in url:
        url = "https://" + url
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or "." not in (parts.hostname or "") or len(url) > 500:
        return url, "Paste the full link to the reel, for example https://www.instagram.com/reel/…"
    if any(ch in url for ch in "<>\"\'`"):
        return url, "That link has characters a link cannot contain. Copy it again from the reel."
    return url, None


def _reels_page(request, error=None, status=200, new=None):
    me = request.state.user
    new = dict(new or {})
    with db.connect() as c:
        rows = c.execute(
            "SELECT r.*, u.username AS author FROM reels r LEFT JOIN users u ON u.id = r.user_id "
            "ORDER BY r.category COLLATE NOCASE, r.id DESC").fetchall()
        counts = {(r[0] or "").strip().lower(): r[1] for r in c.execute(
            "SELECT category, COUNT(*) FROM leads GROUP BY category COLLATE NOCASE")}
        names = [r[0] for r in c.execute(
            "SELECT category FROM leads WHERE TRIM(COALESCE(category, '')) <> '' UNION SELECT category FROM reels "
            "ORDER BY 1 COLLATE NOCASE LIMIT 500")]
    seen, categories = set(), []
    for n in names:                       # one spelling per category, whatever the capitals
        if n.strip().lower() not in seen:
            seen.add(n.strip().lower())
            categories.append(n.strip())
    if not new and request.query_params.get("category"):
        new = {"category": " ".join(request.query_params["category"].split())[:80]}
    reels = [dict(r, site=_reel_site(r["url"]), leads=counts.get(r["category"].lower(), 0),
                  can_edit=me["role"] == "admin" or r["user_id"] == me["id"]) for r in rows]
    return templates.TemplateResponse(request, "reels.html", {
        "reels": reels, "categories": categories, "me": me, "error": error, "msg": request.query_params.get("msg"),
        "new": new, "job": _job(request),
    }, status_code=status)


@app.get("/reels")
def reels_page(request: Request):
    return _reels_page(request)


@app.post("/reels")
def add_reel(request: Request, category: str = Form(""), category_new: str = Form(""), url: str = Form(""),
             note: str = Form("")):
    if category == "__new__" or category_new.strip():
        category = category_new
    category, note = " ".join(category.split())[:80], " ".join(note.split())[:200]
    url, problem = _reel_url(url)
    if not category:
        problem = "Choose a category, or add a new one and type its name."
    form = {"category": category, "url": url, "note": note}
    if problem:
        return _reels_page(request, problem, 400, form)
    with db.connect() as c:
        known = c.execute("SELECT category FROM reels WHERE category=? COLLATE NOCASE UNION ALL "
                          "SELECT category FROM leads WHERE category=? COLLATE NOCASE LIMIT 1", (category, category)).fetchone()
        if known:                          # keep the spelling already in use
            category = known[0].strip()
        if c.execute("SELECT 1 FROM reels WHERE url=?", (url,)).fetchone():
            return _reels_page(request, "That reel link is already saved.", 400, form)
        if c.execute("SELECT COUNT(*) FROM reels").fetchone()[0] >= 2000:
            return _reels_page(request, "There are already 2,000 reel links. Delete some first.", 400, form)
        c.execute("INSERT INTO reels(category, url, note, user_id, created_at) VALUES(?,?,?,?,?)",
                  (category, url, note, request.state.user["id"], db.now()))
    return RedirectResponse("/reels?msg=" + quote(f"Saved the reel link for {category}."), status_code=303)


@app.post("/reels/import")
async def import_reels(request: Request, pack: UploadFile = File(None)):
    """Admins: a reel pack (reelpacks.py) from the campaign tools."""
    import reelpacks
    if request.state.user["role"] != "admin":
        return _reels_page(request, "Only an admin can import a reel pack.", 403)
    data = await pack.read() if pack is not None else b""
    if not data:
        return _reels_page(request, "Choose a reel pack (a .zip) to import.", 400)
    try:
        added, updated = reelpacks.import_pack(data, request.state.user["id"])
    except reelpacks.PackError as e:
        return _reels_page(request, str(e), 400)
    return RedirectResponse("/reels?msg=" + quote(f"Imported the pack: {added} new reel{'s' if added != 1 else ''}, "
                                                 f"{updated} updated."), status_code=303)


@app.get("/reels/export.zip")
def export_reels(request: Request, category: str = ""):
    """Admins: the imported reels (or one category's) as a reel pack."""
    import reelpacks
    if request.state.user["role"] != "admin":
        return Response(status_code=403)
    name = "reels-" + (re.sub(r"[^a-z0-9]+", "-", category.lower()).strip("-") + "-" if category else "") + date.today().isoformat()
    return Response(reelpacks.export_pack(category), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})


@app.post("/reels/{reel_id}/delete")
def delete_reel(request: Request, reel_id: int):
    me = request.state.user
    with db.connect() as c:
        row = c.execute("SELECT user_id FROM reels WHERE id=?", (reel_id,)).fetchone()
        if not row:
            return _reels_page(request, "That reel link no longer exists.", 400)
        if me["role"] != "admin" and row["user_id"] != me["id"]:
            return _reels_page(request, "Only the person who added this link or an admin can delete it.", 403)
        c.execute("DELETE FROM reels WHERE id=?", (reel_id,))
    return RedirectResponse("/reels?msg=" + quote("Deleted the reel link."), status_code=303)


# ---------- saved message drafts ----------

def _messages_page(request, error=None, status=200, new=None):
    me = request.state.user
    with db.connect() as c:
        rows = c.execute(
            "SELECT d.*, u.username AS author FROM drafts d LEFT JOIN users u ON u.id = d.user_id "
            "ORDER BY d.is_default DESC, d.title COLLATE NOCASE").fetchall()
    drafts = [dict(r, can_edit=me["role"] == "admin" or r["user_id"] == me["id"]) for r in rows]
    return templates.TemplateResponse(request, "messages.html", {
        "drafts": drafts, "me": me, "error": error, "msg": request.query_params.get("msg"), "new": new or {},
        "fields": pipeline.DRAFT_FIELDS, "standard_subject": config.EMAIL_SUBJECT, "sender": pipeline.sender_name(me), "limits": {k: v // (1024 * 1024) for k, v in config.MEDIA_MAX_BYTES.items()}, "standard": config.WHATSAPP_TEMPLATE, "job": _job(request),
    }, status_code=status)


def _draft_subject(subject):
    return " ".join((subject or "").split())[:150]


def _draft_input(title, body):
    title, body = " ".join(title.split())[:60], body.strip()[:1500]
    if not title:
        return title, body, "Give the draft a short name."
    if not body:
        return title, body, "Write the message."
    return title, body, None


MEDIA_TYPES = {"jpg": ("photo", "image/jpeg"), "png": ("photo", "image/png"), "webp": ("photo", "image/webp"),
               "mp4": ("video", "video/mp4")}
MEDIA_NAME_RE = re.compile(r"(?:[a-f0-9]{32}|reel-[a-z0-9][a-z0-9-]{2,79})\.(jpg|png|webp|mp4)")


def _sniff(head):
    """File type from the first bytes; the name and type the browser sends are not trusted."""
    if head[:3] == b"\xff\xd8\xff":
        return "jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V ", b"MSNV", b"dash", b"iso5", b"iso6"):
        return "mp4"
    return None


def _save_media(upload):
    """Store an uploaded photo or video. Returns (name, kind, size, problem); all None when nothing was sent."""
    if upload is None or not getattr(upload, "filename", ""):
        return None, None, None, None
    head = upload.file.read(16)
    if not head:
        return None, None, None, None
    ext = _sniff(head)
    if not ext:
        return None, None, None, "Attach a JPG, PNG or WebP photo, or an MP4 video."
    kind = MEDIA_TYPES[ext][0]
    limit = config.MEDIA_MAX_BYTES[kind]
    config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    used = sum(f.stat().st_size for f in config.MEDIA_DIR.iterdir() if f.is_file())
    name = secrets.token_hex(16) + "." + ext
    path = config.MEDIA_DIR / name
    size = len(head)
    with open(path, "wb") as out:
        out.write(head)
        while chunk := upload.file.read(1024 * 1024):
            size += len(chunk)
            if size > limit or used + size > config.MEDIA_TOTAL_BYTES:
                break
            out.write(chunk)
    if size > limit:
        path.unlink(missing_ok=True)
        return None, None, None, f"That {kind} is too large. The limit is {limit // (1024 * 1024)} MB."
    if used + size > config.MEDIA_TOTAL_BYTES:
        path.unlink(missing_ok=True)
        return None, None, None, "The storage for attachments is full. Remove an attachment from another draft first."
    path.chmod(0o600)
    return name, kind, size, None


def _drop_media(name):
    if name and MEDIA_NAME_RE.fullmatch(name):
        (config.MEDIA_DIR / name).unlink(missing_ok=True)


@app.get("/media/{name}")
def media_file(name: str, download: int = 0):
    if not MEDIA_NAME_RE.fullmatch(name) or not (config.MEDIA_DIR / name).is_file():
        return Response(status_code=404)
    ext = name.rsplit(".", 1)[1]
    headers = {"Content-Disposition": f'attachment; filename="adtwist-{name[:6]}.{ext}"'} if download else None
    return FileResponse(config.MEDIA_DIR / name, media_type=MEDIA_TYPES[ext][1], headers=headers)


def _own_draft(c, request, draft_id):
    me = request.state.user
    row = c.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
    if not row:
        return None, "That draft no longer exists."
    if me["role"] != "admin" and row["user_id"] != me["id"]:
        return None, "Only the person who wrote this draft or an admin can change it."
    return row, None


def _messages_done(message):
    return RedirectResponse("/messages?msg=" + quote(message), status_code=303)


@app.get("/messages")
def messages_page(request: Request):
    return _messages_page(request)


@app.post("/messages")
def add_draft(request: Request, title: str = Form(""), body: str = Form(""), subject: str = Form(""),
              media: UploadFile = File(None)):
    title, body, problem = _draft_input(title, body)
    if problem:
        return _messages_page(request, problem, 400, {"title": title, "body": body})
    with db.connect() as c:
        if c.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] >= 100:
            return _messages_page(request, "There are already 100 drafts. Delete one first.", 400)
    name, kind, size, problem = _save_media(media)
    if problem:
        return _messages_page(request, problem, 400, {"title": title, "body": body})
    with db.connect() as c:
        c.execute("INSERT INTO drafts(title, body, subject, user_id, created_at, updated_at, media_name, media_kind, media_size) "
                  "VALUES(?,?,?,?,?,?,?,?,?)",
                  (title, body, _draft_subject(subject), request.state.user["id"], db.now(), db.now(), name, kind, size))
    return _messages_done(f"Saved the draft: {title}.")


@app.post("/messages/{draft_id}")
def edit_draft(request: Request, draft_id: int, title: str = Form(""), body: str = Form(""), subject: str = Form(""),
               media: UploadFile = File(None), remove_media: str = Form("")):
    title, body, problem = _draft_input(title, body)
    with db.connect() as c:
        row, refused = _own_draft(c, request, draft_id)
    if refused:
        return _messages_page(request, refused, 403 if "Only" in refused else 400)
    if problem:
        return _messages_page(request, problem, 400)
    name, kind, size, problem = _save_media(media)
    if problem:
        return _messages_page(request, problem, 400)
    with db.connect() as c:
        c.execute("UPDATE drafts SET title=?, body=?, subject=?, updated_at=? WHERE id=?",
                  (title, body, _draft_subject(subject), db.now(), draft_id))
        if name or remove_media:
            c.execute("UPDATE drafts SET media_name=?, media_kind=?, media_size=? WHERE id=?", (name, kind, size, draft_id))
    if name or remove_media:
        _drop_media(row["media_name"])
    return _messages_done(f"Saved the draft: {title}.")


@app.post("/messages/{draft_id}/delete")
def delete_draft(request: Request, draft_id: int):
    with db.connect() as c:
        row, refused = _own_draft(c, request, draft_id)
        if refused:
            return _messages_page(request, refused, 403 if "Only" in refused else 400)
        c.execute("DELETE FROM drafts WHERE id=?", (draft_id,))
    _drop_media(row["media_name"])
    return _messages_done(f"Deleted the draft: {row['title']}.")


@app.post("/messages/{draft_id}/default")
def default_draft(request: Request, draft_id: int, on: int = Form(1)):
    if request.state.user["role"] != "admin":
        return _messages_page(request, "Only an admin can choose the draft that opens first.", 403)
    with db.connect() as c:
        row = c.execute("SELECT title FROM drafts WHERE id=?", (draft_id,)).fetchone()
        if not row:
            return _messages_page(request, "That draft no longer exists.", 400)
        c.execute("UPDATE drafts SET is_default=0")
        if on:
            c.execute("UPDATE drafts SET is_default=1 WHERE id=?", (draft_id,))
    return _messages_done(f"{row['title']} now opens first on every lead." if on else "The standard message opens first again.")


def _digits10(phone):
    return re.sub(r"\D", "", phone or "")[-10:]


@app.post("/new-lead")
def create_lead(request: Request, name: str = Form(""), phone: str = Form(""), handle: str = Form(""),
                website: str = Form(""), email: str = Form(""), category: str = Form(""), city: str = Form(""), address: str = Form(""),
                note: str = Form(""), mine: str = Form("")):
    """Add one lead by hand. Only the name is required."""
    me = request.state.user
    one_line = lambda v, n: " ".join(v.split())[:n]
    name, phone, website = one_line(name, 200), one_line(phone, 40), website.strip()[:300]
    category, city, address, note = campaign.canon(category), one_line(city, 80), one_line(address, 300), note.strip()[:2000]
    if not name:
        return _back("Enter the business name.")
    if phone and len(re.sub(r"\D", "", phone)) < 6:
        return _back("That phone number looks too short.")
    clean = None
    if handle.strip():
        clean = pipeline.normalize_handle(handle)
        if not clean:
            return _back("That does not look like an Instagram handle.")
    lead_email = ""
    if email.strip():
        lead_email = pipeline.clean_email(email)
        if not lead_email:
            return _back("That does not look like an email address.")
    if website:
        if "://" not in website:
            website = "https://" + website
        host = urlparse(website).hostname or ""
        if not website.lower().startswith(("http://", "https://")) or "." not in host or " " in website:
            return _back("That does not look like a website address.")

    def existing(lead_id, why):
        return RedirectResponse(f"/leads/{lead_id}?msg={quote(why + ' is already on this lead, so nothing was added.')}",
                                status_code=303)

    with db.connect() as c:
        if clean:
            row = c.execute("SELECT id FROM leads WHERE handle=?", (clean,)).fetchone()
            if row:
                return existing(row["id"], f"@{clean}")
        if len(_digits10(phone)) == 10:
            for row in c.execute("SELECT id, phone, phone_intl FROM leads WHERE COALESCE(phone, '') <> ''"):
                if _digits10(phone) in (_digits10(row["phone"]), _digits10(row["phone_intl"])):
                    return existing(row["id"], f"The number {phone}")
        now = db.now()
        lead_id = c.execute(
            "INSERT INTO leads(name, phone, email, email_checked, website, address, handle, source, category, city, handle_checked, "
            "assigned_to, assigned_at, notes, created_at) VALUES(?,?,?,?,?,?,?,'manual',?,?,?,?,?,?,?)",
            (name, phone, lead_email, 1 if lead_email else 0, website, address, clean, category, city, 1 if clean else 0,
             me["id"] if mine else None, now if mine else None, note[:1000], now),
        ).lastrowid
        _event(c, lead_id, me["id"], "created")
        if mine:
            _event(c, lead_id, me["id"], "took")
        if note:
            c.execute("INSERT INTO lead_notes(lead_id, user_id, kind, body, at) VALUES(?,?,?,?,?)",
                      (lead_id, me["id"], "action", note, now))
            _event(c, lead_id, me["id"], "note", f"(our action) {note}")
    jobs.score_leads([lead_id])
    if clean:
        jobs.enqueue("Fetch Instagram profile", jobs.fetch_profiles, [lead_id])
    elif website:
        jobs.enqueue("Look for an Instagram handle", jobs.discover_handles, [lead_id])
    if website and not lead_email:
        jobs.enqueue("Look for an email address", jobs.discover_emails, [lead_id])
    return RedirectResponse(f"/leads/{lead_id}", status_code=303)


@app.post("/handles")
def add_handles(text: str = Form(""), category: str = Form(""), city: str = Form("")):
    """One lead per line: handle, optional name, optional phone (comma separated)."""
    category = campaign.canon(category)
    added, attached, skipped, ids = 0, 0, [], []
    with db.connect() as c:
        for line in text.splitlines()[:500]:
            if not line.strip():
                continue
            parts = [p.strip() for p in line.split(",")]
            handle = pipeline.normalize_handle(parts[0])
            if not handle:
                skipped.append(parts[0][:40])
                continue
            if c.execute("SELECT 1 FROM leads WHERE handle=?", (handle,)).fetchone():
                attached += 1
                continue
            name = parts[1] if len(parts) > 1 and parts[1] else handle
            phone = parts[2] if len(parts) > 2 else ""
            cur = c.execute(
                "INSERT INTO leads(name, phone, handle, source, category, city, handle_checked, created_at) "
                "VALUES(?,?,?,'manual',?,?,1,?)",
                (name[:200], phone[:40], handle, category.strip()[:80], city.strip()[:80], db.now()),
            )
            ids.append(cur.lastrowid)
            added += 1
    if ids:
        jobs.score_leads(ids)
        jobs.enqueue(f"Fetch {len(ids)} Instagram profiles", jobs.fetch_profiles, ids)
    message = f"Added {added} leads."
    if attached:
        message += f" {attached} were already in the list."
    if skipped:
        message += " Could not read: " + ", ".join(skipped[:5]) + "."
    return _back(message)


@app.post("/refresh")
def refresh():
    jobs.enqueue("Find handles and refresh profiles" if config.INSTAGRAM_ENABLED else "Find missing handles", lambda: (jobs.discover_handles(), jobs.discover_emails(), jobs.fetch_profiles()))
    return _back("Refresh started.")


@app.post("/rescore")
def rescore():
    return _back(f"Re-scored {jobs.score_leads()} leads with the current thresholds.")


@app.get("/api/job")
def job_status(request: Request):
    return _job(request)


CSV_COLUMNS = [
    "rank", "score", "name", "handle", "instagram_url", "followers", "days_since_post", "engagement_pct",
    "reels_in_recent", "recent_posts", "phone", "email", "website", "rating", "reviews", "address", "notes", "status", "assigned_to",
]


def _csv_safe(value):
    """Stop spreadsheet apps from running a cell as a formula."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t"):
        return "'" + value
    return value


@app.get("/export.csv")
def export_csv(request: Request):
    rows, _ = query_leads(dict(request.query_params), me=request.state.user)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for r in rows:
        r["instagram_url"] = f"https://www.instagram.com/{r['handle']}/" if r["handle"] else ""
        r["assigned_to"] = r["owner"] or ""
        r["notes"] = "; ".join(x for x in (r["reasons"], r["notes"]) if x)
        writer.writerow([_csv_safe("" if r.get(k) is None else r.get(k)) for k in CSV_COLUMNS])
    return Response(
        out.getvalue(), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="leads-{date.today()}.csv"'},
    )


def google_cost():
    """Month-to-date Google Places usage and an estimated bill, from this app's own call counter."""
    month = date.today().strftime("%Y-%m")
    free, price = config.GOOGLE_FREE_CALLS_PER_MONTH, config.GOOGLE_PRICE_PER_1000_USD
    with db.connect() as c:
        calls = c.execute(
            "SELECT COALESCE(SUM(calls), 0) FROM api_usage WHERE service='places' AND day LIKE ?",
            (month + "%",)).fetchone()[0]
        by_user = c.execute(
            "SELECT COALESCE(u.username, 'unknown') AS username, SUM(x.calls) AS calls FROM user_usage x "
            "LEFT JOIN users u ON u.id = x.user_id WHERE x.service='places' AND x.day LIKE ? "
            "GROUP BY x.user_id ORDER BY calls DESC", (month + "%",)).fetchall()
    billable = max(0, calls - free)
    return {
        "month": date.today().strftime("%B %Y"), "calls": calls, "free": free, "price": price,
        "free_left": max(0, free - calls), "billable": billable, "cost": billable * price / 1000,
        "per_call": price / 1000, "pct": min(100, round(calls * 100 / free)) if free else 100,
        "searches_left": max(0, free - calls) // 3, "by_user": by_user,
    }


@app.get("/activity")
def activity(request: Request):
    """Admins see the whole team; members see only their own searches and their own actions."""
    me = request.state.user
    admin = me["role"] == "admin"
    own, args = ("", ()) if admin else ("WHERE {}.user_id = ?", (me["id"],))
    since = (date.today() - timedelta(days=13)).isoformat()
    usage, totals = [], []
    with db.connect() as c:
        if admin:
            usage = c.execute("SELECT * FROM api_usage WHERE day >= ? ORDER BY day DESC, service", (since,)).fetchall()
            totals = c.execute("SELECT service, SUM(calls) AS calls FROM api_usage GROUP BY service").fetchall()
        searches = c.execute(
            "SELECT s.*, u.username FROM searches s LEFT JOIN users u ON u.id = s.user_id "
            f"{own.format('s')} ORDER BY s.ran_at DESC LIMIT 100", args).fetchall()
        events = c.execute(
            "SELECT e.at, e.action, e.detail, u.username, l.name AS lead FROM lead_events e "
            "LEFT JOIN users u ON u.id = e.user_id JOIN leads l ON l.id = e.lead_id "
            f"{own.format('e')} ORDER BY e.id DESC LIMIT 60", args).fetchall()
    today = {s: db.calls_today(s) for s in config.DAILY_CAPS}
    return templates.TemplateResponse(request, "activity.html", {
        "usage": usage, "totals": totals, "events": events, "searches": searches, "today": today, "caps": config.DAILY_CAPS,
        "job": _job(request), "warnings": _warnings() if admin else [], "scoring": config.SCORING, "admin": admin,
        "cost": google_cost() if admin else None,
        "ig_use": {"on": config.INSTAGRAM_VIEW, "today": db.calls_today("instagram"), **pipeline.IG_USAGE} if admin else None,
        "ig": config.INSTAGRAM_ENABLED, "g": config.GOOGLE_SCORING,
        "cache": (config.PLACES_CACHE_DAYS, config.PROFILE_CACHE_DAYS),
    })


# ---------- campaign sends (campaign.py) ----------

def _campaign_page(request, error=None, results=None, status=200):
    me = request.state.user
    rows = campaign.reels()
    for r in rows:
        r["leads"] = campaign.candidates(r["slug"], me)
    sent = campaign.history(me=me)
    used = campaign.code_status() if sent else {}
    for x in sent:
        x["code_status"] = used.get(x["code"] or "", "")
    first = next((r for r in rows if r["leads"]), None)

    def ist(stamp):
        try:
            return datetime.fromisoformat(stamp).astimezone(campaign.IST).strftime("%-d %b, %H:%M")
        except (TypeError, ValueError):
            return ""
    for x in sent:
        x["when"] = ist(x["at"])
    return templates.TemplateResponse(request, "campaign.html", {"fetched": ist(campaign.state()["fetched_at"]),
        "reels": rows, "sent": sent, "state": campaign.state(), "portal_on": campaign.portal_on(),
        "sending_on": campaign.sending_on(), "max_list": campaign.MAX_LIST, "today": campaign.sent_today(),
        "daily": config.CAMPAIGN_DAILY_SENDS, "percent": config.CAMPAIGN_PERCENT, "days": config.CAMPAIGN_DAYS,
        "offer": msgtemplates.offer(campaign.default_body()),
        "preview": campaign.preview(first, first["leads"][0], me) if first else "", "per_user": config.CAMPAIGN_DAILY_PER_USER,
        "mine_today": campaign.sent_today(me["id"]),
        "me": me, "error": error, "results": results, "msg": request.query_params.get("msg"), "job": _job(request),
    }, status_code=status)


@app.get("/campaign")
def campaign_page(request: Request):
    return _campaign_page(request)


@app.post("/campaign/refresh")
def campaign_refresh(request: Request):
    problem = campaign.sync()
    return RedirectResponse("/campaign?msg=" + quote(problem or "The list is up to date."), status_code=303)


def _campaign_note(c, lead, slug, code, until):
    me_id = lead.get("_by")
    note = f"Campaign: opened WhatsApp with reel {slug} and code {code[:8]}… (till {until})"
    c.execute("INSERT INTO lead_notes(lead_id, user_id, kind, body, at) VALUES(?,?,?,?,?)",
              (lead["id"], me_id, "action", note, db.now()))
    c.execute("UPDATE leads SET notes=? WHERE id=?", (note[:1000], lead["id"]))
    _event(c, lead["id"], me_id, "note", f"(our action) {note}")
    if lead["status"] == "new":
        c.execute("UPDATE leads SET status='contacted' WHERE id=?", (lead["id"],))
        _event(c, lead["id"], me_id, "status", "new → contacted")


@app.post("/campaign/open")
def campaign_open(request: Request, slug: str = Form(""), lead: int = Form(0)):
    """One lead's message, ready for WhatsApp Web: {"number", "text"}. The page opens the chat; the person presses Send."""
    me = request.state.user
    try:
        out = campaign.open_chat(slug, lead, me)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except Exception as e:  # noqa: BLE001  (adtwist being down: say so)
        return JSONResponse({"error": f"Couldn't reach adtwist: {e}"}, status_code=502)
    if not out["again"]:
        with db.connect() as c:
            _campaign_note(c, dict(out["lead"], _by=me["id"]), slug, out["code"], out["until"])
    return {"number": out["number"], "text": out["text"], "again": out["again"]}


# ---------- message templates (admins write, everyone uses; msgtemplates.py) ----------

def _templates_page(request, error=None, form=None, status=200):
    return templates.TemplateResponse(request, "templates.html", {
        "rows": msgtemplates.listing(), "kinds": msgtemplates.KINDS, "fields": msgtemplates.FIELDS, "form": form or {},
        "me": request.state.user, "error": error, "msg": request.query_params.get("msg"), "job": _job(request),
    }, status_code=status)


@app.get("/templates")
def templates_page(request: Request):
    edit = request.query_params.get("edit")
    form = msgtemplates.get(edit) if edit and edit.isdigit() else None
    return _templates_page(request, form=form)


@app.post("/templates")
def templates_save(request: Request, tid: str = Form(""), kind: str = Form(""), title: str = Form(""), body: str = Form("")):
    try:
        msgtemplates.save(int(tid) if tid.isdigit() else None, kind, title, body, request.state.user["id"])
    except ValueError as e:
        return _templates_page(request, error=str(e), form={"id": tid, "kind": kind, "title": title, "body": body}, status=400)
    return RedirectResponse("/templates?msg=" + quote("Saved."), status_code=303)


@app.post("/templates/{tid}/delete")
def templates_delete(request: Request, tid: int):
    msgtemplates.retire(tid)
    return RedirectResponse("/templates?msg=" + quote("Removed."), status_code=303)


# ---------- the interns' app (Bearer token from /api/app/login) ----------

APP_DIR = config.MEDIA_DIR.parent / "app"


def _app_err(message, status=400):
    return JSONResponse({"error": message}, status_code=status)


@app.get("/api/app/version")
def app_version():
    """The newest APK's version, so the app can say "an update is ready"."""
    f = APP_DIR / "version.json"
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return {"version": "", "build": 0}


@app.post("/api/app/login")
async def app_login(request: Request):
    try:
        b = await request.json()
    except ValueError:
        return _app_err("Send username and password.")
    username = str(b.get("username") or "").strip().lower()[:40]
    keys = [f"ip:{request.client.host if request.client else '?'}", f"user:{username}"]
    if any(_locked(k) for k in keys):
        return _app_err("Too many wrong attempts. Wait five minutes and try again.", 429)
    user = auth.authenticate(username, str(b.get("password") or ""))
    if not user:
        for k in keys:
            count, first = _fails.get(k, (0, time.time()))
            _fails[k] = (count + 1, first)
        return _app_err("Wrong username or password.", 401)
    for k in keys:
        _fails.pop(k, None)
    if user["must_change"]:
        return _app_err("Choose your own password on lead.adtwist.ai first, then sign in here.", 403)
    return {"token": auth.new_session(user["id"]), "user": {"username": user["username"], "role": user["role"]}}


@app.post("/api/app/logout")
def app_logout(request: Request):
    bearer = request.headers.get("authorization", "")
    auth.end_session(bearer[7:].strip() if bearer.lower().startswith("bearer ") else None)
    return {"ok": True}


@app.get("/api/app/me")
def app_me(request: Request):
    me = request.state.user
    return {"username": me["username"], "name": me.get("full_name") or me["username"], "role": me["role"],
            "campaigns_today": campaign.sent_today(me["id"]), "campaigns_per_day": config.CAMPAIGN_DAILY_PER_USER}


@app.get("/api/app/leads")
def app_leads(request: Request):
    """The businesses assigned to this person."""
    me = request.state.user
    with db.connect() as c:
        rows = c.execute(
            """SELECT l.id, l.name, l.city, l.category, l.status, l.handle, l.phone, l.phone_intl, l.address, l.source,
                      l.rating, l.reviews, p.followers,
                      (SELECT COUNT(*) FROM campaign_sends s WHERE s.lead_id = l.id AND s.status IN ('sent', 'opened')) AS campaigns
               FROM leads l LEFT JOIN profiles p ON p.lead_id = l.id
               WHERE l.assigned_to = ? AND l.status <> 'skip' ORDER BY l.assigned_at DESC, l.name COLLATE NOCASE""",
            (me["id"],)).fetchall()
    return {"leads": [{"id": r["id"], "name": r["name"], "city": r["city"] or "", "category": r["category"] or "",
                       "status": r["status"], "instagram": bool(r["handle"]) and config.INSTAGRAM_VIEW, "handle": r["handle"] or "",
                       "rating": r["rating"], "reviews": r["reviews"], "followers": r["followers"], "campaigns": r["campaigns"],
                       "whatsapp": bool(pipeline.whatsapp_number(r["phone_intl"], r["phone"], r["address"], r["source"] == "manual"))}
                      for r in rows]}


@app.get("/api/app/templates")
def app_templates(request: Request, kind: str = "message"):
    if kind not in msgtemplates.KINDS:
        return _app_err("kind: message or campaign")
    return {"templates": [{"id": t["id"], "title": t["title"], "body": t["body"], "offer": msgtemplates.offer(t["body"])}
                          for t in msgtemplates.listing(kind)]}


@app.get("/api/app/leads/{lead_id}/videos")
def app_videos(request: Request, lead_id: int):
    try:
        campaign.lead_for(lead_id, request.state.user)
    except ValueError as e:
        return _app_err(str(e), 403)
    return {"videos": [{"slug": v["slug"], "title": v["title"], "business": v["business"], "category": v["category"],
                        "lang": v["lang"], "seconds": v["seconds"], "poster": v["poster"], "player": v["player"],
                        "video": v["video"], "line": v["line"], "own": v["own"], "had": v["had"]}
                       for v in campaign.videos_for(lead_id)]}


def _app_note(lead, me_id, note):
    with db.connect() as c:
        c.execute("INSERT INTO lead_notes(lead_id, user_id, kind, body, at) VALUES(?,?,?,?,?)",
                  (lead["id"], me_id, "action", note, db.now()))
        c.execute("UPDATE leads SET notes=? WHERE id=?", (note[:1000], lead["id"]))
        _event(c, lead["id"], me_id, "note", f"(our action) {note}")
        if lead["status"] == "new":
            c.execute("UPDATE leads SET status='contacted' WHERE id=?", (lead["id"],))
            _event(c, lead["id"], me_id, "status", "new → contacted")


@app.post("/api/app/leads/{lead_id}/message")
async def app_message(request: Request, lead_id: int):
    """{"template"}: the filled message and the number; WhatsApp Business opens on the phone, the person presses Send."""
    me = request.state.user
    try:
        b = await request.json()
        lead = campaign.lead_for(lead_id, me)
        t = msgtemplates.get(int(b.get("template") or 0), "message")
    except ValueError as e:
        return _app_err(str(e))
    except (TypeError, AttributeError):
        return _app_err("Pick a message.")
    if not t:
        return _app_err("That message isn't there any more. Pick another.")
    text = msgtemplates.fill(t["body"], lead, me)
    _app_note(lead, me["id"], f"WhatsApp (app, {t['title']}): {text}")
    return {"number": lead["number"], "text": text}


@app.post("/api/app/leads/{lead_id}/campaign")
async def app_campaign(request: Request, lead_id: int):
    """{"template", "video" (slug), "percent"}: the campaign message with the business's own code, the video's address and
    the number; the phone attaches the video and the person presses Send in WhatsApp Business."""
    me = request.state.user
    try:
        b = await request.json()
        t = msgtemplates.get(int(b.get("template") or 0), "campaign")
        if not t:
            return _app_err("That campaign message isn't there any more. Pick another.")
        out = campaign.prepare(str(b.get("video") or ""), lead_id, me, int(b.get("percent") or 0), t["body"])
    except ValueError as e:
        return _app_err(str(e))
    except (TypeError, AttributeError):
        return _app_err("Pick a message, a video and a discount.")
    except Exception as e:  # noqa: BLE001  (adtwist being down: say so)
        return _app_err(f"Couldn't reach adtwist: {e}", 502)
    if not out["again"]:
        _app_note(out["lead"], me["id"], f"Campaign (app): reel {b.get('video')} at {out['percent']}% with code "
                                         f"{out['code'][:8]}… (till {out['until']})" if out["code"] else
                  f"Campaign (app): reel {b.get('video')}, no discount ({t['title']})")
    return {"number": out["number"], "text": out["text"], "video": out["video"], "percent": out["percent"], "again": out["again"]}


@app.get("/api/app/leads/{lead_id}/instagram")
def app_instagram(request: Request, lead_id: int, refresh: int = 0):
    me = request.state.user
    with db.connect() as c:
        lead = c.execute("SELECT assigned_to FROM leads WHERE id=?", (lead_id,)).fetchone()
    if not lead or (me["role"] != "admin" and lead["assigned_to"] != me["id"]):
        return _app_err("This business isn't assigned to you.", 403)
    got = _ig_data(request, lead_id, refresh)
    if got is None:
        return _app_err("No Instagram account for this business.", 404)
    handle, p, unavailable, note, fetched_at, _ = got
    return {"handle": handle, "profile": p, "unavailable": unavailable, "note": note, "fetched_at": fetched_at}


@app.get("/app")
def app_download_page(request: Request):
    return templates.TemplateResponse(request, "app.html", {"me": request.state.user, "v": app_version(), "job": _job(request)})


@app.get("/app/adtwist-leads.apk")
def app_apk(request: Request):
    f = APP_DIR / "adtwist-leads.apk"
    if not f.is_file():
        return Response("The app isn't uploaded yet.", status_code=404)
    return FileResponse(f, media_type="application/vnd.android.package-archive", filename="adtwist-leads.apk")
