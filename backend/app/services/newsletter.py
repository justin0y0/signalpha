"""The Sunday email: next week's earnings that matter, and how last week's calls did.

Sent at 18:00 New York time on Sundays to verified accounts that have not opted out.
Everything in it comes from the site's own tables — the reports flagged for an unusually
big move with their usual and option-implied moves, last week's flagged reports and how
many moved, and the Earnings Arena scoreboard — so it is the site, delivered, not a
marketing letter. One-click unsubscribe (`/auth/unsubscribe?token=`).
"""
from __future__ import annotations

import html
import logging
import os
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")
SITE = "https://signalpha.app"
WHEN = {"BMO": "before open", "AMC": "after close", "DMH": "during hours"}


def _week(today: date) -> tuple[date, date, date, date]:
    """(next Monday, next Friday, last Monday, last Friday) seen from `today`."""
    nxt = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    return nxt, nxt + timedelta(days=4), nxt - timedelta(days=7), nxt - timedelta(days=3)


def content(db: Session, today: date | None = None) -> dict[str, Any]:
    from backend.app.services.flat_band import load_flat_bands
    from backend.app.services.headline_service import _breakout_metrics, move_tier

    today = today or datetime.now(ET).date()
    mon, fri, lmon, lfri = _week(today)
    rows = [dict(r) for r in db.execute(text("""
        SELECT e.ticker, e.company_name, e.earnings_date, e.report_time, e.market_cap, p.prob_move, f.expected_move_pct AS implied
        FROM earnings_events e
        LEFT JOIN predictions p ON p.ticker=e.ticker AND p.earnings_date=e.earnings_date
        LEFT JOIN price_features f ON f.ticker=e.ticker AND f.earnings_date=e.earnings_date
        WHERE e.earnings_date BETWEEN :a AND :b AND COALESCE(e.market_cap, 0) >= 2e9
        ORDER BY e.market_cap DESC NULLS LAST"""), {"a": mon, "b": fri}).mappings()]
    metrics = _breakout_metrics() or {}
    bands = load_flat_bands(db, [r["ticker"] for r in rows]) if rows else {}
    for r in rows:
        r["tier"] = move_tier(float(r["prob_move"]) if r["prob_move"] is not None else None, metrics)
        r["band"] = bands.get(r["ticker"])
    flagged = sorted([r for r in rows if r["tier"] == "breakout"], key=lambda r: -(r["prob_move"] or 0))[:10]
    biggest = rows[:8]
    last = db.execute(text("""SELECT count(*) FILTER (WHERE move_tier='breakout' AND moved IS NOT NULL) AS n,
                                     count(*) FILTER (WHERE move_tier='breakout' AND moved) AS hit,
                                     count(*) FILTER (WHERE moved IS NOT NULL) AS all_n,
                                     count(*) FILTER (WHERE moved) AS all_hit
                              FROM call_log WHERE earnings_date BETWEEN :a AND :b"""), {"a": lmon, "b": lfri}).mappings().first()
    live = db.execute(text("""SELECT count(*) FILTER (WHERE move_tier='breakout' AND moved IS NOT NULL) AS n,
                                     count(*) FILTER (WHERE move_tier='breakout' AND moved) AS hit,
                                     count(*) FILTER (WHERE moved IS NOT NULL) AS all_n,
                                     count(*) FILTER (WHERE moved) AS all_hit
                              FROM call_log WHERE earnings_date >= '2026-10-12'""")).mappings().first()
    arena = [dict(r) for r in db.execute(text("""
        SELECT forecaster, count(*) AS n, avg(brier) AS brier FROM arena_forecasts
        WHERE resolved_at IS NOT NULL GROUP BY forecaster ORDER BY avg(brier)""")).mappings()]
    return {"week": (mon, fri), "last_week": (lmon, lfri), "flagged": flagged, "biggest": biggest,
            "total": len(rows), "last": dict(last) if last else {}, "live": dict(live) if live else {}, "arena": arena}


def _row(r: dict) -> str:
    when = f"{r['earnings_date']:%a %b %-d}" + (f", {WHEN[r['report_time']]}" if r.get("report_time") in WHEN else "")
    usual = f"±{r['band'] * 100:.1f}%" if r.get("band") else "—"
    implied = f"±{float(r['implied']) * 100:.1f}%" if r.get("implied") else "—"
    name = html.escape((r.get("company_name") or "")[:38])
    return (f'<tr><td style="padding:6px 8px;font-family:monospace;font-weight:700"><a href="{SITE}/predict/{r["ticker"]}?utm_source=newsletter" '
            f'style="color:#e7b75c;text-decoration:none">{r["ticker"]}</a></td><td style="padding:6px 8px;color:#a8a293">{name}</td>'
            f'<td style="padding:6px 8px;color:#a8a293;white-space:nowrap">{when}</td><td style="padding:6px 8px;text-align:right">{usual}</td>'
            f'<td style="padding:6px 8px;text-align:right">{implied}</td></tr>')


