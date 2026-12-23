"""Settings. Secrets come from the environment or the git-ignored .env file."""
import json
import os
import secrets
from pathlib import Path

BASE = Path(__file__).resolve().parent
ENV_PATH = BASE / ".env"
DB_PATH = Path(os.environ.get("LEADFINDER_DB", BASE / "leadfinder.db"))


def _load_env():
    if not ENV_PATH.exists():
        return
    for line in ENV_PATH.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _ensure(key, make):
    """Generate a value on first start and keep it in .env."""
    if os.environ.get(key):
        return
    value = make()
    with open(ENV_PATH, "a") as f:
        f.write(f"{key}={value}\n")
    os.chmod(ENV_PATH, 0o600)
    os.environ[key] = value


_load_env()
GOOGLE_PLACES_API_KEY = os.environ.get("GOOGLE_PLACES_API_KEY", "")
IG_USER_ID = os.environ.get("IG_USER_ID", "")
IG_ACCESS_TOKEN = os.environ.get("IG_ACCESS_TOKEN", "")
GRAPH_API_VERSION = os.environ.get("GRAPH_API_VERSION", "v21.0")
IG_TOKEN_EXPIRES = os.environ.get("IG_TOKEN_EXPIRES", "")  # YYYY-MM-DD, optional

INSTAGRAM_ENABLED = bool(IG_USER_ID and IG_ACCESS_TOKEN)


def _meta_file():
    """Instagram credentials kept in a shared Meta file (keys: ig_user_id, user_token)."""
    path = os.environ.get("LEADFINDER_META_JSON", str(Path.home() / ".config/advert-tv/meta.json"))
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# Showing a lead's Instagram profile on its page. This works from the Meta file alone and does not
# switch on Instagram scoring; that still needs IG_USER_ID and IG_ACCESS_TOKEN in .env.
_meta = _meta_file()
IG_VIEW_USER_ID = IG_USER_ID or str(_meta.get("ig_user_id") or "")
IG_VIEW_TOKEN = IG_ACCESS_TOKEN or str(_meta.get("user_token") or "")
INSTAGRAM_VIEW = bool(IG_VIEW_USER_ID and IG_VIEW_TOKEN)
IG_VIEW_CACHE_HOURS = 6     # Instagram's picture links stop working after a while, so keep this short
IG_VIEW_POSTS = 12

SESSION_DAYS = 30
LOGIN_MAX_FAILS = 5          # per IP address and per username
LOGIN_LOCK_SECONDS = 300

# Money and quota rules
PLACES_CACHE_DAYS = 30
PROFILE_CACHE_DAYS = 7
DAILY_CAPS = {
    "places": int(os.environ.get("DAILY_CAP_PLACES", 60)),
    "instagram": int(os.environ.get("DAILY_CAP_INSTAGRAM", 150)),
    "website": int(os.environ.get("DAILY_CAP_WEBSITE", 500)),
    "email": int(os.environ.get("DAILY_CAP_EMAIL", 150)),
}

# Scoring thresholds: tune here.
SCORING = {
    "followers_min": 500,
    "followers_max": 20000,
    "followers_points": 30,
    "fresh_days": 21,
    "fresh_points": 25,
    "engagement_low": 1.0,
    "engagement_high": 5.0,
    "engagement_points": 20,
    "engagement_points_above": 10,
    "max_reels": 2,
    "reels_points": 15,
    "phone_points": 10,
    "recent_posts": 12,
}

# Used while Instagram is switched off (no IG credentials): Google data only.
GOOGLE_SCORING = {
    "phone_points": 30,
    "handle_points": 30,       # an Instagram page was found, so a reel can be made from it
    "reviews_min": 5,          # a real, running shop...
    "reviews_max": 500,        # ...but still a small one
    "reviews_points": 20,
    "rating_min": 4.0,
    "rating_points": 20,
}

# Google Places pricing, used only for the cost estimate shown to admins. Our searches ask for phone,
# website and rating, which puts them in the "Text Search Enterprise" price band.
# Standard price list: 1,000 free calls a month, then 35 USD per 1,000.
# India billing accounts: 7,000 free calls a month, then 10.50 USD per 1,000.
GOOGLE_FREE_CALLS_PER_MONTH = int(os.environ.get("GOOGLE_FREE_CALLS_PER_MONTH", 1000))
GOOGLE_PRICE_PER_1000_USD = float(os.environ.get("GOOGLE_PRICE_PER_1000_USD", 35.0))

DEFAULT_USER_GOOGLE_LIMIT = 6   # Google calls a day for a member given search access (a search is 1-3)

# WhatsApp: the app only opens a chat with the message typed in; the person presses Send themselves.
WHATSAPP_TEMPLATE = os.environ.get(
    "LEADFINDER_WHATSAPP_TEMPLATE",
    "Hi! This is {me} from Adtwist. I came across {business} and really liked what you are doing. "
    "We would like to make a free ad for {business}. Can I share the details here?",
)
# Email through the Zoho Mail API. All three keys are needed; the data centre is the ending of your Zoho address
# (in, com, eu, com.au, jp ...).
ZOHO_CLIENT_ID = os.environ.get("ZOHO_CLIENT_ID", "")
ZOHO_CLIENT_SECRET = os.environ.get("ZOHO_CLIENT_SECRET", "")
ZOHO_REFRESH_TOKEN = os.environ.get("ZOHO_REFRESH_TOKEN", "")
ZOHO_DC = os.environ.get("ZOHO_DC", "in").strip().lstrip(".") or "in"
ZOHO_FROM = os.environ.get("ZOHO_FROM", "").strip()            # optional: defaults to the mailbox's main address
ZOHO_ACCOUNT_ID = os.environ.get("ZOHO_ACCOUNT_ID", "").strip()  # optional: looked up when empty
ZOHO_ENABLED = bool(ZOHO_CLIENT_ID and ZOHO_CLIENT_SECRET and ZOHO_REFRESH_TOKEN)
EMAIL_DAILY_PER_USER = int(os.environ.get("EMAIL_DAILY_PER_USER", 30))
EMAIL_SUBJECT = os.environ.get("LEADFINDER_EMAIL_SUBJECT", "A free ad for {business}")

