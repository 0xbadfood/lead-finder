"""Reel packs (2026-12-23): our campaign reels move between machines as one zip each way.

    pack.zip = manifest.json + <slug>.mp4 (the WhatsApp-size copy, at most 16 MB) + <slug>.jpg (its poster)
    manifest.json = {"version": 1, "reels": [{"slug", "category", "title", "made_for", "lang", "share_url",
                                               "note", "seconds"}]}

Import adds a reel or updates the one with the same slug (importing the same pack twice changes nothing). Export
writes the same format, so a pack can go back to spark or to a second lead box. The files live in MEDIA_DIR as
reel-<slug>.mp4 / reel-<slug>.jpg, outside the drafts' attachment quota."""
from __future__ import annotations

import io
import json
import re
import zipfile

import config
import db

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,79}$")
VIDEO_MAX = 16 * 1024 * 1024           # WhatsApp's cap for a template's video header
POSTER_MAX = 1024 * 1024
PACK_MAX = 400 * 1024 * 1024


class PackError(Exception):
    pass


def _is_mp4(b: bytes) -> bool:
    return b[4:8] == b"ftyp"


def _is_jpg(b: bytes) -> bool:
    return b[:3] == b"\xff\xd8\xff"


def _https(url: str) -> bool:
    return bool(re.fullmatch(r"https://[A-Za-z0-9.-]+\.[a-z]{2,}(/[^\s<>\"'`]*)?", url or "")) and len(url) <= 500


def read(data: bytes) -> list[dict]:
    """The pack's reels, checked; raises PackError with a plain reason."""
    if len(data) > PACK_MAX:
        raise PackError("That pack is too large (over 400 MB).")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        m = json.loads(z.read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, ValueError):
        raise PackError("That is not a reel pack: a zip with manifest.json inside.")
    if m.get("version") != 1 or not isinstance(m.get("reels"), list) or not m["reels"]:
        raise PackError("The pack's manifest has no reels (or a version this Lead Finder doesn't know).")
    names = set(z.namelist())
    out = []
    for r in m["reels"]:
        slug = str(r.get("slug", ""))
        if not SLUG_RE.match(slug):
            raise PackError(f"A reel in the pack has a bad name: {slug[:40]!r}.")
        cat = " ".join(str(r.get("category", "")).split())[:80]
        if not cat:
            raise PackError(f"{slug}: no category.")
        if not _https(str(r.get("share_url", ""))):
            raise PackError(f"{slug}: the share link must be a full https link.")
        for f, test, cap in ((f"{slug}.mp4", _is_mp4, VIDEO_MAX), (f"{slug}.jpg", _is_jpg, POSTER_MAX)):
            if f not in names:
                raise PackError(f"{slug}: {f} is missing from the pack.")
            info = z.getinfo(f)
            if info.file_size > cap:
                raise PackError(f"{slug}: {f} is {info.file_size // 1048576} MB; the limit is {cap // 1048576} MB.")
            if not test(z.read(f)[:16]):
                raise PackError(f"{slug}: {f} is not a real {'MP4' if f.endswith('mp4') else 'JPEG'}.")
        out.append({"slug": slug, "category": cat, "title": " ".join(str(r.get("title", "")).split())[:120],
                    "made_for": " ".join(str(r.get("made_for", "")).split())[:80],
                    "lang": str(r.get("lang", ""))[:12], "share_url": r["share_url"],
                    "note": " ".join(str(r.get("note", "")).split())[:200],
                    "seconds": float(r["seconds"]) if isinstance(r.get("seconds"), (int, float)) else None})
    return out


def import_pack(data: bytes, user_id: int | None) -> tuple[int, int]:
    """(added, updated)."""
    reels = read(data)
    z = zipfile.ZipFile(io.BytesIO(data))
    config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    added = updated = 0
    with db.connect() as c:
        for r in reels:
            for ext in ("mp4", "jpg"):
                dst = config.MEDIA_DIR / f"reel-{r['slug']}.{ext}"
                tmp = dst.with_suffix(f".{ext}.part")
                tmp.write_bytes(z.read(f"{r['slug']}.{ext}"))
                tmp.chmod(0o600)
                tmp.replace(dst)
            known = c.execute("SELECT category FROM leads WHERE category=? COLLATE NOCASE UNION ALL "
                              "SELECT category FROM reels WHERE category=? COLLATE NOCASE LIMIT 1",
                              (r["category"], r["category"])).fetchone()
            cat = known[0].strip() if known else r["category"]          # keep the spelling already in use
            vals = (cat, r["share_url"], r["note"], r["title"], r["made_for"], r["lang"],
                    f"reel-{r['slug']}.mp4", f"reel-{r['slug']}.jpg", r["seconds"])
            if c.execute("SELECT 1 FROM reels WHERE slug=?", (r["slug"],)).fetchone():
                c.execute("UPDATE reels SET category=?, url=?, note=?, title=?, made_for=?, lang=?, video=?, poster=?, "
                          "seconds=? WHERE slug=?", (*vals, r["slug"]))
                updated += 1
            else:
                c.execute("INSERT INTO reels(category, url, note, title, made_for, lang, video, poster, seconds, slug, "
                          "user_id, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (*vals, r["slug"], user_id, db.now()))
                added += 1
    return added, updated


def export_pack(category: str = "") -> bytes:
    """Every imported reel (or one category's) as a pack."""
    with db.connect() as c:
        q = "SELECT * FROM reels WHERE slug IS NOT NULL" + (" AND category=? COLLATE NOCASE" if category else "") + " ORDER BY id"
        rows = c.execute(q, (category,) if category else ()).fetchall()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:       # videos are compressed already
        reels = []
        for r in rows:
            v, p = config.MEDIA_DIR / (r["video"] or ""), config.MEDIA_DIR / (r["poster"] or "")
            if not (v.is_file() and p.is_file()):
                continue
            z.write(v, f"{r['slug']}.mp4")
            z.write(p, f"{r['slug']}.jpg")
            reels.append({"slug": r["slug"], "category": r["category"], "title": r["title"], "made_for": r["made_for"],
                          "lang": r["lang"], "share_url": r["url"], "note": r["note"], "seconds": r["seconds"]})
        z.writestr("manifest.json", json.dumps({"version": 1, "reels": reels}, ensure_ascii=False, indent=1))
    return buf.getvalue()
