"""Steps 1-4: discover, find handle, profile, score. No database access here."""
import ipaddress
import json
import re
import socket
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import httpx

import config

HANDLE_RE = re.compile(r"instagram\.com/([A-Za-z0-9_.]{1,30})", re.I)
BARE_HANDLE_RE = re.compile(r"^[A-Za-z0-9_.]{1,30}$")
LINK_PAGE_RE = re.compile(
    r"https?://(?:www\.)?(?:%s)/[A-Za-z0-9_.\-/]+" % "|".join(re.escape(h) for h in config.LINK_PAGE_HOSTS),
    re.I,
)
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"


# ---------- handles ----------

def _clean(handle):
    handle = handle.lower().rstrip(".")
    if not handle or handle in config.NON_PROFILE_PATHS:
        return None
    return handle


def extract_handle(text):
    """First instagram.com/<handle> in the text that is a profile, else None."""
    for m in HANDLE_RE.finditer(text or ""):
        handle = _clean(m.group(1))
        if handle:
            return handle
    return None


def normalize_handle(text):
    """Accept a pasted '@handle', a bare handle or a profile URL."""
    text = (text or "").strip()
    if "instagram.com/" in text.lower():
        return extract_handle(text)
    text = text.lstrip("@")
    return _clean(text) if BARE_HANDLE_RE.match(text) else None


def _public_host(host):
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    return bool(infos) and all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


def fetch_page(url, max_bytes=1_000_000):
    """GET a public web page: 10 s timeout, 1 MB cap. Returns '' on any failure."""
    try:
        with httpx.Client(timeout=10, headers={"User-Agent": UA}) as client:
            for _ in range(4):
                parts = urlparse(url)
                if parts.scheme not in ("http", "https") or not parts.hostname:
                    return ""
                if not _public_host(parts.hostname):
                    return ""
                with client.stream("GET", url) as r:
                    if r.is_redirect and r.headers.get("location"):
                        url = urljoin(url, r.headers["location"])
                        continue
                    if r.status_code >= 400:
                        return ""
                    chunks, size = [], 0
                    for chunk in r.iter_bytes():
                        chunks.append(chunk)
                        size += len(chunk)
                        if size >= max_bytes:
                            break
                    return b"".join(chunks)[:max_bytes].decode("utf-8", "replace")
    except (httpx.HTTPError, OSError, ValueError):
        pass
    return ""


EMAIL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+\-]{0,63}@[A-Za-z0-9](?:[A-Za-z0-9\-]{0,62}\.)+[A-Za-z]{2,24}")
_EMAIL_JUNK = ("example.", "sentry", "wixpress", "domain.com", "email.com", "yourname", "godaddy", "schema.org",
               "noreply", "no-reply", "donotreply", "@2x", "u003e")
_NOT_EMAIL_ENDINGS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js")
CONTACT_LINK_RE = re.compile(r"""href=["']([^"'#]*contact[^"'#]*)["']""", re.I)


def clean_email(text):
    """A single plausible address from what someone typed, or None."""
    text = re.sub(r"^mailto:", "", (text or "").strip().strip("<>"), flags=re.I).split("?")[0].strip()
    return text.lower() if EMAIL_RE.fullmatch(text) and len(text) <= 120 else None


def extract_email(html, site_host=""):
    """The contact address on a page: mailto links first, the site's own domain preferred."""
    found = []
    for source in (re.findall(r"mailto:([^\"'?>\s]+)", html or "", re.I), EMAIL_RE.findall(html or "")):
        for raw in source:
            email = clean_email(raw.replace("%40", "@"))
            if email and email not in found and not email.endswith(_NOT_EMAIL_ENDINGS) \
                    and not any(j in email for j in _EMAIL_JUNK):
                found.append(email)
    if not found:
        return None
    host = (site_host or "").lower().removeprefix("www.")
    own = [e for e in found if host and e.split("@")[1].endswith(host)]
    return (own or found)[0]


def find_email(website, fetch=fetch_page):
    """Returns (email or None, number of web requests made). Looks at the home page, then a contact page."""
    if not website or any(h in website.lower() for h in config.SOCIAL_HOSTS):
        return None, 0
    host = urlparse(website).hostname or ""
    html = fetch(website)
    email = extract_email(html, host)
    if email or not html:
        return email, 1
    link = CONTACT_LINK_RE.search(html)
    if not link:
        return None, 1
    target = urljoin(website, link.group(1))
    if (urlparse(target).hostname or "") != host:
        return None, 1
    return extract_email(fetch(target), host), 2


