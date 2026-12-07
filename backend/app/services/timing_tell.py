"""Is this report scheduled later or earlier than the same quarter last year?

Johnson & So ("Time Will Tell", JFQA 2018), on Wall Street Horizon's calendar data: firms
that schedule a report later than expected go on to announce worse news, and the market
does not price the date until the report itself. S&P Global (2019) found the same for
companies that postpone a date they had already announced.

Checked on this site's own history before it went on a page (2026-12-07): every report
since 2008 dated against the same company's report nearest 364 days earlier, reaction
measured against that day's other reporters. Reports 8-14 days late did about half a
point worse; 8-14 days early, about half a point better; 15+ days either way showed
nothing (usually a changed fiscal calendar, not a choice). The live numbers are computed
by `stats()` and shown with their sample sizes. Small next to a typical ±5% reaction: a
tilt, not a call.

Revisions are logged from 2026-12-07 on (`calendar_revisions`), the stronger signal in
the literature; there is no history of them yet, so they are shown without a number.
"""
from __future__ import annotations

import json
import os
import time
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

OUT = Path(os.getenv("DATA_DIR", "/app/data")) / "timing_tell.json"
REVISIONS_DDL = """CREATE TABLE IF NOT EXISTS calendar_revisions (
    ticker TEXT NOT NULL, old_date DATE NOT NULL, new_date DATE NOT NULL, source TEXT,
    seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY (ticker, old_date, new_date))"""
BUCKETS = (("early_far", -45, -15), ("early", -14, -8), ("usual", -2, 2), ("late", 8, 14), ("late_far", 15, 45))
_cache: dict[str, Any] = {}

_PAIRS = """
    SELECT e.ticker, e.earnings_date AS d,
           (SELECT p.earnings_date FROM earnings_events p
             WHERE p.ticker = e.ticker AND p.earnings_date BETWEEN e.earnings_date - 409 AND e.earnings_date - 319
             ORDER BY abs((e.earnings_date - p.earnings_date) - 364) LIMIT 1) AS prev
    FROM earnings_events e"""


def bucket(days: int | None) -> str | None:
    if days is None:
        return None
    for name, lo, hi in BUCKETS:
        if lo <= days <= hi:
            return name
    return None


def compute(db: Session) -> dict[str, Any]:
    rows = db.execute(text(f"""
        WITH pairs AS ({_PAIRS}), j AS (
            SELECT (p.d - p.prev) - 364 AS late, o.actual_t1_close_return::float AS r,
                   COALESCE(o.reaction_date, o.earnings_date) AS rd
            FROM pairs p JOIN outcomes o ON o.ticker = p.ticker AND o.earnings_date = p.d
            WHERE p.prev IS NOT NULL AND o.actual_t1_close_return IS NOT NULL
              AND abs(o.actual_t1_close_return) < 1 AND o.earnings_date < CURRENT_DATE)
        SELECT late, r, r - avg(r) OVER (PARTITION BY rd) AS ar FROM j""")).all()
    agg: dict[str, list] = {b[0]: [] for b in BUCKETS}
    for late, r, ar in rows:
        b = bucket(int(late))
        if b and r == r and ar == ar:
            agg[b].append((r, ar))
    out = {}
    for name, xs in agg.items():
        n = len(xs)
        if n < 30:
            continue
        ars = [a for _, a in xs]
        m = sum(ars) / n
        sd = (sum((a - m) ** 2 for a in ars) / (n - 1)) ** 0.5
        out[name] = {"n": n, "excess": m, "t": m / (sd / n ** 0.5) if sd else None,
                     "fell": sum(1 for r, _ in xs if r < 0) / n}
    return {"computed": date.today().isoformat(), "reports": len(rows), "buckets": out}


def stats(db: Session) -> dict[str, Any]:
    """Bucket statistics, cached in memory and on disk for a week."""
    hit = _cache.get("v")
    if hit and time.time() - hit[0] < 86400:
        return hit[1]
    v = None
    try:
        if OUT.exists() and time.time() - OUT.stat().st_mtime < 7 * 86400:
            v = json.loads(OUT.read_text())
    except Exception:  # noqa: BLE001
        v = None
    if v is None:
        v = compute(db)
        try:
            OUT.write_text(json.dumps(v))
        except Exception:  # noqa: BLE001
            pass
    _cache["v"] = (time.time(), v)
    return v


def tell(db: Session, ticker: str, earnings_date: date) -> dict[str, Any] | None:
    prev = db.execute(text("""
        SELECT earnings_date FROM earnings_events
        WHERE ticker=:t AND earnings_date BETWEEN CAST(:d AS date) - 409 AND CAST(:d AS date) - 319
        ORDER BY abs((CAST(:d AS date) - earnings_date) - 364) LIMIT 1"""), {"t": ticker, "d": earnings_date}).scalar()
    db.execute(text(REVISIONS_DDL))
    rev = db.execute(text("""SELECT old_date, seen_at FROM calendar_revisions WHERE ticker=:t AND new_date=:d
                             ORDER BY seen_at DESC LIMIT 1"""), {"t": ticker, "d": earnings_date}).first()
    if prev is None and rev is None:
        return None
    late = (earnings_date - prev).days - 364 if prev else None
    b = bucket(late)
    st = (stats(db).get("buckets") or {}).get(b) if b in ("early", "late") else None
    return {"days_vs_last_year": late, "last_year": str(prev) if prev else None, "bucket": b, "history": st,
            "revised_from": str(rev[0]) if rev else None, "revised_seen": rev[1].date().isoformat() if rev else None}


def log_revision(db: Session, ticker: str, old: date, new: date, source: str) -> None:
    db.execute(text(REVISIONS_DDL))
    db.execute(text("""INSERT INTO calendar_revisions (ticker, old_date, new_date, source) VALUES (:t, :o, :n, :s)
                       ON CONFLICT DO NOTHING"""), {"t": ticker, "o": old, "n": new, "s": source})
