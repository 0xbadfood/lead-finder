import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["LEADFINDER_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["GOOGLE_PLACES_API_KEY"] = ""
os.environ["IG_USER_ID"] = ""
os.environ["IG_ACCESS_TOKEN"] = ""
os.environ["LEADFINDER_META_JSON"] = ""
os.environ["LEADFINDER_NO_TIMERS"] = "1"                       # no nightly campaign fetch in tests
os.environ["PORTAL_CAMPAIGN_KEY"] = ""
os.environ["WA_TOKEN"] = ""
for _key in ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN"):   # never the real mailbox in tests
    os.environ[_key] = ""

import pipeline  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as webapp  # noqa: E402

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


def test_extract_handle():
    assert pipeline.extract_handle("https://www.instagram.com/Glow.Wick/") == "glow.wick"
    assert pipeline.extract_handle('<a href="https://instagram.com/p/abc"></a> instagram.com/shop_one.') == "shop_one"
    assert pipeline.extract_handle("https://instagram.com/whatsapp") is None
    assert pipeline.extract_handle("no links here") is None


def test_normalize_handle():
    assert pipeline.normalize_handle(" @My_Shop ") == "my_shop"
    assert pipeline.normalize_handle("https://instagram.com/my.shop?hl=en") == "my.shop"
    assert pipeline.normalize_handle("not a handle!") is None
    assert pipeline.normalize_handle("reels") is None


def test_find_handle_follows_link_page_one_hop():
    pages = {
        "https://shop.example": '<a href="https://linktr.ee/shop">links</a>',
        "https://linktr.ee/shop": '<a href="https://instagram.com/the_shop">ig</a>',
    }
    assert pipeline.find_handle("https://shop.example", fetch=pages.get) == ("the_shop", 2)
    assert pipeline.find_handle("https://instagram.com/direct_one", fetch=pages.get) == ("direct_one", 0)
    assert pipeline.find_handle("https://none.example", fetch=lambda u: "") == (None, 1)


def test_fetch_page_refuses_private_addresses():
    assert pipeline.fetch_page("http://127.0.0.1:13001/") == ""
    assert pipeline.fetch_page("file:///etc/passwd") == ""


def test_is_trade():
    assert pipeline.is_trade("Shree Candle Manufacturers")
    assert not pipeline.is_trade("Glow Wick Candles")


def _bd(followers=2000, likes=40, reels=1, day=5):
    posts = [
        {"timestamp": f"2026-12-{day:02d}T10:00:00+0000", "like_count": likes, "comments_count": 0,
         "media_type": "VIDEO" if i < reels else "IMAGE",
         "media_product_type": "REELS" if i < reels else "FEED"}
        for i in range(12)
    ]
    return {"followers_count": followers, "media_count": 80, "media": {"data": posts}}


def test_summarize_profile():
    s = pipeline.summarize_profile(_bd(), NOW)
    assert s["followers"] == 2000 and s["days_since_post"] == 4
    assert s["engagement_pct"] == 2.0 and s["reels_in_recent"] == 1 and s["recent_posts"] == 12


def test_summarize_hidden_likes_and_video_fallback():
    bd = {"followers_count": 1000, "media": {"data": [
        {"timestamp": "2026-12-01T10:00:00+0000", "comments_count": 3, "media_type": "VIDEO"}]}}
    s = pipeline.summarize_profile(bd, NOW)
    assert s["engagement_pct"] is None and s["reels_in_recent"] == 1


def test_score_perfect_lead():
    assert pipeline.score_lead(pipeline.summarize_profile(_bd(), NOW), "98765", "h") == (100, [])


def test_score_partial():
    profile = pipeline.summarize_profile(_bd(followers=50000, likes=100, reels=5), NOW)
    score, notes = pipeline.score_lead(profile, "", "h")
    assert score == 25  # only freshness
    assert any("bought followers" in n for n in notes) and "no phone" in notes
    high = pipeline.summarize_profile(_bd(followers=1000, likes=100), NOW)
    assert pipeline.score_lead(high, "1", "h")[0] == 90  # engagement above 5% earns 10


def test_score_without_profile():
    assert pipeline.score_lead(None, "1", None) == (10, ["add handle by hand"])
    assert pipeline.score_lead({"error": "not a business account or not found"}, "1", "h")[0] == 10


def _trades(*names):
    """The lead categories adtwist defines (normally fetched with the campaign reels)."""
    import json, campaign
    with webapp.db.connect() as c:
        campaign._state(c, "categories", json.dumps(list(names)))


def _client():
    return TestClient(webapp.app, follow_redirects=False)


def _login(client, username, password):
    webapp._fails.clear()
    return client.post("/login", data={"username": username, "password": password})


def _temp_password(html):
    import re
    return re.search(r"Temporary password <code>([^<]+)</code>", html).group(1)


def _admin():
    """Signed-in admin client; handles the forced first password change."""
    client = _client()
    if webapp.auth.INITIAL_PASSWORD_FILE.exists():
        first = webapp.auth.INITIAL_PASSWORD_FILE.read_text().split("password: ")[1].split()[0]
        assert _login(client, "admin", first).headers["location"] == "/account"
        assert client.get("/").headers["location"] == "/account"      # nothing else until changed
        assert client.post("/handles", data={"text": "x"}).status_code == 403
        r = client.post("/account", data={"current": first, "new": "admin-pass-1", "again": "admin-pass-1"})
        assert r.status_code == 303 and not webapp.auth.INITIAL_PASSWORD_FILE.exists()
    else:
        assert _login(client, "admin", "admin-pass-1").headers["location"] == "/"
    return client


def _member(admin, name):
    """Create a member and return a signed-in client for them."""
    password = _temp_password(admin.post("/users/add", data={"username": name, "role": "member"}).text)
    client = _client()
    assert _login(client, name, password).headers["location"] == "/account"
    client.post("/account", data={"current": password, "new": name + "-pass-1", "again": name + "-pass-1"})
    return client


def test_login_guards_everything():
    client = _client()
    assert client.get("/").headers["location"] == "/login"
    assert client.get("/export.csv").status_code == 303
    assert client.get("/users").status_code == 303
    assert client.get("/api/job").status_code == 401
    assert client.post("/handles", data={"text": "x"}).status_code == 401
    assert _login(client, "admin", "wrong").status_code == 401
    assert _login(client, "nobody", "wrong").status_code == 401
    client.cookies.set("lf_session", "forged")
    assert client.get("/").status_code == 303


def test_login_locks_after_repeated_failures():
    _admin()
    client = _client()
    webapp._fails.clear()
    for _ in range(5):
        assert client.post("/login", data={"username": "admin", "password": "nope"}).status_code == 401
    assert client.post("/login", data={"username": "admin", "password": "admin-pass-1"}).status_code == 429
    webapp._fails.clear()


def test_users_assignment_and_password_reset():
    admin = _admin()
    asha, ravi = _member(admin, "asha"), _member(admin, "ravi")

    # members cannot reach user management
    assert asha.get("/users").status_code == 303
    assert asha.post("/users/add", data={"username": "sneaky"}).status_code == 403

    r = admin.post("/handles", data={"text": "@shop_a, Shop A, 99999\nbad handle!\nshop_a\nshop_b", "city": "Indore"})
    assert r.status_code == 303
    assert "@shop_a" in admin.get("/").text

    # a lead has to be taken before it can be worked, and only one person can take it
    assert asha.post("/leads/1", data={"status": "contacted"}).status_code == 403
    assert asha.post("/leads/1/assign", data={"to": "me"}).json() == {"ok": True}
    assert ravi.post("/leads/1/assign", data={"to": "me"}).status_code == 409
    assert ravi.post("/leads/1", data={"notes": "mine now"}).status_code == 403
    assert ravi.post("/leads/1/assign", data={"to": ""}).status_code == 403
    assert asha.post("/leads/1", data={"status": "contacted", "notes": "called"}).json() == {"ok": True}
    assert asha.post("/leads/1", data={"status": "bogus"}).status_code == 400
    assert asha.post("/leads/2/assign", data={"to": "3"}).status_code == 403  # only admins assign to others

    assert asha.get("/?assigned=me").text.count("<tr data-id") == 1
    assert ravi.get("/?assigned=me").text.count("<tr data-id") == 0
    assert ravi.get("/?assigned=none").text.count("<tr data-id") == 1

    # admin can reassign anything
    assert admin.post("/leads/1/assign", data={"to": "3"}).json() == {"ok": True}
    assert ravi.post("/leads/1", data={"notes": "now mine"}).json() == {"ok": True}
    csv_text = admin.get("/export.csv").text
    assert csv_text.splitlines()[0].endswith("status,assigned_to") and "contacted,ravi" in csv_text
    activity = admin.get("/activity").text
    assert "new → contacted" in activity and "to ravi" in activity

    # release by owner, and bulk release by admin
    assert ravi.post("/leads/1/assign", data={"to": ""}).json() == {"ok": True}
    asha.post("/leads/2/assign", data={"to": "me"})
    admin.post("/users/2/release")
    assert asha.get("/?assigned=me").text.count("<tr data-id") == 0

    # admin resets a password: old sessions and old password stop working
    new = _temp_password(admin.post("/users/2/reset").text)
    assert asha.get("/").headers["location"] == "/login"
    assert _login(_client(), "asha", "asha-pass-1").status_code == 401
    fresh = _client()
    assert _login(fresh, "asha", new).headers["location"] == "/account"

    # deactivation signs the user out and blocks sign-in; the last admin is protected
    admin.post("/users/3/active", data={"active": "0"})
    assert ravi.get("/").headers["location"] == "/login"
    assert _login(_client(), "ravi", "ravi-pass-1").status_code == 401
    assert admin.post("/users/1/active", data={"active": "0"}).status_code == 400
    assert admin.post("/users/1/role", data={"role": "member"}).status_code == 400
    assert admin.post("/users/1/reset").status_code == 400

    # weak or mismatched passwords are refused
    assert admin.post("/account", data={"current": "admin-pass-1", "new": "short", "again": "short"}).status_code == 400
    assert admin.post("/account", data={"current": "wrong", "new": "long-enough-1", "again": "long-enough-1"}).status_code == 400


def test_score_google_only():
    assert pipeline.score_google("98765", "shop", 4.6, 120) == (100, [])
    score, notes = pipeline.score_google("", None, 3.2, 4000)
    assert score == 0 and len(notes) == 4
    assert pipeline.score_google("1", None, None, None)[0] == 30


def test_site_info():
    assert webapp.site_info("https://www.glowwick.in/shop") == ("own", "glowwick.in")
    assert webapp.site_info("https://www.instagram.com/glow.wick/") == ("social", "instagram.com")
    assert webapp.site_info("http://m.facebook.com/x") == ("social", "m.facebook.com")
    assert webapp.site_info("") == ("none", "") and webapp.site_info(None) == ("none", "")
    assert webapp.site_info("https://notinstagram.com.example.org") == ("own", "notinstagram.com.example.org")


def test_search_access_and_daily_limit(monkeypatch):
    import jobs
    admin = _admin()
    monkeypatch.setattr(webapp.config, "GOOGLE_PLACES_API_KEY", "test-key")
    queued = []
    monkeypatch.setattr(jobs, "enqueue", lambda label, fn, *args: queued.append(args))
    meena = _member(admin, "meena")
    uid = webapp.auth.authenticate("meena", "meena-pass-1")["id"]

    _trades("Tiffin service", "Candle business")
    # no access by default
    assert "do not have search access" in meena.get("/").text
    meena.post("/search", data={"category": "tiffin", "city": "Indore"})
    assert queued == []
    assert meena.post(f"/users/{uid}/search", data={"can_search": "1", "google_limit": "50"}).status_code == 403

    # admin grants 4 calls a day
    assert admin.post(f"/users/{uid}/search", data={"can_search": "1", "google_limit": "0"}).status_code == 400
    assert admin.post(f"/users/{uid}/search", data={"can_search": "1", "google_limit": "4"}).status_code == 303
    assert "4 of your 4 Google calls left today" in meena.get("/").text
    assert "not on the list" not in meena.post("/search", data={"category": "Tiffin", "city": "Indore"}).headers["location"]
    assert queued == []                                                       # not one of adtwist's categories
    meena.post("/search", data={"category": "tiffin service", "city": "Indore", "words": "tiffin centre"})
    assert queued == [("Tiffin service", "Indore", uid, 4, "tiffin centre")]   # the defined name; Google gets the words
    queued.clear()
    meena.post("/search", data={"category": "Tiffin service", "city": "Indore"})
    assert queued == [("Tiffin service", "Indore", uid, 4, "Tiffin service")]
    queued.clear()

    # the job stops paging at the user's limit: 3 calls already used, so only 1 more
    webapp.db.bump("places", 3, user_id=uid)
    calls = []
    monkeypatch.setattr(jobs.pipeline, "places_search", lambda q, t=None: (calls.append(q) or [], "next-page"))
    monkeypatch.setattr(jobs.time, "sleep", lambda s: None)
    jobs.run_search("tiffin", "Indore", uid, 4)
    assert len(calls) == 1 and webapp.db.user_calls_today(uid) == 4

    # used up: refused before anything is queued
    queued.clear()
    assert "0 of your 4 Google calls left today" in meena.get("/").text
    meena.post("/search", data={"category": "bakery", "city": "Indore"})
    assert queued == []

    # admin has no personal limit; turning access off blocks the member again
    admin.post("/search", data={"category": "Candle business", "words": "bakery", "city": "Pune"})
    assert queued and queued[0][3] is None
    admin.post(f"/users/{uid}/search", data={"google_limit": "4"})
    assert "do not have search access" in meena.get("/").text


def test_admin_sees_temporary_passwords_until_changed():
    admin = _admin()
    password = _temp_password(admin.post("/users/add", data={"username": "kiran", "role": "member"}).text)
    assert f"<code>{password}</code>" in admin.get("/users").text      # still visible on a later visit
    kiran = _client()
    _login(kiran, "kiran", password)
    assert kiran.get("/users").status_code == 303                      # members never see the page
    kiran.post("/account", data={"current": password, "new": "kiran-pass-1", "again": "kiran-pass-1"})
    page = admin.get("/users").text
    assert password not in page and "kiran-pass-1" not in page
    with webapp.db.connect() as c:
        assert c.execute("SELECT temp_password FROM users WHERE username='kiran'").fetchone()[0] is None


def test_members_see_only_their_own_searches_and_a_full_profile():
    admin = _admin()
    a, b = _member(admin, "tara"), _member(admin, "veer")
    tara = webapp.auth.authenticate("tara", "tara-pass-1")["id"]
    veer = webapp.auth.authenticate("veer", "veer-pass-1")["id"]
    admin.post(f"/users/{tara}/search", data={"can_search": "1", "google_limit": "10"})
    with webapp.db.connect() as c:
        for cat, uid in (("tara-florists", tara), ("veer-bakeries", veer), ("admin-cafes", 1)):
            c.execute("INSERT INTO searches(category, city, ran_at, result_count, api_calls, user_id) "
                      "VALUES(?,?,?,?,?,?)", (cat, "Pune", webapp.db.now(), 20, 2, uid))
    webapp.db.bump("places", 3, user_id=tara)

    page = a.get("/activity").text
    assert "tara-florists" in page and "veer-bakeries" not in page and "admin-cafes" not in page
    assert "My searches" in page and "API calls today" not in page and "Recent job log" not in page
    page = b.get("/activity").text
    assert "veer-bakeries" in page and "tara-florists" not in page
    page = admin.get("/activity").text
    assert all(x in page for x in ("tara-florists", "veer-bakeries", "admin-cafes", "API calls today"))
    assert a.get("/api/job").json()["log"] == []

    profile = a.get("/account").text
    assert "Daily limit" in profile and "3 of 10 Google calls used today" in profile
    assert "Change password" in profile and "Assigned to me" in profile
    assert "Not allowed" in b.get("/account").text
    assert "No personal daily limit" in admin.get("/account").text
    r = a.post("/account", data={"current": "tara-pass-1", "new": "tara-pass-2", "again": "tara-pass-2"})
    assert r.status_code == 200 and "Password changed" in r.text


def test_lead_page_and_chat_notes():
    admin = _admin()
    priya, other = _member(admin, "priya"), _member(admin, "omkar")
    admin.post("/handles", data={"text": "notes_shop, Notes Shop, 91234"})
    with webapp.db.connect() as c:
        lead = c.execute("SELECT id FROM leads WHERE handle='notes_shop'").fetchone()[0]
    url = f"/leads/{lead}"

    page = priya.get(url).text
    assert "Notes Shop" in page and "91234" in page and "Take this lead" in page and "No notes yet" in page
    assert f'href="{url}"' in priya.get("/").text                       # the list links to it

    # cannot write before taking the lead
    r = priya.post(url + "/notes", data={"kind": "action", "body": "called"})
    assert "error=" in r.headers["location"]
    priya.post(url + "/assign", data={"to": "me"})
    assert priya.post(url + "/notes", data={"kind": "nonsense", "body": "x"}).headers["location"].count("error=")
    assert priya.post(url + "/notes", data={"kind": "action", "body": "  "}).headers["location"].count("error=")
    priya.post(url + "/notes", data={"kind": "action", "body": "Called, sent sample reel"})
    priya.post(url + "/notes", data={"kind": "customer", "body": "Wants a price <b>list</b>\nby Friday"})
    assert "error=" in other.post(url + "/notes", data={"kind": "action", "body": "not mine"}).headers["location"]

    page = other.get(url).text                                           # others can read, not write
    assert page.index("Called, sent sample reel") < page.index("Wants a price")
    assert 'class="msg ours"' in page and 'class="msg cust"' in page
    assert "&lt;b&gt;list&lt;/b&gt;" in page and "<b>list</b>" not in page
    assert "priya took this lead" in page and 'class="composer"' not in page
    assert 'class="composer"' in priya.get(url).text

    listing = admin.get("/").text                                        # latest note previews in the list
    assert "Wants a price" in listing
    assert admin.get("/leads/999999").status_code == 303


def test_google_cost_estimate_is_admin_only(monkeypatch):
    admin = _admin()
    member = _member(admin, "costly")
    monkeypatch.setattr(webapp.config, "GOOGLE_FREE_CALLS_PER_MONTH", 10)
    monkeypatch.setattr(webapp.config, "GOOGLE_PRICE_PER_1000_USD", 35.0)
    before = webapp.google_cost()["calls"]
    webapp.db.bump("places", 10 - before + 4, user_id=1)       # 4 calls past the free allowance
    cost = webapp.google_cost()
    assert cost["calls"] == 14 and cost["free_left"] == 0 and cost["billable"] == 4
    assert abs(cost["cost"] - 0.14) < 1e-9
    page = admin.get("/activity").text
    assert "Google cost" in page and "$0.14" in page
    assert "Google cost" not in member.get("/activity").text


def test_instagram_profile_panel(monkeypatch):
    admin = _admin()
    with webapp.db.connect() as c:
        c.execute("INSERT INTO leads(name, handle, source, created_at) VALUES('Glow Shop', 'glow_shop', 'manual', ?)", (webapp.db.now(),))
        lead_id = c.execute("SELECT id FROM leads WHERE handle='glow_shop'").fetchone()["id"]
    url = f"/leads/{lead_id}/instagram"
    # Not configured: no panel and no lookup
    assert 'id="ig"' not in admin.get(f"/leads/{lead_id}").text
    assert admin.get(url).status_code == 204

    monkeypatch.setattr(webapp.config, "INSTAGRAM_VIEW", True)
    calls = []
    answer = {
        "username": "glow_shop", "name": "Glow <b>Shop</b>", "biography": "Hand poured\nin Pune",
        "website": "javascript:alert(1)", "profile_picture_url": "https://cdn.example/pic.jpg",
        "followers_count": 12500, "follows_count": 10, "media_count": 40,
        "media": {"data": [
            {"media_type": "VIDEO", "media_product_type": "REELS", "thumbnail_url": "https://cdn.example/t.jpg",
             "permalink": "https://www.instagram.com/reel/abc/", "like_count": 7, "comments_count": 1,
             "timestamp": "2026-12-01T10:00:00+0000", "caption": "New reel"},
            {"media_type": "IMAGE", "media_url": "http://insecure.example/x.jpg", "permalink": "https://evil.example/"},
        ]},
    }
    monkeypatch.setattr(webapp.pipeline, "ig_view", lambda h, after=None: (calls.append(h) or answer))
    assert 'id="ig"' in admin.get(f"/leads/{lead_id}").text
    html = admin.get(url).text
    assert calls == ["glow_shop"]
    assert "12.5K" in html and "Hand poured" in html and "Reel" in html and "https://cdn.example/t.jpg" in html
    assert "Glow &lt;b&gt;Shop&lt;/b&gt;" in html                      # text from Instagram is never treated as markup
    assert "javascript:" not in html and "insecure.example" not in html and "evil.example" not in html
    assert "ig-more" not in html                                       # fewer posts than a full page: nothing more to load
    assert admin.get(url + "/more?after=bad{cursor}").status_code == 400
    more = admin.get(url + "/more?after=abc123").json()
    assert more["count"] == 2 and "https://cdn.example/t.jpg" in more["html"] and more["after"] is None
    calls.pop()
    admin.get(url)                                                     # second view comes from the saved copy
    assert calls == ["glow_shop"]
    admin.get(url + "?refresh=1")                                      # a refresh so soon after a lookup is ignored
    assert calls == ["glow_shop"]

    # Admins see Meta's own usage figure once a lookup has reported one
    webapp.pipeline._note_usage({"x-app-usage": '{"call_count":5,"total_cputime":0,"total_time":7}'})
    assert "93%" in admin.get("/activity").text
    webapp.pipeline.IG_USAGE.clear()

    # An account Instagram will not share is remembered too
    def refuse(handle):
        calls.append(handle)
        raise webapp.pipeline.IGNotFound("not a business account or not found")
    monkeypatch.setattr(webapp.pipeline, "ig_view", refuse)
    webapp._ig_refreshed.clear()
    assert "does not share" in admin.get(url + "?refresh=1").text
    assert "does not share" in admin.get(url).text and len(calls) == 2
    assert _client().get(url, follow_redirects=False).status_code in (302, 303, 401)


def test_whatsapp_number():
    n = pipeline.whatsapp_number
    assert n("+91 98765 43210", "098765 43210", "x, India") == "919876543210"   # Google's number wins
    assert n("", "098765 43210", "12 Road, Chennai, Tamil Nadu 600004, India") == "919876543210"
    assert n(None, "(208) 555-0134", "1 Main St, Boise, ID 83702, USA") == "12085550134"
    assert n("", "098765 43210", "Somewhere, Atlantis") == ""                    # unknown country: no guess
    assert n("", "98765 43210", "") == "919876543210"                            # typed by hand: default country
    assert n("", "+44 20 7946 0958", "") == "442079460958"
    assert n("", "", "x, India") == "" and n("", "12", "x, India") == ""


def test_whatsapp_open_logs_note_and_marks_contacted():
    admin = _admin()
    meera, other = _member(admin, "meera"), _member(admin, "tarun")
    admin.post("/handles", data={"text": "wa_shop, Wa <Shop>, 98765 43210\nwa_nophone, No Phone"})
    with webapp.db.connect() as c:
        lead = c.execute("SELECT id FROM leads WHERE handle='wa_shop'").fetchone()[0]
        bare = c.execute("SELECT id FROM leads WHERE handle='wa_nophone'").fetchone()[0]
    url = f"/leads/{lead}"

    assert 'id="wa"' not in meera.get(url).text                           # not theirs yet
    assert meera.post(url + "/whatsapp", data={"body": "hi"}).status_code == 403
    meera.post(url + "/assign", data={"to": "me"})
    page = meera.get(url).text
    assert 'data-number="919876543210"' in page and "This is meera from Adtwist" in page
    assert "Wa &lt;Shop&gt;" in page and "Wa <Shop>" not in page

    assert meera.post(url + "/whatsapp", data={"body": "  "}).status_code == 400
    assert meera.post(url + "/whatsapp", data={"body": "Hello, loved your candles"}).json() == {"ok": True}
    assert other.post(url + "/whatsapp", data={"body": "x"}).status_code == 403
    page = meera.get(url).text
    assert "WhatsApp: Hello, loved your candles" in page and "new → contacted" in page
    with webapp.db.connect() as c:
        assert c.execute("SELECT status FROM leads WHERE id=?", (lead,)).fetchone()[0] == "contacted"
        c.execute("UPDATE leads SET status='replied' WHERE id=?", (lead,))
    meera.post(url + "/whatsapp", data={"body": "Follow up"})              # never moves a status backwards
    with webapp.db.connect() as c:
        assert c.execute("SELECT status FROM leads WHERE id=?", (lead,)).fetchone()[0] == "replied"

    assert "wa-open" not in admin.get(f"/leads/{bare}").text               # no number, no button
    assert admin.post(f"/leads/{bare}/whatsapp", data={"body": "hi"}).status_code == 400
    assert admin.post("/leads/999999/whatsapp", data={"body": "hi"}).status_code == 404


def test_create_lead_by_hand(monkeypatch):
    queued = []
    monkeypatch.setattr(webapp.jobs, "enqueue", lambda *a, **k: queued.append(a[0]))
    admin = _admin()
    kiran = _member(admin, "kiranb")
    assert "Add a lead" in kiran.get("/").text

    assert "name" in kiran.post("/new-lead", data={"name": "  "}).headers["location"]
    assert "handle" in kiran.post("/new-lead", data={"name": "X", "handle": "not a handle!"}).headers["location"]
    assert "website" in kiran.post("/new-lead", data={"name": "X", "website": "javascript:alert(1)"}).headers["location"]
    assert "short" in kiran.post("/new-lead", data={"name": "X", "phone": "12"}).headers["location"]

    r = kiran.post("/new-lead", data={
        "name": "Hand <Made> Co", "phone": "97111 22233", "handle": "@handmade.co", "website": "handmade.example.com",
        "category": "soap", "city": "Pune", "address": "MG Road, Pune", "note": "Met at the flea market", "mine": "1"})
    url = r.headers["location"]
    assert r.status_code == 303 and url.startswith("/leads/")
    page = kiran.get(url).text
    assert "Hand &lt;Made&gt; Co" in page and "<Made>" not in page
    assert "Met at the flea market" in page and "kiranb added this lead by hand" in page
    assert 'href="https://handmade.example.com"' in page and "@handmade.co" in page
    assert 'data-number="919711122233"' in page                        # theirs, with the default country
    with webapp.db.connect() as c:
        row = c.execute("SELECT * FROM leads WHERE handle='handmade.co'").fetchone()
        assert row["source"] == "manual" and row["assigned_to"] is not None and row["city"] == "Pune"
    assert queued == ["Fetch Instagram profile", "Look for an email address"]

    # the same handle or the same number leads back to the existing lead
    again = kiran.post("/new-lead", data={"name": "Copy", "handle": "handmade.co"}).headers["location"]
    assert again.startswith(url + "?msg=")
    again = admin.post("/new-lead", data={"name": "Copy", "phone": "+91 97111-22233"}).headers["location"]
    assert again.startswith(url + "?msg=") and "already on this lead" in admin.get(again).text

    # name only, left unassigned; a website without a handle is checked for one
    r = admin.post("/new-lead", data={"name": "Bare Minimum", "website": "https://bare.example.com/shop"})
    with webapp.db.connect() as c:
        row = c.execute("SELECT * FROM leads WHERE name='Bare Minimum'").fetchone()
    assert row["assigned_to"] is None and row["handle"] is None and row["handle_checked"] == 0
    assert queued[-2:] == ["Look for an Instagram handle", "Look for an email address"]
    assert pipeline.whatsapp_number("", "98765 43210", "MG Road, Pune") == ""          # Google lead: no guessing
    assert pipeline.whatsapp_number("", "98765 43210", "MG Road, Pune", True) == "919876543210"
    assert pipeline.whatsapp_number("", "(208) 555-0134", "Boise, ID, USA", True) == "12085550134"


def test_saved_message_drafts():
    admin = _admin()
    devi, arjun = _member(admin, "devi"), _member(admin, "arjunk")
    assert pipeline.fill_draft("Hi {Business} in {city}, {me} here. {unknown} {}", "Shop", "devi", "Pune") == \
        "Hi Shop in Pune, devi here. {unknown} {}"

    page = devi.get("/messages").text
    assert "No drafts saved yet" in page and "New draft" in page
    assert devi.post("/messages", data={"title": " ", "body": "x"}).status_code == 400
    assert devi.post("/messages", data={"title": "x", "body": "  "}).status_code == 400
    r = devi.post("/messages", data={"title": "Candle <hello>", "body": "Hello {business} of {city}!\nI am {me}. <b>x</b>"})
    assert r.status_code == 303
    with webapp.db.connect() as c:
        draft = c.execute("SELECT id FROM drafts WHERE title='Candle <hello>'").fetchone()[0]
    page = arjun.get("/messages").text                                    # shared, read-only for others
    assert "Candle &lt;hello&gt;" in page and "<b>x</b>" not in page and f'action="/messages/{draft}"' not in page
    assert arjun.post(f"/messages/{draft}", data={"title": "mine", "body": "now"}).status_code == 403
    assert arjun.post(f"/messages/{draft}/delete").status_code == 403
    assert arjun.post(f"/messages/{draft}/default", data={"on": 1}).status_code == 403
    assert f'action="/messages/{draft}"' in devi.get("/messages").text

    admin.post("/handles", data={"text": "draft_shop, Draft Shop, 98765 11111"})
    with webapp.db.connect() as c:
        lead = c.execute("SELECT id FROM leads WHERE handle='draft_shop'").fetchone()[0]
        c.execute("UPDATE leads SET city='Pune' WHERE id=?", (lead,))
    page = admin.get(f"/leads/{lead}").text
    assert 'class="wa-draft"' in page and "Hello Draft Shop of Pune!\nI am admin. &lt;b&gt;x&lt;/b&gt;" in page
    box = page.split('class="wa-text"')[1].split("</textarea>")[0]
    assert "This is admin from Adtwist" in box                             # standard message still opens first

    assert admin.post(f"/messages/{draft}/default", data={"on": 1}).status_code == 303
    box = admin.get(f"/leads/{lead}").text.split('class="wa-text"')[1].split("</textarea>")[0]
    assert "Hello Draft Shop of Pune!" in box and "Opens first" in admin.get("/messages").text

    assert devi.post(f"/messages/{draft}", data={"title": "Renamed", "body": "New text for {business}"}).status_code == 303
    assert "New text for Draft Shop" in admin.get(f"/leads/{lead}").text
    assert admin.post(f"/messages/{draft}/delete").status_code == 303
    assert 'class="wa-draft"' not in admin.get(f"/leads/{lead}").text
    assert admin.post("/messages/999999", data={"title": "a", "body": "b"}).status_code == 400
    assert _client().get("/messages").status_code in (303, 401)


def test_draft_photo_and_video(monkeypatch):
    admin = _admin()
    gita, other = _member(admin, "gitam"), _member(admin, "otherm")
    media = webapp.config.MEDIA_DIR
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 200
    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"0" * 200

    r = gita.post("/messages", data={"title": "Bad file", "body": "x"}, files={"media": ("evil.png", b"<html><script>", "image/png")})
    assert r.status_code == 400 and "JPG, PNG or WebP" in r.text
    monkeypatch.setitem(webapp.config.MEDIA_MAX_BYTES, "photo", 100)
    r = gita.post("/messages", data={"title": "Big", "body": "x"}, files={"media": ("a.png", png, "image/png")})
    assert r.status_code == 400 and "too large" in r.text
    monkeypatch.setitem(webapp.config.MEDIA_MAX_BYTES, "photo", 5 * 1024 * 1024)
    assert not media.exists() or not list(media.iterdir())                 # refused uploads leave nothing behind

    r = gita.post("/messages", data={"title": "With photo", "body": "Look at {business}"},
                  files={"media": ("../../x.html", png, "text/html")})     # name and type from the browser are ignored
    assert r.status_code == 303
    with webapp.db.connect() as c:
        d = c.execute("SELECT * FROM drafts WHERE title='With photo'").fetchone()
    name = d["media_name"]
    assert d["media_kind"] == "photo" and name.endswith(".png") and (media / name).read_bytes() == png
    got = gita.get(f"/media/{name}")
    assert got.content == png and got.headers["content-type"] == "image/png"
    assert "attachment" in gita.get(f"/media/{name}?download=1").headers["content-disposition"]
    assert _client().get(f"/media/{name}").status_code in (303, 401)       # signed-in users only
    assert gita.get("/media/..%2Fleadfinder.db").status_code == 404 and gita.get("/media/" + "a" * 32 + ".png").status_code == 404
    assert f'src="/media/{name}"' in other.get("/messages").text

    admin.post("/handles", data={"text": "media_shop, Media Shop, 98765 22222"})
    with webapp.db.connect() as c:
        lead = c.execute("SELECT id FROM leads WHERE handle='media_shop'").fetchone()[0]
    assert f'data-media="{name}" data-kind="photo"' in admin.get(f"/leads/{lead}").text

    assert other.post(f"/messages/{d['id']}", data={"title": "x", "body": "y", "remove_media": "1"}).status_code == 403
    assert (media / name).exists()
    # saving text alone keeps the photo; a new file replaces it; removing or deleting cleans up
    gita.post(f"/messages/{d['id']}", data={"title": "With photo", "body": "Changed"})
    assert (media / name).exists()
    gita.post(f"/messages/{d['id']}", data={"title": "With video", "body": "Changed"}, files={"media": ("v.mp4", mp4, "video/mp4")})
    with webapp.db.connect() as c:
        d2 = c.execute("SELECT * FROM drafts WHERE id=?", (d["id"],)).fetchone()
    assert not (media / name).exists() and d2["media_kind"] == "video" and (media / d2["media_name"]).exists()
    assert gita.get(f"/media/{d2['media_name']}").headers["content-type"] == "video/mp4"
    gita.post(f"/messages/{d['id']}", data={"title": "With video", "body": "Changed", "remove_media": "1"})
    assert not list(media.iterdir())
    gita.post(f"/messages/{d['id']}", data={"title": "Again", "body": "b"}, files={"media": ("a.png", png, "image/png")})
    assert len(list(media.iterdir())) == 1
    gita.post(f"/messages/{d['id']}/delete")
    assert not list(media.iterdir())


def test_profile_name_signs_messages():
    admin = _admin()
    kp = _member(admin, "kaushalp")
    admin.post("/handles", data={"text": "sign_shop, Sign Shop, 98765 33333"})
    with webapp.db.connect() as c:
        lead = c.execute("SELECT id FROM leads WHERE handle='sign_shop'").fetchone()[0]
    kp.post(f"/leads/{lead}/assign", data={"to": "me"})
    assert "This is kaushalp from Adtwist" in kp.get(f"/leads/{lead}").text      # username until a name is set

    assert kp.post("/account/profile", data={"full_name": "<b>x</b>"}).status_code == 400
    assert kp.post("/account/profile", data={"full_name": "K", "email": "nope"}).status_code == 400
    assert kp.post("/account/profile", data={"full_name": "K", "phone": "call me"}).status_code == 400
    r = kp.post("/account/profile", data={"full_name": "  Kaushal   Prajapati ", "email": "k@example.com", "phone": "+91 98765 00000"})
    assert r.status_code == 303
    page = kp.get("/account").text
    assert 'value="Kaushal Prajapati"' in page and 'value="k@example.com"' in page and "Username kaushalp" in page

    kp.post("/messages", data={"title": "Signed", "body": "{me} here, call {my_phone} or write {my_email}"})
    page = kp.get(f"/leads/{lead}").text
    assert "This is Kaushal Prajapati from Adtwist" in page and "kaushalp from" not in page
    assert "Kaushal Prajapati here, call +91 98765 00000 or write k@example.com" in page
    assert "Kaushal Prajapati here" not in admin.get(f"/leads/{lead}").text         # each person signs as themselves
    assert "Kaushal Prajapati · k@example.com · +91 98765 00000" in admin.get("/users").text
    assert 'data-me="Kaushal Prajapati"' in kp.get("/messages").text
    assert _login(_client(), "kaushalp", "kaushalp-pass-1").headers["location"] == "/"   # still signs in by username
    kp.post("/account/profile", data={"full_name": "", "email": "", "phone": ""})
    assert "This is kaushalp from Adtwist" in kp.get(f"/leads/{lead}").text


def test_find_email_on_a_website():
    assert pipeline.clean_email(" MAILTO:Hello@Shop.in?subject=x ") == "hello@shop.in"
    assert pipeline.clean_email("not an email") is None and pipeline.clean_email("a@b") is None
    page = '<img src="logo@2x.png"> <a href="mailto:care@shop.in?subject=Hi">write</a> other@gmail.com x@sentry.io'
    assert pipeline.extract_email(page, "www.shop.in") == "care@shop.in"
    assert pipeline.extract_email("reach us: owner@gmail.com or sales@shop.in", "shop.in") == "sales@shop.in"
    assert pipeline.extract_email("nothing here user@example.com", "shop.in") is None
    pages = {"https://shop.in": '<a href="/contact-us">Contact</a>', "https://shop.in/contact-us": "mail info@shop.in"}
    assert pipeline.find_email("https://shop.in", pages.get) == ("info@shop.in", 2)
    assert pipeline.find_email("https://shop.in", lambda u: '<a href="https://evil.test/contact">c</a>') == (None, 1)
    assert pipeline.find_email("https://www.instagram.com/shop", lambda u: 1 / 0) == (None, 0)


def test_send_email_to_a_lead(monkeypatch):
    sent = []

    def fake_send(to, subject, text, attachment=None):
        if "explode" in subject:
            raise webapp.mailer.MailError("Zoho did not send the email: LIMIT")
        sent.append((to, subject, text, attachment))
        return "hello@adtwist.test"

    monkeypatch.setattr(webapp.mailer, "send", fake_send)
    monkeypatch.setattr(webapp.jobs, "enqueue", lambda *a, **k: None)
    admin = _admin()
    ravi, other = _member(admin, "ravim"), _member(admin, "otherq")
    r = ravi.post("/new-lead", data={"name": "Mail Shop", "email": "Owner@MailShop.in", "city": "Pune", "mine": "1"})
    url = r.headers["location"]
    lead = int(url.rsplit("/", 1)[1])
    assert "email" in ravi.post("/new-lead", data={"name": "X", "email": "nope"}).headers["location"]

    page = ravi.get(url).text
    assert 'class="mail-to" type="email" maxlength="120" value="owner@mailshop.in"' in page and "A free ad for Mail Shop" in page
    assert "not set up yet" in page and "mail-send" in page                  # no Zoho keys: button is there but off
    assert ravi.post(url + "/email", data={"subject": "Hi", "body": "Hello"}).status_code == 400
    monkeypatch.setattr(webapp.config, "ZOHO_ENABLED", True)
    assert "not set up yet" not in ravi.get(url).text

    assert other.post(url + "/email", data={"subject": "Hi", "body": "Hello"}).status_code == 403
    assert ravi.post(url + "/email", data={"subject": " ", "body": "Hello"}).status_code == 400
    assert ravi.post(url + "/email", data={"subject": "Hi", "body": "Hello", "media": "../x"}).status_code == 400
    r = ravi.post(url + "/email", data={"subject": "explode", "body": "Hello"})
    assert r.status_code == 502 and "LIMIT" in r.json()["error"] and not sent
    r = ravi.post(url + "/email", data={"subject": "A free ad", "body": "Hello <b>there</b>"})
    assert r.json() == {"ok": True, "to": "owner@mailshop.in"}
    assert sent == [("owner@mailshop.in", "A free ad", "Hello <b>there</b>", None)]
    assert ravi.post(url + "/email", data={"subject": "A free ad", "body": "again"}).status_code == 429   # double click
    page = ravi.get(url).text
    assert "Email to owner@mailshop.in from hello@adtwist.test" in page and "Subject: A free ad" in page
    assert "Hello &lt;b&gt;there&lt;/b&gt;" in page and "new → contacted" in page
    assert webapp.db.user_calls_today(webapp.auth.authenticate("ravim", "ravim-pass-1")["id"], "email") == 1

    # a draft with a subject and a file: the file is attached
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 50
    ravi.post("/messages", data={"title": "Mail draft", "body": "Dear {business}", "subject": "Hello {business} in {city}"},
              files={"media": ("a.png", png, "image/png")})
    with webapp.db.connect() as c:
        name = c.execute("SELECT media_name FROM drafts WHERE title='Mail draft'").fetchone()[0]
    assert 'data-subject="Hello Mail Shop in Pune"' in ravi.get(url).text
    webapp._email_sent.clear()
    assert ravi.post(url + "/email", data={"subject": "S", "body": "B", "media": name}).status_code == 200
    assert sent[-1][3][0] == "adtwist-photo.png" and sent[-1][3][1].read_bytes() == png
    assert "[photo attached]" in ravi.get(url).text

    # daily limit, and changing or clearing the address
    monkeypatch.setattr(webapp.config, "EMAIL_DAILY_PER_USER", 2)
    webapp._email_sent.clear()
    assert ravi.post(url + "/email", data={"subject": "S", "body": "B"}).status_code == 429
    assert "limit is used up" in ravi.get(url).text
    assert ravi.post(url, data={"email": "bad address"}).status_code == 400
    assert other.post(url, data={"email": "x@y.in"}).status_code == 403
    assert ravi.post(url, data={"email": "new@mailshop.in"}).json()["reload"] is True
    assert 'class="mail-to" type="email" maxlength="120" value="new@mailshop.in"' in ravi.get(url).text and "new@mailshop.in" in ravi.get("/?q=new@mailshop").text
    ravi.post(url, data={"clear_email": "1"})
    assert 'class="mail-to" type="email" maxlength="120" value=""' in ravi.get(url).text
    # with no saved address, one typed next to the Send button is used and kept on the lead
    webapp._email_sent.clear()
    monkeypatch.setattr(webapp.config, "EMAIL_DAILY_PER_USER", 30)
    assert ravi.post(url + "/email", data={"subject": "S", "body": "B"}).status_code == 400
    assert ravi.post(url + "/email", data={"subject": "S", "body": "B", "to": "not-an-address"}).status_code == 400
    assert ravi.post(url + "/email", data={"subject": "S", "body": "B", "to": " Typed@MailShop.in "}).json()["to"] == "typed@mailshop.in"
    assert sent[-1][0] == "typed@mailshop.in" and 'value="typed@mailshop.in"' in ravi.get(url).text
    assert "email" in admin.get("/export.csv").text.splitlines()[0]


def test_zoho_mailer_requests(monkeypatch, tmp_path):
    import mailer
    calls = []

    class Reply:
        def __init__(self, status, body):
            self.status_code, self._body, self.headers = status, body, {"content-type": "application/json"}

        def json(self):
            return self._body

    def fake(method, url, **kw):
        calls.append((method, url, kw))
        if "oauth/v2/token" in url:
            return Reply(200, {"access_token": "tok-1", "expires_in": 3600})
        if url.endswith("/api/accounts"):
            return Reply(200, {"data": [{"accountId": "77", "type": "ZOHO_ACCOUNT", "primaryEmailAddress": "hello@adtwist.test"}]})
        if url.endswith("/attachments"):
            return Reply(200, {"status": {"code": 200}, "data": {"storeName": "s1", "attachmentName": "a.png", "attachmentPath": "/Mail/x-a.png"}})
        if kw["json"]["toAddress"] == "bad@x.in":
            return Reply(400, {"status": {"code": 400, "description": "Invalid Input"}, "data": {"moreInfo": "Invalid to address"}})
        return Reply(200, {"status": {"code": 200, "description": "success"}, "data": {}})

    monkeypatch.setattr(mailer.httpx, "request", fake)
    for key, value in {"ZOHO_CLIENT_ID": "id", "ZOHO_CLIENT_SECRET": "sec", "ZOHO_REFRESH_TOKEN": "ref", "ZOHO_DC": "in",
                       "ZOHO_FROM": "", "ZOHO_ACCOUNT_ID": ""}.items():
        monkeypatch.setattr(mailer.config, key, value)
    mailer._token.update(value=None, until=0)
    mailer._account.update(id=None, address=None)
    f = tmp_path / "a.png"
    f.write_bytes(b"PNGDATA")

    assert mailer.send("owner@shop.in", "Subject", "Body text", ("a.png", f)) == "hello@adtwist.test"
    urls = [c[1] for c in calls]
    assert urls == ["https://accounts.zoho.in/oauth/v2/token", "https://mail.zoho.in/api/accounts",
                    "https://mail.zoho.in/api/accounts/77/messages/attachments", "https://mail.zoho.in/api/accounts/77/messages"]
    assert calls[0][2]["data"]["grant_type"] == "refresh_token" and calls[0][2]["data"]["refresh_token"] == "ref"
    assert calls[2][2]["params"] == {"fileName": "a.png"} and calls[2][2]["content"] == b"PNGDATA"
    assert calls[2][2]["headers"]["Authorization"] == "Zoho-oauthtoken tok-1"
    assert calls[3][2]["json"] == {
        "fromAddress": "hello@adtwist.test", "toAddress": "owner@shop.in", "subject": "Subject", "content": "Body text",
        "mailFormat": "plaintext", "encoding": "UTF-8",
        "attachments": [{"storeName": "s1", "attachmentPath": "/Mail/x-a.png", "attachmentName": "a.png"}]}
    calls.clear()
    mailer.send("owner@shop.in", "Again", "Body")                       # token and mailbox are remembered
    assert [c[1] for c in calls] == ["https://mail.zoho.in/api/accounts/77/messages"]
    try:
        mailer.send("bad@x.in", "S", "B")
        assert False
    except mailer.MailError as e:
        assert "Invalid to address" in str(e) and "tok-1" not in str(e)


def test_email_found_in_instagram_bio(monkeypatch):
    monkeypatch.setattr(webapp.config, "INSTAGRAM_VIEW", True)
    monkeypatch.setattr(webapp.pipeline, "ig_view", lambda h, after=None: {
        "username": h, "biography": "Hand-poured candles. Orders: Hello@BioShop.in", "followers_count": 5, "media": {"data": []}})
    admin = _admin()
    admin.post("/handles", data={"text": "bio_shop, Bio Shop"})
    with webapp.db.connect() as c:
        lead = c.execute("SELECT id FROM leads WHERE handle='bio_shop'").fetchone()[0]
    r = admin.get(f"/leads/{lead}/instagram")
    assert r.headers["x-lead-email"] == "hello@bioshop.in"
    assert 'value="hello@bioshop.in"' in admin.get(f"/leads/{lead}").text
    admin.post(f"/leads/{lead}", data={"email": "owner@bioshop.in"})          # an address someone set is never overwritten
    assert "x-lead-email" not in admin.get(f"/leads/{lead}/instagram").headers
    assert 'value="owner@bioshop.in"' in admin.get(f"/leads/{lead}").text


def test_reel_links():
    admin = _admin()
    priya, rohan = _member(admin, "priyar"), _member(admin, "rohanr")
    _trades("Candle shop")
    admin.post("/handles", data={"text": "reel_shop, Reel Shop, 98765 22222", "category": "Candle shop"})
    with webapp.db.connect() as c:
        lead = c.execute("SELECT id FROM leads WHERE handle='reel_shop'").fetchone()[0]
    page = priya.get("/reels").text
    assert "No reel links saved yet" in page and '<option value="Candle shop"' in page
    assert 'href="/reels"' in priya.get("/").text
    assert '<option value="Candle shop" selected>' in priya.get("/reels?category=Candle+shop").text
    assert "Add a new category" in page
    assert priya.post("/reels", data={"category": "__new__", "category_new": " ", "url": "https://youtu.be/q"}).status_code == 400
    assert "none saved yet" in admin.get(f"/leads/{lead}").text

    for bad in ("javascript:alert(1)", "not a link", "https://x.com/a\"><script>", ""):
        assert priya.post("/reels", data={"category": "Candle shop", "url": bad}).status_code == 400
    assert priya.post("/reels", data={"category": " ", "url": "https://instagram.com/reel/abc/"}).status_code == 400
    r = priya.post("/reels", data={"category": "candle SHOP", "url": " www.instagram.com/reel/abc/ ", "note": "Diwali <ad>"})
    assert r.status_code == 303
    assert priya.post("/reels", data={"category": "Other", "url": "https://www.instagram.com/reel/abc/"}).status_code == 400
    assert priya.post("/reels", data={"category": "__new__", "category_new": "Yoga studio", "url": "https://youtu.be/xyz"}).status_code == 303   # a new category
    with webapp.db.connect() as c:
        rows = {r["category"]: dict(r) for r in c.execute("SELECT * FROM reels")}
    assert rows["Candle shop"]["url"] == "https://www.instagram.com/reel/abc/"      # spelling of the leads is kept
    assert "Yoga studio" in rows

    page = rohan.get("/reels").text
    assert "Diwali &lt;ad&gt;" in page and "YouTube" in page and "Instagram" in page and "1 lead<" in page
    assert '<option value="Yoga studio"' in page
    first = rows["Candle shop"]["id"]
    assert f'action="/reels/{first}/delete"' not in page
    assert rohan.post(f"/reels/{first}/delete").status_code == 403

    page = admin.get(f"/leads/{lead}").text                                # offered in the message box, own category first
    options = page.split('class="wa-reel"')[1].split("</select>")[0]
    assert options.index("This category: Candle shop") < options.index("Yoga studio")
    assert 'value="https://www.instagram.com/reel/abc/"' in options

    assert priya.post(f"/reels/{first}/delete").status_code == 303
    assert admin.post(f"/reels/{rows['Yoga studio']['id']}/delete").status_code == 303
    assert admin.post("/reels/999999/delete").status_code == 400
    assert _client().get("/reels").status_code in (303, 401)


# ---------- reel packs ----------

def _pack(slug="glowkhana-test", mp4=b"\x00\x00\x00\x18ftypisom" + b"\x00" * 64, jpg=b"\xff\xd8\xff\xe0" + b"\x00" * 32, **extra):
    import io, json, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps({"version": 1, "reels": [{
            "slug": slug, "category": "candle business", "title": "Naak Tak Pahunchi?", "made_for": "Glowkhana",
            "lang": "hinglish", "share_url": "https://adtwist.ai/watch/" + slug, "seconds": 61.0, **extra}]}))
        z.writestr(f"{slug}.mp4", mp4)
        z.writestr(f"{slug}.jpg", jpg)
    return buf.getvalue()


