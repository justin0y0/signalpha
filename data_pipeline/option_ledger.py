"""Point-in-time option snapshots around earnings, append-only.

Why this exists (2026-12-07 audit)
----------------------------------
The site's "implied move" was the price of the first expiry on or after the reaction
session divided by spot. For ~80% of reports that expiry was 1-8 weeks away, so the
number carried weeks of ordinary volatility: median 9.6% against a median realised
reaction of 4.4%. And the 16:30 feature job rewrote it every day, including the day of
a pre-market report, so for those reports the stored value was the post-report, crushed
price (median 0.68x the value sealed into the Arena before the open). Nothing was kept
from one day to the next, so the record that was supposed to compound -- what options
priced before each report -- did not exist.

What this job does instead (weekdays 15:30 ET, while option quotes are live)
---------------------------------------------------------------------------
* `pre`  -- every report in the next 10 days that has not happened yet: spot, the
  at-the-money call and put of the first expiry spanning the report (bid, ask, last,
  IV), the same for the last expiry before it, and a near-the-money slice of both
  chains. One row per report per day, never updated.
* `post` -- on the reaction session, the same contract as the last `pre` row, so the
  straddle can be marked at real bid/ask: bought at the ask before, sold at the bid
  after (and the reverse for selling it).
* `event_move` -- what options price for the report alone. Total variance to expiry is
  ordinary variance plus the event's; ordinary variance comes from the expiry before the
  report when there is one (>= 2 sessions), otherwise from the stock's recent realised
  volatility. `quality` says how much to trust it: when ordinary days dominate the
  premium, the subtraction is mostly noise and the value is not published.

The site reads `price_features.expected_move_pct`; this job writes event_move there
(or NULL when quality is poor), so every page, the Arena's options forecaster and the
alerts use the earnings-only number from 2026-12-07 on.

Quotes come from Yahoo through yfinance (15-minute delayed). They are kept for research
on this site; raw quotes are not republished.
"""
from __future__ import annotations

import json
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import text

from backend.app.db.session import SessionLocal

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")
K = math.sqrt(2.0 / math.pi)  # E|X| / sd for a normal move: an ATM straddle ~ K * sd * spot
AHEAD_DAYS = 10
MAX_EVENTS = 700

DDL = """
CREATE TABLE IF NOT EXISTS option_snaps (
    id            BIGSERIAL PRIMARY KEY,
    ticker        TEXT NOT NULL,
    earnings_date DATE NOT NULL,
    report_time   TEXT,
    phase         TEXT NOT NULL,
    cap_day       DATE NOT NULL,
    captured_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    spot          REAL,
    expiry        DATE,
    strike        REAL,
    sessions      INT,
    call_bid REAL, call_ask REAL, call_last REAL, call_iv REAL,
    put_bid  REAL, put_ask  REAL, put_last  REAL, put_iv  REAL,
    quoted        BOOLEAN,
    straddle_mid  REAL,
    raw_move      REAL,
    pre_expiry    DATE,
    pre_sessions  INT,
    pre_mid       REAL,
    diffusive_vol REAL,
    diffusive_src TEXT,
    event_move    REAL,
    quality       TEXT,
    chain         JSONB,
    source        TEXT,
    UNIQUE (ticker, earnings_date, phase, cap_day)
)"""
MIGRATE = "ALTER TABLE option_snaps ADD COLUMN IF NOT EXISTS source TEXT"


def sessions_between(a: date, b: date) -> int:
    """Weekdays d with a < d <= b (exchange holidays ignored)."""
    if b <= a:
        return 0
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def next_session(d: date) -> date:
    n = d + timedelta(days=1)
    while n.weekday() >= 5:
        n += timedelta(days=1)
    return n


def prev_session(d: date) -> date:
    n = d - timedelta(days=1)
    while n.weekday() >= 5:
        n -= timedelta(days=1)
    return n


def reaction_session(earnings_date: date, report_time: str | None) -> date:
    """The session that trades the report: same day before/during the open, else the next."""
    if (report_time or "").upper() in ("BMO", "DMH"):
        return earnings_date if earnings_date.weekday() < 5 else next_session(earnings_date)
    return next_session(earnings_date)


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _leg(row) -> dict[str, float | None]:
    bid, ask = _f(row.get("bid")), _f(row.get("ask"))
    iv = _f(row.get("impliedVolatility"))
    return {"bid": bid, "ask": ask, "last": _f(row.get("lastPrice")),
            "iv": iv if iv is not None and 0.01 < iv < 5 else None}


