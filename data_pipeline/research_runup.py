"""Do earnings straddles gain in the days BEFORE the report? (Gao, Xing & Zhang 2018, JFQA)

The paper finds at-the-money straddles bought ~3 days before an earnings announcement and
sold just before it earn a significant positive return: implied volatility climbs into the
report faster than the straddle decays. This tests that, pre-registered as in the paper,
on Alpaca's historical option trades (OPRA, from February 2024), large and mid caps:

  R  = reaction session, E = session before R (last close before the news),
  T3 = three sessions before E
  contract = call + put at the strike nearest the T3 close, first expiry on/after R
             (weekly or monthly) that traded on T3 and on E (>= 10 trades each leg, each day)
  run-up   = straddle E close / T3 close - 1        (never holds through the report)
  through  = straddle R open / T3 close - 1         (holds through it, for comparison)

Prices are last trades, so the spread is not in them; the summary shows the mean after a
round-trip cost of 3%, 6% and 10% of premium. The reader decides which cost is realistic.

    python -m data_pipeline.research_runup        # writes $DATA_DIR/research_runup.json
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import text

from backend.app.db.session import SessionLocal
from backend.app.services.strategy_lab import data_headers
from data_pipeline import research_straddles as rs

SINCE = date(2024, 2, 20)
OUT = rs.OUT.parent / "research_runup.json"


def main() -> None:
    with SessionLocal() as db:
        rs.H = data_headers(db) or {}
        ev = pd.read_sql(text("""
            SELECT o.ticker, o.earnings_date, o.reaction_date,
                   CASE WHEN u.tier IS NULL OR u.tier IN ('core','large') THEN 'large' ELSE u.tier END AS tier
            FROM outcomes o JOIN universe u ON u.ticker=o.ticker
            WHERE o.earnings_date >= :s AND o.reaction_date IS NOT NULL AND o.reaction_date <= CURRENT_DATE - 3
              AND o.actual_t1_close_return IS NOT NULL AND u.tier IN ('core','large','mid')"""),
            db.bind, params={"s": SINCE})
    ev["reaction_date"] = pd.to_datetime(ev.reaction_date)
    syms = sorted(ev.ticker.unique())
    print(f"{len(ev)} reports, {len(syms)} stocks", flush=True)
    px = rs.stock_daily(syms, date.today() - timedelta(days=1))

    rows = []
    for x in ev.itertuples():
        f = px.get(x.ticker)
        if f is None or x.reaction_date not in f.index:
            continue
        k = f.index.get_loc(x.reaction_date)
        if k < 4:
            continue
        t3, e_day, r_day = f.index[k - 4], f.index[k - 1], x.reaction_date
        s3, se = float(f.c.iloc[k - 4]), float(f.c.iloc[k - 1])
        if s3 < 5:
            continue
        rows.append({"ticker": x.ticker, "earnings_date": str(x.earnings_date), "t3": t3.date(), "e": e_day.date(),
                     "r": r_day.date(), "s3": s3, "se": se, "rc": float(f.c.iloc[k]), "tier": x.tier})
    ev2 = pd.DataFrame(rows)
    print(f"{len(ev2)} with stock prices", flush=True)

    by_day: dict[date, set] = {}
    for x in ev2.itertuples():
        root = x.ticker.replace("-", "").replace(".", "")
        if len(root) > 5:
            continue
        lst = {rs.occ(root, ex, kd, st) for ex in rs.fridays(x.r) for st in rs.strikes(x.s3) for kd in "CP"}
        by_day.setdefault(x.t3, set()).update(lst)
    obar: dict[str, dict[date, dict]] = {}
    days = sorted(by_day)
    for n, d0 in enumerate(days):
        lst = sorted(by_day[d0])
        for i in range(0, len(lst), 100):
            token = None
            while True:
                p = {"symbols": ",".join(lst[i:i + 100]), "timeframe": "1Day", "start": d0.isoformat(),
                     "end": (d0 + timedelta(days=12)).isoformat(), "limit": 10000}
                if token:
                    p["page_token"] = token
                body = rs._get("https://data.alpaca.markets/v1beta1/options/bars", p)
                for sym, bl in (body.get("bars") or {}).items():
                    dd = obar.setdefault(sym, {})
                    for b in bl:
                        dd[pd.Timestamp(b["t"]).tz_convert(rs.NY).date()] = b
                token = body.get("next_page_token")
                if not token:
                    break
        if n % 25 == 0:
            print(f"option bars {n}/{len(days)} sessions, {len(obar)} contracts", flush=True)

    out = []
    for x in ev2.itertuples():
        root = x.ticker.replace("-", "").replace(".", "")
        hit = None
        for ex in rs.fridays(x.r):
            for st in sorted(rs.strikes(x.s3), key=lambda s: abs(s - x.s3)):
                c, p = obar.get(rs.occ(root, ex, "C", st), {}), obar.get(rs.occ(root, ex, "P", st), {})
                c3, p3, ce, pe = c.get(x.t3), p.get(x.t3), c.get(x.e), p.get(x.e)
                if not (c3 and p3 and ce and pe) or min(c3["n"], p3["n"], ce["n"], pe["n"]) < 10:
                    continue
                hit = (ex, st, c3, p3, ce, pe, c.get(x.r), p.get(x.r))
                break
            if hit:
                break
        if not hit:
            continue
        ex, st, c3, p3, ce, pe, cr, pr = hit
        entry = c3["c"] + p3["c"]
        if entry <= 0:
            continue
        out.append({"ticker": x.ticker, "earnings_date": x.earnings_date, "tier": x.tier, "t3": str(x.t3), "e": str(x.e),
                    "expiry": str(ex), "strike": st, "s3": x.s3, "se": x.se, "implied_t3": entry / x.s3,
                    "runup": (ce["c"] + pe["c"]) / entry - 1,
                    "through": ((cr["o"] + pr["o"]) / entry - 1) if cr and pr else None,
                    "stock_t3_e": x.se / x.s3 - 1})
    t = pd.DataFrame(out)
    print(f"{len(t)} straddles priced", flush=True)

    def st_(r: pd.Series) -> dict:
        r = r.dropna()
        n = len(r)
        if n < 3:
            return {"n": n}
        m, sd = float(r.mean()), float(r.std())
        return {"n": n, "mean": m, "median": float(r.median()), "hit": float((r > 0).mean()), "t": m / sd * math.sqrt(n),
                "after_3pct": m - 0.03, "after_6pct": m - 0.06, "after_10pct": m - 0.10}
    t["year"] = t.e.str[:4]
    summary = {"n": len(t), "runup": st_(t.runup), "through": st_(t.through),
               "by_tier": {k: st_(g.runup) for k, g in t.groupby("tier")},
               "by_year": {k: st_(g.runup) for k, g in t.groupby("year")},
               "by_implied_quintile": {}}
    t["iq"] = pd.qcut(t.implied_t3.rank(method="first"), 5, labels=False) + 1
    for q, g in t.groupby("iq"):
        summary["by_implied_quintile"][int(q)] = {"implied": [float(g.implied_t3.min()), float(g.implied_t3.max())],
                                                  "runup": st_(g.runup)}
    OUT.write_text(json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(), "since": str(SINCE),
                               "summary": summary, "rows": t.drop(columns=["iq"]).to_dict("records")}, default=str))
    print(json.dumps(summary, default=str), flush=True)
    print("RUNUP_DONE", OUT, flush=True)


if __name__ == "__main__":
    main()