def test_reel_pack_import_update_export(tmp_path, monkeypatch):
    import reelpacks, zipfile, io, json
    monkeypatch.setattr(reelpacks.config, "MEDIA_DIR", tmp_path / "media")
    with webapp.db.connect() as c:
        c.execute("INSERT INTO leads(place_id, name, category) VALUES('p-candle', 'A candle shop', 'Candle business')")
    assert reelpacks.import_pack(_pack(), None) == (1, 0)
    assert reelpacks.import_pack(_pack(title="New title"), None) == (0, 1)        # same slug: updated, not doubled
    with webapp.db.connect() as c:
        r = c.execute("SELECT * FROM reels WHERE slug='glowkhana-test'").fetchone()
    assert r["category"] == "Candle business"                                     # the leads' spelling kept
    assert r["url"] == "https://adtwist.ai/watch/glowkhana-test" and r["title"] == "New title"
    assert (tmp_path / "media" / "reel-glowkhana-test.mp4").is_file()
    z = zipfile.ZipFile(io.BytesIO(reelpacks.export_pack()))
    assert set(z.namelist()) == {"manifest.json", "glowkhana-test.mp4", "glowkhana-test.jpg"}
    assert json.loads(z.read("manifest.json"))["reels"][0]["made_for"] == "Glowkhana"