def _two_sided(leg: dict) -> bool:
    return bool(leg["bid"] and leg["ask"] and leg["bid"] > 0 and leg["ask"] >= leg["bid"])


def _mid(leg: dict) -> float | None:
    if _two_sided(leg):
        return (leg["bid"] + leg["ask"]) / 2
    return leg["last"] if leg["last"] and leg["last"] > 0 else None


def atm(chain, spot: float, strike: float | None = None) -> dict[str, Any] | None:
    """Call and put at one strike: `strike` if given, else the listed strike nearest spot."""
    calls, puts = chain.calls, chain.puts
    if calls.empty or puts.empty:
        return None
    common = sorted(set(calls["strike"].astype(float)) & set(puts["strike"].astype(float)))
    if not common:
        return None
    k = strike if strike is not None else min(common, key=lambda s: abs(s - spot))
    if k not in common:
        return None
    c = _leg(calls[calls["strike"].astype(float) == k].iloc[0])
    p = _leg(puts[puts["strike"].astype(float) == k].iloc[0])
    cm, pm = _mid(c), _mid(p)
    return {"strike": float(k), "call": c, "put": p, "quoted": _two_sided(c) and _two_sided(p),
            "mid": (cm + pm) if cm is not None and pm is not None else None}


def _slice(chain, spot: float, n: int = 5) -> list[dict]:
    out = []
    for kind, frame in (("C", chain.calls), ("P", chain.puts)):
        if frame.empty:
            continue
        f = frame.assign(_d=(frame["strike"].astype(float) - spot).abs()).nsmallest(2 * n, "_d")
        for _, r in f.iterrows():
            out.append({"k": _f(r.get("strike")), "t": kind, "b": _f(r.get("bid")), "a": _f(r.get("ask")),
                        "l": _f(r.get("lastPrice")), "iv": _f(r.get("impliedVolatility")),
                        "v": _f(r.get("volume")), "oi": _f(r.get("openInterest"))})
    return out


def realised_daily_vol(tk) -> float | None:
    """Ordinary daily volatility from the last ~40 sessions, the two largest moves dropped
    (a past report or a one-off would otherwise be counted as ordinary)."""
    try:
        h = tk.history(period="3mo", auto_adjust=False)
    except Exception:  # noqa: BLE001
        return None
    if h is None or len(h) < 25:
        return None
    r = np.log(h["Close"].astype(float)).diff().dropna().tail(40)
    r = r[r.abs() < r.abs().nlargest(2).min()] if len(r) > 10 else r
    sd = float(r.std())
    return sd if math.isfinite(sd) and sd > 0 else None


def event_move(raw_move: float, sessions: int, daily_vol: float | None) -> tuple[float | None, float | None]:
    """(earnings-only expected |move|, share of the straddle's variance that is ordinary days)."""
    if not raw_move or raw_move <= 0:
        return None, None
    total = (raw_move / K) ** 2
    ordinary = (daily_vol ** 2) * max(sessions, 0) if daily_vol else 0.0
    share = min(1.0, ordinary / total) if total > 0 else None
    jump = total - ordinary
    if jump <= 0:
        return None, share
    return K * math.sqrt(jump), share


def grade(sessions: int, share: float | None, src: str | None, ev: float | None) -> str:
    if ev is None:
        return "none"
    if sessions <= 2 or (share is not None and share < 0.35):
        return "good"
    if share is not None and share < 0.65 and src == "options":
        return "fair"
    if share is not None and share < 0.5:
        return "fair"
    return "poor"


class YahooSource:
    name = "yahoo"

    def __init__(self, yf, ticker: str):
        self.tk = yf.Ticker(ticker)

    def expiries(self) -> list[date]:
        return [date.fromisoformat(e) for e in (getattr(self.tk, "options", None) or [])]

    def spot(self) -> float | None:
        info = self.tk.fast_info or {}
        return _f(info.get("lastPrice") or info.get("last_price"))

    def chain(self, expiry: date):
        return self.tk.option_chain(expiry.isoformat())

    def daily_vol(self) -> float | None:
        return realised_daily_vol(self.tk)


def measure(yf, ticker: str, earnings_date: date, report_time: str | None, today: date) -> dict[str, Any] | None:
    return measure_with(YahooSource(yf, ticker), earnings_date, report_time, today)


