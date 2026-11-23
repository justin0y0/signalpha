"""Per-email starred tickers. Backs the Calendar star column and personalises the Brief."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

MAX_PER_USER = 100


def get(db: Session, email: str) -> list[str]:
    rows = db.execute(
        text("SELECT ticker FROM user_watchlist WHERE email = :e ORDER BY ticker"),
        {"e": email.lower().strip()},
    ).fetchall()
    return [r[0] for r in rows]


def add(db: Session, email: str, ticker: str) -> list[str]:
    email = email.lower().strip()
    ticker = ticker.upper().strip()
    if not ticker:
        return get(db, email)
    current = db.execute(
        text("SELECT count(*) FROM user_watchlist WHERE email = :e"), {"e": email}
    ).scalar_one()
    if current >= MAX_PER_USER:
        return get(db, email)
    db.execute(
        text("""INSERT INTO user_watchlist(email, ticker) VALUES (:e, :t)
                ON CONFLICT (email, ticker) DO NOTHING"""),
        {"e": email, "t": ticker},
    )
    db.commit()
    return get(db, email)


def remove(db: Session, email: str, ticker: str) -> list[str]:
    email = email.lower().strip()
    db.execute(
        text("DELETE FROM user_watchlist WHERE email = :e AND ticker = :t"),
        {"e": email, "t": ticker.upper().strip()},
    )
    db.commit()
    return get(db, email)


def replace(db: Session, email: str, tickers: list[str]) -> list[str]:
    """Set the whole list (the browser keeps the canonical copy and syncs it here)."""
    import re
    email = email.lower().strip()
    clean = sorted({t.upper().strip() for t in tickers if re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,7}", t.strip())})[:MAX_PER_USER]
    db.execute(text("DELETE FROM user_watchlist WHERE email = :e AND ticker <> ALL(:t)"), {"e": email, "t": clean})
    for t in clean:
        db.execute(text("""INSERT INTO user_watchlist(email, ticker) VALUES (:e, :t)
                           ON CONFLICT (email, ticker) DO NOTHING"""), {"e": email, "t": t})
    db.commit()
    return get(db, email)
