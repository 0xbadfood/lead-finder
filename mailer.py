"""Send one email through the Zoho Mail API (OAuth, refresh token kept in .env)."""
import threading
import time

import httpx

import config

_lock = threading.Lock()
_token = {"value": None, "until": 0}
_account = {"id": None, "address": None}


class MailError(Exception):
    pass


def _problem(r):
    """Zoho's own words for a failure, without ever echoing a token."""
    try:
        body = r.json()
    except ValueError:
        return f"HTTP {r.status_code}"
    if isinstance(body, dict):
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        status = body.get("status") if isinstance(body.get("status"), dict) else {}
        for text in (data.get("moreInfo"), data.get("errorCode"), body.get("error"), status.get("description")):
            if text:
                return str(text)[:200]
    return f"HTTP {r.status_code}"


def _request(method, url, **kwargs):
    try:
        return httpx.request(method, url, timeout=kwargs.pop("timeout", 30), **kwargs)
    except httpx.HTTPError as e:
        raise MailError(f"Could not reach Zoho ({type(e).__name__})")


def access_token():
    with _lock:
        if _token["value"] and time.time() < _token["until"]:
            return _token["value"]
        r = _request("POST", f"https://accounts.zoho.{config.ZOHO_DC}/oauth/v2/token", data={
            "grant_type": "refresh_token", "client_id": config.ZOHO_CLIENT_ID,
            "client_secret": config.ZOHO_CLIENT_SECRET, "refresh_token": config.ZOHO_REFRESH_TOKEN})
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code != 200 or not body.get("access_token"):
            raise MailError("Zoho refused the saved login: " + str(body.get("error") or f"HTTP {r.status_code}")[:100])
        _token["value"] = body["access_token"]
        _token["until"] = time.time() + min(int(body.get("expires_in", 3600)), 3600) - 300
        return _token["value"]


def _headers():
    return {"Authorization": "Zoho-oauthtoken " + access_token(), "Accept": "application/json"}


def _api():
    return f"https://mail.zoho.{config.ZOHO_DC}/api/accounts"


def account():
    """(account id, address we send from). Looked up once, then remembered."""
    if _account["id"]:
        return _account["id"], _account["address"]
    r = _request("GET", _api(), headers=_headers())
    if r.status_code != 200:
        raise MailError("Zoho would not list the mailbox: " + _problem(r))
    rows = [a for a in r.json().get("data", []) if a.get("accountId")]
    rows.sort(key=lambda a: a.get("type") != "ZOHO_ACCOUNT")
    if config.ZOHO_ACCOUNT_ID:
        rows = [a for a in rows if str(a["accountId"]) == config.ZOHO_ACCOUNT_ID] or rows
    if not rows:
        raise MailError("The Zoho login has no mailbox.")
    _account["id"] = str(rows[0]["accountId"])
    _account["address"] = config.ZOHO_FROM or rows[0].get("primaryEmailAddress") or rows[0].get("mailboxAddress")
    if not _account["address"]:
        raise MailError("Could not tell which address the Zoho mailbox sends from. Set ZOHO_FROM.")
    return _account["id"], _account["address"]


def from_address():
    """The sending address if it is already known or configured (never makes a request)."""
    return _account["address"] or config.ZOHO_FROM


def send(to, subject, text, attachment=None):
    """Send a plain-text email. attachment is (file name, path) or None. Returns the from address."""
    account_id, sender = account()
    message = {"fromAddress": sender, "toAddress": to, "subject": subject, "content": text,
               "mailFormat": "plaintext", "encoding": "UTF-8"}
    if attachment:
        name, path = attachment
        with open(path, "rb") as f:
            r = _request("POST", f"{_api()}/{account_id}/messages/attachments", params={"fileName": name},
                         headers={**_headers(), "Content-Type": "application/octet-stream"}, content=f.read(), timeout=180)
        data = r.json().get("data") if r.status_code == 200 and r.headers.get("content-type", "").startswith("application/json") else None
        if isinstance(data, list):
            data = data[0] if data else None
        if not isinstance(data, dict) or not data.get("storeName"):
            raise MailError("Zoho did not accept the attachment: " + _problem(r))
        message["attachments"] = [{k: data[k] for k in ("storeName", "attachmentPath", "attachmentName") if k in data}]
    r = _request("POST", f"{_api()}/{account_id}/messages", json=message, headers=_headers(), timeout=60)
    ok = r.status_code == 200
    try:
        ok = ok and r.json().get("status", {}).get("code") == 200
    except ValueError:
        ok = False
    if not ok:
        raise MailError("Zoho did not send the email: " + _problem(r))
    return sender