def measure_with(src, earnings_date: date, report_time: str | None, today: date) -> dict[str, Any] | None:
    expiries = src.expiries()
    if not expiries:
        return None
    reacts = reaction_session(earnings_date, report_time)
    post = [e for e in expiries if e >= reacts]
    if not post:
        return None
    exp = post[0]
    pre = [e for e in expiries if today < e < reacts]
    spot = src.spot()
    if not spot or spot <= 0:
        return None
    ch = src.chain(exp)
    a = atm(ch, spot)
    if not a or not a["mid"]:
        return None
    n_post = sessions_between(today, exp)
    raw = a["mid"] / spot
    out: dict[str, Any] = {"spot": spot, "expiry": exp, "strike": a["strike"], "sessions": n_post,
                           "call": a["call"], "put": a["put"], "quoted": a["quoted"], "straddle_mid": a["mid"],
                           "raw_move": raw, "pre_expiry": None, "pre_sessions": None, "pre_mid": None}
    chain_slice = {"post": _slice(ch, spot)}
    daily = None
    if pre:
        pe = pre[-1]
        n_pre = sessions_between(today, pe)
        if n_pre >= 2:
            pch = src.chain(pe)
            pa = atm(pch, spot)
            if pa and pa["mid"] and pa["quoted"]:  # a stale last trade is no measure of ordinary vol
                daily = (pa["mid"] / spot) / K / math.sqrt(n_pre)
                out.update({"pre_expiry": pe, "pre_sessions": n_pre, "pre_mid": pa["mid"]})
                chain_slice["pre"] = _slice(pch, spot)
    if daily is None and n_post > 2:
        daily, dsrc = src.daily_vol(), "realised"
    else:
        dsrc = "options" if daily is not None else None
    ev, share = event_move(raw, n_post, daily)
    q = grade(n_post, share, dsrc, ev)
    if raw > 0.6:
        q = "poor"  # a straddle at 60% of spot is a stale or broken chain, not a forecast
    elif not a["quoted"] and q == "good":
        q = "fair"  # priced off last trades
    if src.name != "yahoo" and q == "good":
        q = "fair"  # indicative quotes: fine for a mid, not for a spread
    out.update({"diffusive_vol": daily, "diffusive_src": dsrc, "event_move": ev, "quality": q, "chain": chain_slice,
                "source": src.name})
    return out


class _Chain:
    def __init__(self, calls, puts):
        self.calls, self.puts = calls, puts


def _alpaca_get(h: dict, url: str, params: dict) -> dict:
    import time as _t

    import httpx
    for attempt in range(4):
        try:
            r = httpx.get(url, headers=h, params=params, timeout=30)
        except Exception:  # noqa: BLE001
            _t.sleep(2 + 2 * attempt)
            continue
        if r.status_code == 429:
            _t.sleep(10)
            continue
        return r.json() if r.status_code == 200 else {}
    return {}


class AlpacaSource:
    """Fallback when Yahoo refuses (its options endpoint needs a crumb it rate-limits).
    Alpaca's free 'indicative' option feed: mids are usable, the bid/ask is not the real
    NBBO, so rows from here are tagged and left out of any spread-based P&L."""
    name = "alpaca_indicative"
    BASE = "https://data.alpaca.markets"

    def __init__(self, h: dict, ticker: str, spot: float | None, daily: float | None, horizon: date):
        self.h, self.t, self._spot, self._daily = h, ticker, spot, daily
        self.root = ticker.replace("-", ".")
        self._by: dict[date, list] = {}
        token, rows = None, {}
        lo, hi = ((spot or 0) * 0.85, (spot or 0) * 1.15) if spot else (None, None)
        for _ in range(10):
            p = {"feed": "indicative", "limit": 1000, "expiration_date_lte": horizon.isoformat()}
            if lo:
                p.update({"strike_price_gte": round(lo, 2), "strike_price_lte": round(hi, 2)})
            if token:
                p["page_token"] = token
            body = _alpaca_get(h, f"{self.BASE}/v1beta1/options/snapshots/{self.root}", p)
            rows.update(body.get("snapshots") or {})
            token = body.get("next_page_token")
            if not token:
                break
        for sym, v in rows.items():
            tail = sym[-15:]
            try:
                exp = datetime.strptime(tail[:6], "%y%m%d").date()
                kind, strike = tail[6], int(tail[7:]) / 1000
            except ValueError:
                continue
            q, tr = v.get("latestQuote") or {}, v.get("latestTrade") or {}
            self._by.setdefault(exp, []).append({"kind": kind, "strike": strike, "bid": q.get("bp"), "ask": q.get("ap"),
                                                 "lastPrice": tr.get("p"), "impliedVolatility": v.get("impliedVolatility"),
                                                 "volume": None, "openInterest": None})

    def expiries(self) -> list[date]:
        return sorted(self._by)

    def spot(self) -> float | None:
        return self._spot

    def chain(self, expiry: date):
        import pandas as pd
        rows = self._by.get(expiry) or []
        cols = ["strike", "bid", "ask", "lastPrice", "impliedVolatility", "volume", "openInterest"]
        calls = pd.DataFrame([r for r in rows if r["kind"] == "C"], columns=["kind"] + cols).drop(columns="kind")
        puts = pd.DataFrame([r for r in rows if r["kind"] == "P"], columns=["kind"] + cols).drop(columns="kind")
        return _Chain(calls.sort_values("strike").reset_index(drop=True), puts.sort_values("strike").reset_index(drop=True))

    def daily_vol(self) -> float | None:
        return self._daily