def test_reel_pack_refuses_bad_packs():
    import reelpacks
    for bad, why in ((b"not a zip", "not a reel pack"), (_pack(slug="Bad Slug!"), "bad name"),
                     (_pack(mp4=b"<html>nope</html>" + b"\x00" * 16), "not a real MP4"),
                     (_pack(share_url="http://evil.example/x"), "https link")):
        try:
            reelpacks.read(bad)
        except reelpacks.PackError as e:
            assert why in str(e)
        else:
            raise AssertionError(why)


def test_reel_pack_pages(tmp_path, monkeypatch):
    import reelpacks
    monkeypatch.setattr(reelpacks.config, "MEDIA_DIR", tmp_path / "media")
    admin = _admin()
    r = admin.post("/reels/import", files={"pack": ("p.zip", _pack(slug="page-test"), "application/zip")}, follow_redirects=False)
    assert r.status_code == 303
    page = admin.get("/reels").text
    assert "Reel packs" in page and "/media/reel-page-test.jpg" in page and "made for Glowkhana" in page
    assert admin.get("/media/reel-page-test.mp4").status_code == 200
    assert admin.get("/reels/export.zip").headers["content-type"] == "application/zip"


# ---------- campaign sends ----------

def _campaign_setup(monkeypatch, sends_on=True):
    import campaign
    calls = {"portal": [], "wa": []}
    allowed = {"glow-debate": True}

    def portal(method, path, body=None):
        calls["portal"].append((method, path, body))
        if path == "/api/campaign/reels":
            return {"reels": [
                {"slug": "glow-debate", "category": "Candle business", "title": "Naak Tak", "business": "Glowkhana",
                 "lang": "hi", "seconds": 60.9, "watch": "https://adtwist.ai/watch/glow-debate",
                 "poster": "https://adtwist.ai/watch/glow-debate/poster.jpg", "player": "https://x.example/p", "media_id": "M1",
                 "video": "https://x.example/v.mp4"},
                {"slug": "Bad Slug", "media_id": "M2"}, {"slug": "no-media-yet"}]}
        if path.endswith("/check"):
            return {"ok": True, "media_id": "M1-fresh"} if allowed["glow-debate"] else {"ok": False, "why": "This ad was withdrawn from the campaign."}
        if path == "/api/campaign/categories":
            return {"categories": ["Candle business", "Cake & bakery", "Travel"]}
        if path == "/api/campaign/codes":
            return {"codes": [{"code": f"ADT-TEST-{i:04d}", "note": n} for i, n in enumerate(body["notes"])]}
        if path == "/api/campaign/codes/status":
            return {"codes": [{"code": k, "status": "new"} for k in body["codes"]]}
        raise AssertionError(path)

    def wa(number, comps):
        calls["wa"].append((number, comps))
        return f"wamid.{len(calls['wa'])}"

    monkeypatch.setattr(campaign, "_portal", portal)
    monkeypatch.setattr(campaign, "_wa_send", wa)
    monkeypatch.setattr(campaign.config, "PORTAL_CAMPAIGN_KEY", "k" * 40)
    for k, v in (("WA_TOKEN", "t" if sends_on else ""), ("WA_PHONE_ID", "1"), ("WA_TEMPLATE", "adtwist_reel")):
        monkeypatch.setattr(campaign.config, k, v)
    with webapp.db.connect() as c:
        c.execute("DELETE FROM campaign_sends")
        ids = []
        for i in range(12):
            ids.append(c.execute("INSERT INTO leads(place_id, name, category, phone_intl, status) VALUES(?,?,?,?, 'new')",
                                 (f"camp-{i}-{len(calls)}-{id(calls)}", f"Candle shop {i}", "candle business",
                                  f"+91 98450 {i:05d}")).lastrowid)
    return campaign, calls, allowed, ids


