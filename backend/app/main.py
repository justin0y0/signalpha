from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.routes.pulse_detail import router as pulse_detail_router
from backend.app.api.routes.logos import router as logos_router
from backend.app.api.routes.company import router as company_router
from backend.app.api.routes.seo import router as seo_router
from backend.app.api.routes.traffic import router as traffic_router
from backend.app.api.routes.telegram_webhook import router as tg_webhook_router
from backend.app.api.routes.backtest import router as backtest_router
from backend.app.api.routes.calendar import router as calendar_router
from backend.app.api.routes.receipts import router as receipts_router
from backend.app.api.routes.autopilot import router as autopilot_router
from backend.app.api.routes.features import router as features_router
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.performance import router as performance_router
from backend.app.api.routes.predict import router as predict_router
from backend.app.api.routes.simulator import router as simulator_router
from backend.app.api.routes.track_record import router as track_record_router
from backend.app.api.routes.pulse_track_record import router as pulse_track_record_router
from backend.app.api.routes.ibkr_status import router as ibkr_status_router
from backend.app.api.routes.moomoo_status import router as broker_status_router
from backend.app.api.routes.oracle import router as oracle_router, oracle_worker
from backend.app.api.routes.showdown import router as showdown_router
from backend.app.api.routes.pulse import router as pulse_router
from backend.app.api.routes.quote import router as quote_router
from backend.app.api.routes.auth import router as auth_router
from backend.app.api.routes.brief import router as brief_router
from backend.app.api.routes.headline import router as headline_router
from backend.app.api.routes.arena import router as arena_router
from backend.app.api.routes.waitlist import router as waitlist_router
from backend.app.api.routes.moves import router as moves_router
from backend.app.api.routes.playbook import router as playbook_router
from backend.app.core.config import get_settings
from backend.app.core.logging import configure_logging
from backend.app.db.base import Base
from backend.app.db.session import engine

settings = get_settings()
configure_logging()
from backend.app.core.runtime import tame_yfinance  # noqa: E402
tame_yfinance()


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    try:
        from backend.app.services.auth_service import ensure_tables
        ensure_tables()
    except Exception:
        pass
    # Tables/columns that create_all cannot produce: the two hand-made tables
    # (oracle_signals, pulse_signal_log) and any ADD COLUMN on an existing table.
    try:
        from backend.app.db.schema_guard import ensure_schema
        ensure_schema()
    except Exception:
        pass
    try:
        from backend.app.services.market_pulse_service import warm_scan_cache
        warm_scan_cache()
    except Exception:
        pass
    # Autopilot's strategy catalog runs four portfolio backtests (~20 s cold); build it
    # off the request path so the first visitor does not wait for it.
    def _warm_autopilot():
        from backend.app.db.session import SessionLocal
        from backend.app.services.strategy_lab import catalog
        try:
            with SessionLocal() as db:
                catalog(db)
        except Exception:
            pass
    import threading
    threading.Thread(target=_warm_autopilot, daemon=True).start()

    # /receipts (Model page) and /today (Brief) take 8-12 s cold and cache for five
    # minutes; refreshing them every four keeps a visitor from ever paying that.
    def _keep_warm():
        import time as _t
        from backend.app.api.routes import receipts as _r
        from backend.app.db.session import SessionLocal
        from backend.app.services import today_service
        while True:
            try:
                with SessionLocal() as db:
                    _r._cache.update(at=0.0)
                    _r.get_receipts(db)
                    today_service._cache.update(at=0.0)
                    today_service.today(db)
            except Exception:
                pass
            _t.sleep(240)
    threading.Thread(target=_keep_warm, daemon=True).start()
    # The MCP transport keeps a session manager that must be running while requests are
    # served; as a route inside this app it does not get its own lifespan.
    from backend.app.mcp_server import mcp as _mcp
    async with _mcp.session_manager.run():
        yield


import math as _math
from fastapi.responses import JSONResponse as _JSONResponse

def _json_safe(o):
    if isinstance(o, float):
        return o if _math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _json_safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_json_safe(v) for v in o]
    return o

class SafeJSONResponse(_JSONResponse):
    def render(self, content) -> bytes:
        return super().render(_json_safe(content))

app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan, default_response_class=SafeJSONResponse)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router, prefix=settings.api_v1_prefix)
app.include_router(headline_router, prefix=settings.api_v1_prefix)
app.include_router(arena_router, prefix=settings.api_v1_prefix)
app.include_router(company_router, prefix=settings.api_v1_prefix)
app.include_router(seo_router, prefix=settings.api_v1_prefix)
app.include_router(traffic_router, prefix=settings.api_v1_prefix)
app.include_router(waitlist_router, prefix=settings.api_v1_prefix)
app.include_router(moves_router, prefix=settings.api_v1_prefix)
app.include_router(playbook_router, prefix=settings.api_v1_prefix)
app.include_router(receipts_router, prefix=settings.api_v1_prefix)
app.include_router(autopilot_router, prefix=settings.api_v1_prefix)

# SignAlpha as an MCP server for AI agents (backend/app/mcp_server.py). Registered as an
# exact route rather than a Mount: a Mount on /api would swallow FastAPI's trailing-slash
# redirects, and one on /api/mcp answers the bare path with a 307 that some clients drop.
from starlette.routing import Route as _Route  # noqa: E402
from backend.app.mcp_server import mcp_app as _mcp_app  # noqa: E402

_mcp_endpoint = next(r for r in _mcp_app.routes if getattr(r, "path", None) == "/mcp").endpoint
app.router.routes.append(_Route("/api/mcp", endpoint=_mcp_endpoint, methods=["GET", "POST", "DELETE"]))
app.include_router(calendar_router, prefix=settings.api_v1_prefix)
app.include_router(features_router, prefix=settings.api_v1_prefix)
app.include_router(predict_router, prefix=settings.api_v1_prefix)
app.include_router(quote_router, prefix=settings.api_v1_prefix)
app.include_router(backtest_router, prefix=settings.api_v1_prefix)
app.include_router(performance_router, prefix=settings.api_v1_prefix)
app.include_router(track_record_router, prefix=settings.api_v1_prefix)
app.include_router(showdown_router, prefix=settings.api_v1_prefix)
app.include_router(pulse_router, prefix=settings.api_v1_prefix)
app.include_router(pulse_detail_router)
app.include_router(pulse_track_record_router)
app.include_router(ibkr_status_router)
app.include_router(broker_status_router)
app.include_router(oracle_router)
app.include_router(logos_router)
app.include_router(tg_webhook_router)
app.include_router(simulator_router, prefix=settings.api_v1_prefix)
app.include_router(auth_router)
app.include_router(brief_router)


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "Earnings Movement Platform API", "docs": "/docs"}


# ═══ Start signal exit worker in background thread ═══
import asyncio as _asyncio_w
import threading as _threading_w
def _start_signal_worker():
    from backend.app.services.signal_tracker import signal_exit_worker
    loop = _asyncio_w.new_event_loop()
    _asyncio_w.set_event_loop(loop)
    loop.create_task(oracle_worker())
    loop.run_until_complete(signal_exit_worker())
_threading_w.Thread(target=_start_signal_worker, daemon=True).start()