def alpaca_context(h: dict, tickers: list[str]) -> tuple[dict[str, float], dict[str, float]]:
    """Spot (IEX last trade) and ordinary daily vol (last ~40 sessions, two largest moves
    dropped) for many tickers in a few batched calls."""
    import pandas as pd
    spots, vols = {}, {}
    start = (datetime.now(ET).date() - timedelta(days=90)).isoformat()
    for i in range(0, len(tickers), 100):
        batch = [t.replace("-", ".") for t in tickers[i:i + 100]]
        snap = _alpaca_get(h, f"{AlpacaSource.BASE}/v2/stocks/snapshots", {"symbols": ",".join(batch), "feed": "iex"})
        for sym, v in (snap or {}).items():
            px = _f(((v or {}).get("latestTrade") or {}).get("p"))
            if px:
                spots[sym.replace(".", "-")] = px
        token, bars = None, {}
        for _ in range(20):
            p = {"symbols": ",".join(batch), "timeframe": "1Day", "start": start, "adjustment": "raw", "feed": "sip",
                 "limit": 10000}
            if token:
                p["page_token"] = token
            body = _alpaca_get(h, f"{AlpacaSource.BASE}/v2/stocks/bars", p)
            for sym, bl in (body.get("bars") or {}).items():
                bars.setdefault(sym, []).extend(bl)
            token = body.get("next_page_token")
            if not token:
                break
        for sym, bl in bars.items():
            c = pd.Series([b["c"] for b in bl], dtype=float)
            r = np.log(c).diff().dropna().tail(40)
            if len(r) < 20:
                continue
            r = r[r.abs() < r.abs().nlargest(2).min()]
            sd = float(r.std())
            if math.isfinite(sd) and sd > 0:
                vols[sym.replace(".", "-")] = sd
    return spots, vols


def requote_alpaca(h: dict, ticker: str, expiry: date, strike: float, spot: float | None) -> dict[str, Any] | None:
    root = ticker.replace("-", ".")
    syms = [f"{root.replace('.', '')}{expiry:%y%m%d}{k}{int(round(strike * 1000)):08d}" for k in "CP"]
    body = _alpaca_get(h, f"{AlpacaSource.BASE}/v1beta1/options/snapshots", {"symbols": ",".join(syms), "feed": "indicative"})
    snaps = body.get("snapshots") or {}
    legs = []
    for sym in syms:
        v = snaps.get(sym) or {}
        q, tr = v.get("latestQuote") or {}, v.get("latestTrade") or {}
        legs.append({"bid": _f(q.get("bp")), "ask": _f(q.get("ap")), "last": _f(tr.get("p")), "iv": _f(v.get("impliedVolatility"))})
    if not any(l["bid"] or l["last"] for l in legs):
        return None
    cm, pm = _mid(legs[0]), _mid(legs[1])
    mid = cm + pm if cm is not None and pm is not None else None
    return {"spot": spot, "expiry": expiry, "strike": strike, "sessions": None, "call": legs[0], "put": legs[1],
            "quoted": _two_sided(legs[0]) and _two_sided(legs[1]), "straddle_mid": mid,
            "raw_move": (mid / spot) if mid and spot else None, "chain": {}, "source": AlpacaSource.name}


def requote(yf, ticker: str, expiry: date, strike: float) -> dict[str, Any] | None:
    tk = yf.Ticker(ticker)
    info = tk.fast_info or {}
    spot = _f(info.get("lastPrice") or info.get("last_price"))
    ch = tk.option_chain(expiry.isoformat())
    a = atm(ch, spot or strike, strike=strike)
    if not a:
        return None
    return {"spot": spot, "expiry": expiry, "strike": strike, "sessions": None, "call": a["call"], "put": a["put"],
            "quoted": a["quoted"], "straddle_mid": a["mid"], "raw_move": (a["mid"] / spot) if a["mid"] and spot else None,
            "chain": {"post": _slice(ch, spot or strike)}}