def test_campaign_sync_keeps_only_allowed(monkeypatch):
    campaign, calls, allowed, ids = _campaign_setup(monkeypatch)
    assert campaign.sync() == ""
    assert [r["slug"] for r in campaign.reels()] == ["glow-debate"]          # bad slug and no media id dropped
    assert campaign.state()["fetch_day"]


def test_campaign_send(monkeypatch):
    campaign, calls, allowed, ids = _campaign_setup(monkeypatch)
    campaign.sync()
    admin_me = {"id": 1, "role": "admin", "username": "admin"}
    noted = []
    out = campaign.send("glow-debate", ids[:2], admin_me, lambda c, lead, s, code, until: noted.append((lead["id"], code)))
    assert [r["ok"] for r in out] == [True, True] and len(calls["wa"]) == 2
    number, comps = calls["wa"][0]
    assert number == "919845000000"
    assert comps[0] == {"type": "header", "parameters": [{"type": "video", "video": {"id": "M1-fresh"}}]}   # the id the check gave
    assert comps[1]["parameters"][0]["text"] == "Candle shop 0" and comps[1]["parameters"][1]["text"] == "ADT-TEST-0000"
    assert comps[2]["sub_type"] == "copy_code" and comps[2]["parameters"][0]["coupon_code"] == "ADT-TEST-0000"
    assert comps[3]["sub_type"] == "url" and comps[3]["parameters"][0]["text"] == "glow-debate"
    codes_call = [b for m, p, b in calls["portal"] if p == "/api/campaign/codes"][0]
    assert codes_call["notes"][0] == f"lead {ids[0]}: Candle shop 0" and codes_call["percent"] <= 50
    assert noted == [(ids[0], "ADT-TEST-0000"), (ids[1], "ADT-TEST-0001")]
    again = campaign.send("glow-debate", ids[:1], admin_me, lambda *a: None)     # never the same reel twice
    assert not again[0]["ok"] and len(calls["wa"]) == 2
    try:
        campaign.send("glow-debate", ids[:11], admin_me, lambda *a: None)
    except ValueError as e:
        assert "1 to 10" in str(e)
    else:
        raise AssertionError("11 leads went through")
    allowed["glow-debate"] = False                                            # revoked on the portal
    try:
        campaign.send("glow-debate", ids[2:3], admin_me, lambda *a: None)
    except ValueError as e:
        assert "withdrawn" in str(e)
    else:
        raise AssertionError("a revoked ad was sent")
    assert campaign.reels() == [] and len(calls["wa"]) == 2