# Photos and videos attached to drafts. Kept next to the database, served only to signed-in users.
MEDIA_DIR = Path(os.environ.get("LEADFINDER_MEDIA", DB_PATH.parent / "media"))
MEDIA_MAX_BYTES = {"photo": 5 * 1024 * 1024, "video": 16 * 1024 * 1024}   # 16 MB keeps a video sendable on WhatsApp
MEDIA_TOTAL_BYTES = 1024 * 1024 * 1024

# Used only for leads saved before we stored Google's international number: country at the end of the address.
COUNTRY_CODES = {"india": "91", "usa": "1", "united states": "1", "canada": "1", "uk": "44",
                 "united kingdom": "44", "australia": "61", "uae": "971", "united arab emirates": "971"}
DEFAULT_COUNTRY = os.environ.get("LEADFINDER_DEFAULT_COUNTRY", "India")  # for leads typed in by hand

STATUSES = ["new", "contacted", "replied", "not interested", "skip"]

# Names containing these words are tagged "trade" (manufacturer, wholesaler, studio).
TRADE_KEYWORDS = [
    "manufacturer", "manufacturers", "manufacturing", "wholesale", "wholesaler",
    "wholesalers", "supplier", "suppliers", "factory", "exporter", "exporters",
    "industries", "workshop", "workshops", "academy", "classes",
]

# A "website" on one of these hosts is a social or link page, not the shop's own site.
SOCIAL_HOSTS = (
    "instagram.com", "facebook.com", "fb.com", "wa.me", "whatsapp.com", "youtube.com", "youtu.be",
    "x.com", "twitter.com", "linkedin.com", "t.me",
    "linktr.ee", "beacons.ai", "bio.link", "linkin.bio", "taplink.cc", "lnk.bio", "bio.site",
)

NON_PROFILE_PATHS = {
    "p", "reel", "reels", "explore", "accounts", "stories", "tv", "share", "sharer",
    "direct", "about", "developer", "legal", "whatsapp", "instagram", "facebook", "meta", "invites",
}
LINK_PAGE_HOSTS = ("linktr.ee", "beacons.ai", "bio.link", "linkin.bio", "taplink.cc", "lnk.bio", "bio.site")

# Campaign sends (campaign.py, 2026-12-23): the portal decides which reels may go out and gives each lead its code;
# this box sends them from the campaign WhatsApp number with the approved marketing template.
PORTAL_URL = os.environ.get("PORTAL_URL", "https://adtwist.ai").strip()
PORTAL_CAMPAIGN_KEY = os.environ.get("PORTAL_CAMPAIGN_KEY", "").strip()
CAMPAIGN_PERCENT = int(os.environ.get("CAMPAIGN_PERCENT", 50))        # the New Year offer; the portal allows 50 at most
CAMPAIGN_DAYS = int(os.environ.get("CAMPAIGN_DAYS", 14))              # the code's last day; the portal allows 30 at most
CAMPAIGN_DAILY_SENDS = int(os.environ.get("CAMPAIGN_DAILY_SENDS", 50))
WA_TOKEN = os.environ.get("WA_TOKEN", "").strip()                    # the campaign number's access token (never the login number)
WA_PHONE_ID = os.environ.get("WA_PHONE_ID", "").strip()
WA_TEMPLATE = os.environ.get("WA_TEMPLATE", "").strip()              # the approved template's name
WA_TEMPLATE_LANG = os.environ.get("WA_TEMPLATE_LANG", "en").strip()
# The template's body values in order ({{1}}, {{2}} ...): business, code, percent, until, me
WA_BODY_PARAMS = [p.strip() for p in os.environ.get("WA_BODY_PARAMS", "business,code,percent,until").split(",") if p.strip()]
# Its buttons in order: copy_code (the lead's code), url (the link ends in the reel's slug: https://adtwist.ai/watch/{{1}})
WA_BUTTONS = [p.strip() for p in os.environ.get("WA_BUTTONS", "copy_code,url").split(",") if p.strip()]
CAMPAIGN_DAILY_PER_USER = int(os.environ.get("CAMPAIGN_DAILY_PER_USER", 25))   # new chats a person opens a day
# The campaign message (user, 2026-12-23): fixed text, only the reel's link and the lead's own code change. The percent
# is the same setting the code is made with, so the message and the checkout always agree. Values: {link} {code}
# {percent} {until} {business} {me} {title}
CAMPAIGN_MESSAGE = os.environ.get("CAMPAIGN_MESSAGE", (
    "🚀 What if your next scroll-stopping video ad could be made using just your website?\n\n"
    "No shoots. No actors. No editors.\n\n"
    "🎬 See what Adtwist AI can create:\n{link}\n\n"
    "🎉 New Year Offer: *{percent}% OFF* on adtwist.ai\n"
    "Promo Code: {code}\n\n"
    "📲 Download our Android app:\nhttps://play.google.com/store/apps/details?id=com.toystech.adtwist\n\n"
    "🌐 https://adtwist.ai"
)).replace("\\n", "\n")