_INSERT = text("""
    INSERT INTO option_snaps (ticker, earnings_date, report_time, phase, cap_day, spot, expiry, strike, sessions,
        call_bid, call_ask, call_last, call_iv, put_bid, put_ask, put_last, put_iv, quoted, straddle_mid, raw_move,
        pre_expiry, pre_sessions, pre_mid, diffusive_vol, diffusive_src, event_move, quality, chain, source)
    VALUES (:t, :d, :rt, :ph, :cd, :spot, :exp, :k, :n, :cb, :ca, :cl, :civ, :pb, :pa, :pl, :piv, :q, :mid, :raw,
        :pe, :pn, :pm, :dv, :ds, :ev, :ql, CAST(:chain AS jsonb), :src)
    ON CONFLICT (ticker, earnings_date, phase, cap_day) DO NOTHING""")


def _row(t: str, d: date, rt: str | None, phase: str, today: date, m: dict) -> dict:
    c, p = m.get("call") or {}, m.get("put") or {}
    return {"t": t, "d": d, "rt": rt, "ph": phase, "cd": today, "spot": m.get("spot"), "exp": m.get("expiry"),
            "k": m.get("strike"), "n": m.get("sessions"), "cb": c.get("bid"), "ca": c.get("ask"), "cl": c.get("last"),
            "civ": c.get("iv"), "pb": p.get("bid"), "pa": p.get("ask"), "pl": p.get("last"), "piv": p.get("iv"),
            "q": m.get("quoted"), "mid": m.get("straddle_mid"), "raw": m.get("raw_move"), "pe": m.get("pre_expiry"),
            "pn": m.get("pre_sessions"), "pm": m.get("pre_mid"), "dv": m.get("diffusive_vol"),
            "ds": m.get("diffusive_src"), "ev": m.get("event_move"), "ql": m.get("quality"),
            "chain": json.dumps(m.get("chain") or {}, default=str), "src": m.get("source", "yahoo")}


def published_move(m: dict) -> float | None:
    """The number the site shows as 'options price ±x%': earnings-only, or nothing."""
    return m.get("event_move") if m.get("quality") in ("good", "fair") else None


