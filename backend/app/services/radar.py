"""The watchlist radar: for each stock someone follows, when it reports next and how
risky that report is, and what happened last time — plus the evening alert built on it.

Everything comes from tables the site already keeps: the calendar (earnings_events), the
model's breakout probability (predictions -> headline_service.move_tier), the stock's
usual earnings move (flat bands), the option-implied move (price_features), the last
reaction (outcomes) and whether that report had been flagged (call_log).
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")
SITE = "https://signalpha.app"
WHEN = {"BMO": "before the open", "AMC": "after the close", "DMH": "during market hours"}
TICKER = re.compile(r"[A-Z][A-Z0-9.\-]{0,7}")


def _f(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def rows(db: Session, tickers: list[str]) -> list[dict[str, Any]]:
    from backend.app.services.flat_band import load_flat_bands
    from backend.app.services.headline_service import _breakout_metrics, move_tier
    from backend.app.services.timing_tell import tell

    tickers = sorted({t.upper().strip() for t in tickers if TICKER.fullmatch(t.upper().strip())})[:100]
    if not tickers:
        return []
    today = datetime.now(ET).date()
    metrics = _breakout_metrics() or {}
    bands = load_flat_bands(db, tickers)
    names = dict(db.execute(text("SELECT ticker, name FROM universe WHERE ticker = ANY(:t)"), {"t": tickers}).all())
    nxt = {r["ticker"]: dict(r) for r in db.execute(text("""
        SELECT DISTINCT ON (e.ticker) e.ticker, e.company_name, e.earnings_date, e.report_time, p.prob_move,
               f.expected_move_pct AS implied
        FROM earnings_events e
        LEFT JOIN predictions p ON p.ticker=e.ticker AND p.earnings_date=e.earnings_date
        LEFT JOIN price_features f ON f.ticker=e.ticker AND f.earnings_date=e.earnings_date
        WHERE e.ticker = ANY(:t) AND e.earnings_date >= :d
        ORDER BY e.ticker, e.earnings_date"""), {"t": tickers, "d": today}).mappings()}
    # The site's calendar holds the next few weeks; beyond that Yahoo's expected dates
    # (earnings_surprises) cover most companies, unscored until they enter the calendar.
    missing = [t for t in tickers if t not in nxt]
    if missing:
        for r in db.execute(text("""SELECT DISTINCT ON (ticker) ticker, report_date, report_time, report_ts FROM earnings_surprises
                                    WHERE ticker = ANY(:t) AND report_date >= :d ORDER BY ticker, report_date"""),
                            {"t": missing, "d": today}).mappings():
            ts = r["report_ts"].astimezone(ET) if r["report_ts"] is not None else None
            placeholder = ts is None or ts.strftime("%H:%M") in ("15:00", "00:00")
            nxt[r["ticker"]] = {"ticker": r["ticker"], "company_name": None, "earnings_date": r["report_date"],
                                "report_time": None if placeholder else r["report_time"], "prob_move": None, "implied": None,
                                "expected": True}
    last = {r["ticker"]: dict(r) for r in db.execute(text("""
        SELECT DISTINCT ON (o.ticker) o.ticker, o.earnings_date, o.reaction_date, o.actual_t1_close_return AS move,
               o.flat_band AS band, c.move_tier AS tier, c.prob_move
        FROM outcomes o LEFT JOIN call_log c ON c.ticker=o.ticker AND c.earnings_date=o.earnings_date
        WHERE o.ticker = ANY(:t) AND o.actual_t1_close_return IS NOT NULL AND o.earnings_date < :d
        ORDER BY o.ticker, o.earnings_date DESC"""), {"t": tickers, "d": today}).mappings()}
    out = []
    for t in tickers:
        n, l = nxt.get(t), last.get(t)
        p = _f(n["prob_move"]) if n else None
        band = bands.get(t)
        row: dict[str, Any] = {"ticker": t, "name": names.get(t) or (n or {}).get("company_name"), "band": band}
        if n:
            row["next"] = {"date": str(n["earnings_date"]), "days": (n["earnings_date"] - today).days,
                           "session": n["report_time"], "prob_move": p, "tier": move_tier(p, metrics),
                           "implied": _f(n["implied"]), "expected": bool(n.get("expected"))}
            if not n.get("expected"):
                try:
                    tl = tell(db, t, n["earnings_date"])
                except Exception:  # noqa: BLE001
                    db.rollback()
                    tl = None
                if tl and (tl["bucket"] in ("early", "late") or tl["revised_from"]):
                    row["next"]["timing"] = tl
        if l:
            mv, b = _f(l["move"]), _f(l["band"]) or band
            row["last"] = {"date": str(l["earnings_date"]), "reaction_date": str(l["reaction_date"]) if l["reaction_date"] else None,
                           "move": mv, "x_band": abs(mv) / b if mv is not None and b else None,
                           "moved": abs(mv) > b if mv is not None and b else None, "flagged": l["tier"] == "breakout"}
        out.append(row)
    out.sort(key=lambda r: (r.get("next") or {}).get("date") or "9999")
    return out


def _next_session(d: date) -> date:
    n = d + timedelta(days=1)
    while n.weekday() >= 5:
        n += timedelta(days=1)
    return n


def _reactions(tickers: list[str]) -> dict[str, float]:
    """Today's close against the previous one, for reports that reacted today."""
    if not tickers:
        return {}
    try:
        import yfinance as yf
        px = yf.download(tickers, period="5d", progress=False, auto_adjust=False, threads=True)["Close"]
        if not hasattr(px, "columns"):
            px = px.to_frame(tickers[0])
        out = {}
        for t in tickers:
            s = px[t].dropna() if t in px.columns else []
            if len(s) >= 2 and s.index[-1].date() == datetime.now(ET).date():
                out[t] = float(s.iloc[-1] / s.iloc[-2] - 1)
        return out
    except Exception as exc:  # noqa: BLE001
        log.warning("radar reactions: %s", exc)
        return {}