def find_handle(website, fetch=fetch_page):
    """Returns (handle or None, number of web requests made)."""
    if not website:
        return None, 0
    handle = extract_handle(website)
    if handle:
        return handle, 0
    if "instagram.com" in website.lower():
        return None, 0
    html = fetch(website)
    handle = extract_handle(html)
    if handle:
        return handle, 1
    link = LINK_PAGE_RE.search(html)
    if link:  # follow a Linktree-style page one hop
        return extract_handle(fetch(link.group(0))), 2
    return None, 1


def is_trade(name):
    words = set(re.findall(r"[a-z]+", (name or "").lower()))
    return bool(words & set(config.TRADE_KEYWORDS))


# ---------- Google Places ----------

PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
PLACES_FIELDS = (
    "places.id,places.displayName,places.formattedAddress,places.nationalPhoneNumber,"
    "places.internationalPhoneNumber,"
    "places.websiteUri,places.rating,places.userRatingCount,nextPageToken"
)


class ApiError(Exception):
    pass


def places_search(query, page_token=None):
    body = {"textQuery": query, "pageSize": 20}
    if page_token:
        body["pageToken"] = page_token
    try:
        r = httpx.post(
            PLACES_URL,
            json=body,
            timeout=20,
            headers={"X-Goog-Api-Key": config.GOOGLE_PLACES_API_KEY, "X-Goog-FieldMask": PLACES_FIELDS},
        )
    except httpx.HTTPError as e:
        raise ApiError(f"Google Places request failed ({type(e).__name__})")
    if r.status_code != 200:
        try:
            message = r.json()["error"]["message"]
        except Exception:
            message = f"HTTP {r.status_code}"
        raise ApiError(f"Google Places: {message}")
    data = r.json()
    places = [
        {
            "place_id": p.get("id"),
            "name": (p.get("displayName") or {}).get("text", ""),
            "address": p.get("formattedAddress", ""),
            "phone": p.get("nationalPhoneNumber", ""),
            "phone_intl": p.get("internationalPhoneNumber", ""),
            "website": p.get("websiteUri", ""),
            "rating": p.get("rating"),
            "reviews": p.get("userRatingCount"),
        }
        for p in data.get("places", [])
    ]
    return places, data.get("nextPageToken")


def place_phones(place_id):
    """One Place Details call for a saved lead: (national, international) numbers, "" when Google has none.
    Leads saved before we asked for internationalPhoneNumber have no phone_intl (2026-12-23: all 127 of them)."""
    try:
        r = httpx.get(f"https://places.googleapis.com/v1/places/{place_id}", timeout=20,
                      headers={"X-Goog-Api-Key": config.GOOGLE_PLACES_API_KEY,
                               "X-Goog-FieldMask": "nationalPhoneNumber,internationalPhoneNumber"})
    except httpx.HTTPError as e:
        raise ApiError(f"Google Places request failed ({type(e).__name__})")
    if r.status_code != 200:
        try:
            message = r.json()["error"]["message"]
        except Exception:
            message = f"HTTP {r.status_code}"
        raise ApiError(f"Google Places: {message}")
    d = r.json()
    return d.get("nationalPhoneNumber", ""), d.get("internationalPhoneNumber", "")


def whatsapp_number(phone_intl, phone, address="", guess=False):
    """Digits for a WhatsApp link (country code first, no +), or "" when the country is unknown.

    Google's international number is used when we have it. Older leads only have the national number,
    so the country is read from the end of the address. With guess (leads typed in by hand), a number
    with no recognisable country is taken to be in the default country."""
    for value in (phone_intl, phone):
        value = (value or "").strip()
        if value.startswith("+") or value.startswith("00"):
            digits = re.sub(r"\D", "", value).lstrip("0")
            return digits if 8 <= len(digits) <= 15 else ""
    national = re.sub(r"\D", "", phone or "").lstrip("0")
    code = config.COUNTRY_CODES.get((address or "").rsplit(",", 1)[-1].strip().lower())
    if not code and (guess or not address):
        code = config.COUNTRY_CODES.get(config.DEFAULT_COUNTRY.lower())
    if not national or not code:
        return ""
    digits = code + national
    return digits if 8 <= len(digits) <= 15 else ""


DRAFT_FIELDS = {"business": "the business name", "me": "your name from your profile", "city": "the lead's city",
                "category": "the lead's category", "my_phone": "your phone number from your profile",
                "my_email": "your email from your profile"}