def test_campaign_send_off_until_whatsapp_set(monkeypatch):
    campaign, calls, allowed, ids = _campaign_setup(monkeypatch, sends_on=False)
    campaign.sync()
    try:
        campaign.send("glow-debate", ids[:1], {"id": 1, "role": "admin", "username": "admin"}, lambda *a: None)
    except ValueError as e:
        assert "isn't switched on" in str(e)
    else:
        raise AssertionError("sent without the campaign number")
    assert calls["wa"] == []


def test_campaign_open_one_by_one(monkeypatch):
    campaign, calls, allowed, ids = _campaign_setup(monkeypatch, sends_on=False)      # no API number: WhatsApp Web
    campaign.sync()
    me = {"id": 1, "role": "admin", "username": "riya", "full_name": "Riya"}
    a = campaign.open_chat("glow-debate", ids[0], me)
    assert a["number"] == "919845000000" and a["code"] == "ADT-TEST-0000" and not a["again"]
    assert "https://adtwist.ai/watch/glow-debate" in a["text"] and "Promo Code: ADT-TEST-0000" in a["text"]
    assert "*50% OFF* on adtwist.ai" in a["text"]
    b = campaign.open_chat("glow-debate", ids[0], me)                                   # opened again: same code
    assert b["again"] and b["code"] == "ADT-TEST-0000"
    assert len([1 for m, p, x in calls["portal"] if p == "/api/campaign/codes"]) == 1
    assert campaign.sent_today(1) == 1 and calls["wa"] == []                            # nothing through the API
    monkeypatch.setattr(campaign.config, "CAMPAIGN_DAILY_PER_USER", 1)
    try:
        campaign.open_chat("glow-debate", ids[1], me)
    except ValueError as e:
        assert "today" in str(e)
    else:
        raise AssertionError("the daily limit let one more through")
    monkeypatch.setattr(campaign.config, "CAMPAIGN_DAILY_PER_USER", 25)
    allowed["glow-debate"] = False                                                      # revoked on adtwist
    try:
        campaign.open_chat("glow-debate", ids[1], me)
    except ValueError as e:
        assert "withdrawn" in str(e)
    else:
        raise AssertionError("a revoked ad was opened")
    assert campaign.reels() == []