def render(c: dict, unsub_url: str, mine: list[dict] | None = None) -> tuple[str, str, str]:
    mon, fri = c["week"]
    subject = f"Earnings week of {mon:%b %-d}: {len(c['flagged'])} reports flagged for a big move"
    head = ('<tr style="color:#7d7568;font-size:11px;text-transform:uppercase;letter-spacing:.08em">'
            '<td style="padding:6px 8px">Ticker</td><td style="padding:6px 8px">Company</td><td style="padding:6px 8px">When</td>'
            '<td style="padding:6px 8px;text-align:right">Usual move</td><td style="padding:6px 8px;text-align:right">Options price</td></tr>')
    last = c.get("last") or {}
    lw = ""
    if last.get("n"):
        lw = (f"<p>Last week {last['hit']} of {last['n']} flagged reports moved more than the stock usually does "
              f"({last['hit'] / last['n']:.0%}), against {last['all_hit'] / max(last['all_n'], 1):.0%} for all {last['all_n']} reports.</p>")
    live = c.get("live") or {}
    rec = (f" Since October 12, {live['hit']} of {live['n']} flagged reports did ({live['hit'] / live['n']:.0%}), "
           f"against {live['all_hit'] / max(live['all_n'], 1):.0%} of all {live['all_n']} reports." if live.get("n") else "")
    mine_html = ""
    if mine:
        rs = "".join(
            f'<tr><td style="padding:6px 8px;font-family:monospace;font-weight:700"><a href="{SITE}/predict/{m["ticker"]}?utm_source=newsletter" '
            f'style="color:#e7b75c;text-decoration:none">{m["ticker"]}</a></td>'
            f'<td style="padding:6px 8px;color:#a8a293">{datetime.fromisoformat(m["next"]["date"]):%a %b %-d}, {WHEN.get(m["next"]["session"] or "", "time TBA")}</td>'
            f'<td style="padding:6px 8px;text-align:right">{(m["next"]["prob_move"] or 0) * 100:.0f}% risk{" · flagged" if m["next"]["tier"] == "breakout" else ""}</td>'
            f'<td style="padding:6px 8px;text-align:right">{"±%.1f%%" % (m["band"] * 100) if m.get("band") else "—"}</td></tr>' for m in mine)
        mine_html = f'<h2 style="font-size:15px;margin:22px 0 6px">Your stocks reporting this week</h2><table width="100%" style="border-collapse:collapse;font-size:13px">{rs}</table>'
    names = {"signalpha_ml": "SignAlpha ML", "base_rate": "Base rate", "qwen3": "Qwen3", "gpt_oss_120b": "GPT-OSS-120B",
             "options_market": "Options market", "claude": "Claude"}
    arena = "".join(f"<li>{names.get(a['forecaster'], a['forecaster'])}: Brier {float(a['brier']):.3f} on {a['n']} reports</li>"
                    for a in c["arena"])
    body = f"""<div style="background:#0c0b0a;padding:28px 0;font-family:Arial,Helvetica,sans-serif;color:#ece2cd">
<table align="center" width="600" style="max-width:600px;background:#141210;border:1px solid #2a2620;border-radius:10px;padding:26px">
<tr><td>
<div style="font-size:11px;letter-spacing:.22em;color:#e7b75c;text-transform:uppercase">SignAlpha · earnings week ahead</div>
<h1 style="font-size:22px;font-weight:600;margin:10px 0 6px">{mon:%b %-d} – {fri:%b %-d}: {c['total']} reports from companies over $2B</h1>
<p style="color:#a8a293;line-height:1.55">The model flags a report when it expects a move bigger than the stock's usual earnings move.{rec}</p>
{mine_html}<h2 style="font-size:15px;margin:22px 0 6px">Flagged for a big move</h2>
<table width="100%" style="border-collapse:collapse;font-size:13px">{head}{''.join(_row(r) for r in c['flagged']) or '<tr><td style="padding:8px;color:#a8a293">None this week.</td></tr>'}</table>
<h2 style="font-size:15px;margin:22px 0 6px">The biggest names reporting</h2>
<table width="100%" style="border-collapse:collapse;font-size:13px">{head}{''.join(_row(r) for r in c['biggest'])}</table>
<h2 style="font-size:15px;margin:22px 0 6px">How the calls did</h2>
<div style="color:#a8a293;line-height:1.55;font-size:13px">{lw}<p>Earnings Arena, every forecast sealed before the bell (lower Brier is better):</p><ul>{arena}</ul></div>
<p style="margin:24px 0 0"><a href="{SITE}/?utm_source=newsletter" style="background:#e7b75c;color:#141210;font-weight:600;text-decoration:none;padding:11px 20px;border-radius:6px;display:inline-block">Open the full calendar</a></p>
<p style="color:#7d7568;font-size:11px;line-height:1.5;margin:26px 0 0">Research, not investment advice. You get this because you joined SignAlpha.
<a href="{unsub_url}" style="color:#7d7568">Unsubscribe</a> in one click.</p>
</td></tr></table></div>"""
    plain = (f"SignAlpha — earnings week of {mon:%b %-d}\n\nFlagged for a big move:\n" +
             "\n".join(f"  {r['ticker']:6s} {r['earnings_date']:%a %b %-d}" for r in c["flagged"]) +
             f"\n\nFull calendar: {SITE}\nUnsubscribe: {unsub_url}\n")
    return subject, body, plain