def evening_alerts(db: Session) -> dict[str, Any]:
    """Weekdays after the close: to everyone signed up with a watchlist — which of their
    stocks report before the next close (with breakout risk), and how the ones that
    reported moved today against their usual move. Nothing is sent on a quiet day."""
    from backend.app.services.auth_service import _send_email
    from backend.app.services.flat_band import load_flat_bands

    today = datetime.now(ET).date()
    if today.weekday() >= 5:
        return {"sent": 0, "why": "weekend"}
    nxt = _next_session(today)
    users = db.execute(text("""SELECT u.email, u.newsletter, u.tg_chat_id, u.unsub_token, array_agg(w.ticker) AS tickers
                               FROM platform_users u JOIN user_watchlist w ON w.email=u.email
                               WHERE u.verified GROUP BY u.email, u.newsletter, u.tg_chat_id, u.unsub_token""")).mappings().all()
    if not users:
        return {"sent": 0, "users": 0}
    watched = sorted({t for u in users for t in u["tickers"]})
    upcoming = {r["ticker"]: r for r in rows(db, watched)
                if r.get("next") and ((r["next"]["date"] == str(today) and r["next"]["session"] == "AMC")
                                      or (r["next"]["date"] == str(nxt) and r["next"]["session"] in ("BMO", "DMH", None)))}
    reacted = [r[0] for r in db.execute(text("""SELECT ticker FROM earnings_events WHERE ticker = ANY(:t) AND (
        (earnings_date = :d AND COALESCE(report_time,'') <> 'AMC') OR
        (earnings_date = (SELECT max(earnings_date) FROM earnings_events WHERE earnings_date < :d) AND report_time = 'AMC'))"""),
        {"t": watched, "d": today}).all()]
    moves = _reactions(reacted)
    bands = load_flat_bands(db, list(moves)) if moves else {}
    sent = 0
    import os
    import httpx
    tok = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    for u in users:
        mine_up = [upcoming[t] for t in u["tickers"] if t in upcoming]
        mine_mv = [(t, moves[t]) for t in u["tickers"] if t in moves]
        if not mine_up and not mine_mv:
            continue
        lines_md, lines_html = [], []
        if mine_mv:
            lines_md.append("*Reported, today's move*")
            lines_html.append("<h3 style='margin:14px 0 6px'>Reported — today's move</h3>")
            for t, mv in mine_mv:
                b = bands.get(t)
                x = f" ({abs(mv) / b:.1f}× its usual ±{b * 100:.1f}%)" if b else ""
                lines_md.append(f"`{t}` {mv * 100:+.1f}%{x}")
                lines_html.append(f"<div><b>{t}</b> {mv * 100:+.1f}%{x}</div>")
        if mine_up:
            lines_md.append("*Reporting before the next close*")
            lines_html.append("<h3 style='margin:14px 0 6px'>Reporting before the next close</h3>")
            for r in mine_up:
                n = r["next"]
                when = ("tonight, after the close" if n["date"] == str(today)
                        else f"{datetime.fromisoformat(n['date']):%a}, {WHEN.get(n['session'] or '', 'time not announced')}")
                risk = f"breakout risk {n['prob_move'] * 100:.0f}%" + (" — flagged" if n["tier"] == "breakout" else "") if n["prob_move"] else ""
                usual = f"usual ±{r['band'] * 100:.1f}%" if r.get("band") else ""
                implied = f"options price ±{n['implied'] * 100:.1f}% for the report" if n.get("implied") else ""
                tm = n.get("timing") or {}
                timing = (f"scheduled {abs(tm['days_vs_last_year'])} days {'later' if tm['bucket'] == 'late' else 'earlier'} than last year"
                          if tm.get("bucket") in ("late", "early") and tm.get("days_vs_last_year") is not None else "")
                bits = " · ".join(x for x in (risk, usual, implied, timing) if x)
                lines_md.append(f"`{r['ticker']}` {when}" + (f" · {bits}" if bits else ""))
                lines_html.append(f"<div><a href='{SITE}/predict/{r['ticker']}?utm_source=alert' style='color:#e7b75c'><b>{r['ticker']}</b></a> {when}"
                                  + (f" · {bits}" if bits else "") + "</div>")
        md = "\n".join([f"*SignAlpha · your stocks · {today:%a %b %-d}*", ""] + lines_md +
                       ["", "Research, not advice · [your radar](https://signalpha.app/radar?utm_source=telegram)"])
        did = False
        if u["tg_chat_id"] and tok:
            try:
                httpx.post(f"https://api.telegram.org/bot{tok}/sendMessage", timeout=8, json={
                    "chat_id": u["tg_chat_id"], "text": md, "parse_mode": "Markdown", "disable_web_page_preview": True})
                did = True
            except Exception:  # noqa: BLE001
                pass
        if u["newsletter"]:
            html_body = (f"<div style='font-family:Arial,sans-serif;color:#222;max-width:560px'>"
                         f"<p style='color:#888;font-size:12px;letter-spacing:.1em;text-transform:uppercase'>SignAlpha · your stocks</p>"
                         + "".join(lines_html) +
                         f"<p style='margin-top:18px'><a href='{SITE}/radar?utm_source=alert'>Open your radar</a></p>"
                         f"<p style='color:#999;font-size:11px'>Research, not advice. "
                         f"<a href='{SITE}/api/v1/auth/unsubscribe?token={u['unsub_token']}' style='color:#999'>Unsubscribe from emails</a></p></div>")
            subj = ", ".join([f"{t} {mv * 100:+.1f}%" for t, mv in mine_mv][:3] + [f"{r['ticker']} reports next" for r in mine_up][:3])
            did = _send_email(u["email"], f"Your stocks: {subj}", html_body) or did
        sent += int(did)
    return {"users": len(users), "sent": sent, "upcoming": len(upcoming), "reacted": len(moves)}