def test_campaign_page(monkeypatch):
    campaign, calls, allowed, ids = _campaign_setup(monkeypatch, sends_on=False)
    admin = _admin()
    assert admin.post("/campaign/refresh").status_code == 303
    page = admin.get("/campaign").text
    assert "Naak Tak" in page and "Candle shop 3" in page and "Open in WhatsApp" in page and "What the lead reads" in page
    r = admin.post("/campaign/open", data={"slug": "glow-debate", "lead": str(ids[5])})
    assert r.status_code == 200 and r.json()["number"] == "919845000005" and "Promo Code: ADT-TEST-" in r.json()["text"]
    with webapp.db.connect() as c:
        lead = c.execute("SELECT status, notes FROM leads WHERE id=?", (ids[5],)).fetchone()
    assert lead["status"] == "contacted" and lead["notes"].startswith("Campaign: opened WhatsApp with reel glow-debate")
    assert "opened by admin" in admin.get("/campaign").text
    member = _member(admin, "camp-intern")
    assert "Candle shop 3" not in member.get("/campaign").text                 # members see only their own leads
    assert member.post("/campaign/open", data={"slug": "glow-debate", "lead": str(ids[3])}).status_code == 400


def test_campaign_on_lead_page(monkeypatch):
    campaign, calls, allowed, ids = _campaign_setup(monkeypatch, sends_on=False)
    admin = _admin()
    admin.post("/campaign/refresh")
    page = admin.get(f"/leads/{ids[7]}").text
    assert 'class="camp-on-lead"' in page and 'data-slug="glow-debate"' in page and "Your own message" in page
    with webapp.db.connect() as c:
        other = c.execute("INSERT INTO leads(place_id, name, category, phone_intl) VALUES('camp-cafe', 'A cafe', 'Cafe', '+91 98450 99999')").lastrowid
    assert 'class="camp-on-lead"' not in admin.get(f"/leads/{other}").text           # no ad for its category


