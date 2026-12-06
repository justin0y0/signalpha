"""First-party visit counting: how many people come, from where, to which pages.

Until 2026-11 the only number the site could show its owner was the Pro waitlist. This
is the smallest thing that answers "is anyone here": the page sends a beacon on each
route change with the path, the referring site (host only), any utm_source, the screen
width bucket and the UI language, plus a random visitor id it keeps in localStorage.
No cookies, no IP address stored, nothing that names a person. Crawlers are dropped.

Since 2026-12-06 the page sends the beacon only after it sees a person (mouse move, tap,
key, wheel), and marks it human. Before that, ~95% of "visitors" were headless Chrome from
Microsoft Azure and a colo network, one view each, no referrer; those rows have human NULL
and the panel leaves them out unless asked for all hits.
"""
from __future__ import annotations

import os
import re
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.db.session import get_db

router = APIRouter(tags=["traffic"])
_BOT = re.compile(r"bot|crawl|spider|slurp|preview|headless|lighthouse|monitor|curl|python|httpx|wget", re.I)


class Hit(BaseModel):
    path: str = Field(max_length=200)
    ref: str | None = Field(default=None, max_length=500)
    vid: str = Field(max_length=40)
    utm: str | None = Field(default=None, max_length=60)
    w: int | None = None
    lang: str | None = Field(default=None, max_length=8)
    h: bool = False


@router.post("/t", status_code=204, include_in_schema=False)
def hit(body: Hit, request: Request, db: Session = Depends(get_db)):
    if _BOT.search(request.headers.get("user-agent", "")):
        return
    host = None
    if body.ref:
        try:
            host = (urlparse(body.ref).hostname or "").lower().removeprefix("www.") or None
        except ValueError:
            host = None
    if host == "signalpha.app":
        host = None
    path = re.sub(r"[?#].*$", "", body.path)[:200]
    device = None if body.w is None else "phone" if body.w < 640 else "tablet" if body.w < 1024 else "desktop"
    db.execute(text("""INSERT INTO page_views (path, ref_host, utm, vid, device, lang, human)
                       VALUES (:p, :r, :u, :v, :d, :l, :h)"""),
               {"h": body.h, "p": path, "r": host, "u": (body.utm or None), "v": body.vid[:40], "d": device, "l": (body.lang or "")[:8] or None})
    db.commit()


def _admin(tok: str) -> None:
    want = os.getenv("ADMIN_TOKEN", "").strip()
    if not want or tok != want:
        raise HTTPException(401, "unauthorized")


@router.get("/admin/traffic", include_in_schema=False)
def traffic(days: int = 30, all: bool = False, x_admin_token: str = Header(default=""), db: Session = Depends(get_db)):
    _admin(x_admin_token)
    days = max(1, min(days, 365))
    who = "" if all else " AND human"
    q = lambda sql: [dict(r) for r in db.execute(text(sql.replace("{who}", who)), {"d": days}).mappings()]  # noqa: E731
    daily = q("""SELECT (at AT TIME ZONE 'America/New_York')::date AS day, count(DISTINCT vid) AS visitors, count(*) AS views
                 FROM page_views WHERE at > now() - make_interval(days => :d){who} GROUP BY 1 ORDER BY 1""")
    for r in daily:
        r["day"] = str(r["day"])
    signups = q("""SELECT (created_at AT TIME ZONE 'America/New_York')::date AS day, count(*) AS n FROM platform_users
                   WHERE created_at > now() - make_interval(days => :d) GROUP BY 1 ORDER BY 1""")
    for r in signups:
        r["day"] = str(r["day"])
    return {
        "days": days, "all": all,
        "totals": q("""SELECT count(DISTINCT vid) AS visitors, count(*) AS views,
                              (SELECT count(*) FROM platform_users) AS users,
                              (SELECT count(*) FROM platform_users WHERE verified) AS verified,
                              (SELECT count(*) FROM pro_waitlist) AS waitlist,
                              (SELECT count(DISTINCT vid) FROM page_views WHERE at > now() - make_interval(days => :d)) AS raw_visitors
                       FROM page_views WHERE at > now() - make_interval(days => :d){who}""")[0],
        "daily": daily, "signups": signups,
        "pages": q("""SELECT regexp_replace(path, '^/predict/.*', '/predict/*') AS path, count(*) AS views, count(DISTINCT vid) AS visitors
                      FROM page_views WHERE at > now() - make_interval(days => :d){who} GROUP BY 1 ORDER BY 2 DESC LIMIT 20"""),
        "stocks": q("""SELECT path, count(DISTINCT vid) AS visitors FROM page_views WHERE path LIKE '/predict/%'
                       AND at > now() - make_interval(days => :d){who} GROUP BY 1 ORDER BY 2 DESC LIMIT 15"""),
        "referrers": q("""SELECT COALESCE(ref_host, '(direct)') AS source, count(DISTINCT vid) AS visitors
                          FROM page_views WHERE at > now() - make_interval(days => :d){who} GROUP BY 1 ORDER BY 2 DESC LIMIT 15"""),
        "campaigns": q("""SELECT utm, count(DISTINCT vid) AS visitors FROM page_views WHERE utm IS NOT NULL
                          AND at > now() - make_interval(days => :d){who} GROUP BY 1 ORDER BY 2 DESC LIMIT 10"""),
        "devices": q("""SELECT COALESCE(device, '?') AS device, count(DISTINCT vid) AS visitors FROM page_views
                        WHERE at > now() - make_interval(days => :d){who} GROUP BY 1 ORDER BY 2 DESC"""),
    }


@router.get("/site/config", include_in_schema=False)
def site_config():
    """Links the owner sets in .env without a rebuild: the community invite (Discord or
    similar) and a public Telegram channel. Empty means the link is not shown."""
    return {"community_url": os.getenv("COMMUNITY_URL", "").strip() or None,
            "telegram_channel": os.getenv("TELEGRAM_CHANNEL_URL", "").strip() or None}