def run(today: date | None = None, record: bool | None = None) -> dict[str, Any]:
    """`record`: write ledger rows. Defaults to True only while quotes are live (weekdays
    9:35-16:00 ET); outside those hours the run only refreshes price_features, so a manual
    run cannot take the day's slot with stale quotes."""
    from backend.app.core.runtime import tame_yfinance
    import yfinance as yf

    tame_yfinance()
    now = datetime.now(ET)
    today = today or now.date()
    if today.weekday() >= 5:
        return {"skipped": "weekend"}
    if record is None:
        record = now.date() == today and time(9, 35) <= now.time() <= time(16, 0)
    with SessionLocal() as s:
        s.execute(text(DDL))
        s.execute(text(MIGRATE))
        s.commit()
        upcoming = s.execute(text("""
            SELECT e.ticker, e.earnings_date, e.report_time FROM earnings_events e
            WHERE e.earnings_date BETWEEN :d AND :d2
              AND NOT EXISTS (SELECT 1 FROM calendar_rolls r WHERE r.ticker=e.ticker AND r.earnings_date=e.earnings_date)
              AND NOT (e.earnings_date = :d AND COALESCE(e.report_time, '') <> 'AMC')
            ORDER BY e.earnings_date"""), {"d": today, "d2": today + timedelta(days=AHEAD_DAYS)}).mappings().all()
        recent = s.execute(text("""
            SELECT DISTINCT ON (o.ticker, o.earnings_date) o.ticker, o.earnings_date, o.report_time, o.expiry, o.strike
            FROM option_snaps o WHERE o.phase='pre' AND o.earnings_date BETWEEN :a AND :d
            ORDER BY o.ticker, o.earnings_date, o.captured_at DESC"""), {"a": today - timedelta(days=6), "d": today}).mappings().all()
        done = {(r[0], r[1], r[2]) for r in s.execute(text(
            "SELECT ticker, earnings_date, phase FROM option_snaps WHERE cap_day=:d"), {"d": today}).all()} if record else set()
    # Three passes a day (15:20, 15:35, 15:50): Yahoo rate-limits in bursts, and each pass
    # only fills what the earlier ones missed.
    post = [r for r in recent if record and reaction_session(r["earnings_date"], r["report_time"]) == today
            and r["expiry"] >= today and (r["ticker"], r["earnings_date"], "post") not in done]
    upcoming = [r for r in upcoming if (r["ticker"], r["earnings_date"], "pre") not in done]
    final = [r for r in upcoming if prev_session(reaction_session(r["earnings_date"], r["report_time"])) == today]
    rest = [r for r in upcoming if r not in final]
    pre = (final + rest)[:MAX_EVENTS]

    # Yahoo first: real bid/ask. Its options endpoint returns nothing while the crumb is
    # rate-limited, so probe once and fall back to Alpaca's indicative feed for the run.
    try:
        yahoo_ok = bool(yf.Ticker("SPY").options)
    except Exception:  # noqa: BLE001
        yahoo_ok = False
    h, spots, vols = None, {}, {}
    if not yahoo_ok:
        from backend.app.services.strategy_lab import data_headers
        with SessionLocal() as s:
            h = data_headers(s)
        if h:
            spots, vols = alpaca_context(h, sorted({r["ticker"] for r in pre} | {r["ticker"] for r in post}))

    def do_pre(r) -> tuple[str, dict | None]:
        try:
            if yahoo_ok:
                m = measure(yf, r["ticker"], r["earnings_date"], r["report_time"], today)
            elif h:
                horizon = reaction_session(r["earnings_date"], r["report_time"]) + timedelta(days=45)
                m = measure_with(AlpacaSource(h, r["ticker"], spots.get(r["ticker"]), vols.get(r["ticker"]), horizon),
                                 r["earnings_date"], r["report_time"], today)
            else:
                m = None
            return "pre", {"r": r, "m": m}
        except Exception as exc:  # noqa: BLE001
            log.debug("option snap %s %s: %s", r["ticker"], r["earnings_date"], exc)
            return "pre", None

    def do_post(r) -> tuple[str, dict | None]:
        try:
            if yahoo_ok:
                m = requote(yf, r["ticker"], r["expiry"], float(r["strike"]))
            elif h:
                m = requote_alpaca(h, r["ticker"], r["expiry"], float(r["strike"]), spots.get(r["ticker"]))
            else:
                m = None
            return "post", {"r": r, "m": m}
        except Exception as exc:  # noqa: BLE001
            log.debug("option requote %s %s: %s", r["ticker"], r["earnings_date"], exc)
            return "post", None

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(do_post, post)) + list(pool.map(do_pre, pre))
    counts = {"post": 0, "pre": 0, "final": len(final), "candidates": len(upcoming), "published": 0}
    quality: dict[str, int] = {}
    with SessionLocal() as s:
        for phase, res in results:
            if not res or not res["m"]:
                continue
            r, m = res["r"], res["m"]
            if record:
                s.execute(_INSERT, _row(r["ticker"], r["earnings_date"], r["report_time"], phase, today, m))
            counts[phase] += 1
            if phase != "pre":
                continue
            quality[m.get("quality") or "none"] = quality.get(m.get("quality") or "none", 0) + 1
            pub = published_move(m)
            counts["published"] += int(pub is not None)
            iv = [x for x in ((m.get("call") or {}).get("iv"), (m.get("put") or {}).get("iv")) if x]
            s.execute(text("""
                UPDATE price_features SET expected_move_pct=:em, atm_iv=COALESCE(:iv, atm_iv),
                    feature_payload = COALESCE(feature_payload, '{}'::jsonb) || CAST(:fp AS jsonb), updated_at=NOW()
                WHERE ticker=:t AND earnings_date=:d"""),
                {"em": pub, "iv": float(np.mean(iv)) if iv else None, "t": r["ticker"], "d": r["earnings_date"],
                 "fp": json.dumps({"options_expiry": str(m["expiry"]), "stock_price": m["spot"],
                                   "straddle_price": m["straddle_mid"], "raw_move": m["raw_move"],
                                   "event_move": m.get("event_move"), "move_quality": m.get("quality"),
                                   "diffusive_src": m.get("diffusive_src"), "options_snapped": str(today)})})
        s.commit()
    counts["quality"] = quality
    counts["recorded"] = record
    counts["source"] = "yahoo" if yahoo_ok else ("alpaca_indicative" if h else "none")
    log.info("option ledger %s: %s", today, counts)
    return counts


if __name__ == "__main__":
    print(run())