def sender_name(user):
    """The name that signs a message: the profile name, or the username until one is set."""
    return (user.get("full_name") or "").strip() or user["username"]


def fill_draft(template, business="", sender=None, city="", category=""):
    """Put a lead's details and the sender's profile into a draft. Unknown {words} are left as they are.

    sender is the signed-in user (a dict); a plain string is taken as their name."""
    if not isinstance(sender, dict):
        sender = {"username": sender or ""}
    values = {"business": business or "your business", "me": sender_name(sender), "city": city or "",
              "category": category or "", "my_phone": sender.get("phone") or "", "my_email": sender.get("email") or ""}
    return re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1).lower(), m.group(0)), template or "")


def whatsapp_draft(business, sender):
    return fill_draft(config.WHATSAPP_TEMPLATE, business, sender)


# ---------- Instagram Business Discovery ----------

class IGRateLimited(Exception):
    pass


class IGTokenInvalid(Exception):
    pass


class IGNotFound(Exception):
    pass


IG_USAGE = {}  # Meta's own figure from the latest lookup: {"pct": share of the hourly allowance used, "at": time}


def _note_usage(headers):
    """Meta sends the share of the app's rolling one-hour allowance used so far with every lookup."""
    try:
        u = json.loads(headers.get("x-app-usage") or "")
        IG_USAGE.update(pct=max(int(u.get(k) or 0) for k in ("call_count", "total_cputime", "total_time")),
                        at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    except (ValueError, TypeError, AttributeError):
        pass


def _business_discovery(handle, inner, user_id, token):
    fields = f"business_discovery.username({handle}){{{inner}}}"
    try:
        r = httpx.get(
            f"https://graph.facebook.com/{config.GRAPH_API_VERSION}/{user_id}",
            params={"fields": fields},
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )
        _note_usage(r.headers)
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise IGNotFound(f"request failed ({type(e).__name__})")
    err = data.get("error")
    if err:
        code = err.get("code")
        if code in (4, 17, 32, 613):
            raise IGRateLimited()
        if code == 190:
            raise IGTokenInvalid()
        raise IGNotFound("not a business account or not found")
    bd = data.get("business_discovery")
    if not bd:
        raise IGNotFound("not a business account or not found")
    return bd


def ig_profile(handle):
    """Business Discovery lookup with the numbers the score needs."""
    n = config.SCORING["recent_posts"]
    return _business_discovery(
        handle,
        "username,name,followers_count,media_count,"
        f"media.limit({n}){{timestamp,like_count,comments_count,media_type,media_product_type}}",
        config.IG_USER_ID, config.IG_ACCESS_TOKEN)


CURSOR_RE = re.compile(r"[A-Za-z0-9_\-=]{1,400}")


def ig_view(handle, after=None):
    """Business Discovery lookup with everything the profile preview shows.
    With `after` (a cursor from an earlier answer) it returns the next page of posts."""
    n = config.IG_VIEW_POSTS
    page = f".after({after})" if after else ""
    return _business_discovery(
        handle,
        "username,name,biography,website,profile_picture_url,followers_count,follows_count,media_count,"
        f"media{page}.limit({n}){{caption,timestamp,like_count,comments_count,media_type,media_product_type,"
        "media_url,thumbnail_url,permalink,children{media_type,media_url,thumbnail_url}}",
        config.IG_VIEW_USER_ID, config.IG_VIEW_TOKEN)


def _https(url):
    return url if isinstance(url, str) and url.startswith("https://") else None


def view_model(bd):
    """Turn a Business Discovery answer into what the preview template needs."""
    posts = []
    for p in (bd.get("media") or {}).get("data") or []:
        kids = (p.get("children") or {}).get("data") or []
        first = kids[0] if kids else {}
        image = (_https(p.get("thumbnail_url")) or (p.get("media_type") != "VIDEO" and _https(p.get("media_url")))
                 or _https(first.get("thumbnail_url"))
                 or (first.get("media_type") != "VIDEO" and _https(first.get("media_url"))) or None)
        if p.get("media_product_type") == "REELS" or p.get("media_type") == "VIDEO":
            kind = "Reel"
        elif p.get("media_type") == "CAROUSEL_ALBUM":
            kind = "Album"
        else:
            kind = ""
        link = p.get("permalink") or ""
        posts.append({
            "image": image, "kind": kind,
            "link": link if link.startswith("https://www.instagram.com/") else None,
            "caption": (p.get("caption") or "").strip()[:300],
            "likes": p.get("like_count"), "comments": p.get("comments_count"),
            "date": (p.get("timestamp") or "")[:10],
        })
    site = bd.get("website") or ""
    after = (((bd.get("media") or {}).get("paging") or {}).get("cursors") or {}).get("after") or ""
    return {
        "after": after if len(posts) >= config.IG_VIEW_POSTS and CURSOR_RE.fullmatch(after) else None,
        "username": bd.get("username") or "", "name": bd.get("name") or "",
        "bio": bd.get("biography") or "",
        "website": site if site.startswith(("http://", "https://")) else None,
        "picture": _https(bd.get("profile_picture_url")),
        "followers": bd.get("followers_count"), "following": bd.get("follows_count"),
        "media_count": bd.get("media_count"), "posts": posts,
    }


def summarize_profile(bd, now=None):
    now = now or datetime.now(timezone.utc)
    followers = bd.get("followers_count") or 0
    posts = (bd.get("media") or {}).get("data") or []
    stamps = []
    for p in posts:
        try:
            stamps.append(datetime.strptime(p["timestamp"], "%Y-%m-%dT%H:%M:%S%z"))
        except (KeyError, ValueError):
            pass
    latest = max(stamps) if stamps else None
    liked = [p for p in posts if p.get("like_count") is not None]
    engagement = None
    if liked and followers:
        avg = sum(p["like_count"] + (p.get("comments_count") or 0) for p in liked) / len(liked)
        engagement = round(avg / followers * 100, 2)
    reels = sum(
        1 for p in posts
        if (p.get("media_product_type") == "REELS" if p.get("media_product_type") else p.get("media_type") == "VIDEO")
    )
    return {
        "followers": followers,
        "media_count": bd.get("media_count"),
        "latest_post_at": latest.isoformat() if latest else None,
        "days_since_post": (now - latest).days if latest else None,
        "engagement_pct": engagement,
        "reels_in_recent": reels,
        "recent_posts": len(posts),
    }


def days_since(iso, now=None):
    if not iso:
        return None
    now = now or datetime.now(timezone.utc)
    return (now - datetime.fromisoformat(iso)).days


# ---------- scoring ----------

def score_lead(profile, phone, handle=None):
    """profile: dict from summarize_profile (or with 'error'), or None.
    Returns (score 0-100, list of notes explaining lost points)."""
    s = config.SCORING
    score, notes = 0, []
    if phone:
        score += s["phone_points"]
    else:
        notes.append("no phone")
    if not handle:
        notes.append("add handle by hand")
        return score, notes
    if not profile:
        notes.append("profile not fetched yet")
        return score, notes
    if profile.get("error"):
        notes.append(profile["error"])
        return score, notes

    followers = profile.get("followers") or 0
    if s["followers_min"] <= followers <= s["followers_max"]:
        score += s["followers_points"]
    else:
        notes.append(f"{followers:,} followers (want {s['followers_min']:,}-{s['followers_max']:,})")

    days = profile.get("days_since_post")
    if days is None:
        notes.append("no posts")
    elif days <= s["fresh_days"]:
        score += s["fresh_points"]
    else:
        notes.append(f"last post {days} days ago")

    eng = profile.get("engagement_pct")
    if eng is None:
        notes.append("engagement unknown (likes hidden or no posts)")
    elif eng < s["engagement_low"]:
        notes.append("low engagement (bought followers?)")
    elif eng <= s["engagement_high"]:
        score += s["engagement_points"]
    else:
        score += s["engagement_points_above"]
        notes.append(f"engagement above {s['engagement_high']:g}%")

    reels = profile.get("reels_in_recent") or 0
    if reels <= s["max_reels"]:
        score += s["reels_points"]
    else:
        notes.append(f"already posts reels ({reels} of last {profile.get('recent_posts') or 0})")
    return score, notes


def score_google(phone, handle, rating, reviews):
    """Google-only score (0-100), used while Instagram lookups are switched off."""
    g = config.GOOGLE_SCORING
    score, notes = 0, []
    if phone:
        score += g["phone_points"]
    else:
        notes.append("no phone")
    if handle:
        score += g["handle_points"]
    else:
        notes.append("add handle by hand")
    reviews = reviews or 0
    if g["reviews_min"] <= reviews <= g["reviews_max"]:
        score += g["reviews_points"]
    else:
        notes.append(f"{reviews:,} reviews (want {g['reviews_min']}-{g['reviews_max']})")
    if rating and rating >= g["rating_min"]:
        score += g["rating_points"]
    else:
        notes.append(f"rating below {g['rating_min']:g}" if rating else "no rating")
    return score, notes