# ---------- message templates and the interns' app ----------

def test_templates_rules():
    import msgtemplates
    assert msgtemplates.problem("message", "Hello", "Hi {business}, I'm {me}") is None
    assert "Unknown field" in msgtemplates.problem("message", "Hello", "Hi {business}, use {code}")
    assert "must include" in msgtemplates.problem("campaign", "Offer", "See our reel")
    assert msgtemplates.problem("campaign", "Offer", "See {link}, {percent}% off with {code} till {until}") is None
    assert msgtemplates.problem("campaign", "Aspire", "A better reel, not a better business: {link}") is None   # no discount
    assert "both {code} and {percent}" in msgtemplates.problem("campaign", "Half", "See {link}, code {code}")
    assert msgtemplates.offer("{link} {percent}% {code}") and not msgtemplates.offer("{link} only")
    assert msgtemplates.first("campaign")["title"] == "New Year offer"                 # seeded from the config text


def test_templates_admin_only():
    admin = _admin()
    r = admin.post("/templates", data={"kind": "message", "title": "First hello", "body": "Namaste {business}! I'm {me} from adtwist.ai."})
    assert r.status_code == 303
    assert "First hello" in admin.get("/templates").text
    assert admin.post("/templates", data={"kind": "campaign", "title": "Bad", "body": "no link"}).status_code == 400
    member = _member(admin, "tpl-intern")
    assert member.get("/templates").status_code == 303                               # members go back to the list
    assert member.post("/templates", data={"kind": "message", "title": "x", "body": "y"}).status_code == 403


