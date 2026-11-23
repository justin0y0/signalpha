"""Alpha Brief + Watchlist endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.api.deps import get_db
from backend.app.services import brief_service, entitlements, watchlist_service

router = APIRouter(prefix="/api/v1", tags=["brief"])


def _email(x_session: str) -> str | None:
    from backend.app.services.auth_service import user_by_session
    u = user_by_session(x_session) if x_session else None
    return u["email"] if u else None


@router.get("/brief")
def get_brief(
    horizon_days: int = Query(7, ge=1, le=30),
    x_session: str = Header(default=""),
    db: Session = Depends(get_db),
) -> dict:
    # The brief itself is public. Personalisation comes from the signed-in session; it
    # used to take ?email=, which handed anyone a stranger's watchlist.
    email = _email(x_session)
    ent = entitlements.resolve(db, email)
    tickers = watchlist_service.get(db, email) if (email and ent.allows("watchlist")) else None
    payload = brief_service.build_brief(db, tickers=tickers or None, horizon_days=horizon_days)
    payload["entitlement"] = ent.as_dict()
    return payload


class WatchSet(BaseModel):
    tickers: list[str] = Field(default_factory=list, max_length=100)


@router.get("/me/watchlist")
def my_watchlist(x_session: str = Header(default=""), db: Session = Depends(get_db)) -> dict:
    email = _email(x_session)
    if not email:
        raise HTTPException(401, "sign in")
    return {"tickers": watchlist_service.get(db, email)}


@router.put("/me/watchlist")
def set_watchlist(body: WatchSet, x_session: str = Header(default=""), db: Session = Depends(get_db)) -> dict:
    email = _email(x_session)
    if not email:
        raise HTTPException(401, "sign in")
    return {"tickers": watchlist_service.replace(db, email, body.tickers)}


@router.get("/entitlement")
def get_entitlement(x_session: str = Header(default=""), db: Session = Depends(get_db)) -> dict:
    """What the signed-in user can currently see. Drives the UI's gating without guessing."""
    ent = entitlements.resolve(db, _email(x_session))
    return {"entitlement": ent.as_dict(), "upgrade": entitlements.upgrade_hint(ent)}


@router.get("/radar")
def radar(tickers: str = Query("", max_length=1000), db: Session = Depends(get_db)) -> dict:
    """Next report, breakout risk, usual and implied move, last reaction — for any list of
    tickers. Public: the list lives in the visitor's browser until they sign in."""
    from backend.app.services import radar as R
    return {"rows": R.rows(db, [t for t in tickers.split(",") if t])}