def send_weekly(db: Session) -> dict[str, Any]:
    from backend.app.services.auth_service import _base_url, _send_email

    c = content(db)
    users = db.execute(text("""SELECT email, unsub_token FROM platform_users
                               WHERE verified AND newsletter AND unsub_token IS NOT NULL""")).all()
    sent = 0
    from backend.app.services import radar
    mon, fri = c["week"]
    for email, tok in users:
        watch = [r[0] for r in db.execute(text("SELECT ticker FROM user_watchlist WHERE email=:e"), {"e": email}).all()]
        mine = [r for r in radar.rows(db, watch) if r.get("next") and str(mon) <= r["next"]["date"] <= str(fri)] if watch else []
        subject, body, plain = render(c, f"{_base_url()}/api/v1/auth/unsubscribe?token={tok}", mine)
        if _send_email(email, subject, body, plain):
            sent += 1
    log.info("newsletter: %s of %s sent", sent, len(users))
    return {"recipients": len(users), "sent": sent, "flagged": len(c["flagged"])}


RULE = {"buy_flush": "buy the flush", "fade_spike": "short the spike", "follow_gap": "ride the gap", "fade_miss": "short the miss"}


def telegram_digest(db: Session) -> dict[str, Any]:
    """Weekdays at 9:40: this morning's opening calls and the flagged reports due before the
    next open, to every verified account with Telegram connected. Before this, the only
    Telegram messages to users came from the retired Pulse scanner, so a sign-up for
    "alerts" received nothing."""
    from backend.app.services.auth_service import broadcast
    from backend.app.services.flat_band import load_flat_bands
    from backend.app.services.headline_service import _breakout_metrics, move_tier

    now = datetime.now(ET)
    today = now.date()
    if today.weekday() >= 5:
        return {"sent": 0, "why": "weekend"}
    nxt = today + timedelta(days=3 if today.weekday() == 4 else 1)
    calls = db.execute(text("""SELECT rule, ticker, side, gap_x FROM direction_calls WHERE session=:d
                               ORDER BY abs(gap_x) DESC LIMIT 12"""), {"d": today}).mappings().all()
    rows = [dict(r) for r in db.execute(text("""
        SELECT e.ticker, e.earnings_date, e.report_time, p.prob_move FROM earnings_events e
        LEFT JOIN predictions p ON p.ticker=e.ticker AND p.earnings_date=e.earnings_date
        WHERE COALESCE(e.market_cap, 0) >= 1e9 AND ((e.earnings_date=:d AND e.report_time='AMC')
              OR (e.earnings_date=:n AND e.report_time='BMO'))"""), {"d": today, "n": nxt}).mappings()]
    metrics = _breakout_metrics() or {}
    flagged = sorted([r for r in rows if move_tier(float(r["prob_move"]) if r["prob_move"] is not None else None, metrics) == "breakout"],
                     key=lambda r: -(r["prob_move"] or 0))[:10]
    bands = load_flat_bands(db, [r["ticker"] for r in flagged]) if flagged else {}
    if not calls and not flagged:
        return {"sent": 0, "why": "nothing today"}
    lines = [f"*SignAlpha · {today:%a %b %-d}*", ""]
    if calls:
        lines.append("*Opening calls* (gap vs the stock's usual earnings move)")
        lines += [f"{'▲' if c['side'] == 'LONG' else '▼'} `{c['ticker']}` {RULE.get(c['rule'], c['rule'])} · {float(c['gap_x']):+.1f}×"
                  for c in calls]
        lines.append("")
    if flagged:
        lines.append("*Flagged for a big move, reporting before the next open*")
        lines += [f"`{r['ticker']}` {'tonight' if r['earnings_date'] == today else 'before the open'}"
                  + (f" · usual ±{bands[r['ticker']] * 100:.1f}%" if bands.get(r["ticker"]) else "") for r in flagged]
        lines.append("")
    lines.append("Research, not advice · [signalpha.app](https://signalpha.app/strategy?utm_source=telegram)")
    msg = "\n".join(lines)
    n = broadcast(msg)
    # The same post in a public channel (TELEGRAM_PUBLIC_CHANNEL, e.g. @signalpha; the bot
    # must be an admin there): anyone can read and forward it, which members' DMs cannot do.
    chan = os.getenv("TELEGRAM_PUBLIC_CHANNEL", "").strip()
    tok = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if chan and tok:
        try:
            import httpx
            httpx.post(f"https://api.telegram.org/bot{tok}/sendMessage", timeout=8, json={
                "chat_id": chan, "text": msg, "parse_mode": "Markdown", "disable_web_page_preview": True})
        except Exception as exc:  # noqa: BLE001
            log.warning("public channel post: %s", exc)
    return {"sent": n, "channel": bool(chan), "calls": len(calls), "flagged": len(flagged)}