def _app_client(admin, name):
    """A member signed in to the app with a Bearer token; returns (client headers, user id)."""
    password = _temp_password(admin.post("/users/add", data={"username": name, "role": "member"}).text)
    web = _client()
    _login(web, name, password)
    web.post("/account", data={"current": password, "new": name + "-pass-1", "again": name + "-pass-1"})
    app = _client()
    assert app.post("/api/app/login", json={"username": name, "password": "wrong"}).status_code == 401
    r = app.post("/api/app/login", json={"username": name, "password": name + "-pass-1"})
    assert r.status_code == 200
    with webapp.db.connect() as c:
        uid = c.execute("SELECT id FROM users WHERE username=?", (name,)).fetchone()["id"]
    return {"Authorization": "Bearer " + r.json()["token"]}, uid


def test_app_flow(monkeypatch):
    campaign, calls, allowed, ids = _campaign_setup(monkeypatch, sends_on=False)
    admin = _admin()
    admin.post("/campaign/refresh")
    admin.post("/templates", data={"kind": "message", "title": "Hello app", "body": "Namaste {business} from {me}"})
    h, uid = _app_client(admin, "app-intern")
    c = _client()
    assert c.get("/api/app/leads").status_code == 401                                 # no token, no data
    assert c.post("/api/app/login", json={"username": "app-intern"}).status_code == 401
    with webapp.db.connect() as db_:
        db_.execute("UPDATE leads SET assigned_to=? WHERE id IN (?, ?)", (uid, ids[8], ids[9]))
    leads = c.get("/api/app/leads", headers=h).json()["leads"]
    assert {x["id"] for x in leads} == {ids[8], ids[9]} and leads[0]["whatsapp"]
    msgs = c.get("/api/app/templates?kind=message", headers=h).json()["templates"]
    hello = next(t for t in msgs if t["title"] == "Hello app")
    r = c.post(f"/api/app/leads/{ids[8]}/message", headers=h, json={"template": hello["id"]})
    assert r.status_code == 200 and r.json()["text"].startswith("Namaste Candle shop 8 from app-intern")
    assert c.post(f"/api/app/leads/{ids[0]}/message", headers=h, json={"template": hello["id"]}).status_code == 400   # not theirs
    vids = c.get(f"/api/app/leads/{ids[9]}/videos", headers=h).json()["videos"]
    assert vids[0]["slug"] == "glow-debate" and vids[0]["own"] and not vids[0]["had"]
    with webapp.db.connect() as db_:                                                  # another trade sees none of these
        db_.execute("UPDATE leads SET category='Cake & bakery' WHERE id=?", (ids[8],))
    assert c.get(f"/api/app/leads/{ids[8]}/videos", headers=h).json()["videos"] == []
    camp = c.get("/api/app/templates?kind=campaign", headers=h).json()["templates"][0]
    for bad in (5, 60):
        assert "10% to 50%" in c.post(f"/api/app/leads/{ids[9]}/campaign", headers=h,
                                      json={"template": camp["id"], "video": "glow-debate", "percent": bad}).json()["error"]
    r = c.post(f"/api/app/leads/{ids[9]}/campaign", headers=h, json={"template": camp["id"], "video": "glow-debate", "percent": 30})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["percent"] == 30 and "*30% OFF*" in d["text"] and "ADT-TEST-" in d["text"] and d["video"] == "https://x.example/v.mp4"
    codes = [b for m, p, b in calls["portal"] if p == "/api/campaign/codes"]
    assert codes[-1]["percent"] == 30
    again = c.post(f"/api/app/leads/{ids[9]}/campaign", headers=h, json={"template": camp["id"], "video": "glow-debate", "percent": 50}).json()
    assert again["again"] and again["percent"] == 30                                  # the code was made at 30: keep saying 30
    assert c.get(f"/api/app/leads/{ids[9]}/videos", headers=h).json()["videos"][0]["had"]
    with webapp.db.connect() as db_:
        lead = db_.execute("SELECT status, notes FROM leads WHERE id=?", (ids[9],)).fetchone()
    assert lead["status"] == "contacted" and lead["notes"].startswith("Campaign (app): reel glow-debate at 30%")
    assert c.get(f"/api/app/leads/{ids[9]}/instagram", headers=h).status_code == 404  # no handle
    assert c.get("/api/app/me", headers=h).json()["campaigns_today"] == 1


def test_categories_from_adtwist(monkeypatch):
    """The lead categories are adtwist's (user 2026-12-23): fetched with the reels; spellings of the same trade match."""
    import campaign
    _campaign_setup(monkeypatch, sends_on=False)
    assert campaign.sync() == ""
    assert campaign.categories() == ["Candle business", "Cake & bakery", "Travel"]
    assert campaign.canon("cake and Bakery") == "Cake & bakery" and campaign.canon("TRAVEL") == "Travel"
    assert campaign.canon("tour and travels") == ""
    admin = _admin()
    page = admin.get("/").text
    assert '<option>Cake &amp; bakery</option>' in page and 'name="words"' in page


def test_app_campaign_without_discount(monkeypatch):
    """An aspirational template (user 2026-12-24) sends the ad with no code: adtwist isn't asked for one, percent 0."""
    campaign, calls, allowed, ids = _campaign_setup(monkeypatch, sends_on=False)
    admin = _admin()
    admin.post("/campaign/refresh")
    assert admin.post("/templates", data={"kind": "campaign", "title": "Aspire",
                                          "body": "Your competitor doesn't have a better business. Just a better reel. {link}"}).status_code == 303
    h, uid = _app_client(admin, "aspire-intern")
    c = _client()
    with webapp.db.connect() as db_:
        db_.execute("UPDATE leads SET assigned_to=? WHERE id=?", (uid, ids[9]))
    asp = next(t for t in c.get("/api/app/templates?kind=campaign", headers=h).json()["templates"] if t["title"] == "Aspire")
    assert asp["offer"] is False
    before = len([1 for m, p, b in calls["portal"] if p == "/api/campaign/codes"])
    d = c.post(f"/api/app/leads/{ids[9]}/campaign", headers=h, json={"template": asp["id"], "video": "glow-debate"}).json()
    assert d["percent"] == 0 and "better reel" in d["text"] and "ADT-" not in d["text"], d
    assert len([1 for m, p, b in calls["portal"] if p == "/api/campaign/codes"]) == before    # no code asked for
    with webapp.db.connect() as db_:
        lead = db_.execute("SELECT notes FROM leads WHERE id=?", (ids[9],)).fetchone()
    assert "no discount" in lead["notes"]
